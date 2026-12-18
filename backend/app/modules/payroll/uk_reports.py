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
