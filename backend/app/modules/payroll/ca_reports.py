"""Canada T4 / RL-1 / ROE: the year, the employer numbers and the checks each
slip needs (UK/CA reports Phase 1, 2026-12-18).

Only reads: the figures come from finalized payroll (Approved / Authorized /
Paid / Closed runs) through service.report_finalized_payslips, and nothing
here changes how CPP, EI, QPP or tax is worked out. A missing employer number
refuses that slip with what is missing, why and where to add it; it never
blocks payroll.
"""
from datetime import date
from typing import Optional

from app.core.exceptions import BadRequestException

CA_PAYSLIP_COUNTRY_CODES = ("CA",)

_FIX = "My Organization → Edit organization → Tax & registration → {label} (or Company Compliance → Tax identifiers)"

_EMPLOYER_NUMBER = {
    # report type: (reference key, label on the form, authority)
    "T4": ("ca_payroll_account_number", "CRA payroll program account (RP)", "The CRA"),
    "ROE": ("ca_payroll_account_number", "CRA payroll program account (RP)", "Service Canada"),
    "RL1": ("ca_rq_identification_number", "Revenu Québec identification number", "Revenu Québec"),
}


def certificate_context(report_type: str, employee, as_of_date: Optional[date], employer_ids: dict) -> dict:
    """Year bounds, employer numbers, warnings and the employee values a
    T4 / RL-1 / ROE shows. Raises BadRequestException when the slip can't be
    produced (no employer number in the right format)."""
    # SIN masked as on the payslip (XXX-XXX-123); the full SIN only ever on the form PDF.
    from app.modules.payroll.service import _sin_masked, employer_reference_value

    on = as_of_date or date.today()
    key, label, authority = _EMPLOYER_NUMBER[report_type]
    number = employer_reference_value(key, employer_ids)
    if not number:
        raise BadRequestException(
            f"{'RL-1' if report_type == 'RL1' else report_type} can't be produced: your {label} isn't set. "
            f"{authority} requires it on every {'RL-1' if report_type == 'RL1' else report_type}. "
            f"Add it under {_FIX.format(label=label)}, then generate again. Payroll is not affected."
        )
    if report_type == "ROE":
        # Earnings up to the interruption of earnings, this calendar year; one ROE per interruption date.
        start, end, label_year = date(on.year, 1, 1), on, on.isoformat()
    else:
        start, end, label_year = date(on.year, 1, 1), date(on.year, 12, 31), str(on.year)
    warnings = []
    sin = ((getattr(employee, "compliance_fields", None) or {}).get("sin") or "").strip()
    if not sin:
        warnings.append({"level": "WARNING", "code": "SIN_MISSING",
                         "message": f"{employee.name} has no Social Insurance Number, so it is left blank. "
                                    "Add it under Employees → edit employee → SIN."})
    business_number = employer_reference_value("ca_business_number", employer_ids)
    return {
        "periodStart": start, "periodEnd": end, "yearLabel": label_year,
        "countryCodes": CA_PAYSLIP_COUNTRY_CODES,
        # T4 / RL-1 certify the year's pay: refuse when there is none.
        "requirePay": report_type in ("T4", "RL1"),
        "noPayFix": "Approve this year's payroll run(s) under Payroll → Runs, then generate again.",
        "periodText": (f"{start.strftime('%d %b %Y')} – {end.strftime('%d %b %Y')}" if report_type == "ROE"
                       else f"calendar year {on.year}"),
        "employerReferences": {
            "business_number": business_number,
            "payroll_account_number": employer_reference_value("ca_payroll_account_number", employer_ids),
            "rq_identification_number": employer_reference_value("ca_rq_identification_number", employer_ids),
            "neq": employer_reference_value("ca_neq", employer_ids),
        },
        # The seeded "employer_bn" field: the number this slip is filed under.
        "fieldOverrides": {"employer_bn": number},
        "employeeOverrides": {"sin": _sin_masked(sin)},
        "warnings": warnings,
        "extra": {"lastDayPaid": on.isoformat()} if report_type == "ROE" else {},
    }
