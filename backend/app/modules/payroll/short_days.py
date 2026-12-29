"""Short days review (attendance phase 3, 2026-12-24).

A short day is a present day whose hours worked are below the employee's category minimum hours (Payroll Policy >
Employee Categories). Payroll never decides on its own what such a day costs: the admin chooses, per day,

  * "full"   - pay the day in full (as if it were a normal working day),
  * "half"   - half a day unpaid (half of that day's salary is deducted),
  * "unpaid" - the whole day unpaid.

A day with no choice is paid in full and listed as a warning on the run; with the policy switch
"short_day_choice_required" on, Approve waits until every short day in the run has a choice. A choice counts only while
the day is still short: if the hours are raised to the minimum or more, the day is no longer short and the choice is ignored.
Days inside an Approved / Authorized / Paid / Closed run cannot be decided again.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy.orm import Session

CHOICES = ("full", "half", "unpaid")
CHOICE_HALVES = {"full": 0, "half": 1, "unpaid": 2}      # unpaid days are counted in half days (service._count_unpaid_leave_days)


def _category_key(employment_type: Optional[str]) -> str:
    return (employment_type or "full_time").strip().lower().replace("-", "_").replace(" ", "_")


def minimum_minutes(policy, employment_type: Optional[str], standard_day_minutes: Optional[int] = None) -> Optional[int]:
    """The employee's minimum hours in minutes, or None when there is none (0 or missing). Follows the Working hours switch
    (standard_hours.working_hours_for): the standard day's minimum on "Standard working day", the category's on "Employee categories"."""
    from app.modules.payroll.standard_hours import working_hours_for
    key = _category_key(employment_type)
    cat = next((c for c in (getattr(policy, "employee_categories", None) or []) if c.category == key), None)
    minutes = working_hours_for(policy, cat, standard_day_minutes)["minimumMinutes"]
    return minutes if minutes > 0 else None


def _standard_day(db: Session, organization_id: int, policy, employee) -> Optional[int]:
    """The standard day of the employee's country, only when the Working hours switch is on "Standard working day"."""
    from app.modules.payroll.standard_hours import SOURCE_STANDARD, hours_source, standard_day_for
    if hours_source(policy) != SOURCE_STANDARD:
        return None
    country = (getattr(employee, "country_code", None) or "").strip().upper()
    if not country:
        from app.modules.payroll.service import _resolve_org_country
        country = (_resolve_org_country(db, organization_id) or "").strip().upper()
    return standard_day_for(db, policy, country)


def employee_minimum(db: Session, organization_id: int, policy, employee) -> Optional[int]:
    """minimum_minutes for one employee, with the standard day of the employee's country when the switch needs it."""
    return minimum_minutes(policy, getattr(employee, "employment_type", None), _standard_day(db, organization_id, policy, employee))


def employee_hours(db: Session, organization_id: int, policy, employee) -> dict:
    """{source, expectedMinutes, minimumMinutes, graceMinutes} for one employee (standard_hours.working_hours_for)."""
    from app.modules.payroll.standard_hours import working_hours_for
    key = _category_key(getattr(employee, "employment_type", None))
    cat = next((c for c in (getattr(policy, "employee_categories", None) or []) if c.category == key), None)
    return working_hours_for(policy, cat, _standard_day(db, organization_id, policy, employee))


