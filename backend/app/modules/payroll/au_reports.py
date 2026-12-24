"""Australia statutory reports (Categories A and B of the 2026-27 specimen pack):
the financial year, the employer numbers and the sections each report shows
(Australia reports P1 STP Pay Event, P2 BAS W1/W2 and the state payroll-tax
return's projection, 2026-12-24).

Only reads: the figures come from finalized payroll (Approved / Authorized /
Paid / Closed runs) through service.report_finalized_payslips and from the
Payday Super liabilities written when those payslips were generated. Nothing
here changes how PAYG, STSL or super is worked out. A missing employer number
refuses that report with what is missing, why and where to add it; it never
blocks payroll.
"""
import re
from datetime import date, timedelta

from app.core.exceptions import BadRequestException

AU_PAYSLIP_COUNTRY_CODES = ("AU",)

NOT_RECORDED = "Not recorded"

_FIX = "My Organization → Edit organization → Tax & registration → {label} (or Company Compliance → Tax identifiers)"

# The pack's "Fields carried for each payee" table (STP Phase 2).
STP_FIELD_GROUPS = (
    ("Identity", "TFN, name, date of birth, address, payee ID, employment basis, start date"),
    ("Payment", "Pay date, period start and end, gross by income type, allowances, overtime, bonuses, deductions, "
                "salary sacrifice"),
    ("Tax", "PAYG withheld, tax treatment code, HELP, Medicare variations"),
    ("Super", "Qualifying earnings YTD, super liability YTD, fund details where reported"),
    ("Employer totals", "Total gross, PAYG and super for the event"),
)


def financial_year(on: date) -> tuple:
    """(first day, last day, "2026-27") of the Australian financial year (1 July - 30 June) containing `on`."""
    start_year = on.year if on.month >= 7 else on.year - 1
    return date(start_year, 7, 1), date(start_year + 1, 6, 30), f"{start_year}-{str(start_year + 1)[-2:]}"


def require_abn(form_name: str, employer_ids: dict) -> str:
    """The employer's ABN ("51 824 753 556"), or a refusal saying where to add it."""
    from app.modules.payroll.service import employer_reference_value

    abn = employer_reference_value("au_abn", employer_ids)
    if not abn:
        raise BadRequestException(
            f"{form_name} can't be produced: your ABN (Australian Business Number) isn't set. The ATO requires it "
            f"on every STP report. Add it under {_FIX.format(label='ABN')}, then generate again. Payroll is not affected."
        )
    return abn


def tfn_masked(value) -> str:
    """A TFN as shown on screen: only the last three digits (XXX XXX 321). The full TFN is never shown here."""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return f"XXX XXX {digits[-3:]}" if len(digits) >= 8 else NOT_RECORDED


def _money(value) -> float:
    return round(float(value or 0), 2)


