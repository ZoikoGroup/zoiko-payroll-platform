"""Belgium statutory forms, Categories A and B of the 2026 specimen pack (Belgium forms P1-P6, 2026-12-31):
the sections, checks and warnings each form shows.

Category A (SPF Finances, professional withholding tax): withholding register (month), form 274 (month), 281.10 per
employee (year) and 325.10 summary (year). Category B (ONSS): employee and employer ONSS (month), DmfA (quarter), ONSS
payment (quarter), annual holiday contribution (year) and special contributions (month).

Pure functions: the generators in service.py read the committed Belgium ledger (PayrollBeAccumulatorEntry, written when
a run is approved), the frozen payslip snapshots (be_calculation_snapshot), the Belgium filings and obligations kept
under Payroll -> Compliances -> Belgium Compliance Centre, and pass plain rows here. Nothing is recalculated: a form
shows what payroll withheld and declared. A missing value never blocks payroll; the form says what is missing and where
to add it, and its PDF is marked INCOMPLETE. A form is never shown as filed without the authority's receipt.

The NISS / BIS is only ever shown masked (belgium_service._be_identifier_masked).
"""
import calendar
from datetime import date

from app.modules.payroll.caribbean_reports import EMPLOYEE_FIX, NOT_RECORDED, money, names, warning

COMPLIANCE_FIX = "Payroll -> Compliances -> Belgium Compliance Centre -> Employer registration"
FILINGS_FIX = "Payroll -> Compliances -> Belgium Compliance Centre -> Filings & settlement"
PROFILE_FIX = f"{EMPLOYEE_FIX} (Belgium statutory profile)"
NOT_CALCULATED = "Not calculated by payroll"
SPECIMEN_NOTE = ("The specimen pack's worked figures are examples only; this form shows the amounts payroll actually "
                 "withheld and declared.")

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")
MANUAL = "MANUAL"                                    # blue-collar (arbeider / ouvrier): ONSS on 108% of gross pay
WORKER_LABELS = {"MANUAL": "Blue-collar", "EMPLOYEE": "White-collar", "APPRENTICE": "Apprentice", "STUDENT": "Student",
                 "FLEXI": "Flexi-job", "OCCASIONAL": "Occasional", "OTHER": "Other"}
FILED = ("ACCEPTED", "SETTLED")                      # an authority receipt is on file
SENT = ("TRANSMITTED",)


# ── periods ─────────────────────────────────────────────────────────────────
def month_label(year: int, month: int) -> str:
    return f"{MONTHS[month - 1]} {year}"


def month_bounds(year: int, month: int) -> tuple:
    if month not in range(1, 13):
        raise ValueError(f"month must be 1-12, got {month}.")
    return date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])


def quarter_bounds(year: int, quarter: int) -> tuple:
    if quarter not in (1, 2, 3, 4):
        raise ValueError(f"quarter must be 1-4, got {quarter}.")
    first = 3 * quarter - 2
    return date(year, first, 1), date(year, first + 2, calendar.monthrange(year, first + 2)[1])


def quarter_label(year: int, quarter: int) -> str:
    start, end = quarter_bounds(year, quarter)
    return f"Q{quarter} {year} ({MONTHS[start.month - 1]} - {MONTHS[end.month - 1]})"


def month_key(year: int, month: int) -> str:
    return f"{year}-{month:02d}"


def quarter_key(year: int, quarter: int) -> str:
    return f"{year}Q{quarter}"


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


# ── due dates (statutory rule; the Belgium filing calendar wins when an Active sourced row exists) ─────────────────
def rule_due(form: str, year: int, period: int = 0) -> date:
    """The due date the specimen pack states, for display when the Belgium filing calendar has no Active, sourced row
    for the period. `period` is the month (274, withholding register, ONSS, special contributions) or the quarter
    (DmfA, ONSS payment); 0 for a yearly form, whose `year` is the income year."""
    if form in ("274", "WHT_REGISTER"):                          # 274: by the 15th of the month after payment
        return date(year + (period == 12), period % 12 + 1, 15)
    if form in ("DMFA", "ONSS_PAYMENT"):                         # by the last day of the month after the quarter
        month = 3 * period + 1
        return _month_end(year + (month > 12), (month - 1) % 12 + 1)
    if form in ("ONSS_EMPLOYEE", "ONSS_EMPLOYER", "SPECIAL"):    # the monthly ONSS provision: by the 5th of M+1
        return date(year + (period == 12), period % 12 + 1, 5)
    if form in ("281_10", "325_10"):                             # Belcotax: by the end of February after the year
        return _month_end(year + 1, 2)
    if form == "HOLIDAY":                                        # the annual holiday notice is paid by 30 April
        return date(year + 1, 4, 30)
    raise ValueError(f"no due-date rule for {form!r}")


def due_note(sourced: bool) -> list:
    if sourced:
        return []
    return [warning("INFO", "DUE_DATE_FROM_RULE",
                    "Due date worked out from the specimen pack's rule. It is not yet confirmed in the Belgium filing "
                    "calendar (a Super Admin attaches its source under Filing Calendar).")]


# ── employer and employee checks ────────────────────────────────────────────
def employer_details(employer: dict, period_label: str, due: date) -> list:
    return [
        {"key": "employerName", "label": "Employer", "value": employer.get("legalName") or NOT_RECORDED},
        {"key": "enterpriseNumber", "label": "Enterprise number (KBO / BCE)",
         "value": employer.get("enterpriseNumber") or NOT_RECORDED},
        {"key": "onssNumber", "label": "ONSS employer number", "value": employer.get("onssNumberMasked") or NOT_RECORDED},
        {"key": "employerCategory", "label": "ONSS employer category",
         "value": employer.get("employerCategory") or NOT_RECORDED},
        {"key": "period", "label": "Period", "value": period_label},
        {"key": "dueDate", "label": "Due date", "value": due.isoformat() if due else NOT_RECORDED},
    ]


