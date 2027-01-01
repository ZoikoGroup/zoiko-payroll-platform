"""
tests/test_report_templates.py
-------------------------------
End-to-end coverage for the Report Template system (Super Admin authoring +
Organization report generation): lifecycle/maker-checker, the real-column
allow-list enforcement, applicable-template resolution, actual report
generation against real PayslipItem/PayrollRun data, the reconciliation
check, and historical immutability across template versions.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.payroll import service
from app.modules.payroll.schemas import (
    ReportTemplateUpsert, ReportTemplateComponentUpsert, ReportTemplateFieldUpsert, FilingCalendarUpsert,
)


def _make_user(db, email):
    from app.modules.auth.models import User, UserRole
    user = User(
        email=email, hashed_password="x", role=UserRole.PAYROLL_ADMIN,
        first_name="Test", last_name="User",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


# Registration IDs the UK / Canada certificates need (placeholders in the official formats).
UK_IDS = dict(paye_reference="123/AB45678", accounts_office_reference="123PX00012345")
CA_IDS = dict(tax_identifiers={"bn": "123456789", "payroll_account": "RP0001", "rq_id": "1234567890RS0001"})


def _make_company(db, organization_id, country="IN", state=None, **extra):
    from app.modules.payroll.models import CompanyComplianceDetails
    company = CompanyComplianceDetails(
        organization_id=organization_id, name="Acme India Pvt Ltd", tax_no="AAAAA0000A",
        jurisdiction_country=country, jurisdiction_state=state or "", **extra,
    )
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def _make_run_with_payslip(db, organization_id, status="Approved"):
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    employee = PayrollEmployee(organization_id=organization_id, employee_code="E001", name="Asha Rao")
    db.add(employee)
    db.commit()
    db.refresh(employee)

    run = PayrollRun(
        organization_id=organization_id, period_label="Aug 2026",
        period_start=date(2026, 8, 1), period_end=date(2026, 8, 31), pay_date=date(2026, 8, 31),
        status=status, total_gross=100000, total_deductions=20000, total_net=80000,
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee.id, organization_id=organization_id,
        employee_name="Asha Rao", basic_salary=60000, hra=20000, gross_pay=100000,
        pf=7200, esi=750, professional_tax=200, tds=11850, total_deductions=20000, net_pay=80000,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return run, employee, item


def _build_template(db, creator, approver, country="IN", state=None, year="2026-27", version="1.0"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="IN-TDS-SALARY", name="Salary TDS Report", reportType="TDS",
            jurisdictionCountry=country, jurisdictionState=state, reportingYear=year, version=version,
        ), actor_id=creator.id,
    )
    earnings = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="earnings", label="Earnings"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, earnings.id, ReportTemplateFieldUpsert(
            fieldKey="gross_pay", label="Gross Pay", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="gross_pay",
        ), actor_id=creator.id,
    )
    tax = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="tax", label="Tax"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, tax.id, ReportTemplateFieldUpsert(
            fieldKey="tds", label="TDS Deducted", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employer_info.id, ReportTemplateFieldUpsert(
            fieldKey="employer_name", label="Employer Name", fieldType="text",
            dataSourceKind="EMPLOYER_PROFILE", sourceColumn="name",
        ), actor_id=creator.id,
    )
    template = service.set_report_template_approver(db, template.id, actor_id=approver.id)
    assert template.status == "Approved"
    template = service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    template = service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    assert template.status == "Active"
    return template


def test_upsert_report_field_rejects_unknown_column(db, organization):
    creator = _make_user(db, "creator@test.example.com")
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="IN-TDS-SALARY", name="Salary TDS Report", reportType="TDS",
            jurisdictionCountry="IN", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    component = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="earnings", label="Earnings"), actor_id=creator.id,
    )
    with pytest.raises(BadRequestException):
        service.upsert_report_field(
            db, component.id, ReportTemplateFieldUpsert(
                fieldKey="made_up", label="Made Up Field", fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn="employee_secret_bonus_pool",
            ), actor_id=creator.id,
        )


def test_status_transition_requires_distinct_approver(db, organization):
    creator = _make_user(db, "creator2@test.example.com")
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="IN-TDS-SALARY-2", name="Salary TDS Report", reportType="TDS",
            jurisdictionCountry="IN", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    # approved_by_id is None -> cannot go Published.
    with pytest.raises(BadRequestException):
        service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    # Self-approval (same actor) still cannot go Published.
    service.set_report_template_approver(db, template.id, actor_id=creator.id)
    with pytest.raises(BadRequestException):
        service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)


def test_list_available_reports_for_org(db, organization):
    creator = _make_user(db, "creator6@test.example.com")
    approver = _make_user(db, "approver6@test.example.com")
    _make_company(db, organization.id, country="IN")

    # Before any template is Published/Active, nothing is offered.
    assert service.list_available_reports_for_org(db, organization.id, "2026-27") == []

    template = _build_template(db, creator, approver)
    available = service.list_available_reports_for_org(db, organization.id, "2026-27")
    assert available == [{"reportType": "TDS", "name": template.name, "country": "IN"}]

    # A different reporting year sees nothing.
    assert service.list_available_reports_for_org(db, organization.id, "2027-28") == []


def test_generate_report_end_to_end_with_reconciliation(db, organization):
    creator = _make_user(db, "creator3@test.example.com")
    approver = _make_user(db, "approver3@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")

    template = _build_template(db, creator, approver)

    resolved = service.get_applicable_report_template(db, "IN", None, "2026-27", "TDS")
    assert resolved is not None and resolved.id == template.id

    validation = service.validate_report_generation_context(db, organization.id, template, run)
    assert validation["jurisdictionMatch"] and validation["runFinalized"] and validation["periodMatch"] and validation["templatePublished"]

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    assert generated.status == "Generated"
    assert generated.template_version == "1.0"

    employees = generated.rendered_data["employees"]
    assert len(employees) == 1
    assert employees[0]["values"]["gross_pay"] == float(item.gross_pay)
    assert employees[0]["values"]["tds"] == float(item.tds)
    assert generated.rendered_data["employer"]["employer_name"] == "Acme India Pvt Ltd"
    assert generated.reconciliation["status"] == "MATCH"

    # A second generate for the same (org, run, template) supersedes the
    # first rather than erroring or duplicating.
    generated_again = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    assert generated_again.id != generated.id
    refreshed_first = service.get_generated_report(db, organization.id, generated.id)
    assert refreshed_first.status == "Superseded"


def test_generate_report_blocked_for_unfinalized_run(db, organization):
    creator = _make_user(db, "creator4@test.example.com")
    approver = _make_user(db, "approver4@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Draft")
    template = _build_template(db, creator, approver)

    with pytest.raises(BadRequestException):
        service.generate_report_from_template(db, organization.id, template.id, run.id, actor_id=creator.id)


def test_generate_report_uk_p60(db, organization):
    """Phase 2 sanity check: the exact same authoring/generation path works
    for UK (P60) with no backend changes — only the field/component
    catalogs differ per jurisdiction, confirming the design is genuinely
    jurisdiction-agnostic rather than India-specific."""
    creator = _make_user(db, "creator_uk@test.example.com")
    approver = _make_user(db, "approver_uk@test.example.com")
    _make_company(db, organization.id, country="UK")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    item.tds = 0
    item.ni_employee = 950
    db.commit()

    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="UK-P60", name="P60", reportType="P60",
            jurisdictionCountry="UK", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    tax = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="contributions", label="National Insurance"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, tax.id, ReportTemplateFieldUpsert(
            fieldKey="ni_employee", label="National Insurance (Employee)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="ni_employee",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)

    resolved = service.get_applicable_report_template(db, "UK", None, "2026-27", "P60")
    assert resolved is not None and resolved.id == template.id

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    assert generated.rendered_data["employees"][0]["values"]["ni_employee"] == 950.0

    available = service.list_available_reports_for_org(db, organization.id, "2026-27")
    assert available == [{"reportType": "P60", "name": "P60", "country": "UK"}]


# ── UK RTI gap-closure Part 9 (ZP-TAX-UK-2026-27-001 §18, 2026-09-09): ───
# PAYROLL_EMPLOYEE data source + tax-year-exact SUM_YTD ──────────────────

def test_upsert_report_field_accepts_payroll_employee_source(db, organization):
    creator = _make_user(db, "creator_pe1@test.example.com")
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="UK-FPS-TEST", name="FPS", reportType="FPS",
            jurisdictionCountry="UK", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    component = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employee_info", label="Employee Information"),
        actor_id=creator.id,
    )
    field = service.upsert_report_field(
        db, component.id, ReportTemplateFieldUpsert(
            fieldKey="nino", label="National Insurance Number", fieldType="text",
            dataSourceKind="PAYROLL_EMPLOYEE", sourceColumn="nino",
        ), actor_id=creator.id,
    )
    assert field.source_column == "nino"


def test_upsert_report_field_rejects_unknown_payroll_employee_column(db, organization):
    creator = _make_user(db, "creator_pe2@test.example.com")
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="UK-FPS-TEST2", name="FPS", reportType="FPS",
            jurisdictionCountry="UK", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    component = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employee_info", label="Employee Information"),
        actor_id=creator.id,
    )
    with pytest.raises(BadRequestException):
        service.upsert_report_field(
            db, component.id, ReportTemplateFieldUpsert(
                fieldKey="ssn", label="SSN", fieldType="text",
                dataSourceKind="PAYROLL_EMPLOYEE", sourceColumn="ssn",
            ), actor_id=creator.id,
        )


def test_generate_report_resolves_payroll_employee_fields(db, organization):
    creator = _make_user(db, "creator_pe3@test.example.com")
    approver = _make_user(db, "approver_pe3@test.example.com")
    _make_company(db, organization.id, country="UK")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    employee.compliance_fields = {"nino": "QQ123456C"}
    employee.address_line1 = "1 Test Street"
    employee.address_postcode = "SW1A 1AA"
    employee.starter_declaration = "A"
    db.commit()

    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="UK-FPS-PE-TEST", name="FPS", reportType="FPS",
            jurisdictionCountry="UK", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    component = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employee_info", label="Employee Information"),
        actor_id=creator.id,
    )
    for key, label in (("nino", "NINO"), ("address_line1", "Address"), ("address_postcode", "Postcode"), ("starter_declaration", "Starter Declaration")):
        service.upsert_report_field(
            db, component.id, ReportTemplateFieldUpsert(
                fieldKey=key, label=label, fieldType="text",
                dataSourceKind="PAYROLL_EMPLOYEE", sourceColumn=key,
            ), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    values = generated.rendered_data["employees"][0]["values"]
    assert values["nino"] == "QQ123456C"
    assert values["address_line1"] == "1 Test Street"
    assert values["address_postcode"] == "SW1A 1AA"
    assert values["starter_declaration"] == "A"


def test_generate_report_payroll_employee_field_none_when_unset(db, organization):
    creator = _make_user(db, "creator_pe4@test.example.com")
    approver = _make_user(db, "approver_pe4@test.example.com")
    _make_company(db, organization.id, country="UK")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    # compliance_fields defaults to {} — nino deliberately left unset.

    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="UK-FPS-PE-TEST2", name="FPS", reportType="FPS",
            jurisdictionCountry="UK", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    component = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employee_info", label="Employee Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, component.id, ReportTemplateFieldUpsert(
            fieldKey="nino", label="NINO", fieldType="text",
            dataSourceKind="PAYROLL_EMPLOYEE", sourceColumn="nino",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    assert generated.rendered_data["employees"][0]["values"]["nino"] is None


def test_sum_ytd_is_tax_year_exact_for_uk_not_calendar_year(db, organization):
    """Before this fix, SUM_YTD used a blanket "1 January" boundary for
    every jurisdiction — silently wrong for UK, whose real tax year
    starts 6 April. A payment from 5 April (the OLD tax year's very last
    day) must NOT be included in a 10 April run's YTD figure, even
    though both dates share the same calendar year."""
    from app.modules.payroll.models import PayrollRun, PayslipItem

    creator = _make_user(db, "creator_ytd1@test.example.com")
    approver = _make_user(db, "approver_ytd1@test.example.com")
    _make_company(db, organization.id, country="UK")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    run.period_end = date(2026, 4, 10)
    run.pay_date = date(2026, 4, 10)
    item.ni_employee = 100
    db.commit()

    # A prior payslip dated 5 April (the OLD 2025-26 tax year's last day)
    # — must be EXCLUDED from the 2026-27 tax year's YTD sum.
    prior_run = PayrollRun(
        organization_id=organization.id, period_label="Mar 2026",
        period_start=date(2026, 3, 6), period_end=date(2026, 4, 5), pay_date=date(2026, 4, 5),
        status="Approved", total_gross=100000, total_deductions=20000, total_net=80000,
    )
    db.add(prior_run)
    db.commit()
    db.refresh(prior_run)
    prior_item = PayslipItem(
        payroll_run_id=prior_run.id, employee_id=employee.id, organization_id=organization.id,
        employee_name=employee.name, gross_pay=100000, ni_employee=500, total_deductions=20000, net_pay=80000,
    )
    db.add(prior_item)
    db.commit()

    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="UK-FPS-YTD-TEST", name="FPS", reportType="FPS",
            jurisdictionCountry="UK", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    component = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="ytd", label="Year-to-Date"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, component.id, ReportTemplateFieldUpsert(
            fieldKey="ni_ytd", label="NI (YTD)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="ni_employee", aggregation="SUM_YTD",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    # Only this period's own 100 — the 5-April prior-tax-year payment's
    # 500 must be excluded, unlike the old Jan-1 approximation which
    # would have wrongly included it (both fall in calendar year 2026).
    assert generated.rendered_data["employees"][0]["values"]["ni_ytd"] == 100.0


def test_sum_ytd_calendar_year_unchanged_for_non_uk(db, organization):
    """India (and every non-UK jurisdiction) keeps the pre-existing
    calendar-year approximation exactly as before this fix — only UK's
    boundary changed."""
    from app.modules.payroll.models import PayrollRun, PayslipItem

    creator = _make_user(db, "creator_ytd2@test.example.com")
    approver = _make_user(db, "approver_ytd2@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    run.period_end = date(2026, 2, 10)
    db.commit()

    prior_run = PayrollRun(
        organization_id=organization.id, period_label="Jan 2026",
        period_start=date(2026, 1, 1), period_end=date(2026, 1, 31), pay_date=date(2026, 1, 31),
        status="Approved", total_gross=100000, total_deductions=20000, total_net=80000,
    )
    db.add(prior_run)
    db.commit()
    db.refresh(prior_run)
    prior_item = PayslipItem(
        payroll_run_id=prior_run.id, employee_id=employee.id, organization_id=organization.id,
        employee_name=employee.name, gross_pay=100000, tds=1000, total_deductions=20000, net_pay=80000,
    )
    db.add(prior_item)
    db.commit()

    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="IN-TDS-YTD-TEST", name="Salary TDS Report", reportType="TDS",
            jurisdictionCountry="IN", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    component = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="ytd", label="Year-to-Date"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, component.id, ReportTemplateFieldUpsert(
            fieldKey="tds_ytd", label="TDS (YTD)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds", aggregation="SUM_YTD",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    # January's TDS IS included — same calendar year (2026), matching the
    # unchanged pre-existing behavior for non-UK jurisdictions.
    assert generated.rendered_data["employees"][0]["values"]["tds_ytd"] == 1000.0 + float(item.tds)


def test_historical_immutability_across_template_versions(db, organization):
    creator = _make_user(db, "creator5@test.example.com")
    approver = _make_user(db, "approver5@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")

    template_v1 = _build_template(db, creator, approver)
    generated = service.generate_report_from_template(
        db, organization.id, template_v1.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    assert generated.template_version == "1.0"

    # Publish a new version — must not retroactively change the already
    # generated report, and activating it requires superseding v1.0 first
    # (the one-Active-per-jurisdiction/year/report-type overlap guard).
    template_v2 = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="IN-TDS-SALARY", name="Salary TDS Report", reportType="TDS",
            jurisdictionCountry="IN", reportingYear="2026-27", version="1.1",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template_v2.id, actor_id=approver.id)
    service.set_report_template_status(db, template_v2.id, "Published", actor_id=creator.id)
    with pytest.raises(BadRequestException):
        service.set_report_template_status(db, template_v2.id, "Active", actor_id=creator.id)

    service.set_report_template_status(db, template_v1.id, "Superseded", actor_id=creator.id)
    template_v2 = service.set_report_template_status(db, template_v2.id, "Active", actor_id=creator.id)
    assert template_v2.status == "Active"

    resolved = service.get_applicable_report_template(db, "IN", None, "2026-27", "TDS")
    assert resolved.id == template_v2.id  # org would now generate against v1.1 going forward

    unchanged = service.get_generated_report(db, organization.id, generated.id)
    assert unchanged.template_version == "1.0"  # historical report still pinned to what it actually used


# ── Phase 3: document_scope + certificate rendering ──────────────────────

def _build_per_employee_template(db, creator, approver, template_key="IN-FORM-130-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=template_key, name="Salary TDS Certificate (Form 130)", reportType="FORM_130",
            jurisdictionCountry="IN", reportingYear="2026-27", documentScope="PER_EMPLOYEE",
        ), actor_id=creator.id,
    )
    tax = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="tax", label="Tax"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, tax.id, ReportTemplateFieldUpsert(
            fieldKey="tds", label="Tax Deducted at Source", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employer_info.id, ReportTemplateFieldUpsert(
            fieldKey="employer_name", label="Employer Name", fieldType="text",
            dataSourceKind="EMPLOYER_PROFILE", sourceColumn="name",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    return service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)


def test_certificate_pdf_renders_for_per_employee_template(db, organization):
    creator = _make_user(db, "creator7@test.example.com")
    approver = _make_user(db, "approver7@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    template = _build_per_employee_template(db, creator, approver)

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    assert generated.rendered_data["employees"][0]["values"]["tds"] == float(item.tds)

    pdf_bytes = service.generate_report_certificate_pdf_bytes(db, organization.id, generated.id, employee.id)
    assert isinstance(pdf_bytes, (bytes, bytearray))
    assert pdf_bytes[:4] == b"%PDF"
    assert len(pdf_bytes) > 1000

    with pytest.raises(NotFoundException):
        service.generate_report_certificate_pdf_bytes(db, organization.id, generated.id, employee.id + 999)


def test_certificate_pdf_rejects_aggregate_template(db, organization):
    creator = _make_user(db, "creator8@test.example.com")
    approver = _make_user(db, "approver8@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    # _build_template() (existing helper) creates an AGGREGATE (default) template.
    template = _build_template(db, creator, approver)
    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    with pytest.raises(BadRequestException):
        service.generate_report_certificate_pdf_bytes(db, organization.id, generated.id, employee.id)


# ── Phase 3: statutory filing calendar ────────────────────────────────────

def _draft_template(db, report_type="FORM_138", country="IN", year="2026-27", key=None):
    """A Draft template for a report type: its due dates then stay Draft until it is
    Active (a date with no template at all is live at once, 2026-12-23)."""
    return service.upsert_report_template(db, ReportTemplateUpsert(
        templateKey=key or f"{country}-{report_type}-CAL-TEST", name=f"{report_type} calendar test",
        reportType=report_type, jurisdictionCountry=country, reportingYear=year))


def test_filing_calendar_seed_idempotent_and_overlap_guarded(db, organization):
    admin = _make_user(db, "filingadmin@test.example.com")
    _draft_template(db)

    entry = service.upsert_filing_calendar_entry(
        db, FilingCalendarUpsert(
            jurisdictionCountry="IN", reportType="FORM_138", reportingYear="2026-27",
            periodKey="Q1", periodLabel="April-June", dueDate=date(2026, 7, 31),
        ), actor_id=admin.id,
    )
    assert entry.status == "Draft"

    # Re-upserting with no id, same natural key, updates the existing Draft
    # row instead of creating a duplicate (this is what makes the seed
    # script idempotent).
    entry_again = service.upsert_filing_calendar_entry(
        db, FilingCalendarUpsert(
            jurisdictionCountry="IN", reportType="FORM_138", reportingYear="2026-27",
            periodKey="Q1", periodLabel="April-June", dueDate=date(2026, 7, 31),
        ), actor_id=admin.id,
    )
    assert entry_again.id == entry.id
    all_entries = service.list_filing_calendar(db, country="IN", report_type="FORM_138", reporting_year="2026-27")
    assert len(all_entries) == 1

    activated = service.set_filing_calendar_status(db, entry.id, "Active", actor_id=admin.id)
    assert activated.status == "Active"

    # A second Active entry for the SAME period is blocked (overlap guard) —
    # must supersede the first one first.
    entry2 = service.upsert_filing_calendar_entry(
        db, FilingCalendarUpsert(
            id=None, jurisdictionCountry="IN", reportType="FORM_138", reportingYear="2026-27",
            periodKey="Q1", periodLabel="April-June (corrected)", dueDate=date(2026, 8, 15),
        ), actor_id=admin.id,
    )
    # entry2 falls back to natural-key lookup too, but `entry` is no longer
    # Draft (it's Active) so this creates a genuinely NEW row via the
    # previous_version_id chain instead of illegally editing the Active one.
    assert entry2.id != entry.id
    assert entry2.previous_version_id == entry.id
    with pytest.raises(BadRequestException):
        service.set_filing_calendar_status(db, entry2.id, "Active", actor_id=admin.id)

    service.set_filing_calendar_status(db, entry.id, "Superseded", actor_id=admin.id)
    entry2 = service.set_filing_calendar_status(db, entry2.id, "Active", actor_id=admin.id)
    assert entry2.status == "Active"


def test_get_upcoming_filing_dates_for_org(db, organization):
    admin = _make_user(db, "filingadmin2@test.example.com")
    _make_company(db, organization.id, country="IN")
    _draft_template(db)

    past = service.upsert_filing_calendar_entry(
        db, FilingCalendarUpsert(
            jurisdictionCountry="IN", reportType="FORM_138", reportingYear="2025-26",
            periodKey="Q4", periodLabel="January-March", dueDate=date(2020, 5, 31),
        ), actor_id=admin.id,
    )
    service.set_filing_calendar_status(db, past.id, "Active", actor_id=admin.id)

    future = service.upsert_filing_calendar_entry(
        db, FilingCalendarUpsert(
            jurisdictionCountry="IN", reportType="FORM_138", reportingYear="2026-27",
            periodKey="Q1", periodLabel="April-June", dueDate=date(2099, 7, 31),
        ), actor_id=admin.id,
    )
    service.set_filing_calendar_status(db, future.id, "Active", actor_id=admin.id)

    upcoming = service.get_upcoming_filing_dates_for_org(db, organization.id)
    upcoming_ids = [e.id for e in upcoming]
    assert future.id in upcoming_ids
    assert past.id not in upcoming_ids  # already due — not "upcoming"


# ── Phase 3: honest test vectors from the statutory packs ─────────────────
# These assert the REPORT faithfully echoes real PayslipItem figures set up
# to match the documents' own printed examples — they test this module's
# reporting code, not the calculation engine (a separate, existing test
# surface this deliberately does not touch).

def test_india_esi_test_vector_echoed_in_report(db, organization):
    """India pack §10 ESI test vector: contribution wages 20,000 -> employee
    150, employer 650. Sets those exact figures on a PayslipItem (as if the
    engine had already computed them) and confirms the report shows them
    unchanged."""
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    creator = _make_user(db, "creator9@test.example.com")
    approver = _make_user(db, "approver9@test.example.com")
    _make_company(db, organization.id, country="IN")

    employee = PayrollEmployee(organization_id=organization.id, employee_code="E002", name="Ravi Kumar")
    db.add(employee); db.commit(); db.refresh(employee)
    run = PayrollRun(
        organization_id=organization.id, period_label="Aug 2026",
        period_start=date(2026, 8, 1), period_end=date(2026, 8, 31), pay_date=date(2026, 8, 31),
        status="Approved", total_gross=20000, total_deductions=800, total_net=19200,
    )
    db.add(run); db.commit(); db.refresh(run)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee.id, organization_id=organization.id,
        employee_name="Ravi Kumar", gross_pay=20000, esi=150, employer_esi=650,
        total_deductions=800, net_pay=19200,
    )
    db.add(item); db.commit(); db.refresh(item)

    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="IN-ESI-VECTOR-TEST", name="ESI Statement", reportType="FORM_138",
            jurisdictionCountry="IN", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    component = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="contributions", label="ESI"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, component.id, ReportTemplateFieldUpsert(
            fieldKey="esi", label="ESI (Employee)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="esi",
        ), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, component.id, ReportTemplateFieldUpsert(
            fieldKey="employer_esi", label="ESI (Employer)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="employer_esi",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    values = generated.rendered_data["employees"][0]["values"]
    assert values["esi"] == 150.0
    assert values["employer_esi"] == 650.0


def test_uk_nic_category_a_test_vector_echoed_in_report(db, organization):
    """UK pack §22's reference NIC vector: Category A, weekly earnings
    £1,000 -> employee NIC £58.66, employer NIC £135.60."""
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    creator = _make_user(db, "creator10@test.example.com")
    approver = _make_user(db, "approver10@test.example.com")
    _make_company(db, organization.id, country="UK")

    employee = PayrollEmployee(organization_id=organization.id, employee_code="E003", name="Alex Doe")
    db.add(employee); db.commit(); db.refresh(employee)
    run = PayrollRun(
        organization_id=organization.id, period_label="Week 1 Aug 2026",
        period_start=date(2026, 8, 1), period_end=date(2026, 8, 7), pay_date=date(2026, 8, 7),
        status="Approved", total_gross=1000, total_deductions=58.66, total_net=941.34,
    )
    db.add(run); db.commit(); db.refresh(run)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee.id, organization_id=organization.id,
        employee_name="Alex Doe", gross_pay=1000, ni_employee=58.66, employer_ni=135.60,
        total_deductions=58.66, net_pay=941.34,
    )
    db.add(item); db.commit(); db.refresh(item)

    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="UK-NIC-VECTOR-TEST", name="NI Statement", reportType="EPS_FPS",
            jurisdictionCountry="UK", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    component = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="contributions", label="National Insurance"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, component.id, ReportTemplateFieldUpsert(
            fieldKey="ni_employee", label="NI (Employee)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="ni_employee",
        ), actor_id=creator.id,
    )
    employer_contributions = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_contributions", label="Employer Contributions"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employer_contributions.id, ReportTemplateFieldUpsert(
            fieldKey="employer_ni", label="NI (Employer)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="employer_ni",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    values = generated.rendered_data["employees"][0]["values"]
    assert values["ni_employee"] == 58.66
    assert values["employer_ni"] == 135.6


# ── UK RTI gap-closure Part 9 (ZP-TAX-UK-2026-27-001 §18, 2026-09-09): ───
# P45/P60 (per-employee, no run) + EPS (per-period, employer-only) ───────

def _build_uk_p60_template(db, creator, approver, key="UK-P60-GEN-TEST", report_type="P60", country="UK", extra=()):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name=report_type, reportType=report_type,
            jurisdictionCountry=country, reportingYear="2026-27",
            documentScope="PER_EMPLOYEE",
        ), actor_id=creator.id,
    )
    employee_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employee_info", label="Employee Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employee_info.id, ReportTemplateFieldUpsert(
            fieldKey="nino", label="NINO", fieldType="text",
            dataSourceKind="PAYROLL_EMPLOYEE", sourceColumn="nino",
        ), actor_id=creator.id,
    )
    ytd = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="ytd", label="Year-to-Date"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, ytd.id, ReportTemplateFieldUpsert(
            fieldKey="ni_ytd", label="NI (YTD)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="ni_employee", aggregation="SUM_YTD",
        ), actor_id=creator.id,
    )
    for field_key, field_type, kind, column in extra:
        service.upsert_report_field(
            db, ytd.id, ReportTemplateFieldUpsert(fieldKey=field_key, label=field_key, fieldType=field_type,
                                                  dataSourceKind=kind, sourceColumn=column), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_generate_uk_employee_report_p60_resolves_employee_and_ytd_fields(db, organization):
    creator = _make_user(db, "creator_p60a@test.example.com")
    approver = _make_user(db, "approver_p60a@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS)
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    run.period_end = date(2027, 3, 20)
    item.ni_employee = 200
    employee.compliance_fields = {"nino": "QQ654321C"}
    db.commit()

    template = _build_uk_p60_template(db, creator, approver)
    generated = service.generate_uk_employee_report(
        db, organization.id, template.id, employee.id, date(2027, 4, 5), actor_id=creator.id,
    )
    assert generated.payroll_run_id is None
    assert generated.employee_id == employee.id
    # Saved per tax year, so the 2027-28 P60 never supersedes this one.
    assert generated.scope_key == f"EMPLOYEE:{employee.id}:2026-27" and generated.reporting_year == "2026-27"
    values = generated.rendered_data["employees"][0]["values"]
    assert values["nino"] == "Q****321C"                       # masked on screens / downloads (D3)
    assert values["ni_ytd"] == 200.0
    assert generated.rendered_data["employerReferences"]["paye_reference"] == "123/AB45678"
    # Nothing is missing but the NI letter (none saved: payroll used category A, Bug 31 2027-01-01).
    assert [w["code"] for w in generated.rendered_data["validation"]] == ["NI_LETTER_NOT_SET"]


def test_generate_uk_employee_report_certificate_pdf_renders(db, organization):
    """Confirms P60's "employees": [...] shape is genuinely compatible
    with the EXISTING generate_report_certificate_pdf_bytes renderer —
    no new PDF-rendering code needed for P45/P60."""
    creator = _make_user(db, "creator_p60cert@test.example.com")
    approver = _make_user(db, "approver_p60cert@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS)
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    template = _build_uk_p60_template(db, creator, approver, key="UK-P60-CERT")
    generated = service.generate_uk_employee_report(db, organization.id, template.id, employee.id, date(2027, 4, 5))

    pdf_bytes = service.generate_report_certificate_pdf_bytes(db, organization.id, generated.id, employee.id)
    assert pdf_bytes.startswith(b"%PDF")


def test_generate_uk_employee_report_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_p60b@test.example.com")
    approver = _make_user(db, "approver_p60b@test.example.com")
    _make_company(db, organization.id, country="UK")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    template = _build_template(db, creator, approver, country="UK", version="9.0")  # TDS, not P45/P60
    with pytest.raises(BadRequestException):
        service.generate_uk_employee_report(db, organization.id, template.id, employee.id, date(2026, 4, 5))


def test_generate_uk_employee_report_rejects_jurisdiction_mismatch(db, organization):
    creator = _make_user(db, "creator_p60c@test.example.com")
    approver = _make_user(db, "approver_p60c@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    # Employee has no explicit country_code -> resolves to the org's IN default.
    template = _build_uk_p60_template(db, creator, approver, key="UK-P60-MISMATCH")
    with pytest.raises(BadRequestException):
        service.generate_uk_employee_report(db, organization.id, template.id, employee.id, date(2026, 4, 5))


def test_generate_uk_employee_report_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_p60d@test.example.com")
    approver = _make_user(db, "approver_p60d@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS)
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    template = _build_uk_p60_template(db, creator, approver, key="UK-P60-SUPERSEDE")

    first = service.generate_uk_employee_report(db, organization.id, template.id, employee.id, date(2027, 4, 5))
    second = service.generate_uk_employee_report(db, organization.id, template.id, employee.id, date(2027, 4, 5))
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


def _build_uk_eps_template(db, creator, approver, key="UK-EPS-GEN-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="EPS", reportType="EPS",
            jurisdictionCountry="UK", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employer_info.id, ReportTemplateFieldUpsert(
            fieldKey="employer_name", label="Employer Name", fieldType="text",
            dataSourceKind="EMPLOYER_PROFILE", sourceColumn="name",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_generate_uk_eps_is_org_level_with_no_run_or_employee(db, organization):
    from app.modules.payroll.models import OrganizationYtdAccumulator

    creator = _make_user(db, "creator_eps1@test.example.com")
    approver = _make_user(db, "approver_eps1@test.example.com")
    _make_company(db, organization.id, country="UK")
    db.add(OrganizationYtdAccumulator(
        organization_id=organization.id, tax_year="UK-TY-2026-27", tax_component="uk_employer_ni_total",
        ytd_taxable_wages=8000,
    ))
    db.commit()

    template = _build_uk_eps_template(db, creator, approver)
    generated = service.generate_uk_eps(
        db, organization.id, template.id, "2026-27", "M06",
        employer_has_claimed_allowance=True, as_of=date(2026, 9, 1), actor_id=creator.id,
    )
    assert generated.payroll_run_id is None
    assert generated.employee_id is None
    assert generated.scope_key == "PERIOD:2026-27:M06"
    assert generated.rendered_data["employer"]["employer_name"]
    declaration = generated.rendered_data["declaration"]
    assert declaration["employerHasClaimedAllowance"] is True
    assert declaration["cumulativeEmployerNi"] == 8000.0


def test_generate_uk_eps_no_employees_paid_flag(db, organization):
    creator = _make_user(db, "creator_eps2@test.example.com")
    approver = _make_user(db, "approver_eps2@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_eps_template(db, creator, approver, key="UK-EPS-NOEMP")
    generated = service.generate_uk_eps(
        db, organization.id, template.id, "2026-27", "M07",
        no_employees_paid=True, as_of=date(2026, 10, 1), actor_id=creator.id,
    )
    assert generated.rendered_data["declaration"]["noEmployeesPaidThisPeriod"] is True
    assert generated.rendered_data["declaration"]["cumulativeEmployerNi"] == 0.0


def test_generate_uk_eps_regenerating_same_period_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_eps3@test.example.com")
    approver = _make_user(db, "approver_eps3@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_eps_template(db, creator, approver, key="UK-EPS-SUPERSEDE")
    first = service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M08", actor_id=creator.id)
    second = service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M08", actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


def test_generate_uk_eps_includes_recovered_statutory_pay_when_declared(db, organization):
    creator = _make_user(db, "creator_eps5@test.example.com")
    approver = _make_user(db, "approver_eps5@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_eps_template(db, creator, approver, key="UK-EPS-RECOVERY")
    from decimal import Decimal as D
    generated = service.generate_uk_eps(
        db, organization.id, template.id, "2026-27", "M16",
        total_statutory_pay_recovered=D("450.75"), as_of=date(2026, 11, 1), actor_id=creator.id,
    )
    assert generated.rendered_data["declaration"]["totalStatutoryPayRecovered"] == 450.75


def test_generate_uk_eps_omits_recovery_field_when_not_declared(db, organization):
    creator = _make_user(db, "creator_eps6@test.example.com")
    approver = _make_user(db, "approver_eps6@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_eps_template(db, creator, approver, key="UK-EPS-NORECOVERY")
    generated = service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M17", actor_id=creator.id)
    assert "totalStatutoryPayRecovered" not in generated.rendered_data["declaration"]


def test_generate_uk_eps_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_eps4@test.example.com")
    approver = _make_user(db, "approver_eps4@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_p60_template(db, creator, approver, key="UK-EPS-WRONGTYPE")
    with pytest.raises(BadRequestException):
        service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M09")


# ── RTI XML rendering + RtiSubmission tracking (Part 9, 2026-09-09) ──────

def test_generate_rti_xml_bytes_fps_shape(db, organization):
    creator = _make_user(db, "creator_xml1@test.example.com")
    approver = _make_user(db, "approver_xml1@test.example.com")
    _make_company(db, organization.id, country="UK")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    item.ni_employee = 58.66
    employee.compliance_fields = {"nino": "QQ111222C"}
    db.commit()

    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="UK-FPS-XML-TEST", name="FPS", reportType="FPS",
            jurisdictionCountry="UK", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    employee_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employee_info", label="Employee Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employee_info.id, ReportTemplateFieldUpsert(
            fieldKey="nino", label="NINO", fieldType="text",
            dataSourceKind="PAYROLL_EMPLOYEE", sourceColumn="nino",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    xml_bytes = service.generate_rti_xml_bytes(db, organization.id, generated.id)
    xml_text = xml_bytes.decode("utf-8")
    assert "<FullPaymentSubmission>" in xml_text
    assert "<NINO>QQ111222C</NINO>" in xml_text
    assert "<TaxYear>2026-27</TaxYear>" in xml_text


def test_generate_rti_xml_bytes_eps_shape(db, organization):
    creator = _make_user(db, "creator_xml2@test.example.com")
    approver = _make_user(db, "approver_xml2@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_eps_template(db, creator, approver, key="UK-EPS-XML-TEST")
    generated = service.generate_uk_eps(
        db, organization.id, template.id, "2026-27", "M10", no_employees_paid=True, actor_id=creator.id,
    )
    xml_bytes = service.generate_rti_xml_bytes(db, organization.id, generated.id)
    xml_text = xml_bytes.decode("utf-8")
    assert "<EmployerPaymentSummary>" in xml_text
    assert "<NoEmployeesPaidThisPeriod>True</NoEmployeesPaidThisPeriod>" in xml_text


def test_generate_rti_xml_bytes_rejects_unsupported_report_type(db, organization):
    creator = _make_user(db, "creator_xml3@test.example.com")
    approver = _make_user(db, "approver_xml3@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    template = _build_template(db, creator, approver, country="IN", version="8.0")  # TDS
    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    with pytest.raises(BadRequestException):
        service.generate_rti_xml_bytes(db, organization.id, generated.id)


def test_rti_submission_lifecycle_draft_to_ready_to_submitted_to_acknowledged(db, organization):
    creator = _make_user(db, "creator_rti1@test.example.com")
    approver = _make_user(db, "approver_rti1@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_eps_template(db, creator, approver, key="UK-EPS-RTI1")
    generated = service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M11", actor_id=creator.id)

    submission = service.create_rti_submission(db, organization.id, generated.id, created_by_id=creator.id)
    assert submission.status == "DRAFT"
    assert submission.submission_type == "EPS"

    submission = service.set_rti_submission_status(db, organization.id, submission.id, "READY")
    assert submission.status == "READY"

    submission = service.set_rti_submission_status(db, organization.id, submission.id, "SUBMITTED", hmrc_correlation_id="CORR-123")
    assert submission.status == "SUBMITTED"
    assert submission.hmrc_correlation_id == "CORR-123"
    assert submission.submitted_at is not None

    submission = service.set_rti_submission_status(db, organization.id, submission.id, "ACKNOWLEDGED")
    assert submission.status == "ACKNOWLEDGED"
    assert submission.acknowledged_at is not None


def test_rti_submission_rejects_invalid_transition(db, organization):
    creator = _make_user(db, "creator_rti2@test.example.com")
    approver = _make_user(db, "approver_rti2@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_eps_template(db, creator, approver, key="UK-EPS-RTI2")
    generated = service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M12", actor_id=creator.id)
    submission = service.create_rti_submission(db, organization.id, generated.id)
    with pytest.raises(BadRequestException):
        service.set_rti_submission_status(db, organization.id, submission.id, "ACKNOWLEDGED")


def test_rti_submission_rejected_can_return_to_ready(db, organization):
    creator = _make_user(db, "creator_rti3@test.example.com")
    approver = _make_user(db, "approver_rti3@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_eps_template(db, creator, approver, key="UK-EPS-RTI3")
    generated = service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M13", actor_id=creator.id)
    submission = service.create_rti_submission(db, organization.id, generated.id)
    service.set_rti_submission_status(db, organization.id, submission.id, "READY")
    service.set_rti_submission_status(db, organization.id, submission.id, "SUBMITTED")
    submission = service.set_rti_submission_status(db, organization.id, submission.id, "REJECTED", rejection_reason="Invalid PAYE reference")
    assert submission.status == "REJECTED"
    assert submission.rejection_reason == "Invalid PAYE reference"
    submission = service.set_rti_submission_status(db, organization.id, submission.id, "READY")
    assert submission.status == "READY"


def test_rti_submission_rejects_non_rti_report_type(db, organization):
    creator = _make_user(db, "creator_rti4@test.example.com")
    approver = _make_user(db, "approver_rti4@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    template = _build_template(db, creator, approver, country="IN", version="7.0")  # TDS
    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    with pytest.raises(BadRequestException):
        service.create_rti_submission(db, organization.id, generated.id)


def test_list_rti_submissions_filters_by_status(db, organization):
    creator = _make_user(db, "creator_rti5@test.example.com")
    approver = _make_user(db, "approver_rti5@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _build_uk_eps_template(db, creator, approver, key="UK-EPS-RTI5")
    g1 = service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M14", actor_id=creator.id)
    g2 = service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M15", actor_id=creator.id)
    s1 = service.create_rti_submission(db, organization.id, g1.id)
    s2 = service.create_rti_submission(db, organization.id, g2.id)
    service.set_rti_submission_status(db, organization.id, s2.id, "READY")

    drafts = service.list_rti_submissions(db, organization.id, status="DRAFT")
    assert [s.id for s in drafts] == [s1.id]
    ready = service.list_rti_submissions(db, organization.id, status="READY")
    assert [s.id for s in ready] == [s2.id]


# ── India Form 130/138 (ZP-TAX-IN-2026-27-001 §6.2/§6.3, gap-closure ────
# Phase E, 2026-09-10): Form 130 reuses the widened generate_uk_employee_
# report (its own logic was never actually UK-specific); Form 138 is
# genuinely new (cross-run quarterly TDS aggregation).

def _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-GEN-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="Form 130", reportType="FORM_130",
            jurisdictionCountry="IN", reportingYear="2026-27",
            documentScope="PER_EMPLOYEE",
        ), actor_id=creator.id,
    )
    tax = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="tax", label="Tax"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, tax.id, ReportTemplateFieldUpsert(
            fieldKey="tds", label="TDS", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds",
        ), actor_id=creator.id,
    )
    ytd = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="ytd", label="Year-to-Date"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, ytd.id, ReportTemplateFieldUpsert(
            fieldKey="tds_ytd", label="TDS (Year-to-Date)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds", aggregation="SUM_YTD",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_generate_india_form_130_via_widened_uk_employee_report(db, organization):
    creator = _make_user(db, "creator_f130a@test.example.com")
    approver = _make_user(db, "approver_f130a@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    run.period_end = date(2026, 6, 15)
    run.pay_date = date(2026, 6, 15)
    item.tds = 1200
    item.pan = "ABCDE1234F"
    db.commit()

    template = _build_india_form_130_template(db, creator, approver)
    # The old as-of-date route still works: 31 March 2027 means tax year 2026-27.
    generated = service.generate_uk_employee_report(
        db, organization.id, template.id, employee.id, date(2027, 3, 31), actor_id=creator.id,
    )
    assert generated.report_type == "FORM_130"
    assert generated.payroll_run_id is None
    # Stored per tax year, so next year's certificate never supersedes this one.
    assert generated.scope_key == f"EMPLOYEE:{employee.id}:2026-27"
    assert generated.reporting_year == "2026-27"
    values = generated.rendered_data["employees"][0]["values"]
    assert values["tds_ytd"] == 1200.0
    assert values["tds"] == 1200.0


def test_india_report_ytd_uses_april_fy_not_calendar_year(db, organization):
    # The bug this proves fixed: a payslip from April-December (the FIRST
    # half of India's real FY) must count toward a Jan-March as_of date's
    # YTD total — a naive "Jan 1 of as_of's year" boundary would silently
    # EXCLUDE it (Jan 1 2027 > June 2026), understating TDS on the
    # certificate exactly like ZP-TAX-UK-2026-27-001's own §18 P60 bug did
    # for UK before that fix.
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    creator = _make_user(db, "creator_f130b@test.example.com")
    approver = _make_user(db, "approver_f130b@test.example.com")
    _make_company(db, organization.id, country="IN")

    employee = PayrollEmployee(organization_id=organization.id, employee_code="E130", name="Priya Nair")
    db.add(employee)
    db.commit()
    db.refresh(employee)

    def _make_item(period_end, tds):
        run = PayrollRun(
            organization_id=organization.id, period_label=str(period_end), period_start=period_end, period_end=period_end,
            pay_date=period_end, status="Approved",
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        item = PayslipItem(
            payroll_run_id=run.id, employee_id=employee.id, organization_id=organization.id,
            employee_name=employee.name, gross_pay=50000, tds=tds, total_deductions=0, net_pay=50000,
            pan="ABCDE1234F",
        )
        db.add(item)
        db.commit()

    _make_item(date(2025, 12, 15), Decimal("999"))  # previous FY — must NOT count
    _make_item(date(2026, 6, 15), Decimal("500"))    # this FY, April-December half — MUST count

    template = _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-FY")
    generated = service.generate_uk_employee_report(
        db, organization.id, template.id, employee.id, date(2027, 3, 31), actor_id=creator.id,
    )
    values = generated.rendered_data["employees"][0]["values"]
    assert values["tds_ytd"] == 500.0


def _build_india_form_138_template(db, creator, approver, key="IN-FORM-138-GEN-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="Form 138", reportType="FORM_138",
            jurisdictionCountry="IN", reportingYear="2026-27",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employer_info.id, ReportTemplateFieldUpsert(
            fieldKey="employer_name", label="Employer Name", fieldType="text",
            dataSourceKind="EMPLOYER_PROFILE", sourceColumn="name",
        ), actor_id=creator.id,
    )
    tax = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="tax", label="Tax"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, tax.id, ReportTemplateFieldUpsert(
            fieldKey="total_tds", label="Total TDS Deducted", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds", aggregation="SUM_RUN",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _make_india_quarter_run(db, organization_id, employee_id, period_end, tds, status="Approved"):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(
        organization_id=organization_id, period_label=str(period_end),
        period_start=period_end.replace(day=1), period_end=period_end, pay_date=period_end,
        status=status,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
        employee_name="Quarter Employee", country_code="IN",
        gross_pay=50000, tds=tds, total_deductions=0, net_pay=50000,
    )
    db.add(item)
    db.commit()
    return run, item


def test_india_quarter_date_range_boundaries():
    assert service._india_quarter_date_range("2026-27", "Q1") == (date(2026, 4, 1), date(2026, 6, 30))
    assert service._india_quarter_date_range("2026-27", "Q2") == (date(2026, 7, 1), date(2026, 9, 30))
    assert service._india_quarter_date_range("2026-27", "Q3") == (date(2026, 10, 1), date(2026, 12, 31))
    # Q4 (Jan-Mar) falls in the SECOND calendar year of the FY string.
    assert service._india_quarter_date_range("2026-27", "Q4") == (date(2027, 1, 1), date(2027, 3, 31))


def test_india_quarter_date_range_rejects_unknown_period_or_year():
    with pytest.raises(BadRequestException):
        service._india_quarter_date_range("2026-27", "Q5")
    with pytest.raises(BadRequestException):
        service._india_quarter_date_range("not-a-year", "Q1")


def test_generate_india_form_138_sums_tds_across_quarter_runs(db, organization):
    creator = _make_user(db, "creator_f138a@test.example.com")
    approver = _make_user(db, "approver_f138a@test.example.com")
    _make_company(db, organization.id, country="IN")
    from app.modules.payroll.models import PayrollEmployee

    employee = PayrollEmployee(organization_id=organization.id, employee_code="E138", name="Quarter Employee")
    db.add(employee)
    db.commit()
    db.refresh(employee)

    # Q1 = April-June 2026 — three monthly runs, all inside the quarter.
    _make_india_quarter_run(db, organization.id, employee.id, date(2026, 4, 30), Decimal("1000"))
    _make_india_quarter_run(db, organization.id, employee.id, date(2026, 5, 31), Decimal("1500"))
    _make_india_quarter_run(db, organization.id, employee.id, date(2026, 6, 30), Decimal("2000"))
    # Outside the quarter (Q2) — must NOT be summed in.
    _make_india_quarter_run(db, organization.id, employee.id, date(2026, 7, 31), Decimal("9999"))
    # Inside the quarter but still Draft — must NOT be summed in (only
    # finalized runs count toward a real filed statutory statement).
    _make_india_quarter_run(db, organization.id, employee.id, date(2026, 6, 15), Decimal("8888"), status="Draft")

    template = _build_india_form_138_template(db, creator, approver)
    generated = service.generate_india_form_138(
        db, organization.id, template.id, "2026-27", "Q1", actor_id=creator.id,
    )
    assert generated.report_type == "FORM_138"
    assert generated.payroll_run_id is None
    assert generated.scope_key == "PERIOD:2026-27:Q1"
    assert generated.reporting_period == "Q1"
    assert generated.rendered_data["employer"]["total_tds"] == 4500.0  # 1000+1500+2000, not 9999/8888
    assert generated.rendered_data["employeeCount"] == 1


def test_generate_india_form_138_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_f138b@test.example.com")
    approver = _make_user(db, "approver_f138b@test.example.com")
    _make_company(db, organization.id, country="IN")
    template = _build_template(db, creator, approver, country="IN", version="8.0")  # TDS, not FORM_138
    with pytest.raises(BadRequestException):
        service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q1")


def test_generate_india_form_138_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_f138c@test.example.com")
    approver = _make_user(db, "approver_f138c@test.example.com")
    _make_company(db, organization.id, country="IN")
    template = _build_india_form_138_template(db, creator, approver, key="IN-FORM-138-SUPERSEDE")

    first = service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q1")
    second = service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q1")
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── RTI & Forms summary widened to include India (gap-closure follow-up, ─
# 2026-09-10) — get_rti_forms_summary previously only ever returned UK
# FPS/EPS/P45/P60 rows.

def test_rti_forms_summary_includes_india_forms(db, organization):
    creator = _make_user(db, "creator_summary1@test.example.com")
    approver = _make_user(db, "approver_summary1@test.example.com")
    _make_company(db, organization.id, country="IN")
    template = _build_india_form_138_template(db, creator, approver, key="IN-FORM-138-SUMMARY")
    service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q1")

    rows = service.get_rti_forms_summary(db, organization.id)
    assert len(rows) == 1
    assert rows[0]["reportType"] == "FORM_138"
    assert rows[0]["submissions"] == []  # RTI submission tracking is UK-only


def test_rti_forms_summary_includes_ca_forms(db, organization):
    creator = _make_user(db, "creator_summary3@test.example.com")
    approver = _make_user(db, "approver_summary3@test.example.com")
    _make_company(db, organization.id, country="CA")
    template = _build_ca_pd7a_template(db, creator, approver, key="CA-PD7A-SUMMARY")
    service.generate_ca_pd7a(db, organization.id, template.id, date(2026, 1, 1), date(2026, 1, 31))

    rows = service.get_rti_forms_summary(db, organization.id)
    assert len(rows) == 1
    assert rows[0]["reportType"] == "PD7A"
    assert rows[0]["submissions"] == []  # RTI submission tracking is UK-only


def test_rti_forms_summary_excludes_unrelated_report_types(db, organization):
    creator = _make_user(db, "creator_summary2@test.example.com")
    approver = _make_user(db, "approver_summary2@test.example.com")
    _make_company(db, organization.id, country="IN")
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    template = _build_template(db, creator, approver, country="IN", version="11.0")  # plain "TDS", not a tracked type
    service.generate_report_from_template(db, organization.id, template.id, run.id, actor_id=creator.id)

    rows = service.get_rti_forms_summary(db, organization.id)
    assert rows == []


# ── India Form 123 (employer perquisite statement) ──────────────────────

def _build_india_form_123_template(db, creator, approver, key="IN-FORM-123-GEN-TEST", report_type="FORM_123",
                                   country="IN", year="2026-27"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name=report_type, reportType=report_type,
            jurisdictionCountry=country, reportingYear=year,
            documentScope="PER_EMPLOYEE",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employer_info.id, ReportTemplateFieldUpsert(
            fieldKey="employer_name", label="Employer Name", fieldType="text",
            dataSourceKind="EMPLOYER_PROFILE", sourceColumn="name",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_generate_india_form_123_sources_from_issued_benefit_valuations(db, organization):
    from app.modules.payroll.models import PayrollEmployee

    creator = _make_user(db, "creator_f123a@test.example.com")
    approver = _make_user(db, "approver_f123a@test.example.com")
    _make_company(db, organization.id, country="IN")
    employee = PayrollEmployee(organization_id=organization.id, employee_code="F123", name="Ravi Kumar", country_code="IN")
    db.add(employee)
    db.commit()
    db.refresh(employee)

    issued = service.create_employee_benefit_valuation(db, organization.id, employee.id, "2026-27", "CAR", Decimal("50000"))
    service.issue_employee_benefit_valuation(db, organization.id, issued.id)
    # Draft valuation must NOT appear in the generated statement.
    service.create_employee_benefit_valuation(db, organization.id, employee.id, "2026-27", "ACCOMMODATION", Decimal("999999"))

    template = _build_india_form_123_template(db, creator, approver)
    generated = service.generate_india_form_123(db, organization.id, template.id, employee.id, "2026-27", actor_id=creator.id)

    assert generated.report_type == "FORM_123"
    assert generated.scope_key == f"EMPLOYEE:{employee.id}:2026-27"
    employee_data = generated.rendered_data["employees"][0]
    assert employee_data["values"]["totalTaxableValue"] == 50000.0
    assert len(employee_data["benefits"]) == 1
    assert employee_data["benefits"][0]["benefitType"] == "CAR"


def test_generate_india_form_123_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_f123b@test.example.com")
    approver = _make_user(db, "approver_f123b@test.example.com")
    _make_company(db, organization.id, country="IN")
    template = _build_template(db, creator, approver, country="IN", version="10.0")  # TDS, not FORM_123
    with pytest.raises(BadRequestException):
        service.generate_india_form_123(db, organization.id, template.id, 1, "2026-27")


# ── India Forms 122 / 124 (employee particulars, claims & evidence) ─────

def _india_form_employee(db, organization_id, code):
    from app.modules.payroll.models import PayrollEmployee

    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=f"Employee {code}", country_code="IN")
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def test_india_forms_122_123_124_component_catalogs():
    expected = {"FORM_122": {"declaration", "previous_employer", "income_details"},   # Form 122 B/C (2026-12-18)
                "FORM_123": {"benefits"}, "FORM_124": {"claims"}}
    for report_type, body_keys in expected.items():
        keys = {c["key"] for c in service.get_available_report_components(report_type)}
        assert keys == {"employer_info", "employee_info"} | body_keys


def test_generate_india_form_122_from_approved_declaration_and_supersedes(db, organization):
    creator = _make_user(db, "creator_f122g@test.example.com")
    approver = _make_user(db, "approver_f122g@test.example.com")
    _make_company(db, organization.id, country="IN")
    employee = _india_form_employee(db, organization.id, "F122")
    template = _build_india_form_123_template(db, creator, approver, key="IN-FORM-122-GEN-TEST", report_type="FORM_122")

    # No Approved declaration yet: a clear error, not an empty statement.
    draft = service.create_salary_tds_declaration(
        db, organization.id, employee.id, "2026-27",
        prior_employer_salary=Decimal("200000"), prior_employer_tds_deducted=Decimal("12000"),
        other_income=Decimal("5000"), house_property_loss=Decimal("2000"),
    )
    with pytest.raises(BadRequestException, match="no Approved Form 122"):
        service.generate_india_form_122(db, organization.id, template.id, employee.id, "2026-27")

    service.submit_salary_tds_declaration(db, organization.id, draft.id)
    service.approve_salary_tds_declaration(db, organization.id, draft.id, approver.id)
    first = service.generate_india_form_122(db, organization.id, template.id, employee.id, "2026-27", actor_id=creator.id)

    assert first.report_type == "FORM_122"
    assert first.scope_key == f"EMPLOYEE:{employee.id}:2026-27"
    particulars = first.rendered_data["employees"][0]["declaration"]
    assert particulars["priorEmployerSalary"] == 200000.0
    assert particulars["priorEmployerTdsDeducted"] == 12000.0
    assert particulars["netOtherIncomeForTds"] == 203000.0  # 200000 + 5000 - 2000

    second = service.generate_india_form_122(db, organization.id, template.id, employee.id, "2026-27", actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


def test_generate_india_form_124_lists_claims_with_approved_total(db, organization):
    creator = _make_user(db, "creator_f124g@test.example.com")
    approver = _make_user(db, "approver_f124g@test.example.com")
    _make_company(db, organization.id, country="IN")
    employee = _india_form_employee(db, organization.id, "F124")
    template = _build_india_form_123_template(db, creator, approver, key="IN-FORM-124-GEN-TEST", report_type="FORM_124")

    with pytest.raises(BadRequestException, match="no Form 124 claims"):
        service.generate_india_form_124(db, organization.id, template.id, employee.id, "2026-27")

    approved = service.create_salary_tds_claim(db, organization.id, employee.id, "2026-27", "SECTION_80C", Decimal("150000"),
                                               evidence_reference="LIC receipt")
    service.submit_salary_tds_claim(db, organization.id, approved.id)
    service.approve_salary_tds_claim(db, organization.id, approved.id, approver.id)
    service.create_salary_tds_claim(db, organization.id, employee.id, "2026-27", "LTA", Decimal("20000"))  # stays Draft

    generated = service.generate_india_form_124(db, organization.id, template.id, employee.id, "2026-27", actor_id=creator.id)
    employee_data = generated.rendered_data["employees"][0]
    assert generated.report_type == "FORM_124"
    assert [(c["claimType"], c["status"]) for c in employee_data["claims"]] == [("SECTION_80C", "Approved"), ("LTA", "Draft")]
    assert employee_data["values"]["totalApprovedClaims"] == 150000.0


def test_generate_india_form_122_rejects_form_124_template(db, organization):
    creator = _make_user(db, "creator_f122w@test.example.com")
    approver = _make_user(db, "approver_f122w@test.example.com")
    _make_company(db, organization.id, country="IN")
    employee = _india_form_employee(db, organization.id, "F122W")
    template = _build_india_form_123_template(db, creator, approver, key="IN-FORM-124-WRONG", report_type="FORM_124")
    with pytest.raises(BadRequestException, match="only for FORM_122"):
        service.generate_india_form_122(db, organization.id, template.id, employee.id, "2026-27")


# ── Canada employee declarations (TD1, provincial TD1, TD1X, TP-1015.3-V,
# CPT30, additional tax) — statements of what is on the employee record ──

def _ca_form_setup(db, organization, tag, report_type, work_state="ON", **employee_fields):
    from app.modules.payroll.models import CompanyComplianceDetails, PayrollEmployee

    creator = _make_user(db, f"creator_ca_{tag}@test.example.com")
    approver = _make_user(db, f"approver_ca_{tag}@test.example.com")
    if not db.query(CompanyComplianceDetails).filter(CompanyComplianceDetails.organization_id == organization.id).first():
        _make_company(db, organization.id, country="CA", state="ON")
    employee = PayrollEmployee(organization_id=organization.id, employee_code=f"CA{tag}", name=f"Employee CA{tag}",
                               country_code="CA", work_state=work_state, **employee_fields)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    template = _build_india_form_123_template(db, creator, approver, key=f"CA-FORM-{tag}", report_type=report_type,
                                              country="CA", year="2026")
    return creator, employee, template


def test_ca_employee_form_component_catalogs():
    bodies = {"CA_TD1": "claim", "CA_TD1_PROVINCIAL": "claim", "QC_TP1015_3": "claim", "CA_TD1X": "commission",
              "CA_CPT30": "election", "CA_ADDITIONAL_TAX": "additional_tax", "CA_TD1_COMBINED": "claim"}
    assert set(bodies) == set(service.CA_EMPLOYEE_FORM_REPORT_TYPES)
    for report_type, body_key in bodies.items():
        keys = {c["key"] for c in service.get_available_report_components(report_type)}
        assert keys == {"employer_info", "employee_info", body_key}


def test_ca_td1_statement_on_file_and_supersedes(db, organization):
    creator, employee, template = _ca_form_setup(db, organization, "td1a", "CA_TD1", td1_claim_amount=Decimal("16129"))
    first = service.generate_ca_employee_form(db, organization.id, template.id, employee.id, actor_id=creator.id)
    data = first.rendered_data["employees"][0]
    assert first.report_type == "CA_TD1"
    assert first.scope_key == f"EMPLOYEE:{employee.id}:2026"
    assert data["form"] == {"onFile": True, "claimAmount": 16129.0, "note": None}
    assert data["provinceOfEmployment"] == "ON"

    second = service.generate_ca_employee_form(db, organization.id, template.id, employee.id, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded" and second.status == "Generated"


def test_ca_td1_combined_form_federal_and_provincial_claims(db, organization):
    """Canada P5 (2026-12-22): TD1 + TD1ON as one form from the claim totals on the employee: line 1 the basic
    personal amount in force, the rest as one "not itemised" line; Québec gets the TP-1015.3-V claim instead."""
    _c, employee, template = _ca_form_setup(db, organization, "td1c", "CA_TD1_COMBINED", td1_claim_amount=Decimal("18500"),
                                            provincial_td1_claim_amount=Decimal("12747"), td1_additional_tax=Decimal("50"))
    data = service.generate_ca_employee_form(db, organization.id, template.id, employee.id).rendered_data
    sections = {s["key"]: s for s in data["formSections"]}
    federal = [(r["line"], r["amount"]) for r in sections["federal"]["rows"]]
    assert federal == [("1", 16452.0), ("2–12", 2048.0), ("Total", 18500.0)]     # 2026 basic personal amount
    assert sections["provincial"]["title"].startswith("TD1ON 2026")
    assert sections["provincial"]["rows"][-1]["amount"] == 12747.0
    cert = {r["key"]: r["value"] for r in sections["certification"]["rows"]}
    assert (cert["additionalTax"], cert["signed"]) == (50.0, "Not recorded")
    # No CRA Business Number on the organization: "Action needed" -> Edit organization (2027-01-01).
    assert [(w["code"], w.get("fix")) for w in data["validation"]] == [("BUSINESS_NUMBER_MISSING", "organization")]

    from app.modules.payroll.models import PayrollEmployee

    qc_employee = PayrollEmployee(organization_id=organization.id, employee_code="CAtd1q", name="Employee CAtd1q",
                                  country_code="CA", work_state="QC", qc_tp1015_claim_amount=Decimal("18952"))
    db.add(qc_employee)
    db.commit()
    qc = service.generate_ca_employee_form(db, organization.id, template.id, qc_employee.id).rendered_data
    qc_sections = {s["key"]: s for s in qc["formSections"]}
    assert qc_sections["provincial"]["title"].startswith("TP-1015.3-V 2026")
    assert qc_sections["provincial"]["rows"][0]["value"] == 18952.0
    assert [(r["line"], r["amount"]) for r in qc_sections["federal"]["rows"]] == [("1", 16452.0), ("Total", 16452.0)]
    assert [w["code"] for w in qc["validation"]] == ["TD1_NOT_ON_FILE", "BUSINESS_NUMBER_MISSING"]


def test_ca_td1_statement_not_on_file_states_default(db, organization):
    creator, employee, template = _ca_form_setup(db, organization, "td1b", "CA_TD1")
    form = service.generate_ca_employee_form(db, organization.id, template.id, employee.id).rendered_data["employees"][0]["form"]
    assert form["onFile"] is False
    assert "T4127 default BPAF" in form["note"]


def test_ca_provincial_td1_refused_for_quebec_and_tp1015_refused_outside_quebec(db, organization):
    _c, qc_employee, prov_template = _ca_form_setup(db, organization, "prov", "CA_TD1_PROVINCIAL", work_state="QC")
    with pytest.raises(BadRequestException, match="use TP-1015.3-V"):
        service.generate_ca_employee_form(db, organization.id, prov_template.id, qc_employee.id)

    _c, on_employee, tp_template = _ca_form_setup(db, organization, "tp", "QC_TP1015_3", work_state="ON")
    with pytest.raises(BadRequestException, match="Quebec only"):
        service.generate_ca_employee_form(db, organization.id, tp_template.id, on_employee.id)


def test_ca_td1x_and_cpt30_statements(db, organization):
    _c, employee, td1x = _ca_form_setup(db, organization, "td1x", "CA_TD1X",
                                        td1x_estimated_annual_commission=Decimal("40000"),
                                        td1x_estimated_annual_expenses=Decimal("5000"),
                                        cpp_qpp_election_status="STOPPED", cpp_election_effective_date=date(2026, 7, 1))
    form = service.generate_ca_employee_form(db, organization.id, td1x.id, employee.id).rendered_data["employees"][0]["form"]
    assert form["estimatedAnnualCommission"] == 40000.0 and form["estimatedAnnualExpenses"] == 5000.0

    creator = _make_user(db, "creator_ca_cpt30@test.example.com")
    approver = _make_user(db, "approver_ca_cpt30@test.example.com")
    cpt30 = _build_india_form_123_template(db, creator, approver, key="CA-FORM-cpt30", report_type="CA_CPT30",
                                           country="CA", year="2026")
    form = service.generate_ca_employee_form(db, organization.id, cpt30.id, employee.id).rendered_data["employees"][0]["form"]
    assert form["electionStatus"] == "STOPPED"
    assert form["effectiveDate"] == "2026-07-01"


def test_ca_declarations_print_their_own_sections_bugs_34_35_39_41(db, organization):
    """Bugs 34/35/39/41 (2027-01-01): TD1, provincial TD1, CPT30, additional tax and TD1X show what is on the
    employee record as form details and sections (screen and form PDF), not only the template's employer fields."""
    from app.modules.payroll.models import CompanyComplianceDetails
    from app.modules.payroll.uk_ca_form_pdf import uk_ca_form_pdf_bytes

    _c, employee, td1 = _ca_form_setup(db, organization, "d34", "CA_TD1", td1_claim_amount=Decimal("18500"),
                                       provincial_td1_claim_amount=Decimal("12747"), td1_additional_tax=Decimal("75"),
                                       cpp_qpp_election_status="STOPPED", cpp_election_effective_date=date(2026, 7, 1),
                                       date_of_birth=date(1960, 3, 1),
                                       td1x_estimated_annual_commission=Decimal("40000"),
                                       td1x_estimated_annual_expenses=Decimal("5000"))
    company = db.query(CompanyComplianceDetails).filter(CompanyComplianceDetails.organization_id == organization.id).first()
    company.tax_identifiers = dict(CA_IDS["tax_identifiers"])
    db.commit()
    creator = _make_user(db, "creator_ca_d34b@test.example.com")
    approver = _make_user(db, "approver_ca_d34b@test.example.com")
    made = {t: _build_india_form_123_template(db, creator, approver, key=f"CA-D34-{t}", report_type=t, country="CA",
                                              year="2026")
            for t in ("CA_TD1_PROVINCIAL", "CA_CPT30", "CA_ADDITIONAL_TAX", "CA_TD1X")}

    def build(template):
        report = service.generate_ca_employee_form(db, organization.id, template.id, employee.id)
        data = report.rendered_data
        details = {d["key"]: d["value"] for d in data["formDetails"]}
        rows = {r.get("key"): r.get("value", r.get("amount")) for s in data["formSections"] for r in s["rows"]}
        return report, data, details, rows

    report, data, details, rows = build(td1)
    assert (details["employee"], details["province"], details["year"], details["onFile"]) == \
        ("Employee CAd34", "ON", "2026", "Yes")
    assert [s["key"] for s in data["formSections"]] == ["federal", "certification"]
    assert data["validation"] == []                                    # BN on file: nothing to do
    assert uk_ca_form_pdf_bytes(db, organization.id, report)[:4] == b"%PDF"

    _r, data, _d, _rows = build(made["CA_TD1_PROVINCIAL"])
    assert [s["key"] for s in data["formSections"]] == ["provincial", "certification"]
    assert data["formSections"][0]["rows"][-1]["amount"] == 12747.0

    _r, _data, _d, rows = build(made["CA_CPT30"])
    assert (rows["status"], rows["effectiveDate"], rows["dateOfBirth"]) == \
        ("Election to stop contributions", "2026-07-01", "1960-03-01")
    assert rows["contributions"] == "Stopped from 2026-07-01"

    _r, _data, _d, rows = build(made["CA_ADDITIONAL_TAX"])
    assert (rows["perPay"], rows["frequency"]) == (75.0, "Monthly")

    report, _data, _d, rows = build(made["CA_TD1X"])
    assert (rows["commission"], rows["expenses"], rows["net"]) == (40000.0, 5000.0, 35000.0)
    assert uk_ca_form_pdf_bytes(db, organization.id, report)[:4] == b"%PDF"


