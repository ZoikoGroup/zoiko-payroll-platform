"""Database side of policy-driven overtime: loads the policy, pack rule, attendance and approvals, then calls the pure calculation in
overtime.py. See overtime.py for what is (and is not) assumed."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

ZERO = Decimal("0")


def reset_overtime_cache(db: Session) -> None:
    """Forget the cached policy facts: called when a preview or run starts and after the payroll policy is saved, so a calculation never
    uses an overtime switch or rate from before a change on the same session."""
    db.info.pop("_overtime_ctx", None)
    db.info.pop("_short_day_policy", None)    # short days review: category minimums read from the policy
    db.info.pop("_standard_day_by_country", None)   # the standard day per country (standard_hours.standard_day_for)


def _rate_map_key(rate_map: dict) -> tuple:
    """The pack values themselves, not the object's id: CPython reuses the address of a freed dict, so an id key could match a stale entry."""
    from app.modules.payroll.overtime import pack_values
    return tuple(sorted((str(k), str(v)) for k, v in pack_values(rate_map).items()))


def _policy_context(db: Session, organization_id: int, country: str, rate_map: dict) -> dict:
    """Per (org, country) policy facts, cached on the session for one request: {enabled, minimum, approval_required, rule, standard_day}."""
    cache = db.info.setdefault("_overtime_ctx", {})
    key = (organization_id, country, _rate_map_key(rate_map))
    if key in cache:
        return cache[key]
    from app.modules.payroll.policy.service import get_active_policy
    from app.modules.payroll.standard_hours import resolve_standard_day
    from app.modules.payroll import overtime as O

    policy = get_active_policy(db, organization_id)
    rule_row = getattr(policy, "overtime_rule", None)
    std = resolve_standard_day(getattr(policy, "standard_day_minutes", None), country, O.pack_values(rate_map))
    out = {"enabled": bool(rule_row and rule_row.enabled), "minimum": int(getattr(rule_row, "minimum_overtime_minutes", 0) or 0),
           "approvalRequired": bool(rule_row and rule_row.approval_required), "standardDayMinutes": std["minutes"], "categories": {}}
    out["_rule_row"], out["_policy"] = rule_row, policy
    out["_std"] = std
    out["currency"] = _payroll_currency(db, organization_id, country)
    cache[key] = out
    return out


def _payroll_currency(db: Session, organization_id: int, country: str) -> str:
    """The currency this country's employees are paid in (the org's currency override for its own country, else the country's): the
    organisation's overtime rate is looked up in exactly this currency, never converted."""
    from app.modules.payroll.service import _country_currency_code
    return (_country_currency_code(db, organization_id, country) or "").upper()


def _category(ctx: dict, employment_type: Optional[str]):
    key = (employment_type or "full_time").strip().lower().replace("-", "_").replace(" ", "_")
    return next((c for c in (getattr(ctx["_policy"], "employee_categories", None) or []) if c.category == key), None)


def _weekly_days(ctx: dict, employment_type: Optional[str]) -> int:
    d = int(getattr(_category(ctx, employment_type), "working_days", 5) or 5)
    return d if 1 <= d <= 7 else 5


def _thresholds(ctx: dict, employment_type: Optional[str]) -> dict:
    """The Payroll Policy's overtime threshold for one employee (attendance phase 2, 2026-12-24): {threshold_day_minutes,
    threshold_label, weekly_threshold_minutes}. "standard_day" (default) leaves the day at the standard working day; "category_hours"
    uses the employee's category expected hours. Weekly overtime (off by default): on "category_hours" the category's weekly hours
    (expected weekly hours when set, else working days x the day threshold); on "standard_day" the standard day x the category's
    working days (Plan C, 2026-12-29: the switch decides, so a category's weekly hours never apply on the standard day). A country
    pack with its own thresholds ignores all of this."""
    row = ctx["_rule_row"]
    cat = _category(ctx, employment_type)
    out = {"threshold_day_minutes": None, "threshold_label": None, "weekly_threshold_minutes": None}
    day = ctx["standardDayMinutes"]
    if getattr(row, "threshold_source", None) == "category_hours" and cat is not None and getattr(cat, "expected_hours", None):
        day = int(Decimal(str(cat.expected_hours)) * 60)
        out["threshold_day_minutes"] = day
        out["threshold_label"] = f"{_category_name(cat.category)} expected hours"
    if getattr(row, "weekly_overtime_enabled", False):
        on_categories = getattr(row, "threshold_source", None) == "category_hours"
        weekly = getattr(cat, "expected_weekly_hours", None) if cat is not None and on_categories else None
        out["weekly_threshold_minutes"] = int(Decimal(str(weekly)) * 60) if weekly else int(day) * _weekly_days(ctx, employment_type)
    return out