def employer_checks(employer: dict, needs=("enterpriseNumber", "onssNumberMasked")) -> list:
    """Warnings for the employer values a form needs. Each says where to enter them (the Belgium employer registration)."""
    out = []
    if not employer.get("registered"):
        return [warning("WARNING", "BE_EMPLOYER_NOT_REGISTERED",
                        "No Active Belgium employer registration is in force for this period. Add and activate it "
                        f"under {COMPLIANCE_FIX}.")]
    labels = {"enterpriseNumber": "enterprise number (KBO / BCE)", "onssNumberMasked": "ONSS employer number",
              "employerCategory": "ONSS employer category", "withholdingFrequency": "withholding declaration frequency"}
    for key in needs:
        if not employer.get(key):
            out.append(warning("WARNING", f"BE_EMPLOYER_{key.upper()}_MISSING",
                               f"The {labels[key]} is not recorded. Add it under {COMPLIANCE_FIX}."))
    return out


def employee_checks(rows: list, needs=("identifier",)) -> list:
    """Warnings for the employee values a form needs: NISS / BIS, worker class, joint committee."""
    out = []
    checks = {
        "identifier": ("BE_NISS_MISSING", "has no NISS / BIS number on file", lambda r: r.get("identifierMasked")),
        "workerCategory": ("BE_WORKER_CATEGORY_MISSING", "has no worker class (blue- / white-collar)",
                           lambda r: r.get("workerCategory")),
        "jointCommittee": ("BE_JOINT_COMMITTEE_MISSING", "has no joint committee (PC / CP)",
                           lambda r: r.get("jointCommittee")),
    }
    for key in needs:
        code, what, present = checks[key]
        missing = [r for r in rows if not present(r)]
        if missing:
            verb = "has" if len(missing) == 1 else "have"
            text = what.replace("has ", "", 1) if what.startswith("has ") else what
            out.append(warning("WARNING", code, f"{names(missing)} {verb} {text}. Add it under {PROFILE_FIX}.",
                               who=missing))
    return out


def no_payroll_note(rows: list, period_label: str) -> list:
    if rows:
        return []
    return [warning("INFO", "BE_NO_APPROVED_PAYROLL",
                    f"No approved Belgium payroll was paid in {period_label}. The form shows zero; approve the run "
                    "first if one is still in Draft or Review.")]


# ── filing and payment status (never "filed" without a receipt) ──────────────
def filing_status(filing: dict, what: str, period_label: str) -> tuple:
    """(status text, receipt, warnings) for the Belgium filing of the period. ACCEPTED / SETTLED with a receipt reference
    counts as filed; TRANSMITTED waits for the authority; anything else is not filed yet."""
    if not filing:
        return "Not filed", NOT_RECORDED, [warning(
            "WARNING", "BE_FILING_NOT_BUILT",
            f"The {what} for {period_label} has not been prepared yet. Prepare, approve and send it under "
            f"{FILINGS_FIX}.")]
    status, receipt = filing.get("status"), filing.get("receiptRef")
    if status in FILED and receipt:
        return f"Accepted (receipt {receipt})", receipt, []
    if status in FILED:
        return "Accepted - receipt not recorded", NOT_RECORDED, [warning(
            "WARNING", "BE_FILING_RECEIPT_MISSING",
            f"The {what} for {period_label} is marked accepted but no authority receipt is recorded. Record it "
            f"under {FILINGS_FIX}.")]
    if status in SENT:
        return "Sent - waiting for the authority's answer", NOT_RECORDED, []
    if status == "REJECTED":
        return "Rejected", NOT_RECORDED, [warning(
            "WARNING", "BE_FILING_REJECTED",
            f"The {what} for {period_label} was rejected. Correct it and send it again under {FILINGS_FIX}.")]
    return f"Prepared ({str(status or 'Draft').title()}) - not sent", NOT_RECORDED, [warning(
        "WARNING", "BE_FILING_NOT_SENT",
        f"The {what} for {period_label} is prepared but not sent. Approve and send it under {FILINGS_FIX}.")]


def obligation_summary(obligations: list) -> dict:
    """Amount due, paid and outstanding over the Belgium obligations of a period (ONSS quarter, withholding, ...)."""
    due = money(sum(float(o.get("amountDue") or 0) for o in obligations))
    paid = money(sum(float(o.get("paidAmount") or 0) for o in obligations))
    payments = [p for o in obligations for p in (o.get("payments") or [])]
    return {"due": due, "paid": paid, "outstanding": money(due - paid), "payments": payments,
            "recorded": bool(obligations)}


def payment_rows(payments: list) -> list:
    rows = [{"paidDate": p.get("paidOn") or p.get("paidDate") or p.get("date"), "amount": money(p.get("amount")),
             "reference": p.get("reference") or p.get("bankRef") or p.get("ref")} for p in payments or []]
    return sorted(rows, key=lambda r: str(r["paidDate"] or ""))


PAYMENT_COLUMNS = [["paidDate", "Paid on", "date"], ["amount", "Amount", "currency"], ["reference", "Reference", "text"]]


