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


# ── Form 940, state withholding return and annual reconciliation (US reports P3) ─────────────────────────────
def state_code(value) -> Optional[str]:
    """Two-letter state code from a payslip's work state ("PA", "pa" or "Pennsylvania"); None when unknown."""
    from app.modules.payroll.statutory_records import US_STATES

    text = str(value or "").strip()
    if not text:
        return None
    if text.upper() in US_STATES:
        return text.upper()
    by_name = {name.lower(): code for code, name in US_STATES.items()}
    return by_name.get(text.lower())


def state_name(code: Optional[str]) -> str:
    from app.modules.payroll.statutory_records import US_STATES

    return US_STATES.get(code or "", code or "Unknown state")


def futa_wage_splits(year_rows: list, futa_pay, wage_base: float) -> list:
    """Per payslip, in pay-date order: (item, pay date, FUTA pay, the part of it under each employee's yearly
    wage base, state code, whether state unemployment (SUI) was paid on it)."""
    out, totals = [], {}
    for item, _run, when in sorted(year_rows, key=lambda r: (r[2], getattr(r[0], "id", 0) or 0)):
        before = totals.get(item.employee_id, 0.0)
        pay = float(futa_pay(item) or 0)
        totals[item.employee_id] = before + pay
        taxable = min(wage_base, before + pay) - min(wage_base, before)
        out.append((item, when, pay, taxable, state_code(getattr(item, "work_state", None)),
                    float(getattr(item, "employer_sui", 0) or 0) > 0))
    return out