def stp_pay_event(event_rows: list, year_rows: list, liabilities: dict, employees: dict, pay_date: date,
                  income_year: str, abn: str, bms_id) -> dict:
    """STP Pay Event (specimen page 5): every payee of this pay event with year-to-date gross, PAYG, super liability
    and qualifying earnings up to and including this pay date.

    event_rows / year_rows: [(payslip, run, pay date)] from report_finalized_payslips - this event's payslips and every
    finalized Australian payslip of the financial year up to this pay date. liabilities: payslip id -> its Payday Super
    liability. employees: employee id -> PayrollEmployee."""
    warnings = []
    payee_ids = []
    for item, _run, _when in event_rows:
        if item.employee_id not in payee_ids:
            payee_ids.append(item.employee_id)

    payees, totals = [], {"grossYtd": 0.0, "paygYtd": 0.0, "superYtd": 0.0, "qeYtd": 0.0}
    qe_complete = True
    for employee_id in payee_ids:
        items = [i for i, _r, _w in year_rows if i.employee_id == employee_id]
        employee = employees.get(employee_id)
        name = getattr(employee, "name", None) or next(
            (i.employee_name for i, _r, _w in event_rows if i.employee_id == employee_id), None)
        tfn = ((getattr(employee, "compliance_fields", None) or {}).get("tfn") or "").strip()
        if not tfn:
            warnings.append({"level": "WARNING", "code": "TFN_MISSING",
                             "message": f"{name} has no TFN, so it is shown as {NOT_RECORDED.lower()}. Add it under "
                                        "Employees → edit employee → TFN."})
        gross = _money(sum(float(i.gross_pay or 0) for i in items))
        payg = _money(sum(float(i.tds or 0) for i in items))
        super_ytd = _money(sum(float(i.employer_pension or 0) for i in items))
        missing = [i for i in items if i.id not in liabilities]
        if missing:
            qe_complete = False
            qe = NOT_RECORDED
            warnings.append({"level": "WARNING", "code": "QE_NOT_RECORDED",
                             "message": f"{name}: qualifying earnings were not recorded for {len(missing)} payslip(s) "
                                        "this financial year (Payday Super was not tracked when they were generated), "
                                        "so qualifying earnings YTD is left out for this payee."})
        else:
            qe = _money(sum(float(liabilities[i.id].qualifying_earnings or 0) for i in items))
            totals["qeYtd"] += qe
        totals["grossYtd"] += gross
        totals["paygYtd"] += payg
        totals["superYtd"] += super_ytd
        payees.append({"employeeId": employee_id, "payee": name, "tfn": tfn_masked(tfn),
                       "incomeType": "Salary and wages", "grossYtd": gross, "paygYtd": payg,
                       "superYtd": super_ytd, "qeYtd": qe})

    totals = {k: _money(v) for k, v in totals.items()}
    if not qe_complete:
        totals["qeYtd"] = NOT_RECORDED
    pay_events = len({when for _i, _r, when in year_rows})
    event_items = [i for i, _r, _w in event_rows]
    this_event = {"gross": _money(sum(float(i.gross_pay or 0) for i in event_items)),
                  "payg": _money(sum(float(i.tds or 0) for i in event_items)),
                  "stsl": _money(sum(float(i.study_loan_deduction or 0) for i in event_items)),
                  "super": _money(sum(float(i.employer_pension or 0) for i in event_items))}
    if not bms_id:
        warnings.append({"level": "WARNING", "code": "BMS_ID_MISSING",
                         "message": "Your STP software / BMS ID isn't set, so it is left blank. Add it under "
                                    + _FIX.format(label="STP software / BMS ID") + "."})

    details = [
        {"key": "abn", "label": "Employer ABN", "value": abn},
        {"key": "bmsId", "label": "Software / BMS ID", "value": bms_id or NOT_RECORDED},
        {"key": "eventType", "label": "Event type", "value": "Pay event (regular pay run)"},
        {"key": "payDate", "label": "Pay date", "value": pay_date.isoformat()},
        {"key": "incomeYear", "label": "Income year", "value": income_year},
        {"key": "payees", "label": "Payees included", "value": str(len(payees))},
        {"key": "status", "label": "Status", "value": "Generated - not lodged from here. Record the ATO receipt "
                                                      "when you lodge it."},
    ]
    rows = [dict(p) for p in payees]
    rows.append({"payee": "Total", "tfn": None, "incomeType": None, **totals, "total_row": True})
    sections = [
        {"key": "payees", "title": f"Payee amounts (year to date, after {pay_events} pay event"
                                   f"{'' if pay_events == 1 else 's'})", "kind": "table",
         "columns": [["payee", "Payee", "text"], ["tfn", "TFN", "text"], ["incomeType", "Income type", "text"],
                     ["grossYtd", "Gross YTD", "currency"], ["paygYtd", "PAYG YTD", "currency"],
                     ["superYtd", "Super liability YTD", "currency"], ["qeYtd", "Qualifying earnings YTD", "currency"]],
         "rows": rows,
         "note": "From 1 July 2026 every pay event carries year-to-date qualifying earnings and super liability, which "
                 "the ATO uses to monitor Payday Super."},
        {"key": "fields", "title": "Fields carried for each payee", "kind": "table",
         "columns": [["group", "Group", "text"], ["fields", "Fields", "text"]],
         "rows": [{"group": g, "fields": f} for g, f in STP_FIELD_GROUPS],
         "note": "STP Phase 2 income types are mapped from earnings codes."},
    ]
    return {"formDetails": details, "formSections": sections, "payees": payees, "totals": totals,
            "thisEvent": this_event, "payEvents": pay_events, "warnings": warnings}


