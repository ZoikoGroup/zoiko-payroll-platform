"""South Africa statutory reports (Categories A and B of the 2026/27 specimen pack; South Africa reports P1-P6,
2026-12-30): EMP201, EMP501 interim / annual, IRP5 / IT3(a), the EMP601 / EMP701 register, the UIF declaration and
the UI-19 starters and leavers.

Pure functions: the generators in service.py read finalized South African payroll (Approved / Authorized / Paid /
Closed runs, by pay date) through south_africa_filing, the employee records and the SARS payments recorded under
Payroll -> Reports -> SARS Filing, and pass plain rows here. Nothing here changes how PAYE, UIF, SDL or ETI is
worked out, and a missing number never blocks payroll: the report says what is missing and where to add it.

The SARS income-tax number and the ID number are masked on screen and in Excel / CSV; the form PDF prints them in
full. IRP5 source codes are shown "to confirm against the SARS code list" (decision D3).
"""
from datetime import date, timedelta

from app.modules.payroll.caribbean_reports import (
    EMPLOYEE_FIX, EMPLOYER_FIX, NOT_RECORDED, mask_id, money, names, warning,
)

SARS_FILING_FIX = "Payroll -> Reports -> SARS Filing -> Payments to SARS"
UI19_FIX = "Payroll -> Employees -> the employee -> Statutory details -> UI-19 leaving reason"

# UI-19 reasons for leaving (Department of Employment and Labour). Stored as the label; uFiling's numeric code is not
# printed until it is checked against the current uFiling list.
UI19_REASONS = (
    "Resigned", "Dismissed", "Contract expired", "Retrenched", "Retired", "Deceased", "Constructive dismissal",
    "Insolvency / liquidation", "Maternity / adoption", "Illness / medically boarded", "Transfer to another branch",
    "Absconded", "Business closed", "Voluntary severance package", "Reduced working time", "Parental leave",
    "Commissioning parental",
)

# UIF: 1% employee + 1% employer on remuneration up to R17,712 a month (2026/27 specimen). The engine applies the
# ceiling from the pack; the report only says which ceiling the specimen prints.
UIF_MONTHLY_CEILING = 17712.00

# IRP5 lines -> SARS source code shown on the certificate, all marked "to confirm" (D3).
IRP5_SOURCE_CODES = {
    "SALARY": "3601", "OVERTIME": "3607", "BONUS": "3605", "COMMISSION": "3606", "LEAVE_PAYOUT": None,
    "TRAVEL_FIXED": "3701", "PAYE": "4102", "UIF_TOTAL": "4141", "SDL": "4142", "RETIREMENT_EMPLOYEE": "4001",
    "MEDICAL_CREDIT": "4116",
}
IRP5_LINE_LABELS = {
    "SALARY": "Salary", "OVERTIME": "Overtime", "BONUS": "Bonus", "COMMISSION": "Commission",
    "LEAVE_PAYOUT": "Leave paid out", "TRAVEL_FIXED": "Travel allowance (fixed)", "PAYE": "PAYE deducted",
    "UIF_TOTAL": "UIF (employee + employer)", "SDL": "SDL (employer)",
    "RETIREMENT_EMPLOYEE": "Retirement fund contributions (employee)", "MEDICAL_CREDIT": "Medical scheme fees tax credit",
}
CODES_NOTE = "Source codes are shown to confirm against the current SARS source-code list before filing."


# ── due dates ────────────────────────────────────────────────────────────────────────────────────────────────────
def preceding_business_day(d: date, holidays=()) -> date:
    while d.weekday() >= 5 or d in holidays:
        d -= timedelta(days=1)
    return d


def monthly_due_date(year: int, month: int, holidays=()) -> date:
    """EMP201 / UIF declaration / UI-19 for a calendar month: the 7th of the next month, moved back to the preceding
    business day when it is a weekend or a public holiday given in `holidays`."""
    nxt = date(year + (month == 12), month % 12 + 1, 7)
    return preceding_business_day(nxt, set(holidays))


