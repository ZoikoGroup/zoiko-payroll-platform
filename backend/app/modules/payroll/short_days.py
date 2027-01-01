"""Day results and overrides (attendance phase 3, 2026-12-24; the half-day rule 2026-12-31).

Every present day is classified by attendance_calc.classify_day from the hours worked and the employee's hours (the Working hours
switch: standard day or the category's expected / minimum hours and grace):

  * full day      - expected hours (less grace) or more: paid in full;
  * half day      - minimum to under that, or the admin's "Half day" tick: half a day unpaid;
  * below minimum - under the half-day hours: the whole day unpaid;
  * incomplete    - only a check-in or only a check-out (2027-01-01): nothing deducted by itself; the admin decides it (full / half /
                    unpaid) or enters the missing time. An UNDECIDED incomplete day blocks payroll generation
                    (service.check_attendance_readiness) unless an admin overrides with a reason; then it is paid in full.

Those deductions are AUTOMATIC: payroll counts them in service._count_unpaid_leave_days (unpaid_halves below), and the Summary and
every preview show the same marks. The admin may OVERRIDE any deducted day ("full" = pay in full, "half", "unpaid"), with a reason;
the override wins over the rule. Nothing waits for a choice any more, so nothing blocks Approve. Days inside an Approved /
Authorized / Paid / Closed run cannot be changed.

Holiday / off-day work (Bug 3, 2027-01-01): hours worked on a public holiday or a weekly off are kept (HW / WW), never judged half or
absent and never deducted, so Day overrides never lists them. How such a day is paid is chosen in bulk attendance (manual entry, clock
in/out, Summary) and saved on the record (off_day_pay): "normal" (default, nothing extra), "ot_full" (+1 day's salary) or "ot_half"
(+half a day's salary); payroll adds it in service._off_day_ot. Where the country's law sets a holiday rate (ZA, AE) that rate applies.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy.orm import Session

CHOICES = ("full", "half", "unpaid")
CHOICE_HALVES = {"full": 0, "half": 1, "unpaid": 2}      # unpaid days are counted in half days (service._count_unpaid_leave_days)
OFF_DAY_PAY = ("normal", "ot_full", "ot_half")           # how work on a public holiday / weekly off is paid (Bug 3)
OFF_DAY_PAY_DAYS = {"normal": 0, "ot_full": 1, "ot_half": 0.5}
LEGAL_HOLIDAY_RATE_COUNTRIES = ("ZA", "AE")              # the country pack pays holiday / rest-day work at its legal rate
OVERTIME_OFF_TEXT = "Turn on overtime in Policy to pay holiday work as OT."


def off_day_ot_blocked(db: Session, organization_id: int, employee) -> Optional[str]:
    """Why OT - Full day / OT - Half day can't be used for this employee's holiday / off-day work, or None when it can."""
    from app.modules.payroll.overtime import COUNTRY_MANAGED
    country = _employee_country(db, organization_id, employee)
    if country in LEGAL_HOLIDAY_RATE_COUNTRIES:
        return "Holiday work in this country is paid at the legal holiday rate, so there is no OT choice."
    if country in COUNTRY_MANAGED:
        return "Overtime in this country is paid by its own overtime records, so there is no OT choice here."
    if not bool(getattr(getattr(_policy(db, organization_id), "overtime_rule", None), "enabled", False)):
        return OVERTIME_OFF_TEXT
    return None


def normalise_off_day_pay(db: Session, organization_id: int, employees: dict, rows: list) -> None:
    """Bulk save: keep OT - Full / Half day only on a present day that is a public holiday or weekly off of the employee; any other day is
    saved as "normal". OT where it can't be paid (overtime off in the Policy, ZA / AE, a country with its own overtime) is refused."""
    from app.core.exceptions import BadRequestException
    ot_rows = [r for r in rows if r.get("off_day_pay") in ("ot_full", "ot_half")]
    if not ot_rows:
        return
    lo, hi = min(r["date_val"] for r in ot_rows), max(r["date_val"] for r in ot_rows)
    kinds: dict = {}
    for r in ot_rows:
        emp = employees.get(r["employee_id"])
        if emp is None:
            r["off_day_pay"] = "normal"
            continue
        if emp.id not in kinds:
            kinds[emp.id] = _day_kind(db, organization_id, emp, lo, hi)
        if (r.get("status") or "present") != "present" or not kinds[emp.id](r["date_val"]):
            r["off_day_pay"] = "normal"
            continue
        why = off_day_ot_blocked(db, organization_id, emp)
        if why:
            raise BadRequestException(f"{emp.name} {r['date_val'].isoformat()}: {why}")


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
    """Retired 2026-12-31: a day under the full day is now a half day (or below the minimum) and deducted, listed by run_note. Kept so
    callers stay simple; always None."""
    return None