def form_940(year_rows: list, *, year: int, futa_pay, wage_base: float, rates: dict, deposits: list) -> dict:
    """Form 940 Parts 1-5 and Schedule A (specimen page 7) for one calendar year. rates: futa (gross %), credit
    (normal credit %), creditReduction (extra % a credit-reduction state adds). A payslip with no state unemployment
    (SUI) paid on it gets no credit (line 9 / 10). deposits: the 940 deposits recorded for the year."""
    splits = futa_wage_splits(year_rows, futa_pay, wage_base)
    net_rate = rates["futa"] - rates["credit"]
    line3 = _money(sum(s[2] for s in splits))
    line7 = _money(sum(s[3] for s in splits))
    line4 = 0.0
    line5 = _money(line3 - line4 - line7)
    line6 = _money(line4 + line5)
    excluded = _money(sum(s[3] for s in splits if not s[5]))
    line8 = _cents(line7 * net_rate / 100)
    line9 = _cents(line7 * rates["credit"] / 100) if line7 and excluded == line7 else 0.0
    line10 = _cents(excluded * rates["credit"] / 100) if excluded and excluded != line7 else 0.0
    by_state, quarter_tax = {}, {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0}
    for item, when, _pay, taxable, state, sui in splits:
        entry = by_state.setdefault(state or "??", {"wages": 0.0, "sui": False})
        entry["wages"] += taxable
        entry["sui"] = entry["sui"] or sui
        rate = net_rate + (0.0 if sui else rates["credit"]) + (rates["creditReduction"] if sui else 0.0)
        quarter_tax[(when.month - 1) // 3 + 1] += taxable * rate / 100
    reduction_rows = []
    line11 = 0.0
    if rates["creditReduction"]:
        for state, entry in sorted(by_state.items()):
            if entry["sui"] and entry["wages"]:
                amount = _cents(entry["wages"] * rates["creditReduction"] / 100)
                line11 += amount
                reduction_rows.append({"state": state_name(state), "wages": _money(entry["wages"]),
                                       "rate": rates["creditReduction"], "amount": amount})
    line11 = _money(line11)
    line12 = _money(line8 + line9 + line10 + line11)
    line13 = deposits_total(deposits)
    line14 = _money(max(0.0, line12 - line13))
    line15 = _money(max(0.0, line13 - line12))
    sui_states = sorted(s for s, e in by_state.items() if e["sui"] and s != "??")
    actual = _money(sum(float(getattr(i, "employer_futa", 0) or 0) for i, *_rest in splits))

    warnings = []
    if abs(actual - line12) >= 1.0:
        warnings.append({"level": "WARNING", "code": "FUTA_DIFFERS",
                         "message": f"The FUTA tax charged on the year's payslips ({actual:,.2f}) differs from line 12 "
                                    f"({line12:,.2f}). Usually a payslip had no state unemployment (SUI) set up, so it "
                                    "got no credit, or the credit-reduction rate changed. Check the employer's SUI "
                                    "rate before filing."})
    if line12 > 500 and not deposits:
        warnings.append({"level": "WARNING", "code": "DEPOSITS_NOT_RECORDED",
                         "message": "FUTA tax is over $500 but no Form 940 deposits are recorded for the year, so "
                                    f"line 13 is 0. Record them under {RECORDS_FIX} (form 940)."})
    if "??" in by_state:
        warnings.append({"level": "WARNING", "code": "STATE_MISSING",
                         "message": "Some payslips have no work state, so their state can't be shown on line 1a / "
                                    "Schedule A. Set each employee's work state under Edit employee."})

    lines = [
        ("1a", "State where you paid state unemployment tax (one state)",
         state_name(sui_states[0]) if len(sui_states) == 1 else ("—" if not sui_states else "Several – see Schedule A"),
         "text"),
        ("1b", "Employer in more than one state", "Yes" if len(sui_states) > 1 else "No", "text"),
        ("3", "Total payments to all employees", line3, "currency"),
        ("4", "Payments exempt from FUTA tax", line4, "currency"),
        ("5", f"Payments over the ${wage_base:,.0f} wage base for each employee", line5, "currency"),
        ("6", "Subtotal (line 4 + line 5)", line6, "currency"),
        ("7", "Total taxable FUTA wages", line7, "currency"),
        ("8", f"FUTA tax before adjustments (line 7 × {net_rate:g}%)", line8, "currency"),
        ("9", "All taxable FUTA wages were excluded from state unemployment tax "
              f"(line 7 × {rates['credit']:g}%)", line9, "currency"),
        ("10", "Some taxable FUTA wages were excluded from state unemployment tax", line10, "currency"),
        ("11", "Credit reduction (Schedule A)", line11, "currency"),
        ("12", "Total FUTA tax after adjustments", line12, "currency"),
        ("13", "FUTA tax deposited for the year", line13, "currency"),
        ("14", "Balance due", line14, "currency"),
        ("15", "Overpayment", line15, "currency"),
    ]
    quarter_rows = [{"quarter": f"16{'abcd'[q - 1]} – Q{q}", "liability": _cents(quarter_tax[q])} for q in (1, 2, 3, 4)]
    quarter_rows.append({"quarter": "17 – Total for the year", "liability": _money(sum(r["liability"] for r in quarter_rows)),
                         "total_row": True})
    sections = [
        {"key": "parts1to4", "title": "Parts 1 to 4 – FUTA tax", "kind": "table",
         "columns": [["line", "Line", "text"], ["description", "Description", "text"], ["amount", "Amount", "mixed"]],
         "rows": [{"line": n, "description": d, "amount": v, "type": t} for n, d, v, t in lines],
         "note": "Taxable FUTA wages stop at the yearly wage base for each employee. Pay with no state unemployment tax "
                 "paid on it gets no credit (lines 9 and 10). Payments exempt from FUTA are not separated in payroll, "
                 "so line 4 is 0."},
        {"key": "part5", "title": "Part 5 – FUTA tax liability by quarter", "kind": "table",
         "columns": [["quarter", "Quarter", "text"], ["liability", "Liability", "currency"]], "rows": quarter_rows,
         "note": "Part 5 is required only when line 12 is more than $500. A quarter's FUTA tax over $500 (with any "
                 "amount carried from earlier quarters) is deposited by the last day of the following month."},
    ]
    if reduction_rows or len(sui_states) > 1:
        sections.append({
            "key": "scheduleA", "title": "Schedule A (Form 940) – multi-state employer and credit reduction",
            "kind": "table",
            "columns": [["state", "State", "text"], ["wages", "Taxable FUTA wages", "currency"],
                        ["rate", "Credit reduction rate %", "number"], ["amount", "Credit reduction", "currency"]],
            "rows": reduction_rows or [{"state": state_name(s), "wages": _money(by_state[s]["wages"]), "rate": 0,
                                        "amount": 0.0} for s in sui_states],
            "note": "The credit-reduction rate comes from the FUTA credit reduction set by Tax Operations for the year; "
                    "the Department of Labor announces the credit-reduction states each November."})
    return {"line3": line3, "line4": line4, "line5": line5, "line6": line6, "line7": line7, "line8": line8,
            "line9": line9, "line10": line10, "line11": line11, "line12": line12, "line13": line13, "line14": line14,
            "line15": line15, "quarters": quarter_rows[:-1], "states": sui_states, "actualFuta": actual,
            "formSections": sections, "warnings": warnings}


def _state_buckets(rows: list, tax_pay, state_filter: Optional[str]) -> dict:
    out = {}
    for item, _run, when in rows:
        state = state_code(getattr(item, "work_state", None)) or "??"
        if state_filter and state != state_filter:
            continue
        withheld = float(getattr(item, "state_income_tax", 0) or 0)
        if state in NO_STATE_INCOME_TAX and not withheld:
            continue
        e = out.setdefault(state, {"wages": 0.0, "withheld": 0.0, "employees": set(), "months": {}, "quarters": {}})
        e["wages"] += float(tax_pay(item) or 0)
        e["withheld"] += withheld
        e["employees"].add(item.employee_id)
        e["months"][when.month] = e["months"].get(when.month, 0.0) + withheld
        q = (when.month - 1) // 3 + 1
        e["quarters"][q] = e["quarters"].get(q, 0.0) + withheld
    return out


def _state_deposits(records: list) -> dict:
    """US_STATE_WH_DEPOSIT records -> {state: {month number: amount}}."""
    out = {}
    for r in records:
        data = r.data or {}
        state = state_code(data.get("state"))
        try:
            month = int(str(r.period_key)[5:7])
        except ValueError:
            continue
        if state:
            months = out.setdefault(state, {})
            months[month] = months.get(month, 0.0) + float(data.get("amount") or 0)
    return out


def _account_warnings(states: list, accounts: dict) -> list:
    missing = [state_name(s) for s in states if s != "??" and s not in accounts]
    if not missing:
        return []
    return [{"level": "WARNING", "code": "STATE_ACCOUNT_MISSING",
             "message": f"No state withholding account number for {', '.join(missing)}. Add the organisation's own "
                        "state under State Tax ID and other states under "
                        + _FIX.format(label="Other states' withholding accounts") + " (for example NY=123456)."}]


def state_withholding_return(quarter_rows: list, *, year: int, quarter: int, tax_pay, accounts: dict,
                             deposit_records: list, state_filter: Optional[str] = None) -> dict:
    """The quarterly state income tax withholding return, one row per state the quarter's payslips withheld for:
    wages, tax withheld, deposits recorded (Statutory records, by month) and the balance."""
    buckets = _state_buckets(quarter_rows, tax_pay, state_filter)
    deposits = _state_deposits(deposit_records)
    months = [3 * quarter - 2, 3 * quarter - 1, 3 * quarter]
    rows, month_rows, warnings = [], [], []
    for state in sorted(buckets):
        e = buckets[state]
        paid = _money(sum(deposits.get(state, {}).get(m, 0.0) for m in months))
        withheld = _money(e["withheld"])
        rows.append({"state": state_name(state), "account": accounts.get(state, NOT_RECORDED),
                     "employees": len(e["employees"]), "wages": _money(e["wages"]), "withheld": withheld,
                     "deposited": paid, "balance": _money(withheld - paid)})
        for m in months:
            month_rows.append({"state": state_name(state), "month": date(year, m, 1).strftime("%B %Y"),
                               "withheld": _money(e["months"].get(m, 0.0)),
                               "deposited": _money(deposits.get(state, {}).get(m, 0.0))})
    if rows:
        rows.append({"state": "Total", "account": None, "employees": None,
                     "wages": _money(sum(r["wages"] for r in rows)), "withheld": _money(sum(r["withheld"] for r in rows)),
                     "deposited": _money(sum(r["deposited"] for r in rows)),
                     "balance": _money(sum(r["balance"] for r in rows)), "total_row": True})
    warnings += _account_warnings(list(buckets), accounts)
    if any(abs(r["balance"]) >= 0.01 for r in rows if not r.get("total_row")):
        warnings.append({"level": "WARNING", "code": "STATE_DEPOSITS_DIFFER",
                         "message": "State tax withheld and the state deposits recorded don't match for at least one "
                                    f"state. Record each state deposit by month under {RECORDS_FIX}."})
    if "??" in buckets:
        warnings.append({"level": "WARNING", "code": "STATE_MISSING",
                         "message": "Some payslips with state tax have no work state. Set the work state under Edit "
                                    "employee and recalculate the run."})
    due = next_business_day(date(year + (quarter == 4), 1 if quarter == 4 else 3 * quarter + 1, 1)
                            + timedelta(days=30))
    sections = [
        {"key": "states", "title": "State income tax withheld this quarter", "kind": "table",
         "columns": [["state", "State", "text"], ["account", "Withholding account", "text"],
                     ["employees", "Employees", "number"], ["wages", "Wages", "currency"],
                     ["withheld", "State tax withheld", "currency"], ["deposited", "Deposited", "currency"],
                     ["balance", "Balance", "currency"]],
         "rows": rows,
         "note": "Wages are the pay income tax was worked out on. States with no state income tax are left out. "
                 "Each state sets its own form, deposit frequency and due date; file through the state's own portal."},
        {"key": "months", "title": "By month", "kind": "table",
         "columns": [["state", "State", "text"], ["month", "Month", "text"], ["withheld", "Withheld", "currency"],
                     ["deposited", "Deposited", "currency"]], "rows": month_rows},
    ]
    return {"rows": rows, "states": sorted(buckets), "dueDate": due, "formSections": sections, "warnings": warnings}


def state_annual_reconciliation(year_rows: list, *, year: int, tax_pay, accounts: dict, deposit_records: list,
                                state_filter: Optional[str] = None) -> dict:
    """The annual state withholding reconciliation (Pennsylvania REV-1667 on specimen page 13): per state, the W-2
    count, wages and tax withheld by quarter, against the deposits recorded for the year."""
    buckets = _state_buckets(year_rows, tax_pay, state_filter)
    deposits = _state_deposits(deposit_records)
    rows, warnings = [], []
    for state in sorted(buckets):
        e = buckets[state]
        paid = _money(sum(deposits.get(state, {}).values()))
        withheld = _money(e["withheld"])
        row = {"state": state_name(state), "account": accounts.get(state, NOT_RECORDED),
               "w2Count": len(e["employees"]), "wages": _money(e["wages"])}
        for q in (1, 2, 3, 4):
            row[f"q{q}"] = _money(e["quarters"].get(q, 0.0))
        row.update({"withheld": withheld, "deposited": paid, "difference": _money(withheld - paid)})
        rows.append(row)
    warnings += _account_warnings(list(buckets), accounts)
    if any(abs(r["difference"]) >= 0.01 for r in rows):
        warnings.append({"level": "WARNING", "code": "STATE_DEPOSITS_DIFFER",
                         "message": "The year's state tax withheld and the deposits recorded don't match for at least "
                                    "one state; the state will ask for the difference. Check the deposits under "
                                    f"{RECORDS_FIX}."})
    columns = [["state", "State", "text"], ["account", "Withholding account", "text"], ["w2Count", "W-2s", "number"],
               ["wages", "Wages", "currency"], ["q1", "Q1 withheld", "currency"], ["q2", "Q2 withheld", "currency"],
               ["q3", "Q3 withheld", "currency"], ["q4", "Q4 withheld", "currency"],
               ["withheld", "Total withheld", "currency"], ["deposited", "Deposited", "currency"],
               ["difference", "Difference", "currency"]]
    note = ("Pennsylvania: this is the REV-1667 Annual Withholding Reconciliation Statement, filed with the W-2s by "
            "31 January through myPATH. Other states have their own annual reconciliation form and due date."
            if "PA" in buckets else
            "Each state has its own annual reconciliation form (filed with the state copies of the W-2s) and due date.")
    sections = [{"key": "states", "title": "Annual state withholding reconciliation", "kind": "table",
                 "columns": columns, "rows": rows, "note": note}]
    return {"rows": rows, "states": sorted(buckets), "dueDate": annual_due_date(year), "formSections": sections,
            "warnings": warnings}


# ── Pennsylvania Act 32 local earned income tax / local services tax (US reports P4) ───────────────────────────
def local_quarter_due_date(year: int, quarter: int) -> date:
    """Act 32 quarterly return: the last day of the month after the quarter, moved past weekends and holidays."""
    month = 3 * quarter + 1
    first_after = date(year + 1, 1, 1) if month > 12 else date(year, month, 1)
    nxt = date(first_after.year + (first_after.month == 12), first_after.month % 12 + 1, 1)
    return next_business_day(nxt - timedelta(days=1))


def local_annual_due_date(year: int) -> date:
    """Act 32 annual reconciliation: the last day of February after the tax year."""
    return next_business_day(date(year + 1, 3, 1) - timedelta(days=1))


def _local_payments(records: list) -> dict:
    """US_LOCAL_TAX_PAYMENT records -> {psd code: amount}."""
    out = {}
    for r in records:
        data = r.data or {}
        psd = str(data.get("psdCode") or "").strip()
        if psd:
            out[psd] = out.get(psd, 0.0) + float(data.get("amount") or 0)
    return out


def _local_by_psd(entries: list) -> dict:
    out = {}
    for e in entries:
        p = out.setdefault(e["workPsd"], {"name": e.get("localityName"), "collector": e.get("collector"),
                                          "employees": set(), "wages": 0.0, "eit": 0.0, "lst": 0.0, "quarters": {}})
        p["employees"].add(e["employeeId"])
        p["wages"] += e["wages"]
        p["eit"] += e["eit"]
        p["lst"] += e["lst"]
        q = (e["when"].month - 1) // 3 + 1
        p["quarters"][q] = p["quarters"].get(q, 0.0) + e["eit"] + e["lst"]
    return out


def _local_warnings(entries: list, settings: dict) -> list:
    warnings = []
    if any(e["workPsd"] == NOT_RECORDED for e in entries):
        warnings.append({"level": "WARNING", "code": "PSD_MISSING",
                         "message": "Some payslips with local tax have no work PSD code and no employer PSD code is "
                                    "set. Add the employer's PSD code under "
                                    + _FIX.format(label="Local PSD code (PA Act 32)") + " or the work locality under "
                                    "Edit employee."})
    if any(e.get("rateMissing") for e in entries):
        warnings.append({"level": "WARNING", "code": "LOCAL_RATE_NOT_FOUND",
                         "message": "No local tax rate is set up for at least one PSD code, so its earned income tax "
                                    "and local services tax can't be told apart; the whole amount is shown as earned "
                                    "income tax."})
    if any(e["residencePsd"] == NOT_RECORDED for e in entries):
        warnings.append({"level": "WARNING", "code": "RESIDENCE_PSD_MISSING",
                         "message": "Some employees have no home PSD code. The tax collector needs it to pass the "
                                    "tax to the employee's home municipality. Add it under Edit employee → "
                                    "Residence locality."})
    if not settings.get("localTaxCollector") and not any(e.get("collector") for e in entries):
        warnings.append({"level": "INFO", "code": "TAX_COLLECTOR_MISSING",
                         "message": "No local tax collector is set. Add it under "
                                    + _FIX.format(label="Local tax collector") + " (for example Keystone Collections "
                                    "Group or Berkheimer)."})
    return warnings


def local_quarterly_return(entries: list, *, year: int, quarter: int, payment_records: list, settings: dict) -> dict:
    """The Act 32 quarterly local earned income tax / local services tax return (specimen page 14). entries: one per
    payslip with local tax: employeeId, name, ssn, residencePsd, workPsd, localityName, collector, when, wages,
    eit, lst. Payments are the US_LOCAL_TAX_PAYMENT records of the quarter."""
    by_psd = _local_by_psd(entries)
    payments = _local_payments(payment_records)
    rows = []
    for psd in sorted(by_psd):
        p = by_psd[psd]
        total = _money(p["eit"] + p["lst"])
        paid = _money(payments.get(psd, 0.0))
        rows.append({"psd": psd, "locality": p["name"] or NOT_RECORDED,
                     "collector": p["collector"] or settings.get("localTaxCollector") or NOT_RECORDED,
                     "employees": len(p["employees"]), "wages": _money(p["wages"]), "eit": _money(p["eit"]),
                     "lst": _money(p["lst"]), "total": total, "paid": paid, "balance": _money(total - paid)})
    if rows:
        rows.append({"psd": "Total", "locality": None, "collector": None, "employees": None,
                     **{k: _money(sum(r[k] for r in rows)) for k in ("wages", "eit", "lst", "total", "paid", "balance")},
                     "total_row": True})
    people = {}
    for e in entries:
        key = (e["employeeId"], e["workPsd"])
        row = people.setdefault(key, {"employeeId": e["employeeId"], "employee": e["name"], "ssn": e["ssn"],
                                      "residencePsd": e["residencePsd"],
                                      "workPsd": e["workPsd"], "wages": 0.0, "eit": 0.0, "lst": 0.0})
        for k in ("wages", "eit", "lst"):
            row[k] += e[k]
    employee_rows = [{**r, **{k: _money(r[k]) for k in ("wages", "eit", "lst")}}
                     for r in sorted(people.values(), key=lambda r: (r["workPsd"], r["employee"] or ""))]
    warnings = _local_warnings(entries, settings)
    if any(abs(r["balance"]) >= 0.01 for r in rows if not r.get("total_row")):
        warnings.append({"level": "WARNING", "code": "LOCAL_PAYMENTS_DIFFER",
                         "message": "Local tax withheld and the payments recorded to the tax collector don't match for "
                                    f"at least one PSD code. Record each payment under {RECORDS_FIX}."})
    sections = [
        {"key": "psd", "title": "Local tax withheld by work PSD code", "kind": "table",
         "columns": [["psd", "Work PSD code", "text"], ["locality", "Municipality", "text"],
                     ["collector", "Tax collector", "text"], ["employees", "Employees", "number"],
                     ["wages", "Wages", "currency"], ["eit", "Earned income tax", "currency"],
                     ["lst", "Local services tax", "currency"], ["total", "Total withheld", "currency"],
                     ["paid", "Paid", "currency"], ["balance", "Balance", "currency"]],
         "rows": rows,
         "note": "Earned income tax is withheld at the higher of the work location's non-resident rate and the home "
                 "municipality's resident rate; the local services tax is the work location's yearly fee spread over "
                 "the pay periods. The split is worked out from the configured rates."},
        {"key": "employees", "title": "Employees", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["ssn", "SSN", "text"], ["residencePsd", "Home PSD", "text"],
                     ["workPsd", "Work PSD", "text"], ["wages", "Wages", "currency"],
                     ["eit", "Earned income tax", "currency"], ["lst", "Local services tax", "currency"]],
         "rows": employee_rows},
    ]
    return {"rows": rows, "employees": employee_rows, "dueDate": local_quarter_due_date(year, quarter),
            "formSections": sections, "warnings": warnings}


