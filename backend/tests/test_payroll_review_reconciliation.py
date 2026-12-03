"""Payroll-run review screen data (QA BUG-001) and run-vs-payslip match (QA BUG-002).

BUG-001: the review screen builds its deduction columns from the preview API rows. For every
registration country whose sample employee the engine can calculate with no tenant data, the row
must satisfy  gross - income tax - contributions = net  to the cent, so the screen's columns
(all named deductions + one "Other deductions") add up. Countries that block without configured
statutory data are reported as skipped, never silently passed.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.core.jurisdiction import REGISTRATION_COUNTRIES, get_jurisdiction_code


def _employee(db, org_id, code, country):
    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Employee {code}", country_code=country,
                          ctc=Decimal("600000"), basic=Decimal("300000"), hra=Decimal("120000"),
                          date_of_joining=date(2024, 4, 1), date_of_birth=date(1990, 1, 1))
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


KNOWN_PRE_EXISTING: dict = {}      # none left: Puerto Rico's preview crash is fixed (build_context_from_employee)


@pytest.mark.parametrize("country", REGISTRATION_COUNTRIES)
def test_review_row_reconciles_to_net_for_every_calculable_country(db, organization, country):
    from app.modules.payroll import service

    from app.modules.payroll.engine.countries.shared import MissingComplianceConfigurationError

    code = get_jurisdiction_code(country)
    if code in KNOWN_PRE_EXISTING:
        pytest.xfail(KNOWN_PRE_EXISTING[code])
    emp = _employee(db, organization.id, f"R-{code}", code)
    try:
        out = service.preview_payroll_run(db, organization.id, [emp.id], code, date(2026, 11, 1), date(2026, 11, 30))
    except MissingComplianceConfigurationError as exc:     # fail-closed: needs configured statutory data
        pytest.skip(f"{code}: not calculable without configured data ({exc.key})")
    row = out["employees"][0]
    if row.get("blocked") or row.get("monthlyGross") is None:
        pytest.skip(f"{code}: blocked ({row.get('blockedReasonCode')})")
    shown = Decimal(str(row["monthlyTax"])) + Decimal(str(row["monthlyContributions"]))
    assert Decimal(str(row["monthlyGross"])) - shown == Decimal(str(row["monthlyNet"])), (
        f"{code}: gross {row['monthlyGross']} - tax {row['monthlyTax']} - contributions "
        f"{row['monthlyContributions']} != net {row['monthlyNet']}")



def test_puerto_rico_run_preview_calculates(db, organization):
    """Puerto Rico's preview used to raise TypeError (build_context_from_employee() got an unexpected keyword
    argument 'ytd_pr_ss_wages_before'): its YTD wage-base kwargs were never declared on the context builder."""
    from app.modules.payroll import service

    emp = _employee(db, organization.id, "R-PR", "PR")
    out = service.preview_payroll_run(db, organization.id, [emp.id], "PR", date(2026, 11, 1), date(2026, 11, 30))
    row = out["employees"][0]
    assert not row.get("blocked") and row["monthlyGross"] > 0
    assert Decimal(str(row["monthlyGross"])) - Decimal(str(row["monthlyTax"])) - Decimal(str(row["monthlyContributions"])) \
        == Decimal(str(row["monthlyNet"]))