def payment_check(label: str, liability: float, summary: dict, payee: str, period_label: str) -> list:
    """Warnings comparing what payroll says is due with the obligation and payments recorded."""
    if not summary["recorded"]:
        if not liability:
            return []
        return [warning("WARNING", "BE_OBLIGATION_NOT_RECORDED",
                        f"No {payee} obligation is recorded for {period_label}. It is created when the filing is "
                        f"prepared under {FILINGS_FIX}; record the payment there once it is made.")]
    out = []
    if abs(summary["due"] - liability) >= 0.01:
        out.append(warning("INFO", "BE_OBLIGATION_DIFFERS",
                           f"{label}: the recorded {payee} obligation ({summary['due']:,.2f}) differs from the "
                           f"{liability:,.2f} on this form (advances already deducted, or a later correction)."))
    if summary["outstanding"] > 0.005 and not summary["payments"]:
        out.append(warning("WARNING", "BE_PAYMENT_NOT_RECORDED",
                           f"No payment to {payee} is recorded for {period_label}. Record it under {FILINGS_FIX} once "
                           "it is paid."))
    elif summary["outstanding"] > 0.005:
        out.append(warning("WARNING", "BE_PAYMENT_SHORT",
                           f"{label}: {summary['outstanding']:,.2f} is still outstanding to {payee} for {period_label}."))
    return out


def bssc_note() -> dict:
    return warning("INFO", "BE_BSSC_NOT_CALCULATED",
                   "The special social security contribution (BSZB / CSSS) is settled on the employee's tax assessment "
                   "and is not calculated by payroll. It is shown as \"Not calculated by payroll\", never as zero.")


def worker_label(category) -> str:
    return WORKER_LABELS.get(category or "", category or NOT_RECORDED)


# ── Category A: professional withholding tax (P2) ────────────────────────────
def _withheld(row) -> float:
    ledger = row["ledger"]
    return money(ledger.get("WITHHOLDING", 0) + ledger.get("WITHHOLDING_EXCEPTIONAL", 0))


def _taxable(row) -> float:
    ledger = row["ledger"]
    return money(ledger.get("WITHHOLDING_TAXABLE", 0) + ledger.get("WITHHOLDING_EXCEPTIONAL_TAXABLE", 0))


WHT_COLUMNS = [["employeeName", "Employee", "text"], ["identifier", "NISS / BIS", "text"],
               ["workerClass", "Worker class", "text"], ["gross", "Gross pay", "currency"],
               ["regularTaxable", "Taxable - regular", "currency"], ["regularTax", "Withholding - regular", "currency"],
               ["exceptionalTaxable", "Taxable - exceptional", "currency"],
               ["exceptionalTax", "Withholding - exceptional", "currency"],
               ["fiscalWorkBonus", "Fiscal work bonus", "currency"], ["withheld", "Total withheld", "currency"]]


def wht_rows(rows: list) -> list:
    out = []
    for r in rows:
        ledger = r["ledger"]
        out.append({"employeeId": r["employeeId"], "employeeName": r["employeeName"],
                    "identifier": r.get("identifierMasked") or NOT_RECORDED,
                    "workerClass": worker_label(r.get("workerCategory")), "gross": money(r.get("gross")),
                    "regularTaxable": money(ledger.get("WITHHOLDING_TAXABLE")),
                    "regularTax": money(ledger.get("WITHHOLDING")),
                    "exceptionalTaxable": money(ledger.get("WITHHOLDING_EXCEPTIONAL_TAXABLE")),
                    "exceptionalTax": money(ledger.get("WITHHOLDING_EXCEPTIONAL")),
                    "fiscalWorkBonus": money(ledger.get("WORK_BONUS_FISCAL")), "withheld": _withheld(r)})
    return out


def _total_row(rows: list, columns: list, label_key: str = "employeeName", label: str = "Total") -> dict:
    total = {label_key: label, "total": True}
    for key, _label, kind in columns:
        if kind == "currency":
            total[key] = money(sum(float(r.get(key) or 0) for r in rows))
    return total


def wht_totals(rows: list) -> dict:
    table = wht_rows(rows)
    return {key: money(sum(r[key] for r in table)) for key in
            ("gross", "regularTaxable", "regularTax", "exceptionalTaxable", "exceptionalTax", "fiscalWorkBonus",
             "withheld")}


def wht_register_sections(rows: list, period_label: str) -> dict:
    """Withholding register for one month: per employee the taxable pay and the withholding tax payroll kept back
    (regular and exceptional), from the committed ledger. The source of form 274."""
    table = wht_rows(rows)
    totals = wht_totals(rows)
    sections = [
        {"key": "employees", "title": f"Withholding tax by employee - {period_label}", "kind": "table",
         "columns": WHT_COLUMNS, "rows": table + ([_total_row(table, WHT_COLUMNS)] if table else [])},
        {"key": "summary", "title": "Summary", "kind": "rows", "rows": [
            {"key": "employees", "label": "Employees paid", "value": len(table), "type": "number"},
            {"key": "taxable", "label": "Total taxable remuneration",
             "value": money(totals["regularTaxable"] + totals["exceptionalTaxable"]), "type": "currency"},
            {"key": "withheld", "label": "Total professional withholding tax", "value": totals["withheld"],
             "type": "currency"},
        ]},
    ]
    return {"formSections": sections, "totals": totals, "warnings": no_payroll_note(rows, period_label)}


