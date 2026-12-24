"""United States statutory reports (Category A of the 2026 specimen pack): the
calendar quarters and due dates, the federal legal holidays that move a due date,
the employer settings the reports read and the deposits recorded against them
(US reports P1, 2026-12-24).

Only reads: the figures come from finalized US payroll (Approved / Authorized /
Paid / Closed runs) and from the deposits the employer records under Reports ->
United States -> Statutory records. Nothing here changes how federal, state or
local tax is worked out. A missing employer setting refuses only the report that
needs it, with what is missing and where to add it; it never blocks payroll.
Puerto Rico has its own returns and is not handled here.
"""
import re
from datetime import date, timedelta
from typing import Optional

from app.core.exceptions import BadRequestException

US_PAYSLIP_COUNTRY_CODES = ("US",)

NOT_RECORDED = "Not recorded"

_FIX = "My Organization → Edit organization → Tax & registration → {label} (or Company Compliance → Tax identifiers)"
RECORDS_FIX = "Payroll → Reports → United States → Statutory records"

# States with no wage income tax to withhold (a state withholding return does not exist for them).
NO_STATE_INCOME_TAX = frozenset({"AK", "FL", "NV", "NH", "SD", "TN", "TX", "WA", "WY"})


# ── calendar ────────────────────────────────────────────────────────────────
def quarter_range(year: int, quarter: int) -> tuple:
    """(first day, last day) of a calendar quarter."""
    if quarter not in (1, 2, 3, 4):
        raise BadRequestException("The quarter must be 1, 2, 3 or 4.")
    start = date(year, 3 * quarter - 2, 1)
    end = date(year + (quarter == 4), (3 * quarter) % 12 + 1, 1) - timedelta(days=1)
    return start, end


def quarter_key(year: int, quarter: int) -> str:
    """"2026-Q3" - the period the federal deposit and local payment records use."""
    quarter_range(year, quarter)
    return f"{year}-Q{quarter}"


def parse_quarter_key(key: str) -> tuple:
    match = re.fullmatch(r"(20\d{2})-Q([1-4])", (key or "").strip().upper())
    if not match:
        raise BadRequestException("The quarter must be written like 2026-Q3.")
    return int(match.group(1)), int(match.group(2))


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    last = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(day: date) -> date:
    """A Saturday holiday is observed on the Friday before, a Sunday one on the Monday after."""
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


def federal_holidays(year: int) -> frozenset:
    """The federal legal public holidays (5 U.S.C. 6103) observed in `year`, plus Emancipation Day in the
    District of Columbia (16 April), which the IRS also treats as a legal holiday for due dates."""
    days = {
        _observed(date(year, 1, 1)), _nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3),
        _observed(date(year, 4, 16)), _last_weekday(year, 5, 0), _observed(date(year, 6, 19)),
        _observed(date(year, 7, 4)), _nth_weekday(year, 9, 0, 1), _nth_weekday(year, 10, 0, 2),
        _observed(date(year, 11, 11)), _nth_weekday(year, 11, 3, 4), _observed(date(year, 12, 25)),
    }
    # New Year's Day of the next year can be observed on 31 December of this one.
    if _observed(date(year + 1, 1, 1)).year == year:
        days.add(_observed(date(year + 1, 1, 1)))
    return frozenset(days)


def is_business_day(day: date) -> bool:
    return day.weekday() < 5 and day not in federal_holidays(day.year)


def next_business_day(day: date) -> date:
    """`day` itself when it is a business day, else the next one (a due date on a Saturday, Sunday or federal
    legal holiday moves to the next business day)."""
    while not is_business_day(day):
        day += timedelta(days=1)
    return day


def form_941_due_date(year: int, quarter: int) -> date:
    """The last day of the month after the quarter (30 April, 31 July, 31 October, 31 January), moved to the
    next business day."""
    _start, end = quarter_range(year, quarter)
    month_after_end = date(end.year + (end.month == 12), end.month % 12 + 1, 1)
    last = date(month_after_end.year + (month_after_end.month == 12), month_after_end.month % 12 + 1, 1) - timedelta(days=1)
    return next_business_day(last)


def annual_due_date(year: int) -> date:
    """31 January after the year (Form 940, W-2, W-3, the state annual reconciliation), moved to the next
    business day - 1 February 2027 for 2026."""
    return next_business_day(date(year + 1, 1, 31))


def semiweekly_deposit_due(payday: date) -> date:
    """Semiweekly rule: a Wednesday, Thursday or Friday payday is deposited by the following Wednesday; a
    Saturday to Tuesday payday by the following Friday. Each holiday among the business days in between adds a
    business day (at least three business days are always given)."""
    target = 2 if payday.weekday() in (2, 3, 4) else 4
    due = payday + timedelta(days=(target - payday.weekday()) % 7 or 7)
    business_days = sum(1 for n in range(1, (due - payday).days + 1) if is_business_day(payday + timedelta(days=n)))
    while business_days < 3:
        due += timedelta(days=1)
        if is_business_day(due):
            business_days += 1
    return next_business_day(due)