def tax_year_months(tax_year: int) -> list:
    """(year, month) of a SARS tax year: tax year 2027 = March 2026 to February 2027."""
    return [(tax_year - 1, m) for m in range(3, 13)] + [(tax_year, m) for m in (1, 2)]


def interim_months(tax_year: int) -> list:
    return [(tax_year - 1, m) for m in range(3, 9)]


def emp501_interim_due(tax_year: int) -> date:
    """Interim EMP501 (March - August) is due by 31 October."""
    return date(tax_year - 1, 10, 31)


def emp501_annual_due(tax_year: int) -> date:
    """Annual EMP501 and the IRP5 / IT3(a) certificates: filing season 1 April - 31 May after the tax year."""
    return date(tax_year, 5, 31)


def month_label(year: int, month: int) -> str:
    return date(year, month, 1).strftime("%B %Y")


def tax_year_label(tax_year: int) -> str:
    return f"Tax year {tax_year} (1 March {tax_year - 1} - 28/29 February {tax_year})"


# ── shared ───────────────────────────────────────────────────────────────────────────────────────────────────────
EMPLOYER_IDS = (("paye", "PAYE reference (7xxxxxxxxx)"), ("uif", "UIF reference (Uxxxxxxxxx)"),
                ("sdl", "SDL reference (Lxxxxxxxxx)"))


def employer_details(name, ids: dict, period_text: str, due=None, keys=("paye", "uif", "sdl")) -> list:
    details = [{"key": "employer", "label": "Employer", "value": name or NOT_RECORDED}]
    for key, label in EMPLOYER_IDS:
        if key in keys:
            details.append({"key": key, "label": label, "value": ids.get(key) or NOT_RECORDED})
    details.append({"key": "period", "label": "Period", "value": period_text})
    if due:
        details.append({"key": "dueDate", "label": "Due date", "value": due.isoformat(), "type": "date"})
    return details


def missing_employer_ids(ids: dict, keys=("paye",)) -> list:
    out = []
    labels = dict(EMPLOYER_IDS)
    for key in keys:
        if not ids.get(key):
            out.append(warning("WARNING", f"{key.upper()}_REFERENCE_MISSING",
                               f"No {labels[key].split(' (')[0]} is recorded for the employer. Add it under "
                               f"{EMPLOYER_FIX} (or the approved SARS registration)."))
    return out


def missing_tax_numbers(rows: list) -> list:
    missing = [r for r in rows if not r.get("taxNumber")]
    if not missing:
        return []
    return [warning("WARNING", "TAX_NUMBER_MISSING",
                    f"No SARS income-tax number is recorded for {names(missing)}. Add it under {EMPLOYEE_FIX}; SARS "
                    "matches PAYE to the employee by it.")]


def due_note(blocked_reason) -> list:
    if not blocked_reason:
        return []
    return [warning("INFO", "HOLIDAYS_NOT_RECORDED",
                    "The due date moves back over weekends only: " + blocked_reason + ". Add South African public "
                    "holidays under Payroll -> Holidays to move it over holidays too.")]


def payment_check(due: float, payments: list, period_label: str) -> tuple:
    """(paid or None, balance or "Not recorded", result text, warnings). payments: [{paidDate, amount, reference}]."""
    if not payments:
        warnings = [] if not due else [warning(
            "WARNING", "PAYMENT_NOT_RECORDED",
            f"No payment to SARS is recorded for {period_label}. Record it under {SARS_FILING_FIX} once it is paid.")]
        return None, NOT_RECORDED, "No payment recorded" if due else "Nothing due", warnings
    paid = money(sum(float(p.get("amount") or 0) for p in payments))
    balance = money(due - paid)
    if abs(balance) < 0.01:
        return paid, 0.0, "Paid in full", []
    if balance > 0:
        return paid, balance, "Underpaid", [warning(
            "WARNING", "PAYMENT_SHORT",
            f"SARS was paid R{paid:,.2f}, R{balance:,.2f} less than the R{due:,.2f} due for {period_label}.")]
    return paid, balance, "Overpaid", [warning(
        "WARNING", "PAYMENT_OVER",
        f"SARS was paid R{paid:,.2f}, R{-balance:,.2f} more than the R{due:,.2f} due for {period_label}.")]