def _category_name(key: str) -> str:
    return str(key or "full_time").replace("_", " ").title()


def rate_map_strings(rate_map: dict) -> dict:
    """Kept for callers: the engine rate rows reduced to {key: value}. resolve_rule reads the rows directly (normalize_pack)."""
    from app.modules.payroll.overtime import pack_values
    return pack_values(rate_map)


def rule_for(db: Session, organization_id: int, country: str, rate_map: dict, employment_type: Optional[str] = None) -> dict:
    from app.modules.payroll import overtime as O
    ctx = _policy_context(db, organization_id, country, rate_map)
    return O.resolve_rule(country, rate_map, ctx["_rule_row"], ctx["standardDayMinutes"], _weekly_days(ctx, employment_type),
                          currency=ctx["currency"], **_thresholds(ctx, employment_type))


_LOCKED = ("Approved", "Authorized", "Paid", "Closed")
_CARRY_LOOKBACK_DAYS = 120


def statutory_base(rule: dict, monthly_gross, basic) -> tuple:
    """(base, label) for a STATUTORY rule only (the pack's legal multiplier: ZA, AE): the hourly rate is this monthly base / the divisor.
    The UAE pays overtime on Basic Wage (rule baseLock); every other statutory country on monthly gross. An organisation-rate rule needs
    no base: (None, None)."""
    if rule.get("hourlyRate") is not None:
        return None, None
    if rule.get("baseLock") == "basic":
        return Decimal(str(basic if basic is not None else monthly_gross or 0)), "basic"
    return Decimal(str(monthly_gross or 0)), "gross"


def _calendar_inputs(db: Session, organization_id: int, country: str, policy, start: date, end: date) -> tuple:
    from app.modules.payroll.models import PayrollHoliday
    off = getattr(policy, "attendance_weekly_off_days", None)
    if off is None:   # no policy value: the country's weekend (Saudi Arabia Fri/Sat), as the attendance gate uses
        from app.modules.payroll.service import _default_weekly_off_days
        off = _default_weekly_off_days(country)
    off = tuple(off)
    holidays = {h.date for h in db.query(PayrollHoliday).filter(
        PayrollHoliday.organization_id == organization_id, PayrollHoliday.country == country,
        PayrollHoliday.date >= start, PayrollHoliday.date <= end)}
    return off, holidays


def _attribution_date(unit: dict) -> date:
    d = date.fromisoformat(unit["key"])
    return d + timedelta(days=6) if unit["unit"] == "week" else d