def local_annual_reconciliation(entries: list, *, year: int, payment_records: list, settings: dict) -> dict:
    """The Act 32 annual local earned income tax reconciliation: per work PSD code, tax withheld by quarter against
    the year's payments, and the number of W-2s carrying local tax."""
    by_psd = _local_by_psd(entries)
    payments = _local_payments(payment_records)
    rows = []
    for psd in sorted(by_psd):
        p = by_psd[psd]
        total = _money(p["eit"] + p["lst"])
        paid = _money(payments.get(psd, 0.0))
        row = {"psd": psd, "locality": p["name"] or NOT_RECORDED, "w2Count": len(p["employees"]),
               "wages": _money(p["wages"])}
        for q in (1, 2, 3, 4):
            row[f"q{q}"] = _money(p["quarters"].get(q, 0.0))
        row.update({"eit": _money(p["eit"]), "lst": _money(p["lst"]), "total": total, "paid": paid,
                    "difference": _money(total - paid)})
        rows.append(row)
    warnings = _local_warnings(entries, settings)
    if any(abs(r["difference"]) >= 0.01 for r in rows):
        warnings.append({"level": "WARNING", "code": "LOCAL_PAYMENTS_DIFFER",
                         "message": "The year's local tax withheld and the payments recorded don't match for at least "
                                    f"one PSD code. Check the payments under {RECORDS_FIX}."})
    sections = [{"key": "psd", "title": "Annual local earned income tax reconciliation", "kind": "table",
                 "columns": [["psd", "Work PSD code", "text"], ["locality", "Municipality", "text"],
                             ["w2Count", "W-2s", "number"], ["wages", "Wages", "currency"],
                             ["q1", "Q1", "currency"], ["q2", "Q2", "currency"], ["q3", "Q3", "currency"],
                             ["q4", "Q4", "currency"], ["eit", "Earned income tax", "currency"],
                             ["lst", "Local services tax", "currency"], ["total", "Total withheld", "currency"],
                             ["paid", "Paid", "currency"], ["difference", "Difference", "currency"]],
                 "rows": rows,
                 "note": "Filed with the tax collector with the W-2 local copies (boxes 18 to 20) by the last day of "
                         "February."}]
    return {"rows": rows, "dueDate": local_annual_due_date(year), "formSections": sections, "warnings": warnings}