PAYMENT_COLUMNS = [["paidDate", "Paid on", "date"], ["amount", "Amount", "currency"],
                   ["reference", "Payment reference (PRN)", "text"]]


# ── EMP201 (P2) ──────────────────────────────────────────────────────────────────────────────────────────────────
def emp201_sections(rows: list, emp201: dict, payments: list, period_label: str) -> dict:
    """EMP201 monthly employer declaration (specimen): each employee's remuneration, PAYE, UIF and SDL, the
    declaration (PAYE less ETI, UIF, SDL, total payable) and the payment to SARS. emp201 is
    south_africa_filing.build_za_emp201 for the month, so the totals are exactly what the SARS Filing tab shows."""
    cols = ("remuneration", "paye", "uifEmployee", "uifEmployer", "sdl", "eti")
    out = []
    for r in rows:
        out.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "taxNumber": mask_id(r.get("taxNumber")),
                    **{k: money(r[k]) for k in cols}})
    totals = {k: money(sum(r[k] for r in out)) for k in cols}
    if out:
        out.append({"employee": "Total", "taxNumber": "", **totals, "total": True})
    paye, eti = money(emp201["paye"]), money(emp201["etiUtilised"])
    uif, sdl, due = money(emp201["uif"]), money(emp201["sdl"]), money(emp201["amountDue"])
    declaration = [
        {"key": "payeBeforeEti", "label": "PAYE (before ETI)", "value": paye, "type": "currency"},
        {"key": "eti", "label": "Less: Employment Tax Incentive utilised", "value": eti, "type": "currency"},
        {"key": "payePayable", "label": "PAYE payable", "value": money(paye - eti), "type": "currency"},
        {"key": "uif", "label": "UIF (employee 1% + employer 1%)", "value": uif, "type": "currency"},
        {"key": "sdl", "label": "SDL (employer 1%)", "value": sdl, "type": "currency"},
        {"key": "total", "label": "Total payable to SARS", "value": due, "type": "currency"},
    ]
    paid, balance, result, pay_warnings = payment_check(due, payments, period_label)
    payment = [
        {"key": "due", "label": "Total payable", "value": due, "type": "currency"},
        {"key": "paid", "label": "Paid to SARS (recorded)", "value": paid if paid is not None else NOT_RECORDED,
         "type": "currency"},
        {"key": "balance", "label": "Balance", "value": balance, "type": "currency"},
        {"key": "result", "label": "Result", "value": result},
    ]
    warnings = missing_tax_numbers(rows) + pay_warnings
    if money(totals["eti"]) and not eti:
        warnings.append(warning("INFO", "ETI_NOT_UTILISED",
                                f"Payslips show R{totals['eti']:,.2f} ETI, but none is offset against PAYE: the ETI "
                                "ledger has no claim for the month or the ETI offset policy is not set."))
    for text in emp201.get("warnings") or []:
        warnings.append(warning("INFO", "EMP201_NOTE", text))
    if not rows:
        warnings.append(warning("INFO", "NO_ZA_PAY", f"No finalized South African payroll was paid in {period_label}."))
    sections = [
        {"key": "employees", "title": f"Employees - {period_label}", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["taxNumber", "Income-tax no.", "text"],
                     ["remuneration", "Remuneration", "currency"], ["paye", "PAYE", "currency"],
                     ["uifEmployee", "UIF employee", "currency"], ["uifEmployer", "UIF employer", "currency"],
                     ["sdl", "SDL", "currency"], ["eti", "ETI (payslip)", "currency"]],
         "rows": out, "note": "From finalized South African payslips paid in the month (Approved, Authorized, Paid "
                              "or Closed runs)."},
        {"key": "declaration", "title": "EMP201 declaration", "kind": "rows", "rows": declaration},
        {"key": "payment", "title": "Payment to SARS", "kind": "rows", "rows": payment},
    ]
    if payments:
        sections.append({"key": "payments", "title": "Payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
                         "rows": payments})
    return {"formSections": sections, "warnings": warnings, "totals": totals}