def test_ca_t4_rl1_roe_pd7a_route_to_their_canada_generators_bugs_36_37():
    """Bugs 36/37 (2027-01-01): T4 / RL-1 / ROE are one certificate per employee and PD7A one statement per month,
    not the generic whole-run report that summed every employee into one."""
    kinds = {t: service._catalog_generator("CA", t) for t in ("T4", "RL1", "ROE", "PD7A")}
    assert kinds == {"T4": "ca_certificate", "RL1": "ca_certificate", "ROE": "ca_certificate", "PD7A": "ca_pd7a"}


def test_action_needed_for_uk_ca_us_au_warnings():
    """"Action needed" (2027-01-01): UK / Canada / US / Australia warnings that name the screen in their own words get
    the same fix target the Caribbean forms set; other countries and INFO notes are left as they are."""
    from app.modules.payroll.caribbean_reports import annotate_actions, is_incomplete

    data = {"employees": [{"employeeId": 7, "employeeName": "Mia Chen"}],
            "formSections": [{"key": "payees", "rows": [{"employeeId": 8, "payee": "Tom Ng"}]}],
            "validation": [
                {"level": "WARNING", "code": "TFN_MISSING",
                 "message": "Tom Ng has no TFN. Add it under Employees → edit employee → TFN."},
                {"level": "WARNING", "code": "EIN_MISSING",
                 "message": "Your EIN isn't set. Add it under My Organization → Edit organization → Tax & registration → EIN."},
                {"level": "WARNING", "code": "DEPOSITS_NOT_RECORDED",
                 "message": "Record your deposits under Payroll → Reports → United States → Statutory records."},
                {"level": "INFO", "code": "W4_SIGNED_DATE_MISSING",
                 "message": "Add it under Edit employee → W-4 signed date."},
                {"level": "WARNING", "code": "OTHER", "message": "Check the quarter's payslips."},
            ]}
    out = annotate_actions("AU", data)["validation"]
    assert [w.get("fix") for w in out] == ["employee", "organization", "records", None, None]
    assert out[0]["employees"] == [{"id": 8, "name": "Tom Ng"}]
    assert is_incomplete(out)
    assert annotate_actions("DO", data) is None and annotate_actions("IN", data) is None
    assert annotate_actions("US", {"validation": [out[0]]}) is None      # fix already set: unchanged


def test_ca_employee_form_refuses_non_canada_employee_and_wrong_template(db, organization):
    from app.modules.payroll.models import PayrollEmployee

    _c, _e, template = _ca_form_setup(db, organization, "nonca", "CA_ADDITIONAL_TAX")
    indian = PayrollEmployee(organization_id=organization.id, employee_code="INX", name="Employee IN", country_code="IN")
    db.add(indian)
    db.commit()
    with pytest.raises(BadRequestException, match="not a Canada employee"):
        service.generate_ca_employee_form(db, organization.id, template.id, indian.id)

    creator = _make_user(db, "creator_ca_wrong@test.example.com")
    approver = _make_user(db, "approver_ca_wrong@test.example.com")
    in_template = _build_india_form_123_template(db, creator, approver, key="IN-FORM-123-WRONG-CA")
    with pytest.raises(BadRequestException, match="only for CA_TD1"):
        service.generate_ca_employee_form(db, organization.id, in_template.id, _e.id)


# ── Canada T4/RL-1/ROE (per-employee) + PD7A (per-period) ────────────────
# (ZP-TAX-CA-2026-001, forms/reports gap-closure). T4/RL-1/ROE reuse the
# widened generate_uk_employee_report exactly like India's Form 130 above;
# PD7A is genuinely new (cross-run remittance-period aggregation, same
# shape as Form 138 but with an explicit date range instead of a fixed
# FY-quarter scheme).