# ── BAS PAYG withholding, W1 / W2 (A4, Australia reports P2) ─────────────────
BAS_CYCLES = ("MONTHLY", "QUARTERLY")
BAS_PAYMENT_FIX = "Payroll → Reports → Australia → Statutory records → ATO BAS payment"
FY_LABEL = re.compile(r"(\d{4})-(\d{2})")
BAS_QUARTER_KEY = re.compile(r"(\d{4}-\d{2})-Q([1-4])")
_MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def fy_start_year(label: str) -> int:
    """2026 for "2026-27"; refuses anything that isn't an Australian financial year."""
    match = FY_LABEL.fullmatch((label or "").strip())
    if not match or (int(match.group(1)) + 1) % 100 != int(match.group(2)):
        raise BadRequestException("The financial year must be written like 2026-27.")
    return int(match.group(1))


def _month_end(year: int, month: int) -> date:
    return date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)


def _next_business_day(day: date) -> date:
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def bas_period(financial_year_label: str, cycle: str, period: int) -> dict:
    """The BAS period `period` of a financial year: a month (1 = July ... 12 = June) for a monthly withholder, a
    quarter (1 = Jul-Sep ... 4 = Apr-Jun) for a quarterly one. Returns start, end, its statutory-record key
    ("2026-07" for a month, "2026-27-Q1" for a quarter), a label and the due date: the 21st of the next month
    (monthly), or 28 Oct / 28 Feb / 28 Apr / 28 Jul (quarterly); a weekend moves it to the next business day
    (public holidays are not modelled)."""
    start_year = fy_start_year(financial_year_label)
    cycle = (cycle or "").strip().upper()
    if cycle not in BAS_CYCLES:
        raise BadRequestException("The BAS cycle must be MONTHLY or QUARTERLY.")
    limit = 12 if cycle == "MONTHLY" else 4
    if not isinstance(period, int) or not 1 <= period <= limit:
        raise BadRequestException(f"Choose a {'month' if cycle == 'MONTHLY' else 'quarter'} of the financial year "
                                  f"(1 to {limit}).")
    first = 7 + (period - 1) * (1 if cycle == "MONTHLY" else 3)
    first_year, first_month = start_year + (first > 12), (first - 1) % 12 + 1
    last = first + (0 if cycle == "MONTHLY" else 2)
    last_year, last_month = start_year + (last > 12), (last - 1) % 12 + 1
    start, end = date(first_year, first_month, 1), _month_end(last_year, last_month)
    if cycle == "MONTHLY":
        key = f"{first_year}-{first_month:02d}"
        label = f"{_MONTH_NAMES[first_month - 1]} {first_year}"
        due = date(end.year + (end.month == 12), end.month % 12 + 1, 21)
    else:
        key = f"{financial_year_label.strip()}-Q{period}"
        label = (f"Q{period} {financial_year_label.strip()} "
                 f"({_MONTH_NAMES[first_month - 1]} - {_MONTH_NAMES[last_month - 1]})")
        due_month = {9: 10, 12: 2, 3: 4, 6: 7}[end.month]
        due = date(end.year + (due_month < end.month), due_month, 28)
    return {"start": start, "end": end, "key": key, "label": label, "cycle": cycle,
            "dueDate": _next_business_day(due)}