def _carried_units(db: Session, organization_id: int, employee, rule: dict, ctx: dict, policy, country: str,
                   period_start: date, run_id: Optional[int], off, holidays_all) -> list:
    """Units from BEFORE this period whose owning run (the one containing the day, or the week's Sunday) is already Approved / Authorized / Paid /
    Closed and holds this employee's payslip, but which that payslip did not pay. They go to this next open run, once: units any other run's
    payslip already paid are excluded, so nothing is lost and nothing is paid twice."""
    from app.modules.payroll import overtime as O
    from app.modules.payroll.models import PayrollAttendanceRecord, PayrollRun, PayslipItem

    lookback_start = period_start - timedelta(days=_CARRY_LOOKBACK_DAYS)
    fetch_from = O.monday_of(lookback_start)
    records = db.query(PayrollAttendanceRecord).filter(
        PayrollAttendanceRecord.organization_id == organization_id, PayrollAttendanceRecord.employee_id == employee.id,
        PayrollAttendanceRecord.date >= fetch_from, PayrollAttendanceRecord.date < period_start).all()
    if not records:
        return []
    window_end = period_start - timedelta(days=1)
    units = O.overtime_units(records, rule, ctx["minimum"], lookback_start, window_end, off, holidays_all)
    units = [u for u in units if _attribution_date(u) < period_start]
    if not units:
        return []
    others = (db.query(PayrollRun.id, PayrollRun.status, PayrollRun.period_start, PayrollRun.period_end, PayslipItem.tax_rule_snapshot)
              .join(PayslipItem, PayslipItem.payroll_run_id == PayrollRun.id)
              .filter(PayrollRun.organization_id == organization_id, PayslipItem.employee_id == employee.id,
                      PayrollRun.period_end >= lookback_start, PayrollRun.status != "Draft")
              .all())
    if run_id is not None:
        others = [o for o in others if o[0] != run_id]
    paid = set()
    for _rid, _st, _ps, _pe, snap in others:
        for k in ((snap or {}).get("overtime_calculation") or {}).get("paidUnits") or []:
            paid.add(k)
    earlier_runs = (db.query(PayrollRun.period_end)
                    .join(PayslipItem, PayslipItem.payroll_run_id == PayrollRun.id)
                    .filter(PayrollRun.organization_id == organization_id, PayslipItem.employee_id == employee.id,
                            PayrollRun.status != "Draft", PayrollRun.period_end < period_start)
                    .all())
    first_paid_end = min((r[0] for r in earlier_runs), default=None)
    out = []
    for u in units:
        ukey = f"{u['unit']}:{u['key']}"
        if ukey in paid:
            continue
        owner_day = _attribution_date(u)
        owners = [o for o in others if o[2] <= owner_day <= o[3]]
        if owners:
            carry = all(o[1] in _LOCKED for o in owners)          # a run still open will pay its own
        else:
            # No run covered that day (a month skipped): carry it, but only for an employee who was already being paid by an earlier run,
            # so overtime from before payroll started is never back-paid.
            carry = first_paid_end is not None and owner_day > first_paid_end
        if carry:
            out.append({**u, "carriedFrom": owner_day.isoformat(), "carriedPeriod": owner_day.strftime("%b %Y")})
    return out