def _build_ca_t4_template(db, creator, approver, key="CA-T4-GEN-TEST", report_type="T4"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="T4", reportType=report_type,
            jurisdictionCountry="CA", reportingYear="2026",
            documentScope="PER_EMPLOYEE",
        ), actor_id=creator.id,
    )
    employee_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employee_info", label="Employee Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employee_info.id, ReportTemplateFieldUpsert(
            fieldKey="employee_name", label="Employee Name", fieldType="text",
            dataSourceKind="PAYROLL_EMPLOYEE", sourceColumn="name",
        ), actor_id=creator.id,
    )
    earnings = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="earnings", label="Earnings"), actor_id=creator.id,
    )
    for field_key, source_column in (
        ("employment_income", "gross_pay"), ("income_tax_deducted", "tds"),
        ("cpp_contributions", "social_security"), ("ei_premiums", "esi"),
    ):
        service.upsert_report_field(
            db, earnings.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=field_key, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn=source_column, aggregation="SUM_YTD",
            ), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_generate_ca_t4_via_widened_uk_employee_report(db, organization):
    creator = _make_user(db, "creator_t4a@test.example.com")
    approver = _make_user(db, "approver_t4a@test.example.com")
    _make_company(db, organization.id, country="CA", **CA_IDS)
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    run.period_end = date(2026, 6, 15)
    item.gross_pay = 8000
    item.tds = 1200
    item.social_security = 396
    item.esi = 104
    db.commit()

    template = _build_ca_t4_template(db, creator, approver)
    generated = service.generate_uk_employee_report(
        db, organization.id, template.id, employee.id, date(2026, 12, 31), actor_id=creator.id,
    )
    assert generated.report_type == "T4"
    assert generated.payroll_run_id is None
    assert generated.scope_key == f"EMPLOYEE:{employee.id}:2026"
    assert generated.rendered_data["employerReferences"]["payroll_account_number"] == "123456789RP0001"
    values = generated.rendered_data["employees"][0]["values"]
    assert values["employee_name"] == employee.name  # PAYROLL_EMPLOYEE, not the (unresolvable, item=None) PAYSLIP_ITEM field
    assert values["employment_income"] == 8000.0
    assert values["income_tax_deducted"] == 1200.0
    assert values["cpp_contributions"] == 396.0
    assert values["ei_premiums"] == 104.0


def test_generate_ca_rl1_and_roe_reuse_same_widened_function(db, organization):
    # RL-1 and ROE are just two more entries on generate_uk_employee_
    # report's report_type allow-list — this proves both are actually
    # reachable, not merely documented.
    creator = _make_user(db, "creator_t4b@test.example.com")
    approver = _make_user(db, "approver_t4b@test.example.com")
    _make_company(db, organization.id, country="CA", **CA_IDS)
    run, employee, item = _make_run_with_payslip(db, organization.id, status="Approved")
    run.period_end = date(2026, 6, 15)
    item.gross_pay = 5000
    db.commit()

    rl1_template = _build_ca_t4_template(db, creator, approver, key="CA-RL1-GEN-TEST", report_type="RL1")
    # Bug 36 (2027-01-01): an RL-1 is for Québec employees only.
    with pytest.raises(BadRequestException, match="only for employees whose province of employment is Québec"):
        service.generate_uk_employee_report(db, organization.id, rl1_template.id, employee.id, date(2026, 12, 31))
    employee.work_state = "QC"
    db.commit()
    rl1 = service.generate_uk_employee_report(
        db, organization.id, rl1_template.id, employee.id, date(2026, 12, 31), actor_id=creator.id,
    )
    assert rl1.report_type == "RL1"
    assert rl1.rendered_data["employees"][0]["values"]["employment_income"] == 5000.0

    roe_template = _build_ca_t4_template(db, creator, approver, key="CA-ROE-GEN-TEST", report_type="ROE")
    roe = service.generate_uk_employee_report(
        db, organization.id, roe_template.id, employee.id, date(2026, 9, 30), actor_id=creator.id,
    )
    assert roe.report_type == "ROE"
    assert roe.rendered_data["asOfDate"] == "2026-09-30"


def test_uk_p60_counts_only_finalized_pay_and_keeps_each_tax_year(db, organization):
    """UK/CA Phase 1: a P60 money field with no aggregation is the year's total
    (it used to print blank), Draft runs are left out, and the next year's P60
    is saved beside this year's instead of superseding it."""
    creator = _make_user(db, "creator_p60y@test.example.com")
    approver = _make_user(db, "approver_p60y@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS)
    employee = _uk_employee(db, organization.id, "UKY1", "Oliver Smith")
    _uk_payslip(db, organization.id, employee, date(2026, 8, 31))                  # 2026-27, Approved
    _uk_payslip(db, organization.id, employee, date(2026, 9, 30), status="Draft")  # not finalized: left out
    _uk_payslip(db, organization.id, employee, date(2027, 5, 29), gross_pay=3500)  # 2027-28
    template = _build_uk_p60_template(db, creator, approver, key="UK-P60-YEARS", extra=(
        ("total_pay", "currency", "PAYSLIP_ITEM", "gross_pay"),
        ("employee_name", "text", "PAYSLIP_ITEM", "employee_name"),
        ("employer_paye_reference", "text", "EMPLOYER_PROFILE", "paye_reference"),
        ("employer_ao_reference", "text", "EMPLOYER_PROFILE", "accounts_office_reference"),
    ))

    first = service.generate_uk_employee_report(db, organization.id, template.id, employee.id, date(2027, 4, 5))
    values = first.rendered_data["employees"][0]["values"]
    assert values["total_pay"] == 3000.0 and values["ni_ytd"] == 150.0      # the Draft September pay is not counted
    assert values["employee_name"] == "Oliver Smith" and values["nino"] == "Q****456C"
    assert values["employer_paye_reference"] == "123/AB45678" and values["employer_ao_reference"] == "123PX00012345"
    assert first.rendered_data["taxYear"] == "2026-27" and first.rendered_data["payslipCount"] == 1
    assert (first.rendered_data["periodFrom"], first.rendered_data["periodTo"]) == ("2026-04-06", "2027-04-05")

    second = service.generate_uk_employee_report(db, organization.id, template.id, employee.id, date(2028, 4, 5))
    db.refresh(first)
    assert second.rendered_data["employees"][0]["values"]["total_pay"] == 3500.0
    assert (first.status, second.status) == ("Generated", "Generated")
    assert (first.reporting_year, second.reporting_year) == ("2026-27", "2027-28")


def test_uk_ca_certificates_refuse_with_the_fix_path_and_never_print_the_wrong_number(db, organization):
    """Missing references refuse only the certificate, saying what is missing and
    where to add it. The Companies House number is never printed as the PAYE
    reference, and a legacy Canada number is used only in the right format."""
    from app.modules.payroll.models import CompanyComplianceDetails, PayrollEmployee, PayrollRun, PayslipItem

    creator = _make_user(db, "creator_refuse@test.example.com")
    approver = _make_user(db, "approver_refuse@test.example.com")
    company = _make_company(db, organization.id, country="UK", tax_identifiers={"crn": "12345678"})
    company.tax_no = "12345678"
    db.commit()
    uk = _uk_employee(db, organization.id, "UKR1", "Amelia Jones")
    _uk_payslip(db, organization.id, uk, date(2026, 8, 31), status="Draft")
    p60 = _build_uk_p60_template(db, creator, approver, key="UK-P60-REFUSE")
    with pytest.raises(BadRequestException, match="PAYE reference isn't set.*Edit organization"):
        service.generate_uk_employee_report(db, organization.id, p60.id, uk.id, date(2027, 4, 5))
    company.paye_reference = "123/AB45678"
    db.commit()
    with pytest.raises(BadRequestException, match="no finalized payroll.*Payroll → Runs"):
        service.generate_uk_employee_report(db, organization.id, p60.id, uk.id, date(2027, 4, 5))
    # A P45 is still produced for a leaver with no pay this year - with a warning, not a refusal.
    p45 = _build_uk_p60_template(db, creator, approver, key="UK-P45-REFUSE", report_type="P45")
    leaver = service.generate_uk_employee_report(db, organization.id, p45.id, uk.id, date(2026, 9, 1))
    assert {w["code"] for w in leaver.rendered_data["validation"]} == {"NO_FINALIZED_PAY", "LEAVING_DATE_MISSING"}

    ca = PayrollEmployee(organization_id=organization.id, employee_code="CAR1", name="Chloe Tremblay", country_code="CA")
    db.add(ca)
    run = PayrollRun(organization_id=organization.id, period_label="Jun 2026", period_start=date(2026, 6, 1),
                     period_end=date(2026, 6, 30), pay_date=date(2026, 6, 30), status="Paid")
    db.add(run)
    db.commit()
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=ca.id, organization_id=organization.id,
                       employee_name=ca.name, country_code="CA", gross_pay=5000, tds=700, net_pay=4300))
    company.tax_identifiers, company.tax_no = None, "123456789"        # a bare BN: no RP account to print
    db.commit()
    t4 = _build_ca_t4_template(db, creator, approver, key="CA-T4-REFUSE")
    rl1 = _build_ca_t4_template(db, creator, approver, key="CA-RL1-REFUSE", report_type="RL1")
    with pytest.raises(BadRequestException, match="CRA payroll program account \\(RP\\) isn't set"):
        service.generate_uk_employee_report(db, organization.id, t4.id, ca.id, date(2026, 12, 31))
    company.tax_no = "123456789RP0001"                                 # legacy number in the RP format: used
    db.commit()
    slip = service.generate_uk_employee_report(db, organization.id, t4.id, ca.id, date(2026, 12, 31))
    assert slip.rendered_data["employerReferences"]["payroll_account_number"] == "123456789RP0001"
    assert slip.rendered_data["employerReferences"]["business_number"] == "123456789"
    assert [w["code"] for w in slip.rendered_data["validation"]] == ["SIN_MISSING"]
    with pytest.raises(BadRequestException, match="Revenu Québec identification number isn't set"):
        service.generate_uk_employee_report(db, organization.id, rl1.id, ca.id, date(2026, 12, 31))
    assert db.query(CompanyComplianceDetails).filter_by(organization_id=organization.id).one().tax_no == "123456789RP0001"


def test_uk_ca_certificates_show_the_sample_sections_from_stored_payroll(db, organization):
    """Phase 2: P60 / P45 / T4 / ROE sections as in the specimen PDFs, built from
    finalized payslips and the employee record; anything not stored says
    "Not recorded" (never 0)."""
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    creator = _make_user(db, "creator_p2@test.example.com")
    approver = _make_user(db, "approver_p2@test.example.com")
    company = _make_company(db, organization.id, country="UK", **UK_IDS,
                            tax_identifiers={"signatory_name": "M. Hargreaves", "signatory_title": "Payroll Manager",
                                             **CA_IDS["tax_identifiers"]})
    company.address = "Unit 4, Brindley Court, Reading"
    db.commit()
    uk = _uk_employee(db, organization.id, "TVT-0087", "Daniel Chukwuemeka Okafor", tax_code="1257L",
                      ni_category="A", date_of_birth=date(1991, 3, 12), date_of_leaving=date(2026, 11, 30),
                      study_loan_plan="PLAN_2")
    _uk_payslip(db, organization.id, uk, date(2026, 10, 27), tax_month=7)
    _uk_payslip(db, organization.id, uk, date(2026, 11, 27), tax_month=8, employee_pension=100)
    p60 = _build_uk_p60_template(db, creator, approver, key="UK-P60-P2")
    report = service.generate_uk_employee_report(db, organization.id, p60.id, uk.id, date(2027, 4, 5)).rendered_data
    details = {d["key"]: d["value"] for d in report["formDetails"]}
    assert (details["surname"], details["forenames"], details["worksNumber"]) == ("Okafor", "Daniel Chukwuemeka", "TVT-0087")
    assert details["payeReference"] == "123/AB45678" and details["employer"].endswith("Brindley Court, Reading")
    sections = {s["key"]: s for s in report["formSections"]}
    this_year = sections["payAndTax"]["rows"][1]
    assert (this_year["pay"], this_year["tax"]) == (6000.0, 800.0)
    assert sections["payAndTax"]["rows"][0]["pay"] == "Not recorded"
    # Specimen pack: two monthly 3,000 payslips against LEL 559 / PT 1,048 / UEL 4,189.
    assert sections["niContributions"]["rows"][0] == {"niLetter": "A", "atLel": 1118.0, "lelToPt": 978.0,
                                                      "ptToUel": 3904.0, "contributions": 300.0}
    other = {r["key"]: r["value"] for r in sections["otherDetails"]["rows"]}
    assert other["finalTaxCode"] == "1257L" and other["studentLoan"] == 40.0 and other["employeePension"] == 100.0
    # Bug 31 (2027-01-01): the plan by its HMRC name, never the stored code; the bands are year totals.
    labels = {r["key"]: r["label"] for r in sections["otherDetails"]["rows"]}
    assert labels["studentLoan"] == "Student loan deductions (Plan 2)"
    assert "totals for the year" in sections["niContributions"]["note"] and "NI_LETTER_NOT_SET" not in str(report["validation"])

    # No NI letter saved: payroll used category A, so the P60 shows A and asks for the letter; a Postgraduate Loan alone
    # is deducted through the single loan field and belongs on the postgraduate line.
    pg = _uk_employee(db, organization.id, "TVT-0099", "Grace Bello", tax_code="1257L", study_loan_plan="UK_POSTGRAD")
    _uk_payslip(db, organization.id, pg, date(2026, 10, 27), tax_month=7, study_loan_deduction=35)
    pg_report = service.generate_uk_employee_report(db, organization.id, p60.id, pg.id, date(2027, 4, 5)).rendered_data
    pg_sections = {s["key"]: s for s in pg_report["formSections"]}
    assert pg_sections["niContributions"]["rows"][0]["niLetter"] == "A"
    pg_other = {r["key"]: (r["label"], r["value"]) for r in pg_sections["otherDetails"]["rows"]}
    assert pg_other["studentLoan"] == ("Student loan deductions", 0.0)
    assert pg_other["postgradLoan"] == ("Postgraduate loan deductions", 35.0)
    letter = next(w for w in pg_report["validation"] if w["code"] == "NI_LETTER_NOT_SET")
    assert letter["fix"] == "employee" and letter["employees"] == [{"id": pg.id, "name": "Grace Bello"}]

    p45 = _build_uk_p60_template(db, creator, approver, key="UK-P45-P2", report_type="P45")
    leaver = service.generate_uk_employee_report(db, organization.id, p45.id, uk.id, None).rendered_data
    tax = {r["key"]: r["value"] for r in {s["key"]: s for s in leaver["formSections"]}["taxDetails"]["rows"]}
    assert tax["lastPay"] == "2026-11-27 / Month 8" and tax["week1Month1"] == "No (cumulative)"
    assert (tax["totalPay"], tax["totalTax"], tax["studentLoan"]) == (6000.0, 800.0, "Yes (Plan 2)")
    declaration = {s["key"]: s for s in leaver["formSections"]}["declaration"]["rows"][0]
    assert declaration["value"] == "M. Hargreaves, Payroll Manager"

    ca = PayrollEmployee(organization_id=organization.id, employee_code="MRT-014", name="Aiden Campbell",
                         country_code="CA", work_state="ON", compliance_fields={"sin": "046454286"},
                         date_of_joining=date(2025, 1, 6), designation="Support Specialist")
    db.add(ca)
    db.commit()
    for n, (pay_date, recorded) in enumerate(((date(2026, 11, 13), True), (date(2026, 11, 27), True)), start=1):
        run = PayrollRun(organization_id=organization.id, period_label=f"P{n}", period_start=pay_date - timedelta(days=13),
                         period_end=pay_date - timedelta(days=6), pay_date=pay_date, status="Approved")
        db.add(run)
        db.commit()
        before = (n - 1) * 2800
        db.add(PayslipItem(payroll_run_id=run.id, employee_id=ca.id, organization_id=organization.id,
                           employee_name=ca.name, country_code="CA", gross_pay=2800, social_security=158.59,
                           esi=45.64, tds=459.85, net_pay=2135.92,
                           ytd_snapshot={"cpp": {"ytd_before": str(before), "ytd_after": str(before + 2800)},
                                         "ei": {"ytd_before": str(before), "ytd_after": str(before + 2800)}}))
        db.commit()
    t4 = _build_ca_t4_template(db, creator, approver, key="CA-T4-P2")
    slip = service.generate_uk_employee_report(db, organization.id, t4.id, ca.id, date(2026, 12, 31)).rendered_data
    boxes = {r["box"]: r["amount"] for r in slip["formSections"][0]["rows"]}
    assert (boxes["14"], boxes["16"], boxes["18"], boxes["22"]) == (5600.0, 317.18, 91.28, 919.7)
    assert (boxes["24"], boxes["26"], boxes["44"]) == (5600.0, 5600.0, "Not recorded")
    t4_details = {d["key"]: d["value"] for d in slip["formDetails"]}
    assert t4_details["sin"] == "XXX-XXX-286" and t4_details["province"] == "ON"
    assert t4_details["account"] == "123456789RP0001"
    assert all(w["code"] != "QC_EI_NOT_DEDUCTED" for w in slip["validation"])

    # Québec (specimen pages 7 and 10): box 22 federal tax only, QPIP in 55 / 56 after box 26, EI "Not recorded"
    # with a warning (payroll takes QPIP instead of EI); RL-1 cases A to I.
    qc = PayrollEmployee(organization_id=organization.id, employee_code="MRT-022", name="Élise Gagnon",
                         country_code="CA", work_state="QC", compliance_fields={"sin": "046454294"})
    db.add(qc)
    db.commit()
    run = PayrollRun(organization_id=organization.id, period_label="QC1", period_start=date(2026, 11, 1),
                     period_end=date(2026, 11, 7), pay_date=date(2026, 11, 13), status="Approved")
    db.add(run)
    db.commit()
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=qc.id, organization_id=organization.id,
                       employee_name=qc.name, country_code="CA", gross_pay=2300, social_security=139.95, esi=10.75,
                       tds=420.0, federal_income_tax=180.0, state_income_tax=240.0, employee_pension=50, net_pay=1679.3,
                       ytd_snapshot={"qpp": {"ytd_before": "0", "ytd_after": "2300"},
                                     "qpip": {"ytd_before": "0", "ytd_after": "2300"}}))
    db.commit()
    qc_slip = service.generate_uk_employee_report(db, organization.id, t4.id, qc.id, date(2026, 12, 31)).rendered_data
    qc_rows = qc_slip["formSections"][0]["rows"]
    qc_boxes = {r["box"]: r["amount"] for r in qc_rows}
    assert (qc_boxes["17"], qc_boxes["18"], qc_boxes["22"], qc_boxes["24"]) == (139.95, "Not recorded", 180.0, "Not recorded")
    assert (qc_boxes["55"], qc_boxes["56"]) == (10.75, 2300.0)
    order = [r["box"] for r in qc_rows]
    assert order.index("26") < order.index("55") < order.index("56") < order.index("44")
    assert "QC_EI_NOT_DEDUCTED" in {w["code"] for w in qc_slip["validation"]}
    rl1 = service.generate_uk_employee_report(
        db, organization.id, _build_ca_t4_template(db, creator, approver, key="CA-RL1-P2", report_type="RL1").id,
        qc.id, date(2026, 12, 31)).rendered_data
    cases = {r["box"]: r["amount"] for r in rl1["formSections"][0]["rows"]}
    assert list(cases) == ["A", "B", "C", "D", "E", "F", "G", "H", "I"]
    assert (cases["A"], cases["C"], cases["D"], cases["E"], cases["F"], cases["H"]) == \
        (2300.0, "Not recorded", 50.0, 240.0, "Not recorded", 10.75)
    assert "QC_EI_NOT_DEDUCTED" in {w["code"] for w in rl1["validation"]}

    roe = _build_ca_t4_template(db, creator, approver, key="CA-ROE-P2", report_type="ROE")
    record = service.generate_uk_employee_report(db, organization.id, roe.id, ca.id, date(2026, 11, 27)).rendered_data
    by_key = {s["key"]: s for s in record["formSections"]}
    assert [p["periodEnding"] for p in by_key["block15c"]["rows"]] == ["2026-11-21", "2026-11-07"]
    assert by_key["block15"]["rows"][1]["entry"] == "$5,600.00"
    assert {d["key"]: d["value"] for d in record["formDetails"]}["firstDay"] == "2025-01-06"


def test_uk_ca_statutory_records_are_checked_reversed_not_edited_and_reach_the_reports(db, organization):
    """Phase 3: the typed-in records (previous employment, P11D benefit, ROE
    details, CRA payment) are checked, one active per employee + period for
    previous employment / ROE, corrected only by reversal, kept per
    organisation, and read by the P60 / P45 / ROE."""
    from app.modules.organizations.models import Organization
    from app.modules.payroll import statutory_records as records
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem, PayrollStatutoryRecord

    creator = _make_user(db, "creator_p3@test.example.com")
    approver = _make_user(db, "approver_p3@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS, tax_identifiers=dict(CA_IDS["tax_identifiers"]))
    uk = _uk_employee(db, organization.id, "UKP3", "Priya Sharma", tax_code="1257L")
    _uk_payslip(db, organization.id, uk, date(2026, 11, 27))
    ca = PayrollEmployee(organization_id=organization.id, employee_code="CAP3", name="Noah Bergeron", country_code="CA")
    db.add(ca)
    db.commit()

    with pytest.raises(BadRequestException, match="written like 2026-27"):
        records.record(db, organization.id, record_type="UK_PREVIOUS_EMPLOYMENT", period_key="2026",
                       employee_id=uk.id, data={"pay": 1000, "tax": 100})
    with pytest.raises(BadRequestException, match="is not a UK employee"):
        records.record(db, organization.id, record_type="UK_PREVIOUS_EMPLOYMENT", period_key="2026-27",
                       employee_id=ca.id, data={"pay": 1000, "tax": 100})
    with pytest.raises(BadRequestException, match="at least 0"):
        records.record(db, organization.id, record_type="UK_PREVIOUS_EMPLOYMENT", period_key="2026-27",
                       employee_id=uk.id, data={"pay": -5, "tax": 0})
    first = records.record(db, organization.id, record_type="UK_PREVIOUS_EMPLOYMENT", period_key="2026-27",
                           employee_id=uk.id, data={"pay": "4000", "tax": "300.5", "employerName": "Old Co"})
    assert first["active"][0]["data"]["pay"] == 4000.0 and first["active"][0]["employeeName"] == "Priya Sharma"
    with pytest.raises(BadRequestException, match="Reverse it first"):
        records.record(db, organization.id, record_type="UK_PREVIOUS_EMPLOYMENT", period_key="2026-27",
                       employee_id=uk.id, data={"pay": 5000, "tax": 400})

    p60 = _build_uk_p60_template(db, creator, approver, key="UK-P60-P3")
    rows = {r["item"]: r for r in {s["key"]: s for s in service.generate_uk_employee_report(
        db, organization.id, p60.id, uk.id, date(2027, 4, 5)).rendered_data["formSections"]}["payAndTax"]["rows"]}
    assert (rows["In previous employment(s)"]["pay"], rows["Total for year"]["pay"]) == (4000.0, 7000.0)
    assert rows["Total for year"]["tax"] == 700.5

    reversed_view = records.reverse(db, organization.id, first["active"][0]["id"], "Typed the wrong year")
    assert reversed_view["active"] == [] and [h["status"] for h in reversed_view["history"]] == ["RECORDED", "REVERSED"]
    with pytest.raises(BadRequestException, match="already reversed"):
        records.reverse(db, organization.id, first["active"][0]["id"], "again")
    assert db.query(PayrollStatutoryRecord).count() == 2                         # nothing deleted

    with pytest.raises(BadRequestException, match="letter from A to N"):
        records.record(db, organization.id, record_type="UK_P11D_BENEFIT", period_key="2026-27", employee_id=uk.id,
                       data={"section": "Z", "cashEquivalent": 1680})
    records.record(db, organization.id, record_type="UK_P11D_BENEFIT", period_key="2026-27", employee_id=uk.id,
                   data={"section": "f", "description": "Electric car", "cashEquivalent": 1680})
    records.record(db, organization.id, record_type="UK_P11D_BENEFIT", period_key="2026-27", employee_id=uk.id,
                   data={"section": "I", "description": "Private medical", "cashEquivalent": 1350})
    assert len(records.active_records(db, organization.id, "UK_P11D_BENEFIT", "2026-27", uk.id)) == 2

    run = PayrollRun(organization_id=organization.id, period_label="Nov", period_start=date(2026, 11, 8),
                     period_end=date(2026, 11, 21), pay_date=date(2026, 11, 27), status="Paid")
    db.add(run)
    db.commit()
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=ca.id, organization_id=organization.id,
                       employee_name=ca.name, country_code="CA", gross_pay=2400, net_pay=2000))
    db.commit()
    with pytest.raises(BadRequestException, match="reason code"):
        records.record(db, organization.id, record_type="CA_ROE_DETAILS", period_key="2026-11-20", employee_id=ca.id,
                       data={"reasonCode": "X"})
    records.record(db, organization.id, record_type="CA_ROE_DETAILS", period_key="2026-11-20", employee_id=ca.id,
                   data={"serialNumber": "A12345678", "reasonCode": "e", "recall": "NOT_RETURNING",
                         "totalInsurableHours": 2080, "hoursByPeriod": ["80"], "vacationPay": 2496,
                         "comments": "Relocating"})
    roe = _build_ca_t4_template(db, creator, approver, key="CA-ROE-P3", report_type="ROE")
    record = service.generate_uk_employee_report(db, organization.id, roe.id, ca.id, date(2026, 11, 20)).rendered_data
    details = {d["key"]: d["value"] for d in record["formDetails"]}
    assert (details["serial"], details["recall"]) == ("A12345678", "Not returning")
    blocks = {r["block"]: r["entry"] for r in {s["key"]: s for s in record["formSections"]}["block15"]["rows"]}
    assert (blocks["15A"], blocks["16"], blocks["17A"], blocks["18"]) == ("2,080", "E – Quit", "$2,496.00", "Relocating")

    with pytest.raises(BadRequestException, match="cannot be in the future"):
        records.record(db, organization.id, record_type="CA_REMITTANCE_PAYMENT", period_key="2026-11",
                       data={"amount": 6211.22, "paidDate": "2099-01-01"})
    paid = records.record(db, organization.id, record_type="CA_REMITTANCE_PAYMENT", period_key="2026-11",
                          data={"amount": 6211.22, "paidDate": "2026-12-14", "confirmationNumber": "CA-9847"})
    assert paid["active"][0]["employeeId"] is None

    other = Organization(organization_name="Other Org", organization_code="OTHERP3", country="Canada")
    db.add(other)
    db.commit()
    assert records.list_records(db, other.id, "CA_REMITTANCE_PAYMENT", "2026-11")["active"] == []
    with pytest.raises(NotFoundException):
        records.reverse(db, other.id, paid["active"][0]["id"], "not mine")


def test_caribbean_statutory_records_are_monthly_checked_and_reversible(db, organization):
    """Caribbean reports P1 (2026-12-27): DGII / TSS / BRA / NIS / NIB / pension / health payments and the IR-17 and
    NIB arrears items are kept per calendar month, checked, and corrected only by reversal."""
    from app.modules.payroll import statutory_records as records
    from app.modules.payroll.models import PayrollEmployee

    do = PayrollEmployee(organization_id=organization.id, employee_code="DOP1", name="Carlos Pérez", country_code="DO")
    bs = PayrollEmployee(organization_id=organization.id, employee_code="BSP1", name="Marcus Rolle", country_code="BS")
    db.add_all([do, bs])
    db.commit()

    with pytest.raises(BadRequestException, match="written like 2026-11"):
        records.record(db, organization.id, record_type="DO_DGII_PAYMENT", period_key="2026-13",
                       data={"amount": 3486.65, "paidDate": "2026-12-10"})
    with pytest.raises(BadRequestException, match="cannot be in the future"):
        records.record(db, organization.id, record_type="BB_NIS_PAYMENT", period_key="2026-11",
                       data={"amount": 1068.75, "paidDate": "2099-01-01"})
    paid = records.record(db, organization.id, record_type="DO_TSS_PAYMENT_RECORD", period_key="2026-11",
                          data={"amount": "12000", "paidDate": "2026-12-03", "notificationNumber": "N-551"})
    assert paid["active"][0]["data"] == {"amount": 12000.0, "paidDate": "2026-12-03", "reference": None,
                                         "notificationNumber": "N-551"}

    item = records.record(db, organization.id, record_type="DO_IR17_ITEM", period_key="2026-11", employee_id=do.id,
                          data={"description": "Company vehicle for personal use", "value": "10000", "ratePct": "27"})
    assert item["active"][0]["data"]["tax"] == 2700.0
    with pytest.raises(BadRequestException, match="is not a"):
        records.record(db, organization.id, record_type="BS_NIB_ARREARS_ITEM", period_key="2026-10",
                       employee_id=do.id, data={"amount": 167.25})
    arrears = records.record(db, organization.id, record_type="BS_NIB_ARREARS_ITEM", period_key="2026-10",
                             employee_id=bs.id, data={"amount": 167.25, "paidWithMonth": "2026-11",
                                                      "treatment": "Borne by the employer"})
    assert arrears["active"][0]["data"]["paidWithMonth"] == "2026-11"

    ky = records.record(db, organization.id, record_type="KY_PENSION_REMITTANCE", period_key="2026-11",
                        data={"amount": 540, "paidDate": "2026-12-14", "allocatedAmount": 540,
                              "acknowledgement": "ACK-77", "acknowledgedDate": "2026-12-16"})
    assert ky["active"][0]["data"]["allocatedAmount"] == 540.0
    reversed_view = records.reverse(db, organization.id, ky["active"][0]["id"], "Wrong month")
    assert reversed_view["active"] == []


def test_ie_hk_ae_payment_records_are_monthly_and_ir56m_payees_are_per_year_of_assessment(db, organization):
    """NZ / IE / HK / AE forms P1 (2027-01-01): Revenue, MPF and GPSSA payments are kept per calendar month; an IR56M
    payee is kept per Hong Kong year of assessment (2026-27), once per payee and kind of payment."""
    from app.modules.payroll import statutory_records as records

    for record_type in ("IE_REVENUE_PAYMENT", "HK_MPF_PAYMENT", "AE_GPSSA_PAYMENT"):
        view = records.record(db, organization.id, record_type=record_type, period_key="2026-11",
                              data={"amount": "7042.14", "paidDate": "2026-12-10", "reference": "R1"})
        assert view["active"][0]["data"] == {"amount": 7042.14, "paidDate": "2026-12-10", "reference": "R1"}
        assert record_type in records.PAYMENT_RECORD_TYPES and records.CARIBBEAN_PAYEES[record_type]
    with pytest.raises(BadRequestException, match="written like 2026-27"):
        records.record(db, organization.id, record_type="HK_IR56M_PAYEE", period_key="2026-11",
                       data={"payeeName": "Lee", "nature": "COMMISSION", "amount": 1})
    with pytest.raises(BadRequestException, match="commission, fees, royalties or other"):
        records.record(db, organization.id, record_type="HK_IR56M_PAYEE", period_key="2026-27",
                       data={"payeeName": "Lee", "nature": "SALARY", "amount": 1})
    payee = {"payeeName": "Lee Siu Ming", "idNumber": "A123456(7)", "nature": "commission", "amount": "48000"}
    view = records.record(db, organization.id, record_type="HK_IR56M_PAYEE", period_key="2026-27", data=payee)
    assert view["active"][0]["data"]["nature"] == "COMMISSION" and view["active"][0]["data"]["amount"] == 48000.0
    assert "hkIr56mNatures" in view["options"]
    with pytest.raises(BadRequestException, match="already has a payment of that kind"):
        records.record(db, organization.id, record_type="HK_IR56M_PAYEE", period_key="2026-27", data=payee)


def test_pr_tt_jm_gy_payment_records_are_monthly_and_the_irs_deposit_names_its_return(db, organization):
    """Caribbean reports 2 P1 (2026-12-28): Hacienda / IRS / BIR / NIBTT / TAJ / GRA / NIS payments are kept per
    calendar month; an IRS deposit says whether it pays Form 941 or Form 940."""
    from app.modules.payroll import statutory_records as records

    for record_type in ("PR_HACIENDA_DEPOSIT", "TT_BIR_PAYMENT", "TT_NIB_PAYMENT", "JM_SO1_PAYMENT", "GY_GRA_PAYMENT",
                        "GY_NIS_PAYMENT"):
        view = records.record(db, organization.id, record_type=record_type, period_key="2026-11",
                              data={"amount": "100.50", "paidDate": "2026-12-10", "reference": "R1"})
        assert view["active"][0]["data"] == {"amount": 100.5, "paidDate": "2026-12-10", "reference": "R1"}
    with pytest.raises(BadRequestException, match="written like 2026-11"):
        records.record(db, organization.id, record_type="JM_SO1_PAYMENT", period_key="2026-Q4",
                       data={"amount": 1, "paidDate": "2026-12-10"})
    with pytest.raises(BadRequestException, match="Form 941 or Form 940"):
        records.record(db, organization.id, record_type="PR_IRS_DEPOSIT", period_key="2026-11",
                       data={"amount": 1, "paidDate": "2026-12-10", "form": "W-2"})
    irs = records.record(db, organization.id, record_type="PR_IRS_DEPOSIT", period_key="2026-11",
                         data={"amount": 282.46, "paidDate": "2026-12-14", "form": "941"})
    assert irs["active"][0]["data"]["form"] == "941" and "prIrsDepositForms" in irs["options"]