def bas_sections(rows: list, stp_by_run: dict, payments: list, period: dict, employer_cycle) -> dict:
    """BAS PAYG withholding (specimen: W1 total salary, wages and other payments; W2 amounts withheld) for one BAS
    period, from finalized Australian payroll by pay date, reconciled to the STP Pay Events generated for the same
    runs, with the ATO payments recorded for the period.

    rows: [(payslip, run, pay date)] from report_finalized_payslips. stp_by_run: run id -> the employerTotals of the
    latest generated STP Pay Event for that run (absent when none was generated). payments: active AU_BAS_PAYMENT
    statutory records for the period's key."""
    items = [i for i, _r, _w in rows]
    w1 = _money(sum(float(i.gross_pay or 0) for i in items))
    w2 = _money(sum(float(i.tds or 0) for i in items))
    stsl = _money(sum(float(i.study_loan_deduction or 0) for i in items))
    warnings = []

    runs: dict = {}
    for item, run, when in rows:
        entry = runs.setdefault(run.id, {"run": run.period_label, "payDate": when.isoformat(), "gross": 0.0,
                                         "payg": 0.0})
        entry["gross"] += float(item.gross_pay or 0)
        entry["payg"] += float(item.tds or 0)
    recon_rows, not_reported, differences = [], [], []
    for run_id, entry in sorted(runs.items(), key=lambda kv: kv[1]["payDate"]):
        gross, payg = _money(entry["gross"]), _money(entry["payg"])
        stp = stp_by_run.get(run_id)
        if stp is None:
            not_reported.append(entry["run"])
            recon_rows.append({"run": entry["run"], "payDate": entry["payDate"], "gross": gross, "payg": payg,
                               "stpGross": NOT_RECORDED, "stpPayg": NOT_RECORDED, "result": "No STP Pay Event"})
            continue
        stp_gross, stp_payg = _money(stp.get("gross_this_event")), _money(stp.get("payg_this_event"))
        matches = abs(stp_gross - gross) < 0.01 and abs(stp_payg - payg) < 0.01
        if not matches:
            differences.append(entry["run"])
        recon_rows.append({"run": entry["run"], "payDate": entry["payDate"], "gross": gross, "payg": payg,
                           "stpGross": stp_gross, "stpPayg": stp_payg,
                           "result": "Matches" if matches else "Differs - generate the STP Pay Event again"})
    if not_reported:
        warnings.append({"level": "WARNING", "code": "STP_NOT_GENERATED",
                         "message": f"No STP Pay Event was generated for {', '.join(not_reported)}. The ATO pre-fills "
                                    "W1 and W2 from STP, so generate it under Payroll → Reports → Australia → Single "
                                    "Touch Payroll (STP) Pay Event."})
    if differences:
        warnings.append({"level": "WARNING", "code": "STP_DIFFERS",
                         "message": f"The STP Pay Event for {', '.join(differences)} differs from finalized payroll "
                                    "(the payroll changed after it was generated). Generate it again."})

    paid = _money(sum(float((p.data or {}).get("amount") or 0) for p in payments)) if payments else None
    if not items:
        warnings.append({"level": "INFO", "code": "NO_AU_PAY",
                         "message": f"No finalized Australian pay has a pay date in {period['label']}: W1 and W2 are "
                                    "nil (a nil BAS may still be required)."})
    elif paid is None and w2:
        warnings.append({"level": "WARNING", "code": "BAS_PAYMENT_NOT_RECORDED",
                         "message": f"No ATO payment is recorded for {period['label']}. Record it under "
                                    f"{BAS_PAYMENT_FIX} once paid."})
    if employer_cycle and employer_cycle != period["cycle"]:
        warnings.append({"level": "WARNING", "code": "BAS_CYCLE_DIFFERS",
                         "message": f"Your organisation's BAS reporting cycle is {employer_cycle.lower()}, but this "
                                    f"report was generated {period['cycle'].lower()}. Check the cycle the ATO gave you."})
    elif not employer_cycle:
        warnings.append({"level": "INFO", "code": "BAS_CYCLE_NOT_SET",
                         "message": "Your BAS reporting cycle isn't set. Add it under "
                                    + _FIX.format(label="BAS reporting cycle") + "."})

    details = [
        {"key": "period", "label": "BAS period", "value": period["label"]},
        {"key": "cycle", "label": "Reporting cycle", "value": period["cycle"].title()},
        {"key": "payDates", "label": "Pay dates", "value": f"{period['start'].isoformat()} to {period['end'].isoformat()}"},
        {"key": "dueDate", "label": "Due date", "value": period["dueDate"].isoformat()},
        {"key": "status", "label": "Status", "value": "Generated - not lodged from here. Lodge the BAS through ATO "
                                                      "Online services or your BAS agent, then record the payment."},
    ]
    summary = [
        {"key": "w1", "label": "W1 Total salary, wages and other payments", "value": w1, "type": "currency"},
        {"key": "w2", "label": "W2 Amounts withheld from payments shown at W1", "value": w2, "type": "currency"},
        {"key": "stsl", "label": "of which study and training loan repayments", "value": stsl, "type": "currency"},
        {"key": "paid", "label": "Paid to the ATO (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance (W2 - paid)",
         "value": _money(w2 - paid) if paid is not None else NOT_RECORDED, "type": "currency"},
    ]
    sections = [
        {"key": "summary", "title": "PAYG withholding", "kind": "list", "rows": summary,
         "note": "From finalized Australian payroll with a pay date in the period. W2 includes STSL."},
        {"key": "stp", "title": "Reconciliation to STP Pay Events", "kind": "table",
         "columns": [["run", "Pay run", "text"], ["payDate", "Pay date", "date"], ["gross", "Payroll gross", "currency"],
                     ["payg", "Payroll PAYG", "currency"], ["stpGross", "STP gross", "currency"],
                     ["stpPayg", "STP PAYG", "currency"], ["result", "Result", "text"]],
         "rows": recon_rows,
         "note": "Each finalized pay run in the period against the STP Pay Event generated for it."},
        {"key": "payments", "title": "ATO payments recorded", "kind": "table",
         "columns": [["paidDate", "Paid on", "date"], ["amount", "Amount", "currency"], ["reference", "Reference", "text"]],
         "rows": [{"paidDate": (p.data or {}).get("paidDate"), "amount": (p.data or {}).get("amount"),
                   "reference": (p.data or {}).get("reference")} for p in payments],
         "note": "Typed in under " + BAS_PAYMENT_FIX + "."},
    ]
    return {"w1": w1, "w2": w2, "stsl": stsl, "paid": paid, "employeeCount": len({i.employee_id for i in items}),
            "formDetails": details, "formSections": sections, "warnings": warnings}