def policy_overtime(db: Session, organization_id: int, employee, country: str, rate_map: dict, period_start: date, period_end: date,
                    monthly_base: Decimal, basic: Optional[Decimal] = None, allowance_items: Optional[list] = None,
                    run_id: Optional[int] = None) -> tuple:
    """(amount, facts) of overtime to pay this employee for the period: approved overtime hours x the organisation's hourly rate in the
    employee's payroll currency (or, where the country pack sets a legal multiplier, monthly base / divisor x that multiplier; monthly_base
    is the monthly gross, `basic` the UAE Basic Wage). (0, {}) when the country's engine owns overtime, overtime is switched off, or there
    is none; (0, {status: RULE_NOT_CONFIGURED, ...}) when it is on but no rate is set. `allowance_items` is no longer read."""
    from app.modules.payroll import overtime as O
    from app.modules.payroll.models import PayrollAttendanceRecord
    from app.modules.payroll.policy.models import PayrollOvertimeApproval

    if not country or country in O.COUNTRY_MANAGED or not period_start or not period_end:
        return ZERO, {}
    ctx = _policy_context(db, organization_id, country, rate_map)
    if not ctx["enabled"]:
        return ZERO, {}
    off_day = off_day_ot(db, organization_id, employee, country, period_start, period_end, monthly_base, rate_map, ctx)
    off_amount = Decimal(off_day["amount"]) if off_day else ZERO
    rule = rule_for(db, organization_id, country, rate_map, getattr(employee, "employment_type", None))
    if not rule["configured"]:
        if off_day:
            return off_amount, {"status": "RULE_NOT_CONFIGURED", "reason": rule["reason"], "offDayOt": off_day, "lines": [],
                                "currency": off_day["currency"], "mode": "organisation_rate", "hourlyRate": "0",
                                "incomeTax": getattr(ctx["_rule_row"], "overtime_income_tax", True) is not False}
        return ZERO, {"status": "RULE_NOT_CONFIGURED", "reason": rule["reason"]}
    policy = ctx["_policy"]
    fetch_from = O.monday_of(period_start) if rule["basis"] in ("weekly", "both") else period_start
    records = db.query(PayrollAttendanceRecord).filter(
        PayrollAttendanceRecord.organization_id == organization_id, PayrollAttendanceRecord.employee_id == employee.id,
        PayrollAttendanceRecord.date >= fetch_from, PayrollAttendanceRecord.date <= period_end).all()
    carry_from = period_start - timedelta(days=_CARRY_LOOKBACK_DAYS)
    off, holidays = _calendar_inputs(db, organization_id, country, policy, carry_from, period_end)
    units = O.overtime_units(records, rule, ctx["minimum"], period_start, period_end, off, holidays)
    carried = _carried_units(db, organization_id, employee, rule, ctx, policy, country, period_start, run_id, off, holidays)
    units = carried + units
    if not units and not off_day:
        return ZERO, {}
    approved = {}
    if ctx["approvalRequired"]:
        lo = min(O.monday_of(period_start) - timedelta(days=_CARRY_LOOKBACK_DAYS), fetch_from)
        rows = db.query(PayrollOvertimeApproval).filter(
            PayrollOvertimeApproval.organization_id == organization_id, PayrollOvertimeApproval.employee_id == employee.id,
            PayrollOvertimeApproval.status == "approved",
            PayrollOvertimeApproval.unit_key >= lo, PayrollOvertimeApproval.unit_key <= period_end).all()
        approved = {f"{r.unit}:{r.unit_key.isoformat()}": int(r.approved_minutes or 0) for r in rows}
    base, base_choice = statutory_base(rule, monthly_base, basic)
    priced = O.price_overtime(units, rule, base, ctx["approvalRequired"], approved)
    statutory = rule["mode"] == "statutory"
    facts = {
        "status": "PAID" if priced["amount"] > 0 else ("PENDING_APPROVAL" if priced["pendingMinutes"] else "NONE"),
        "rateSource": "country law" if statutory else "organisation", "mode": rule["mode"], "currency": rule.get("currency"),
        "basis": rule["basis"], "source": rule["source"],
        **({"divisor": str(rule["divisor"].quantize(Decimal("0.0001"))), "divisorSource": rule["divisorSource"],
            "monthlyBase": str(base), "overtimeBase": base_choice} if statutory else {}),
        "hourlyRate": str(priced["hourlyRate"].quantize(Decimal("0.0001"))),
        "approvalRequired": ctx["approvalRequired"], "minimumMinutes": ctx["minimum"], "pendingMinutes": priced["pendingMinutes"],
        "rounding": priced["rounding"],
        # The organisation's choice: overtime counts for income tax only (True) or is paid untaxed (False). Never for contributions.
        "incomeTax": getattr(ctx["_rule_row"], "overtime_income_tax", True) is not False,
        "lines": [{"band": l["band"], "hours": str(l["hours"].quantize(Decimal("0.01"))), "multiplier": str(l["multiplier"].normalize()),
                   "amount": str(l["amount"]), **({"period": l["period"]} if l.get("period") else {})} for l in priced["lines"]],
        "units": [{"unit": u["unit"], "key": u["key"], "overtimeMinutes": u["tier1Minutes"] + u["tier2Minutes"],
                   **({"premium": u["premium"]} if u.get("premium") else {}), **({"carriedFrom": u["carriedFrom"]} if u.get("carriedFrom") else {})} for u in units],
        "paidUnits": priced["paidUnitKeys"],
        "carriedIn": [f"{u['unit']}:{u['key']}" for u in carried],
        **({"offDayOt": off_day} if off_day else {}),
    }
    if off_day and facts["status"] != "PAID":
        facts["status"] = "PAID"
    return priced["amount"] + off_amount, facts