def _calendar(db: Session, organization_id: int, employee, start: date, end: date):
    """day -> True when it is the employee's weekly off or a holiday of their country (work then is never deducted)."""
    kind = _day_kind(db, organization_id, employee, start, end)
    return lambda d: kind(d) is not None


def _day_kind(db: Session, organization_id: int, employee, start: date, end: date):
    """day -> "holiday" (a public holiday of the employee's country; wins when both), "weekly_off" or None. The org's settings and
    holidays are read once per request and period."""
    from app.modules.payroll import attendance_calc as calc
    from app.modules.payroll import service
    cache = db.info.setdefault("_day_rule_calendar", {})
    key = (organization_id, start, end)
    if key not in cache:
        cache[key] = (service._attendance_policy_settings(db, organization_id), service._holiday_countries(db, organization_id, start, end),
                      (service._resolve_org_country(db, organization_id) or "").strip().upper())
    settings, holidays, org_country = cache[key]
    country = (getattr(employee, "country_code", None) or org_country or "").strip().upper()
    off = set(service._weekly_off_for(settings, country))
    return lambda d: "holiday" if calc.is_holiday(d, country, holidays) else "weekly_off" if d.weekday() in off else None


def _employee_country(db: Session, organization_id: int, employee) -> str:
    country = (getattr(employee, "country_code", None) or "").strip().upper()
    if not country:
        from app.modules.payroll.service import _resolve_org_country
        country = (_resolve_org_country(db, organization_id) or "").strip().upper()
    return country


def off_day_work(db: Session, organization_id: int, employee, records: Iterable, start: date, end: date) -> list:
    """[(record, kind, worked minutes)] for this employee's present days in [start, end] on a public holiday or weekly off."""
    from app.modules.payroll.overtime import worked_minutes
    present = [r for r in records or [] if start <= r.date <= end and (getattr(r, "status", None) or "present") == "present"]
    if not present:
        return []
    kind = _day_kind(db, organization_id, employee, start, end)
    return [(r, kind(r.date), worked_minutes(r)) for r in sorted(present, key=lambda x: x.date) if kind(r.date)]


def off_day_pay_days(records: Iterable, start: date, end: date, is_off_day) -> float:
    """Days of extra pay for work on a public holiday / weekly off marked OT in bulk attendance: 1 per OT - Full day, 0.5 per OT - Half day."""
    total = 0.0
    for r in records or []:
        if start <= r.date <= end and (getattr(r, "status", None) or "present") == "present" and is_off_day(r.date):
            total += OFF_DAY_PAY_DAYS.get(getattr(r, "off_day_pay", None) or "normal", 0)
    return total


def holiday_work_note(db: Session, organization_id: int, employee, records: Iterable, start: date, end: date,
                      amount=None) -> Optional[str]:
    """The run review's line for holiday / off-day work, or None when there was none. E.g. "Holiday / weekly-off work: 2 days: 1 OT full
    day, 1 OT half day = 3,000.00." The amount itself is on its own earnings line."""
    days = off_day_work(db, organization_id, employee, records, start, end)
    if not days:
        return None
    legal = _employee_country(db, organization_id, employee) in LEGAL_HOLIDAY_RATE_COUNTRIES
    n = len(days)
    head = f"Holiday / weekly-off work: {n} day{'s' if n != 1 else ''}"
    if legal:
        return head + ", paid at the country's legal holiday rate."
    full = sum(1 for r, _k, _w in days if getattr(r, "off_day_pay", None) == "ot_full")
    half = sum(1 for r, _k, _w in days if getattr(r, "off_day_pay", None) == "ot_half")
    normal = n - full - half
    parts = [t for t in (f"{full} OT full day{'s' if full != 1 else ''}" if full else None,
                         f"{half} OT half day{'s' if half != 1 else ''}" if half else None,
                         f"{normal} normal working day{'s' if normal != 1 else ''}" if normal else None) if t]
    text = head + ": " + ", ".join(parts)
    if (full or half) and amount is not None:
        text += f" = {amount:,.2f}"
    return text + "."


