"""Attendance preview (Bulk and Upload Sheet, before saving) and the Summary grid with its PDF. Read-only: nothing here writes attendance.

Codes, hours and totals come from attendance_calc and overtime from overtime.overtime_units (the same calls payroll makes), so Bulk, Upload
Sheet, Summary and the payslip agree for the same input."""
import io
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.core.authz.scopes import organization_scoped
from app.core.exceptions import BadRequestException, ForbiddenException
from app.core.search import employee_search_columns, search_filter
from app.modules.payroll import attendance_calc as calc
from app.modules.payroll import overtime as O
from app.modules.payroll import overtime_service
from app.modules.payroll.models import EmployeeStatus, PayrollAttendanceRecord, PayrollEmployee, PayrollHoliday

MAX_GRID_DAYS = 92
MAX_PDF_EMPLOYEES = 1000
NOT_RECORDED = "NR"          # a past working day without a record; not a saved code, so it is counted beside the codes
OVERTIME = "OT"
STATUS_FILTERS = (*calc.CODES, NOT_RECORDED, OVERTIME)
STATUS_GROUPS = {"PRESENT": ("P", "HD"), "LEAVE": ("L", "UL"), "OFFDAY": ("HW", "WW")}      # a card's group of codes
_STATUSES = ("present", "absent", "leave")