def off_day_ot(db: Session, organization_id: int, employee, country: str, period_start: date, period_end: date, monthly_base: Decimal,
               rate_map: Optional[dict] = None, ctx: Optional[dict] = None) -> Optional[dict]:
    """Holiday / weekly-off OT (Bug 3, 2027-01-01): work on a public holiday or weekly off that the admin marked OT - Full day (1 day) /
    OT - Half day (0.5) in bulk attendance is paid as that many days of salary (monthly gross / 30, as deductions), never per hour.
    {days, dayRate, amount, currency, full, half} or None. Needs overtime on in the Policy; not for countries whose engine owns overtime
    or whose law sets a holiday rate (ZA, AE)."""
    from app.modules.payroll import overtime as O
    from app.modules.payroll import short_days as SD
    from app.modules.payroll.models import PayrollAttendanceRecord
    if not country or country in O.COUNTRY_MANAGED or country in SD.LEGAL_HOLIDAY_RATE_COUNTRIES or not monthly_base:
        return None
    if ctx is None:
        ctx = _policy_context(db, organization_id, country, rate_map or {})
    if not ctx.get("enabled"):
        return None
    records = db.query(PayrollAttendanceRecord).filter(
        PayrollAttendanceRecord.organization_id == organization_id, PayrollAttendanceRecord.employee_id == employee.id,
        PayrollAttendanceRecord.date >= period_start, PayrollAttendanceRecord.date <= period_end,
        PayrollAttendanceRecord.off_day_pay.in_(("ot_full", "ot_half"))).all()
    if not records:
        return None
    kind = SD._day_kind(db, organization_id, employee, period_start, period_end)
    marked = [r for r in records if (r.status or "present") == "present" and kind(r.date)]
    if not marked:
        return None
    full = sum(1 for r in marked if r.off_day_pay == "ot_full")
    half = sum(1 for r in marked if r.off_day_pay == "ot_half")
    days = Decimal(full) + Decimal(half) / 2
    currency = ctx.get("currency") or _payroll_currency(db, organization_id, country) or None
    places = Decimal(1).scaleb(-O.currency_places(currency))
    day_rate = (Decimal(monthly_base) / 30).quantize(places, rounding=ROUND_HALF_UP)
    amount = (Decimal(monthly_base) / 30 * days).quantize(places, rounding=ROUND_HALF_UP)
    return {"days": str(days.normalize()), "full": full, "half": half, "dayRate": str(day_rate), "amount": str(amount), "currency": currency}


def off_day_ot_label(facts: Optional[dict]) -> Optional[str]:
    """'Holiday / weekly-off OT (1.5 days × 2000.00)', or None."""
    off = (facts or {}).get("offDayOt")
    if not off:
        return None
    days = Decimal(off["days"])
    return f"Holiday / weekly-off OT ({days.normalize():f} day{'' if days == 1 else 's'} × {off['dayRate']})"


def _hours_text(minutes: int) -> str:
    h = (Decimal(int(minutes)) / 60).quantize(Decimal("0.01"))
    text = str(h).rstrip("0").rstrip(".")
    return f"{text} h"