def form_274_sections(rows: list, period_label: str, frequency, filing: dict, obligations: list) -> dict:
    """Form 274 (Finprof) for one month: the withholding tax due, split regular / exceptional, the filing's status from
    Filings & settlement (never "filed" without the authority's receipt) and the payment recorded against it."""
    totals = wht_totals(rows)
    status, receipt, filing_warnings = filing_status(filing, "form 274", period_label)
    summary = obligation_summary(obligations)
    lines = [
        {"category": "Regular remuneration", "taxable": totals["regularTaxable"], "withheld": totals["regularTax"]},
        {"category": "Exceptional remuneration (holiday pay, bonuses, arrears)",
         "taxable": totals["exceptionalTaxable"], "withheld": totals["exceptionalTax"]},
    ]
    columns = [["category", "Income", "text"], ["taxable", "Taxable amount", "currency"],
               ["withheld", "Withholding tax", "currency"]]
    sections = [
        {"key": "declaration", "title": f"Form 274 - {period_label}", "kind": "table", "columns": columns,
         "rows": lines + [_total_row(lines, columns, "category")]},
        {"key": "status", "title": "Declaration and payment", "kind": "rows", "rows": [
            {"key": "frequency", "label": "Declaration frequency", "value": (frequency or NOT_RECORDED).title()
             if frequency else NOT_RECORDED, "type": "text"},
            {"key": "amountDue", "label": "Withholding tax due", "value": totals["withheld"], "type": "currency"},
            {"key": "filing", "label": "Filing (Finprof)", "value": status, "type": "text"},
            {"key": "receipt", "label": "Authority receipt", "value": receipt, "type": "text"},
            {"key": "paid", "label": "Paid", "value": summary["paid"] if summary["recorded"] else NOT_RECORDED,
             "type": "currency" if summary["recorded"] else "text"},
            {"key": "outstanding", "label": "Outstanding",
             "value": summary["outstanding"] if summary["recorded"] else NOT_RECORDED,
             "type": "currency" if summary["recorded"] else "text"},
        ]},
    ]
    if summary["payments"]:
        sections.append({"key": "payments", "title": "Payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
                         "rows": payment_rows(summary["payments"])})
    warnings = no_payroll_note(rows, period_label) + filing_warnings
    if frequency == "QUARTERLY":
        warnings.append(warning("INFO", "BE_274_QUARTERLY",
                                "This employer declares withholding tax quarterly: the quarter's form 274 covers this "
                                "month. The month is shown so it can be checked against the register."))
    if not frequency:
        warnings.append(warning("WARNING", "BE_EMPLOYER_WITHHOLDINGFREQUENCY_MISSING",
                                f"The withholding declaration frequency is not recorded. Add it under {COMPLIANCE_FIX}."))
    if totals["withheld"]:
        warnings += payment_check("Form 274", totals["withheld"], summary, "SPF Finances", period_label)
    return {"formSections": sections, "totals": totals, "status": status, "warnings": warnings}


# ── Category A: Belcotax 281.10 and 325.10 (P3) ──────────────────────────────
BOX_CODES_NOTE = ("The amounts are grouped as on the 281.10; the official Belcotax box codes are added when the verified "
                  "2026 Belcotax content is loaded, so check them against the Belcotax-on-web screen before filing.")


def fiche_amounts(row: dict) -> dict:
    ledger = row["ledger"]
    return {"gross": money(row.get("gross")), "onssEmployee": money(ledger.get("ONSS_EMPLOYEE")),
            "socialWorkBonus": money(ledger.get("WORK_BONUS_SOCIAL")),
            "regularTaxable": money(ledger.get("WITHHOLDING_TAXABLE")),
            "exceptionalTaxable": money(ledger.get("WITHHOLDING_EXCEPTIONAL_TAXABLE")),
            "taxable": _taxable(row), "regularTax": money(ledger.get("WITHHOLDING")),
            "exceptionalTax": money(ledger.get("WITHHOLDING_EXCEPTIONAL")),
            "withholding": _withheld(row), "fiscalWorkBonus": money(ledger.get("WORK_BONUS_FISCAL"))}


def fiche_status(filing: dict, year: int) -> tuple:
    """(status text, version text, warnings) of the employee's Belcotax 281.10 fiche, keeping its correction lineage."""
    label = f"income year {year}"
    if filing and filing.get("kind") == "CANCELLATION":
        return "Cancelled at Belcotax", f"Version {filing.get('version')} (cancellation)", []
    status, _receipt, warnings = filing_status(filing, "281.10 fiche", label)
    if not filing:
        return status, "-", warnings
    kind = "correction" if filing.get("kind") == "CORRECTION" else "original"
    return status, f"Version {filing.get('version')} ({kind})", warnings


def form_281_10_sections(row: dict, year: int, filing: dict, year_closed: bool) -> dict:
    """One employee's 281.10 for the income year: remuneration, social security, work bonus and withholding tax from
    the committed ledger, and the Belcotax fiche's status and version."""
    amounts = fiche_amounts(row)
    status, version, warnings = fiche_status(filing, year)
    sections = [
        {"key": "employee", "title": "Employee", "kind": "rows", "rows": [
            {"key": "name", "label": "Name", "value": row["employeeName"], "type": "text"},
            {"key": "identifier", "label": "NISS / BIS", "value": row.get("identifierMasked") or NOT_RECORDED,
             "type": "text"},
            {"key": "workerClass", "label": "Worker class", "value": worker_label(row.get("workerCategory")),
             "type": "text"},
        ]},
        {"key": "remuneration", "title": f"Remuneration - income year {year}", "kind": "rows", "rows": [
            {"key": "gross", "label": "Gross remuneration", "value": amounts["gross"], "type": "currency"},
            {"key": "onssEmployee", "label": "Employee social security (ONSS, after the social work bonus)",
             "value": amounts["onssEmployee"], "type": "currency"},
            {"key": "socialWorkBonus", "label": "Social work bonus", "value": amounts["socialWorkBonus"],
             "type": "currency"},
            {"key": "regularTaxable", "label": "Taxable remuneration - regular", "value": amounts["regularTaxable"],
             "type": "currency"},
            {"key": "exceptionalTaxable", "label": "Taxable remuneration - exceptional (holiday pay, bonuses)",
             "value": amounts["exceptionalTaxable"], "type": "currency"},
        ]},
        {"key": "withholding", "title": "Professional withholding tax", "kind": "rows", "rows": [
            {"key": "regularTax", "label": "Withholding tax - regular", "value": amounts["regularTax"],
             "type": "currency"},
            {"key": "exceptionalTax", "label": "Withholding tax - exceptional", "value": amounts["exceptionalTax"],
             "type": "currency"},
            {"key": "withholding", "label": "Total withholding tax", "value": amounts["withholding"],
             "type": "currency"},
            {"key": "fiscalWorkBonus", "label": "Fiscal work bonus", "value": amounts["fiscalWorkBonus"],
             "type": "currency"},
        ]},
        {"key": "status", "title": "Belcotax", "kind": "rows", "rows": [
            {"key": "fiche", "label": "281.10 fiche", "value": status, "type": "text"},
            {"key": "version", "label": "Version", "value": version, "type": "text"},
        ]},
    ]
    warnings = list(warnings)
    if not year_closed:
        warnings.append(warning("INFO", "BE_INCOME_YEAR_OPEN",
                                f"Income year {year} is not over: the amounts so far. The fiche is prepared and sent "
                                "after the year ends."))
    warnings.append(warning("INFO", "BE_BOX_CODES_PENDING", BOX_CODES_NOTE))
    return {"formSections": sections, "amounts": amounts, "status": status, "warnings": warnings}


