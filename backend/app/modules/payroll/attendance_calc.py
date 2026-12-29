"""One calculation for attendance days: Bulk, Upload Sheet, Records and Summary all read their codes, hours and totals from here.

Pure functions, no database. Nothing here decides pay: payroll keeps counting unpaid days from the saved status / leave type
(service._count_unpaid_leave_days) and overtime from overtime.overtime_units. The codes below describe the same saved record, so the
Summary grid and the payslip agree.

Codes: P present, HD present for less than the category's minimum hours (or saved as a half day), A absent, L leave that is not deducted
(paid / sick / casual / ...), UL unpaid leave, H holiday, WO weekly off, "" no record on a working day, or a future / not-employed day.
"""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Dict, Iterable, List, Optional

CODES = ("P", "HD", "A", "L", "UL", "H", "WO")
_DEFAULT_CATEGORY = "full_time"


def category_key(employment_type: Optional[str]) -> str:
    """'Part-time' -> 'part_time': the Payroll Policy category an employee belongs to (blank = full time)."""
    return (employment_type or _DEFAULT_CATEGORY).strip().lower().replace("-", "_").replace(" ", "_") or _DEFAULT_CATEGORY


def clock_minutes(value: Optional[str]) -> Optional[int]:
    """'09:30' -> 570; None when blank or not a time."""
    try:
        h, m = str(value).strip().split(":")[:2]
        h, m = int(h), int(m)
    except ValueError:
        return None
    return h * 60 + m if 0 <= h <= 23 and 0 <= m <= 59 else None


def worked_from_clock(check_in: Optional[str], check_out: Optional[str], break_minutes: Optional[int]) -> Optional[int]:
    """Minutes between clock-in and clock-out less the break; a clock-out before the clock-in is the next day. None without both times."""
    start, end = clock_minutes(check_in), clock_minutes(check_out)
    if start is None or end is None:
        return None
    span = end - start if end >= start else end - start + 1440
    return max(0, span - max(0, int(break_minutes or 0)))


def hours_to_minutes(hours) -> Optional[int]:
    """'8.5' -> 510; None when blank, zero or not a number."""
    try:
        value = Decimal(str(hours).strip())
    except InvalidOperation:
        return None
    return int((value * 60).to_integral_value()) if value.is_finite() and value > 0 else None


def is_holiday(day: date, country: Optional[str], holiday_countries: Dict[date, set]) -> bool:
    """A holiday counts for employees of its own country, or for everyone when it has no country."""
    countries = holiday_countries.get(day)
    return bool(countries) and ("" in countries or not country or country in countries)


def working_days(start: date, end: date, weekly_off: Iterable[int], country: Optional[str], holiday_countries: Dict[date, set]) -> List[date]:
    """Days from start to end that are neither a weekly off day nor a holiday of `country`."""
    off = set(weekly_off)
    days = (start + timedelta(days=i) for i in range((end - start).days + 1))
    return [d for d in days if d.weekday() not in off and not is_holiday(d, country, holiday_countries)]


def _setting(category, field: str) -> int:
    return int(getattr(category, field, None) or 0)


def category_hours(category) -> dict:
    """{expectedMinutes, minimumMinutes, graceMinutes} straight from a policy category (zeros when there is none)."""
    return {"expectedMinutes": _setting(category, "expected_hours") * 60, "minimumMinutes": _setting(category, "minimum_hours") * 60,
            "graceMinutes": _setting(category, "grace_time_minutes")}


def day_cell(record, day: date, *, category=None, weekly_off: Iterable[int] = (5, 6), holiday: bool = False,
             today: Optional[date] = None, employed: bool = True, hours: Optional[dict] = None) -> dict:
    """{code, workedMinutes, shortMinutes, halfDay, leaveType, onHoliday, onWeeklyOff}. A saved record always wins over a holiday or weekly off,
    so work on such a day still shows as worked (the two flags say which kind of day it was). `hours` is the employee's working hours
    from standard_hours.working_hours_for (the Working hours switch); without it the category's own hours are used."""
    hours = hours or category_hours(category)
    weekly = day.weekday() in set(weekly_off)
    cell = {"code": "", "workedMinutes": 0, "shortMinutes": 0, "halfDay": False, "leaveType": None, "onHoliday": holiday, "onWeeklyOff": weekly}
    if today is not None and day > today:
        return cell
    if record is None:
        if employed:
            cell["code"] = "H" if holiday else "WO" if weekly else ""
        return cell
    status = getattr(record, "status", None) or "present"
    cell["halfDay"] = bool(getattr(record, "is_half_day", False))
    if status == "absent":
        cell["code"] = "A"
    elif status == "leave":
        cell["leaveType"] = getattr(record, "leave_type", None) or "unpaid"      # payroll deducts a blank type as unpaid, so it is shown as unpaid
        cell["code"] = "UL" if cell["leaveType"] == "unpaid" else "L"
    else:
        worked = hours_to_minutes(getattr(record, "hours", None))
        cell["workedMinutes"] = worked or 0
        # A present day saved without hours stays P: there is nothing to compare with the minimum.
        below_minimum = worked is not None and worked < int(hours.get("minimumMinutes") or 0)
        cell["code"] = "HD" if cell["halfDay"] or below_minimum else "P"
        expected = int(hours.get("expectedMinutes") or 0)
        if worked is not None and worked < expected - int(hours.get("graceMinutes") or 0):
            cell["shortMinutes"] = expected - worked
    return cell


def empty_totals() -> dict:
    return {**{c: 0 for c in CODES}, "workedMinutes": 0, "overtimeMinutes": 0}


def add_cell(totals: dict, cell: dict) -> dict:
    """Every cell lands in exactly one code, so row totals, day totals and the grand total always reconcile."""
    if cell.get("code"):
        totals[cell["code"]] += 1
    totals["workedMinutes"] += cell.get("workedMinutes") or 0
    totals["overtimeMinutes"] += cell.get("overtimeMinutes") or 0
    return totals