# ── State payroll tax return: the year's projection (A5, Australia reports P2) ──
def payroll_tax_projection(state: str, ytd_wages: float, ytd_super: float, months_elapsed: int,
                           annual_tax, registration, charged: float) -> dict:
    """The return's year view: taxable wages so far this financial year (wages + super guarantee, which every state
    taxes), projected to a full year at the same monthly rate, the payroll tax that projection attracts under the
    state's threshold and rates (`annual_tax`: the payroll engine's own annual formula; None when the state's rates
    aren't configured) and whether the employer is expected to be liable."""
    taxable = _money(ytd_wages + ytd_super)
    projected = _money(taxable / months_elapsed * 12) if months_elapsed else 0.0
    warnings = []
    if annual_tax is None:
        status = "Projection not available - the state's payroll-tax rates are not configured"
        warnings.append({"level": "WARNING", "code": "PAYROLL_TAX_RATES_NOT_CONFIGURED",
                         "message": f"{state} payroll-tax rates are not configured, so the year can't be projected. "
                                    "The payroll tax charged by payroll is still shown."})
    elif annual_tax <= 0:
        status = "Below the threshold - no payroll tax expected for the year"
    else:
        status = "Liable - projected taxable wages are above the threshold"
        if not registration:
            warnings.append({"level": "WARNING", "code": "PAYROLL_TAX_NOT_REGISTERED",
                             "message": f"Projected {state} wages are above the threshold, but no {state} payroll-tax "
                                        "registration number is recorded. Register with the state revenue office, then "
                                        "add it under " + _FIX.format(label=f"{state} payroll tax registration number")
                                        + "."})
    rows = [
        {"key": "registration", "label": "Registration number", "value": registration or NOT_RECORDED},
        {"key": "ytdWages", "label": "Wages paid this financial year", "value": _money(ytd_wages), "type": "currency"},
        {"key": "ytdSuper", "label": "Super guarantee this financial year", "value": _money(ytd_super),
         "type": "currency"},
        {"key": "ytdTaxable", "label": "Taxable wages this financial year", "value": taxable, "type": "currency"},
        {"key": "projected", "label": f"Projected taxable wages for the year ({months_elapsed} of 12 months so far)",
         "value": projected, "type": "currency"},
        {"key": "projectedTax", "label": "Projected payroll tax for the year",
         "value": _money(annual_tax) if annual_tax is not None else NOT_RECORDED, "type": "currency"},
        {"key": "charged", "label": "Payroll tax charged by payroll in this return period", "value": _money(charged),
         "type": "currency"},
        {"key": "status", "label": "Status", "value": status},
    ]
    return {"status": status, "taxableYtd": taxable, "projected": projected,
            "projectedTax": _money(annual_tax) if annual_tax is not None else None, "rows": rows,
            "warnings": warnings}