# ── W-2, W-3, W-2c / W-3c and the W-4 record (US reports P5) ─────────────────────────────────────────────────
W2_COMPARED_BOXES = (
    ("box1_wages", "Box 1 – Wages, tips, other compensation"),
    ("box2_federal_tax", "Box 2 – Federal income tax withheld"),
    ("box3_ss_wages", "Box 3 – Social Security wages"),
    ("box4_ss_tax", "Box 4 – Social Security tax withheld"),
    ("box5_medicare_wages", "Box 5 – Medicare wages and tips"),
    ("box6_medicare_tax", "Box 6 – Medicare tax withheld"),
    ("box16_state_wages", "Box 16 – State wages"),
    ("box17_state_tax", "Box 17 – State income tax"),
    ("box18_local_wages", "Box 18 – Local wages"),
    ("box19_local_tax", "Box 19 – Local income tax"),
)


def _yes(value) -> bool:
    return str(value or "").strip().lower() in ("true", "yes", "1")


def employee_address(emp) -> Optional[str]:
    parts = [getattr(emp, k, None) for k in ("address_line1", "address_line2", "address_town", "address_county",
                                              "address_postcode")]
    text = ", ".join(str(p).strip() for p in parts if p and str(p).strip())
    return text or None


def w2_figures(rows: list, *, tax_pay, fica_pay, ss_wage_base: float, accounts: dict, employee, employer: dict,
               pretax_elections: int = 0, locality_names: Optional[dict] = None) -> dict:
    """One employee's W-2 for a calendar year (specimen page 9) from their finalized payslips. rows:
    [(item, run, pay date)]. employer: name, ein, address. Box 6 includes the Additional Medicare tax, as on the
    real form. Pay is not reduced by 401(k) elections (the pay calculation doesn't apply them), so box 1 equals
    box 3 below the wage base and box 12 code D stays empty."""
    locality_names = locality_names or {}
    cf = getattr(employee, "compliance_fields", None) or {}
    box1 = _money(sum(float(tax_pay(i) or 0) for i, _r, _w in rows))
    fica = _money(sum(float(fica_pay(i) or 0) for i, _r, _w in rows))
    total = lambda col: _money(sum(float(getattr(i, col, 0) or 0) for i, _r, _w in rows))
    states, locals_ = {}, {}
    for item, _r, _w in rows:
        st = state_code(item.work_state) or (str(item.work_state or "").strip() or "—")
        e = states.setdefault(st, {"wages": 0.0, "tax": 0.0})
        e["wages"] += float(tax_pay(item) or 0)
        e["tax"] += float(item.state_income_tax or 0)
        if item.work_locality:
            l = locals_.setdefault(item.work_locality, {"wages": 0.0, "tax": 0.0})
            l["wages"] += float(tax_pay(item) or 0)
            l["tax"] += float(item.local_tax or 0)
    state_lines = [{"state": st, "employerStateId": accounts.get(st), "stateWages": _money(v["wages"]),
                    "stateIncomeTax": _money(v["tax"])}
                   for st, v in sorted(states.items()) if v["wages"] or v["tax"]]
    locality_lines = [{"locality": loc, "localityName": locality_names.get(loc) or loc, "localWages": _money(v["wages"]),
                       "localIncomeTax": _money(v["tax"])} for loc, v in sorted(locals_.items()) if v["wages"] or v["tax"]]
    ssn = cf.get("ssn")
    address = employee_address(employee)
    retirement = _yes(cf.get("retirement_plan_participant"))
    values = {
        "employer_name": employer.get("name"), "employer_ein": employer.get("ein"),
        "employer_address": employer.get("address"),
        "employee_name": employee.name, "employee_ssn": ssn_masked(ssn), "employee_address": address,
        "box1_wages": box1, "box2_federal_tax": total("federal_income_tax"),
        "box3_ss_wages": _money(min(fica, ss_wage_base)), "box4_ss_tax": total("social_security"),
        "box5_medicare_wages": fica, "box6_medicare_tax": total("medicare"),
        "box12_d": None, "box12_tt": None, "box12_tp": None,
        "box13_statutory_employee": False, "box13_retirement_plan": retirement, "box13_third_party_sick_pay": False,
        "box14_sdi": total("state_disability_insurance"), "box14_state_program": total("state_program_deductions"),
        "box16_state_wages": _money(sum(s["stateWages"] for s in state_lines)),
        "box17_state_tax": _money(sum(s["stateIncomeTax"] for s in state_lines)),
        "box18_local_wages": _money(sum(l["localWages"] for l in locality_lines)),
        "box19_local_tax": _money(sum(l["localIncomeTax"] for l in locality_lines)),
        "stateLines": state_lines, "localityLines": locality_lines,
    }
    warnings = []
    if not employer.get("ein"):
        warnings.append({"level": "WARNING", "code": "EIN_MISSING",
                         "message": "Your EIN isn't set; the W-2 can't be filed without it. Add it under "
                                    + _FIX.format(label="EIN") + "."})
    if not ssn:
        warnings.append({"level": "WARNING", "code": "SSN_MISSING",
                         "message": "This employee has no SSN. Add it under Edit employee before filing the W-2."})
    if not address:
        warnings.append({"level": "WARNING", "code": "ADDRESS_MISSING",
                         "message": "This employee has no home address (box f). Add it under Edit employee → Address."})
    if pretax_elections:
        warnings.append({"level": "WARNING", "code": "PRETAX_NOT_APPLIED",
                         "message": "This employee has pre-tax deduction elections (for example 401(k)), but the pay "
                                    "calculation doesn't take them off taxable pay, so box 1 isn't reduced and box 12 "
                                    "code D is empty. Check with your payroll provider before filing."})
    missing_ids = [s["state"] for s in state_lines if s["stateIncomeTax"] and not s["employerStateId"]]
    if missing_ids:
        warnings.append({"level": "WARNING", "code": "STATE_ACCOUNT_MISSING",
                         "message": f"No state withholding account number for {', '.join(missing_ids)} (box 15). Add "
                                    "it under " + _FIX.format(label="State Tax ID / Other states' withholding accounts")
                                    + "."})
    if not rows:
        warnings.append({"level": "INFO", "code": "NO_PAY",
                         "message": "No finalized US pay for this employee in the year; every box is 0."})
    boxes = [
        ("b", "Employer identification number (EIN)", employer.get("ein") or NOT_RECORDED, "text"),
        ("c", "Employer's name and address", ", ".join(x for x in (employer.get("name"), employer.get("address")) if x)
         or NOT_RECORDED, "text"),
        ("e/f", "Employee's name and address", ", ".join(x for x in (employee.name, address) if x), "text"),
        ("1", "Wages, tips, other compensation", values["box1_wages"], "currency"),
        ("2", "Federal income tax withheld", values["box2_federal_tax"], "currency"),
        ("3", "Social Security wages", values["box3_ss_wages"], "currency"),
        ("4", "Social Security tax withheld", values["box4_ss_tax"], "currency"),
        ("5", "Medicare wages and tips", values["box5_medicare_wages"], "currency"),
        ("6", "Medicare tax withheld (including Additional Medicare)", values["box6_medicare_tax"], "currency"),
        ("12a", "D – Elective deferrals to a 401(k) plan", NOT_RECORDED, "text"),
        ("12b", "TT – Qualified overtime compensation", "None recorded", "text"),
        ("12c", "TP – Qualified tips", "None recorded", "text"),
        ("13", "Statutory employee / Retirement plan / Third-party sick pay",
         f"No / {'Yes' if retirement else 'No'} / No", "text"),
        ("14", "Other – state disability insurance / state programmes",
         f"{values['box14_sdi']:,.2f} / {values['box14_state_program']:,.2f}", "text"),
    ]
    sections = [
        {"key": "boxes", "title": "Form W-2 – Wage and Tax Statement", "kind": "table",
         "columns": [["box", "Box", "text"], ["description", "Description", "text"], ["amount", "Amount", "mixed"]],
         "rows": [{"box": b, "description": d, "amount": v, "type": t} for b, d, v, t in boxes],
         "note": "Box 1 is the pay income tax was worked out on; boxes 3 and 5 are the pay Social Security and Medicare "
                 "were worked out on, box 3 capped at the yearly wage base. Qualified overtime (TT) and tips (TP) "
                 "aren't paid under separate pay codes, so none is recorded. The full SSN prints only on the PDF."},
        {"key": "state", "title": "Boxes 15 to 17 – state", "kind": "table",
         "columns": [["state", "State", "text"], ["employerStateId", "Employer's state ID", "text"],
                     ["stateWages", "State wages", "currency"], ["stateIncomeTax", "State income tax", "currency"]],
         "rows": [{**s, "employerStateId": s["employerStateId"] or NOT_RECORDED} for s in state_lines]},
        {"key": "local", "title": "Boxes 18 to 20 – local", "kind": "table",
         "columns": [["localityName", "Locality", "text"], ["localWages", "Local wages", "currency"],
                     ["localIncomeTax", "Local income tax", "currency"]], "rows": locality_lines},
    ]
    return {"values": values, "formSections": sections, "warnings": warnings}


