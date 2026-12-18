"""UK P45 / P60: the year, the employer references and the checks each
certificate needs (UK/CA reports Phase 1, 2026-12-18).

Only reads: the figures come from finalized payroll (Approved / Authorized /
Paid / Closed runs) through service.report_finalized_payslips, and nothing
here changes how PAYE or NI is worked out. A missing reference refuses the
certificate with what is missing, why and where to add it; it never blocks
payroll.
"""
from datetime import date
from typing import Optional

from app.core.exceptions import BadRequestException

UK_PAYSLIP_COUNTRY_CODES = ("UK", "GB")

PAYE_REFERENCE_FIX = ("My Organization → Edit organization → Tax & registration → Employer PAYE Reference "
                      "(or Company Compliance → Tax identifiers)")


def uk_tax_year(on: date) -> tuple:
    """(6 April, 5 April, "2026-27") of the UK tax year containing `on`."""
    start_year = on.year if (on.month, on.day) >= (4, 6) else on.year - 1
    return date(start_year, 4, 6), date(start_year + 1, 4, 5), f"{start_year}-{str(start_year + 1)[-2:]}"


def certificate_context(report_type: str, employee, as_of_date: Optional[date], employer_ids: dict) -> dict:
    """Year bounds, employer references, warnings and the employee values a
    P45 / P60 shows. Raises BadRequestException when the certificate can't be
    produced (no PAYE reference)."""
    from app.modules.payroll.service import employer_reference_value
    from app.modules.payroll.employee_validation import mask_identifier

    leaving = getattr(employee, "date_of_leaving", None)
    on = as_of_date or (leaving if report_type == "P45" else None) or date.today()
    start, year_end, label = uk_tax_year(on)
    end = on if report_type == "P45" else year_end

    paye_reference = employer_reference_value("paye_reference", employer_ids)
    if not paye_reference:
        raise BadRequestException(
            f"{report_type} can't be produced: your employer PAYE reference isn't set. HMRC requires it on every "
            f"{report_type}. Add it under {PAYE_REFERENCE_FIX}, then generate again. Payroll is not affected."
        )
    warnings = []
    nino = ((getattr(employee, "compliance_fields", None) or {}).get("nino") or "").strip()
    if not nino:
        warnings.append({"level": "WARNING", "code": "NINO_MISSING",
                         "message": f"{employee.name} has no National Insurance number, so it is left blank. "
                                    "Add it under Employees → edit employee → National Insurance number."})
    if report_type == "P45" and not leaving:
        warnings.append({"level": "WARNING", "code": "LEAVING_DATE_MISSING",
                         "message": f"{employee.name} has no leaving date, so the P45 uses {on.isoformat()}. "
                                    "Record it under Employees → edit employee → Date of leaving."})
    return {
        "periodStart": start, "periodEnd": end, "yearLabel": label,
        "countryCodes": UK_PAYSLIP_COUNTRY_CODES,
        # P60 / P45 certify the pay of the year: refuse when there is none.
        "requirePay": report_type == "P60",
        "noPayFix": "Approve this tax year's payroll run(s) under Payroll → Runs, then generate again.",
        "periodText": f"tax year {label} ({start.strftime('%d %b %Y')} – {end.strftime('%d %b %Y')})",
        "employerReferences": {
            "paye_reference": paye_reference,
            "accounts_office_reference": employer_reference_value("accounts_office_reference", employer_ids),
        },
        "fieldOverrides": {
            "employer_paye_reference": paye_reference,
            "employer_accounts_office_reference": employer_reference_value("accounts_office_reference",
                                                                           employer_ids),
        },
        "employeeOverrides": {"nino": mask_identifier(nino) if nino else None},
        "warnings": warnings,
        "extra": {"leavingDate": on.isoformat()} if report_type == "P45" else {},
    }


# ── Phase 2: the sample's sections, from stored payroll / employee data ──────
NOT_RECORDED = "Not recorded"


def _money(items, column) -> float:
    return round(sum(float(getattr(i, column, 0) or 0) for i in items), 2)


def _split_name(name: str) -> tuple:
    parts = (name or "").strip().split()
    return (parts[-1], " ".join(parts[:-1])) if len(parts) > 1 else ((parts[0] if parts else ""), "")


def _loan_plan(employee) -> Optional[str]:
    plan = (getattr(employee, "study_loan_plan", None) or "").strip()
    return None if not plan or plan.upper() in ("NONE", "NO", "0") else plan


def _previous(records: list) -> tuple:
    """(pay, tax) from the recorded previous employment(s) of the tax year; None when nothing is recorded."""
    if not records:
        return None, None
    return (round(sum(float(r.get("pay") or 0) for r in records), 2),
            round(sum(float(r.get("tax") or 0) for r in records), 2))