def _beyond_standard_minutes(db: Session, organization_id: int, employee, standard_day_minutes: int, minimum_minutes: int,
                             period_start: date, period_end: date) -> int:
    """Minutes the employee's attendance in the period runs past the standard working day (days at or above the policy minimum).
    Only used to explain overtime that was NOT paid (switched off / no rate); never priced."""
    from app.modules.payroll import overtime as O
    from app.modules.payroll.models import PayrollAttendanceRecord

    per_day: dict = {}
    for r in db.query(PayrollAttendanceRecord).filter(
            PayrollAttendanceRecord.organization_id == organization_id, PayrollAttendanceRecord.employee_id == employee.id,
            PayrollAttendanceRecord.date >= period_start, PayrollAttendanceRecord.date <= period_end).all():
        m = O.worked_minutes(r)
        if m is not None and r.date is not None:
            per_day[r.date] = per_day.get(r.date, 0) + m
    std, minimum = int(standard_day_minutes or 480), int(minimum_minutes or 0)
    return sum(m - std for m in per_day.values() if m - std > 0 and m - std >= minimum)


def overtime_unpaid_note(db: Session, organization_id: int, employee, country: str, rate_map: dict, period_start: date,
                         period_end: date, facts: Optional[dict]) -> Optional[str]:
    """Run review (Bug 48, 2026-12-23): why overtime in this period was not (fully) paid, with where to fix it - or None. `facts` is
    what policy_overtime() returned. Explains only; it never changes the amount, and nothing here is stored on the payslip."""
    from app.modules.payroll import overtime as O

    if not country or country in O.COUNTRY_MANAGED or not period_start or not period_end:
        return None
    facts = facts or {}
    ctx = _policy_context(db, organization_id, country, rate_map)
    pending = int(facts.get("pendingMinutes") or 0)
    if pending > 0:
        # Rejected overtime is never paid and is not waiting for anyone: leave it out of the "waiting" hours.
        from app.modules.payroll.policy.models import PayrollOvertimeApproval
        rejected = {f"{r.unit}:{r.unit_key.isoformat()}" for r in db.query(PayrollOvertimeApproval).filter(
            PayrollOvertimeApproval.organization_id == organization_id, PayrollOvertimeApproval.employee_id == employee.id,
            PayrollOvertimeApproval.status == "rejected").all()}
        pending -= sum(int(u.get("overtimeMinutes") or 0) for u in facts.get("units") or []
                       if f"{u['unit']}:{u['key']}" in rejected)
    if pending > 0:
        waiting = (f"{_hours_text(pending)} more overtime is waiting for approval" if facts.get("status") == "PAID"
                   else f"{_hours_text(pending)} of overtime is waiting for approval")
        return f"{waiting} and is not paid yet. Approve it under Attendance → Summary → Review overtime, then Recalculate."
    no_rate = facts.get("status") == "RULE_NOT_CONFIGURED"
    if not no_rate and ctx["enabled"]:
        return None                       # on, with a rate: paid, or nothing beyond the minimum
    day = _thresholds(ctx, getattr(employee, "employment_type", None))["threshold_day_minutes"] or ctx["standardDayMinutes"]
    unpaid = _beyond_standard_minutes(db, organization_id, employee, day, ctx["minimum"], period_start, period_end)
    if unpaid <= 0:
        return None
    if no_rate:
        currency = ctx.get("currency") or country
        return (f"{_hours_text(unpaid)} of overtime is not paid: no overtime rate per hour is set in {currency}. Set it under Payroll "
                f"Policy → Leave & Overtime → Overtime payment rate per hour ({currency}), then Recalculate.")
    return (f"{_hours_text(unpaid)} worked beyond the standard day is not paid: overtime is switched off. Switch it on under "
            "Payroll Policy → Leave & Overtime → Enable overtime, then Recalculate.")


def overtime_tax_mode(facts: Optional[dict]) -> Optional[str]:
    """PayrollContext.overtime_tax_mode for the overtime policy_overtime() priced: "INCOME_TAX_ONLY" (the organisation counts it for
    income tax) or "NOT_TAXED"; None when no policy overtime is paid (nothing to treat - the country's own overtime engines never get
    here, policy_overtime returns {} for them)."""
    if not facts or facts.get("status") != "PAID":
        return None
    from app.modules.payroll.engine.resolver import OVERTIME_INCOME_TAX_ONLY, OVERTIME_NOT_TAXED
    return OVERTIME_INCOME_TAX_ONLY if facts.get("incomeTax", True) else OVERTIME_NOT_TAXED