def test_uk_p32_p11d_and_canada_t4_summary_pd7a_from_finalized_pay_and_records(db, organization, monkeypatch):
    """Phase 4: P32 and P11D / P11D(b) per UK tax year, the T4 Summary per
    year and PD7A by pay date - finalized payroll only, Québec QPP / QPIP left
    out of CRA totals, recorded payments in box 82, missing values explained."""
    from decimal import Decimal

    from app.modules.payroll import ca_reports, statutory_records as records, uk_reports
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    creator = _make_user(db, "creator_p4@test.example.com")
    approver = _make_user(db, "approver_p4@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS, tax_identifiers=dict(CA_IDS["tax_identifiers"]))

    # ── UK P32 ──
    uk = _uk_employee(db, organization.id, "UKP4", "Priya Sharma", tax_code="1257L")
    _uk_payslip(db, organization.id, uk, date(2026, 4, 27))
    _uk_payslip(db, organization.id, uk, date(2026, 11, 27))
    _uk_payslip(db, organization.id, uk, date(2026, 11, 28), status="Draft", tds=9999)
    p32 = service.generate_uk_p32(db, organization.id, _seed_uk_template(db, "UK_P32", creator, approver).id,
                                  "2026-27", actor_id=creator.id).rendered_data
    months = {s["key"]: s for s in p32["formSections"]}["months"]["rows"]
    assert (months[0]["due"], months[0]["dueDate"]) == (850.0, "2026-05-22")
    assert months[7]["paye"] == 400.0 and months[1]["due"] == 0.0           # Draft ignored; empty months show nil
    assert months[-1]["taxMonth"] == "Total for the year" and months[-1]["due"] == 1700.0
    # Bug 30 (2027-01-01): each month names the runs paid in it (by pay date), and says so.
    assert (months[0]["runs"], months[7]["runs"], months[1]["runs"]) == (
        "2026-04-27 (paid 27 Apr)", "2026-11-27 (paid 27 Nov)", None)
    assert "tax month (6th to 5th) of its pay date" in {s["key"]: s for s in p32["formSections"]}["months"]["note"]
    assert p32["employer"]["employer_paye_reference"] == "123/AB45678" and p32["employerTotals"]["total_paye"] == 800.0
    with pytest.raises(BadRequestException, match="PAYE reference isn't set.*Payroll is not affected"):
        uk_reports.require_paye_reference("P32", {})

    # ── UK P11D / P11D(b) ──
    p11d_template = _seed_uk_template(db, "UK_P11D", creator, approver)
    empty = service.generate_uk_p11d(db, organization.id, p11d_template.id, "2026-27").rendered_data
    assert [w["code"] for w in empty["validation"]] == ["NO_BENEFITS"] and empty["employerTotals"]["class_1a_nic"] == 0
    # Bug 29 (2027-01-01): nothing recorded is "Action needed" with the button to Statutory records, and the form says so.
    assert empty["validation"][0]["fix"] == "records"
    assert {d["key"]: d["value"] for d in empty["formDetails"]}["benefitsRecorded"] == "None recorded for 2026-27"
    for section, amount in (("F", 1680), ("I", 1350)):
        records.record(db, organization.id, record_type="UK_P11D_BENEFIT", period_key="2026-27", employee_id=uk.id,
                       data={"section": section, "description": "Benefit", "cashEquivalent": amount})
    monkeypatch.setattr(service, "calculate_uk_class_1a_1b_charge",
                        lambda db, org, kind, amount, as_of=None: {"eligible": False, "reason": "c1a_benefits_rate not configured",
                                                                    "charge_amount": Decimal("0")})
    missing = service.generate_uk_p11d(db, organization.id, p11d_template.id, "2026-27").rendered_data
    assert [w["code"] for w in missing["validation"]] == ["CLASS_1A_RATE_MISSING"]
    assert missing["employerTotals"]["total_benefits"] == 3030.0 and missing["employerTotals"]["class_1a_nic"] is None
    monkeypatch.setattr(service, "calculate_uk_class_1a_1b_charge",
                        lambda db, org, kind, amount, as_of=None: {"eligible": True, "reason": "",
                                                                    "charge_amount": amount * Decimal("0.15")})
    full = service.generate_uk_p11d(db, organization.id, p11d_template.id, "2026-27").rendered_data
    sections = {s["key"]: s for s in full["formSections"]}
    assert [r["section"] for r in sections["benefits"]["rows"]] == ["F – Cars and car fuel",
                                                                     "I – Private medical treatment or insurance"]
    assert sections["benefits"]["rows"][0]["nino"] == "Q****456C"
    assert {r["key"]: r["value"] for r in sections["p11db"]["rows"]} == {"forms": 1, "totalBenefits": 3030.0,
                                                                         "class1a": 454.5}
    assert {d["key"]: d["value"] for d in full["formDetails"]}["class1aDue"] == "2027-07-22"

    # ── Canada: one Ontario and one Québec employee, paid in January 2026 ──
    def ca_pay(employee, pay_date, status="Approved", **values):
        run = PayrollRun(organization_id=organization.id, period_label=str(pay_date), period_start=pay_date.replace(day=1),
                         period_end=pay_date, pay_date=pay_date, status=status)
        db.add(run)
        db.commit()
        db.add(PayslipItem(payroll_run_id=run.id, employee_id=employee.id, organization_id=organization.id,
                           employee_name=employee.name, country_code="CA", net_pay=0, total_deductions=0, **values))
        db.commit()

    on = PayrollEmployee(organization_id=organization.id, employee_code="CAON", name="Aiden Campbell", country_code="CA",
                         compliance_fields={"province": "ON"})
    qc = PayrollEmployee(organization_id=organization.id, employee_code="CAQC", name="Léa Tremblay", country_code="CA",
                         compliance_fields={"province": "QC"})
    db.add_all([on, qc])
    db.commit()
    ca_pay(on, date(2026, 1, 15), gross_pay=5000, tds=800, social_security=250, employer_social_security=250,
           esi=80, employer_esi=112)
    ca_pay(qc, date(2026, 1, 15), gross_pay=4000, tds=600, federal_income_tax=350, state_income_tax=250,
           social_security=260, employer_social_security=260, esi=20, employer_esi=28)
    ca_pay(on, date(2026, 1, 30), status="Review", gross_pay=9999, tds=9999)
    records.record(db, organization.id, record_type="CA_REMITTANCE_PAYMENT", period_key="2026-01",
                   data={"amount": 2000, "paidDate": "2026-02-13", "confirmationNumber": "CRA-1"})

    t4s_template = service.upsert_report_template(db, ReportTemplateUpsert(
        templateKey="CA-T4-SUMMARY-P4", name="T4 Summary", reportType="CA_T4_SUMMARY", jurisdictionCountry="CA",
        reportingYear="2026", documentScope="AGGREGATE"), actor_id=creator.id)
    totals = service.upsert_report_component(db, t4s_template.id, ReportTemplateComponentUpsert(
        componentKey="totals", label="Totals"), actor_id=creator.id)
    service.upsert_report_field(db, totals.id, ReportTemplateFieldUpsert(
        fieldKey="balance_due", label="Balance due", fieldType="currency", dataSourceKind="PAYSLIP_ITEM",
        sourceColumn="gross_pay"), actor_id=creator.id)
    service.set_report_template_approver(db, t4s_template.id, actor_id=approver.id)
    service.set_report_template_status(db, t4s_template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, t4s_template.id, "Active", actor_id=creator.id)
    summary = service.generate_ca_t4_summary(db, organization.id, t4s_template.id, 2026).rendered_data
    boxes = {r["box"]: r["amount"] for r in {s["key"]: s for s in summary["formSections"]}["boxes"]["rows"]}
    # QC QPP / QPIP out; QC income tax counts only its federal part (350 of 600) - 2026-12-22 specimen fix.
    assert (boxes["14"], boxes["16"], boxes["18"], boxes["22"]) == (9000.0, 250.0, 80.0, 1150.0)
    assert (boxes["80"], boxes["82"], boxes["84"], boxes["86"]) == (1842.0, 2000.0, 158.0, 0.0)
    assert summary["employer"]["balance_due"] == 0.0 and summary["dueDate"] == "2027-03-01"   # 28 Feb 2027 is a Sunday
    assert {d["key"]: d["value"] for d in summary["formDetails"]}["slips"] == "2 (1 ON, 1 QC)"
    t4s_sections = {s["key"]: s for s in summary["formSections"]}
    slips = {r["employee"]: r for r in t4s_sections["slips"]["rows"]}
    assert (slips["Léa Tremblay"]["box16"], slips["Léa Tremblay"]["box18"], slips["Léa Tremblay"]["box22"]) == \
        (0.0, "Not recorded", 350.0)
    assert (slips["Aiden Campbell"]["box22"], slips["Total"]["box22"]) == (800.0, 1150.0)
    recon = {r["item"]: r["amount"] for r in t4s_sections["reconciliation"]["rows"]}
    assert (recon["Employer CPP (incl. CPP2)"], recon["Employer EI"], recon["Difference"]) == (250.0, 112.0, -158.0)
    assert {w["code"] for w in summary["validation"]} == {"QC_EMPLOYEES"}
    with pytest.raises(BadRequestException, match="no finalized Canada payroll paid in 2025"):
        service.generate_ca_t4_summary(db, organization.id, t4s_template.id, 2025)
    with pytest.raises(BadRequestException, match="payroll program account.*Payroll is not affected"):
        ca_reports.require_payroll_account("T4 Summary", {})

    pd7a = service.generate_ca_pd7a(db, organization.id, _build_ca_pd7a_template(db, creator, approver, key="CA-PD7A-P4").id,
                                    date(2026, 1, 1), date(2026, 2, 28)).rendered_data
    assert (pd7a["employer"]["cpp_employee"], pd7a["employer"]["income_tax_withheld"], pd7a["totalRemittance"]) == \
        (250.0, 1150.0, 1842.0)
    pd7a_sections = {s["key"]: s for s in pd7a["formSections"]}
    jan, feb = pd7a_sections["months"]["rows"]
    assert (jan["owed"], jan["paid"], jan["difference"], jan["dueDate"]) == (1842.0, 2000.0, -158.0, "2026-02-16")
    # Specimen page 5: components per pay date (Review run on 30 Jan ignored) and the summary by pay date.
    assert [c[1] for c in pd7a_sections["components"]["columns"]] == ["Component", "2026-01-15", "Total"]
    comp = {r["component"]: r["total"] for r in pd7a_sections["components"]["rows"]}
    assert comp["Income tax withheld – outside Québec (federal + provincial)"] == 800.0
    assert comp["Federal income tax withheld – Québec employees"] == 350.0 and comp["Total"] == 1842.0
    assert [(r["payDate"], r["employees"], r["due"]) for r in pd7a_sections["payDates"]["rows"]] == \
        [("2026-01-15", 2, 1842.0), ("Total", 2, 1842.0)]
    header = {d["key"]: d["value"] for d in pd7a["formDetails"]}
    assert header["dueDate"] == "2026-02-16, 2026-03-16" and "2026-02-13" in header["paid"] and "CRA-1" in header["paid"]
    assert (feb["owed"], feb["paid"]) == (0.0, "Not recorded") and pd7a["validation"] == []


def test_uk_ca_form_pdfs_read_the_stored_report_and_print_the_full_ni_number_or_sin_only_there(db, organization):
    """Phase 6: P60 / P32 / T4 form-style PDFs from the saved report; the full NI
    number / SIN is on the PDF only (the saved report keeps it masked); a
    superseded report still downloads, marked; other report types are refused."""
    import io
    import json
    from types import SimpleNamespace

    from pypdf import PdfReader

    from app.modules.payroll import uk_ca_form_pdf
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    def text_of(report):
        reader = PdfReader(io.BytesIO(uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report)))
        return "\n".join(page.extract_text() or "" for page in reader.pages)

    creator = _make_user(db, "creator_p6@test.example.com")
    approver = _make_user(db, "approver_p6@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS, tax_identifiers=dict(CA_IDS["tax_identifiers"]))
    uk = _uk_employee(db, organization.id, "UKP6", "Priya Sharma", tax_code="1257L")
    _uk_payslip(db, organization.id, uk, date(2026, 4, 27))

    p60 = service.generate_uk_employee_report(db, organization.id, _build_uk_p60_template(db, creator, approver,
                                              key="UK-P60-P6").id, uk.id, date(2027, 4, 5))
    assert "QQ123456C" not in json.dumps(p60.rendered_data)                  # masked in the saved report
    text = text_of(p60)
    for expected in ("P60", "End of year certificate", "Tax year 2026-27", "QQ123456C", "£3,000.00", "Declaration",
                     "Internal working copy - not the HMRC filing"):
        assert expected in text, expected
    # Bugs 29-32 (2027-01-01): the template's own sections are not printed again under the form's.
    assert "Year-to-Date" not in text and "Employee Information" not in text

    p32_template = _seed_uk_template(db, "UK_P32", creator, approver)
    first = service.generate_uk_p32(db, organization.id, p32_template.id, "2026-27")
    service.generate_uk_p32(db, organization.id, p32_template.id, "2026-27")
    db.refresh(first)
    text = text_of(first)
    assert first.status == "Superseded" and "SUPERSEDED" in text
    assert "Employer payment record" in text and "£850.00" in text and "123/AB45678" in text
    assert "Payments Due for the Tax Year" not in text and "Payroll runs included" in text

    ca = PayrollEmployee(organization_id=organization.id, employee_code="CAP6", name="Aiden Campbell", country_code="CA",
                         compliance_fields={"province": "ON", "sin": "046454286"})
    db.add(ca)
    db.commit()
    run = PayrollRun(organization_id=organization.id, period_label="Jan", period_start=date(2026, 1, 1),
                     period_end=date(2026, 1, 31), pay_date=date(2026, 1, 30), status="Approved")
    db.add(run)
    db.commit()
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=ca.id, organization_id=organization.id, employee_name=ca.name,
                       country_code="CA", gross_pay=5000, tds=800, social_security=250, esi=80, net_pay=3870,
                       total_deductions=1130))
    db.commit()
    t4 = service.generate_uk_employee_report(db, organization.id, _build_ca_t4_template(db, creator, approver,
                                             key="CA-T4-P6").id, ca.id, date(2026, 12, 31))
    assert "046454286" not in json.dumps(t4.rendered_data)
    text = text_of(t4)
    for expected in ("T4", "Statement of remuneration paid", "046 454 286", "$5,000.00",
                     "not the CRA / Revenu Québec / Service Canada filing"):
        assert expected in text, expected

    with pytest.raises(BadRequestException, match="not a UK, Canada, Australia, United States or Caribbean form"):
        uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, SimpleNamespace(report_type="FORM_130"))


def test_employer_reference_value_and_canada_id_formats():
    from app.core.jurisdiction import validate_tax_identifiers

    ok, errors = validate_tax_identifiers("Canada", {"bn": "123456789", "payroll_account": "RP0001",
                                                     "rq_id": "1234567890RS0001", "neq": "1234567890"})
    assert errors == [] and len(ok) == 4
    _, errors = validate_tax_identifiers("Canada", {"bn": "12345", "rq_id": "1234567890RP0001"})
    assert {e["key"] for e in errors} == {"bn", "rq_id"}
    ref = service.employer_reference_value
    ids = {"bn": "123456789", "payroll_account": "RP0002", "_legacy_tax_no": "999999999"}
    assert ref("ca_payroll_account_number", ids) == "123456789RP0002"
    assert ref("ca_business_number", ids) == "123456789"
    assert ref("ca_payroll_account_number", {"payroll_account": "RP0002"}) is None     # RP without a BN: incomplete
    assert ref("ca_rq_identification_number", {"_legacy_tax_no": "123456789"}) is None
    assert ref("paye_reference", {"crn": "12345678", "_legacy_tax_no": "12345678"}) is None


def _build_ca_pd7a_template(db, creator, approver, key="CA-PD7A-GEN-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="PD7A", reportType="PD7A",
            jurisdictionCountry="CA", reportingYear="2026",
        ), actor_id=creator.id,
    )
    remittance = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="remittance", label="Remittance"), actor_id=creator.id,
    )
    for field_key, source_column in (
        ("income_tax_withheld", "tds"), ("cpp_employee", "social_security"),
        ("cpp_employer", "employer_social_security"), ("ei_employee", "esi"), ("ei_employer", "employer_esi"),
    ):
        service.upsert_report_field(
            db, remittance.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=field_key, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn=source_column, aggregation="SUM_RUN",
            ), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _make_ca_period_run(db, organization_id, employee_id, period_end, *, tds, cpp_ee, cpp_er, ei_ee, ei_er, status="Approved"):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(
        organization_id=organization_id, period_label=str(period_end),
        period_start=period_end.replace(day=1), period_end=period_end, pay_date=period_end,
        status=status,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
        employee_name="Remittance Employee", country_code="CA",
        gross_pay=8000, tds=tds, social_security=cpp_ee, employer_social_security=cpp_er,
        esi=ei_ee, employer_esi=ei_er, total_deductions=0, net_pay=8000,
    )
    db.add(item)
    db.commit()
    return run, item


def test_generate_ca_pd7a_sums_across_period_runs(db, organization):
    from app.modules.payroll.models import PayrollEmployee

    creator = _make_user(db, "creator_pd7a1@test.example.com")
    approver = _make_user(db, "approver_pd7a1@test.example.com")
    _make_company(db, organization.id, country="CA")
    employee = PayrollEmployee(organization_id=organization.id, employee_code="ECA1", name="Remittance Employee")
    db.add(employee)
    db.commit()
    db.refresh(employee)

    # Inside the January remittance period.
    _make_ca_period_run(db, organization.id, employee.id, date(2026, 1, 15), tds=1200, cpp_ee=396, cpp_er=396, ei_ee=104, ei_er=146)
    _make_ca_period_run(db, organization.id, employee.id, date(2026, 1, 31), tds=1200, cpp_ee=396, cpp_er=396, ei_ee=104, ei_er=146)
    # Outside the period — must NOT be summed in.
    _make_ca_period_run(db, organization.id, employee.id, date(2026, 2, 15), tds=9999, cpp_ee=9999, cpp_er=9999, ei_ee=9999, ei_er=9999)
    # Inside the period but still Draft — must NOT be summed in.
    _make_ca_period_run(db, organization.id, employee.id, date(2026, 1, 20), tds=8888, cpp_ee=8888, cpp_er=8888, ei_ee=8888, ei_er=8888, status="Draft")

    template = _build_ca_pd7a_template(db, creator, approver)
    generated = service.generate_ca_pd7a(
        db, organization.id, template.id, date(2026, 1, 1), date(2026, 1, 31), actor_id=creator.id,
    )
    assert generated.report_type == "PD7A"
    assert generated.payroll_run_id is None
    assert generated.scope_key == "PERIOD:2026-01-01:2026-01-31"
    assert generated.rendered_data["employer"]["income_tax_withheld"] == 2400.0
    assert generated.rendered_data["employer"]["cpp_employee"] == 792.0
    assert generated.rendered_data["employer"]["cpp_employer"] == 792.0
    assert generated.rendered_data["employer"]["ei_employee"] == 208.0
    assert generated.rendered_data["employer"]["ei_employer"] == 292.0
    assert generated.rendered_data["employeeCount"] == 1
    assert generated.rendered_data["totalRemittance"] == 2400.0 + 792.0 + 792.0 + 208.0 + 292.0


def test_generate_ca_pd7a_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_pd7a2@test.example.com")
    approver = _make_user(db, "approver_pd7a2@test.example.com")
    _make_company(db, organization.id, country="CA")
    template = _build_template(db, creator, approver, country="CA", version="12.0")  # TDS, not PD7A
    with pytest.raises(BadRequestException):
        service.generate_ca_pd7a(db, organization.id, template.id, date(2026, 1, 1), date(2026, 1, 31))


def test_generate_ca_pd7a_rejects_inverted_date_range(db, organization):
    creator = _make_user(db, "creator_pd7a3@test.example.com")
    approver = _make_user(db, "approver_pd7a3@test.example.com")
    _make_company(db, organization.id, country="CA")
    template = _build_ca_pd7a_template(db, creator, approver, key="CA-PD7A-INVERTED")
    with pytest.raises(BadRequestException):
        service.generate_ca_pd7a(db, organization.id, template.id, date(2026, 1, 31), date(2026, 1, 1))


def test_generate_ca_pd7a_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_pd7a4@test.example.com")
    approver = _make_user(db, "approver_pd7a4@test.example.com")
    _make_company(db, organization.id, country="CA")
    template = _build_ca_pd7a_template(db, creator, approver, key="CA-PD7A-SUPERSEDE")

    first = service.generate_ca_pd7a(db, organization.id, template.id, date(2026, 1, 1), date(2026, 1, 31))
    second = service.generate_ca_pd7a(db, organization.id, template.id, date(2026, 1, 1), date(2026, 1, 31))
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── US: Form W-2 (Production-Readiness Plan Phase 5, 2026-09-15) ────────
# A bespoke generator (not the widened generate_uk_employee_report) — Box 3
# needs a wage-base cap and Box 15-20 are genuinely repeatable per-state/
# per-locality groups, neither of which the generic field mapper expresses.

def _build_us_w2_template(db, creator, approver, key="US-W2-GEN-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="W-2", reportType="W2",
            jurisdictionCountry="US", reportingYear="2026",
            documentScope="PER_EMPLOYEE",
        ), actor_id=creator.id,
    )
    # Real components/fields (same shape as scripts/seed_statutory_report_
    # templates.py's US-W2 entry) — generate_us_w2 walks these to build
    # component_snapshots/values, exactly like generate_india_form_123/
    # generate_ca_pd7a do, so the shared per-employee certificate PDF
    # renderer has real fieldKey/label pairs to render.
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("employer_name", "Employer Name", "name"),
        ("employer_ein", "Employer Identification Number (EIN)", "employer_id"),
        ("employer_address", "Employer Address", "address"),
    ):
        service.upsert_report_field(
            db, employer_info.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="text",
                dataSourceKind="EMPLOYER_PROFILE", sourceColumn=source_column,
            ), actor_id=creator.id,
        )
    employee_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employee_info", label="Employee Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employee_info.id, ReportTemplateFieldUpsert(
            fieldKey="employee_name", label="Employee Name", fieldType="text",
            dataSourceKind="PAYROLL_EMPLOYEE", sourceColumn="name",
        ), actor_id=creator.id,
    )
    wages = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="wages", label="Wages & Federal Tax"), actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("box1_wages", "Box 1 - Wages, Tips, Other Compensation", "gross_pay"),
        ("box2_federal_tax", "Box 2 - Federal Income Tax Withheld", "federal_income_tax"),
    ):
        service.upsert_report_field(
            db, wages.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn=source_column, aggregation="SUM_YTD",
            ), actor_id=creator.id,
        )
    ss_medicare = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="ss_medicare", label="Social Security & Medicare"),
        actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("box3_ss_wages", "Box 3 - Social Security Wages", "gross_pay"),
        ("box4_ss_tax", "Box 4 - Social Security Tax Withheld", "social_security"),
        ("box5_medicare_wages", "Box 5 - Medicare Wages and Tips", "gross_pay"),
        ("box6_medicare_tax", "Box 6 - Medicare Tax Withheld", "medicare"),
    ):
        service.upsert_report_field(
            db, ss_medicare.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn=source_column, aggregation="SUM_YTD",
            ), actor_id=creator.id,
        )
    state_local = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="state_local", label="State & Local"), actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("box14_sdi", "Box 14 - State Disability Insurance", "state_disability_insurance"),
        ("box14_state_program", "Box 14 - State Payroll Programs (e.g. Paid Leave/TDI)", "state_program_deductions"),
        ("box16_state_wages", "Box 16 - State Wages, Tips, etc.", "gross_pay"),
        ("box17_state_tax", "Box 17 - State Income Tax", "state_income_tax"),
        ("box18_local_wages", "Box 18 - Local Wages, Tips, etc.", "gross_pay"),
        ("box19_local_tax", "Box 19 - Local Income Tax", "local_tax"),
    ):
        service.upsert_report_field(
            db, state_local.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn=source_column, aggregation="SUM_YTD",
            ), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _make_us_run_with_payslip(db, organization_id, employee_id, pay_date, *, status="Approved", **overrides):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(
        organization_id=organization_id, period_label=str(pay_date),
        period_start=pay_date.replace(day=1), period_end=pay_date, pay_date=pay_date,
        status=status,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    fields = dict(
        gross_pay=8000, federal_income_tax=800, social_security=496, medicare=116,
        employer_social_security=496, employer_medicare=116,
        state_income_tax=200, local_tax=0, state_disability_insurance=0, state_program_deductions=0,
        work_state="CA", work_locality=None, total_deductions=0, net_pay=8000,
    )
    fields.update(overrides)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
        employee_name="W-2 Employee", country_code="US", **fields,
    )
    db.add(item)
    db.commit()
    return run, item


def _make_us_employee(db, organization_id, code="EUSW2"):
    from app.modules.payroll.models import PayrollEmployee

    employee = PayrollEmployee(
        organization_id=organization_id, employee_code=code, name="W-2 Employee",
        compliance_fields={"ssn": "123-45-6789"},
    )
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def test_generate_us_w2_computes_boxes_from_ytd_payslips(db, organization):
    creator = _make_user(db, "creator_w2a@test.example.com")
    approver = _make_user(db, "approver_w2a@test.example.com")
    company = _make_company(db, organization.id, country="US")
    company.employer_id = "12-3456789"
    db.commit()
    employee = _make_us_employee(db, organization.id)

    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 31))
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 2, 28))

    template = _build_us_w2_template(db, creator, approver)
    generated = service.generate_us_w2(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)

    assert generated.report_type == "W2"
    assert generated.payroll_run_id is None
    assert generated.employee_id == employee.id
    assert generated.scope_key == f"EMPLOYEE:{employee.id}:2026"
    values = generated.rendered_data["employees"][0]["values"]
    assert values["employee_name"] == employee.name
    assert values["employer_name"] == "Acme India Pvt Ltd"
    assert values["employer_ein"] == "12-3456789"
    assert values["box1_wages"] == 16000.0
    assert values["box2_federal_tax"] == 1600.0
    assert values["box3_ss_wages"] == 16000.0  # well under the wage base
    assert values["box4_ss_tax"] == 992.0
    assert values["box5_medicare_wages"] == 16000.0
    assert values["box6_medicare_tax"] == 232.0
    assert values["box17_state_tax"] == 400.0
    assert values["stateLines"] == [{"state": "CA", "employerStateId": None, "stateWages": 16000.0, "stateIncomeTax": 400.0}]
    assert values["localityLines"] == []


def test_generate_us_w2_caps_box3_at_social_security_wage_base(db, organization):
    from app.modules.payroll.hardcoded_defaults import _US_SOCIAL_SECURITY_WAGE_BASE

    creator = _make_user(db, "creator_w2b@test.example.com")
    approver = _make_user(db, "approver_w2b@test.example.com")
    _make_company(db, organization.id, country="US")
    employee = _make_us_employee(db, organization.id, code="EUSW2B")

    high_gross = _US_SOCIAL_SECURITY_WAGE_BASE + Decimal("50000")
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 12, 31), gross_pay=high_gross)

    template = _build_us_w2_template(db, creator, approver, key="US-W2-CAP-TEST")
    generated = service.generate_us_w2(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)
    values = generated.rendered_data["employees"][0]["values"]
    assert values["box3_ss_wages"] == float(_US_SOCIAL_SECURITY_WAGE_BASE)
    assert values["box5_medicare_wages"] == float(high_gross)  # Medicare has no wage-base ceiling


def test_generate_us_w2_handles_multiple_states_as_repeating_groups(db, organization):
    creator = _make_user(db, "creator_w2c@test.example.com")
    approver = _make_user(db, "approver_w2c@test.example.com")
    _make_company(db, organization.id, country="US")
    employee = _make_us_employee(db, organization.id, code="EUSW2C")

    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 3, 31), work_state="CA", gross_pay=6000, state_income_tax=300)
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 9, 30), work_state="NY", gross_pay=7000, state_income_tax=350)

    template = _build_us_w2_template(db, creator, approver, key="US-W2-MULTISTATE-TEST")
    generated = service.generate_us_w2(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)
    values = generated.rendered_data["employees"][0]["values"]
    assert values["stateLines"] == [
        {"state": "CA", "employerStateId": None, "stateWages": 6000.0, "stateIncomeTax": 300.0},
        {"state": "NY", "employerStateId": None, "stateWages": 7000.0, "stateIncomeTax": 350.0},
    ]


def test_generate_us_w2_includes_local_and_box14_lines(db, organization):
    creator = _make_user(db, "creator_w2d@test.example.com")
    approver = _make_user(db, "approver_w2d@test.example.com")
    _make_company(db, organization.id, country="US")
    employee = _make_us_employee(db, organization.id, code="EUSW2D")

    _make_us_run_with_payslip(
        db, organization.id, employee.id, date(2026, 6, 30),
        work_locality="PHILADELPHIA", local_tax=50, state_disability_insurance=120, state_program_deductions=30,
    )

    template = _build_us_w2_template(db, creator, approver, key="US-W2-LOCAL-TEST")
    generated = service.generate_us_w2(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)
    values = generated.rendered_data["employees"][0]["values"]
    assert values["localityLines"] == [{"locality": "PHILADELPHIA", "localityName": "PHILADELPHIA", "localWages": 8000.0,
                                        "localIncomeTax": 50.0}]
    assert values["box14_sdi"] == 120.0
    assert values["box14_state_program"] == 30.0


def test_generate_us_w2_excludes_other_years_non_us_and_unfinalized_runs(db, organization):
    creator = _make_user(db, "creator_w2e@test.example.com")
    approver = _make_user(db, "approver_w2e@test.example.com")
    _make_company(db, organization.id, country="US")
    employee = _make_us_employee(db, organization.id, code="EUSW2E")

    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 6, 30), gross_pay=8000)
    # Outside the tax year — must NOT be summed in.
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2027, 1, 15), gross_pay=9999)
    # Still Draft — must NOT be summed in.
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 7, 31), gross_pay=9999, status="Draft")
    # Wrong country_code snapshot — must NOT be summed in.
    _, other_country_item = _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 8, 31), gross_pay=9999)
    other_country_item.country_code = "IN"
    db.commit()

    template = _build_us_w2_template(db, creator, approver, key="US-W2-EXCLUDE-TEST")
    generated = service.generate_us_w2(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)
    values = generated.rendered_data["employees"][0]["values"]
    assert values["box1_wages"] == 8000.0


def test_generate_us_w2_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_w2f@test.example.com")
    approver = _make_user(db, "approver_w2f@test.example.com")
    _make_company(db, organization.id, country="US")
    employee = _make_us_employee(db, organization.id, code="EUSW2F")
    template = _build_template(db, creator, approver, country="US", version="w2-neg")  # TDS, not W2
    with pytest.raises(BadRequestException):
        service.generate_us_w2(db, organization.id, template.id, employee.id, "2026")


def test_generate_us_w2_rejects_invalid_tax_year(db, organization):
    creator = _make_user(db, "creator_w2g@test.example.com")
    approver = _make_user(db, "approver_w2g@test.example.com")
    _make_company(db, organization.id, country="US")
    employee = _make_us_employee(db, organization.id, code="EUSW2G")
    template = _build_us_w2_template(db, creator, approver, key="US-W2-BADYEAR-TEST")
    with pytest.raises(BadRequestException):
        service.generate_us_w2(db, organization.id, template.id, employee.id, "not-a-year")


def test_us_w2_certificate_pdf_renders_via_shared_renderer(db, organization):
    # The shared per-employee certificate renderer (generate_report_
    # certificate_pdf_bytes) reads templateSnapshot.components/fields to
    # know what to print — this confirms generate_us_w2 actually populates
    # that structure (not just a flat values dict the renderer can't see).
    creator = _make_user(db, "creator_w2i@test.example.com")
    approver = _make_user(db, "approver_w2i@test.example.com")
    company = _make_company(db, organization.id, country="US")
    company.employer_id = "98-7654321"
    db.commit()
    employee = _make_us_employee(db, organization.id, code="EUSW2I")
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 4, 30))

    template = _build_us_w2_template(db, creator, approver, key="US-W2-PDF-TEST")
    generated = service.generate_us_w2(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)

    pdf_bytes = service.generate_report_certificate_pdf_bytes(db, organization.id, generated.id, employee.id)
    assert isinstance(pdf_bytes, (bytes, bytearray))
    assert pdf_bytes[:4] == b"%PDF"
    assert len(pdf_bytes) > 1000


def test_generate_us_w2_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_w2h@test.example.com")
    approver = _make_user(db, "approver_w2h@test.example.com")
    _make_company(db, organization.id, country="US")
    employee = _make_us_employee(db, organization.id, code="EUSW2H")
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 5, 31))

    template = _build_us_w2_template(db, creator, approver, key="US-W2-SUPERSEDE-TEST")
    first = service.generate_us_w2(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)
    second = service.generate_us_w2(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── US: Form 941 (Employer's Quarterly Federal Tax Return, 2026-09-15) ──
# Aggregate/employer-level, a fixed IRS calendar quarter — bespoke
# generator, same reasoning as generate_us_w2.

def _build_us_941_template(db, creator, approver, key="US-941-GEN-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="Form 941", reportType="941",
            jurisdictionCountry="US", reportingYear="2026",
            documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("employer_name", "Employer Name", "name"),
        ("employer_ein", "EIN", "employer_id"),
    ):
        service.upsert_report_field(
            db, employer_info.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="text",
                dataSourceKind="EMPLOYER_PROFILE", sourceColumn=source_column,
            ), actor_id=creator.id,
        )
    wages_tax = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="wages_tax", label="Wages & Federal Tax"), actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("line1_employee_count", "Line 1", "gross_pay"),  # placeholder — value is bespoke-computed, not mapped
        ("line2_wages", "Line 2", "gross_pay"),
        ("line3_federal_tax_withheld", "Line 3", "federal_income_tax"),
    ):
        service.upsert_report_field(
            db, wages_tax.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn=source_column, aggregation="SUM_RUN",
            ), actor_id=creator.id,
        )
    ss_medicare = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="ss_medicare", label="SS & Medicare"), actor_id=creator.id,
    )
    for field_key in ("line5a_ss_wages", "line5a_ss_tax", "line5c_medicare_wages", "line5c_medicare_tax"):
        service.upsert_report_field(
            db, ss_medicare.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=field_key, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn="social_security", aggregation="SUM_RUN",
            ), actor_id=creator.id,
        )
    totals = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="Totals"), actor_id=creator.id,
    )
    for field_key in ("line6_total_taxes_before_adjustments", "line12_total_taxes_after_adjustments_and_credits"):
        service.upsert_report_field(
            db, totals.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=field_key, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds", aggregation="SUM_RUN",
            ), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_generate_us_941_sums_quarter_wages_and_taxes(db, organization):
    creator = _make_user(db, "creator_941a@test.example.com")
    approver = _make_user(db, "approver_941a@test.example.com")
    company = _make_company(db, organization.id, country="US")
    company.employer_id = "11-2223334"
    db.commit()
    employee = _make_us_employee(db, organization.id, code="E941A")

    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 31))
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 2, 28))

    template = _build_us_941_template(db, creator, approver)
    generated = service.generate_us_941(db, organization.id, template.id, 2026, 1, actor_id=creator.id)

    assert generated.report_type == "941"
    assert generated.payroll_run_id is None
    assert generated.employee_id is None
    assert generated.scope_key == "PERIOD:2026-01-01:2026-03-31"
    assert generated.reporting_period == "Q1"
    values = generated.rendered_data["employer"]
    assert values["employer_ein"] == "11-2223334"
    # Line 1 counts employees paid in the pay period that includes 12 March; these runs end in January and February.
    assert values["line1_employee_count"] == 0
    assert values["line2_wages"] == 16000.0
    assert values["line3_federal_tax_withheld"] == 1600.0
    assert values["line5a_ss_wages"] == 16000.0  # the pay contributions were worked out on, under the wage base
    assert values["line5a_ss_tax"] == 992.0 + 992.0  # employee + employer (6.2% each on the same base)
    assert values["line5c_medicare_wages"] == 16000.0
    assert generated.rendered_data["employeeCount"] == 1


def test_generate_us_941_excludes_other_quarters_and_unfinalized_runs(db, organization):
    creator = _make_user(db, "creator_941b@test.example.com")
    approver = _make_user(db, "approver_941b@test.example.com")
    _make_company(db, organization.id, country="US", employer_id="11-2223334")
    employee = _make_us_employee(db, organization.id, code="E941B")

    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 2, 15), gross_pay=8000)
    # Outside Q1 — must NOT be summed in.
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 4, 15), gross_pay=9999)
    # Still Draft — must NOT be summed in.
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 3, 1), gross_pay=9999, status="Draft")

    template = _build_us_941_template(db, creator, approver, key="US-941-EXCLUDE-TEST")
    generated = service.generate_us_941(db, organization.id, template.id, 2026, 1, actor_id=creator.id)
    assert generated.rendered_data["employer"]["line2_wages"] == 8000.0


def test_generate_us_941_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_941c@test.example.com")
    approver = _make_user(db, "approver_941c@test.example.com")
    _make_company(db, organization.id, country="US")
    template = _build_template(db, creator, approver, country="US", version="941-neg")  # TDS, not 941
    with pytest.raises(BadRequestException):
        service.generate_us_941(db, organization.id, template.id, 2026, 1)


def test_generate_us_941_rejects_invalid_quarter(db, organization):
    creator = _make_user(db, "creator_941d@test.example.com")
    approver = _make_user(db, "approver_941d@test.example.com")
    _make_company(db, organization.id, country="US")
    template = _build_us_941_template(db, creator, approver, key="US-941-BADQ-TEST")
    with pytest.raises(BadRequestException):
        service.generate_us_941(db, organization.id, template.id, 2026, 5)


