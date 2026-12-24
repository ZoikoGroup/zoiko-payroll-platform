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


# ── Form 941 and Schedule B (US reports P2) ─────────────────────────────────
def _money(value) -> float:
    return round(float(value or 0), 2)


def _cents(value: float) -> float:
    """Round half up to the cent (the IRS rounding), not banker's rounding."""
    from decimal import Decimal, ROUND_HALF_UP
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def fica_wage_splits(year_rows: list, start: date, end: date, fica_pay, ss_wage_base: float,
                     addl_threshold: float) -> dict:
    """Per employee, the part of the FICA wages paid from `start` to `end` that is under the Social Security wage
    base, and the part above the Additional Medicare threshold - worked out on each employee's calendar-year total
    in pay-date order. year_rows: [(item, run, pay date)] of the year up to `end`."""
    out, totals = {}, {}
    for item, _run, when in sorted(year_rows, key=lambda r: (r[2], getattr(r[0], "id", 0) or 0)):
        before = totals.get(item.employee_id, 0.0)
        wages = float(fica_pay(item) or 0)
        after = before + wages
        totals[item.employee_id] = after
        if start <= when <= end:
            entry = out.setdefault(item.employee_id, {"fica": 0.0, "ss": 0.0, "addl": 0.0})
            entry["fica"] += wages
            entry["ss"] += min(ss_wage_base, after) - min(ss_wage_base, before)
            entry["addl"] += max(0.0, after - addl_threshold) - max(0.0, before - addl_threshold)
    return out


def actual_liability(item) -> float:
    """Federal income tax withheld plus both shares of Social Security and Medicare actually on the payslip."""
    return _money(float(item.federal_income_tax or 0) + float(item.social_security or 0)
                  + float(getattr(item, "employer_social_security", 0) or 0) + float(item.medicare or 0)
                  + float(getattr(item, "employer_medicare", 0) or 0))