def form_sections(report_type: str, employee, rows: list, ctx: dict, employer: dict, employer_ids: dict,
                  records: Optional[list] = None) -> dict:
    """formDetails / formSections in the sample's order (P60 page 4, P45 page 5).
    Every figure is a total of finalized payslips or a value already on the
    employee record; anything not stored says "Not recorded", never 0."""
    items = [item for item, _run, _when in rows]
    surname, forenames = _split_name(employee.name)
    tax_code = getattr(employee, "tax_code", None) or None
    ni_letter = getattr(employee, "ni_category", None) or None
    gross, tax = _money(items, "gross_pay"), _money(items, "tds")
    prev_pay, prev_tax = _previous(records or [])
    refs = ctx["employerReferences"]
    details = [
        {"key": "surname", "label": "Surname", "value": surname},
        {"key": "forenames", "label": "Forenames" if report_type == "P60" else "First names", "value": forenames},
        {"key": "nino", "label": "National Insurance number", "value": ctx["employeeOverrides"].get("nino")},
        {"key": "worksNumber", "label": "Works number", "value": getattr(employee, "employee_code", None)},
        {"key": "payeReference", "label": "Employer's PAYE reference", "value": refs.get("paye_reference")},
        {"key": "employer", "label": "Employer", "value": ", ".join(v for v in (employer.get("name"), employer.get("address")) if v) or None},
    ]
    sections = []
    if report_type == "P60":
        details.append({"key": "taxYear", "label": "Tax year to", "value": ctx["periodEnd"].strftime("%d %B %Y")})
        sections.append({
            "key": "payAndTax", "title": "Pay and Income Tax details", "kind": "table",
            "columns": [["item", "", "text"], ["pay", "Pay", "currency"], ["tax", "Tax deducted", "currency"]],
            "rows": [
                {"item": "In previous employment(s)", "pay": NOT_RECORDED if prev_pay is None else prev_pay,
                 "tax": NOT_RECORDED if prev_tax is None else prev_tax},
                {"item": "In this employment", "pay": gross, "tax": tax},
                {"item": "Total for year" if prev_pay is not None else "Total for year (this employment only)",
                 "pay": round(gross + (prev_pay or 0), 2), "tax": round(tax + (prev_tax or 0), 2)},
            ],
        })
        sections.append({
            "key": "niContributions", "title": "National Insurance contributions in this employment", "kind": "table",
            "columns": [["niLetter", "NI letter", "text"], ["atLel", "Earnings at the LEL", "currency"],
                        ["lelToPt", "Earnings above LEL up to PT", "currency"],
                        ["ptToUel", "Earnings above PT up to UEL", "currency"],
                        ["contributions", "Employee's contributions", "currency"]],
            # The LEL / PT / UEL earnings are not stored per payslip yet (Phase 3, D1).
            "rows": [{"niLetter": ni_letter, "atLel": NOT_RECORDED, "lelToPt": NOT_RECORDED, "ptToUel": NOT_RECORDED,
                      "contributions": _money(items, "ni_employee")}],
        })
        plan = _loan_plan(employee)
        sections.append({
            "key": "otherDetails", "title": "Other details", "kind": "rows",
            "rows": [
                {"key": "finalTaxCode", "label": "Final tax code", "value": tax_code},
                {"key": "statutoryPayments", "label": "Statutory payments included in pay above", "value": NOT_RECORDED},
                {"key": "studentLoan", "label": f"Student loan deductions{f' ({plan})' if plan else ''}", "type": "currency",
                 "value": _money(items, "study_loan_deduction")},
                {"key": "postgradLoan", "label": "Postgraduate loan deductions", "type": "currency",
                 "value": _money(items, "postgrad_loan_deduction")},
                {"key": "employeePension", "label": "Employee pension contributions", "type": "currency",
                 "value": _money(items, "employee_pension")},
                {"key": "employerNi", "label": "Employer National Insurance (for your records)", "type": "currency",
                 "value": _money(items, "employer_ni")},
            ],
        })
    else:
        dob = getattr(employee, "date_of_birth", None)
        details.append({"key": "dateOfBirth", "label": "Date of birth", "value": dob.isoformat() if dob else None})
        details.append({"key": "leavingDate", "label": "Leaving date", "value": ctx["periodEnd"].isoformat()})
        last = rows[-1] if rows else None
        last_pay = (f"{last[2].isoformat()} / Month {last[0].tax_month}" if last and last[0].tax_month
                    else (last[2].isoformat() if last else None))
        code = (tax_code or "").upper().replace(" ", "")
        week1 = None if not code else ("Yes" if code.endswith(("W1", "M1", "X")) else "No (cumulative)")
        sections.append({
            "key": "taxDetails", "title": "Tax details at leaving date", "kind": "rows",
            "rows": [
                {"key": "taxCode", "label": "Tax code at leaving date", "value": tax_code},
                {"key": "week1Month1", "label": "Week 1 / Month 1 basis applies", "value": week1},
                {"key": "lastPay", "label": "Last pay date / tax month in this employment", "value": last_pay},
                {"key": "totalPay", "label": "Total pay to date in this employment", "type": "currency", "value": gross},
                {"key": "totalTax", "label": "Total tax to date in this employment", "type": "currency", "value": tax},
                {"key": "previous", "label": "Pay and tax in previous employment this tax year",
                 "value": NOT_RECORDED if prev_pay is None
                 else ("Nil" if not (prev_pay or prev_tax) else f"Pay £{prev_pay:,.2f} / tax £{prev_tax:,.2f}")},
                {"key": "studentLoan", "label": "Student loan deductions to continue",
                 "value": f"Yes ({_loan_plan(employee)})" if _loan_plan(employee) else "No"},
                {"key": "postgradLoan", "label": "Postgraduate loan deductions to continue",
                 "value": "Yes" if getattr(employee, "has_postgrad_loan", False) else "No"},
            ],
        })
        signatory = ", ".join(v for v in (employer_ids.get("signatory_name"), employer_ids.get("signatory_title")) if v)
        sections.append({
            "key": "declaration", "title": "Employer's declaration", "kind": "rows",
            "rows": [
                {"key": "signatory", "label": "Employer", "value": signatory or None},
                {"key": "date", "label": "Date", "value": date.today().isoformat()},
            ],
        })
    return {"formDetails": details, "formSections": sections}