def w2_differences(previous: dict, current: dict) -> list:
    """Boxes whose amount changed between a W-2 already produced and the figures now (for the W-2c)."""
    rows = []
    for key, label in W2_COMPARED_BOXES:
        before, after = _money(previous.get(key)), _money(current.get(key))
        if abs(before - after) >= 0.005:
            rows.append({"box": label, "key": key, "previous": before, "correct": after,
                         "difference": _money(after - before)})
    if (previous.get("employee_name") or "") != (current.get("employee_name") or ""):
        rows.append({"box": "Box e – Employee's name", "key": "employee_name", "previous": previous.get("employee_name"),
                     "correct": current.get("employee_name"), "difference": None})
    return rows


def w3_reconciliation(w2_values: list, quarters: list) -> tuple:
    """(W-3 totals, reconciliation rows against the year's four Forms 941, warnings). quarters: the 941 figures
    dicts (form_941 output) for Q1-Q4."""
    tot = lambda key: _money(sum(float(v.get(key) or 0) for v in w2_values))
    totals = {key: tot(key) for key, _label in W2_COMPARED_BOXES}
    totals["box14_sdi"] = tot("box14_sdi")
    q = lambda key: _money(sum(float(f.get(key) or 0) for f in quarters))
    checks = [
        ("Wages (W-3 box 1 / 941 line 2)", totals["box1_wages"], q("line2"), 0.005),
        ("Federal income tax withheld (box 2 / line 3)", totals["box2_federal_tax"], q("line3"), 0.005),
        ("Social Security wages (box 3 / line 5a)", totals["box3_ss_wages"], q("ssWages"), 0.005),
        ("Medicare wages (box 5 / line 5c)", totals["box5_medicare_wages"], q("medicareWages"), 0.005),
        ("Social Security tax, both shares (box 4 × 2 / line 5a)", _money(totals["box4_ss_tax"] * 2), q("ssTax"), 1.0),
    ]
    rows, warnings = [], []
    for label, w3, f941, tolerance in checks:
        diff = _money(w3 - f941)
        result = "Matched" if abs(diff) < 0.005 else ("Matched (rounding)" if abs(diff) < tolerance else
                                                     f"Differs by {diff:,.2f}")
        rows.append({"check": label, "w3": w3, "form941": f941, "result": result})
    if any(r["result"].startswith("Differs") for r in rows):
        warnings.append({"level": "WARNING", "code": "W3_941_DIFFER",
                         "message": "The W-3 totals don't match the four Forms 941 for the year. The SSA compares "
                                    "them with the IRS; correct the 941 (Form 941-X) or the W-2s before filing."})
    return totals, rows, warnings