# ── EMP501 interim / annual (P3) ─────────────────────────────────────────────────────────────────────────────────
def emp501_sections(months: list, certificates: list, period_label: str, closed: bool, missing_tax: list) -> dict:
    """EMP501 reconciliation (specimen): month by month the EMP201 liability (PAYE less ETI, UIF, SDL) against the
    payments to SARS, then the IRP5 / IT3(a) certificates against the PAYE declared. months: [{month, label, paye,
    eti, uif, sdl, liability, paid (None = not recorded)}]; certificates: south_africa_filing.build_za_certificates."""
    out, unpaid, short = [], [], []
    for m in months:
        paid = m["paid"]
        diff = money(m["liability"] - (paid or 0))
        out.append({"month": m["label"], "paye": money(m["paye"]), "eti": money(m["eti"]), "uif": money(m["uif"]),
                    "sdl": money(m["sdl"]), "liability": money(m["liability"]),
                    "paid": money(paid) if paid is not None else NOT_RECORDED, "difference": diff,
                    "result": ("Nothing due" if not m["liability"] and not paid else
                               "Matched" if abs(diff) < 0.01 else "No payment recorded" if paid is None else
                               "Underpaid" if diff > 0 else "Overpaid")})
        if m["liability"] and paid is None:
            unpaid.append(m["label"])
        elif abs(diff) >= 0.01:
            short.append(f"{m['label']} ({diff:,.2f})")
    keys = ("paye", "eti", "uif", "sdl", "liability")
    totals = {k: money(sum(r[k] for r in out)) for k in keys}
    totals["paid"] = money(sum(r["paid"] for r in out if isinstance(r["paid"], float)))
    totals["difference"] = money(totals["liability"] - totals["paid"])
    if out:
        out.append({"month": "Total", **totals, "result": "", "total": True})
    cert_paye = money(sum(float(c["lines"]["PAYE"]) for c in certificates))
    irp5 = sum(1 for c in certificates if c["certificateType"] == "IRP5")
    cert_diff = money(cert_paye - totals["paye"])
    matched = not unpaid and not short and abs(cert_diff) < 0.01 and not missing_tax
    summary = [
        {"key": "certificates", "label": "Certificates (IRP5 / IT3(a))", "value": f"{irp5} / {len(certificates) - irp5}"},
        {"key": "certificatePaye", "label": "PAYE on the certificates", "value": cert_paye, "type": "currency"},
        {"key": "declaredPaye", "label": "PAYE declared on the EMP201s (before ETI)", "value": totals["paye"],
         "type": "currency"},
        {"key": "certificateDifference", "label": "Difference (certificates - EMP201s)", "value": cert_diff,
         "type": "currency"},
        {"key": "liability", "label": "EMP201 liability for the period", "value": totals["liability"], "type": "currency"},
        {"key": "paid", "label": "Paid to SARS (recorded)", "value": totals["paid"], "type": "currency"},
        {"key": "status", "label": "Reconciliation", "value": "Matched" if matched else "Mismatch"},
    ]
    warnings = []
    if unpaid:
        warnings.append(warning("WARNING", "PAYMENT_NOT_RECORDED",
                                f"No payment to SARS is recorded for {', '.join(unpaid)}. Record each one under "
                                f"{SARS_FILING_FIX}."))
    if short:
        warnings.append(warning("WARNING", "PAYMENT_DIFFERS",
                                "Payments to SARS differ from the EMP201 liability for " + ", ".join(short) + "."))
    if abs(cert_diff) >= 0.01:
        warnings.append(warning("WARNING", "CERTIFICATES_DIFFER",
                                f"PAYE on the certificates is R{cert_paye:,.2f}; the EMP201s declare "
                                f"R{totals['paye']:,.2f}."))
    if missing_tax:
        warnings.append(warning("WARNING", "TAX_NUMBER_MISSING",
                                f"No SARS income-tax number is recorded for {names(missing_tax)}. Every IRP5 / IT3(a) "
                                f"needs it; add it under {EMPLOYEE_FIX}."))
    if not closed:
        warnings.append(warning("INFO", "YEAR_NOT_CLOSED",
                                f"{period_label} isn't finished yet: this shows the months so far. Generate it again "
                                "after the last month's payroll is finalized."))
    cert_rows = [{"employeeId": c["employeeId"], "employee": c["employeeName"], "taxNumber": c["taxNumberMasked"]
                  or NOT_RECORDED, "type": c["certificateType"], "paye": money(c["lines"]["PAYE"]),
                  "uif": money(c["lines"]["UIF_EMPLOYEE"])} for c in certificates]
    sections = [
        {"key": "months", "title": f"EMP201s and payments - {period_label}", "kind": "table",
         "columns": [["month", "Month", "text"], ["paye", "PAYE", "currency"], ["eti", "ETI", "currency"],
                     ["uif", "UIF", "currency"], ["sdl", "SDL", "currency"], ["liability", "Liability", "currency"],
                     ["paid", "Paid", "currency"], ["difference", "Difference", "currency"],
                     ["result", "Result", "text"]],
         "rows": out, "note": "Each month's EMP201 from finalized South African payslips paid in that month; payments "
                              "are those recorded under SARS Filing."},
        {"key": "reconciliation", "title": "Reconciliation", "kind": "rows", "rows": summary},
        {"key": "certificates", "title": "Certificates in this reconciliation", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["taxNumber", "Income-tax no.", "text"],
                     ["type", "Certificate", "text"], ["paye", "PAYE", "currency"], ["uif", "UIF (employee)", "currency"]],
         "rows": cert_rows},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": {**totals, "certificatePaye": cert_paye,
                                                                         "certificates": len(certificates),
                                                                         "matched": matched}}