def form_325_10_sections(rows: list, months: list, fiches: list, year: int, year_closed: bool) -> dict:
    """325.10 for the income year: the control totals of the 281.10 fiches, each month's withholding tax against the
    form 274 declared (from Finprof), and how many fiches are prepared, sent and accepted."""
    fiche_rows = []
    for r in rows:
        a = fiche_amounts(r)
        fiche_rows.append({"employeeId": r["employeeId"], "employeeName": r["employeeName"],
                           "identifier": r.get("identifierMasked") or NOT_RECORDED, "gross": a["gross"],
                           "onssEmployee": a["onssEmployee"], "taxable": a["taxable"], "withholding": a["withholding"]})
    fiche_columns = [["employeeName", "Employee", "text"], ["identifier", "NISS / BIS", "text"],
                     ["gross", "Gross remuneration", "currency"], ["onssEmployee", "Employee ONSS", "currency"],
                     ["taxable", "Taxable", "currency"], ["withholding", "Withholding tax", "currency"]]
    month_columns = [["month", "Month", "text"], ["withheld", "Withheld (payroll)", "currency"],
                     ["declared", "Declared on form 274", "text"], ["difference", "Difference", "text"]]
    month_rows, warnings, declared_any = [], [], False
    for m in months:
        declared = m.get("declared")
        diff = None if declared is None else money(m["withheld"] - declared)
        declared_any = declared_any or declared is not None
        month_rows.append({"month": m["label"], "withheld": money(m["withheld"]),
                           "declared": f"{declared:,.2f}" if declared is not None else "Not filed",
                           "difference": f"{diff:,.2f}" if diff is not None else "-"})
        if diff:
            warnings.append(warning("WARNING", "BE_325_274_DIFFERENCE",
                                    f"{m['label']}: the form 274 declared {declared:,.2f} but payroll withheld "
                                    f"{m['withheld']:,.2f}. Correct the 274 under {FILINGS_FIX}."))
    states = {}
    for f in fiches:
        key = "Cancelled" if f.get("kind") == "CANCELLATION" else (
            "Accepted" if f.get("status") in FILED else "Sent" if f.get("status") in SENT else "Prepared")
        states[key] = states.get(key, 0) + 1
    totals = {k: money(sum(r[k] for r in fiche_rows)) for k in ("gross", "onssEmployee", "taxable", "withholding")}
    sections = [
        {"key": "fiches", "title": f"281.10 fiches - income year {year}", "kind": "table", "columns": fiche_columns,
         "rows": fiche_rows + ([_total_row(fiche_rows, fiche_columns)] if fiche_rows else [])},
        {"key": "months", "title": "Withholding tax by month against form 274", "kind": "table",
         "columns": month_columns, "rows": month_rows},
        {"key": "control", "title": "Control totals", "kind": "rows", "rows": [
            {"key": "fiches", "label": "Number of 281.10 fiches", "value": len(fiche_rows), "type": "number"},
            {"key": "taxable", "label": "Total taxable remuneration", "value": totals["taxable"], "type": "currency"},
            {"key": "withholding", "label": "Total withholding tax", "value": totals["withholding"],
             "type": "currency"},
            {"key": "belcotax", "label": "Belcotax fiches",
             "value": ", ".join(f"{n} {k.lower()}" for k, n in sorted(states.items())) or "None prepared",
             "type": "text"},
        ]},
    ]
    if rows and not fiches:
        warnings.append(warning("WARNING", "BE_BELCOTAX_NOT_BUILT",
                                f"No 281.10 fiches are prepared for income year {year}. Prepare them after the year "
                                f"ends under {FILINGS_FIX}."))
    if rows and not declared_any:
        warnings.append(warning("INFO", "BE_274_NOT_FILED",
                                "No form 274 of the year is prepared under Filings & settlement yet, so the months "
                                "cannot be checked against what was declared."))
    if not year_closed:
        warnings.append(warning("INFO", "BE_INCOME_YEAR_OPEN",
                                f"Income year {year} is not over: the totals so far."))
    return {"formSections": sections, "totals": {**totals, "fiches": len(fiche_rows)}, "warnings": warnings}


# ── Category B: ONSS employee, employer and special contributions (P4) ──────
ONSS_EMPLOYEE_RATE = "13.07%"
LINE_LABELS = {"BASE": "Basic employer contribution", "WAGE_MODERATION": "Wage moderation",
               "SPECIAL_160": "Special contribution 1.60%"}