def _build_us_simple_template(db, creator, approver, report_type, key, components):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(templateKey=key, name=report_type, reportType=report_type, jurisdictionCountry="US",
                                 reportingYear="2026", documentScope="AGGREGATE"), actor_id=creator.id)
    for component_key, label in components:
        component = service.upsert_report_component(
            db, template.id, ReportTemplateComponentUpsert(componentKey=component_key, label=label), actor_id=creator.id)
        service.upsert_report_field(db, component.id, ReportTemplateFieldUpsert(
            fieldKey="employer_name" if component_key == "employer_info" else f"{component_key}_total", label=label,
            fieldType="text", dataSourceKind="EMPLOYER_PROFILE", sourceColumn="name"), actor_id=creator.id)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_us_941_lines_additional_medicare_cents_and_deposits(db, organization):
    """US reports P2: Social Security wages stop at the wage base, wages over $200,000 are line 5d, line 7 is the
    rounding left between tax withheld and the statutory rates, line 13 is the recorded 941 deposits."""
    from app.modules.payroll import statutory_records as sr

    creator = _make_user(db, "creator_941f@test.example.com")
    approver = _make_user(db, "approver_941f@test.example.com")
    _make_company(db, organization.id, country="US", employer_id="23-4567890")
    rich = _make_us_employee(db, organization.id, code="E941F")
    # 180,000 in Q1-Q2, then 30,000 in Q3: 4,500 of it is under the 184,500 wage base, 10,000 is over 200,000.
    _make_us_run_with_payslip(db, organization.id, rich.id, date(2026, 6, 30), gross_pay=180000, federal_income_tax=0,
                              social_security=0, medicare=0, employer_social_security=0, employer_medicare=0)
    run, _ = _make_us_run_with_payslip(db, organization.id, rich.id, date(2026, 9, 25), gross_pay=30000,
                                       federal_income_tax=6000, social_security=279.0, medicare=525.0,
                                       employer_social_security=279.0, employer_medicare=435.0)
    run.period_start = date(2026, 9, 1)
    db.commit()
    sr.record(db, organization.id, record_type="US_FEDERAL_DEPOSIT", period_key="2026-Q3",
              data={"form": "941", "amount": "7000", "paidDate": "2026-09-30", "liabilityDate": "2026-09-25"})
    template = _build_us_941_template(db, creator, approver, key="US-941-P2-TEST")
    generated = service.generate_us_941(db, organization.id, template.id, 2026, 3, actor_id=creator.id)

    t = generated.rendered_data["employerTotals"]
    assert t["line1_employee_count"] == 1                       # the September run covers 12 September
    assert t["line5a_ss_wages"] == 4500.0 and t["line5a_ss_tax"] == 558.0
    assert t["line5c_medicare_wages"] == 30000.0 and t["line5c_medicare_tax"] == 870.0
    assert t["line5d_addl_medicare_wages"] == 10000.0 and t["line5d_addl_medicare_tax"] == 90.0
    assert t["line6_total_taxes_before_adjustments"] == 7518.0  # 6,000 + 558 + 870 + 90
    assert t["line7_fractions_of_cents"] == 0.0                 # withheld 6,000 + 558 + 960 = 7,518
    assert t["line12_total_taxes_after_adjustments_and_credits"] == 7518.0
    assert t["line13_total_deposits"] == 7000.0 and t["line14_balance_due"] == 518.0
    assert generated.rendered_data["dueDate"] == "2026-11-02"
    codes = {w["code"] for w in generated.rendered_data["validation"]}
    assert {"DEPOSIT_SCHEDULE_MISSING", "SIGNATORY_MISSING"} <= codes


def test_us_941_refuses_without_an_ein_and_schedule_b_matches_line_12(db, organization):
    from app.modules.payroll import statutory_records as sr

    creator = _make_user(db, "creator_941g@test.example.com")
    approver = _make_user(db, "approver_941g@test.example.com")
    company = _make_company(db, organization.id, country="US")
    employee = _make_us_employee(db, organization.id, code="E941G")
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 7, 10))    # Friday
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 7, 24))    # Friday
    template_941 = _build_us_941_template(db, creator, approver, key="US-941-P2-NOEIN")
    with pytest.raises(BadRequestException, match="EIN"):
        service.generate_us_941(db, organization.id, template_941.id, 2026, 3)

    company.employer_id = "23-4567890"
    company.tax_identifiers = {"deposit_schedule": "SEMIWEEKLY"}
    db.commit()
    sr.record(db, organization.id, record_type="US_FEDERAL_DEPOSIT", period_key="2026-Q3",
              data={"form": "941", "amount": "2024", "paidDate": "2026-07-15", "liabilityDate": "2026-07-10"})
    template_b = _build_us_simple_template(db, creator, approver, "US_941_SCHEDULE_B", "US-941B-P2-TEST",
                                           [("employer_info", "Employer"), ("liabilities", "Liabilities")])
    report = service.generate_us_941_schedule_b(db, organization.id, template_b.id, 2026, 3, actor_id=creator.id)
    data = report.rendered_data
    rows = data["formSections"][0]["rows"]
    # Each payday: 800 income tax + 992 Social Security + 232 Medicare = 2,024.
    assert [r["liability"] for r in rows[:2]] == [2024.0, 2024.0]
    assert rows[0]["depositDue"] == "2026-07-15" and rows[0]["status"] == "Paid on time"
    assert rows[1]["depositDue"] == "2026-07-29" and rows[1]["status"] == "Not recorded"
    assert rows[2]["liability"] == 4048.0
    recon = {r["check"]: r for r in data["formSections"][-1]["rows"]}
    assert recon["Schedule B total = Form 941 line 12"]["result"] == "Matched"
    assert any(w["code"] == "DEPOSIT_NOT_MATCHED" for w in data["validation"])


def test_us_944_943_check_follows_the_irs_notice_and_agricultural_setting(db, organization):
    creator = _make_user(db, "creator_944@test.example.com")
    approver = _make_user(db, "approver_944@test.example.com")
    company = _make_company(db, organization.id, country="US", employer_id="23-4567890")
    template = _build_us_simple_template(db, creator, approver, "US_944_943_CHECK", "US-944-943-TEST",
                                         [("employer_info", "Employer"), ("applicability", "Applicability")])
    report = service.generate_us_944_943_check(db, organization.id, template.id, 2026)
    rows = report.rendered_data["formSections"][0]["rows"]
    assert [r["result"] for r in rows] == ["Not applicable", "Not applicable"]

    company.tax_identifiers = {"form_944_notice_date": "2026-01-15", "agricultural_employer": "YES"}
    db.commit()
    report = service.generate_us_944_943_check(db, organization.id, template.id, 2026)
    rows = report.rendered_data["formSections"][0]["rows"]
    assert rows[0]["result"].startswith("Applies") and rows[1]["result"].startswith("Applies")
    assert {d["key"]: d["value"] for d in report.rendered_data["formDetails"]}["returnFiled"] == "Form 944 (annual)"


def test_generate_us_941_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_941e@test.example.com")
    approver = _make_user(db, "approver_941e@test.example.com")
    _make_company(db, organization.id, country="US", employer_id="11-2223334")
    employee = _make_us_employee(db, organization.id, code="E941E")
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 15))

    template = _build_us_941_template(db, creator, approver, key="US-941-SUPERSEDE-TEST")
    first = service.generate_us_941(db, organization.id, template.id, 2026, 1, actor_id=creator.id)
    second = service.generate_us_941(db, organization.id, template.id, 2026, 1, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── US: Form 940 (Employer's Annual FUTA Tax Return, 2026-09-15) ────────
# Aggregate/employer-level, calendar year — bespoke generator; the
# taxable-wages figure independently recomputes the real $7,000/employee/
# year FUTA wage-base cap rather than deriving it from tax (see
# generate_us_940's own docstring for why).

def _build_us_940_template(db, creator, approver, key="US-940-GEN-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="Form 940", reportType="940",
            jurisdictionCountry="US", reportingYear="2026",
            documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("employer_name", "Employer Name", "name"),
        ("employer_ein", "EIN", "employer_id"),
    ):
        service.upsert_report_field(
            db, employer_info.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="text",
                dataSourceKind="EMPLOYER_PROFILE", sourceColumn=source_column,
            ), actor_id=creator.id,
        )
    futa = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="futa", label="FUTA Wages & Tax"), actor_id=creator.id,
    )
    for field_key in ("total_payments", "futa_taxable_wages", "futa_tax_due", "employee_count"):
        service.upsert_report_field(
            db, futa.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=field_key, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn="gross_pay", aggregation="SUM_RUN",
            ), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_generate_us_940_caps_futa_wages_per_employee(db, organization):
    from app.modules.payroll.hardcoded_defaults import _US_FUTA_WAGE_BASE

    creator = _make_user(db, "creator_940a@test.example.com")
    approver = _make_user(db, "approver_940a@test.example.com")
    company = _make_company(db, organization.id, country="US")
    company.employer_id = "22-3334445"
    db.commit()
    employee = _make_us_employee(db, organization.id, code="E940A")

    high_gross = _US_FUTA_WAGE_BASE + Decimal("3000")
    _make_us_run_with_payslip(
        db, organization.id, employee.id, date(2026, 3, 31),
        gross_pay=high_gross, employer_futa=float(_US_FUTA_WAGE_BASE * Decimal("0.006")),
    )

    template = _build_us_940_template(db, creator, approver)
    generated = service.generate_us_940(db, organization.id, template.id, 2026, actor_id=creator.id)

    assert generated.report_type == "940"
    assert generated.payroll_run_id is None
    assert generated.employee_id is None
    assert generated.scope_key == "PERIOD:2026-01-01:2026-12-31"
    values = generated.rendered_data["employer"]
    assert values["employer_ein"] == "22-3334445"
    assert values["total_payments"] == float(high_gross)
    assert values["futa_taxable_wages"] == float(_US_FUTA_WAGE_BASE)  # capped, not the full high_gross
    assert values["employee_count"] == 1


def test_generate_us_940_sums_multiple_employees(db, organization):
    creator = _make_user(db, "creator_940b@test.example.com")
    approver = _make_user(db, "approver_940b@test.example.com")
    _make_company(db, organization.id, country="US", employer_id="22-3334445")
    emp1 = _make_us_employee(db, organization.id, code="E940B1")
    emp2 = _make_us_employee(db, organization.id, code="E940B2")

    # State unemployment tax paid on both, so the 5.4% credit applies: 11,000 x 0.6% = 66.
    _make_us_run_with_payslip(db, organization.id, emp1.id, date(2026, 6, 30), gross_pay=5000, employer_futa=30,
                              employer_sui=100)
    _make_us_run_with_payslip(db, organization.id, emp2.id, date(2026, 6, 30), gross_pay=6000, employer_futa=36,
                              employer_sui=120)

    template = _build_us_940_template(db, creator, approver, key="US-940-MULTI-TEST")
    generated = service.generate_us_940(db, organization.id, template.id, 2026, actor_id=creator.id)
    values = generated.rendered_data["employer"]
    assert values["total_payments"] == 11000.0
    assert values["futa_tax_due"] == 66.0
    assert values["employee_count"] == 2


def test_generate_us_940_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_940c@test.example.com")
    approver = _make_user(db, "approver_940c@test.example.com")
    _make_company(db, organization.id, country="US")
    template = _build_template(db, creator, approver, country="US", version="940-neg")  # TDS, not 940
    with pytest.raises(BadRequestException):
        service.generate_us_940(db, organization.id, template.id, 2026)


def test_generate_us_940_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_940d@test.example.com")
    approver = _make_user(db, "approver_940d@test.example.com")
    _make_company(db, organization.id, country="US", employer_id="22-3334445")
    employee = _make_us_employee(db, organization.id, code="E940D")
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 5, 31), employer_futa=48)

    template = _build_us_940_template(db, creator, approver, key="US-940-SUPERSEDE-TEST")
    first = service.generate_us_940(db, organization.id, template.id, 2026, actor_id=creator.id)
    second = service.generate_us_940(db, organization.id, template.id, 2026, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


def test_us_940_lines_credit_and_deposits(db, organization):
    """US reports P3: pay with no state unemployment tax gets no credit (line 9), the 940 deposits are line 13, and
    Part 5 splits the year's FUTA tax by quarter."""
    from app.modules.payroll import statutory_records as sr

    creator = _make_user(db, "creator_940e@test.example.com")
    approver = _make_user(db, "approver_940e@test.example.com")
    _make_company(db, organization.id, country="US", employer_id="22-3334445")
    employee = _make_us_employee(db, organization.id, code="E940E")
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 31), gross_pay=5000, employer_futa=300)
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 4, 30), gross_pay=5000, employer_futa=120)
    sr.record(db, organization.id, record_type="US_FEDERAL_DEPOSIT", period_key="2026-Q2",
              data={"form": "940", "amount": "400", "paidDate": "2026-07-31"})
    template = _build_us_940_template(db, creator, approver, key="US-940-P3-TEST")
    generated = service.generate_us_940(db, organization.id, template.id, 2026, actor_id=creator.id)
    t = generated.rendered_data["employerTotals"]
    assert t["total_payments"] == 10000.0 and t["payments_over_wage_base"] == 3000.0
    assert t["futa_taxable_wages"] == 7000.0
    assert t["futa_tax_before_adjustments"] == 42.0 and t["line9_all_wages_excluded"] == 378.0
    assert t["futa_tax_due"] == 420.0 and t["futa_deposits"] == 400.0 and t["balance_due"] == 20.0
    part5 = generated.rendered_data["formSections"][1]["rows"]
    assert [r["liability"] for r in part5] == [300.0, 120.0, 0.0, 0.0, 420.0]
    assert generated.rendered_data["dueDate"] == "2027-02-01"
    assert not any(w["code"] == "FUTA_DIFFERS" for w in generated.rendered_data["validation"])


def test_us_940_credit_reduction_goes_to_schedule_a():
    from types import SimpleNamespace as N
    from app.modules.payroll import us_reports as u

    rows = [(N(id=1, employee_id=1, gross_pay=9000, work_state="CA", employer_sui=50, employer_futa=63), None,
             date(2026, 2, 27)),
            (N(id=2, employee_id=2, gross_pay=4000, work_state="New York", employer_sui=20, employer_futa=36), None,
             date(2026, 2, 27))]
    built = u.form_940(rows, year=2026, futa_pay=lambda i: i.gross_pay, wage_base=7000.0,
                       rates={"futa": 6.0, "credit": 5.4, "creditReduction": 0.9}, deposits=[])
    assert built["line7"] == 11000.0 and built["line8"] == 66.0
    assert built["line11"] == 99.0 and built["line12"] == 165.0
    assert built["states"] == ["CA", "NY"]
    schedule_a = next(s for s in built["formSections"] if s["key"] == "scheduleA")
    assert [(r["state"], r["amount"]) for r in schedule_a["rows"]] == [("California", 63.0), ("New York", 36.0)]


def test_us_state_withholding_return_and_annual_reconciliation(db, organization):
    from app.modules.payroll import statutory_records as sr

    creator = _make_user(db, "creator_stwh@test.example.com")
    approver = _make_user(db, "approver_stwh@test.example.com")
    company = _make_company(db, organization.id, country="US", employer_id="22-3334445")
    company.jurisdiction_state = "PA"
    company.tax_identifiers = {"state_tax_id": "12345678", "other_state_wh_accounts": "NJ=999"}
    db.commit()
    pa = _make_us_employee(db, organization.id, code="ESTWH1")
    ny = _make_us_employee(db, organization.id, code="ESTWH2")
    tx = _make_us_employee(db, organization.id, code="ESTWH3")
    _make_us_run_with_payslip(db, organization.id, pa.id, date(2026, 7, 31), state_income_tax=245.6, work_state="PA")
    _make_us_run_with_payslip(db, organization.id, pa.id, date(2026, 8, 31), state_income_tax=245.6, work_state="PA")
    _make_us_run_with_payslip(db, organization.id, ny.id, date(2026, 8, 31), state_income_tax=400, work_state="New York")
    _make_us_run_with_payslip(db, organization.id, tx.id, date(2026, 8, 31), state_income_tax=0, work_state="TX")
    _make_us_run_with_payslip(db, organization.id, pa.id, date(2026, 2, 27), state_income_tax=245.6, work_state="PA")
    sr.record(db, organization.id, record_type="US_STATE_WH_DEPOSIT", period_key="2026-07",
              data={"state": "PA", "amount": "245.60", "paidDate": "2026-08-14"})
    sr.record(db, organization.id, record_type="US_STATE_WH_DEPOSIT", period_key="2026-08",
              data={"state": "PA", "amount": "245.60", "paidDate": "2026-09-15"})

    quarterly = _build_us_simple_template(db, creator, approver, "US_STATE_WH_RETURN", "US-STWH-Q-TEST",
                                          [("employer_info", "Employer"), ("states", "States")])
    report = service.generate_us_state_wh_return(db, organization.id, quarterly.id, 2026, 3, actor_id=creator.id)
    rows = {r["state"]: r for r in report.rendered_data["formSections"][0]["rows"]}
    assert set(rows) == {"Pennsylvania", "New York", "Total"}           # Texas has no state income tax
    assert rows["Pennsylvania"]["account"] == "12345678"
    assert rows["Pennsylvania"]["withheld"] == 491.2 and rows["Pennsylvania"]["balance"] == 0.0
    assert rows["New York"]["account"] == "Not recorded" and rows["New York"]["balance"] == 400.0
    assert report.rendered_data["dueDate"] == "2026-11-02"            # 31 Oct is a Saturday
    codes = {w["code"] for w in report.rendered_data["validation"]}
    assert {"STATE_ACCOUNT_MISSING", "STATE_DEPOSITS_DIFFER"} <= codes

    annual = _build_us_simple_template(db, creator, approver, "US_STATE_WH_ANNUAL", "US-STWH-Y-TEST",
                                       [("employer_info", "Employer"), ("states", "States")])
    annual.jurisdiction_state = "PA"                                 # a Pennsylvania-only REV-1667 template
    db.commit()
    report = service.generate_us_state_wh_annual(db, organization.id, annual.id, 2026, actor_id=creator.id)
    rows = report.rendered_data["formSections"][0]["rows"]
    assert len(rows) == 1 and rows[0]["state"] == "Pennsylvania" and rows[0]["w2Count"] == 1
    assert (rows[0]["q1"], rows[0]["q3"], rows[0]["withheld"]) == (245.6, 491.2, 736.8)
    assert rows[0]["deposited"] == 491.2 and rows[0]["difference"] == 245.6
    assert "REV-1667" in report.rendered_data["formSections"][0]["note"]
    assert report.rendered_data["dueDate"] == "2027-02-01"


def test_us_pa_local_eit_return_splits_eit_and_lst_by_psd(db, organization):
    """US reports P4: local tax on the payslip is split into earned income tax (pay x the higher of the work
    non-resident and home resident rates) and the local services tax, grouped by the work PSD code."""
    from app.modules.payroll import statutory_records as sr
    from app.modules.payroll.models import LocalityDataset, LocalityRate

    creator = _make_user(db, "creator_eit@test.example.com")
    approver = _make_user(db, "approver_eit@test.example.com")
    company = _make_company(db, organization.id, country="US", employer_id="22-3334445")
    company.tax_identifiers = {"local_psd_code": "700101"}
    db.commit()
    dataset = LocalityDataset(jurisdiction_country="US", jurisdiction_state="PA", version="EIT-TEST", status="Active")
    db.add(dataset)
    db.commit()
    db.add_all([
        LocalityRate(locality_dataset_id=dataset.id, locality_code="700101", locality_type="PSD_EIT_LST",
                     locality_name="Work Borough", resident_rate_pct=Decimal("3.0"), nonresident_rate_pct=Decimal("1.0"),
                     flat_amount=Decimal("52"), tax_collector_id="Keystone Collections Group"),
        LocalityRate(locality_dataset_id=dataset.id, locality_code="060101", locality_type="PSD_EIT_LST",
                     locality_name="Home Township", resident_rate_pct=Decimal("1.5"), nonresident_rate_pct=Decimal("1.0")),
    ])
    db.commit()
    commuter = _make_us_employee(db, organization.id, code="EEIT1")
    commuter.residence_locality = "060101"
    local = _make_us_employee(db, organization.id, code="EEIT2")
    nj = _make_us_employee(db, organization.id, code="EEIT3")
    db.commit()
    _make_us_run_with_payslip(db, organization.id, commuter.id, date(2026, 7, 31), work_state="PA",
                              work_locality="700101", local_tax=124.33)
    _make_us_run_with_payslip(db, organization.id, local.id, date(2026, 7, 31), work_state="PA",
                              work_locality=None, local_tax=244.33)          # falls back to the employer's PSD
    _make_us_run_with_payslip(db, organization.id, nj.id, date(2026, 7, 31), work_state="NJ", local_tax=10)
    sr.record(db, organization.id, record_type="US_LOCAL_TAX_PAYMENT", period_key="2026-Q3",
              data={"psdCode": "700101", "taxType": "BOTH", "amount": "368.66", "paidDate": "2026-08-15"})

    quarterly = _build_us_simple_template(db, creator, approver, "US_LOCAL_EIT_RETURN", "US-EIT-Q-TEST",
                                          [("employer_info", "Employer"), ("psd", "PSD")])
    report = service.generate_us_local_eit_return(db, organization.id, quarterly.id, 2026, 3, actor_id=creator.id)
    data = report.rendered_data
    psd = data["formSections"][0]["rows"][0]
    assert (psd["psd"], psd["locality"], psd["collector"]) == ("700101", "Work Borough", "Keystone Collections Group")
    assert (psd["employees"], psd["eit"], psd["lst"], psd["paid"], psd["balance"]) == (2, 360.0, 8.66, 368.66, 0.0)
    people = {r["residencePsd"]: r for r in data["formSections"][1]["rows"]}
    assert people["060101"]["eit"] == 120.0 and people["Not recorded"]["eit"] == 240.0
    assert people["060101"]["ssn"] == "XXX-XX-6789"
    codes = {w["code"] for w in data["validation"]}
    assert {"OTHER_LOCAL_TAX", "RESIDENCE_PSD_MISSING"} <= codes and "LOCAL_PAYMENTS_DIFFER" not in codes
    assert data["dueDate"] == "2026-11-02"

    annual = _build_us_simple_template(db, creator, approver, "US_LOCAL_EIT_ANNUAL", "US-EIT-Y-TEST",
                                       [("employer_info", "Employer"), ("psd", "PSD")])
    report = service.generate_us_local_eit_annual(db, organization.id, annual.id, 2026, actor_id=creator.id)
    row = report.rendered_data["formSections"][0]["rows"][0]
    assert (row["w2Count"], row["q3"], row["total"], row["difference"]) == (2, 368.66, 368.66, 0.0)
    assert report.rendered_data["dueDate"] == "2027-03-01"          # 28 Feb 2027 is a Sunday


def test_us_w2_boxes_address_box13_and_pretax_warning(db, organization):
    """US reports P5: the W-2 masks the SSN, prints the home address, box 13 retirement plan from the employee,
    the employer's state ID in box 15, and warns that 401(k) elections are not applied by the pay calculation."""
    from app.modules.payroll.models import EmployeePreTaxDeductionElection

    creator = _make_user(db, "creator_w2p5@test.example.com")
    approver = _make_user(db, "approver_w2p5@test.example.com")
    company = _make_company(db, organization.id, country="US", employer_id="12-3456789")
    company.jurisdiction_state = "CA"
    company.tax_identifiers = {"state_tax_id": "123-4567-8"}
    db.commit()
    employee = _make_us_employee(db, organization.id, code="EUSW2P5")
    employee.address_line1, employee.address_town, employee.address_postcode = "1 Main St", "Fresno", "93701"
    employee.compliance_fields = {"ssn": "123-45-6789", "retirement_plan_participant": "true"}
    db.add(EmployeePreTaxDeductionElection(employee_id=employee.id, earning_type="401K", amount=Decimal("500"),
                                           effective_from=date(2026, 1, 1)))
    db.commit()
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 3, 31))
    template = _build_us_w2_template(db, creator, approver, key="US-W2-P5-TEST")
    generated = service.generate_us_w2(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)
    data = generated.rendered_data
    w2 = data["w2Values"]
    assert w2["employee_ssn"] == "XXX-XX-6789" and w2["employee_address"] == "1 Main St, Fresno, 93701"
    assert w2["box13_retirement_plan"] is True and w2["box1_wages"] == w2["box3_ss_wages"] == 8000.0
    assert data["formSections"][1]["rows"][0]["employerStateId"] == "123-4567-8"
    codes = {w["code"] for w in data["validation"]}
    assert "PRETAX_NOT_APPLIED" in codes and "ADDRESS_MISSING" not in codes and "EIN_MISSING" not in codes
    assert data["dueDate"] == "2027-02-01"


def test_us_w3_reconciles_to_941s_and_lists_w2_status(db, organization):
    creator = _make_user(db, "creator_w3@test.example.com")
    approver = _make_user(db, "approver_w3@test.example.com")
    _make_company(db, organization.id, country="US", employer_id="12-3456789")
    first = _make_us_employee(db, organization.id, code="EUSW3A")
    second = _make_us_employee(db, organization.id, code="EUSW3B")
    _make_us_run_with_payslip(db, organization.id, first.id, date(2026, 2, 27))
    _make_us_run_with_payslip(db, organization.id, second.id, date(2026, 8, 31))
    w2_template = _build_us_w2_template(db, creator, approver, key="US-W2-FOR-W3")
    service.generate_us_w2(db, organization.id, w2_template.id, first.id, "2026", actor_id=creator.id)
    w3_template = _build_us_simple_template(db, creator, approver, "W3", "US-W3-TEST",
                                            [("employer_info", "Employer"), ("totals", "Totals")])
    report = service.generate_us_w3(db, organization.id, w3_template.id, 2026, actor_id=creator.id)
    data = report.rendered_data
    assert data["employerTotals"]["w2_count"] == 2 and data["employerTotals"]["box1_wages"] == 16000.0
    recon = {r["check"]: r["result"] for r in data["formSections"][1]["rows"]}
    assert all(v.startswith("Matched") for v in recon.values()), recon
    assert sorted(r["status"] for r in data["formSections"][2]["rows"]) == ["Not produced yet", "Produced"]
    assert any(w["code"] == "W2_NOT_PRODUCED" for w in data["validation"])

    # Pay changes after the W-2 was produced: the W-3 asks for a W-2c, and the W-2c shows the changed boxes.
    _make_us_run_with_payslip(db, organization.id, first.id, date(2026, 11, 30), gross_pay=1000, federal_income_tax=100,
                              social_security=62, medicare=14.5)
    report = service.generate_us_w3(db, organization.id, w3_template.id, 2026, actor_id=creator.id)
    assert any(w["code"] == "W2C_NEEDED" for w in report.rendered_data["validation"])
    w2c_template = _build_us_simple_template(db, creator, approver, "W2C", "US-W2C-TEST",
                                             [("employer_info", "Employer"), ("corrections", "Corrections")])
    w2c = service.generate_us_w2c(db, organization.id, w2c_template.id, first.id, "2026", actor_id=creator.id)
    diffs = {c["key"]: (c["previous"], c["correct"]) for c in w2c.rendered_data["corrections"]}
    assert diffs["box1_wages"] == (8000.0, 9000.0) and diffs["box2_federal_tax"] == (800.0, 900.0)
    with pytest.raises(BadRequestException, match="No W-2 has been produced"):
        service.generate_us_w2c(db, organization.id, w2c_template.id, second.id, "2026")

    w3c_template = _build_us_simple_template(db, creator, approver, "W3C", "US-W3C-TEST",
                                             [("employer_info", "Employer"), ("totals", "Totals")])
    w3c = service.generate_us_w3c(db, organization.id, w3c_template.id, 2026, actor_id=creator.id)
    totals = {r["box"]: r["difference"] for r in w3c.rendered_data["formSections"][0]["rows"]}
    assert totals["Box 1 – Wages, tips, other compensation"] == 1000.0
    assert w3c.rendered_data["employerTotals"]["w2c_count"] == 1


def test_us_w4_record_shows_each_step_and_warns_when_missing(db, organization):
    creator = _make_user(db, "creator_w4@test.example.com")
    approver = _make_user(db, "approver_w4@test.example.com")
    _make_company(db, organization.id, country="US", employer_id="12-3456789")
    employee = _make_us_employee(db, organization.id, code="EUSW4")
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 4, 30))
    template = _build_us_simple_template(db, creator, approver, "W4", "US-W4-TEST",
                                         [("employee_info", "Employee"), ("w4", "W-4")])
    report = service.generate_us_w4_record(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)
    codes = {w["code"] for w in report.rendered_data["validation"]}
    assert {"W4_MISSING", "W4_SIGNED_DATE_MISSING"} <= codes

    employee.w4_filing_status, employee.w4_form_vintage, employee.w4_step2_checkbox = "MARRIED_JOINTLY", "2020", True
    employee.w4_dependents_credit_annual = Decimal("2000")
    employee.compliance_fields = {"ssn": "123-45-6789", "w4_signed_date": "2026-01-05"}
    db.commit()
    report = service.generate_us_w4_record(db, organization.id, template.id, employee.id, "2026", actor_id=creator.id)
    rows = {r["step"]: r["value"] for r in report.rendered_data["formSections"][0]["rows"]}
    assert rows["Step 1(c) – Filing status"] == "Married Jointly" and rows["Step 2 – Multiple jobs or spouse works"] == "Checked"
    assert rows["Step 3 – Dependents credit (yearly)"] == "2,000.00" and rows["Date signed"] == "2026-01-05"
    assert report.rendered_data["formSections"][1]["rows"][1]["value"] == 800.0
    assert report.rendered_data["validation"] == []


def test_us_forms_print_as_form_pdfs_with_the_full_ssn_on_the_pdf_only(db, organization):
    """US reports P6: every US Category A form has a form-style PDF; the SSN stays masked in the report and only the
    PDF prints the full number."""
    from app.modules.payroll import uk_ca_form_pdf

    assert {"941", "US_941_SCHEDULE_B", "US_944_943_CHECK", "940", "US_STATE_WH_RETURN", "US_STATE_WH_ANNUAL",
            "US_LOCAL_EIT_RETURN", "US_LOCAL_EIT_ANNUAL", "W2", "W3", "W2C", "W3C", "W4"} <= set(uk_ca_form_pdf.FORMS)
    creator = _make_user(db, "creator_uspdf@test.example.com")
    approver = _make_user(db, "approver_uspdf@test.example.com")
    _make_company(db, organization.id, country="US", employer_id="12-3456789")
    employee = _make_us_employee(db, organization.id, code="EUSPDF")
    _make_us_run_with_payslip(db, organization.id, employee.id, date(2026, 7, 31))
    w2 = service.generate_us_w2(db, organization.id, _build_us_w2_template(db, creator, approver, key="US-W2-PDF2").id,
                                employee.id, "2026", actor_id=creator.id)
    assert w2.rendered_data["formDetails"][1]["value"] == "XXX-XX-6789"
    assert uk_ca_form_pdf._full_ids(db, organization.id, [employee.id], "ssn") == {employee.id: "123-45-6789"}
    assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, w2)[:4] == b"%PDF"
    f941 = service.generate_us_941(db, organization.id, _build_us_941_template(db, creator, approver, key="US-941-PDF").id,
                                   2026, 3, actor_id=creator.id)
    assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, f941)[:4] == b"%PDF"
    assert uk_ca_form_pdf.filename(f941) == "Form-941-2026.pdf"
    w4 = service.generate_us_w4_record(
        db, organization.id, _build_us_simple_template(db, creator, approver, "W4", "US-W4-PDF",
                                                       [("employee_info", "Employee"), ("w4", "W-4")]).id,
        employee.id, "2026", actor_id=creator.id)
    assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, w4)[:4] == b"%PDF"


# ── UK Bugs 19 / 20 (2026-12-16): FPS / EPS / P45 seeded, PAYE / NIC payment, pension AE, statutory pay, calendar ──

def _seed_uk_template(db, report_type, creator, approver):
    from scripts.seed_statutory_report_templates import _seed_template, _uk_templates

    (definition,) = [t for t in _uk_templates() if t["report_type"] == report_type]
    template = _seed_template(db, country="UK", reporting_year="2026-27", **definition)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _uk_payslip(db, organization_id, employee, pay_date, *, status="Approved", **fields):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(organization_id=organization_id, period_label=str(pay_date), period_start=pay_date.replace(day=1),
                     period_end=pay_date, pay_date=pay_date, status=status)
    db.add(run)
    db.commit()
    values = dict(gross_pay=3000, tds=400, ni_employee=150, employer_ni=280, study_loan_deduction=20,
                  postgrad_loan_deduction=0, total_deductions=570, net_pay=2430)
    values.update(fields)
    item = PayslipItem(payroll_run_id=run.id, employee_id=employee.id, organization_id=organization_id,
                       employee_name=employee.name, country_code="UK", **values)
    db.add(item)
    db.commit()
    return run, item


def _uk_employee(db, organization_id, code, name, **fields):
    from app.modules.payroll.models import PayrollEmployee

    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=name, country_code="UK",
                               compliance_fields={"nino": "QQ123456C"}, **fields)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def test_uk_seeded_templates_pass_the_allow_lists_and_fps_eps_p45_generate(db, organization):
    """Bug 19: FPS, EPS and P45 had generators and RTI XML but were never seeded."""
    from scripts.seed_statutory_report_templates import _uk_templates

    creator = _make_user(db, "creator_ukseed@test.example.com")
    approver = _make_user(db, "approver_ukseed@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS)
    assert [t["report_type"] for t in _uk_templates()] == ["FPS", "EPS", "P45", "UK_PAYE_PAYMENT", "UK_PENSION_AE",
                                                           "UK_STATUTORY_PAY_RECORDS", "UK_P32", "UK_P11D"]
    templates = {t["report_type"]: _seed_uk_template(db, t["report_type"], creator, approver) for t in _uk_templates()}
    assert all(t.status == "Active" and t.jurisdiction_country == "UK" for t in templates.values())

    employee = _uk_employee(db, organization.id, "UKS1", "Oliver Smith", date_of_leaving=date(2026, 9, 30))
    run, _item = _uk_payslip(db, organization.id, employee, date(2026, 8, 31))
    fps = service.generate_report_from_template(db, organization.id, templates["FPS"].id, run.id,
                                                reporting_period=run.period_label, actor_id=creator.id)
    row = fps.rendered_data["employees"][0]["values"]
    assert row["nino"] == "QQ123456C" and row["paye"] == 400.0 and row["ni_employee"] == 150.0
    assert "<FullPaymentSubmission>" in service.generate_rti_xml_bytes(db, organization.id, fps.id).decode("utf-8")

    eps = service.generate_uk_eps(db, organization.id, templates["EPS"].id, "2026-27", "M05", no_employees_paid=True,
                                  actor_id=creator.id)
    assert eps.rendered_data["declaration"]["noEmployeesPaidThisPeriod"] is True

    p45 = service.generate_uk_employee_report(db, organization.id, templates["P45"].id, employee.id, date(2026, 9, 30),
                                              actor_id=creator.id)
    values = p45.rendered_data["employees"][0]["values"]
    assert values["leaving_date"] == "2026-09-30" and values["total_tax_ytd"] == 400.0
    # The PAYE reference, never the Companies House number the old template printed.
    assert values["employer_paye_reference"] == "123/AB45678"


def test_uk_paye_payment_uses_the_tax_month_and_moves_a_weekend_due_date_earlier(db, organization):
    creator = _make_user(db, "creator_ukpay@test.example.com")
    approver = _make_user(db, "approver_ukpay@test.example.com")
    _make_company(db, organization.id, country="UK")
    template = _seed_uk_template(db, "UK_PAYE_PAYMENT", creator, approver)
    a = _uk_employee(db, organization.id, "UKP1", "Oliver Smith")
    b = _uk_employee(db, organization.id, "UKP2", "Amelia Jones")
    _uk_payslip(db, organization.id, a, date(2026, 7, 6))                        # first day of M04 (6 Jul - 5 Aug)
    _uk_payslip(db, organization.id, b, date(2026, 8, 5), tds=600, ni_employee=200, employer_ni=300, study_loan_deduction=0)
    _uk_payslip(db, organization.id, a, date(2026, 8, 6))                        # M05
    _uk_payslip(db, organization.id, b, date(2026, 7, 31), status="Draft")      # not finalized

    report = service.generate_uk_paye_payment(db, organization.id, template.id, "2026-27", 4, actor_id=creator.id)
    due = report.rendered_data["amountDue"]
    assert due["paye"] == 1000.0 and due["niEmployee"] == 350.0 and due["niEmployer"] == 580.0 and due["studentLoan"] == 20.0
    assert due["total"] == 1950.0
    assert report.rendered_data["dueDate"] == "2026-08-21"                       # Sat 22 Aug -> Fri 21 Aug (earlier)
    assert report.rendered_data["period"] == {"taxYear": "2026-27", "taxMonth": 4, "periodStart": "2026-07-06",
                                              "periodEnd": "2026-08-05"}
    assert report.reporting_period == "2026-27:M04"
    with pytest.raises(BadRequestException):
        service.generate_uk_paye_payment(db, organization.id, template.id, "2026", 4, actor_id=creator.id)


def test_uk_statutory_pay_records_list_the_tax_years_claims(db, organization):
    from app.modules.payroll.models import PayrollLeaveRequest

    creator = _make_user(db, "creator_uksp@test.example.com")
    approver = _make_user(db, "approver_uksp@test.example.com")
    _make_company(db, organization.id, country="UK")
    employee = _uk_employee(db, organization.id, "UKSP1", "Amelia Jones")
    for start, end, pay_type, total in ((date(2026, 6, 1), date(2026, 11, 30), "SMP", Decimal("4200.50")),
                                        (date(2027, 3, 1), date(2027, 3, 14), "SPBP", None),
                                        (date(2026, 1, 5), date(2026, 2, 5), "SPP", Decimal("300"))):   # previous tax year
        db.add(PayrollLeaveRequest(organization_id=organization.id, employee_id=employee.id, leave_type="maternity",
                                   start_date=start, end_date=end, status="approved", statutory_pay_type=pay_type,
                                   statutory_pay_total_amount=total, statutory_pay_note=None if total else "insufficient pay history"))
    db.commit()
    report = service.generate_uk_statutory_pay_records(
        db, organization.id, _seed_uk_template(db, "UK_STATUTORY_PAY_RECORDS", creator, approver).id, "2026-27",
        actor_id=creator.id)
    records = report.rendered_data["records"]
    assert [(r["payType"], r["totalAmount"]) for r in records] == [("SMP", 4200.5), ("SPBP", None)]
    assert records[1]["note"] == "insufficient pay history"
    assert report.rendered_data["totalsByPayType"] == {"SMP": 4200.5, "SPBP": 0.0}
    assert report.rendered_data["employerTotals"]["total_records"] == 2
    # Bug 33 (2027-01-01): the records and the totals by pay type are on the form (and its PDF), "Not calculated" not None.
    sections = {s["key"]: s for s in report.rendered_data["formSections"]}
    assert [(r["payType"], r["totalAmount"]) for r in sections["records"]["rows"]] == [
        ("SMP – Statutory Maternity Pay", 4200.5), ("SPBP – Statutory Parental Bereavement Pay", "Not calculated")]
    assert sections["byPayType"]["rows"][-1] == {"payType": "Total", "records": 2, "total": 4200.5}
    assert [w["code"] for w in report.rendered_data["validation"]] == ["NOT_CALCULATED"]
    assert "notes" not in report.rendered_data
    from app.modules.payroll import uk_ca_form_pdf
    assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report).startswith(b"%PDF")