# ── IRP5 / IT3(a) (P4) ───────────────────────────────────────────────────────────────────────────────────────────
def _code(line: str) -> str:
    code = IRP5_SOURCE_CODES.get(line)
    return f"{code} (to confirm)" if code else "-"


def irp5_sections(employee: dict, lines: dict, employer_uif: float, sdl: float, tax_year: int) -> dict:
    """IRP5 / IT3(a) certificate (specimen): the employee's details, income by source code, deductions and the
    taxes for the tax year. lines: the canonical certificate lines (south_africa_filing.ZA_CERTIFICATE_LINES) as
    numbers. IT3(a) when no PAYE was deducted."""
    paye = money(lines.get("PAYE"))
    cert = "IRP5" if paye > 0 else "IT3(a)"
    income_keys = ("SALARY", "OVERTIME", "BONUS", "COMMISSION", "LEAVE_PAYOUT", "TRAVEL_FIXED")
    income = [{"code": _code(k), "description": IRP5_LINE_LABELS[k], "amount": money(lines.get(k))}
              for k in income_keys if money(lines.get(k))]
    gross = money(sum(r["amount"] for r in income))
    income.append({"code": "3699 (to confirm)", "description": "Total remuneration", "amount": gross, "total": True})
    deductions = [{"code": _code("RETIREMENT_EMPLOYEE"), "description": IRP5_LINE_LABELS["RETIREMENT_EMPLOYEE"],
                   "amount": money(lines.get("RETIREMENT_EMPLOYEE"))},
                  {"code": _code("MEDICAL_CREDIT"), "description": IRP5_LINE_LABELS["MEDICAL_CREDIT"],
                   "amount": money(lines.get("MEDICAL_CREDIT"))}]
    uif_total = money(float(lines.get("UIF_EMPLOYEE") or 0) + employer_uif)
    taxes = [{"code": _code("PAYE"), "description": IRP5_LINE_LABELS["PAYE"], "amount": paye},
             {"code": _code("UIF_TOTAL"), "description": IRP5_LINE_LABELS["UIF_TOTAL"], "amount": uif_total},
             {"code": _code("SDL"), "description": IRP5_LINE_LABELS["SDL"], "amount": money(sdl)}]
    details = [
        {"key": "employee", "label": "Employee", "value": employee["name"]},
        {"key": "taxNumber", "label": "Income-tax number", "value": mask_id(employee.get("taxNumber"))},
        {"key": "idNumber", "label": "ID / passport number", "value": mask_id(employee.get("idNumber"))},
        {"key": "certificate", "label": "Certificate", "value": cert},
        {"key": "taxYear", "label": "Tax year", "value": tax_year_label(tax_year)},
        {"key": "employedFrom", "label": "Employed from", "value": employee.get("from") or NOT_RECORDED},
        {"key": "employedTo", "label": "Employed to", "value": employee.get("to") or "-"},
    ]
    columns = [["code", "Code", "text"], ["description", "Description", "text"], ["amount", "Amount", "currency"]]
    warnings = []
    if not employee.get("taxNumber"):
        warnings.append(warning("WARNING", "TAX_NUMBER_MISSING",
                                f"No SARS income-tax number is recorded for {employee['name']}. Add it under "
                                f"{EMPLOYEE_FIX}; SARS rejects a certificate without it."))
    if not employee.get("idNumber"):
        warnings.append(warning("WARNING", "ID_NUMBER_MISSING",
                                f"No ID or passport number is recorded for {employee['name']}. Add it under "
                                f"{EMPLOYEE_FIX}."))
    if not gross:
        warnings.append(warning("INFO", "NO_ZA_PAY",
                                f"No finalized South African pay for {employee['name']} in tax year {tax_year}."))
    warnings.append(warning("INFO", "SOURCE_CODES_TO_CONFIRM", CODES_NOTE))
    sections = [
        {"key": "details", "title": f"{cert} - tax year {tax_year}", "kind": "rows", "rows": details},
        {"key": "income", "title": "Income", "kind": "table", "columns": columns, "rows": income, "note": CODES_NOTE},
        {"key": "deductions", "title": "Deductions and credits", "kind": "table", "columns": columns,
         "rows": deductions},
        {"key": "taxes", "title": "Employees' tax, UIF and SDL", "kind": "table", "columns": columns, "rows": taxes,
         "note": "From finalized South African payslips paid in the tax year (the same figures as the EMP501)."},
    ]
    return {"formSections": sections, "warnings": warnings, "certificate": cert, "gross": gross, "paye": paye}


