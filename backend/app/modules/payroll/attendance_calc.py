"""One calculation for attendance days: Bulk, Upload Sheet, Records and Summary all read their codes, hours and totals from here.

Pure functions, no database. classify_day is THE rule for a present day (2026-12-31), used by the Summary, every preview and payroll
(short_days.unpaid_halves -> service._count_unpaid_leave_days), so the screen and the payslip can never disagree:

  hours worked >= expected - grace        -> full day   (P)
  minimum <= hours worked < that          -> half day   (HD, half a day unpaid)
  hours worked < minimum                  -> below the minimum (A, a whole day unpaid)
  the admin's "Half day" tick             -> half day, whatever the hours
  no hours entered / a weekly off or holiday / no expected hours -> full day (nothing to measure; off-day work is never deducted)

Overtime is counted after the full day by overtime.overtime_units (the same Working hours switch).

Codes: P present (full day), HD half day, A absent or worked below the minimum hours, L leave that is not deducted (paid / sick / casual /
...), UL unpaid leave, H holiday, WO weekly off, "" no record on a working day, or a future / not-employed day.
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


FULL, HALF, BELOW_MINIMUM = "full", "half", "below_minimum"
# Unpaid half days for each result (payroll counts unpaid days in half days, service._count_unpaid_leave_days).
RESULT_UNPAID_HALVES = {FULL: 0, HALF: 1, BELOW_MINIMUM: 2}


def classify_day(worked: Optional[int], hours: Optional[dict], *, half_day_tick: bool = False, off_day: bool = False) -> str:
    """FULL / HALF / BELOW_MINIMUM for a present day (see the module docstring). `worked` in minutes (None = no hours entered); `hours` is
    {expectedMinutes, minimumMinutes, graceMinutes} from standard_hours.working_hours_for (the Working hours switch)."""
    if off_day:
        return FULL
    if half_day_tick:
        return HALF
    hours = hours or {}
    expected = int(hours.get("expectedMinutes") or 0)
    if worked is None or expected <= 0:
        return FULL
    if worked >= expected - int(hours.get("graceMinutes") or 0):
        return FULL
    if worked >= int(hours.get("minimumMinutes") or 0):
        return HALF
    return BELOW_MINIMUM


def day_rule_text(hours: Optional[dict]) -> str:
    """"Full day: 8 h or more (10 min grace) · Half day: 4 h to under 8 h · Under 4 h: absent" for the employee's hours."""
    hours = hours or {}
    expected, minimum, grace = (int(hours.get(k) or 0) for k in ("expectedMinutes", "minimumMinutes", "graceMinutes"))
    if expected <= 0:
        return "No expected hours: every present day is a full day."
    text = f"Full day: {hm(expected)} or more" + (f" ({grace} min grace)" if grace else "")
    if minimum > 0:
        return text + f" · Half day: {hm(minimum)} to under {hm(expected)} · Under {hm(minimum)}: absent"
    return text + f" · Under {hm(expected)}: half day"


def hm(minutes: int) -> str:
    h, m = divmod(int(minutes or 0), 60)
    return f"{h} h {m} min" if h and m else f"{h} h" if h else f"{m} min"


def day_cell(record, day: date, *, category=None, weekly_off: Iterable[int] = (5, 6), holiday: bool = False,
             today: Optional[date] = None, employed: bool = True, hours: Optional[dict] = None) -> dict:
    """{code, workedMinutes, shortMinutes, halfDay, dayResult, leaveType, onHoliday, onWeeklyOff}. A saved record always wins over a holiday or weekly off,
    so work on such a day still shows as worked (the two flags say which kind of day it was). `hours` is the employee's working hours
    from standard_hours.working_hours_for (the Working hours switch); without it the category's own hours are used."""
    hours = hours or category_hours(category)
    weekly = day.weekday() in set(weekly_off)
    cell = {"code": "", "workedMinutes": 0, "shortMinutes": 0, "halfDay": False, "dayResult": None, "leaveType": None, "onHoliday": holiday,
            "onWeeklyOff": weekly}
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
        result = classify_day(worked, hours, half_day_tick=cell["halfDay"], off_day=bool(holiday or weekly))
        cell["dayResult"] = result
        cell["code"] = {FULL: "P", HALF: "HD", BELOW_MINIMUM: "A"}[result]
        expected = int(hours.get("expectedMinutes") or 0)
        if result != FULL and worked is not None and worked < expected:
            cell["shortMinutes"] = expected - worked                # how far below the full day (shown in the cell details)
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