def test_uk_filing_calendar_2026_27_has_the_catalogue_due_dates():
    """Bug 20: no UK due dates were seeded at all. HMRC payments due on a weekend move EARLIER."""
    from scripts.seed_statutory_report_templates import uk_filing_calendar_2026_27

    rows = {(r[0], r[1]): r[3] for r in uk_filing_calendar_2026_27()}
    assert len(rows) == 12 * 2 + 1
    assert rows[("EPS", "M01")] == date(2026, 5, 19) and rows[("UK_PAYE_PAYMENT", "M01")] == date(2026, 5, 22)
    assert rows[("UK_PAYE_PAYMENT", "M04")] == date(2026, 8, 21)                 # Sat 22 Aug -> Fri 21 Aug
    assert rows[("EPS", "M12")] == date(2027, 4, 19) and rows[("UK_PAYE_PAYMENT", "M12")] == date(2027, 4, 22)
    assert rows[("P60", "ANNUAL")] == date(2027, 5, 31)
    assert all(d.weekday() < 5 for (t, _k), d in rows.items() if t == "UK_PAYE_PAYMENT")


# ── France Bugs 24 / 25 (2026-12-16): PAS statement, bulletin de paie, certificat de travail, DSN calendar ──────────

def _seed_fr_template(db, template_key, creator, approver):
    from scripts.seed_statutory_report_templates import _fr_catalogue_templates, _seed_template

    t = _fr_catalogue_templates()[template_key]
    template = _seed_template(db, template_key=template_key, name=t["name"], report_type=t["report_type"], country="FR",
                              reporting_year="2026", document_scope=t["scope"], components=t["components"],
                              description=t["description"])
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _fr_payslip(db, organization_id, employee, pay_date, *, status="Approved", net_imposable="3966.84", pas_base="3966.84",
                withheld="472.05", rate_type="NEUTRAL", rate_pct="11.90"):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(organization_id=organization_id, period_label=str(pay_date), period_start=pay_date.replace(day=1),
                     period_end=pay_date, pay_date=pay_date, status=status)
    db.add(run)
    db.commit()
    item = PayslipItem(payroll_run_id=run.id, employee_id=employee.id, organization_id=organization_id,
                       employee_name=employee.name, country_code="FR", gross_pay=4833.33, tds=float(withheld),
                       net_pay=3357.08, total_deductions=1476.25,
                       fr_calculation_snapshot={"net_imposable": net_imposable, "bases": {"pas": pas_base},
                                                "pas": {"withheld": withheld, "rate_type": rate_type, "rate_pct": rate_pct},
                                                "net_a_payer": "3357.08", "contributions": []})
    db.add(item)
    db.commit()
    return run, item


def _fr_employee(db, organization_id, code, name, **fields):
    from app.modules.payroll.models import PayrollEmployee

    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=name, country_code="FR",
                               compliance_fields={"nir": "185057800608436"}, **fields)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def test_fr_seeded_templates_pass_the_allow_lists(db, organization):
    creator = _make_user(db, "creator_frseed@test.example.com")
    approver = _make_user(db, "approver_frseed@test.example.com")
    for key in ("FR-PAS-MONTHLY", "FR-BULLETIN-DE-PAIE", "FR-CERTIFICAT-DE-TRAVAIL"):
        template = _seed_fr_template(db, key, creator, approver)
        assert template.status == "Active" and template.jurisdiction_country == "FR"


def test_fr_pas_statement_reads_the_frozen_calculation_for_the_month(db, organization):
    creator = _make_user(db, "creator_frpas@test.example.com")
    approver = _make_user(db, "approver_frpas@test.example.com")
    _make_company(db, organization.id, country="FR")
    hugo = _fr_employee(db, organization.id, "FRP1", "Hugo Petit")
    chloe = _fr_employee(db, organization.id, "FRP2", "Chloé Durand")
    _fr_payslip(db, organization.id, hugo, date(2026, 7, 31))
    _fr_payslip(db, organization.id, chloe, date(2026, 7, 31), net_imposable="3800", pas_base="3800", withheld="447.34",
                rate_type="PERSONALIZED", rate_pct="11.77")
    _fr_payslip(db, organization.id, hugo, date(2026, 7, 15), status="Draft")          # not finalized
    _fr_payslip(db, organization.id, hugo, date(2026, 8, 31))                          # next month

    report = service.generate_fr_pas_statement(
        db, organization.id, _seed_fr_template(db, "FR-PAS-MONTHLY", creator, approver).id, 2026, 7, actor_id=creator.id)
    rows = {r["employeeName"]: r for r in report.rendered_data["employeeRows"]}
    assert rows["Hugo Petit"]["pasWithheld"] == 472.05 and rows["Hugo Petit"]["rateType"] == "NEUTRAL"
    assert rows["Chloé Durand"]["ratePct"] == 11.77 and rows["Chloé Durand"]["netImposable"] == 3800.0
    assert report.rendered_data["employerTotals"]["total_pas_withheld"] == round(472.05 + 447.34, 2)
    assert report.rendered_data["dueDate"] == "2026-08-17"                      # Sat 15 Aug -> Mon 17 Aug


def test_fr_certificat_de_travail_needs_a_leaving_date_and_masks_the_nir(db, organization):
    creator = _make_user(db, "creator_frcert@test.example.com")
    approver = _make_user(db, "approver_frcert@test.example.com")
    _make_company(db, organization.id, country="FR")
    template = _seed_fr_template(db, "FR-CERTIFICAT-DE-TRAVAIL", creator, approver)
    still_employed = _fr_employee(db, organization.id, "FRC1", "Zoé Mercier", date_of_joining=date(2024, 10, 7))
    with pytest.raises(BadRequestException, match="no leaving date"):
        service.generate_fr_certificat_travail(db, organization.id, template.id, still_employed.id, actor_id=creator.id)

    left = _fr_employee(db, organization.id, "FRC2", "Hugo Petit", designation="Account Executive",
                        date_of_joining=date(2024, 10, 7), date_of_leaving=date(2026, 11, 30))
    report = service.generate_fr_certificat_travail(db, organization.id, template.id, left.id, actor_id=creator.id)
    assert report.rendered_data["employment"] == {"startDate": "2024-10-07", "endDate": "2026-11-30"}
    assert report.rendered_data["employee"]["jobTitle"] == "Account Executive"
    assert report.rendered_data["employee"]["nir"] == "1**********8436"
    assert "185057800608436" not in str(report.rendered_data)


def test_fr_filing_calendar_2026_has_the_dsn_deadline():
    """Bug 25: no France due dates were seeded at all."""
    from scripts.seed_statutory_report_templates import fr_filing_calendar_2026

    rows = {(r[0], r[1]): (r[2], r[3]) for r in fr_filing_calendar_2026()}
    assert len(rows) == 24
    assert rows[("FR_DSN_SUMMARY", "2026-01")][1] == rows[("FR_PAS_MONTHLY", "2026-01")][1] == date(2026, 2, 16)
    assert rows[("FR_PAS_MONTHLY", "2026-03")][1] == date(2026, 4, 15)
    assert rows[("FR_DSN_SUMMARY", "2026-12")][1] == date(2027, 1, 15)
    assert "the 5th for M5 employers" in rows[("FR_DSN_SUMMARY", "2026-05")][0]
    assert all(d.weekday() < 5 for _label, d in rows.values())



# ── India Forms 130 / 138, TDS deposit ledger and calendar (India Standard
# Prompt, 2026-12-17) ──────────────────────────────────────────────────────

def _in_payslip(db, organization_id, employee_id, pay_date, tds, status="Approved", pan="ABCDE1234F",
                gross=50000, name="Quarter Employee", snapshot=None):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(organization_id=organization_id, period_label=str(pay_date), period_start=pay_date.replace(day=1),
                     period_end=pay_date, pay_date=pay_date, status=status)
    db.add(run)
    db.commit()
    db.refresh(run)
    item = PayslipItem(payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
                       employee_name=name, country_code="IN", pan=pan, gross_pay=gross, tds=tds,
                       surcharge=Decimal("0"), cess=Decimal(str(tds)) * Decimal("0.04") / Decimal("1.04"),
                       total_deductions=0, net_pay=gross, in_calculation_snapshot=snapshot)
    db.add(item)
    db.commit()
    db.refresh(item)
    return run, item


def _in_employee(db, organization_id, code, name=None):
    from app.modules.payroll.models import PayrollEmployee

    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=name or f"Employee {code}",
                               country_code="IN", pan="ABCDE1234F")
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def test_india_form_130_full_year_from_finalized_payslips_kept_per_year(db, organization):
    from app.modules.payroll.models import PayslipRevision

    creator = _make_user(db, "creator_in130full@test.example.com")
    approver = _make_user(db, "approver_in130full@test.example.com")
    _make_company(db, organization.id, country="IN")
    employee = _in_employee(db, organization.id, "IN130", "Meera Iyer")
    snapshot = {"regime": "new", "annualGross": "600000", "standardDeduction": "75000", "taxableIncome": "525000",
                "taxBeforeRebate": "11250", "rebate87a": "11250", "annualTax": "0", "annualSurcharge": "0",
                "annualCess": "0", "annualNetLiability": "0", "projectionMethod": "MONTHLY_GROSS_X12"}
    _in_payslip(db, organization.id, employee.id, date(2026, 4, 30), Decimal("1000"))
    _in_payslip(db, organization.id, employee.id, date(2026, 5, 31), Decimal("1000"))
    _r, cancelled = _in_payslip(db, organization.id, employee.id, date(2026, 6, 30), Decimal("7777"))
    db.add(PayslipRevision(organization_id=organization.id, payslip_id=cancelled.id, action="cancelled",
                           reason="Issued in error"))
    db.commit()
    _in_payslip(db, organization.id, employee.id, date(2026, 6, 30), Decimal("1200"), snapshot=snapshot)
    _in_payslip(db, organization.id, employee.id, date(2026, 7, 31), Decimal("8888"), status="Draft")
    _in_payslip(db, organization.id, employee.id, date(2027, 4, 30), Decimal("500"))   # tax year 2027-28

    template = _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-FULLYEAR")
    first = service.generate_india_form_130(db, organization.id, template.id, employee.id, "2026-27", actor_id=creator.id)
    data = first.rendered_data["employees"][0]
    # Draft run, the cancelled payslip and next year's payslip are all left out.
    assert [m["month"] for m in data["partA"]["monthly"]] == ["2026-04", "2026-05", "2026-06"]
    assert data["values"]["tds"] == 3200.0
    assert data["partA"]["employeePan"] != "ABCDE1234F"          # masked
    assert data["partB"]["taxableIncome"] == 525000.0
    assert data["partB"]["regime"] == "new"
    assert first.rendered_data["reconciliation"]["notDeposited"] == 3200.0   # no challans recorded yet
    assert first.scope_key == f"EMPLOYEE:{employee.id}:2026-27"

    second = service.generate_india_form_130(db, organization.id, template.id, employee.id, "2027-28", actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Generated"          # a new year never supersedes the earlier one
    assert second.rendered_data["employees"][0]["values"]["tds"] == 500.0
    assert second.rendered_data["employees"][0]["partB"] is None
    assert any(v["code"] == "PART_B_NOT_RECORDED" for v in second.rendered_data["validation"])

    third = service.generate_india_form_130(db, organization.id, template.id, employee.id, "2026-27", actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded" and third.status == "Generated"


def test_india_form_130_refuses_missing_tan_pan_or_bad_year(db, organization):
    from app.modules.payroll.models import CompanyComplianceDetails

    creator = _make_user(db, "creator_in130tan@test.example.com")
    approver = _make_user(db, "approver_in130tan@test.example.com")
    company = _make_company(db, organization.id, country="IN")
    employee = _in_employee(db, organization.id, "IN130T")
    _in_payslip(db, organization.id, employee.id, date(2026, 4, 30), Decimal("1000"), pan=None)
    template = _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-TAN")

    with pytest.raises(BadRequestException, match="tax year"):
        service.generate_india_form_130(db, organization.id, template.id, employee.id, "2026-28")
    employee.pan = None
    db.commit()
    with pytest.raises(BadRequestException, match="no PAN"):
        service.generate_india_form_130(db, organization.id, template.id, employee.id, "2026-27")
    company.tax_no = ""
    company.tax_identifiers = {"pan": "ABCDE1234F"}
    db.commit()
    with pytest.raises(BadRequestException, match="TAN is missing"):
        service.generate_india_form_130(db, organization.id, template.id, employee.id, "2026-27")
    company.tax_identifiers = {"tan": "BLRA12345B", "pan": "ABCDE1234F"}
    employee.pan = "ABCDE1234F"
    db.commit()
    generated = service.generate_india_form_130(db, organization.id, template.id, employee.id, "2026-27")
    assert generated.rendered_data["employees"][0]["partA"]["employerTan"] == "BLRA12345B"
    assert db.query(CompanyComplianceDetails).count() == 1


def test_india_form_138_deductee_rows_deposits_reconciliation_and_q4_annexure(db, organization):
    creator = _make_user(db, "creator_in138full@test.example.com")
    approver = _make_user(db, "approver_in138full@test.example.com")
    _make_company(db, organization.id, country="IN")
    asha = _in_employee(db, organization.id, "A138", "Asha")
    ravi = _in_employee(db, organization.id, "R138", "Ravi")
    _in_payslip(db, organization.id, asha.id, date(2026, 10, 31), Decimal("1000"), name="Asha")
    _in_payslip(db, organization.id, ravi.id, date(2026, 10, 31), Decimal("2000"), name="Ravi", pan=None)
    _in_payslip(db, organization.id, asha.id, date(2026, 5, 31), Decimal("700"), name="Asha")   # Q1, annexure only

    service.build_india_tds_liability(db, organization.id, 2026, 10)
    ledger = service.list_india_tds_ledger(db, organization.id, "2026-27")
    october = next(m for m in ledger["months"] if m["periodKey"] == "2026-10")
    service.record_india_tds_challan(db, organization.id, october["id"], bsr_code="0510308", challan_serial="00042",
                                     deposit_date=date(2026, 11, 5), tax_amount=Decimal("2500"))

    template = _build_india_form_138_template(db, creator, approver, key="IN-FORM-138-FULL")
    generated = service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q3", actor_id=creator.id)
    data = generated.rendered_data
    assert generated.reporting_year == "2026-27"
    assert [(r["employeeName"], r["tds"]) for r in data["deducteeRows"]] == [("Asha", 1000.0), ("Ravi", 2000.0)]
    assert data["employer"]["total_tds"] == 3000.0
    assert data["reconciliation"]["deposited"] == 2500.0
    assert data["reconciliation"]["outstanding"] == 500.0
    assert data["challans"][0]["cin"] == "05103080511202600042"
    assert {v["code"] for v in data["validation"]} >= {"PAN_MISSING", "TDS_NOT_FULLY_DEPOSITED"}
    assert data["annexure"] is None

    # Q4 carries the annual salary annexure: every employee paid in the tax year.
    q4 = service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q4")
    annexure = {a["employeeName"]: a["tds"] for a in q4.rendered_data["annexure"]}
    assert annexure == {"Asha": 1700.0, "Ravi": 2000.0}

    q1 = service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q1")
    assert q1.rendered_data["annexure"] is None
    assert q1.rendered_data["reconciliation"]["months"][1]["status"] == "LEDGER_NOT_BUILT"


def test_india_form_130_part_a_certificate_period_quarters_and_challan_rows(db, organization):
    """Sample-PDF Phase 1: certificate no., period with employer (joined mid-year),
    the quarter-wise summary, and the challan-wise table that splits a month's
    deposit across its challans and adds up exactly."""
    creator = _make_user(db, "creator_in130pa@test.example.com")
    approver = _make_user(db, "approver_in130pa@test.example.com")
    company = _make_company(db, organization.id, country="IN")
    company.address = "Plot 42, HITEC City Road, Hyderabad"
    db.commit()
    employee = _in_employee(db, organization.id, "IN130P", "Ravi Reddy")
    employee.designation = "Senior Software Engineer"
    employee.address_line1 = "Flat 302, Green Valley"
    employee.address_town = "Hyderabad"
    employee.date_of_joining = date(2026, 7, 1)
    db.commit()
    _in_payslip(db, organization.id, employee.id, date(2026, 7, 31), Decimal("1000"), name="Ravi Reddy")
    _in_payslip(db, organization.id, employee.id, date(2026, 10, 31), Decimal("1000"), name="Ravi Reddy")
    service.build_india_tds_liability(db, organization.id, 2026, 7)
    july = next(m for m in service.list_india_tds_ledger(db, organization.id, "2026-27")["months"]
                if m["periodKey"] == "2026-07")
    service.record_india_tds_challan(db, organization.id, july["id"], bsr_code="0510308", challan_serial="00162",
                                     deposit_date=date(2026, 8, 6), tax_amount=Decimal("600"))
    service.record_india_tds_challan(db, organization.id, july["id"], bsr_code="0510308", challan_serial="00163",
                                     deposit_date=date(2026, 8, 7), tax_amount=Decimal("400"))

    template = _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-PARTA")
    generated = service.generate_india_form_130(db, organization.id, template.id, employee.id, "2026-27")
    data = generated.rendered_data["employees"][0]
    part_a = data["partA"]
    assert part_a["certificateNo"] == f"{organization.organization_code}/130/2026-27/IN130P"
    assert (part_a["periodFrom"], part_a["periodTo"]) == ("2026-07-01", "2027-03-31")
    quarters = {q["quarter"]: q for q in part_a["quarters"]}
    assert list(quarters) == ["Q1", "Q2", "Q3", "Q4"]
    assert (quarters["Q2"]["tdsDeducted"], quarters["Q2"]["tdsDeposited"]) == (1000.0, 1000.0)
    assert (quarters["Q3"]["tdsDeducted"], quarters["Q3"]["tdsDeposited"]) == (1000.0, 0.0)
    assert quarters["Q1"]["amountPaid"] == 0.0 and quarters["Q2"]["form138ReceiptNo"] is None
    assert [(c["challanSerial"], c["taxDeposited"]) for c in part_a["challans"]] == [("00162", 600.0), ("00163", 400.0)]
    assert data["details"]["employeeCode"] == "IN130P"
    assert data["details"]["designation"] == "Senior Software Engineer"
    assert data["details"]["employeeAddress"] == "Flat 302, Green Valley, Hyderabad"
    assert data["details"]["employerAddress"] == "Plot 42, HITEC City Road, Hyderabad"
    assert data["details"]["taxDepositedInWords"] == "Rupees One Thousand Only"


def test_india_form_138_one_row_per_employee_interest_and_match_status(db, organization):
    creator = _make_user(db, "creator_in138sum@test.example.com")
    approver = _make_user(db, "approver_in138sum@test.example.com")
    company = _make_company(db, organization.id, country="IN")
    company.type = "Private Limited Company"
    db.commit()
    asha = _in_employee(db, organization.id, "SUN-1042", "Asha")
    ravi = _in_employee(db, organization.id, "SUN-1015", "Ravi")
    _in_payslip(db, organization.id, asha.id, date(2026, 10, 31), Decimal("1000"), name="Asha")
    _in_payslip(db, organization.id, asha.id, date(2026, 11, 30), Decimal("1000"), name="Asha")
    _in_payslip(db, organization.id, ravi.id, date(2026, 10, 31), Decimal("2000"), name="Ravi")
    for month in (10, 11):
        service.build_india_tds_liability(db, organization.id, 2026, month)
    months = {m["periodKey"]: m for m in service.list_india_tds_ledger(db, organization.id, "2026-27")["months"]}
    service.record_india_tds_challan(db, organization.id, months["2026-10"]["id"], bsr_code="0510308",
                                     challan_serial="00173", deposit_date=date(2026, 11, 6), tax_amount=Decimal("3000"),
                                     interest=Decimal("50"))
    service.record_india_tds_challan(db, organization.id, months["2026-11"]["id"], bsr_code="0510308",
                                     challan_serial="00096", deposit_date=date(2026, 12, 7), tax_amount=Decimal("1000"))

    template = _build_india_form_138_template(db, creator, approver, key="IN-FORM-138-SUMMARY")
    data = service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q3").rendered_data
    summary = {(s["employeeName"], s["employeeCode"]): (s["tds"], s["payslipCount"]) for s in data["deducteeSummary"]}
    assert summary == {("Asha", "SUN-1042"): (2000.0, 2), ("Ravi", "SUN-1015"): (2000.0, 1)}
    assert len(data["deducteeRows"]) == 3                       # the per-payslip detail stays
    assert data["reconciliation"]["matchStatus"] == "MATCHED"
    assert data["reconciliation"]["difference"] == 0.0
    assert data["reconciliation"]["interestPaid"] == 50.0
    assert data["details"]["deductorCategory"] == "Company (non-government)"
    assert data["details"]["totalTdsInWords"] == "Rupees Four Thousand Only"

    # Nothing deposited for the quarter -> not matched.
    _in_payslip(db, organization.id, ravi.id, date(2026, 12, 31), Decimal("500"), name="Ravi")
    again = service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q3").rendered_data
    assert again["reconciliation"]["matchStatus"] == "NOT_MATCHED"


def test_india_form_settings_blank_by_default_then_shown_once_entered(db, organization):
    """Sample-PDF Phase 2: signatory / place / CIT (TDS) address / category are
    optional company settings. Blank: every form still generates, no warning
    added. Entered: shown on Forms 130 and 138; an explicit category beats the
    one read from the company type; a GSTIN in the main tax number is never the TAN."""
    creator = _make_user(db, "creator_inp2@test.example.com")
    approver = _make_user(db, "approver_inp2@test.example.com")
    company = _make_company(db, organization.id, country="IN")
    company.type = "Private Limited Company"
    company.tax_identifiers = {"tan": "BLRA12345B"}
    db.commit()
    employee = _in_employee(db, organization.id, "INP2", "Asha")
    _in_payslip(db, organization.id, employee.id, date(2026, 10, 31), Decimal("1000"), name="Asha")
    f130 = _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-P2")
    f138 = _build_india_form_138_template(db, creator, approver, key="IN-FORM-138-P2")

    blank = service.generate_india_form_130(db, organization.id, f130.id, employee.id, "2026-27").rendered_data
    details = blank["employees"][0]["details"]
    assert (details["signatoryName"], details["signatoryPlace"], details["citTdsAddress"]) == (None, None, None)
    assert not any("signator" in v["message"].lower() for v in blank["validation"])
    blank138 = service.generate_india_form_138(db, organization.id, f138.id, "2026-27", "Q3").rendered_data
    assert blank138["details"]["deductorCategory"] == "Company (non-government)"   # from the company type

    company.tax_identifiers = {"tan": "BLRA12345B", "signatory_name": "Meena Krishnan, CA",
                               "signatory_designation": "Manager - Payroll", "signatory_place": "Hyderabad",
                               "cit_tds_address": "Aayakar Bhavan, Hyderabad - 500004",
                               "deductor_category": "OTHERS"}
    db.commit()
    filled = service.generate_india_form_130(db, organization.id, f130.id, employee.id, "2026-27").rendered_data
    details = filled["employees"][0]["details"]
    assert details["signatoryName"] == "Meena Krishnan, CA"
    assert details["signatoryDesignation"] == "Manager - Payroll"
    assert details["citTdsAddress"] == "Aayakar Bhavan, Hyderabad - 500004"
    filled138 = service.generate_india_form_138(db, organization.id, f138.id, "2026-27", "Q3").rendered_data
    assert filled138["details"]["deductorCategory"] == "Others"
    assert filled138["details"]["signatoryPlace"] == "Hyderabad"

    # A GSTIN mirrored into the main tax number is not a TAN.
    company.tax_identifiers = {}
    company.tax_no = "36AAACI1234F1Z9"
    db.commit()
    with pytest.raises(BadRequestException, match="TAN is missing"):
        service.generate_india_form_130(db, organization.id, f130.id, employee.id, "2026-27")


def test_india_tax_identifier_schema_tan_and_optional_form_settings():
    from app.core.jurisdiction import primary_tax_value, validate_tax_identifiers

    normalized, errors = validate_tax_identifiers("IN", {
        "tan": "BLRA12345B", "signatory_name": "Meena Krishnan, CA", "signatory_place": "Hyderabad",
        "cit_tds_address": "Aayakar Bhavan, Basheerbagh, Hyderabad - 500004", "deductor_category": "GOVERNMENT",
    })
    assert errors == []
    assert normalized["tan"] == "BLRA12345B" and normalized["deductor_category"] == "GOVERNMENT"
    # Blank settings are simply not stored — nothing is required.
    assert validate_tax_identifiers("IN", {"signatory_name": "", "tan": ""}) == ({}, [])
    _n, errors = validate_tax_identifiers("IN", {"tan": "BLR12345", "signatory_name": "<script>",
                                                  "deductor_category": "PSU"})
    assert {e["key"] for e in errors} == {"tan", "signatory_name", "deductor_category"}
    # A form setting is never mirrored as the organisation's main tax number.
    assert primary_tax_value("IN", {"signatory_name": "Meena Krishnan"}) is None
    assert primary_tax_value("IN", {"tan": "BLRA12345B", "signatory_name": "Meena"}) == "BLRA12345B"


def test_india_deductor_category_maps_only_clear_company_types():
    assert service._india_deductor_category("Private Limited Company") == "Company (non-government)"
    assert service._india_deductor_category("Central Government") == "Government"
    assert service._india_deductor_category("Non-government organisation") is None
    assert service._india_deductor_category("LLP") == "Firm"
    assert service._india_deductor_category("Trust") is None
    assert service._india_deductor_category(None) is None


def test_india_form_138_figures_ignore_template_source_column(db, organization):
    """Presentation only: a Super Admin who points a field at another column changes
    its label / place, never the figure the backend computes."""
    creator = _make_user(db, "creator_in138pres@test.example.com")
    approver = _make_user(db, "approver_in138pres@test.example.com")
    _make_company(db, organization.id, country="IN")
    employee = _in_employee(db, organization.id, "P138")
    _in_payslip(db, organization.id, employee.id, date(2026, 4, 30), Decimal("1000"), gross=90000)
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(templateKey="IN-FORM-138-PRES", name="Form 138", reportType="FORM_138",
                                 jurisdictionCountry="IN", reportingYear="2026-27"), actor_id=creator.id)
    tax = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="tax", label="Tax"), actor_id=creator.id)
    service.upsert_report_field(
        db, tax.id, ReportTemplateFieldUpsert(fieldKey="total_tds", label="Renamed by Super Admin", fieldType="currency",
                                              dataSourceKind="PAYSLIP_ITEM", sourceColumn="gross_pay"),
        actor_id=creator.id)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    generated = service.generate_india_form_138(db, organization.id, template.id, "2026-27", "Q1")
    assert generated.rendered_data["employer"]["total_tds"] == 1000.0
    labels = [f["label"] for c in generated.rendered_data["templateSnapshot"]["components"] for f in c["fields"]]
    assert labels == ["Renamed by Super Admin"]


def test_india_tds_ledger_accrues_once_records_and_reverses_challans(db, organization):
    from app.modules.organizations.models import Organization

    _make_company(db, organization.id, country="IN")
    employee = _in_employee(db, organization.id, "L138")
    _in_payslip(db, organization.id, employee.id, date(2026, 4, 30), Decimal("1000"))
    _in_payslip(db, organization.id, employee.id, date(2026, 4, 30), Decimal("9999"), status="Review")

    first = service.build_india_tds_liability(db, organization.id, 2026, 4)
    again = service.build_india_tds_liability(db, organization.id, 2026, 4)
    assert first["tdsDeducted"] == again["tdsDeducted"] == 1000.0     # never counted twice
    assert first["dueDate"] == "2026-05-07" and first["status"] == "ACCRUED"
    _in_payslip(db, organization.id, employee.id, date(2026, 4, 30), Decimal("500"))   # a late finalized run
    assert service.build_india_tds_liability(db, organization.id, 2026, 4)["tdsDeducted"] == 1500.0

    with pytest.raises(BadRequestException, match="BSR"):
        service.record_india_tds_challan(db, organization.id, first["id"], bsr_code="123", challan_serial="00001",
                                         deposit_date=date(2026, 5, 6), tax_amount=Decimal("100"))
    part = service.record_india_tds_challan(db, organization.id, first["id"], bsr_code="0510308", challan_serial="00001",
                                            deposit_date=date(2026, 5, 9), tax_amount=Decimal("1000"))
    assert part["status"] == "PART_PAID" and part["outstanding"] == 500.0
    assert part["challans"][0]["late"] is True                         # after the 7 May due date
    with pytest.raises(BadRequestException, match="already recorded"):
        service.record_india_tds_challan(db, organization.id, first["id"], bsr_code="0510308", challan_serial="00001",
                                         deposit_date=date(2026, 5, 9), tax_amount=Decimal("1000"))
    reversed_view = service.reverse_india_tds_challan(db, organization.id, part["challans"][0]["id"], "Wrong amount")
    assert reversed_view["deposited"] == 0.0 and reversed_view["status"] == "ACCRUED"
    with pytest.raises(BadRequestException, match="already reversed"):
        service.reverse_india_tds_challan(db, organization.id, part["challans"][0]["id"], "Again")
    paid = service.record_india_tds_challan(db, organization.id, first["id"], bsr_code="0510308", challan_serial="00001",
                                            deposit_date=date(2026, 5, 9), tax_amount=Decimal("1500"))
    assert paid["status"] == "PAID" and paid["outstanding"] == 0.0

    other = Organization(organization_name="Other Org", organization_code="OTHERIN")
    db.add(other)
    db.commit()
    with pytest.raises(NotFoundException):
        service.record_india_tds_challan(db, other.id, first["id"], bsr_code="0510308", challan_serial="00009",
                                         deposit_date=date(2026, 5, 9), tax_amount=Decimal("1"))
    assert service.list_india_tds_ledger(db, other.id, "2026-27")["months"] == []


def test_india_tds_due_dates_follow_rule_218_without_weekend_moves():
    assert service.india_tds_due_date(2026, 4) == date(2026, 5, 7)
    assert service.india_tds_due_date(2026, 12) == date(2027, 1, 7)
    assert service.india_tds_due_date(2027, 3) == date(2027, 4, 30)
    assert service.india_tds_due_date(2026, 5) == date(2026, 6, 7)   # a Sunday, not moved
    assert service.india_fy_bounds("2026-27") == (date(2026, 4, 1), date(2027, 3, 31))
    with pytest.raises(BadRequestException):
        service.india_fy_bounds("2026")


def test_filing_calendar_upsert_saves_payment_date_variation_and_adjustment(db):
    from app.modules.payroll.schemas import FilingCalendarUpsert

    _draft_template(db)
    base = dict(jurisdictionCountry="IN", reportType="FORM_138", reportingYear="2026-27", periodKey="Q3",
                periodLabel="October-December")
    row = service.upsert_filing_calendar_entry(db, FilingCalendarUpsert(
        **base, dueDate=date(2027, 2, 15), paymentDueDate=date(2027, 1, 7), variation="EXTENDED",
        originalDueDate=date(2027, 1, 31), adjustmentSource="CBDT Circular (example)"))
    assert (row.payment_due_date, row.variation) == (date(2027, 1, 7), "EXTENDED")
    assert (row.original_due_date, row.adjustment_source) == (date(2027, 1, 31), "CBDT Circular (example)")
    # A caller that does not send them (an older form, a seed) keeps what is stored.
    again = service.upsert_filing_calendar_entry(db, FilingCalendarUpsert(**base, dueDate=date(2027, 2, 15)))
    assert again.id == row.id and again.payment_due_date == date(2027, 1, 7) and again.original_due_date == date(2027, 1, 31)
    with pytest.raises(BadRequestException, match="original statutory date"):
        service.upsert_filing_calendar_entry(db, FilingCalendarUpsert(**base, dueDate=date(2027, 2, 15),
                                                                      originalDueDate=date(2027, 1, 31)))


