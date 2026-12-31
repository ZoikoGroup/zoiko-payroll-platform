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
    rows = [{"paidDate": p.get("paidOn") or p.get("paidDate") or p.get("date"), "amount": p.get("amount"),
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