# ── EMP601 / EMP701 register (P4) ────────────────────────────────────────────────────────────────────────────────
ARTIFACT_LABELS = {"EMP201": "EMP201", "EMP501_INTERIM": "EMP501 (interim)", "EMP501_ANNUAL": "EMP501 (annual)",
                   "IRP5": "IRP5", "IT3A": "IT3(a)", "CANCELLATION": "Certificate cancellation"}


def emp601_701_sections(artifacts: list, tax_year: int) -> dict:
    """EMP601 (certificate cancellations) and EMP701 (changes to an earlier EMP201 / EMP501) register: every SARS
    document of the tax year that was cancelled or replaced by a newer version (SARS Filing -> SARS artefacts).
    artifacts: [{id, type, period, version, status, supersedesId, receipt, createdAt}]."""
    emp601, emp701 = [], []
    for a in artifacts:
        row = {"document": ARTIFACT_LABELS.get(a["type"], a["type"]), "period": a["period"], "version": a["version"],
               "status": a["status"].title(), "replaces": f"#{a['supersedesId']}" if a.get("supersedesId") else "-",
               "receipt": a.get("receipt") or "-", "date": a.get("createdAt")}
        (emp601 if a["type"] in ("CANCELLATION", "IRP5", "IT3A") else emp701).append(row)
    columns = [["document", "Document", "text"], ["period", "Period", "text"], ["version", "Version", "text"],
               ["status", "Status", "text"], ["replaces", "Replaces", "text"], ["receipt", "SARS receipt", "text"],
               ["date", "Recorded", "date"]]
    warnings = []
    if not emp601 and not emp701:
        warnings.append(warning("INFO", "NO_CORRECTIONS",
                                f"No SARS document of tax year {tax_year} was cancelled or replaced, so no EMP601 or "
                                "EMP701 is needed."))
    if any(r["status"] == "Draft" for r in emp601 + emp701):
        warnings.append(warning("INFO", "DRAFT_CORRECTIONS",
                                "Some corrections are still Draft: approve and submit them under SARS Filing -> SARS "
                                "artefacts."))
    sections = [
        {"key": "emp601", "title": "EMP601 - certificate cancellations", "kind": "table", "columns": columns,
         "rows": emp601, "note": "IRP5 / IT3(a) certificates cancelled or replaced by a new version."},
        {"key": "emp701", "title": "EMP701 - changes to EMP201 / EMP501 declarations", "kind": "table",
         "columns": columns, "rows": emp701,
         "note": "Declarations replaced by a newer version after they were recorded."},
        {"key": "summary", "title": "Summary", "kind": "rows", "rows": [
            {"key": "emp601", "label": "Certificate cancellations (EMP601)", "value": len(emp601)},
            {"key": "emp701", "label": "Declaration changes (EMP701)", "value": len(emp701)}]},
    ]
    return {"formSections": sections, "warnings": warnings, "counts": (len(emp601), len(emp701))}


