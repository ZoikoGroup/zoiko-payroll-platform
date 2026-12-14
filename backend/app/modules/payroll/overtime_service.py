"""Database side of policy-driven overtime: loads the policy, pack rule, attendance and approvals, then calls the pure calculation in
overtime.py. See overtime.py for what is (and is not) assumed."""
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

ZERO = Decimal("0")


def _policy_context(db: Session, organization_id: int, country: str, rate_map: dict) -> dict:
    """Per (org, country) policy facts, cached on the session for one request: {enabled, minimum, approval_required, rule, standard_day}."""
    cache = db.info.setdefault("_overtime_ctx", {})
    key = (organization_id, country, id(rate_map))
    if key in cache:
        return cache[key]
    from app.modules.payroll.policy.service import get_active_policy
    from app.modules.payroll.standard_hours import resolve_standard_day
    from app.modules.payroll import overtime as O

    policy = get_active_policy(db, organization_id)
    rule_row = getattr(policy, "overtime_rule", None)
    std = resolve_standard_day(getattr(policy, "standard_day_minutes", None), country, {k: str(v) for k, v in (rate_map or {}).items()})
    out = {"enabled": bool(rule_row and rule_row.enabled), "minimum": int(getattr(rule_row, "minimum_overtime_minutes", 0) or 0),
           "approvalRequired": bool(rule_row and rule_row.approval_required), "standardDayMinutes": std["minutes"], "categories": {}}
    out["_rule_row"], out["_policy"] = rule_row, policy
    out["_std"] = std
    cache[key] = out
    return out


def _weekly_days(ctx: dict, employment_type: Optional[str]) -> int:
    key = (employment_type or "full_time").strip().lower().replace("-", "_").replace(" ", "_")
    cat = next((c for c in (getattr(ctx["_policy"], "employee_categories", None) or []) if c.category == key), None)
    d = int(getattr(cat, "working_days", 5) or 5)
    return d if 1 <= d <= 7 else 5


def rate_map_strings(rate_map: dict) -> dict:
    """The engine rate_map holds ContributionRate-like rows or plain values; reduce to {key: value string} for the rule reader."""
    out = {}
    for k, v in (rate_map or {}).items():
        val = getattr(v, "total", v)
        out[k] = val if isinstance(val, (str, int, float, Decimal)) else str(val)
    return out


def rule_for(db: Session, organization_id: int, country: str, rate_map: dict, employment_type: Optional[str] = None) -> dict:
    from app.modules.payroll import overtime as O
    ctx = _policy_context(db, organization_id, country, rate_map)
    return O.resolve_rule(country, rate_map_strings(rate_map), ctx["_rule_row"], ctx["standardDayMinutes"], _weekly_days(ctx, employment_type))


def policy_overtime(db: Session, organization_id: int, employee, country: str, rate_map: dict, period_start: date, period_end: date,
                    monthly_base: Decimal) -> tuple:
    """(amount, facts) of overtime to pay this employee for the period. (0, {}) when the country's engine owns overtime, overtime is
    switched off, or there is none; (0, {status: RULE_NOT_CONFIGURED, ...}) when it is on but no rate is configured."""
    from app.modules.payroll import overtime as O
    from app.modules.payroll.models import PayrollAttendanceRecord
    from app.modules.payroll.policy.models import PayrollOvertimeApproval

    if not country or country in O.COUNTRY_MANAGED or not period_start or not period_end:
        return ZERO, {}
    ctx = _policy_context(db, organization_id, country, rate_map)
    if not ctx["enabled"]:
        return ZERO, {}
    rule = rule_for(db, organization_id, country, rate_map, getattr(employee, "employment_type", None))
    if not rule["configured"]:
        return ZERO, {"status": "RULE_NOT_CONFIGURED", "reason": rule["reason"]}
    fetch_from = O.monday_of(period_start) if rule["basis"] in ("weekly", "both") else period_start
    records = db.query(PayrollAttendanceRecord).filter(
        PayrollAttendanceRecord.organization_id == organization_id, PayrollAttendanceRecord.employee_id == employee.id,
        PayrollAttendanceRecord.date >= fetch_from, PayrollAttendanceRecord.date <= period_end).all()
    units = O.overtime_units(records, rule, ctx["minimum"], period_start, period_end)
    if not units:
        return ZERO, {}
    approved = {}
    if ctx["approvalRequired"]:
        rows = db.query(PayrollOvertimeApproval).filter(
            PayrollOvertimeApproval.organization_id == organization_id, PayrollOvertimeApproval.employee_id == employee.id,
            PayrollOvertimeApproval.status == "approved",
            PayrollOvertimeApproval.unit_key >= fetch_from, PayrollOvertimeApproval.unit_key <= period_end).all()
        approved = {f"{r.unit}:{r.unit_key.isoformat()}": int(r.approved_minutes or 0) for r in rows}
    priced = O.price_overtime(units, rule, Decimal(str(monthly_base or 0)), ctx["approvalRequired"], approved)
    facts = {
        "status": "PAID" if priced["amount"] > 0 else ("PENDING_APPROVAL" if priced["pendingMinutes"] else "NONE"),
        "basis": rule["basis"], "source": rule["source"], "divisor": str(rule["divisor"]), "divisorSource": rule["divisorSource"],
        "monthlyBase": str(monthly_base), "hourlyRate": str(priced["hourlyRate"].quantize(Decimal("0.0001"))),
        "approvalRequired": ctx["approvalRequired"], "minimumMinutes": ctx["minimum"], "pendingMinutes": priced["pendingMinutes"],
        "lines": [{"band": l["band"], "hours": str(l["hours"].quantize(Decimal("0.01"))), "multiplier": str(l["multiplier"].normalize()),
                   "amount": str(l["amount"])} for l in priced["lines"]],
        "units": [{"unit": u["unit"], "key": u["key"], "overtimeMinutes": u["tier1Minutes"] + u["tier2Minutes"]} for u in units],
    }
    return priced["amount"], facts