def overtime_tax_note(facts: Optional[dict]) -> Optional[str]:
    """'income tax only' / 'not taxed' / None for the payslip and run line, from the frozen overtime facts (tax = what the calculation
    did, PayrollResult.overtime_tax). None when overtime was counted as ordinary pay."""
    applied = ((facts or {}).get("tax") or {}).get("applied")
    return {"INCOME_TAX_ONLY": "income tax only", "NOT_TAXED": "not taxed"}.get(applied)


def _overtime_left_out(item, modes: tuple) -> Decimal:
    """The policy overtime on this payslip that its calculation left out (PayrollResult.overtime_tax frozen in
    tax_rule_snapshot.overtime_calculation.tax) when the applied treatment is one of `modes`; 0 otherwise (no overtime, manual items,
    payslips from before the treatment existed)."""
    tax = (((getattr(item, "tax_rule_snapshot", None) or {}).get("overtime_calculation") or {}).get("tax") or {})
    if tax.get("applied") not in modes:
        return Decimal("0")
    return Decimal(str(tax.get("overtime") or 0))


def income_tax_pay(item) -> Decimal:
    """The payslip's pay as its INCOME TAX saw it, for income-tax reports (India Forms 130 / 138, UK P60, US W-2 box 1, Canada T4 box 14,
    PAYE returns ...): gross pay, less overtime the organisation paid untaxed."""
    return Decimal(str(getattr(item, "gross_pay", None) or 0)) - _overtime_left_out(item, ("NOT_TAXED",))


def contribution_pay(item) -> Decimal:
    """The payslip's pay as its STATUTORY CONTRIBUTIONS saw it, for contribution / levy reports (NIS, FUTA, payroll tax, social security
    schedules ...): gross pay, less policy overtime, which never counts for contributions."""
    return Decimal(str(getattr(item, "gross_pay", None) or 0)) - _overtime_left_out(item, ("INCOME_TAX_ONLY", "NOT_TAXED"))


def overtime_line_label(facts: Optional[dict]) -> str:
    """The payslip / run-preview line. Organisation rate: 'Overtime — 5 h × 250.00'. Statutory multiplier: 'Overtime — 4 h × 23.08 × 1.5'.
    Overtime carried in from an earlier period is labelled with that period: '...; Overtime — Nov 2026 — 2 h × 250.00'. Plain 'Overtime'
    when there is no policy calculation. The rate shows at the currency's precision (whole units for JPY)."""
    lines = (facts or {}).get("lines") or []
    off_label = off_day_ot_label(facts)
    if not lines:
        return off_label or "Overtime"
    from app.modules.payroll.overtime import currency_places
    places = currency_places(facts.get("currency")) if facts.get("mode") == "organisation_rate" else 2
    rate = Decimal(facts["hourlyRate"]).quantize(Decimal(1).scaleb(-places))
    flat = facts.get("mode") == "organisation_rate"
    def hours(h):
        return h.rstrip("0").rstrip(".") if "." in h else h
    def part(l):
        mult = "" if flat and l["multiplier"] == "1" else f" × {l['multiplier']}"
        return f"{hours(l['hours'])} h × {rate}{mult}"
    own = [part(l) for l in lines if not l.get("period")]
    out = ["Overtime — " + " + ".join(own)] if own else []
    for period in dict.fromkeys(l["period"] for l in lines if l.get("period")):
        out.append(f"Overtime — {period} — " + " + ".join(part(l) for l in lines if l.get("period") == period))
    if off_label:
        out.append(off_label)
    note = overtime_tax_note(facts)
    return "; ".join(out) + (f" ({note})" if note else "")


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
        off, holidays = _calendar_inputs(db, organization_id, country, ctx["_policy"], fetch_from, end)
        units = O.overtime_units(records, rule, ctx["minimum"], start, end, off, holidays)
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