def w4_record(employee, *, year: int, federal_withheld: float, pay_count: int) -> dict:
    """The W-4 on file for one employee (specimen page 4): what each step says and how it is used, with the
    federal income tax withheld so far in the year."""
    cf = getattr(employee, "compliance_fields", None) or {}
    money = lambda v: f"{float(v):,.2f}" if v is not None else "0.00"
    status = (employee.w4_filing_status or "").upper() or None
    vintage = employee.w4_form_vintage or None
    signed = cf.get("w4_signed_date")
    rows = [
        {"step": "Form version", "value": vintage or NOT_RECORDED,
         "use": "2020 or later uses Steps 1-4; earlier forms use withholding allowances"},
        {"step": "Step 1(c) – Filing status", "value": (status or "Not recorded (withheld as Single)").replace("_", " ").title(),
         "use": "Chooses the withholding table"},
        {"step": "Step 2 – Multiple jobs or spouse works", "value": "Checked" if employee.w4_step2_checkbox else "Not checked",
         "use": "Uses the higher withholding rate schedule when checked"},
        {"step": "Step 3 – Dependents credit (yearly)", "value": money(employee.w4_dependents_credit_annual),
         "use": "Reduces the yearly tax before it is spread over the pay periods"},
        {"step": "Step 4(a) – Other income (yearly)", "value": money(employee.w4_other_income_annual),
         "use": "Added to yearly pay before the tax is worked out"},
        {"step": "Step 4(b) – Deductions (yearly)", "value": NOT_RECORDED,
         "use": "Not kept in payroll; enter it as a lower Step 4(a) or ask the employee for a new W-4"},
        {"step": "Step 4(c) – Extra withholding per pay period", "value": money(employee.w4_extra_withholding_per_period),
         "use": "Added to every pay period's federal income tax"},
        {"step": "Allowances (pre-2020 form)", "value": str(employee.w4_allowances_claimed) if employee.w4_allowances_claimed is not None else "—",
         "use": "Used only with a form from before 2020"},
        {"step": "Nonresident alien", "value": "Yes" if employee.is_nonresident_alien else "No",
         "use": "Adds the nonresident alien amount before the tax table"},
        {"step": "Date signed", "value": signed or NOT_RECORDED, "use": "Keep the signed form for at least four years"},
    ]
    warnings = []
    if not status:
        warnings.append({"level": "WARNING", "code": "W4_MISSING",
                         "message": "No W-4 is recorded, so federal income tax is withheld as Single with no "
                                    "adjustments, as the IRS requires. Enter the employee's W-4 under Edit employee."})
    if not signed:
        warnings.append({"level": "INFO", "code": "W4_SIGNED_DATE_MISSING",
                         "message": "The date the employee signed the W-4 isn't recorded. Add it under Edit employee → "
                                    "W-4 signed date."})
    if vintage and vintage.isdigit() and int(vintage) < 2020:
        warnings.append({"level": "INFO", "code": "W4_PRE_2020",
                         "message": "This is a W-4 from before 2020. It stays valid, but a new employee or a change "
                                    "must use the current form."})
    sections = [
        {"key": "w4", "title": "Form W-4 on file", "kind": "table",
         "columns": [["step", "Step", "text"], ["value", "Recorded", "text"], ["use", "How payroll uses it", "text"]],
         "rows": rows},
        {"key": "withheld", "title": f"Federal income tax withheld in {year}", "kind": "table",
         "columns": [["label", "", "text"], ["value", "", "mixed"]],
         "rows": [{"label": "Finalized pay periods", "value": pay_count, "type": "number"},
                  {"label": "Federal income tax withheld", "value": _money(federal_withheld), "type": "currency"}]},
    ]
    return {"rows": rows, "formSections": sections, "warnings": warnings}