def test_india_form_138_filing_receipts_recorded_reversed_and_shown_on_forms(db, organization):
    """Sample-PDF Phase 4: the Form 138 acknowledgement (receipt / token number)
    is recorded per quarter — one REGULAR, then CORRECTIONs; a wrong entry is
    reversed, never edited. Form 130's quarter table shows the original
    statement's receipt number and Form 138 shows its quarter's filing."""
    from datetime import timedelta
    from app.modules.payroll.models import PayrollInForm138Filing

    creator = _make_user(db, "creator_in138f@test.example.com")
    approver = _make_user(db, "approver_in138f@test.example.com")
    _make_company(db, organization.id, country="IN")
    employee = _in_employee(db, organization.id, "IN138F", "Meera")
    _in_payslip(db, organization.id, employee.id, date(2026, 7, 31), Decimal("1000"), name="Meera")

    record = lambda **kw: service.record_india_form138_filing(db, organization.id, **{  # noqa: E731
        "tax_year": "2026-27", "quarter": "Q2", "statement_type": "REGULAR", "receipt_no": "QVBTRK123456789",
        "filing_date": date(2026, 10, 30), **kw})
    with pytest.raises(BadRequestException, match="REGULAR\\) statement for Q2 2026-27 first"):
        record(statement_type="CORRECTION")
    with pytest.raises(BadRequestException, match="6 to 20 letters or digits"):
        record(receipt_no="12-34")
    with pytest.raises(BadRequestException, match="cannot be in the future"):
        record(filing_date=date.today() + timedelta(days=1))
    with pytest.raises(BadRequestException, match="before the quarter starts"):
        record(filing_date=date(2026, 6, 30))

    wrong = record(receipt_no="999999999999999")
    with pytest.raises(BadRequestException, match="already recorded"):
        record()
    wrong_id = wrong["quarters"][1]["regular"]["id"]
    service.reverse_india_form138_filing(db, organization.id, wrong_id, "Typed the wrong token")
    with pytest.raises(BadRequestException, match="already reversed"):
        service.reverse_india_form138_filing(db, organization.id, wrong_id, "again")
    record(quarter="q2", receipt_no="qvbtrk123456789")                       # normalised to upper case
    listing = record(statement_type="CORRECTION", receipt_no="QVBTRK987654321", filing_date=date(2026, 11, 20))
    q2 = listing["quarters"][1]
    assert q2["regular"]["receiptNo"] == "QVBTRK123456789"
    assert [c["receiptNo"] for c in q2["corrections"]] == ["QVBTRK987654321"]
    assert q2["latestReceiptNo"] == "QVBTRK987654321"
    assert len(listing["history"]) == 4                                         # wrong, its reversal, regular, correction
    assert db.query(PayrollInForm138Filing).count() == 4                        # nothing deleted
    with pytest.raises(BadRequestException, match="CORRECTION entries before the original"):
        service.reverse_india_form138_filing(db, organization.id, q2["regular"]["id"], "no")
    # Another organization sees nothing.
    assert all(q["regular"] is None for q in service.list_india_form138_filings(db, organization.id + 999, "2026-27")["quarters"])

    f130 = _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-RCPT")
    quarters = {q["quarter"]: q for q in service.generate_india_form_130(
        db, organization.id, f130.id, employee.id, "2026-27").rendered_data["employees"][0]["partA"]["quarters"]}
    assert quarters["Q2"]["form138ReceiptNo"] == "QVBTRK123456789"              # the original statement's number
    assert quarters["Q1"]["form138ReceiptNo"] is None

    f138 = _build_india_form_138_template(db, creator, approver, key="IN-FORM-138-RCPT")
    data = service.generate_india_form_138(db, organization.id, f138.id, "2026-27", "Q2").rendered_data
    assert data["details"]["originalReceiptNo"] == "QVBTRK123456789"
    assert data["details"]["originalFilingDate"] == "2026-10-30"
    assert [c["receiptNo"] for c in data["filing"]["corrections"]] == ["QVBTRK987654321"]
    q3 = service.generate_india_form_138(db, organization.id, f138.id, "2026-27", "Q3").rendered_data
    assert q3["details"]["originalReceiptNo"] is None and q3["filing"]["regular"] is None   # not filed: blank, no error


def test_india_form_130_part_b_eighteen_lines_from_records_and_recorded_computation(db, organization):
    """Sample-PDF Phase 5: Part B in 18 lines. Lines 1-9 from actual pay and the
    Form 123 / 124 / 122 records, 10-17 as recorded on the payslip (what TDS
    used), 18 = 16 - Part A. Records agreeing with the computation -> no warning;
    a claim approved after the last payroll -> PART_B_DIFFERS, line 10 unchanged.
    No recorded computation -> lines 4-6, 8, 10-16 'not recorded' (None), never 0."""
    from app.modules.payroll.models import EmployeeBenefitValuation, SalaryTdsClaim

    creator = _make_user(db, "creator_in130b@test.example.com")
    approver = _make_user(db, "approver_in130b@test.example.com")
    _make_company(db, organization.id, country="IN")
    ravi = _in_employee(db, organization.id, "IN130B", "Ravi")
    ravi.tax_regime = "old"
    db.add_all([
        EmployeeBenefitValuation(organization_id=organization.id, employee_id=ravi.id, tax_year="2026-27",
                                 benefit_type="CAR", taxable_value=Decimal("48000"), status="Issued"),
        SalaryTdsClaim(organization_id=organization.id, employee_id=ravi.id, tax_year="2026-27",
                       claim_type="HRA_EXEMPTION", claimed_amount=Decimal("312000"), approved_amount=Decimal("240000"),
                       status="Approved"),
        SalaryTdsClaim(organization_id=organization.id, employee_id=ravi.id, tax_year="2026-27",
                       claim_type="SECTION_80C", claimed_amount=Decimal("150000"), status="Approved"),
        SalaryTdsClaim(organization_id=organization.id, employee_id=ravi.id, tax_year="2026-27",
                       claim_type="SECTION_80D", claimed_amount=Decimal("25000"), status="Approved"),
        SalaryTdsClaim(organization_id=organization.id, employee_id=ravi.id, tax_year="2026-27",
                       claim_type="SECTION_80E", claimed_amount=Decimal("9000"), status="Rejected"),
    ])
    db.commit()
    snapshot = {"regime": "old", "projectionMethod": "MONTHLY_GROSS_X12", "annualGross": "1200000",
                "perquisites": "48000", "standardDeduction": "50000", "professionalTaxDeducted": "2400",
                "claimsDeducted": "415000", "employerNpsExempt": "0", "otherIncome": "0", "priorEmployerTds": "0",
                "taxableIncome": "780600", "taxBeforeRebate": "68620", "rebate87a": "0", "annualTax": "68620",
                "annualSurcharge": "0", "annualCess": "2744.80", "annualNetLiability": "71364.80"}
    _in_payslip(db, organization.id, ravi.id, date(2026, 9, 30), Decimal("35000"), gross=600000, name="Ravi")
    _in_payslip(db, organization.id, ravi.id, date(2026, 10, 31), Decimal("35000"), gross=600000, name="Ravi",
                snapshot=snapshot)
    template = _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-PARTB18")

    def generate():
        data = service.generate_india_form_130(db, organization.id, template.id, ravi.id, "2026-27").rendered_data
        return data, data["employees"][0]["partBLines"]

    data, lines = generate()
    main = {l["no"]: l["amount"] for l in lines if not l.get("sub")}
    assert (main["1(a)"], main["1(b)"], main["1(c)"], main["1(d)"]) == (1200000.0, 48000.0, 0.0, 1248000.0)
    assert (main["2"], main["3"], main["4(a)"], main["4(b)"], main["5"], main["6"]) == (
        240000.0, 1008000.0, 50000.0, 2400.0, 52400.0, 955600.0)
    assert (main["7(a)"], main["7(b)"], main["8"], main["9"]) == (0.0, 0.0, 955600.0, 175000.0)
    assert [(l["particulars"], l["amount"]) for l in lines if l.get("sub")] == [("Section 80C", 150000.0),
                                                                              ("Section 80D", 25000.0)]
    assert (main["10"], main["11"], main["13"], main["14"], main["16"], main["17"], main["18"]) == (
        780600.0, 68620.0, 2744.8, 71364.8, 71364.8, 70000.0, 1364.8)
    assert not any(v["code"] == "PART_B_DIFFERS" for v in data["validation"])
    assert (data["employerTotals"]["net_tax_payable"], data["employerTotals"]["tax_payable_or_refundable"]) == (71364.8, 1364.8)

    # A claim approved after the last payroll: records move, the recorded computation does not.
    db.add(SalaryTdsClaim(organization_id=organization.id, employee_id=ravi.id, tax_year="2026-27",
                          claim_type="SECTION_80CCD_1B", claimed_amount=Decimal("50000"), status="Approved"))
    db.commit()
    data, lines = generate()
    main = {l["no"]: l["amount"] for l in lines if not l.get("sub")}
    assert main["9"] == 225000.0 and main["10"] == 780600.0
    assert any(v["code"] == "PART_B_DIFFERS" for v in data["validation"])

    # New regime, no recorded computation anywhere: claims don't apply, tax lines not recorded.
    meera = _in_employee(db, organization.id, "IN130N", "Meera")
    _in_payslip(db, organization.id, meera.id, date(2026, 10, 31), Decimal("1000"), gross=80000, name="Meera")
    data = service.generate_india_form_130(db, organization.id, template.id, meera.id, "2026-27").rendered_data
    main = {l["no"]: l["amount"] for l in data["employees"][0]["partBLines"] if not l.get("sub")}
    assert (main["1(d)"], main["2"], main["9"]) == (80000.0, 0.0, None)
    assert all(main[k] is None for k in ("4(a)", "5", "6", "8", "10", "14", "16", "18"))
    assert main["17"] == 1000.0
    assert not any(v["code"] == "PART_B_DIFFERS" for v in data["validation"])


def test_india_form_pdfs_form_layout_full_pan_and_superseded_still_download(db, organization):
    """Sample-PDF Phase 6: India Forms 130 / 138 as form-style PDFs read from the
    stored report — header band, lettered sections, ₹ Indian grouping with Nil,
    verification and the internal-copy footer. The employee's full PAN is on the
    PDF only (the stored report keeps it masked). A superseded report still
    downloads; another country's report is refused."""
    import io

    from pypdf import PdfReader
    from app.modules.payroll import india_form_pdf
    from app.modules.payroll.models import GeneratedReport
    from app.modules.payroll.india_form_pdf import inr

    assert (inr(148200), inr(0), inr(None), inr(1234567.5), inr(-500)) == (
        "₹ 1,48,200", "Nil", "-", "₹ 12,34,567.50", "(₹ 500)")

    creator = _make_user(db, "creator_inpdf@test.example.com")
    approver = _make_user(db, "approver_inpdf@test.example.com")
    company = _make_company(db, organization.id, country="IN")
    company.tax_identifiers = {**(company.tax_identifiers or {}), "signatory_name": "Lakshmi Rao",
                               "signatory_designation": "Finance Manager", "signatory_place": "Hyderabad"}
    employee = _in_employee(db, organization.id, "INPDF1", "Ravi Kumar")
    employee.pan = "ABCDE1234F"
    db.commit()
    _in_payslip(db, organization.id, employee.id, date(2026, 7, 31), Decimal("148200"), gross=1100000,
                name="Ravi Kumar", pan="ABCDE1234F")

    f130 = _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-PDF")
    first = service.generate_india_form_130(db, organization.id, f130.id, employee.id, "2026-27")
    stored = str(first.rendered_data)
    assert "ABCDE1234F" not in stored                                  # masked everywhere it is stored

    def text_of(report):
        reader = PdfReader(io.BytesIO(india_form_pdf.india_form_pdf_bytes(db, organization.id, report)))
        return "\n".join(page.extract_text() or "" for page in reader.pages)

    text = text_of(first)
    for expected in ("FORM 130", "Replaces Form 16", "2026-27", "ABCDE1234F", "A.", "B.", "Verification",
                     "Lakshmi Rao", "Finance Manager", "Internal working copy", "1,48,200", "Nil"):
        assert expected in text, expected

    service.generate_india_form_130(db, organization.id, f130.id, employee.id, "2026-27")   # supersedes the first
    db.refresh(first)
    assert first.status == "Superseded" and "SUPERSEDED" in text_of(first)

    f138 = _build_india_form_138_template(db, creator, approver, key="IN-FORM-138-PDF")
    q2 = service.generate_india_form_138(db, organization.id, f138.id, "2026-27", "Q2")
    text = text_of(q2)
    for expected in ("FORM 138", "Replaces Form 24Q", "Q2", "Deductee-wise breakup", "ABCDE1234F", "Reconciliation"):
        assert expected in text, expected

    other = GeneratedReport(organization_id=organization.id, report_template_id=f130.id, template_version="1",
                            report_type="P60", status="Generated", rendered_data={})
    with pytest.raises(BadRequestException, match="not an India Form"):
        india_form_pdf.india_form_pdf_bytes(db, organization.id, other)


def test_certificates_zip_of_an_india_form_holds_the_form_pdf_not_the_generic_certificate(db, organization):
    """2026-12-21: the ZIP of a Form 130 held the generic certificate (navy
    banner, template fields only). Each file is now the same form-style PDF as
    "Form PDF": Part A / Part B, verification, the full PAN; named after the
    form. A report with several employees gets one form per employee."""
    import io
    import zipfile
    from types import SimpleNamespace

    from pypdf import PdfReader
    from app.modules.payroll import india_form_pdf
    from app.modules.payroll.router import download_report_certificates_zip

    creator = _make_user(db, "creator_inzip@test.example.com")
    approver = _make_user(db, "approver_inzip@test.example.com")
    _make_company(db, organization.id, country="IN")
    employee = _in_employee(db, organization.id, "INZIP1", "Ravi Kumar")
    employee.pan = "ABCDE1234F"
    db.commit()
    _in_payslip(db, organization.id, employee.id, date(2026, 7, 31), Decimal("148200"), gross=1100000,
                name="Ravi Kumar", pan="ABCDE1234F")
    f130 = _build_india_form_130_template(db, creator, approver, key="IN-FORM-130-ZIP")
    report = service.generate_india_form_130(db, organization.id, f130.id, employee.id, "2026-27")
    user = SimpleNamespace(organization_id=organization.id, id=creator.id)

    def zip_files(generated_report_id):
        import asyncio

        response = download_report_certificates_zip(generated_report_id, None, db, user)

        async def collect():
            return b"".join([chunk async for chunk in response.body_iterator])

        body = asyncio.run(collect())
        archive = zipfile.ZipFile(io.BytesIO(body))
        return {name: "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(archive.read(name))).pages)
                for name in archive.namelist()}

    files = zip_files(report.id)
    assert list(files) == [f"form-130-2026-27-{employee.id}-Ravi_Kumar.pdf"]
    text = files[f"form-130-2026-27-{employee.id}-Ravi_Kumar.pdf"]
    for expected in ("FORM 130", "Replaces Form 16", "ABCDE1234F", "Verification", "Internal working copy"):
        assert expected in text, expected
    assert "Statutory Certificate" not in text                     # not the generic certificate

    # Several employees in one stored report: one form each, each with its own employee.
    other = _in_employee(db, organization.id, "INZIP2", "Meera Shah")
    other.pan = "PQRSX6789K"
    db.commit()
    second = {**report.rendered_data["employees"][0], "employeeId": other.id, "employeeName": "Meera Shah"}
    report.rendered_data = {**report.rendered_data, "employees": [report.rendered_data["employees"][0], second]}
    db.commit()
    files = zip_files(report.id)
    assert sorted(files) == sorted([f"form-130-2026-27-{employee.id}-Ravi_Kumar.pdf",
                                    f"form-130-2026-27-{other.id}-Meera_Shah.pdf"])
    assert "PQRSX6789K" in files[f"form-130-2026-27-{other.id}-Meera_Shah.pdf"]
    assert india_form_pdf.filename(report) == f"form-130-2026-27-{employee.id}.pdf"


# ── Seed: a released template with older sections gets the current ones as a new version (2026-12-21) ──

def _seed_in_form(db, template_key, report_type, components):
    from scripts.seed_statutory_report_templates import _seed_template

    return _seed_template(db, template_key=template_key, name=f"Early {template_key}", report_type=report_type,
                          country="IN", reporting_year="2026-27", document_scope="PER_EMPLOYEE", components=components)


_EARLY_EMPLOYER_ONLY = [("employer_info", "Employer Information", [
    ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None)])]


def _versions(db, template_key):
    from app.modules.payroll.models import ReportTemplate

    return {t.version: t for t in db.query(ReportTemplate).filter(ReportTemplate.template_key == template_key)}


def _component_keys(db, template):
    from app.modules.payroll.models import ReportTemplateComponent

    return [c.component_key for c in db.query(ReportTemplateComponent)
            .filter(ReportTemplateComponent.report_template_id == template.id).order_by(ReportTemplateComponent.sort_order)]


def test_seed_adds_a_new_version_when_a_released_template_has_older_sections(db, capsys):
    """Production's India Form 130 was seeded early (one section) and activated, so a straight re-seed skipped it
    and the current sections never arrived. Now the seed adds v1.1 in Draft with every current section, linked to
    v1.0, which stays exactly as it was; Form 124, missing entirely, is created; re-runs add nothing more."""
    from scripts.seed_statutory_report_templates import _in_catalogue_templates, seed_india

    creator, approver = _make_user(db, "seed-newver-creator@test.example.com"), _make_user(db, "seed-newver-approver@test.example.com")
    current = {t["template_key"]: [c[0] for c in t["components"]] for t in _in_catalogue_templates()}
    old = _seed_in_form(db, "IN-FORM-130", "FORM_130", _EARLY_EMPLOYER_ONLY)
    service.set_report_template_approver(db, old.id, actor_id=approver.id)
    service.set_report_template_status(db, old.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, old.id, "Active", actor_id=creator.id)
    capsys.readouterr()

    seed_india(db)
    out = capsys.readouterr().out
    rows = _versions(db, "IN-FORM-130")
    assert set(rows) == {"1.0", "1.1"}
    v10, v11 = rows["1.0"], rows["1.1"]
    assert (v10.status, v10.approved_by_id, _component_keys(db, v10)) == ("Active", approver.id, ["employer_info"])
    assert (v11.status, v11.approved_by_id, v11.previous_version_id) == ("Draft", None, v10.id)
    assert _component_keys(db, v11) == current["IN-FORM-130"]
    assert "NEW VERSION IN-FORM-130 v1.1 (Draft)" in out and "new version" in v11.change_summary
    f124 = _versions(db, "IN-FORM-124")
    assert set(f124) == {"1.0"} and f124["1.0"].status == "Draft"
    assert _component_keys(db, f124["1.0"]) == current["IN-FORM-124"]

    seed_india(db)                                               # a re-run refreshes the v1.1 Draft, never adds v1.2
    assert set(_versions(db, "IN-FORM-130")) == {"1.0", "1.1"}

    service.set_report_template_status(db, v10.id, "Superseded", actor_id=creator.id)
    service.set_report_template_approver(db, v11.id, actor_id=approver.id)
    service.set_report_template_status(db, v11.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, v11.id, "Active", actor_id=creator.id)
    capsys.readouterr()
    seed_india(db)                                               # released v1.1 already matches: left alone
    assert set(_versions(db, "IN-FORM-130")) == {"1.0", "1.1"}
    assert "SKIP IN-FORM-130 v1.1 — already Active" in capsys.readouterr().out


def test_seed_new_version_leaves_reviewed_retired_and_hand_edited_templates_alone(db, capsys, monkeypatch):
    """A reviewed template, a deliberately retired one (RETIRED_TEMPLATE_KEYS) and a hand-made Draft are never
    re-seeded. A Superseded version with no live version is not "retired": the form would be gone for good, so the
    seed adds the next version in Draft (2026-12-30, Bahamas C10)."""
    from app.modules.payroll.schemas import ReportTemplateUpsert
    from scripts import seed_statutory_report_templates as seed_module
    from scripts.seed_statutory_report_templates import _next_version, seed_india

    assert (_next_version(["1.0"]), _next_version(["1.0", "1.1", "1.9"]), _next_version(["x"])) == ("1.1", "1.10", "1.1")
    creator, approver = _make_user(db, "seed-keep-creator@test.example.com"), _make_user(db, "seed-keep-approver@test.example.com")
    reviewed = _seed_in_form(db, "IN-FORM-123", "FORM_123", _EARLY_EMPLOYER_ONLY)
    service.set_report_template_status(db, reviewed.id, "Review", actor_id=creator.id)
    retired = _seed_in_form(db, "IN-FORM-138", "FORM_138", _EARLY_EMPLOYER_ONLY)
    service.set_report_template_approver(db, retired.id, actor_id=approver.id)
    service.set_report_template_status(db, retired.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, retired.id, "Superseded", actor_id=creator.id)
    orphan = _seed_in_form(db, "IN-FORM-130", "FORM_130", _EARLY_EMPLOYER_ONLY)   # superseded, nothing replaced it
    service.set_report_template_approver(db, orphan.id, actor_id=approver.id)
    service.set_report_template_status(db, orphan.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, orphan.id, "Active", actor_id=creator.id)
    service.set_report_template_status(db, orphan.id, "Superseded", actor_id=creator.id)
    monkeypatch.setattr(seed_module, "RETIRED_TEMPLATE_KEYS", frozenset({"IN-FORM-138"}))
    hand = service.upsert_report_template(db, ReportTemplateUpsert(
        templateKey="IN-FORM-122", name="Hand-made Form 122", reportType="FORM_122", jurisdictionCountry="IN",
        reportingYear="2026-27", version="2.0", documentScope="PER_EMPLOYEE"), actor_id=creator.id)
    capsys.readouterr()

    seed_india(db)
    out = capsys.readouterr().out
    assert set(_versions(db, "IN-FORM-123")) == {"1.0"} and _versions(db, "IN-FORM-123")["1.0"].status == "Review"
    assert set(_versions(db, "IN-FORM-138")) == {"1.0"} and _versions(db, "IN-FORM-138")["1.0"].status == "Superseded"
    assert set(_versions(db, "IN-FORM-122")) == {"2.0"} and _component_keys(db, hand) == []
    assert "SKIP IN-FORM-123 v1.0 — already Review" in out and "SKIP IN-FORM-138 v1.0 — already Superseded" in out
    assert "SKIP IN-FORM-122 v2.0 — a Draft edited by a person" in out
    rows = _versions(db, "IN-FORM-130")                         # the orphan gets v1.1 Draft; v1.0 stays history
    assert set(rows) == {"1.0", "1.1"} and rows["1.0"].status == "Superseded"
    assert (rows["1.1"].status, rows["1.1"].previous_version_id) == ("Draft", orphan.id)
    assert "NEW VERSION IN-FORM-130 v1.1 (Draft) — v1.0 is Superseded with no live version" in out

    seed_india(db)                                               # a re-run refreshes that Draft, never adds v1.2
    assert set(_versions(db, "IN-FORM-130")) == {"1.0", "1.1"}


def test_bs_nib_statement_is_the_only_retired_template():
    """BS-NIB is replaced by BS-C10 (2026-12-17 catalogue); C10 itself must come back when it is superseded alone."""
    from scripts.seed_statutory_report_templates import RETIRED_TEMPLATE_KEYS

    assert RETIRED_TEMPLATE_KEYS == frozenset({"BS-NIB"}) and "BS-C10" not in RETIRED_TEMPLATE_KEYS


def test_seed_one_country_at_a_time_for_the_github_seed_workflow(db, monkeypatch, capsys):
    """GitHub "Seed report templates" workflow: --country IN seeds only India's five forms and dates (Draft),
    --country UK only the UK (with its P11D date, not Canada's), a re-run writes nothing new and an unknown code
    stops with the list of choices."""
    from sqlalchemy.orm import sessionmaker
    from app.modules.payroll.models import ReportTemplate, StatutoryFilingCalendar as FilingCalendarEntry
    from scripts import seed_statutory_report_templates as seed

    monkeypatch.setattr(seed, "SessionLocal", sessionmaker(bind=db.get_bind()))   # never the configured database

    def countries():
        db.expire_all()
        return ({t.jurisdiction_country for t in db.query(ReportTemplate).all()},
                {c.jurisdiction_country for c in db.query(FilingCalendarEntry).all()})

    seed.run_country("in")
    templates, dates = countries()
    assert templates == {"IN"} and dates == {"IN"}
    keys = {t.template_key for t in db.query(ReportTemplate).filter(ReportTemplate.jurisdiction_country == "IN")}
    assert {"IN-FORM-122", "IN-FORM-123", "IN-FORM-124", "IN-FORM-130", "IN-FORM-138"} <= keys
    assert {t.status for t in db.query(ReportTemplate).all()} == {"Draft"}
    counts = (db.query(ReportTemplate).count(), db.query(FilingCalendarEntry).count())

    seed.run_country("IN")                                        # idempotent: nothing added
    assert (db.query(ReportTemplate).count(), db.query(FilingCalendarEntry).count()) == counts

    seed.run_country("UK")
    templates, dates = countries()
    assert templates == {"IN", "UK"} and dates == {"IN", "UK"}  # Canada's PD7A / T4 dates stay out
    assert {"UK-P60", "UK-EPS-FPS-SUMMARY"} <= {t.template_key for t in db.query(ReportTemplate)
                                               .filter(ReportTemplate.jurisdiction_country == "UK")}

    # Canada (2026-12-22): its own button choice, with the specimen-pack templates and the Revenu Québec dates.
    seed.run_country("CA")
    templates, dates = countries()
    assert templates == {"IN", "UK", "CA"} and dates == {"IN", "UK", "CA"}
    ca_keys = {t.template_key for t in db.query(ReportTemplate).filter(ReportTemplate.jurisdiction_country == "CA")}
    assert {"CA-T4", "CA-PD7A", "CA-RQ-RETURN", "CA-RL1-SUMMARY", "CA-CPP-EI-RECON", "CA-T4A", "CA-T4A-SUMMARY",
            "CA-TD1-COMBINED"} <= ca_keys
    ca_dates = db.query(FilingCalendarEntry).filter(FilingCalendarEntry.jurisdiction_country == "CA").all()
    assert len([d for d in ca_dates if d.report_type == "CA_RQ_RETURN"]) == 12
    assert {d.report_type for d in ca_dates} >= {"PD7A", "T4", "CA_T4A", "CA_RL1_SUMMARY"}
    counts = (db.query(ReportTemplate).count(), db.query(FilingCalendarEntry).count())
    seed.run_country("CA")
    assert (db.query(ReportTemplate).count(), db.query(FilingCalendarEntry).count()) == counts

    with pytest.raises(ValueError, match="No seed for country 'XX'"):
        seed.run_country("xx")
    assert "Seeding IN only..." in capsys.readouterr().out


def test_uk_specimen_p60_ni_bands_statutory_pay_and_p45_guidance(db, organization):
    """UK specimen pack: the P60's NI earnings bands come from each payslip against that month's LEL / PT / UEL
    (559 / 1,048 / 4,189), statutory payments read "Nil" when there are none, and the P45 carries the employee guidance."""
    creator = _make_user(db, "creator_ukspec@test.example.com")
    approver = _make_user(db, "approver_ukspec@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS)
    employee = _uk_employee(db, organization.id, "UKSP1", "Oliver Smith", pay_frequency="Monthly")
    _uk_payslip(db, organization.id, employee, date(2026, 7, 31))
    _uk_payslip(db, organization.id, employee, date(2026, 8, 31))
    _uk_payslip(db, organization.id, employee, date(2026, 9, 30), gross_pay=500)        # below the LEL: no band
    p60 = _build_uk_p60_template(db, creator, approver, key="UK-P60-SPEC")
    report = service.generate_uk_employee_report(db, organization.id, p60.id, employee.id, date(2027, 4, 5))
    sections = {s["key"]: s for s in report.rendered_data["formSections"]}
    (ni,) = sections["niContributions"]["rows"]
    assert (ni["atLel"], ni["lelToPt"], ni["ptToUel"]) == (1118.0, 978.0, 3904.0)
    other = {r["key"]: r for r in sections["otherDetails"]["rows"]}
    assert other["statutoryPayments"]["value"] == "Nil"

    p45 = _build_uk_p60_template(db, creator, approver, key="UK-P45-SPEC", report_type="P45")
    leaver = service.generate_uk_employee_report(db, organization.id, p45.id, employee.id, date(2026, 9, 30))
    guidance = [s for s in leaver.rendered_data["formSections"] if s["key"] == "employeeGuidance"]
    assert guidance and guidance[0]["kind"] == "text" and "new employer" in guidance[0]["text"]


def test_uk_specimen_fps_and_pension_schedule_form_pages(db, organization):
    """FPS: masked NI number, taxable pay and tax for the tax year to date; pension schedule: qualifying earnings
    (pay minus the 520 monthly lower limit), rates and a row total, with non-members listed in the note. Both print."""
    import io

    from pypdf import PdfReader

    from app.modules.payroll import uk_ca_form_pdf

    creator = _make_user(db, "creator_ukspec2@test.example.com")
    approver = _make_user(db, "approver_ukspec2@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS)
    templates = {t: _seed_uk_template(db, t, creator, approver) for t in ("FPS", "UK_PENSION_AE")}
    a = _uk_employee(db, organization.id, "UKSP2", "Oliver Smith", pay_frequency="Monthly")
    b = _uk_employee(db, organization.id, "UKSP3", "Amelia Jones", pay_frequency="Monthly")
    a.date_of_birth = date(1988, 4, 9)
    db.commit()
    _uk_payslip(db, organization.id, a, date(2026, 7, 31))
    run, _ = _uk_payslip(db, organization.id, a, date(2026, 8, 31), employee_pension=124, employer_pension=74.4)
    from app.modules.payroll.models import PayslipItem
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=b.id, organization_id=organization.id, employee_name=b.name,
                       country_code="UK", gross_pay=2000, tds=200, total_deductions=200, net_pay=1800))
    db.commit()

    fps = service.generate_report_from_template(db, organization.id, templates["FPS"].id, run.id,
                                                reporting_period=run.period_label, actor_id=creator.id)
    rows = {r["name"]: r for r in fps.rendered_data["formSections"][0]["rows"]}
    assert fps.rendered_data["formSections"][-1]["key"] == "declaration"
    assert rows["Oliver Smith"]["nino"] != "QQ123456C" and rows["Oliver Smith"]["nino"].endswith("6C")
    assert (rows["Oliver Smith"]["taxablePayYtd"], rows["Oliver Smith"]["taxYtd"]) == (6000.0, 800.0)
    assert rows["Oliver Smith"]["studentLoan"] == 20.0 and rows["Oliver Smith"]["niEmployer"] == 280.0
    # Date of birth (2026-12-24): the FPS carries it; blank when it isn't recorded.
    assert rows["Oliver Smith"]["dateOfBirth"] == "1988-04-09" and rows["Amelia Jones"]["dateOfBirth"] is None
    details = {d["key"]: d["value"] for d in fps.rendered_data["formDetails"]}
    assert details["payeReference"] == "123/AB45678" and details["taxMonth"] == "Month 5" and details["employees"] == 2

    pension = service.generate_report_from_template(db, organization.id, templates["UK_PENSION_AE"].id, run.id,
                                                    reporting_period=run.period_label, actor_id=creator.id)
    section = pension.rendered_data["formSections"][0]
    oliver, total = section["rows"]
    assert oliver["qualifyingEarnings"] == 2480.0 and oliver["total"] == 198.4 and oliver["employerPct"] is not None
    assert total["name"] == "Total" and total["total"] == 198.4
    assert "Amelia Jones" in section["note"]

    for report in (fps, pension):
        text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(
            uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report))).pages)
        assert "Oliver Smith" in text and "Internal working copy" in text
        # The employer's PAYE reference moves into the identification; the template's sections are not repeated.
        assert "123/AB45678" in text and "Employer Information" not in text and "Run Totals" not in text


def test_uk_specimen_eps_page_declarations_cis_levy_and_due_date(db, organization):
    """EPS page: PAYE / AO refs, the 19th-after-the-tax-month due date, Employment Allowance eligibility (not for a lone
    director above the Secondary Threshold), CIS deductions, Nil statutory pay, and a levy line. It prints as a form."""
    import io

    from pypdf import PdfReader

    from app.modules.payroll import uk_ca_form_pdf

    creator = _make_user(db, "creator_ukeps@test.example.com")
    approver = _make_user(db, "approver_ukeps@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS)
    template = _seed_uk_template(db, "EPS", creator, approver)
    director = _uk_employee(db, organization.id, "UKE1", "Oliver Smith", is_director=True)
    _uk_payslip(db, organization.id, director, date(2026, 8, 31))

    eps = service.generate_uk_eps(db, organization.id, template.id, "2026-27", "M05", employer_has_claimed_allowance=True,
                                  cis_deductions_suffered=Decimal("125.50"), actor_id=creator.id)
    data = eps.rendered_data
    assert data["declaration"]["cisDeductionsSuffered"] == 125.5
    details = {d["key"]: d["value"] for d in data["formDetails"]}
    assert details["payeReference"] == "123/AB45678" and details["dueDate"] == "2026-09-19"
    rows = {r["key"]: r for s in data["formSections"] for r in s["rows"]}
    assert rows["eligibility"]["value"].startswith("Not eligible") and rows["employmentAllowance"]["value"] == "Yes"
    assert rows["cis"]["value"] == 125.5 and rows["statutoryPay"]["value"] == "Nil" and rows["levy"]["value"]
    assert service._uk_eps_due_date("2026-27", "M12") == date(2027, 4, 19)
    text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(
        uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, eps))).pages)
    assert "Employer declarations" in text and "CIS deductions suffered" in text


def test_uk_specimen_hmrc_payments_and_employment_allowance_on_p32_and_paye_payment(db, organization, monkeypatch):
    """HMRC PAYE payments recorded per tax month show as Paid / Part paid on the P32 and the PAYE / NIC payment page;
    Employment Allowance comes off employer NI month by month up to the cap, only when an EPS claims it."""
    from app.modules.payroll import statutory_records as records, uk_reports

    creator = _make_user(db, "creator_ukpay3@test.example.com")
    approver = _make_user(db, "approver_ukpay3@test.example.com")
    _make_company(db, organization.id, country="UK", **UK_IDS)
    uk = _uk_employee(db, organization.id, "UKPAY3", "Priya Sharma")
    _uk_payslip(db, organization.id, uk, date(2026, 4, 27))                    # M01: due 850, employer NI 280
    _uk_payslip(db, organization.id, uk, date(2026, 5, 27))                    # M02
    records.record(db, organization.id, record_type="UK_PAYE_PAYMENT", period_key="2026-27",
                   data={"taxMonth": "M01", "amount": 850, "paidDate": "2026-05-20", "reference": "123PX00012345"})
    records.record(db, organization.id, record_type="UK_PAYE_PAYMENT", period_key="2026-27",
                   data={"taxMonth": 2, "amount": 100, "paidDate": "2026-06-20"})
    with pytest.raises(BadRequestException, match="tax month"):
        records.record(db, organization.id, record_type="UK_PAYE_PAYMENT", period_key="2026-27",
                       data={"taxMonth": "M13", "amount": 1, "paidDate": "2026-06-20"})
    assert "ukTaxMonths" in records.list_records(db, organization.id, "UK_PAYE_PAYMENT", "2026-27")["options"]

    p32 = service.generate_uk_p32(db, organization.id, _seed_uk_template(db, "UK_P32", creator, approver).id,
                                  "2026-27", actor_id=creator.id).rendered_data
    months = p32["formSections"][0]["rows"]
    assert (months[0]["paid"], months[0]["status"], months[0]["reference"]) == (850.0, "Paid", "123PX00012345")
    assert (months[1]["paid"], months[1]["status"]) == (100.0, "Part paid")
    assert months[0]["employmentAllowance"] == 0.0 and "not claimed" in p32["formSections"][0]["note"]

    # With a cap of 400: M01 takes 280 of employer NI, M02 the remaining 120.
    built = uk_reports.p32_sections(
        [(item, None, when) for item, _r, when in service.report_finalized_payslips(
            db, organization.id, date(2026, 4, 6), date(2027, 4, 5), country_codes=("UK", "GB"))],
        "2026-27", service._uk_tax_month, service.uk_paye_payment_due_date, ea_cap=Decimal("400"), today=date(2026, 12, 1))
    rows = built["formSections"][0]["rows"]
    assert (rows[0]["employmentAllowance"], rows[0]["netDue"], rows[0]["status"]) == (280.0, 570.0, "Overdue")
    assert (rows[1]["employmentAllowance"], rows[1]["netDue"]) == (120.0, 730.0)
    assert rows[-1]["employmentAllowance"] == 400.0 and rows[2]["status"] == "Nil"

    pay = service.generate_uk_paye_payment(db, organization.id, _seed_uk_template(db, "UK_PAYE_PAYMENT", creator, approver).id,
                                           "2026-27", 1, actor_id=creator.id)
    data = pay.rendered_data
    assert data["status"] == "Paid" and data["payment"]["amountPaid"] == 850.0 and data["amountDue"]["netDue"] == 850.0
    assert {s["key"] for s in data["formSections"]} == {"liability", "payments"}


