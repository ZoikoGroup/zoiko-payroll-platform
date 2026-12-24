"""
tests/test_au_state_payroll_tax_return.py
---------------------------------------------
Phase 9 (Forms & Reports, ZP-TAX-AU-2026-27-001 §15-18, 2026-09-17) —
proves service.generate_au_state_payroll_tax_return, a bespoke,
cross-run generator (same reasoning as generate_india_form_138's own
quarter-summing) that sums each finalized PayslipItem's own
employer_payroll_tax (already the correct INCREMENTAL period liability,
per calculate_au_state_payroll_tax's telescope_period_amount) across a
reporting period spanning multiple pay runs, scoped to one state.
"""
from datetime import date

from app.core.exceptions import BadRequestException
from app.modules.payroll import service
from app.modules.payroll.schemas import ReportTemplateUpsert


def _make_user(db, email):
    from app.modules.auth.models import User, UserRole
    user = User(email=email, hashed_password="x", role=UserRole.PAYROLL_ADMIN, first_name="Test", last_name="User")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _make_au_company(db, organization_id):
    from app.modules.payroll.models import CompanyComplianceDetails
    company = CompanyComplianceDetails(
        organization_id=organization_id, name="Acme Australia Pty Ltd", tax_no="51824753556",
        jurisdiction_country="AU", jurisdiction_state="",
    )
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _make_au_run_with_payslip(db, organization_id, *, period_label, period_start, period_end, pay_date,
                               employer_payroll_tax, work_state="NSW", status="Approved", employee_code="AU-STATE-E1"):
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    employee = db.query(PayrollEmployee).filter(
        PayrollEmployee.organization_id == organization_id, PayrollEmployee.employee_code == employee_code,
    ).first()
    if not employee:
        employee = PayrollEmployee(organization_id=organization_id, employee_code=employee_code, name="State Tax Employee")
        db.add(employee)
        db.commit()
        db.refresh(employee)

    run = PayrollRun(
        organization_id=organization_id, period_label=period_label,
        period_start=period_start, period_end=period_end, pay_date=pay_date,
        status=status, total_gross=100000, total_deductions=20000, total_net=80000,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee.id, organization_id=organization_id,
        employee_name="State Tax Employee", basic_salary=100000, gross_pay=100000,
        work_state=work_state, employer_payroll_tax=employer_payroll_tax,
        total_deductions=20000, net_pay=80000,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return run, employee, item


def _build_au_nsw_template(db, creator, approver):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="AU-PAYROLL-TAX-NSW", name="New South Wales Payroll Tax Return", reportType="AU_PAYROLL_TAX_RETURN",
            jurisdictionCountry="AU", jurisdictionState="NSW", reportingYear="2026-27", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    template = service.set_report_template_approver(db, template.id, actor_id=approver.id)
    template = service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    template = service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    assert template.status == "Active"
    return template


def test_generate_au_state_payroll_tax_return_sums_across_multiple_runs(db, organization):
    """A quarter spans 3 monthly runs — the return must sum every
    finalized run's own employer_payroll_tax within the date range, not
    just the single most-recent run (the same cross-run requirement
    generate_india_form_138 already proves for a different jurisdiction)."""
    creator = _make_user(db, "au-state-tax-creator@test.example.com")
    approver = _make_user(db, "au-state-tax-approver@test.example.com")
    _make_au_company(db, organization.id)
    _make_au_run_with_payslip(
        db, organization.id, period_label="Jul 2026", period_start=date(2026, 7, 1), period_end=date(2026, 7, 31),
        pay_date=date(2026, 7, 31), employer_payroll_tax=1000,
    )
    _make_au_run_with_payslip(
        db, organization.id, period_label="Aug 2026", period_start=date(2026, 8, 1), period_end=date(2026, 8, 31),
        pay_date=date(2026, 8, 31), employer_payroll_tax=1200,
    )
    _make_au_run_with_payslip(
        db, organization.id, period_label="Sep 2026", period_start=date(2026, 9, 1), period_end=date(2026, 9, 30),
        pay_date=date(2026, 9, 30), employer_payroll_tax=1500,
    )
    template = _build_au_nsw_template(db, creator, approver)

    generated = service.generate_au_state_payroll_tax_return(
        db, organization.id, template.id, "NSW", date(2026, 7, 1), date(2026, 9, 30), actor_id=creator.id,
    )
    assert generated.status == "Generated"
    assert generated.jurisdiction_state == "NSW"
    assert generated.rendered_data["totals"]["total_employer_payroll_tax"] == 3700.0
    assert generated.rendered_data["totals"]["payslip_count"] == 3


def test_generate_au_state_payroll_tax_return_excludes_other_states(db, organization):
    creator = _make_user(db, "au-state-tax-other-creator@test.example.com")
    approver = _make_user(db, "au-state-tax-other-approver@test.example.com")
    _make_au_company(db, organization.id)
    _make_au_run_with_payslip(
        db, organization.id, period_label="Jul 2026", period_start=date(2026, 7, 1), period_end=date(2026, 7, 31),
        pay_date=date(2026, 7, 31), employer_payroll_tax=1000, work_state="NSW", employee_code="AU-STATE-NSW",
    )
    _make_au_run_with_payslip(
        db, organization.id, period_label="Jul 2026 VIC", period_start=date(2026, 7, 1), period_end=date(2026, 7, 31),
        pay_date=date(2026, 7, 31), employer_payroll_tax=5000, work_state="VIC", employee_code="AU-STATE-VIC",
    )
    template = _build_au_nsw_template(db, creator, approver)

    generated = service.generate_au_state_payroll_tax_return(
        db, organization.id, template.id, "NSW", date(2026, 7, 1), date(2026, 7, 31), actor_id=creator.id,
    )
    assert generated.rendered_data["totals"]["total_employer_payroll_tax"] == 1000.0
    assert generated.rendered_data["totals"]["payslip_count"] == 1


def test_generate_au_state_payroll_tax_return_rejects_mismatched_state(db, organization):
    creator = _make_user(db, "au-state-tax-mismatch-creator@test.example.com")
    approver = _make_user(db, "au-state-tax-mismatch-approver@test.example.com")
    _make_au_company(db, organization.id)
    _make_au_run_with_payslip(
        db, organization.id, period_label="Jul 2026", period_start=date(2026, 7, 1), period_end=date(2026, 7, 31),
        pay_date=date(2026, 7, 31), employer_payroll_tax=1000,
    )
    template = _build_au_nsw_template(db, creator, approver)
    try:
        service.generate_au_state_payroll_tax_return(
            db, organization.id, template.id, "VIC", date(2026, 7, 1), date(2026, 7, 31), actor_id=creator.id,
        )
        assert False, "expected BadRequestException"
    except BadRequestException:
        pass


def test_au_payroll_tax_return_projects_the_financial_year_against_the_threshold(db, organization):
    """Australia reports P2 (specimen A5): the return adds the financial year so far in the state (wages + super
    guarantee), projected to 12 months, and the payroll tax that projection attracts with the engine's own annual
    formula: liable or below the threshold, and "not available" when the state's rates aren't configured."""
    from app.modules.payroll.models import PayslipItem

    creator = _make_user(db, "au-state-tax-proj-creator@test.example.com")
    approver = _make_user(db, "au-state-tax-proj-approver@test.example.com")
    _make_au_company(db, organization.id)
    for month in (7, 8, 9):
        _run, _employee, item = _make_au_run_with_payslip(
            db, organization.id, period_label=f"WA {month}", period_start=date(2026, month, 1),
            period_end=date(2026, month, 28), pay_date=date(2026, month, 28), employer_payroll_tax=0, work_state="WA",
            employee_code="AU-STATE-WA",
        )
        db.query(PayslipItem).filter(PayslipItem.id == item.id).update({"employer_pension": 12000})
    db.commit()

    wa = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="AU-PAYROLL-TAX-WA", name="Western Australia Payroll Tax Return", reportType="AU_PAYROLL_TAX_RETURN",
            jurisdictionCountry="AU", jurisdictionState="WA", reportingYear="2026-27", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, wa.id, actor_id=approver.id)
    service.set_report_template_status(db, wa.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, wa.id, "Active", actor_id=creator.id)

    report = service.generate_au_state_payroll_tax_return(db, organization.id, wa.id, "WA", date(2026, 9, 1),
                                                          date(2026, 9, 30))
    data = report.rendered_data
    assert data["totals"]["total_employer_payroll_tax"] == 0.0  # the existing totals are unchanged
    projection = data["projection"]
    assert projection["financialYear"] == "2026-27"
    assert projection["taxableWagesYtd"] == 336000.0  # 3 x (100,000 wages + 12,000 super)
    assert projection["projectedTaxableWages"] == 1344000.0  # 336,000 / 3 months x 12
    assert projection["projectedTax"] > 0 and projection["status"].startswith("Liable")
    assert "PAYROLL_TAX_NOT_REGISTERED" in {w["code"] for w in data["validation"]}

    # NSW has no payroll-tax brackets configured in this database: projection not available, never a guess.
    _make_au_run_with_payslip(
        db, organization.id, period_label="NSW Jul", period_start=date(2026, 7, 1), period_end=date(2026, 7, 31),
        pay_date=date(2026, 7, 31), employer_payroll_tax=0,
    )
    nsw = _build_au_nsw_template(db, creator, approver)
    nsw_report = service.generate_au_state_payroll_tax_return(db, organization.id, nsw.id, "NSW", date(2026, 7, 1),
                                                              date(2026, 7, 31))
    assert nsw_report.rendered_data["projection"]["projectedTax"] is None
    assert "PAYROLL_TAX_RATES_NOT_CONFIGURED" in {w["code"] for w in nsw_report.rendered_data["validation"]}