# ── UIF declaration (P5) ─────────────────────────────────────────────────────────────────────────────────────────
def uif_sections(rows: list, excluded: list, period_label: str) -> dict:
    """UIF monthly declaration (specimen, uFiling): per employee the ID number, gross remuneration, UIF remuneration
    (capped by the engine at the monthly ceiling), 1% employee and 1% employer; the employees excluded from UIF
    with the reason. rows: _za_employee_rows; excluded: [{employeeName, reason}]."""
    excluded_names = {e["employeeName"] for e in excluded}
    out, odd, unexplained = [], [], []
    for r in rows:
        if r["employeeName"] in excluded_names and not (r["uifEmployee"] or r["uifEmployer"]):
            continue
        out.append({"employeeId": r["employeeId"], "employee": r["employeeName"], "idNumber": mask_id(r.get("idNumber")),
                    "gross": money(r["gross"]), "uifBase": money(r["uifBase"]),
                    "uifEmployee": money(r["uifEmployee"]), "uifEmployer": money(r["uifEmployer"]),
                    "uifTotal": money(r["uifEmployee"] + r["uifEmployer"])})
        expected = money(r["uifBase"] * 0.01)
        if r["uifBase"] and (abs(r["uifEmployee"] - expected) > 0.02 or abs(r["uifEmployer"] - expected) > 0.02):
            odd.append(r)
        if r["gross"] and not r["uifEmployee"]:
            unexplained.append(r)
    keys = ("gross", "uifBase", "uifEmployee", "uifEmployer", "uifTotal")
    totals = {k: money(sum(r[k] for r in out)) for k in keys}
    if out:
        out.append({"employee": "Total", "idNumber": "", **totals, "total": True})
    warnings = []
    no_id = [r for r in rows if not r.get("idNumber") and r["employeeName"] not in excluded_names]
    if no_id:
        warnings.append(warning("WARNING", "ID_NUMBER_MISSING",
                                f"No ID or passport number is recorded for {names(no_id)}. uFiling identifies the "
                                f"employee by it; add it under {EMPLOYEE_FIX}."))
    if odd:
        warnings.append(warning("WARNING", "UIF_NOT_ONE_PERCENT",
                                f"UIF for {names(odd)} is not 1% of the UIF remuneration on each side; check the payslip."))
    if unexplained:
        warnings.append(warning("WARNING", "UIF_NOT_DEDUCTED",
                                f"{names(unexplained)} had pay but no UIF and is not marked as excluded from UIF. Record "
                                "the exclusion and its reason on the employee's South African statutory profile, or "
                                "check the payslip."))
    if not rows:
        warnings.append(warning("INFO", "NO_ZA_PAY", f"No finalized South African payroll was paid in {period_label}."))
    declaration = [
        {"key": "employees", "label": "Contributing employees", "value": len(out) - (1 if out else 0)},
        {"key": "uifBase", "label": "Total UIF remuneration", "value": totals["uifBase"], "type": "currency"},
        {"key": "employee", "label": "Employee contributions (1%)", "value": totals["uifEmployee"], "type": "currency"},
        {"key": "employer", "label": "Employer contributions (1%)", "value": totals["uifEmployer"], "type": "currency"},
        {"key": "total", "label": "Total UIF (paid with the EMP201)", "value": totals["uifTotal"], "type": "currency"},
        {"key": "ceiling", "label": "Monthly remuneration ceiling (2026/27)", "value": UIF_MONTHLY_CEILING,
         "type": "currency"},
    ]
    sections = [
        {"key": "employees", "title": f"UIF contributions - {period_label}", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["idNumber", "ID / passport no.", "text"],
                     ["gross", "Gross remuneration", "currency"], ["uifBase", "UIF remuneration", "currency"],
                     ["uifEmployee", "Employee 1%", "currency"], ["uifEmployer", "Employer 1%", "currency"],
                     ["uifTotal", "Total UIF", "currency"]],
         "rows": out, "note": "From finalized South African payslips paid in the month; UIF remuneration is capped at "
                              "the monthly ceiling by payroll."},
        {"key": "declaration", "title": "UIF declaration", "kind": "rows", "rows": declaration},
        {"key": "excluded", "title": "Employees excluded from UIF", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["reason", "Reason", "text"]],
         "rows": [{"employee": e["employeeName"], "reason": e.get("reason") or NOT_RECORDED} for e in excluded],
         "note": "From each employee's South African statutory profile."},
    ]
    return {"formSections": sections, "warnings": warnings, "totals": totals}