def onss_employee_rows(rows: list) -> list:
    out = []
    for r in rows:
        ledger = r["ledger"]
        net = money(ledger.get("ONSS_EMPLOYEE"))
        bonus = money(ledger.get("WORK_BONUS_SOCIAL"))
        out.append({"employeeId": r["employeeId"], "employeeName": r["employeeName"],
                    "identifier": r.get("identifierMasked") or NOT_RECORDED,
                    "workerClass": worker_label(r.get("workerCategory")), "gross": money(r.get("gross")),
                    "base": money(ledger.get("ONSS_EMPLOYEE_BASE")), "basis": "108% of gross" if r.get("manual")
                    else "100% of gross", "contribution": money(net + bonus), "socialWorkBonus": bonus,
                    "employeeOnss": net})
    return out


def onss_employee_sections(rows: list, period_label: str) -> dict:
    """Employee ONSS for one month: per employee the ONSS base (108% of gross pay for blue-collar workers), the
    13.07% contribution, the social work bonus and the employee ONSS kept back, from the committed ledger."""
    table = onss_employee_rows(rows)
    columns = [["employeeName", "Employee", "text"], ["identifier", "NISS / BIS", "text"],
               ["workerClass", "Worker class", "text"], ["gross", "Gross pay", "currency"],
               ["basis", "ONSS base", "text"], ["base", "Base amount", "currency"],
               ["contribution", f"Contribution {ONSS_EMPLOYEE_RATE}", "currency"],
               ["socialWorkBonus", "Social work bonus", "currency"], ["employeeOnss", "Employee ONSS", "currency"]]
    totals = {k: money(sum(r[k] for r in table)) for k in ("gross", "base", "contribution", "socialWorkBonus",
                                                           "employeeOnss")}
    warnings = no_payroll_note(rows, period_label)
    off = [r for r in table if r["basis"].startswith("108") and r["gross"] and abs(r["base"] - r["gross"] * 1.08) > 0.05]
    if off:
        warnings.append(warning("INFO", "BE_MANUAL_BASE_NOT_108",
                                f"{names(off)}: the ONSS base differs from 108% of gross pay (pay items outside the "
                                "ONSS base, or a correction). The amounts are those payroll declared."))
    sections = [{"key": "employees", "title": f"Employee ONSS - {period_label}", "kind": "table", "columns": columns,
                 "rows": table + ([_total_row(table, columns)] if table else [])}]
    return {"formSections": sections, "totals": totals, "warnings": warnings}


def onss_employer_rows(rows: list) -> list:
    out = []
    for r in rows:
        lines = r.get("employerLines") or {}
        other = money(sum(v for k, v in lines.items() if k not in LINE_LABELS))
        out.append({"employeeId": r["employeeId"], "employeeName": r["employeeName"],
                    "workerClass": worker_label(r.get("workerCategory")),
                    "employerBase": money(r["ledger"].get("ONSS_EMPLOYER_BASE")),
                    "basic": money(lines.get("BASE")), "wageModeration": money(lines.get("WAGE_MODERATION")),
                    "special160": money(lines.get("SPECIAL_160")), "otherLines": other,
                    "funds": money(sum((r.get("funds") or {}).values())),
                    "pensionSpecial": money(r.get("pensionSpecial")), "holidayFund": money(r.get("holidayFund")),
                    "employerTotal": money(r.get("employerTotal"))})
    return out


def onss_employer_sections(rows: list, period_label: str) -> dict:
    """Employer ONSS for one month: per employee the employer base, the basic contribution, wage moderation, the
    special 1.60% contribution, fund contributions, the special pension contribution and the 5.57% quarterly holiday
    contribution for blue-collar workers, as payroll worked them out (frozen payslip snapshots)."""
    table = onss_employer_rows(rows)
    columns = [["employeeName", "Employee", "text"], ["workerClass", "Worker class", "text"],
               ["employerBase", "Employer base", "currency"], ["basic", "Basic contribution", "currency"],
               ["wageModeration", "Wage moderation", "currency"], ["special160", "Special 1.60%", "currency"],
               ["otherLines", "Other ONSS lines", "currency"], ["funds", "Fund contributions", "currency"],
               ["pensionSpecial", "Special pension", "currency"], ["holidayFund", "Holiday 5.57% (blue-collar)",
                                                                   "currency"],
               ["employerTotal", "Employer total", "currency"]]
    totals = {k: money(sum(r[k] for r in table)) for k, _l, kind in columns if kind == "currency"}
    warnings = no_payroll_note(rows, period_label)
    if any(r.get("corrections") for r in rows):
        warnings.append(warning("INFO", "BE_CORRECTIONS_INCLUDED",
                                "Corrections paid this month are included in the employer total; their lines are in "
                                "the original month's form."))
    sections = [{"key": "employees", "title": f"Employer ONSS - {period_label}", "kind": "table", "columns": columns,
                 "rows": table + ([_total_row(table, columns)] if table else [])}]
    return {"formSections": sections, "totals": totals, "warnings": warnings}