def form_941(quarter_rows: list, splits: dict, *, year: int, quarter: int, tax_pay, rates: dict,
             employees_on_twelfth: int, deposits: list, settings: dict) -> dict:
    """Form 941 Part 1 and Part 2 (specimen page 5) for one quarter. quarter_rows: [(item, run, pay date)] paid in
    the quarter. rates: ss (combined %), medicare (combined %), addl (%). deposits: the 941 deposits recorded for
    the quarter. Line 7 is the difference between the tax actually withheld and the tax worked out at the statutory
    rates (fractions of cents)."""
    line2 = _money(sum(float(tax_pay(i) or 0) for i, _r, _w in quarter_rows))
    line3 = _money(sum(float(i.federal_income_tax or 0) for i, _r, _w in quarter_rows))
    ss_wages = _money(sum(s["ss"] for s in splits.values()))
    medicare_wages = _money(sum(s["fica"] for s in splits.values()))
    addl_wages = _money(sum(s["addl"] for s in splits.values()))
    ss_tax = _cents(ss_wages * rates["ss"] / 100)
    medicare_tax = _cents(medicare_wages * rates["medicare"] / 100)
    addl_tax = _cents(addl_wages * rates["addl"] / 100)
    line5e = _money(ss_tax + medicare_tax + addl_tax)
    line6 = _money(line3 + line5e)
    actual = _money(sum(actual_liability(i) for i, _r, _w in quarter_rows))
    line7 = _money(actual - line6)
    line10 = _money(line6 + line7)
    line12 = line10
    line13 = deposits_total(deposits)
    line14 = _money(max(0.0, line12 - line13))
    line15 = _money(max(0.0, line13 - line12))
    exempt = medicare_wages == 0 and line2 > 0

    warnings = []
    if abs(line7) >= 1.0:
        warnings.append({"level": "WARNING", "code": "LINE7_LARGE",
                         "message": f"The tax withheld differs from the tax at the statutory rates by {line7:,.2f}, "
                                    "more than rounding. Check the quarter's payslips (for example a manual change "
                                    "to Social Security or Medicare) before filing."})
    if not deposits and line12 > 0:
        warnings.append({"level": "WARNING", "code": "DEPOSITS_NOT_RECORDED",
                         "message": "No Form 941 deposits are recorded for this quarter, so line 13 is 0 and the "
                                    f"whole amount shows as due. Record your EFTPS deposits under {RECORDS_FIX}."})
    schedule = settings.get("depositSchedule")
    if line12 < 2500:
        part2 = "Line 12 is less than $2,500: no deposits were required; the tax can be paid with the return."
    elif schedule == "SEMIWEEKLY":
        part2 = "Semiweekly schedule depositor: Schedule B (Form 941) is attached."
    elif schedule == "MONTHLY":
        part2 = "Monthly schedule depositor: tax liability for each month is shown below."
    else:
        part2 = "Deposit schedule not set."
        warnings.append({"level": "WARNING", "code": "DEPOSIT_SCHEDULE_MISSING",
                         "message": "Your federal deposit schedule (Monthly or Semiweekly) isn't set, so Part 2 can't "
                                    "say which one applies. Add it under "
                                    + _FIX.format(label="Federal deposit schedule (941 taxes)") + "."})
    month_liability = {}
    for item, _run, when in quarter_rows:
        month_liability[when.month] = month_liability.get(when.month, 0.0) + actual_liability(item)
    months = [3 * quarter - 2, 3 * quarter - 1, 3 * quarter]
    month_rows = [{"month": date(year, m, 1).strftime("%B"), "liability": _money(month_liability.get(m, 0.0))}
                  for m in months]
    month_rows.append({"month": "Total", "liability": _money(sum(r["liability"] for r in month_rows)),
                       "total_row": True})

    lines = [
        ("1", "Employees who received wages in the pay period including the 12th of "
              f"{date(year, months[-1], 1).strftime('%B')}", employees_on_twelfth, "number"),
        ("2", "Wages, tips and other compensation", line2, "currency"),
        ("3", "Federal income tax withheld", line3, "currency"),
        ("4", "Wages not subject to Social Security or Medicare", "Yes" if exempt else "No", "text"),
        ("5a", f"Taxable Social Security wages × {rates['ss']:g}%", f"{ss_wages:,.2f} → {ss_tax:,.2f}", "text"),
        ("5c", f"Taxable Medicare wages × {rates['medicare']:g}%", f"{medicare_wages:,.2f} → {medicare_tax:,.2f}", "text"),
        ("5d", f"Wages subject to Additional Medicare Tax withholding × {rates['addl']:g}%",
         f"{addl_wages:,.2f} → {addl_tax:,.2f}", "text"),
        ("5e", "Total Social Security and Medicare taxes", line5e, "currency"),
        ("6", "Total taxes before adjustments", line6, "currency"),
        ("7", "Current quarter's adjustment for fractions of cents", line7, "currency"),
        ("10", "Total taxes after adjustments", line10, "currency"),
        ("12", "Total taxes after adjustments and credits", line12, "currency"),
        ("13", "Total deposits for the quarter", line13, "currency"),
        ("14", "Balance due", line14, "currency"),
        ("15", "Overpayment", line15, "currency"),
    ]
    sections = [
        {"key": "part1", "title": "Part 1 – tax liability for the quarter", "kind": "table",
         "columns": [["line", "Line", "text"], ["description", "Description", "text"], ["amount", "Amount", "mixed"]],
         "rows": [{"line": n, "description": d, "amount": v, "type": t} for n, d, v, t in lines],
         "note": "Line 2 is the pay income tax was worked out on; Social Security and Medicare wages are the pay those "
                 "contributions were worked out on, with Social Security capped at the yearly wage base for each "
                 "employee. Line 7 is the difference between the tax actually withheld and lines 3 + 5e."},
        {"key": "part2", "title": "Part 2 – deposit schedule", "kind": "table",
         "columns": [["month", "Month", "text"], ["liability", "Tax liability", "currency"]],
         "rows": month_rows, "note": part2},
    ]
    return {"line1": employees_on_twelfth, "line2": line2, "line3": line3, "ssWages": ss_wages, "ssTax": ss_tax,
            "medicareWages": medicare_wages, "medicareTax": medicare_tax, "addlWages": addl_wages,
            "addlTax": addl_tax, "line5e": line5e, "line6": line6, "line7": line7, "line10": line10,
            "line12": line12, "line13": line13, "line14": line14, "line15": line15, "part2": part2,
            "monthLiability": month_rows[:-1], "formSections": sections, "warnings": warnings}