# ── UI-19 starters and leavers (P5) ──────────────────────────────────────────────────────────────────────────────
def ui19_sections(events: list, period_label: str) -> dict:
    """UI-19 (specimen): employees who started or left in the month, with the start / end date, the remuneration
    and, for leavers, the reason. events: [{employeeId, employeeName, idNumber, event, date, remuneration, reason}]."""
    out = [{"employeeId": e["employeeId"], "employee": e["employeeName"], "idNumber": mask_id(e.get("idNumber")),
            "event": e["event"], "date": e["date"],
            "remuneration": money(e["remuneration"]) if e.get("remuneration") is not None else NOT_RECORDED,
            "reason": (e.get("reason") or NOT_RECORDED) if e["event"] == "Left" else "-"} for e in events]
    leavers = [e for e in events if e["event"] == "Left"]
    starters = [e for e in events if e["event"] == "Started"]
    warnings = []
    no_reason = [e for e in leavers if not e.get("reason")]
    if no_reason:
        warnings.append(warning("WARNING", "UI19_REASON_MISSING",
                                f"No leaving reason is recorded for {names(no_reason)}. Add it under {UI19_FIX}; the "
                                "UI-19 needs it so the employee can claim UIF benefits."))
    no_id = [e for e in events if not e.get("idNumber")]
    if no_id:
        warnings.append(warning("WARNING", "ID_NUMBER_MISSING",
                                f"No ID or passport number is recorded for {names(no_id)}. Add it under {EMPLOYEE_FIX}."))
    if not events:
        warnings.append(warning("INFO", "NO_EVENTS",
                                f"No South African employee started or left in {period_label}: no UI-19 is needed."))
    summary = [{"key": "starters", "label": "Employees who started", "value": len(starters)},
               {"key": "leavers", "label": "Employees who left", "value": len(leavers)}]
    sections = [
        {"key": "events", "title": f"Starters and leavers - {period_label}", "kind": "table",
         "columns": [["employee", "Employee", "text"], ["idNumber", "ID / passport no.", "text"],
                     ["event", "Event", "text"], ["date", "Date", "date"],
                     ["remuneration", "Monthly remuneration", "currency"], ["reason", "Reason for leaving", "text"]],
         "rows": out, "note": "Start and end dates from the employee records; remuneration is the month's finalized "
                              "gross pay."},
        {"key": "summary", "title": "Summary", "kind": "rows", "rows": summary},
    ]
    return {"formSections": sections, "warnings": warnings, "counts": (len(starters), len(leavers))}