def monthly_deposit_due(payday: date) -> date:
    """Monthly rule: the 15th of the month after the payday, moved to the next business day."""
    return next_business_day(date(payday.year + (payday.month == 12), payday.month % 12 + 1, 15))


# ── identifiers and employer settings ───────────────────────────────────────
def ssn_masked(value) -> str:
    """An SSN as shown on screen: only the last four digits (XXX-XX-4417). The full SSN is never shown here."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return f"XXX-XX-{digits[-4:]}" if len(digits) == 9 else NOT_RECORDED


def ein_value(employer_ids: dict, company=None) -> Optional[str]:
    """The employer's EIN ("23-4567890"), from the tax identifiers or the legacy employer ID."""
    for raw in ((employer_ids or {}).get("ein"), getattr(company, "employer_id", None),
                (employer_ids or {}).get("_legacy_tax_no")):
        digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
        if len(digits) == 9:
            return f"{digits[:2]}-{digits[2:]}"
    return None


def require_ein(form_name: str, employer_ids: dict, company=None) -> str:
    """The EIN, or a refusal saying where to add it."""
    ein = ein_value(employer_ids, company)
    if not ein:
        raise BadRequestException(
            f"{form_name} can't be produced: your EIN (Employer Identification Number) isn't set. The IRS and the "
            f"SSA require it on every return. Add it under {_FIX.format(label='EIN')}, then generate again. "
            "Payroll is not affected.")
    return ein


def employer_settings(employer_ids: dict) -> dict:
    """The optional US report settings (Edit organization → Tax & registration), cleaned. Missing ones are None."""
    ids = employer_ids or {}
    text = lambda key: (str(ids.get(key) or "").strip() or None)
    schedule = (text("deposit_schedule") or "").upper() or None
    notice = text("form_944_notice_date")
    try:
        notice = date.fromisoformat(notice).isoformat() if notice else None
    except ValueError:
        notice = None
    return {
        "signatoryName": text("signatory_name"), "signatoryTitle": text("signatory_title"),
        "depositSchedule": schedule if schedule in ("MONTHLY", "SEMIWEEKLY") else None,
        "form944NoticeDate": notice,
        "agriculturalEmployer": (text("agricultural_employer") or "").upper() == "YES",
        "stateDepositFrequency": (text("state_wh_deposit_frequency") or "").upper() or None,
        "paUcAccount": text("pa_uc_account"), "localPsdCode": text("local_psd_code"),
        "localTaxCollector": text("local_tax_collector"),
    }


def state_withholding_accounts(employer_ids: dict, home_state: Optional[str]) -> dict:
    """State -> withholding account number: the State Tax ID for the organization's own state, plus every
    "XX=account" entry of "Other states' withholding accounts"."""
    ids = employer_ids or {}
    accounts = {}
    home = (home_state or "").strip().upper()
    if home and str(ids.get("state_tax_id") or "").strip():
        accounts[home] = str(ids["state_tax_id"]).strip()
    for part in str(ids.get("other_state_wh_accounts") or "").split(";"):
        state, _eq, account = part.partition("=")
        state, account = state.strip().upper(), account.strip()
        if re.fullmatch(r"[A-Z]{2}", state) and account:
            accounts[state] = account
    return accounts


def signatory_line(settings: dict) -> str:
    if not settings.get("signatoryName"):
        return NOT_RECORDED
    title = settings.get("signatoryTitle")
    return f"{settings['signatoryName']}{', ' + title if title else ''}"


def signatory_warning(form_name: str, settings: dict) -> list:
    if settings.get("signatoryName"):
        return []
    return [{"level": "WARNING", "code": "SIGNATORY_MISSING",
             "message": f"No authorised signatory is set for {form_name}. Add it under "
                        + _FIX.format(label="Authorised signatory (941 / 940 / W-3)") + "."}]


# ── recorded deposits ───────────────────────────────────────────────────────
def federal_deposits(records: list, form: str) -> list:
    """The active US_FEDERAL_DEPOSIT records of one quarter for one return ("941" or "940"), oldest first, as
    plain dicts: amount, paidDate, liabilityDate, reference."""
    rows = [dict(r.data or {}) for r in records if (r.data or {}).get("form", "941") == form]
    return sorted(rows, key=lambda d: (d.get("paidDate") or "", d.get("liabilityDate") or ""))


def deposits_total(rows: list) -> float:
    return round(sum(float(r.get("amount") or 0) for r in rows), 2)