def special_contribution_sections(rows: list, period_label: str) -> dict:
    """Special social security contributions for one month: wage moderation, the special 1.60% contribution, the
    special pension contribution, each fund contribution and the social work bonus, from the payslip snapshots. The
    BSZB / CSSS is not calculated by payroll and is shown as such, never as zero."""
    employer = onss_employer_rows(rows)
    lines = [
        {"line": "Wage moderation (employer)", "amount": money(sum(r["wageModeration"] for r in employer)),
         "who": "Employer"},
        {"line": "Special contribution 1.60% (employer)", "amount": money(sum(r["special160"] for r in employer)),
         "who": "Employer"},
        {"line": "Special pension contribution (employer)", "amount": money(sum(r["pensionSpecial"] for r in employer)),
         "who": "Employer"},
    ]
    funds: dict = {}
    for r in rows:
        for key, value in (r.get("funds") or {}).items():
            funds[key] = funds.get(key, 0.0) + float(value or 0)
    for key in sorted(funds):
        lines.append({"line": f"Fund contribution - {key.replace('_', ' ').title()}", "amount": money(funds[key]),
                      "who": "Employer"})
    bonus = money(sum(float(r["ledger"].get("WORK_BONUS_SOCIAL") or 0) for r in rows))
    lines.append({"line": "Social work bonus (reduces employee ONSS)", "amount": bonus, "who": "Employee"})
    columns = [["line", "Contribution", "text"], ["who", "Borne by", "text"], ["amount", "Amount", "currency"]]
    employer_lines = [x for x in lines if x["who"] == "Employer"]
    total = {"line": "Total employer special contributions", "who": "", "total": True,
             "amount": money(sum(x["amount"] for x in employer_lines))}
    sections = [
        {"key": "contributions", "title": f"Special contributions - {period_label}", "kind": "table",
         "columns": columns, "rows": lines + [total]},
        {"key": "bssc", "title": "Special social security contribution (BSZB / CSSS)", "kind": "rows", "rows": [
            {"key": "bssc", "label": "BSZB / CSSS", "value": NOT_CALCULATED, "type": "text"}]},
    ]
    totals = {"wageModeration": lines[0]["amount"], "special160": lines[1]["amount"],
              "pensionSpecial": lines[2]["amount"], "funds": money(sum(funds.values())), "socialWorkBonus": bonus,
              "employerTotal": total["amount"]}
    return {"formSections": sections, "totals": totals, "warnings": no_payroll_note(rows, period_label) + [bssc_note()]}


# ── Category B: DmfA, ONSS payment, annual holiday contribution (P5) ────────
def dmfa_rows(rows: list) -> list:
    out = []
    for r in rows:
        ledger = r["ledger"]
        employee = money(ledger.get("ONSS_EMPLOYEE"))
        out.append({"employeeId": r["employeeId"], "employeeName": r["employeeName"],
                    "identifier": r.get("identifierMasked") or NOT_RECORDED,
                    "workerClass": worker_label(r.get("workerCategory")),
                    "jointCommittee": r.get("jointCommittee") or NOT_RECORDED,
                    "employeeBase": money(ledger.get("ONSS_EMPLOYEE_BASE")),
                    "employeeOnss": employee, "socialWorkBonus": money(ledger.get("WORK_BONUS_SOCIAL")),
                    "employerBase": money(ledger.get("ONSS_EMPLOYER_BASE")),
                    "employerOnss": money(r.get("employerTotal")), "holidayFund": money(r.get("holidayFund")),
                    "due": money(employee + float(r.get("employerTotal") or 0))})
    return out


def quarter_liability(rows: list) -> dict:
    table = dmfa_rows(rows)
    return {"employee": money(sum(r["employeeOnss"] for r in table)),
            "employer": money(sum(r["employerOnss"] for r in table)),
            "holidayFund": money(sum(r["holidayFund"] for r in table)),
            "due": money(sum(r["due"] for r in table))}


def dmfa_sections(rows: list, period_label: str, filing: dict) -> dict:
    """DmfA for one quarter: per worker the ONSS bases, employee and employer contributions and the blue-collar
    quarterly holiday contribution, from approved payroll (a correction counts in the quarter it relates to), and the
    DmfA filing's status (never "filed" without the ONSS receipt)."""
    table = dmfa_rows(rows)
    columns = [["employeeName", "Worker", "text"], ["identifier", "NISS / BIS", "text"],
               ["workerClass", "Worker class", "text"], ["jointCommittee", "Joint committee", "text"],
               ["employeeBase", "ONSS base", "currency"], ["employeeOnss", "Employee ONSS", "currency"],
               ["socialWorkBonus", "Social work bonus", "currency"], ["employerBase", "Employer base", "currency"],
               ["employerOnss", "Employer ONSS", "currency"], ["holidayFund", "Holiday 5.57%", "currency"],
               ["due", "Due to ONSS", "currency"]]
    totals = quarter_liability(rows)
    status, receipt, warnings = filing_status(filing, "DmfA", period_label)
    sections = [
        {"key": "workers", "title": f"DmfA - {period_label}", "kind": "table", "columns": columns,
         "rows": table + ([_total_row(table, columns)] if table else [])},
        {"key": "status", "title": "Declaration", "kind": "rows", "rows": [
            {"key": "employee", "label": "Employee contributions", "value": totals["employee"], "type": "currency"},
            {"key": "employer", "label": "Employer contributions", "value": totals["employer"], "type": "currency"},
            {"key": "due", "label": "Total due to ONSS", "value": totals["due"], "type": "currency"},
            {"key": "holidayFund", "label": "Quarterly holiday contribution (blue-collar)",
             "value": totals["holidayFund"], "type": "currency"},
            {"key": "filing", "label": "DmfA filing", "value": status, "type": "text"},
            {"key": "receipt", "label": "ONSS receipt", "value": receipt, "type": "text"},
        ]},
    ]
    if filing and filing.get("kind") == "CORRECTION":
        sections[1]["rows"].append({"key": "version", "label": "Version",
                                    "value": f"Version {filing.get('version')} (correction)", "type": "text"})
    warnings = no_payroll_note(rows, period_label) + warnings + [warning(
        "INFO", "BE_DMFA_CODES_PENDING",
        "The DmfA worker, remuneration and contribution codes are added when the verified ONSS content is loaded; "
        "the amounts here are those payroll declared.")]
    return {"formSections": sections, "totals": totals, "status": status, "warnings": warnings}


