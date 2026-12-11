"""South Africa payslip: the retirement-fund line carries South Africa's own term, never the UK's "Workplace Pension" (nor
"Social Security", which South Africa has no line for). Lazy app.* imports."""
from datetime import date
from decimal import Decimal


def test_za_payslip_names_retirement_fund_and_uif_in_south_african_terms(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem
    from tests.payslip_pdf_harness import _pdf_text

    emp = PayrollEmployee(organization_id=organization.id, employee_code="ZA-L1", name="Thandi Example", country_code="ZA",
                          ctc=Decimal("360000"), date_of_joining=date(2024, 4, 1))
    db.add(emp)
    db.commit()
    run = PayrollRun(organization_id=organization.id, period_label="2026-11", period_start=date(2026, 11, 1),
                     period_end=date(2026, 11, 30), pay_date=date(2026, 11, 30))
    db.add(run)
    db.commit()
    item = PayslipItem(payroll_run_id=run.id, employee_id=emp.id, organization_id=organization.id, employee_name="Thandi Example",
                       country_code="ZA", basic_salary=Decimal("30000.00"), gross_pay=Decimal("30000.00"), tds=Decimal("3000.00"),
                       esi=Decimal("177.12"), employee_pension=Decimal("1500.00"), total_deductions=Decimal("4677.12"),
                       net_pay=Decimal("25322.88"))
    db.add(item)
    db.commit()
    text = _pdf_text(service.generate_payslip_pdf_bytes(db, item.id, organization.id))
    assert "Retirement Fund Contribution (Employee)" in text and "UIF (Employee)" in text and "PAYE" in text, text
    assert "Workplace Pension" not in text and "Social Security" not in text