def deducted_days(db: Session, organization_id: int, employee, records: Iterable, start: date, end: date) -> list:
    """[(record, result, worked minutes, hours)] for this employee's present days in [start, end] that the rule makes a half day or
    below the minimum (attendance_calc.classify_day). Full days are not listed."""
    from app.modules.payroll import attendance_calc as calc
    from app.modules.payroll.overtime import worked_minutes
    policy = _policy(db, organization_id)
    if policy is None:
        return []
    present = [r for r in records or [] if start <= r.date <= end and (getattr(r, "status", None) or "present") == "present"]
    if not present:
        return []
    hours = employee_hours(db, organization_id, policy, employee)
    is_off = _calendar(db, organization_id, employee, start, end)
    today = _today(db, organization_id)
    out = []
    for r in sorted(present, key=lambda x: x.date):
        worked = worked_minutes(r)
        incomplete = r.date < today and calc.missing_clock(r) is not None
        result = calc.classify_day(worked, hours, half_day_tick=bool(getattr(r, "is_half_day", False)), off_day=is_off(r.date),
                                   incomplete=incomplete)
        if result != calc.FULL:
            out.append((r, result, worked, hours))
    return out


def _today(db: Session, organization_id: int) -> date:
    cache = db.info.setdefault("_short_day_today", {})
    if organization_id not in cache:
        from app.modules.payroll import service
        cache[organization_id] = service._org_today(db, organization_id)
    return cache[organization_id]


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
    """Unpaid half days from the hours worked in [start, end]: a half day 1, below the minimum 2, unless the admin overrode the day
    (full = 0, half = 1, unpaid = 2). `decisions` may be pre-fetched for many employees ({(employee_id, date): row})."""
    from app.modules.payroll import attendance_calc as calc
    days = deducted_days(db, organization_id, employee, records, start, end)
    if not days:
        return 0
    if decisions is None:
        decisions = _decisions(db, organization_id, [employee.id], start, end)
    total = 0
    for r, result, _worked, _hours in days:
        row = decisions.get((employee.id, r.date))
        total += CHOICE_HALVES.get(row.choice, 0) if row is not None else calc.RESULT_UNPAID_HALVES[result]
    return total


def prefetch_decisions(db: Session, organization_id: int, employee_ids, start: date, end: date) -> dict:
    return _decisions(db, organization_id, employee_ids, start, end)


def pending_count(db: Session, organization_id: int, employee, records: Iterable, start: date, end: date,
                  decisions: Optional[dict] = None) -> tuple:
    """(half days, days below the minimum, overridden days, incomplete days left undecided) for one employee in [start, end]. Kept under
    its old name for callers."""
    from app.modules.payroll import attendance_calc as calc
    days = deducted_days(db, organization_id, employee, records, start, end)
    if not days:
        return 0, 0, 0, 0
    if decisions is None:
        decisions = _decisions(db, organization_id, [employee.id], start, end)
    half = sum(1 for _r, res, _w, _h in days if res == calc.HALF)
    below = sum(1 for _r, res, _w, _h in days if res == calc.BELOW_MINIMUM)
    overridden = sum(1 for r, _res, _w, _h in days if (employee.id, r.date) in decisions)
    incomplete = sum(1 for r, res, _w, _h in days if res == calc.INCOMPLETE and (employee.id, r.date) not in decisions)
    return half, below, overridden, incomplete