def onss_payment_sections(quarters: list, selected: int, year: int) -> dict:
    """ONSS payment reconciliation for a quarter: the year's Q1-Q4 with each quarter's liability from payroll, the
    provisions (advances), the payments recorded and what is outstanding, from the Belgium obligations."""
    columns = [["quarter", "Quarter", "text"], ["dueDate", "Due date", "text"],
               ["liability", "Liability (payroll)", "currency"], ["advances", "Provisions", "currency"],
               ["paid", "Paid", "currency"], ["outstanding", "Outstanding", "currency"], ["status", "Status", "text"]]
    table, warnings = [], []
    for q in quarters:
        s = q["summary"]
        paid = money(s["paid"] + q["advancesPaid"])
        outstanding = money(q["liability"] - paid)
        recorded = s["recorded"] or q["advances"]
        status = ("Nothing due" if not q["liability"] else "Not recorded" if not recorded
                  else "Paid" if outstanding <= 0.005 else "Part paid" if paid else "Due")
        table.append({"quarter": q["label"], "dueDate": q["due"].isoformat(), "liability": money(q["liability"]),
                      "advances": money(q["advances"]), "paid": paid, "outstanding": max(outstanding, 0.0),
                      "status": status, "selected": q["quarter"] == selected})
    pick = next(q for q in quarters if q["quarter"] == selected)
    row = next(r for r in table if r["selected"])
    payments = [p for p in pick["summary"]["payments"]] + pick["advancePayments"]
    sections = [
        {"key": "quarters", "title": f"ONSS liability and payments - {year}", "kind": "table", "columns": columns,
         "rows": table},
        {"key": "selected", "title": f"{pick['label']}", "kind": "rows", "rows": [
            {"key": "liability", "label": "ONSS liability per payroll", "value": row["liability"], "type": "currency"},
            {"key": "advances", "label": "Monthly provisions (advances) recorded", "value": row["advances"],
             "type": "currency"},
            {"key": "paid", "label": "Paid (provisions and balance)", "value": row["paid"], "type": "currency"},
            {"key": "outstanding", "label": "Outstanding", "value": row["outstanding"], "type": "currency"},
            {"key": "status", "label": "Status", "value": row["status"], "type": "text"},
        ]},
    ]
    if payments:
        sections.append({"key": "payments", "title": "Payments recorded", "kind": "table", "columns": PAYMENT_COLUMNS,
                         "rows": payment_rows(payments)})
    if pick["liability"]:
        warnings += payment_check(pick["label"], money(pick["liability"] - pick["advances"]), pick["summary"], "ONSS",
                                  pick["label"]) if pick["summary"]["recorded"] else [warning(
            "WARNING", "BE_OBLIGATION_NOT_RECORDED",
            f"No ONSS quarter obligation is recorded for {pick['label']}. It is created when the DmfA is prepared "
            f"under {FILINGS_FIX}; record the provisions and the payment there.")]
    return {"formSections": sections, "totals": {k: row[k] for k in ("liability", "advances", "paid", "outstanding")},
            "warnings": warnings}


def holiday_contribution_sections(rows: list, year: int, annual_notice) -> dict:
    """Annual holiday contribution for one year: per blue-collar worker the holiday base (108% of gross pay) and the
    5.57% quarterly contribution declared with the DmfA; the 10.27% annual contribution comes from ONSS's yearly notice
    and is shown as Not recorded until it is recorded."""
    manual = [r for r in rows if r.get("manual")]
    table = [{"employeeId": r["employeeId"], "employeeName": r["employeeName"],
              "identifier": r.get("identifierMasked") or NOT_RECORDED,
              "base": money(r["ledger"].get("ONSS_MANUAL_108_BASE") or r["ledger"].get("ONSS_EMPLOYEE_BASE")),
              "quarterly": money(r.get("holidayFund"))} for r in manual]
    columns = [["employeeName", "Blue-collar worker", "text"], ["identifier", "NISS / BIS", "text"],
               ["base", "Holiday base (108%)", "currency"], ["quarterly", "Quarterly 5.57%", "currency"]]
    totals = {"workers": len(table), "base": money(sum(r["base"] for r in table)),
              "quarterly": money(sum(r["quarterly"] for r in table))}
    sections = [
        {"key": "workers", "title": f"Holiday contribution - {year}", "kind": "table", "columns": columns,
         "rows": table + ([_total_row(table, columns)] if table else [])},
        {"key": "annual", "title": "Annual contribution (10.27%, ONSS yearly notice)", "kind": "rows", "rows": [
            {"key": "quarterly", "label": "Quarterly contributions declared (5.57%)", "value": totals["quarterly"],
             "type": "currency"},
            {"key": "annual", "label": "Annual contribution per ONSS notice (10.27%)",
             "value": money(annual_notice) if annual_notice is not None else NOT_RECORDED,
             "type": "currency" if annual_notice is not None else "text"},
        ]},
    ]
    warnings = []
    if not manual:
        warnings.append(warning("INFO", "BE_NO_BLUE_COLLAR",
                                f"No blue-collar worker was paid in {year}: there is no holiday contribution. "
                                "White-collar holiday pay is paid by the employer directly."))
    elif annual_notice is None:
        warnings.append(warning("WARNING", "BE_HOLIDAY_NOTICE_NOT_RECORDED",
                                f"ONSS's annual holiday notice for {year} (10.27%, payable by 30 April) is not recorded. "
                                f"Record it under {FILINGS_FIX} when it arrives."))
    return {"formSections": sections, "totals": totals, "warnings": warnings}