def _active_ca_report_template(db, creator, approver, key, report_type, field_keys=("employer_name", "total_due")):
    template = service.upsert_report_template(db, ReportTemplateUpsert(
        templateKey=key, name=report_type, reportType=report_type, jurisdictionCountry="CA", reportingYear="2026",
        documentScope="AGGREGATE"), actor_id=creator.id)
    component = service.upsert_report_component(db, template.id, ReportTemplateComponentUpsert(
        componentKey="totals", label="Totals"), actor_id=creator.id)
    for field_key in field_keys:
        service.upsert_report_field(db, component.id, ReportTemplateFieldUpsert(
            fieldKey=field_key, label=field_key, fieldType="currency", dataSourceKind="PAYSLIP_ITEM",
            sourceColumn="gross_pay"), actor_id=creator.id)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _ca_on_qc_payroll(db, organization_id):
    """Specimen-shaped Canada payroll: one Ontario and one Québec employee, two November 2026 pay dates."""
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    on = PayrollEmployee(organization_id=organization_id, employee_code="MRT-001", name="Aiden Campbell",
                         country_code="CA", compliance_fields={"province": "ON"})
    qc = PayrollEmployee(organization_id=organization_id, employee_code="MRT-022", name="Élise Gagnon",
                         country_code="CA", compliance_fields={"province": "QC"})
    db.add_all([on, qc])
    db.commit()
    for pay_date in (date(2026, 11, 13), date(2026, 11, 27)):
        run = PayrollRun(organization_id=organization_id, period_label=str(pay_date), period_start=pay_date - timedelta(days=13),
                         period_end=pay_date, pay_date=pay_date, status="Approved")
        db.add(run)
        db.commit()
        db.add(PayslipItem(payroll_run_id=run.id, employee_id=on.id, organization_id=organization_id,
                           employee_name=on.name, country_code="CA", gross_pay=2800, social_security=158.59,
                           employer_social_security=158.59, esi=45.64, employer_esi=63.9, tds=459.85,
                           federal_income_tax=300, state_income_tax=159.85, net_pay=2135.92, total_deductions=664.08))
        db.add(PayslipItem(payroll_run_id=run.id, employee_id=qc.id, organization_id=organization_id,
                           employee_name=qc.name, country_code="CA", gross_pay=2300, social_security=139.95,
                           employer_social_security=139.95, esi=10.75, employer_esi=15.05, tds=420, federal_income_tax=180,
                           state_income_tax=240, employer_qc_hsf=38.41, employer_qc_labour_standards=1.38,
                           net_pay=1729.3, total_deductions=570.7))
        db.commit()
    return on, qc


def test_ca_rq_return_and_rl1_summary_from_quebec_pay_and_recorded_payments(db, organization):
    """Canada P2 (2026-12-22, specimen Category A): Revenu Québec return per month and the RL-1 Summary for the year,
    Québec employees only, payments from the new CA_RQ_REMITTANCE_PAYMENT record; missing RQ number refuses only
    the report."""
    from app.modules.payroll import statutory_records as records

    creator = _make_user(db, "creator_rq@test.example.com")
    approver = _make_user(db, "approver_rq@test.example.com")
    company = _make_company(db, organization.id, country="CA", tax_identifiers=dict(CA_IDS["tax_identifiers"]))
    _ca_on_qc_payroll(db, organization.id)
    rq = _active_ca_report_template(db, creator, approver, "CA-RQ-P2", "CA_RQ_RETURN",
                                    ("rq_id", "qpp_employee", "hsf", "total_due"))

    report = service.generate_ca_rq_return(db, organization.id, rq.id, 2026, 11).rendered_data
    sections = {s["key"]: s for s in report["formSections"]}
    comp = {r["component"]: r for r in sections["components"]["rows"]}
    assert [c[1] for c in sections["components"]["columns"]] == ["Component", "2026-11-13", "2026-11-27", "Total"]
    assert comp["QPP – employee (incl. QPP2)"]["total"] == 279.9 and comp["QPIP – employee"]["d0"] == 10.75
    assert comp["Québec income tax withheld"]["total"] == 480.0          # Québec part only; federal 180 goes to the CRA
    assert comp["Health Services Fund (employer)"]["total"] == 76.82
    # 2 x (139.95 + 139.95 + 10.75 + 15.05 + 240 + 38.41 + 1.38) = 1,170.98
    assert comp["Total"]["total"] == 1170.98 and report["employeeCount"] == 1
    assert report["employer"] == {"rq_id": "1234567890RS0001", "qpp_employee": 279.9, "hsf": 76.82, "total_due": 1170.98}
    summary = {r["key"]: r["value"] for r in sections["summary"]["rows"]}
    assert (summary["dueDate"], summary["paid"], summary["balance"]) == ("2026-12-15", "Not recorded", "Not recorded")
    assert [w["code"] for w in report["validation"]] == ["RQ_PAYMENT_NOT_RECORDED"]

    records.record(db, organization.id, record_type="CA_RQ_REMITTANCE_PAYMENT", period_key="2026-11",
                   data={"amount": 1170.98, "paidDate": "2026-12-10", "confirmationNumber": "RQ-77"})
    paid = service.generate_ca_rq_return(db, organization.id, rq.id, 2026, 11).rendered_data
    summary = {r["key"]: r["value"] for r in {s["key"]: s for s in paid["formSections"]}["summary"]["rows"]}
    assert (summary["paid"], summary["balance"]) == (1170.98, 0.0) and paid["validation"] == []
    assert "RQ-77" in {d["key"]: d["value"] for d in paid["formDetails"]}["paidDetail"]
    nil = service.generate_ca_rq_return(db, organization.id, rq.id, 2026, 10).rendered_data
    assert [w["code"] for w in nil["validation"]] == ["NO_QC_PAY"] and nil["employer"]["total_due"] == 0
    # Bug 40 (2027-01-01): the return names the runs it covers; a nil month names the run paid in another month.
    runs = {d["key"]: d["value"] for d in report["formDetails"]}["runsIncluded"]
    assert runs == "2026-11-13 (paid 13 Nov 2026), 2026-11-27 (paid 27 Nov 2026)"
    assert {d["key"]: d["value"] for d in nil["formDetails"]}["runsIncluded"] == "None"
    assert "2026-11-13 was paid on 13 November 2026, so its amounts are on the November 2026 return" in \
        nil["validation"][0]["message"]

    rl1s = _active_ca_report_template(db, creator, approver, "CA-RL1S-P2", "CA_RL1_SUMMARY",
                                      ("total_slips", "qc_income_tax", "balance_due"))
    built = service.generate_ca_rl1_summary(db, organization.id, rl1s.id, 2026).rendered_data
    rows = {r["key"]: r["value"] for r in {s["key"]: s for s in built["formSections"]}["summary"]["rows"]}
    assert (rows["slips"], rows["boxA"], rows["boxC"], rows["boxE"], rows["total"]) == \
        (1, 4600.0, "Not recorded", 480.0, 1170.98)
    assert (rows["paid"], rows["balance"]) == (1170.98, 0.0) and built["dueDate"] == "2027-03-01"
    assert built["employer"] == {"total_slips": 1, "qc_income_tax": 480.0, "balance_due": 0.0}
    assert {w["code"] for w in built["validation"]} == {"QC_EI_NOT_DEDUCTED"}
    with pytest.raises(BadRequestException, match="no Québec employee has finalized payroll paid in 2025"):
        service.generate_ca_rl1_summary(db, organization.id, rl1s.id, 2025)

    company.tax_identifiers = {"bn": "123456789", "payroll_account": "RP0001"}
    db.commit()
    with pytest.raises(BadRequestException, match="Revenu Québec identification number isn't set.*Payroll is not affected"):
        service.generate_ca_rq_return(db, organization.id, rq.id, 2026, 11)


def test_ca_rq_payment_and_t4a_records_are_checked(db, organization):
    """Canada P2/P4 records: Revenu Québec payment (month, no future date) and T4A contractor payment (year, SIN or
    BN, at least one amount, one per recipient per year)."""
    from app.modules.payroll import statutory_records as records

    with pytest.raises(BadRequestException, match="remittance month must be written like 2026-11"):
        records.record(db, organization.id, record_type="CA_RQ_REMITTANCE_PAYMENT", period_key="2026",
                       data={"amount": 10, "paidDate": "2026-12-01"})
    with pytest.raises(BadRequestException, match="cannot be in the future"):
        records.record(db, organization.id, record_type="CA_RQ_REMITTANCE_PAYMENT", period_key="2026-11",
                       data={"amount": 10, "paidDate": (date.today() + timedelta(days=3)).isoformat()})
    with pytest.raises(BadRequestException, match="year must be written like 2026"):
        records.record(db, organization.id, record_type="CA_T4A_PAYMENT", period_key="2026-11",
                       data={"recipientName": "Pierre Lavoie", "box048": 8400})
    with pytest.raises(BadRequestException, match="9-digit SIN or a business number"):
        records.record(db, organization.id, record_type="CA_T4A_PAYMENT", period_key="2026",
                       data={"recipientName": "Pierre Lavoie", "recipientNumber": "12345", "box048": 8400})
    with pytest.raises(BadRequestException, match="at least one amount paid"):
        records.record(db, organization.id, record_type="CA_T4A_PAYMENT", period_key="2026",
                       data={"recipientName": "Pierre Lavoie", "box022": 100})
    with pytest.raises(BadRequestException, match="province must be a Canada province"):
        records.record(db, organization.id, record_type="CA_T4A_PAYMENT", period_key="2026",
                       data={"recipientName": "Pierre Lavoie", "province": "XX", "box048": 8400})
    saved = records.record(db, organization.id, record_type="CA_T4A_PAYMENT", period_key="2026",
                           data={"recipientName": "Pierre Lavoie", "recipientNumber": "123 456 789",
                                 "province": "qc", "address": "12 rue Saint-Denis, Montréal", "box048": "8400"})
    entry = saved["active"][0]["data"]
    assert (entry["recipientNumber"], entry["province"], entry["box048"], entry["box020"]) == ("123456789", "QC", 8400.0, None)
    assert saved["options"]["t4aBoxes"]["048"] == "Fees for services"
    with pytest.raises(BadRequestException, match="already recorded for this recipient and year"):
        records.record(db, organization.id, record_type="CA_T4A_PAYMENT", period_key="2026",
                       data={"recipientName": "pierre lavoie", "box048": 100})


def test_ca_cpp_ei_reconciliation_checks_matching_and_yearly_maximums(db, organization, monkeypatch):
    """Canada P3 (2026-12-22, specimen Category B): per employee CPP / QPP, CPP2 and EI / QPIP with employer matching,
    the yearly maximum from the Active pack and "not configured" when a rate is missing."""
    from app.modules.payroll.models import PayslipItem

    creator = _make_user(db, "creator_rec@test.example.com")
    approver = _make_user(db, "approver_rec@test.example.com")
    _make_company(db, organization.id, country="CA", tax_identifiers=dict(CA_IDS["tax_identifiers"]))
    on, qc = _ca_on_qc_payroll(db, organization.id)
    template = _active_ca_report_template(db, creator, approver, "CA-REC-P3", "CA_CPP_EI_RECON",
                                          ("employee_count", "pension_employee", "premium_employer"))
    real = service._ca_contribution_maximums(db, organization.id, 2026)
    assert set(real) == {"cpp", "cpp2", "ei", "qpp", "qpip"}

    # Ontario has reached the EI maximum (2 x 45.64) on the second pay date; Québec QPP is over its maximum.
    monkeypatch.setattr(service, "_ca_contribution_maximums",
                        lambda db, org, year: {"cpp": 4034.10, "cpp2": 396.0, "ei": 91.28, "qpp": 250.0, "qpip": None})
    report = service.generate_ca_cpp_ei_reconciliation(db, organization.id, template.id, 2026).rendered_data
    sections = {s["key"]: s for s in report["formSections"]}
    pension = {r["employee"]: r for r in sections["pension"]["rows"]}
    insurance = {r["employee"]: r for r in sections["insurance"]["rows"]}
    assert (pension["Aiden Campbell"]["plan"], pension["Aiden Campbell"]["employee1"], pension["Aiden Campbell"]["check"]) == \
        ("CPP", 317.18, "OK – employer matches")
    assert pension["Aiden Campbell"]["maximum"] == "Under maximum"
    assert pension["Élise Gagnon"]["maximum"].startswith("Over maximum by $29.90")
    assert insurance["Aiden Campbell"]["maximum"] == "Reached maximum on 2026-11-27"
    assert insurance["Aiden Campbell"]["check"] == "OK – employer is 1.4 × employee"     # 63.90 = 1.4 x 45.64
    assert insurance["Élise Gagnon"]["maximum"] == "QPIP maximum not configured"
    assert insurance["Élise Gagnon"]["ei"].startswith("Not deducted")
    assert (pension["Total"]["employee1"], insurance["Total"]["employerPremium"]) == (597.08, 157.9)
    assert report["employer"] == {"employee_count": 2, "pension_employee": 597.08, "premium_employer": 157.9}
    assert {w["code"] for w in report["validation"]} == {"QC_EI_NOT_DEDUCTED", "MAXIMUM_NOT_CONFIGURED",
                                                         "RECONCILIATION_DIFFERENCES"}

    # Employer side not matching is flagged, never "fixed".
    item = db.query(PayslipItem).filter(PayslipItem.employee_id == on.id).first()
    item.employer_social_security = 100
    db.commit()
    again = service.generate_ca_cpp_ei_reconciliation(db, organization.id, template.id, 2026).rendered_data
    row = {r["employee"]: r for r in {s["key"]: s for s in again["formSections"]}["pension"]["rows"]}["Aiden Campbell"]
    assert row["check"] == "Mismatch – employer should equal employee"
    with pytest.raises(BadRequestException, match="no finalized Canada payroll paid in 2025"):
        service.generate_ca_cpp_ei_reconciliation(db, organization.id, template.id, 2025)


def test_ca_t4a_slips_and_summary_from_contractor_payment_records(db, organization):
    """Canada P4 (2026-12-22, specimen Category A): T4A slips and T4A Summary from CA_T4A_PAYMENT records only;
    a 9-digit SIN is masked, a business number shown; small or Québec payments are explained; none recorded refuses
    only the report."""
    from app.modules.payroll import statutory_records as records

    creator = _make_user(db, "creator_t4a@test.example.com")
    approver = _make_user(db, "approver_t4a@test.example.com")
    _make_company(db, organization.id, country="CA", tax_identifiers=dict(CA_IDS["tax_identifiers"]))
    slips_template = _active_ca_report_template(db, creator, approver, "CA-T4A-P4", "CA_T4A", ("total_slips", "fees"))
    summary_template = _active_ca_report_template(db, creator, approver, "CA-T4AS-P4", "CA_T4A_SUMMARY",
                                                  ("total_slips", "fees", "income_tax"))
    with pytest.raises(BadRequestException, match="no contractor payments are recorded for 2026.*Payroll is not affected"):
        service.generate_ca_t4a(db, organization.id, slips_template.id, 2026)

    records.record(db, organization.id, record_type="CA_T4A_PAYMENT", period_key="2026",
                   data={"recipientName": "Pierre Lavoie", "recipientNumber": "123456789RT0001", "province": "QC",
                         "box048": 8400})
    records.record(db, organization.id, record_type="CA_T4A_PAYMENT", period_key="2026",
                   data={"recipientName": "Anika Brar", "recipientNumber": "046454286", "province": "ON",
                         "box048": 450})
    records.record(db, organization.id, record_type="CA_T4A_PAYMENT", period_key="2025",
                   data={"recipientName": "Old Contractor", "box028": 999})

    slips = service.generate_ca_t4a(db, organization.id, slips_template.id, 2026).rendered_data
    rows = {r["recipient"]: r for r in slips["formSections"][0]["rows"]}
    assert list(rows) == ["Anika Brar", "Pierre Lavoie", "Total"]
    assert (rows["Anika Brar"]["number"], rows["Pierre Lavoie"]["number"]) == ("XXX-XXX-286", "123456789RT0001")
    assert (rows["Pierre Lavoie"]["box048"], rows["Total"]["box048"], rows["Total"]["box022"]) == (8400.0, 8850.0, 0.0)
    assert {w["code"] for w in slips["validation"]} == {"T4A_UNDER_THRESHOLD", "T4A_QC_RECIPIENT"}
    assert slips["employer"] == {"total_slips": 2, "fees": 8850.0} and slips["dueDate"] == "2027-03-01"

    summary = service.generate_ca_t4a_summary(db, organization.id, summary_template.id, 2026).rendered_data
    sections = {s["key"]: s for s in summary["formSections"]}
    totals = {r["key"]: r["value"] for r in sections["summary"]["rows"]}
    assert (totals["slips"], totals["box048"], totals["box020"]) == (2, 8850.0, 0.0) and "slips" in sections
    assert summary["employer"] == {"total_slips": 2, "fees": 8850.0, "income_tax": 0.0}

    # Form PDF for the new Canada reports (P6).
    from app.modules.payroll import uk_ca_form_pdf
    from app.modules.payroll.models import GeneratedReport

    report = db.query(GeneratedReport).filter(GeneratedReport.report_type == "CA_T4A_SUMMARY").first()
    pdf = uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report)
    assert pdf.startswith(b"%PDF") and len(pdf) > 1500
    assert {"CA_RQ_RETURN", "CA_RL1_SUMMARY", "CA_CPP_EI_RECON", "CA_T4A", "CA_TD1_COMBINED"} <= set(uk_ca_form_pdf.FORMS)


# ── Due dates follow their template (2026-12-23) ──────────────────────────

def _cal(db, report_type="FORM_138", period="Q1", year="2026-27", country="IN", due=date(2026, 7, 31)):
    return service.upsert_filing_calendar_entry(db, FilingCalendarUpsert(
        jurisdictionCountry=country, reportType=report_type, reportingYear=year,
        periodKey=period, periodLabel=f"{report_type} {period}", dueDate=due))


def test_due_dates_go_live_when_their_template_is_active_and_not_before(db, organization):
    creator = _make_user(db, "cal_follow_c@test.example.com")
    approver = _make_user(db, "cal_follow_a@test.example.com")
    draft = _draft_template(db, key="IN-FORM-138-CAL-FOLLOW")
    q1, q2 = _cal(db, period="Q1"), _cal(db, period="Q2", due=date(2026, 10, 31))
    assert (q1.status, q2.status) == ("Draft", "Draft")             # template still Draft
    db.delete(draft)
    db.commit()
    template = _build_india_form_138_template(db, creator, approver)   # Published, then Active
    assert template.status == "Active"
    statuses = {r.period_key: r.status for r in service.list_filing_calendar(
        db, country="IN", report_type="FORM_138", reporting_year="2026-27")}
    assert statuses == {"Q1": "Active", "Q2": "Active"}
    # A date added once the template is Active is live at once.
    assert _cal(db, period="Q3", due=date(2027, 1, 31)).status == "Active"
    # A period that already has an Active date keeps it; the new Draft waits.
    corrected = _cal(db, period="Q1", due=date(2026, 8, 15))
    assert corrected.status == "Draft" and corrected.previous_version_id == q1.id


def test_due_dates_without_a_template_are_live_and_other_years_fall_back(db, organization):
    # India's monthly TDS deposit has no template of its own: nothing to wait for.
    assert _cal(db, report_type="IN_TDS_DEPOSIT", period="2026-04", due=date(2026, 5, 7)).status == "Active"
    # Hong Kong dates run a year ahead of its templates: the other year's template decides.
    hk = _draft_template(db, report_type="HK_IR56B", country="HK", year="2025/26", key="HK-IR56B-CAL-TEST")
    row = _cal(db, report_type="HK_IR56B", country="HK", period="ANNUAL", year="2026/27", due=date(2027, 5, 31))
    assert row.status == "Draft"
    hk.status = "Active"
    db.commit()
    assert service.activate_filing_calendar_for(db, country="HK", state=None, report_type="HK_IR56B") == 1
    db.refresh(row)
    assert row.status == "Active"
    assert service.activate_filing_calendar_for(db, country="HK", state=None, report_type="HK_IR56B") == 0


def test_catch_up_migration_activates_dates_of_active_templates_once():
    import importlib.util
    from pathlib import Path

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).resolve().parent.parent / "alembic" / "versions" / "d6a2b9e4f1c3_filing_calendar_follows_active_template.py"
    spec = importlib.util.spec_from_file_location("calendar_follow_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.down_revision == "c5f1a8d3e7b2"

    engine = sa.create_engine("sqlite://")
    with engine.connect() as connection:
        connection.begin()
        connection.execute(sa.text("CREATE TABLE payroll_report_templates (id INTEGER PRIMARY KEY, jurisdiction_country TEXT, "
                                   "jurisdiction_state TEXT, report_type TEXT, reporting_year TEXT, status TEXT)"))
        connection.execute(sa.text("CREATE TABLE payroll_statutory_filing_calendar (id INTEGER PRIMARY KEY, jurisdiction_country TEXT, "
                                   "jurisdiction_state TEXT, report_type TEXT, reporting_year TEXT, period_key TEXT, status TEXT, "
                                   "created_at TEXT)"))
        connection.execute(sa.text(
            "INSERT INTO payroll_report_templates VALUES (1,'UK',NULL,'EPS','2026-27','Active'),"
            "(2,'UK',NULL,'P11D','2026-27','Published'),(3,'HK',NULL,'IR56B','2025/26','Active')"))
        connection.execute(sa.text(
            "INSERT INTO payroll_statutory_filing_calendar VALUES "
            "(1,'UK',NULL,'EPS','2026-27','M01','Draft','2026-12-01'),"          # Active template -> Active
            "(2,'UK',NULL,'EPS','2026-27','M02','Active','2026-12-01'),"         # already Active
            "(3,'UK',NULL,'EPS','2026-27','M02','Draft','2026-12-02'),"          # period taken -> stays Draft
            "(4,'UK',NULL,'P11D','2026-27','ANNUAL','Draft','2026-12-01'),"      # template only Published
            "(5,'IN',NULL,'IN_TDS_DEPOSIT','2026-27','2026-04','Draft','2026-12-01'),"  # no template
            "(6,'HK',NULL,'IR56B','2026/27','ANNUAL','Draft','2026-12-01')"))    # other year's Active template
        module.op = Operations(MigrationContext.configure(connection))
        module.upgrade()
        module.upgrade()                                                        # second run changes nothing
        rows = dict(connection.execute(sa.text("SELECT id, status FROM payroll_statutory_filing_calendar")).fetchall())
        assert rows == {1: "Active", 2: "Active", 3: "Draft", 4: "Draft", 5: "Active", 6: "Active"}



def test_employer_level_report_without_employee_rows_reconciles_on_totals_only():
    """Bug 27 (2026-12-30): EPS/FPS (employer name, total employee / employer NI) showed "Needs attention" beside three
    £0 differences: its 0 employee rows were compared with the run's payslips. Rows are compared only when the report
    lists employees; a report that lists the wrong number still mismatches, and so does a total that differs."""
    from types import SimpleNamespace
    from app.modules.payroll.service import _compute_report_reconciliation

    run = SimpleNamespace(total_gross=62142, total_deductions=18431, total_net=43711,
                          payslip_items=[object(), object(), object()])
    totals = {"gross_pay": 62142, "total_deductions": 18431, "net_pay": 43711}

    employer_level = _compute_report_reconciliation(run, {"employees": [], "totals": totals}, None)
    assert employer_level["status"] == "MATCH"
    assert all(d["delta"] == 0 for d in employer_level["fieldDiffs"])

    short = _compute_report_reconciliation(run, {"employees": [{}, {}], "totals": totals}, None)
    assert short["status"] == "MISMATCH"                     # lists employees, but two of three

    off_by_a_penny = _compute_report_reconciliation(
        run, {"employees": [], "totals": {**totals, "net_pay": 43710.99}}, None)
    assert off_by_a_penny["status"] == "MISMATCH"


def _aroha_payslip(db, organization_id, employee, pay_date, **acc):
    """The NZ specimen's worked example: Aroha, NZ$6,500 a month, tax code M SL, KiwiSaver 3% / 3%, ESCT 30%."""
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(organization_id=organization_id, period_label=str(pay_date), period_start=pay_date.replace(day=1),
                     period_end=pay_date, pay_date=pay_date, status="Approved")
    db.add(run)
    db.commit()
    db.add(PayslipItem(payroll_run_id=run.id, employee_id=employee.id, organization_id=organization_id,
                       employee_name=employee.name, country_code="NZ", gross_pay=6500, tds=1415.46, net_pay=4318.32,
                       total_deductions=2181.68, nz_calculation_snapshot={
                           "taxCode": "M SL", "bases": {"PAYE": 6500, "KIWISAVER": 6500},
                           "accumulatorDeltas": {"PAYE_GROSS": 6500, "ACC_LEVY": 113.75},
                           "obligations": {"paye": 1301.71, "accLevy": 113.75, "payeTotal": 1415.46,
                                           "studentLoan": 538.72, "ksEmployee": 195.0, "ksEmployerGross": 227.5,
                                           "esct": 68.25, "ksEmployerNet": 159.25, "childSupport": 0},
                           "kiwisaver": {"status": "CONTRIBUTING", "employeeRate": "3", "employerRate": "3.5",
                                         "esctRate": "30"},
                           "acc": {"liable": 6500, "cap": 156641, **acc}}))
    db.commit()
    return run


def test_nz_specimen_forms_ei_ir348_kiwisaver_acc_ir349_and_ir346k(db, organization):
    """NZ / IE / HK / AE forms P3: Aroha's November pay through each New Zealand form, from the frozen snapshot."""
    from app.modules.payroll import new_zealand_service as nzs, service
    from app.modules.payroll.models import PayrollEmployee

    creator = _make_user(db, "creator_nzp3@test.example.com")
    approver = _make_user(db, "approver_nzp3@test.example.com")
    _make_company(db, organization.id, country="NZ")
    aroha = PayrollEmployee(organization_id=organization.id, employee_code="NZ1", name="Aroha Ngata",
                            country_code="NZ", date_of_joining=date(2026, 11, 2))
    db.add(aroha)
    db.commit()
    run = _aroha_payslip(db, organization.id, aroha, date(2026, 11, 27))

    def active(report_type, scope="AGGREGATE"):
        from scripts.seed_statutory_report_templates import _seed_template

        template = _seed_template(db, template_key=report_type.replace("_", "-"), name=report_type,
                                  report_type=report_type, country="NZ", reporting_year="2027", document_scope=scope,
                                  components=[("employer_info", "Employer Information", [
                                      ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None)])])
        service.set_report_template_approver(db, template.id, actor_id=approver.id)
        service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
        service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
        return template.id

    ei = service.generate_nz_employment_information(db, organization.id, active("NZ_EMPLOYMENT_INFORMATION"), 2026, 11,
                                                    actor_id=creator.id).rendered_data
    (section,) = ei["formSections"]
    row = section["rows"][0]
    assert section["title"] == "Employment Information - payday 2026-11-27"
    assert (row["grossEarnings"], row["payeIncludingAcc"], row["studentLoan"], row["ksEmployee"], row["esct"]) == (
        6500.0, 1415.46, 538.72, 195.0, 68.25)
    assert ei["dueDate"] == "2026-12-01"                         # 2 working days after Friday 27 November
    codes = {w["code"]: w for w in ei["validation"]}
    assert codes["NZ_EMPLOYER_PROFILE_MISSING"]["fix"] == "compliance"
    assert codes["NZ_IRD_MISSING"]["fix"] == "compliance" and "NZ_EI_NOT_FILED" in codes

    ir348 = service.generate_nz_ir348(db, organization.id, active("NZ_IR348"), 2026, 11,
                                      actor_id=creator.id).rendered_data
    deductions = {r["key"]: r["value"] for r in ir348["formSections"][1]["rows"]}
    assert deductions["total"] == ir348["amountDue"] == 2376.68     # 1,415.46 + 538.72 + 195 + 159.25 + 68.25
    assert ir348["dueDate"] == "2026-12-21"                          # the 20th is a Sunday
    assert service.nz_ir348_due_date(2026, 12) == date(2027, 1, 15)

    ks = service.generate_nz_kiwisaver_recon(db, organization.id, active("NZ_KIWISAVER_RECON"), 2026, 11,
                                             actor_id=creator.id).rendered_data
    line = ks["formSections"][0]["rows"][0]
    assert (line["ksEmployerGross"], line["ksEmployerNet"], line["esct"]) == (227.5, 159.25, 68.25)
    assert not any(w["code"] == "NZ_KS_GROSS_MISMATCH" for w in ks["validation"])

    acc = service.generate_nz_acc_earnings(db, organization.id, active("NZ_ACC_EARNINGS"), 2027,
                                           actor_id=creator.id).rendered_data
    employer = {r["key"]: r["value"] for r in acc["formSections"][0]["rows"]}
    assert employer["cap"] == 156641.0 and employer["liable"] == 6500.0
    assert acc["formSections"][1]["rows"][0]["levy"] == 113.75

    # An amendment of the payday filing: IR349 shows each corrected figure against the filing it replaces.
    F = nzs._nz_models().PayrollNzFiling
    payload = {"employees": [{"employeeId": aroha.id, "grossEarnings": "6500.00", "payeIncludingAcc": "1415.46"}]}
    original = F(organization_id=organization.id, pay_date=date(2026, 11, 27), filing_type="EMPLOYMENT_INFORMATION",
                 kind="ORIGINAL", version=1, run_ids=[run.id], payload=payload, payload_hash="a" * 64,
                 channel="PAYDAY_GATEWAY", status="ACCEPTED")
    db.add(original)
    db.commit()
    amended = {"employees": [{"employeeId": aroha.id, "grossEarnings": "6800.00", "payeIncludingAcc": "1415.46"}]}
    db.add(F(organization_id=organization.id, pay_date=date(2026, 11, 27), filing_type="EMPLOYMENT_INFORMATION",
             kind="AMENDMENT", version=2, run_ids=[run.id], payload=amended, payload_hash="b" * 64,
             channel="PAYDAY_GATEWAY", status="SUBMITTED", amends_id=original.id))
    db.commit()
    ir349 = service.generate_nz_ir349(db, organization.id, active("NZ_IR349"), 2026, 11,
                                      actor_id=creator.id).rendered_data
    (change,) = ir349["formSections"][0]["rows"]
    assert (change["field"], change["before"], change["after"], change["change"]) == (
        "Gross earnings", 6500.0, 6800.0, 300.0)

    ir346k = service.generate_nz_ir346k(db, organization.id, active("NZ_IR346K", "PER_EMPLOYEE"), aroha.id,
                                        actor_id=creator.id).rendered_data
    details = {r["key"]: r["value"] for r in ir346k["formSections"][0]["rows"]}
    assert details["started"] == "2026-11-02"
    assert {"NZ_TAX_PROFILE_MISSING", "NZ_KIWISAVER_MISSING"} <= {w["code"] for w in ir346k["validation"]}

    # P6: the form-style PDF, in NZ$ and marked INCOMPLETE while the employer profile is missing.
    from app.modules.payroll import uk_ca_form_pdf
    from app.modules.payroll.models import GeneratedReport

    report = db.query(GeneratedReport).filter(GeneratedReport.report_type == "NZ_IR348",
                                              GeneratedReport.status == "Generated").one()
    pdf = uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report)
    assert pdf[:4] == b"%PDF" and len(pdf) > 2000 and uk_ca_form_pdf._SYMBOLS["NZ"] == "NZ$"


def test_ae_specimen_gpssa_pension_and_health_register(db, organization):
    """NZ / IE / HK / AE forms P5: Mariam (Decree-Law 57/2023, AED 18,000) and Khalid (Law 7/1999, AED 30,000) through the
    pension contribution report, an expatriate not covered, and the health insurance register per emirate."""
    from app.modules.payroll import service, statutory_records
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    creator = _make_user(db, "creator_aep5@test.example.com")
    approver = _make_user(db, "approver_aep5@test.example.com")
    _make_company(db, organization.id, country="AE")
    health = {"work_emirate": "DUBAI", "health_insurer": "Daman", "health_policy_number": "POL-1",
              "health_member_number": "M-1", "health_effective_date": "2026-01-01",
              "health_expiry_date": "2026-12-31", "health_annual_premium": "4800", "health_dependants": "2"}

    def person(code, name, nationality, joined=date(2024, 1, 1), **cf):
        e = PayrollEmployee(organization_id=organization.id, employee_code=code, name=name, country_code="AE",
                            date_of_joining=joined, compliance_fields={"nationality_category": nationality, **cf})
        db.add(e)
        db.commit()
        return e

    mariam = person("AE1", "Mariam Al Nuaimi", "UAE_NATIONAL", gpssa_member_number="G-100", **health)
    khalid = person("AE2", "Khalid Al Mansoori", "UAE_NATIONAL", joined=date(2026, 11, 3), work_emirate="ABU_DHABI")
    ravi = person("AE3", "Ravi Kumar", "EXPATRIATE", **{**health, "health_expiry_date": "2026-10-31"})
    run = PayrollRun(organization_id=organization.id, period_label="Nov 2026", period_start=date(2026, 11, 1),
                     period_end=date(2026, 11, 30), pay_date=date(2026, 11, 27), status="Approved")
    db.add(run)
    db.commit()
    pensions = {mariam: ("GPSSA_LAW_57_2023", 18000, 1980, 2700, 450, 2250),
                khalid: ("GPSSA_LAW_7_1999", 30000, 1500, 4500, 750, 3750), ravi: ("NONE", 0, 0, 0, 0, 0)}
    for e, (scheme, salary, ee, er, state, cash) in pensions.items():
        db.add(PayslipItem(payroll_run_id=run.id, employee_id=e.id, organization_id=organization.id,
                           employee_name=e.name, country_code="AE", gross_pay=salary or 12000, net_pay=salary - ee,
                           employee_pension=ee, employer_pension=cash, ae_calculation_snapshot={"pension": {
                               "scheme": scheme, "salary_used": str(salary), "employee": str(ee),
                               "employer_gross": str(er), "government_support": str(state), "employer_cash": str(cash)}}))
    db.commit()

    def active(report_type):
        from scripts.seed_statutory_report_templates import _seed_template

        t = _seed_template(db, template_key=report_type.replace("_", "-"), name=report_type, report_type=report_type,
                           country="AE", reporting_year="2026", document_scope="AGGREGATE",
                           components=[("employer_info", "Employer Information", [
                               ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None)])])
        service.set_report_template_approver(db, t.id, actor_id=approver.id)
        service.set_report_template_status(db, t.id, "Published", actor_id=creator.id)
        service.set_report_template_status(db, t.id, "Active", actor_id=creator.id)
        return t.id

    statutory_records.record(db, organization.id, record_type="AE_GPSSA_PAYMENT", period_key="2026-11",
                             data={"amount": 9480, "paidDate": "2026-12-10", "reference": "GPSSA-11"})
    pension = service.generate_ae_gpssa_pension(db, organization.id, active("AE_GPSSA_PENSION"), 2026, 11,
                                                actor_id=creator.id).rendered_data
    rows = {r["employee"]: r for r in pension["formSections"][0]["rows"]}
    assert "Ravi Kumar" not in rows                                  # expatriates are not covered
    m, k = rows["Mariam Al Nuaimi"], rows["Khalid Al Mansoori"]
    assert (m["employee_share"], m["employer_cash"], m["state"], m["remit"]) == (1980.0, 2250.0, 450.0, 4230.0)
    assert (k["employee_share"], k["employer_cash"], k["scheme"]) == (1500.0, 3750.0, "GPSSA - Law 7/1999")
    assert pension["amountDue"] == 9480.0 and pension["dueDate"] == "2026-12-15"
    assert {r["key"]: r["value"] for r in pension["formSections"][2]["rows"]}["result"] == "Paid in full"
    (change,) = pension["formSections"][1]["rows"]
    assert (change["employee"], change["change"]) == ("Khalid Al Mansoori", "Joined")
    codes = {w["code"]: w for w in pension["validation"]}
    assert codes["AE_GPSSA_MEMBER_MISSING"]["employees"] == [{"id": khalid.id, "name": khalid.name}]
    assert "AE_GPSSA_REGISTER" in codes

    register = service.generate_ae_health_register(db, organization.id, active("AE_HEALTH_REGISTER"), 2026, 11,
                                                   actor_id=creator.id).rendered_data
    titles = [s["title"] for s in register["formSections"]]
    assert titles == ["Health insurance - Abu Dhabi", "Health insurance - Dubai"]
    dubai = {r["employee"]: r for r in register["formSections"][1]["rows"]}
    assert dubai["Mariam Al Nuaimi"]["status"] == "Covered" and dubai["Ravi Kumar"]["status"] == "Expired"
    codes = {w["code"] for w in register["validation"]}
    assert {"AE_HEALTH_MISSING", "AE_HEALTH_EXPIRED"} <= codes

    from app.modules.payroll import uk_ca_form_pdf
    from app.modules.payroll.models import GeneratedReport

    report = db.query(GeneratedReport).filter(GeneratedReport.report_type == "AE_GPSSA_PENSION",
                                              GeneratedReport.status == "Generated").one()
    assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report)[:4] == b"%PDF"