def run_note(half: int, below: int, overridden: int = 0, incomplete: int = 0) -> Optional[str]:
    """The run review's line for one employee: the days deducted from the hours worked, or None when there are none."""
    paid_in_full = (f"{incomplete} day{'s' if incomplete != 1 else ''} with a missing clock time not deducted: decide "
                    f"{'them' if incomplete != 1 else 'it'} in Attendance > Day overrides." if incomplete else "")
    if not half and not below:
        return paid_in_full or None
    parts = []
    if half:
        parts.append(f"{half} half day{'s' if half != 1 else ''}")
    if below:
        parts.append(f"{below} day{'s' if below != 1 else ''} below the half-day hours")
    text = "Deducted from hours worked: " + " and ".join(parts) + "."
    if overridden:
        text += f" {overridden} changed by an admin in Attendance > Day overrides."
    if paid_in_full:
        text += " " + paid_in_full
    return text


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
    """Day overrides: every day in [start, end] the rule deducted (half day / below the minimum) for the org's active employees (or
    `employee_ids`), with the automatic result, the admin's override (if any) and whether it is locked."""
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll import attendance_calc as calc
    from app.modules.payroll.models import PayrollEmployee
    q = organization_scoped(db, PayrollEmployee, organization_id).filter(PayrollEmployee.status == "Active")
    if employee_ids:
        q = q.filter(PayrollEmployee.id.in_([int(i) for i in employee_ids]))
    employees = q.order_by(PayrollEmployee.name).all()
    records = _records_by_employee(db, organization_id, [e.id for e in employees], start, end)
    decisions = _decisions(db, organization_id, [e.id for e in employees], start, end)
    ids, items = set(), []
    for emp in employees:
        for r, result, worked, hours in deducted_days(db, organization_id, emp, records.get(emp.id, []), start, end):
            row = decisions.get((emp.id, r.date))
            items.append({"employeeId": emp.id, "employeeName": emp.name, "employeeCode": emp.employee_code,
                          "country": (emp.country_code or "").upper() or None, "category": _category_key(emp.employment_type),
                          "date": r.date.isoformat(), "workedMinutes": worked, "minimumMinutes": int(hours.get("minimumMinutes") or 0),
                          "expectedMinutes": int(hours.get("expectedMinutes") or 0), "graceMinutes": int(hours.get("graceMinutes") or 0),
                          "halfDayTick": bool(getattr(r, "is_half_day", False)), "result": result,
                          "missingClock": calc.missing_clock(r) if result == calc.INCOMPLETE else None,
                          "checkIn": getattr(r, "check_in", None), "checkOut": getattr(r, "check_out", None),
                          "unpaidDays": calc.RESULT_UNPAID_HALVES[result] / 2, "rule": calc.day_rule_text(hours),
                          "choice": row.choice if row else None, "reason": row.reason if row else None, "locked": False})
            ids.add(emp.id)
    locked = _locked_days(db, organization_id, ids, start, end) if ids else set()
    for it in items:
        it["locked"] = (it["employeeId"], date.fromisoformat(it["date"])) in locked
    incomplete = sum(1 for it in items if it["result"] == calc.INCOMPLETE and not it["choice"])
    return {"items": items, "pending": incomplete, "incomplete": incomplete, "choiceRequired": incomplete > 0}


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
    _check_day_kinds(db, organization_id, parsed, lo, hi)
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


def _check_day_kinds(db: Session, organization_id: int, parsed: list, lo: date, hi: date) -> None:
    """Full / Half / Unpaid never for work on a public holiday or weekly off: it is never deducted (its pay is set in bulk attendance)."""
    from app.core.exceptions import BadRequestException
    records = _records_by_employee(db, organization_id, {p[0].id for p in parsed}, lo, hi)
    for emp, work_date, choice, _why in parsed:
        if choice is None:
            continue
        if any(r.date == work_date for r, _k, _w in off_day_work(db, organization_id, emp, records.get(emp.id, []), lo, hi)):
            raise BadRequestException(f"Work on a public holiday or weekly off is never deducted ({emp.name} {work_date.isoformat()}). "
                                      "Set Normal / OT - Full day / OT - Half day for it in Attendance (bulk entry, clock in/out or Summary).")


def pending_for_run(db: Session, run) -> list:
    """Retired 2026-12-31: every deducted day already has a result (the rule, or the admin's override), so nothing waits for a
    choice and Approve is never held. Always []."""
    return []