def schedule_b(quarter_rows: list, deposits: list, today: date, next_day_threshold: float = 100000.0) -> dict:
    """Schedule B (specimen page 6): the tax liability of each payday in the quarter (income tax + both shares of
    Social Security and Medicare, as withheld), its semiweekly deposit due date and the deposit recorded for it."""
    by_day = {}
    for item, _run, when in quarter_rows:
        entry = by_day.setdefault(when, {"fit": 0.0, "ss": 0.0, "medicare": 0.0})
        entry["fit"] += float(item.federal_income_tax or 0)
        entry["ss"] += float(item.social_security or 0) + float(getattr(item, "employer_social_security", 0) or 0)
        entry["medicare"] += float(item.medicare or 0) + float(getattr(item, "employer_medicare", 0) or 0)
    paid_by_day = {}
    for d in deposits:
        if d.get("liabilityDate"):
            paid_by_day.setdefault(d["liabilityDate"], []).append(d)
    rows, warnings, unmatched = [], [], 0
    totals = {"fit": 0.0, "ss": 0.0, "medicare": 0.0, "liability": 0.0}
    for day in sorted(by_day):
        e = by_day[day]
        liability = _money(e["fit"] + e["ss"] + e["medicare"])
        next_day = liability >= next_day_threshold
        due = next_business_day(day + timedelta(days=1)) if next_day else semiweekly_deposit_due(day)
        paid = paid_by_day.get(day.isoformat(), [])
        paid_amount = deposits_total(paid)
        last_paid = max((p.get("paidDate") or "" for p in paid), default="")
        if paid_amount and paid_amount + 0.005 >= liability:
            status = "Paid on time" if last_paid <= due.isoformat() else f"Paid late ({last_paid})"
        elif paid_amount:
            status = f"Part-paid ({paid_amount:,.2f})"
        elif due >= today:
            status = "Due"
        else:
            status = NOT_RECORDED
            unmatched += 1
        rows.append({"payday": day.isoformat(), "fit": _money(e["fit"]), "ss": _money(e["ss"]),
                     "medicare": _money(e["medicare"]), "liability": liability, "depositDue": due.isoformat(),
                     "status": status + (" · next-day rule" if next_day else "")})
        for k, v in (("fit", e["fit"]), ("ss", e["ss"]), ("medicare", e["medicare"]), ("liability", liability)):
            totals[k] += v
    totals = {k: _money(v) for k, v in totals.items()}
    if unmatched:
        warnings.append({"level": "WARNING", "code": "DEPOSIT_NOT_MATCHED",
                         "message": f"{unmatched} payday(s) have no deposit recorded for them. Record each EFTPS "
                                    f"deposit with the payday it covers under {RECORDS_FIX}."})
    table = rows + [{"payday": "Quarter total", **totals, "depositDue": None, "status": None, "total_row": True}]
    sections = [{"key": "liabilities", "title": "Tax liability by payday", "kind": "table",
                 "columns": [["payday", "Payday", "date"], ["fit", "Income tax withheld", "currency"],
                             ["ss", "Social Security (both shares)", "currency"],
                             ["medicare", "Medicare (both shares)", "currency"], ["liability", "Liability", "currency"],
                             ["depositDue", "Deposit due", "date"], ["status", "Status", "text"]],
                 "rows": table,
                 "note": "Semiweekly rule: a Wednesday–Friday payday is deposited by the following Wednesday, a "
                         "Saturday–Tuesday payday by the following Friday; a day's liability of $100,000 or more is "
                         "deposited by the next business day. Deposits are made through EFTPS."}]
    return {"rows": rows, "totals": totals, "formSections": sections, "warnings": warnings}


def form_944_943_check(settings: dict, has_agricultural_note: bool = False) -> dict:
    """Forms 944 and 943 applicability (specimen page 8): never chosen freely. Form 944 only after an IRS notice;
    Form 943 only for agricultural employers."""
    notice = settings.get("form944NoticeDate")
    agri = settings.get("agriculturalEmployer")
    rows = [
        {"form": "Form 944 – Employer's Annual Federal Tax Return",
         "usedWhen": "The IRS has told the employer in writing to file annually (very small liabilities)",
         "thisEmployer": f"IRS notice dated {notice}" if notice else "No IRS notice recorded; files Form 941",
         "result": "Applies – file Form 944 instead of Form 941" if notice else "Not applicable"},
        {"form": "Form 943 – Agricultural Employer's Annual Federal Tax Return",
         "usedWhen": "The employer pays farmworkers",
         "thisEmployer": "Recorded as an agricultural employer" if agri else "Not an agricultural employer",
         "result": "Applies – report farmworkers' wages on Form 943" if agri else "Not applicable"},
    ]
    sections = [
        {"key": "test", "title": "Applicability test", "kind": "table",
         "columns": [["form", "Form", "text"], ["usedWhen", "Used when", "text"],
                     ["thisEmployer", "This employer", "text"], ["result", "Result", "text"]], "rows": rows},
        {"key": "rules", "title": "Rules", "kind": "text",
         "text": "Form 944 can't be chosen freely: it is used only after the IRS assigns it in writing, and Form 941 is "
                 "used until the IRS says otherwise. Changing the filing frequency is requested from the IRS by its "
                 "published deadline. Form 943 is only for agricultural labour. Both use the same deposit, withholding "
                 "and reconciliation figures as Form 941. Record the IRS notice date or the agricultural status under "
                 + _FIX.format(label="IRS notice to file Form 944 / Agricultural employer (Form 943)") + "."},
    ]
    return {"form944": bool(notice), "form943": bool(agri), "formSections": sections, "warnings": []}
