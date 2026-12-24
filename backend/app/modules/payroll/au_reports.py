"""Australia statutory reports (Categories A and B of the 2026-27 specimen pack):
the financial year, the employer numbers and the sections each report shows
(Australia reports P1, 2026-12-24).

Only reads: the figures come from finalized payroll (Approved / Authorized /
Paid / Closed runs) through service.report_finalized_payslips and from the
Payday Super liabilities written when those payslips were generated. Nothing
here changes how PAYG, STSL or super is worked out. A missing employer number
refuses that report with what is missing, why and where to add it; it never
blocks payroll.
"""
from datetime import date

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
