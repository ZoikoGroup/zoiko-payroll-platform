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
absent and never deducted. Day overrides lists them with a choice: "normal" = paid as a normal working day (nothing extra; only hours
past the normal day follow the usual overtime rule) or "overtime" = every hour that day is overtime at the policy's rate (the choice is
the approval). A day nobody decided follows the Policy default (overtime rule holiday_work_pay, "normal" unless changed). With overtime
off in the Policy such work is always a normal day. Where the country's law sets a holiday rate (ZA, AE) that rate applies, no choice.
"""
from __future__ import annotations

from datetime import date
from typing import Iterable, Optional

from sqlalchemy.orm import Session

CHOICES = ("full", "half", "unpaid")
CHOICE_HALVES = {"full": 0, "half": 1, "unpaid": 2}      # unpaid days are counted in half days (service._count_unpaid_leave_days)
HOLIDAY_CHOICES = ("normal", "overtime")                 # work on a public holiday / weekly off (Bug 3)
LEGAL_HOLIDAY_RATE_COUNTRIES = ("ZA", "AE")              # the country pack pays holiday / rest-day work at its legal rate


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


def holiday_work_setting(db: Session, organization_id: int) -> tuple:
    """(overtime enabled in the Policy, Policy default for holiday work: "normal" / "overtime")."""
    row = getattr(_policy(db, organization_id), "overtime_rule", None)
    return bool(getattr(row, "enabled", False)), (getattr(row, "holiday_work_pay", None) or "normal")


def holiday_paid_as(choice: Optional[str], default: str, overtime_enabled: bool, legal_rate: bool) -> str:
    """How one holiday / off-day work day is paid: "legal" (the country's holiday rate), "overtime" or "normal"."""
    if legal_rate:
        return "legal"
    if not overtime_enabled:
        return "normal"
    return choice if choice in HOLIDAY_CHOICES else default


def holiday_work_note(db: Session, organization_id: int, employee, records: Iterable, start: date, end: date) -> Optional[str]:
    """The run review's line for holiday / off-day work, or None when there was none. E.g. "Holiday / off-day work: 1 day (8 h), paid as
    overtime." The overtime amount itself is on the overtime line."""
    days = off_day_work(db, organization_id, employee, records, start, end)
    if not days:
        return None
    enabled, default = holiday_work_setting(db, organization_id)
    legal = _employee_country(db, organization_id, employee) in LEGAL_HOLIDAY_RATE_COUNTRIES
    decisions = _decisions(db, organization_id, [employee.id], start, end)
    groups: dict = {}
    undecided = 0
    for r, _kind, worked in days:
        row = decisions.get((employee.id, r.date))
        choice = row.choice if row is not None and row.choice in HOLIDAY_CHOICES else None
        if choice is None and not legal:
            undecided += 1
        paid = holiday_paid_as(choice, default, enabled, legal)
        n, m = groups.get(paid, (0, 0))
        groups[paid] = (n + 1, m + (worked or 0))
    words = {"overtime": "paid as overtime", "normal": "paid as a normal working day (nothing extra)",
             "legal": "paid at the country's legal holiday rate"}
    parts = [f"{n} day{'s' if n != 1 else ''} ({_hm(m)}) {words[paid]}" for paid, (n, m) in groups.items()]
    text = "Holiday / off-day work: " + "; ".join(parts) + "."
    if undecided:
        text += (f" {undecided} not decided in Attendance > Day overrides: the Policy default "
                 f"({'Overtime' if enabled and default == 'overtime' else 'Normal working day'}) was used.")
    return text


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
    ot_enabled, ot_default = holiday_work_setting(db, organization_id)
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
        legal = _employee_country(db, organization_id, emp) in LEGAL_HOLIDAY_RATE_COUNTRIES
        for r, kind, worked in off_day_work(db, organization_id, emp, records.get(emp.id, []), start, end):
            row = decisions.get((emp.id, r.date))
            choice = row.choice if row is not None and row.choice in HOLIDAY_CHOICES else None
            items.append({"employeeId": emp.id, "employeeName": emp.name, "employeeCode": emp.employee_code,
                          "country": (emp.country_code or "").upper() or None, "category": _category_key(emp.employment_type),
                          "date": r.date.isoformat(), "workedMinutes": worked, "result": "holiday_work", "dayKind": kind,
                          "legalRate": legal, "paidAs": holiday_paid_as(choice, ot_default, ot_enabled, legal),
                          "unpaidDays": 0, "choice": choice, "reason": row.reason if choice else None, "locked": False})
            ids.add(emp.id)
    locked = _locked_days(db, organization_id, ids, start, end) if ids else set()
    for it in items:
        it["locked"] = (it["employeeId"], date.fromisoformat(it["date"])) in locked
    incomplete = sum(1 for it in items if it["result"] == calc.INCOMPLETE and not it["choice"])
    holiday = [it for it in items if it["result"] == "holiday_work"]
    return {"items": items, "pending": incomplete, "incomplete": incomplete, "choiceRequired": incomplete > 0,
            "holidayWork": len(holiday), "holidayWorkUndecided": sum(1 for it in holiday if not it["choice"] and not it["legalRate"]),
            "holidayWorkDefault": ot_default, "overtimeEnabled": ot_enabled}


def decide_short_days(db: Session, organization_id: int, actor_id: Optional[int], decisions: list, reason: Optional[str] = None) -> dict:
    """Save a choice per short day. A day inside a locked run is refused (nothing is saved). An empty choice clears the decision."""
    from app.core.authz.scopes import organization_scoped
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollEmployee
    from app.modules.payroll.policy.models import PayrollShortDayDecision

    parsed = []
    for d in decisions or []:
        choice = (str(d.get("choice")).strip().lower() if d.get("choice") not in (None, "") else None)
        if choice is not None and choice not in CHOICES + HOLIDAY_CHOICES:
            raise BadRequestException("choice must be 'full', 'half', 'unpaid', 'normal' or 'overtime'.")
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
    """Normal / Overtime only for work on a public holiday or weekly off; Full / Half / Unpaid never for such a day (it is never deducted)."""
    from app.core.exceptions import BadRequestException
    ot_enabled, _default = holiday_work_setting(db, organization_id)
    records = _records_by_employee(db, organization_id, {p[0].id for p in parsed}, lo, hi)
    for emp, work_date, choice, _why in parsed:
        if choice is None:
            continue
        label = f"{emp.name} {work_date.isoformat()}"
        worked_off_day = any(r.date == work_date for r, _k, _w in off_day_work(db, organization_id, emp, records.get(emp.id, []), lo, hi))
        if choice in HOLIDAY_CHOICES:
            if not worked_off_day:
                raise BadRequestException(f"Normal working day / Overtime is only for work on a public holiday or weekly off ({label}).")
            if _employee_country(db, organization_id, emp) in LEGAL_HOLIDAY_RATE_COUNTRIES:
                raise BadRequestException(f"Holiday work in this country is paid at the legal holiday rate, so there is no choice ({label}).")
            if choice == "overtime" and not ot_enabled:
                raise BadRequestException("Turn on overtime in Policy to pay holiday work as overtime.")
        elif worked_off_day:
            raise BadRequestException(f"Work on a public holiday or weekly off is never deducted: choose Normal working day or Overtime ({label}).")


def pending_for_run(db: Session, run) -> list:
    """Retired 2026-12-31: every deducted day already has a result (the rule, or the admin's override), so nothing waits for a
    choice and Approve is never held. Always []."""
    return []