def _hm(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"


def hours_shortfall(db: Session, organization_id: int, employee, records: Iterable, start: date, end: date) -> Optional[dict]:
    """Present days worked under the expected hours (less grace) but not below the minimum, in [start, end]: {days, minutes,
    expectedMinutes, source, note}, or None when there are none. Shown on the run preview only: a shortfall is NEVER deducted
    (24 Dec decision). Days below the minimum are short days and stay in the Short days review."""
    from app.modules.payroll import attendance_calc as calc
    policy = _policy(db, organization_id)
    if policy is None:
        return None
    hours = employee_hours(db, organization_id, policy, employee)
    if not hours["expectedMinutes"]:
        return None
    days = minutes = 0
    for r in records or []:
        if not (start <= r.date <= end):
            continue
        cell = calc.day_cell(r, r.date, hours=hours)
        if cell["code"] == "P" and cell["shortMinutes"] > 0:
            days, minutes = days + 1, minutes + cell["shortMinutes"]
    if not days:
        return None
    against = "the standard working day" if hours["source"] == "standard" else "the category's expected hours"
    return {"days": days, "minutes": minutes, "expectedMinutes": hours["expectedMinutes"], "source": hours["source"],
            "note": f"Hours short of expected: {_hm(minutes)} over {days} day{'s' if days != 1 else ''} "
                    f"(against {against}, {_hm(hours['expectedMinutes'])}) - not deducted."}


def short_records(records: Iterable, minimum: Optional[int]) -> list:
    """The records that are short days: present, with hours recorded, and fewer minutes than the minimum."""
    if not minimum:
        return []
    from app.modules.payroll.overtime import worked_minutes
    out = []
    for r in records or []:
        worked = worked_minutes(r)
        if worked is not None and worked < minimum:
            out.append(r)
    return out


def _policy(db: Session, organization_id: int):
    """The org's active policy, cached on the session for one request (cleared by a policy save, like the overtime context).

    Read-only (2026-12-24): a preview must never write, so an organisation with no policy row yet does NOT get one created
    here (get_active_policy would). It is read with the categories a new default policy would get, so the minimum hours -
    and so which days are short - are the same before and after the policy row exists."""
    cache = db.info.setdefault("_short_day_policy", {})
    if organization_id not in cache:
        from types import SimpleNamespace

        from app.modules.payroll.policy import service as policy_service
        from app.modules.payroll.policy.models import PayrollPolicy
        try:
            policy = (policy_service._policy_query(db)
                      .filter(PayrollPolicy.organization_id == organization_id,
                              PayrollPolicy.is_default == True)  # noqa: E712
                      .first())
            if policy is None:
                policy = SimpleNamespace(employee_categories=[
                    SimpleNamespace(category=category, **defaults)
                    for category, defaults in policy_service.DEFAULT_CATEGORY_DEFAULTS.items()])
            cache[organization_id] = policy
        except Exception:  # noqa: BLE001 - no policy: no category minimum, nothing is short
            cache[organization_id] = None
    return cache[organization_id]


def _decisions(db: Session, organization_id: int, employee_ids, start: date, end: date) -> dict:
    from app.modules.payroll.policy.models import PayrollShortDayDecision
    ids = list({int(i) for i in employee_ids or []})
    if not ids:
        return {}
    rows = db.query(PayrollShortDayDecision).filter(
        PayrollShortDayDecision.organization_id == organization_id, PayrollShortDayDecision.employee_id.in_(ids),
        PayrollShortDayDecision.work_date >= start, PayrollShortDayDecision.work_date <= end).all()
    return {(r.employee_id, r.work_date): r for r in rows}


def unpaid_halves(db: Session, organization_id: int, employee, records: Iterable, start: date, end: date,
                  decisions: Optional[dict] = None) -> int:
    """Extra unpaid half days from the choices on this employee's short days in [start, end]: half = 1, unpaid = 2, full or no
    choice = 0. `decisions` may be pre-fetched for many employees ({(employee_id, date): row})."""
    policy = _policy(db, organization_id)
    short = short_records(records, employee_minimum(db, organization_id, policy, employee))
    if not short:
        return 0
    if decisions is None:
        decisions = _decisions(db, organization_id, [employee.id], start, end)
    return sum(CHOICE_HALVES.get(getattr(decisions.get((employee.id, r.date)), "choice", None), 0) for r in short)


def prefetch_decisions(db: Session, organization_id: int, employee_ids, start: date, end: date) -> dict:
    return _decisions(db, organization_id, employee_ids, start, end)


def pending_count(db: Session, organization_id: int, employee, records: Iterable, start: date, end: date,
                  decisions: Optional[dict] = None) -> tuple:
    """(short days, short days without a choice) for one employee in [start, end]."""
    policy = _policy(db, organization_id)
    short = short_records(records, employee_minimum(db, organization_id, policy, employee))
    if not short:
        return 0, 0
    if decisions is None:
        decisions = _decisions(db, organization_id, [employee.id], start, end)
    return len(short), sum(1 for r in short if (employee.id, r.date) not in decisions)


def run_note(total: int, pending: int) -> Optional[str]:
    """The run review's warning for one employee, or None when there is nothing to say."""
    if not total:
        return None
    if pending:
        return (f"{pending} short day{'s' if pending != 1 else ''} below the minimum hours have no choice yet "
                "and are paid as full days. Review them in Attendance > Review short days.")
    return None


def _records_by_employee(db: Session, organization_id: int, employee_ids, start: date, end: date) -> dict:
    from app.modules.payroll.models import PayrollAttendanceRecord
    out: dict = {}
    ids = list(employee_ids)
    if not ids:
        return out
    for r in db.query(PayrollAttendanceRecord).filter(
            PayrollAttendanceRecord.organization_id == organization_id, PayrollAttendanceRecord.employee_id.in_(ids),
            PayrollAttendanceRecord.date >= start, PayrollAttendanceRecord.date <= end).all():
        out.setdefault(r.employee_id, []).append(r)
    return out


def _locked_days(db: Session, organization_id: int, employee_ids, start: date, end: date) -> set:
    """{(employee_id, date)} inside an Approved / Authorized / Paid / Closed run."""
    from datetime import timedelta
    from app.modules.payroll.service import _attendance_runs_covering, _ATTENDANCE_LOCKED_RUN_STATUSES
    out = set()
    for run in _attendance_runs_covering(db, organization_id, employee_ids, start, end, _ATTENDANCE_LOCKED_RUN_STATUSES):
        lo, hi = max(start, run["periodStart"]), min(end, run["periodEnd"])
        for i in range((hi - lo).days + 1):
            for emp_id in run["employeeIds"]:
                out.add((emp_id, lo + timedelta(days=i)))
    return out


def list_short_days(db: Session, organization_id: int, start: date, end: date, employee_ids=None) -> dict:
    """Every short day in [start, end] for the org's active employees (or `employee_ids`), with its choice and whether it is locked."""
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll.models import PayrollEmployee
    q = organization_scoped(db, PayrollEmployee, organization_id).filter(PayrollEmployee.status == "Active")
    if employee_ids:
        q = q.filter(PayrollEmployee.id.in_([int(i) for i in employee_ids]))
    employees = q.order_by(PayrollEmployee.name).all()
    policy = _policy(db, organization_id)
    records = _records_by_employee(db, organization_id, [e.id for e in employees], start, end)
    decisions = _decisions(db, organization_id, [e.id for e in employees], start, end)
    short_ids = []
    items = []
    for emp in employees:
        minimum = employee_minimum(db, organization_id, policy, emp)
        for r in sorted(short_records(records.get(emp.id, []), minimum), key=lambda x: x.date):
            from app.modules.payroll.overtime import worked_minutes
            row = decisions.get((emp.id, r.date))
            items.append({"employeeId": emp.id, "employeeName": emp.name, "employeeCode": emp.employee_code,
                          "country": (emp.country_code or "").upper() or None, "category": _category_key(emp.employment_type),
                          "date": r.date.isoformat(), "workedMinutes": worked_minutes(r), "minimumMinutes": minimum,
                          "choice": row.choice if row else None, "reason": row.reason if row else None, "locked": False})
            short_ids.append(emp.id)
    locked = _locked_days(db, organization_id, set(short_ids), start, end) if short_ids else set()
    for it in items:
        it["locked"] = (it["employeeId"], date.fromisoformat(it["date"])) in locked
    pending = sum(1 for it in items if it["choice"] is None)
    return {"items": items, "pending": pending, "choiceRequired": bool(getattr(policy, "short_day_choice_required", False))}


def decide_short_days(db: Session, organization_id: int, actor_id: Optional[int], decisions: list, reason: Optional[str] = None) -> dict:
    """Save a choice per short day. A day inside a locked run is refused (nothing is saved). An empty choice clears the decision."""
    from app.core.authz.scopes import organization_scoped
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollEmployee
    from app.modules.payroll.policy.models import PayrollShortDayDecision

    parsed = []
    for d in decisions or []:
        choice = (str(d.get("choice")).strip().lower() if d.get("choice") not in (None, "") else None)
        if choice is not None and choice not in CHOICES:
            raise BadRequestException("choice must be 'full', 'half' or 'unpaid'.")
        try:
            work_date = date.fromisoformat(str(d.get("date")))
        except (TypeError, ValueError):
            raise BadRequestException(f"Invalid date: {d.get('date')!r}.")
        emp = organization_scoped(db, PayrollEmployee, organization_id).filter(PayrollEmployee.id == int(d.get("employeeId") or 0)).first()
        if emp is None:
            raise BadRequestException(f"Employee {d.get('employeeId')} not found.")
        parsed.append((emp, work_date, choice, (d.get("reason") or reason or None)))
    if not parsed:
        return {"decided": 0}
    lo, hi = min(p[1] for p in parsed), max(p[1] for p in parsed)
    locked = _locked_days(db, organization_id, {p[0].id for p in parsed}, lo, hi)
    refused = [f"{emp.name} {wd.isoformat()}" for emp, wd, _, _ in parsed if (emp.id, wd) in locked]
    if refused:
        raise BadRequestException("These days are in an approved run and can no longer be changed: " + ", ".join(refused[:10]) + ".")
    done = 0
    for emp, work_date, choice, why in parsed:
        row = db.query(PayrollShortDayDecision).filter_by(organization_id=organization_id, employee_id=emp.id, work_date=work_date).first()
        if choice is None:
            if row is not None:
                db.delete(row)
                done += 1
            continue
        if row is None:
            row = PayrollShortDayDecision(organization_id=organization_id, employee_id=emp.id, work_date=work_date, choice=choice)
            db.add(row)
        row.choice, row.reason, row.decided_by_id = choice, (str(why)[:500] if why else None), actor_id
        done += 1
    db.commit()
    return {"decided": done}


def pending_for_run(db: Session, run) -> list:
    """[(employee name, pending short days)] for the employees in a run, over the run's period."""
    from app.modules.payroll.models import PayrollEmployee, PayslipItem
    ids = [i for (i,) in db.query(PayslipItem.employee_id).filter(PayslipItem.payroll_run_id == run.id).all() if i]
    if not ids or not run.period_start or not run.period_end:
        return []
    from app.core.authz.scopes import organization_scoped
    employees = organization_scoped(db, PayrollEmployee, run.organization_id).filter(PayrollEmployee.id.in_(ids)).all()
    records = _records_by_employee(db, run.organization_id, ids, run.period_start, run.period_end)
    decisions = _decisions(db, run.organization_id, ids, run.period_start, run.period_end)
    out = []
    for emp in employees:
        _, pending = pending_count(db, run.organization_id, emp, records.get(emp.id, []), run.period_start, run.period_end, decisions)
        if pending:
            out.append((emp.name, pending))
    return sorted(out)
