"""
tests/test_au_superstream_report.py
--------------------------------------
Phase 9 (Forms & Reports, ZP-TAX-AU-2026-27-001 §12, 2026-09-17) — proves
service.generate_au_superstream_report, a BESPOKE generator (same
reasoning as generate_uk_eps) reading SuperGuaranteeLiability directly,
since that table's fund_receipt_deadline/status/submitted_at/received_at
fields have no data_source_kind in the generic generate_report_from_
template engine. Uses the seeded "AU-SUPERSTREAM" ReportTemplate shape
(scripts/seed_statutory_report_templates.py) reproduced inline.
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


def _make_au_run_with_sg_liability(db, organization_id, status="Approved"):
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    employee = PayrollEmployee(organization_id=organization_id, employee_code="AU-E002", name="Priya Nair")
    db.add(employee)
    db.commit()
    db.refresh(employee)

    run = PayrollRun(
        organization_id=organization_id, period_label="Aug 2026",
        period_start=date(2026, 8, 1), period_end=date(2026, 8, 31), pay_date=date(2026, 8, 31),
        status=status, total_gross=8000, total_deductions=2000, total_net=6000,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee.id, organization_id=organization_id,
        employee_name="Priya Nair", basic_salary=8000, gross_pay=8000,
        tds=1600, employer_pension=960, total_deductions=2000, net_pay=6000,
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    liability = service.create_au_sg_liability(
        db, organization_id, employee.id, run.pay_date, qualifying_earnings=8000, sg_rate_pct=12,
        sg_amount=960, ytd_qualifying_earnings_after=8000, mcb_reached=False, payslip_item_id=item.id,
    )
    db.commit()
    return run, employee, item, liability


def _build_au_superstream_template(db, creator, approver):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="AU-SUPERSTREAM", name="SuperStream Contribution Message", reportType="SUPERSTREAM",
            jurisdictionCountry="AU", reportingYear="2026-27", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    template = service.set_report_template_approver(db, template.id, actor_id=approver.id)
    assert template.status == "Approved"
    template = service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    template = service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    assert template.status == "Active"
    return template


def test_generate_au_superstream_report_end_to_end(db, organization):
    creator = _make_user(db, "au-superstream-creator@test.example.com")
    approver = _make_user(db, "au-superstream-approver@test.example.com")
    _make_au_company(db, organization.id)
    run, employee, item, liability = _make_au_run_with_sg_liability(db, organization.id, status="Approved")
    template = _build_au_superstream_template(db, creator, approver)

    generated = service.generate_au_superstream_report(db, organization.id, template.id, run.id, actor_id=creator.id)
    assert generated.status == "Generated"
    assert generated.report_type == "SUPERSTREAM"
    assert generated.jurisdiction_country == "AU"

    employees = generated.rendered_data["employees"]
    assert len(employees) == 1
    assert employees[0]["employeeId"] == employee.id
    assert employees[0]["employeeName"] == "Priya Nair"
    assert employees[0]["values"]["sg_amount"] == 960.0
    assert employees[0]["values"]["qualifying_earnings"] == 8000.0
    assert employees[0]["values"]["status"] == "PENDING"
    assert employees[0]["values"]["fund_receipt_deadline"] is not None
    assert generated.rendered_data["totals"]["total_sg_amount"] == 960.0
    assert generated.rendered_data["totals"]["contribution_count"] == 1
    assert generated.rendered_data["employer"]["employer_name"] == "Acme Australia Pty Ltd"


def test_generate_au_superstream_report_empty_when_no_liabilities(db, organization):
    """A run with no SuperGuaranteeLiability rows yet (SG Phase 2 not
    wired for this org) produces an empty employees list rather than
    raising — matches every other report generator's "nothing to
    report" handling."""
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    creator = _make_user(db, "au-superstream-empty-creator@test.example.com")
    approver = _make_user(db, "au-superstream-empty-approver@test.example.com")
    _make_au_company(db, organization.id)
    employee = PayrollEmployee(organization_id=organization.id, employee_code="AU-E003", name="No SG Employee")
    db.add(employee)
    db.commit()
    db.refresh(employee)
    run = PayrollRun(
        organization_id=organization.id, period_label="Sep 2026",
        period_start=date(2026, 9, 1), period_end=date(2026, 9, 30), pay_date=date(2026, 9, 30),
        status="Approved", total_gross=5000, total_deductions=1000, total_net=4000,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee.id, organization_id=organization.id,
        employee_name="No SG Employee", basic_salary=5000, gross_pay=5000,
        tds=1000, total_deductions=1000, net_pay=4000,
    )
    db.add(item)
    db.commit()

    template = _build_au_superstream_template(db, creator, approver)
    generated = service.generate_au_superstream_report(db, organization.id, template.id, run.id, actor_id=creator.id)
    assert generated.rendered_data["employees"] == []
    assert generated.rendered_data["totals"]["total_sg_amount"] == 0.0


def test_generate_au_superstream_report_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "au-superstream-wrongtype-creator@test.example.com")
    approver = _make_user(db, "au-superstream-wrongtype-approver@test.example.com")
    _make_au_company(db, organization.id)
    run, employee, item, liability = _make_au_run_with_sg_liability(db, organization.id, status="Approved")

    wrong_template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="AU-STP-WRONGTYPE", name="Single Touch Payroll", reportType="STP",
            jurisdictionCountry="AU", reportingYear="2026-27", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    try:
        service.generate_au_superstream_report(db, organization.id, wrong_template.id, run.id, actor_id=creator.id)
        assert False, "expected BadRequestException"
    except BadRequestException:
        pass