def overtime_line_label(facts: Optional[dict]) -> str:
    """'Overtime — 4 h × 23.08 × 1.25' for the payslip / run preview; plain 'Overtime' when there is no policy calculation."""
    lines = (facts or {}).get("lines") or []
    if not lines:
        return "Overtime"
    parts = [f"{l['hours'].rstrip('0').rstrip('.') if '.' in l['hours'] else l['hours']} h × {Decimal(facts['hourlyRate']).quantize(Decimal('0.01'))} × {l['multiplier']}" for l in lines]
    return "Overtime — " + " + ".join(parts)


# ── Approvals (Attendance > Overtime) ────────────────────────────────────

def _pack_rate_map(db: Session, country: str, on: date) -> dict:
    from app.modules.payroll.engine.tax_resolver import resolve_tax_configuration
    try:
        rates, _slabs, _pack = resolve_tax_configuration(db, country, payroll_date=on)
    except Exception:
        return {}
    return {r.component_key: r for r in rates}


def list_overtime(db: Session, organization_id: int, start: date, end: date) -> dict:
    """Overtime the attendance shows for [start, end], per employee and counting unit, with its approval state. Only countries whose engine has no
    overtime path of their own, and only while overtime is enabled and a rule is configured."""
    from app.modules.payroll import overtime as O
    from app.modules.payroll.models import PayrollAttendanceRecord, PayrollEmployee
    from app.modules.payroll.policy.models import PayrollOvertimeApproval
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll.service import _resolve_org_country

    org_country = (_resolve_org_country(db, organization_id) or "").strip().upper()
    employees = organization_scoped(db, PayrollEmployee, organization_id).filter(PayrollEmployee.status == "Active").order_by(PayrollEmployee.name).all()
    items, blocked, seen = [], {}, {}
    for emp in employees:
        country = (emp.country_code or org_country or "").strip().upper()
        if not country or country in O.COUNTRY_MANAGED:
            continue
        rate_map = seen.setdefault(country, _pack_rate_map(db, country, end))
        ctx = _policy_context(db, organization_id, country, rate_map)
        if not ctx["enabled"]:
            continue
        rule = rule_for(db, organization_id, country, rate_map, emp.employment_type)
        if not rule["configured"]:
            blocked[country] = rule["reason"]
            continue
        fetch_from = O.monday_of(start) if rule["basis"] in ("weekly", "both") else start
        records = db.query(PayrollAttendanceRecord).filter(
            PayrollAttendanceRecord.organization_id == organization_id, PayrollAttendanceRecord.employee_id == emp.id,
            PayrollAttendanceRecord.date >= fetch_from, PayrollAttendanceRecord.date <= end).all()
        units = O.overtime_units(records, rule, ctx["minimum"], start, end)
        if not units:
            continue
        decided = {(r.unit, r.unit_key.isoformat()): r for r in db.query(PayrollOvertimeApproval).filter(
            PayrollOvertimeApproval.organization_id == organization_id, PayrollOvertimeApproval.employee_id == emp.id,
            PayrollOvertimeApproval.unit_key >= fetch_from, PayrollOvertimeApproval.unit_key <= end).all()}
        for u in units:
            minutes = u["tier1Minutes"] + u["tier2Minutes"]
            row = decided.get((u["unit"], u["key"]))
            items.append({"employeeId": emp.id, "employeeName": emp.name, "employeeCode": emp.employee_code, "country": country,
                          "unit": u["unit"], "key": u["key"], "workedMinutes": u["workedMinutes"], "overtimeMinutes": minutes,
                          "status": (row.status if row else "pending"), "approvedMinutes": (int(row.approved_minutes) if row else 0),
                          "approvalRequired": ctx["approvalRequired"]})
    return {"items": items, "blocked": [{"country": c, "reason": r} for c, r in blocked.items()]}


def decide_overtime(db: Session, organization_id: int, actor_id: Optional[int], decisions: list, note: Optional[str] = None) -> dict:
    """Approve or reject counting units. Approving records the unit's CURRENT overtime minutes as the most that may be paid."""
    from app.modules.payroll.policy.models import PayrollOvertimeApproval
    from app.modules.payroll.models import PayrollEmployee
    from app.core.authz.scopes import organization_scoped
    from app.core.exceptions import BadRequestException

    done = 0
    for d in decisions:
        action = str(d.get("action") or "").lower()
        if action not in ("approve", "reject"):
            raise BadRequestException("action must be 'approve' or 'reject'.")
        unit, key = d.get("unit"), d.get("key")
        if unit not in ("day", "week"):
            raise BadRequestException("unit must be 'day' or 'week'.")
        emp = organization_scoped(db, PayrollEmployee, organization_id).filter(PayrollEmployee.id == int(d["employeeId"])).first()
        if emp is None:
            raise BadRequestException(f"Employee {d.get('employeeId')} not found.")
        unit_key = date.fromisoformat(str(key))
        row = db.query(PayrollOvertimeApproval).filter_by(organization_id=organization_id, employee_id=emp.id, unit=unit, unit_key=unit_key).first()
        if row is None:
            row = PayrollOvertimeApproval(organization_id=organization_id, employee_id=emp.id, unit=unit, unit_key=unit_key, status="rejected", approved_minutes=0)
            db.add(row)
        row.status = "approved" if action == "approve" else "rejected"
        row.approved_minutes = int(d.get("overtimeMinutes") or 0) if action == "approve" else 0
        row.decided_by_id, row.note = actor_id, (note or None)
        done += 1
    db.commit()
    return {"decided": done}