def _days(start: date, end: date) -> List[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


class _Rules:
    """The organization's policy, calendar and overtime rules for one request, looked up once per country and category."""

    def __init__(self, db: Session, organization_id: int, start: date, end: date):
        from app.modules.payroll import service
        from app.modules.payroll.policy.service import get_active_policy
        self.db, self.organization_id, self.start, self.end = db, organization_id, start, end
        db.info.pop("_overtime_ctx", None)      # keyed by object id: never reuse an entry left by an earlier call on this session
        self.policy = get_active_policy(db, organization_id)
        self.categories = {c.category: c for c in (self.policy.employee_categories or [])}
        self.settings = service._attendance_policy_settings(db, organization_id)
        self.weekly_off = self.settings["weeklyOffDays"]       # the organization's (grid header); per employee use off_days()
        self.holidays = service._holiday_countries(db, organization_id, start, end)
        self.org_country = (service._resolve_org_country(db, organization_id) or "").strip().upper()
        self.today = service._org_today(db, organization_id)
        self._packs: Dict[str, dict] = {}
        self._calendars: Dict[str, tuple] = {}
        self._rules: Dict[tuple, dict] = {}
        self._working: Dict[tuple, int] = {}

    def country(self, employee) -> str:
        return (employee.country_code or self.org_country or "").strip().upper()

    def off_days(self, employee) -> List[int]:
        from app.modules.payroll import service
        return service._weekly_off_for(self.settings, self.country(employee))

    def category(self, employee):
        return self.categories.get(calc.category_key(employee.employment_type))

    def employed(self, employee, day: date) -> bool:
        return not ((employee.date_of_joining and day < employee.date_of_joining) or (employee.date_of_leaving and day > employee.date_of_leaving))

    def working_days(self, employee, start: date, end: date) -> int:
        start = max(start, employee.date_of_joining or start)
        end = min(end, employee.date_of_leaving or end)
        key = (self.country(employee), start, end)
        if key not in self._working:
            self._working[key] = len(calc.working_days(start, end, self.off_days(employee), key[0], self.holidays))
        return self._working[key]

    def _pack(self, country: str) -> dict:
        if country not in self._packs:
            self._packs[country] = overtime_service._pack_rate_map(self.db, country, self.end)
        return self._packs[country]

    def overtime(self, employee) -> dict:
        """{state, rule, context, reason}: state is OFF, COUNTRY_MANAGED (that country's engine owns overtime), RULE_NOT_CONFIGURED or ON."""
        country = self.country(employee)
        key = (country, calc.category_key(employee.employment_type))
        if key not in self._rules:
            out = {"state": "OFF", "rule": None, "context": None, "reason": None}
            if country in O.COUNTRY_MANAGED:
                out["state"] = "COUNTRY_MANAGED"
            elif country:
                pack = self._pack(country)
                context = overtime_service._policy_context(self.db, self.organization_id, country, pack)
                if context["enabled"]:
                    rule = overtime_service.rule_for(self.db, self.organization_id, country, pack, employee.employment_type)
                    out = {"state": "ON" if rule["configured"] else "RULE_NOT_CONFIGURED", "rule": rule, "context": context,
                           "reason": rule.get("reason")}
            self._rules[key] = out
        return self._rules[key]

    def standard_day_minutes(self, employee) -> int:
        from app.modules.payroll.standard_hours import resolve_standard_day
        country = self.country(employee)
        return resolve_standard_day(self.policy.standard_day_minutes, country, O.pack_values(self._pack(country) if country else {}))["minutes"]

    def hours(self, employee) -> dict:
        """{source, expectedMinutes, minimumMinutes, graceMinutes}: the Working hours switch (standard day or the category's hours)."""
        from app.modules.payroll.standard_hours import working_hours_for
        return working_hours_for(self.policy, self.category(employee), self.standard_day_minutes(employee))

    def describe(self, employee) -> dict:
        """The rule applied to this employee, for the screen."""
        ot = self.overtime(employee)
        overtime = {"state": ot["state"], "reason": ot["reason"]}
        if ot["state"] == "ON":
            rule, context = ot["rule"], ot["context"]
            overtime.update({
                "basis": rule["basis"], "dailyThresholdMinutes": rule["dailyThresholdMin"], "weeklyThresholdMinutes": rule["weeklyThresholdMin"],
                "minimumMinutes": context["minimum"], "approvalRequired": context["approvalRequired"],
                "thresholdLabel": rule.get("thresholdLabel"),       # where overtime starts: standard day / category hours / country law
                "rateSource": "country law" if rule["mode"] == "statutory" else "organisation", "currency": rule.get("currency"),
                **({"multiplier": str(rule["tier1Multiplier"])} if rule["mode"] == "statutory"
                   else {"hourlyRate": str(rule["hourlyRate"])})})
        hours = self.hours(employee)
        return {"country": self.country(employee) or None, "category": calc.category_key(employee.employment_type),
                "standardDayMinutes": self.standard_day_minutes(employee), "hoursSource": hours["source"],
                "expectedMinutes": hours["expectedMinutes"], "minimumMinutes": hours["minimumMinutes"], "graceMinutes": hours["graceMinutes"],
                "overtime": overtime}

    def overtime_by_day(self, employee, records: Iterable, start: date, end: date, show_on: set) -> Dict[date, dict]:
        """{day: {minutes, units, premium}} from the same calculation payroll uses. Overtime counted per week is shown once, on the last
        worked day of that week in `show_on` (the week's Sunday when there is none)."""
        ot = self.overtime(employee)
        if ot["state"] != "ON":
            return {}
        country = self.country(employee)
        if country not in self._calendars:
            self._calendars[country] = overtime_service._calendar_inputs(
                self.db, self.organization_id, country, self.policy, O.monday_of(self.start), self.end)
        off, holidays = self._calendars[country]
        records = list(records)
        worked = {r.date for r in records if O.worked_minutes(r)}
        out: Dict[date, dict] = {}
        for unit in O.overtime_units(records, ot["rule"], ot["context"]["minimum"], start, end, off, holidays):
            day = date.fromisoformat(unit["key"])
            if unit["unit"] == "week":
                week = [day + timedelta(days=i) for i in range(7)]
                day = max((d for d in week if d in worked and d in show_on), default=week[-1])
            minutes = unit["tier1Minutes"] + unit["tier2Minutes"]
            entry = out.setdefault(day, {"minutes": 0, "units": [], "premium": None})
            entry["minutes"] += minutes
            entry["units"].append({"unit": unit["unit"], "key": unit["key"], "minutes": minutes})
            entry["premium"] = entry["premium"] or unit.get("premium")
        return out


def _records(db: Session, organization_id: int, employee_ids, start: date, end: date) -> Dict[int, list]:
    out: Dict[int, list] = {}
    ids = list(set(employee_ids))
    if not ids:
        return out
    for r in (db.query(PayrollAttendanceRecord)
              .filter(PayrollAttendanceRecord.organization_id == organization_id, PayrollAttendanceRecord.employee_id.in_(ids),
                      PayrollAttendanceRecord.date >= start, PayrollAttendanceRecord.date <= end)
              .order_by(PayrollAttendanceRecord.date, PayrollAttendanceRecord.id).all()):
        out.setdefault(r.employee_id, []).append(r)
    return out


def _hours_text(minutes: int) -> str:
    text = str((Decimal(minutes) / 60).quantize(Decimal("0.01")))
    return text.rstrip("0").rstrip(".")


# ── Preview ──────────────────────────────────────────────────────────────

def _hours_problem(value) -> Optional[str]:
    """Why these hours can't be used, or None. Blank is fine (nothing was entered)."""
    if value in (None, ""):
        return None
    try:
        if 0 <= Decimal(str(value).strip()) <= 24:
            return None
    except ArithmeticError:
        pass
    return f"\"{value}\" is not a number of hours from 0 to 24."


def _off_day_ot_blocked(db: Session, organization_id: int, emp) -> Optional[str]:
    """Why OT - Full / Half day can't be chosen for this employee's holiday / weekly-off work (Bug 3), or None when it can."""
    from app.modules.payroll import short_days
    return short_days.off_day_ot_blocked(db, organization_id, emp)


def _with_decisions(units: List[dict], employee_id: int, approvals: dict, needs_approval: bool) -> List[dict]:
    """Each overtime unit with its approval state and the minutes already approved for it."""
    out = []
    for unit in units:
        decision = approvals.get((employee_id, unit["unit"], unit["key"]))
        out.append({**unit, "status": (decision.status if decision else "pending") if needs_approval else "not_required",
                    "approvedMinutes": int(decision.approved_minutes or 0) if decision else 0})
    return out


def preview_attendance(db: Session, data, organization_id: int) -> dict:
    """What saving these rows would store, without saving: {rows, employees, totals, errors, canSave}. An error with blocking=True makes the save
    refuse everything (future date, locked payroll run); any other error only concerns its own row."""
    from app.modules.payroll import service
    from app.modules.payroll.policy.service import ATTENDANCE_SOURCE_DISABLED_MESSAGE, attendance_source_enabled
    if not attendance_source_enabled(db, organization_id, data.source):
        raise ForbiddenException(ATTENDANCE_SOURCE_DISABLED_MESSAGE[data.source])

    today = service._org_today(db, organization_id)
    errors: List[dict] = []
    by_employee: Dict[int, Dict[date, dict]] = {}       # employee id -> day -> {row, values, hoursFromClock, action}

    def error(row: int, field: str, reason: str, blocking: bool = False):
        errors.append({"row": row, "field": field, "reason": reason, "blocking": blocking})

    for index, values, skipped in service._resolve_attendance_rows(db, data.records, organization_id):
        if skipped is not None:
            error(index, "employee", skipped["reason"])
            continue
        emp_id, day, before = values.pop("employee_id"), values.pop("date_val"), len(errors)
        if day > today:
            error(index, "date", f"Attendance can't be recorded for a future date ({day.isoformat()}).", blocking=True)
        if values["status"] not in _STATUSES:
            error(index, "status", f"\"{values['status']}\" is not a status. Use present, absent or leave.")
        problem = _hours_problem(values["hours"])
        if problem:
            error(index, "hours", problem)
        first = by_employee.get(emp_id, {}).get(day)
        if first:
            error(index, "date", f"Row {first['row'] + 1} already has this employee on {day.isoformat()}.")
        if len(errors) > before:
            continue
        from_clock = False
        if values["hours"] in (None, "") and values["status"] == "present":
            worked = calc.worked_from_clock(values["check_in"], values["check_out"], data.records[index].breakMinutes)
            if worked:
                values["hours"], from_clock = _hours_text(worked), True
        by_employee.setdefault(emp_id, {})[day] = {"row": index, "values": values, "hoursFromClock": from_clock}

    rows: List[dict] = []
    summary: List[dict] = []
    warnings: List[dict] = []          # never block the save (Bug 2: a missing clock time is saved as Incomplete)
    totals = calc.empty_totals()
    if by_employee:
        all_days = [d for plans in by_employee.values() for d in plans]
        start, end = min(all_days), max(all_days)
        # Overtime counted per week needs the whole week around the rows.
        week_start, week_end = O.monday_of(start), O.monday_of(end) + timedelta(days=6)
        # Working days are counted over the chosen period (the screen may send the rows in several requests), else over the rows' own days.
        count_from, count_to = min(getattr(data, "periodStart", None) or start, start), max(getattr(data, "periodEnd", None) or end, end)
        rules = _Rules(db, organization_id, min(week_start, count_from), max(week_end, count_to))
        approvals = _approvals(db, organization_id, week_start, week_end)
        employees = organization_scoped(db, PayrollEmployee, organization_id).filter(
            PayrollEmployee.id.in_(list(by_employee))).order_by(PayrollEmployee.name, PayrollEmployee.id).all()
        saved = _records(db, organization_id, by_employee, week_start, week_end)
        locked = service._attendance_runs_covering(db, organization_id, by_employee, start, end, service._ATTENDANCE_LOCKED_RUN_STATUSES)

        for emp in employees:
            plans = by_employee[emp.id]
            existing = {r.date: r for r in saved.get(emp.id, [])}
            after = {d: r for d, r in existing.items() if d <= today}                  # the days as they would be after the save
            for day, plan in plans.items():
                old, values = existing.get(day), plan["values"]
                if old is not None and data.mode == "fill_empty":
                    plan["action"] = "kept"
                    continue
                plan["action"] = "create" if old is None else "update" if service._attendance_changed(old, values) else "same"
                after[day] = SimpleNamespace(**{"date": day, "overtime_minutes": getattr(old, "overtime_minutes", None),
                                                 "off_day_pay": getattr(old, "off_day_pay", None) or "normal", **values})
                run = next((r for r in locked if emp.id in r["employeeIds"] and r["periodStart"] <= day <= r["periodEnd"]), None)
                if run and plan["action"] != "same":
                    error(plan["row"], "date", service._locked_run_message([{**run, "employeeIds": [emp.id]}]), blocking=True)
            overtime = rules.overtime_by_day(emp, after.values(), week_start, week_end, set(plans))
            emp_totals, country, category = calc.empty_totals(), rules.country(emp), rules.category(emp)
            hours = rules.hours(emp)
            needs_approval = bool((rules.overtime(emp)["context"] or {}).get("approvalRequired"))
            for day, plan in sorted(plans.items()):
                record, extra = after[day], overtime.get(day) or {}
                cell = calc.day_cell(record, day, category=category, weekly_off=rules.off_days(emp),
                                     holiday=calc.is_holiday(day, country, rules.holidays), today=today, hours=hours)
                cell["overtimeMinutes"] = extra.get("minutes", 0)
                calc.add_cell(emp_totals, cell)
                calc.add_cell(totals, cell)
                if cell.get("missingClock"):
                    warnings.append({"row": plan["row"], "employeeId": emp.id, "date": day.isoformat(), "field": cell["missingClock"],
                                     "reason": f"{emp.name}, {day.isoformat()}: {calc.MISSING_CLOCK_TEXT[cell['missingClock']].lower()}. Saved as "
                                               "Incomplete: enter the time, or decide the day in Attendance > Day overrides. Payroll won't "
                                               "generate until then."})
                rows.append({"row": plan["row"], "employeeId": emp.id, "date": day.isoformat(), "action": plan["action"], "hours": record.hours,
                             "hoursFromClock": plan["hoursFromClock"], "overtimeOverrideMinutes": record.overtime_minutes,
                             "offDayPay": (getattr(record, "off_day_pay", None) or "normal") if cell.get("offDayWork") else None,
                             "overtimeUnits": _with_decisions(extra.get("units", []), emp.id, approvals, needs_approval),
                             "overtimePremium": extra.get("premium"), **cell})
            rule, working = rules.describe(emp), rules.working_days(emp, count_from, count_to)
            summary.append({"employeeId": emp.id, "name": emp.name, "employeeCode": emp.employee_code, "days": len(plans), "workingDays": working,
                            "standardMinutes": working * rule["standardDayMinutes"], "expectedMinutes": working * rule["expectedMinutes"],
                            "totals": emp_totals, "rule": rule, "offDayOtBlocked": _off_day_ot_blocked(db, organization_id, emp)})
        rows.sort(key=lambda r: r["row"])
    errors.sort(key=lambda e: e["row"])
    warnings.sort(key=lambda w: w["row"])
    return {"rows": rows, "employees": summary, "totals": {**totals, "employees": len(summary), "days": len(rows)}, "errors": errors,
            "warnings": warnings, "canSave": bool(rows) and not any(e["blocking"] for e in errors)}


# ── Summary grid ─────────────────────────────────────────────────────────

def _grid_employees(db: Session, organization_id: int, start: date, end: date, *, employee_ids=None, search=None, department=None, country=None,
                    employment_type=None) -> list:
    """Active employees employed in the range, plus anyone (any status) with a record in it, so a leaver's past days stay visible."""
    from app.modules.payroll import service
    query = organization_scoped(db, PayrollEmployee, organization_id).filter(search_filter(search, *employee_search_columns(PayrollEmployee)))
    if employee_ids is not None:
        query = query.filter(PayrollEmployee.id.in_(employee_ids))
    if department:
        query = query.filter(PayrollEmployee.department == department)
    in_country = service._employee_ids_in_country(db, organization_id, country)
    if in_country is not None:
        query = query.filter(PayrollEmployee.id.in_(in_country))
    recorded = {i for (i,) in db.query(PayrollAttendanceRecord.employee_id).filter(
        PayrollAttendanceRecord.organization_id == organization_id,
        PayrollAttendanceRecord.date >= start, PayrollAttendanceRecord.date <= end).distinct()}
    wanted_type = calc.category_key(employment_type) if employment_type else None

    def included(e) -> bool:
        if wanted_type and calc.category_key(e.employment_type) != wanted_type:
            return False
        return e.id in recorded or (e.status == EmployeeStatus.ACTIVE.value and not (e.date_of_joining and e.date_of_joining > end)
                                    and not (e.date_of_leaving and e.date_of_leaving < start))
    return [e for e in query.order_by(PayrollEmployee.name, PayrollEmployee.id).all() if included(e)]


def _approvals(db: Session, organization_id: int, start: date, end: date) -> dict:
    from app.modules.payroll.policy.models import PayrollOvertimeApproval
    return {(r.employee_id, r.unit, r.unit_key.isoformat()): r for r in db.query(PayrollOvertimeApproval).filter(
        PayrollOvertimeApproval.organization_id == organization_id,
        PayrollOvertimeApproval.unit_key >= O.monday_of(start), PayrollOvertimeApproval.unit_key <= end).all()}


def _new_totals() -> dict:
    return {**calc.empty_totals(), NOT_RECORDED: 0}


def _add(totals: dict, cell: dict) -> None:
    calc.add_cell(totals, cell)
    totals[NOT_RECORDED] += cell["notRecorded"]


def _build_grid(db: Session, organization_id: int, start: date, end: date, *, status: Optional[str] = None, **filters) -> dict:
    """Every matching employee's row plus the day and grand totals. Paging happens after this, so the totals never depend on the page."""
    if end < start:
        raise BadRequestException("The end date can't be before the start date.")
    if (end - start).days + 1 > MAX_GRID_DAYS:
        raise BadRequestException(f"Choose a range of at most {MAX_GRID_DAYS} days.")
    status = (status or "").strip().upper() or None
    if status and status not in STATUS_FILTERS and status not in STATUS_GROUPS:
        raise BadRequestException(f"status must be one of {', '.join((*STATUS_FILTERS, *STATUS_GROUPS))}.")
    counted = STATUS_GROUPS.get(status) or (("overtimeMinutes",) if status == OVERTIME else (status,))

    rules = _Rules(db, organization_id, start, end)
    employees = _grid_employees(db, organization_id, start, end, **filters)
    # Nothing after today is counted, even if an old row exists. A week that began before the range still needs its first days for overtime.
    fetched = _records(db, organization_id, [e.id for e in employees], O.monday_of(start), min(end, rules.today))
    approvals = _approvals(db, organization_id, start, end)
    days = _days(start, end)
    past = {d for d in days if d <= rules.today}
    day_totals = {d: _new_totals() for d in days}
    grand = {**_new_totals(), "workingDays": 0, "expectedMinutes": 0}
    rows = []
    for emp in employees:
        country, category = rules.country(emp), rules.category(emp)
        hours = rules.hours(emp)
        records = fetched.get(emp.id, [])
        by_day = {r.date: r for r in records}
        overtime = rules.overtime_by_day(emp, records, start, end, past)
        needs_approval = bool((rules.overtime(emp)["context"] or {}).get("approvalRequired"))
        totals, cells = _new_totals(), []
        for day in days:
            record, employed, extra = by_day.get(day), rules.employed(emp, day), overtime.get(day)
            cell = calc.day_cell(record, day, category=category, weekly_off=rules.off_days(emp), holiday=calc.is_holiday(day, country, rules.holidays),
                                 today=rules.today, employed=employed, hours=hours)
            cell["overtimeMinutes"] = extra["minutes"] if extra else 0
            cell["notRecorded"] = not cell["code"] and employed and day in past
            if extra:
                cell["overtimePremium"] = extra["premium"]
                cell["overtimeUnits"] = _with_decisions(extra["units"], emp.id, approvals, needs_approval)
            if record is not None:
                cell["record"] = {"id": record.id, "status": record.status, "checkIn": record.check_in, "checkOut": record.check_out,
                                  "hours": record.hours, "overtimeMinutes": record.overtime_minutes, "notes": record.notes,
                                  "offDayPay": getattr(record, "off_day_pay", None) or "normal"}
                # Extra pay saved on the day: an edit from the grid sends it back, so it is never lost. Left out when there is none.
                cell["record"].update({key: str(value) for key, value in (
                    ("rewards", record.rewards), ("bonus", record.bonus), ("otherCompensation", record.other_compensation)) if value})
            _add(totals, cell)
            cells.append(cell)
        if status and not any(totals[key] for key in counted):
            continue
        for day, cell in zip(days, cells):
            _add(day_totals[day], cell)
            _add(grand, cell)
        working = rules.working_days(emp, start, end)
        expected = working * hours["expectedMinutes"]
        grand["workingDays"] += working
        grand["expectedMinutes"] += expected
        rows.append({"employee": emp, "totals": totals, "cells": cells, "working": working, "expected": expected})

    names: Dict[date, list] = {}
    for h in db.query(PayrollHoliday).filter(PayrollHoliday.organization_id == organization_id, PayrollHoliday.date >= start,
                                             PayrollHoliday.date <= end).order_by(PayrollHoliday.country).all():
        names.setdefault(h.date, []).append({"name": h.name, "country": h.country})
    # Header shading: the weekend of the employees shown when they share one country (Saudi Arabia: Fri+Sat), else the organization's.
    countries = {rules.country(emp) for emp in employees}
    header_off = rules.off_days(employees[0]) if len(countries) == 1 else rules.weekly_off
    return {"rules": rules, "rows": rows, "grand": grand,
            "days": [{"date": d.isoformat(), "weeklyOff": d.weekday() in header_off, "future": d > rules.today,
                      "holidays": names.get(d, []), "totals": day_totals[d]} for d in days]}


def attendance_grid(db: Session, organization_id: int, start: date, end: date, *, page: int = 1, page_size: int = 50, **filters) -> dict:
    """One page of employees x days with row, day and grand totals. Day and grand totals cover every matching employee, not just the page.
    filters: status, employee_ids, search, department, country, employment_type."""
    grid = _build_grid(db, organization_id, start, end, **filters)
    rules, total = grid["rules"], len(grid["rows"])
    items = []
    for row in grid["rows"][(page - 1) * page_size: page * page_size]:
        emp = row["employee"]
        rule = rules.describe(emp)
        items.append({"employeeId": emp.id, "name": emp.name, "employeeCode": emp.employee_code, "department": emp.department,
                      "designation": emp.designation, "employmentType": emp.employment_type, "country": rule["country"],
                      "workingDays": row["working"], "expectedMinutes": row["expected"], "rule": rule,
                      "totals": row["totals"], "cells": row["cells"], "offDayOtBlocked": _off_day_ot_blocked(db, organization_id, emp)})
    return {"startDate": start.isoformat(), "endDate": end.isoformat(), "today": rules.today.isoformat(), "days": grid["days"], "items": items,
            "totals": {**grid["grand"], "employees": total}, "total": total, "page": page, "pageSize": page_size,
            "hasMore": page * page_size < total}


# ── PDF ──────────────────────────────────────────────────────────────────

_PDF_LEGEND = ("P full day, HD half day (half-day hours to under expected hours), A absent or under the half-day hours, IN incomplete (a clock time missing), L leave not deducted, UL unpaid leave, H holiday, WO weekly off, "
               "HW worked on a holiday, WW worked on a weekly off, NR not recorded, + overtime that day")


# Full names of the totals columns: calc.CODES, then not recorded, hours and overtime.
_PDF_TOTAL_HEADERS = ("Present", "Half day", "Absent", "Incomplete", "Leave", "Unpaid leave", "Holiday", "Weekly off", "Holiday work",
                      "Weekly-off work", "Not recorded", "Hours worked", "Overtime hours")


def attendance_grid_pdf(db: Session, organization_id: int, start: date, end: date, **filters) -> bytes:
    """The same grid as the screen for every matching employee, 31 days per table, totals beside the last one."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app.modules.organizations.models import Organization
    from app.modules.payroll.pdf_fonts import needs_unicode, unicode_font

    grid = _build_grid(db, organization_id, start, end, **filters)
    rows, days = grid["rows"], grid["days"]
    if len(rows) > MAX_PDF_EMPLOYEES:
        raise BadRequestException(f"This PDF would hold {len(rows)} employees. Narrow the filters to {MAX_PDF_EMPLOYEES} or fewer.")
    company = db.query(Organization.organization_name).filter(Organization.id == organization_id).scalar() or ""
    fonts = unicode_font() if needs_unicode([company] + [r["employee"].name for r in rows]) else None
    regular, bold = fonts or ("Helvetica", "Helvetica-Bold")
    small = ParagraphStyle("cell", fontName=regular, fontSize=6.5, leading=7.5)
    text = ParagraphStyle("text", fontName=regular, fontSize=8, leading=11)
    title = ParagraphStyle("title", fontName=bold, fontSize=13, leading=17)

    def counts(t: dict) -> list:
        return [str(t[c]) for c in (*calc.CODES, NOT_RECORDED)] + [_hours_text(t["workedMinutes"]), _hours_text(t["overtimeMinutes"])]

    period = f"{start:%d %b %Y} to {end:%d %b %Y}"
    story = [Paragraph(escape(f"Attendance summary: {company}"), title), Paragraph(escape(f"{period}. Employees: {len(rows)}."), text),
             Paragraph(escape(_PDF_LEGEND), text), Spacer(1, 3 * mm)]
    style = TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("FONTNAME", (0, 0), (-1, -1), regular), ("FONTNAME", (0, 0), (-1, 0), bold),
        ("FONTNAME", (0, -1), (-1, -1), bold), ("FONTSIZE", (0, 0), (-1, -1), 5.5), ("LEADING", (0, 0), (-1, -1), 6.5),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 1), ("RIGHTPADDING", (0, 0), (-1, -1), 1),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8ECF3")), ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F4F6FA"))])
    for first in range(0, len(days), 31):
        chunk = range(first, min(first + 31, len(days)))
        final = chunk[-1] == len(days) - 1
        dates = [date.fromisoformat(days[i]["date"]) for i in chunk]
        table = [[f"{dates[0]:%d %b} to {dates[-1]:%d %b %Y}"] + [f"{d:%d}\n{d:%a}"[:5] for d in dates]]
        for row in rows:
            emp = row["employee"]
            label = escape(emp.name or "") + (f"<br/>{escape(emp.employee_code)}" if emp.employee_code else "")
            table.append([Paragraph(label, small)]
                         + [(c["code"] or (NOT_RECORDED if c["notRecorded"] else "")) + ("+" if c["overtimeMinutes"] else "")
                            for c in (row["cells"][i] for i in chunk)])
        table.append(["Present that day"] + [str(days[i]["totals"]["P"] + days[i]["totals"]["HD"]) for i in chunk])
        widths = [40 * mm] + [5.2 * mm] * len(dates)
        story.append(Table(table, colWidths=widths, style=style, repeatRows=1, hAlign="LEFT"))
        story.append(PageBreak())
    # Totals in their own table, with full column names (the day cells above keep the short codes).
    head = ParagraphStyle("head", fontName=bold, fontSize=6, leading=7, alignment=1)
    totals = [[Paragraph("Totals", head)] + [Paragraph(escape(h), head) for h in _PDF_TOTAL_HEADERS]]
    for row in rows:
        emp = row["employee"]
        label = escape(emp.name or "") + (f"<br/>{escape(emp.employee_code)}" if emp.employee_code else "")
        totals.append([Paragraph(label, small)] + counts(row["totals"]))
    totals.append([f"All {len(rows)}"] + counts(grid["grand"]))
    story.append(Table(totals, colWidths=[40 * mm] + [16.5 * mm] * len(_PDF_TOTAL_HEADERS), style=style, repeatRows=1, hAlign="LEFT"))

    def footer(canvas, doc):
        canvas.setFont(regular, 7)
        canvas.drawRightString(landscape(A4)[0] - 10 * mm, 6 * mm, f"{period}   Page {doc.page}")

    out = io.BytesIO()
    SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=12 * mm,
                      title=f"Attendance summary {period}").build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