def _au_template(db, creator, approver, key, report_type):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(templateKey=key, name=key, reportType=report_type, jurisdictionCountry="AU",
                                 reportingYear="2026-27", documentScope="AGGREGATE"), actor_id=creator.id)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    return service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)


def test_au_payday_super_deadline_skips_public_holidays_and_reports_fund_replies(db, organization):
    """Australia reports P3: the Payday Super deadline is 7 business days with the organisation's AU public holidays
    excluded; the Payday Super report shows each payday against the fund's recorded reply; SG charge exceptions lists
    late, rejected and overdue contributions with notional earnings at the employer's rate; SuperStream shows the
    member's fund details and the reconciliation."""
    from decimal import Decimal
    from app.modules.payroll import statutory_records
    from app.modules.payroll.models import CompanyComplianceDetails, PayrollEmployee, PayrollHoliday, PayrollRun, PayslipItem

    creator = _make_user(db, "au-payday-creator@test.example.com")
    approver = _make_user(db, "au-payday-approver@test.example.com")
    company = _make_au_company(db, organization.id)
    company.tax_identifiers = {**(company.tax_identifiers or {}), "abn": "51824753556", "sg_charge_interest_rate_pct": "10"}
    db.add(PayrollHoliday(organization_id=organization.id, date=date(2025, 12, 25), name="Christmas Day", country="AU"))
    db.add(PayrollHoliday(organization_id=organization.id, date=date(2025, 12, 26), name="Boxing Day", country="AU"))
    db.commit()

    names = ("Ava Brown", "Leo Smith", "Zoe King")
    employees = []
    for code, name in zip(("AU-PS1", "AU-PS2", "AU-PS3"), names):
        employee = PayrollEmployee(organization_id=organization.id, employee_code=code, name=name, country_code="AU",
                                   compliance_fields={"super_fund_name": "AustralianSuper",
                                                      "super_fund_usi": "STA0100AU", "super_member_number": "M123"})
        db.add(employee)
        employees.append(employee)
    db.commit()
    run = PayrollRun(organization_id=organization.id, period_label="Dec 2025", period_start=date(2025, 12, 1),
                     period_end=date(2025, 12, 23), pay_date=date(2025, 12, 23), status="Approved",
                     total_gross=0, total_deductions=0, total_net=0)
    db.add(run)
    db.commit()
    liabilities = []
    for employee in employees:
        item = PayslipItem(payroll_run_id=run.id, employee_id=employee.id, organization_id=organization.id,
                           employee_name=employee.name, country_code="AU", basic_salary=5000, gross_pay=5000,
                           employer_pension=600, total_deductions=0, net_pay=5000)
        db.add(item)
        db.commit()
        liabilities.append(service.create_au_sg_liability(
            db, organization.id, employee.id, date(2025, 12, 23), Decimal("5000"), Decimal("12"), Decimal("600"),
            payslip_item_id=item.id))
    db.commit()
    # 24, 29, 30, 31 Dec, 1, 2, 5 Jan (1 Jan is not in this organisation's holidays): Christmas and
    # Boxing Day don't count.
    assert liabilities[0].fund_receipt_deadline == date(2026, 1, 5)
    assert service._add_business_days(date(2025, 12, 23), 7) == date(2026, 1, 1)  # weekends only

    statutory_records.record(db, organization.id, record_type="AU_SUPER_FUND_RESPONSE", period_key="2025-12-23",
                             employee_id=employees[0].id,
                             data={"outcome": "RECEIVED", "responseDate": "2026-01-04", "amount": "600"})
    statutory_records.record(db, organization.id, record_type="AU_SUPER_FUND_RESPONSE", period_key="2025-12-23",
                             employee_id=employees[1].id,
                             data={"outcome": "RECEIVED", "responseDate": "2026-01-15", "amount": "600"})
    statutory_records.record(db, organization.id, record_type="AU_SUPER_FUND_RESPONSE", period_key="2025-12-23",
                             employee_id=employees[2].id,
                             data={"outcome": "REJECTED", "responseDate": "2026-01-02", "reason": "Unknown member"})

    payday = service.generate_au_payday_super(
        db, organization.id, _au_template(db, creator, approver, "AU-PAYDAY-SUPER", "AU_PAYDAY_SUPER").id,
        "2025-26", "MONTHLY", 6)
    status = {r["employee"]: r["status"] for r in payday.rendered_data["formSections"][1]["rows"] if r.get("payDate")}
    assert status["Ava Brown"] == "Received on time"
    assert status["Leo Smith"] == "Received late (10 days)"
    assert status["Zoe King"].startswith("Rejected by the fund")
    assert payday.rendered_data["employerTotals"]["sg_total"] == 1800.0

    exceptions = service.generate_au_sg_exceptions(
        db, organization.id, _au_template(db, creator, approver, "AU-SG-EXCEPTIONS", "AU_SG_EXCEPTIONS").id,
        "2025-26", "QUARTERLY", 2)
    rows = {r["employee"]: r for r in exceptions.rendered_data["formSections"][0]["rows"] if r.get("payDate")}
    assert set(rows) == {"Leo Smith", "Zoe King"}  # rejected is overdue by today (after 5 Jan 2026)
    assert rows["Leo Smith"]["shortfall"] == 600.0 and rows["Leo Smith"]["notionalEarnings"] == round(600 * 0.10 * 10 / 365, 2)

    stream = service.generate_au_superstream_report(
        db, organization.id, _au_template(db, creator, approver, "AU-SUPERSTREAM-P3", "SUPERSTREAM").id, run.id)
    first = stream.rendered_data["formSections"][0]["rows"][0]
    assert first["usi"] == "STA0100AU" and first["fund"] == "AustralianSuper"
    assert stream.rendered_data["totals"]["total_sg_amount"] == 1800.0  # the existing totals are kept
