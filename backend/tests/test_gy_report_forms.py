"""
tests/test_gy_report_forms.py
------------------------------
Guyana's real named statutory forms (Caribbean forms gap-closure,
2026-09-22): GRA Form 5 (monthly PAYE return) + NIS Electronic Schedule
(monthly) — both bespoke, per-employee-row cross-run aggregations, the
exact class of bug generate_us_941 already guards against (a missed
wiring point silently drops or double-counts an employee/period) — and
Form 7B (annual employee earnings statement), which reuses the existing
generic generate_uk_employee_report mapper unchanged.
"""
from datetime import date

import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll import service
from app.modules.payroll.schemas import (
    ReportTemplateUpsert, ReportTemplateComponentUpsert, ReportTemplateFieldUpsert,
)

from tests.test_report_templates import _make_user, _make_company, _build_template


def _make_gy_employee(db, organization_id, code, name="GY Employee", **overrides):
    from app.modules.payroll.models import PayrollEmployee

    fields = dict(compliance_fields={"gra_tin": "1234567", "nis_number": "NIS-001"})
    fields.update(overrides)
    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=name, **fields)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def _make_gy_run_with_payslip(db, organization_id, employee_id, pay_date, *, status="Approved", employee_name="GY Employee", **overrides):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(
        organization_id=organization_id, period_label=str(pay_date),
        period_start=pay_date.replace(day=1), period_end=pay_date, pay_date=pay_date,
        status=status,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    fields = dict(gross_pay=100000, tds=15000, social_security=5600, employer_social_security=8400, total_deductions=20600, net_pay=79400)
    fields.update(overrides)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
        employee_name=employee_name, country_code="GY", **fields,
    )
    db.add(item)
    db.commit()
    return run, item


def _build_gy_form_5_template(db, creator, approver, key="GY-FORM-5-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="GRA Form 5", reportType="GY_FORM_5",
            jurisdictionCountry="GY", reportingYear="2026", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("employer_name", "Employer Name", "name"),
        ("employer_gra_tin", "GRA TIN", "tax_no"),
    ):
        service.upsert_report_field(
            db, employer_info.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="text",
                dataSourceKind="EMPLOYER_PROFILE", sourceColumn=source_column,
            ), actor_id=creator.id,
        )
    totals = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="Employer Totals (PAYE / NIS)"), actor_id=creator.id,
    )
    for field_key, source_column in (
        ("total_employee_count", "gross_pay"),
        ("total_salary_wages", "gross_pay"),
        ("total_paye_tax_deducted", "tds"),
        ("total_nis_employee", "social_security"),
        ("total_nis_employer", "employer_social_security"),
    ):
        service.upsert_report_field(
            db, totals.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=field_key, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn=source_column,
            ), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _build_gy_nis_schedule_template(db, creator, approver, key="GY-NIS-SCHEDULE-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="NIS Electronic Schedule", reportType="GY_NIS_SCHEDULE",
            jurisdictionCountry="GY", reportingYear="2026", documentScope="AGGREGATE",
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
    totals = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="Employer Totals (Insurable Earnings / NIS)"),
        actor_id=creator.id,
    )
    for field_key, source_column in (
        ("total_employee_count", "gross_pay"),
        ("total_insurable_earnings", "gross_pay"),
        ("total_nis_employee", "social_security"),
        ("total_nis_employer", "employer_social_security"),
    ):
        service.upsert_report_field(
            db, totals.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=field_key, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn=source_column,
            ), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def _build_gy_form_7b_template(db, creator, approver, key="GY-FORM-7B-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="Form 7B", reportType="FORM_7B",
            jurisdictionCountry="GY", reportingYear="2026", documentScope="PER_EMPLOYEE",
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
        db, template.id, ReportTemplateComponentUpsert(componentKey="earnings", label="Earnings (YTD)"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, earnings.id, ReportTemplateFieldUpsert(
            fieldKey="gross_pay_ytd", label="Gross Pay YTD", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="gross_pay", aggregation="SUM_YTD",
        ), actor_id=creator.id,
    )
    tax = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="tax", label="PAYE (YTD)"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, tax.id, ReportTemplateFieldUpsert(
            fieldKey="tds_ytd", label="PAYE YTD", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds", aggregation="SUM_YTD",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


# ── GRA Form 5 ────────────────────────────────────────────────────────

def test_generate_gy_form_5_aggregates_two_employees_across_multiple_runs_same_month(db, organization):
    creator = _make_user(db, "creator_gyf5a@test.example.com")
    approver = _make_user(db, "approver_gyf5a@test.example.com")
    _make_company(db, organization.id, country="GY")
    emp1 = _make_gy_employee(db, organization.id, code="GYF5A1", name="Amara Singh")
    emp2 = _make_gy_employee(db, organization.id, code="GYF5A2", name="Rohan Persaud")

    # emp1 is paid weekly — two runs land in the same calendar month and
    # must be SUMMED for that one employee, not treated as two rows.
    _make_gy_run_with_payslip(db, organization.id, emp1.id, date(2026, 3, 7), gross_pay=50000, tds=7000, social_security=2800, employer_social_security=4200, employee_name="Amara Singh")
    _make_gy_run_with_payslip(db, organization.id, emp1.id, date(2026, 3, 14), gross_pay=50000, tds=7000, social_security=2800, employer_social_security=4200, employee_name="Amara Singh")
    _make_gy_run_with_payslip(db, organization.id, emp2.id, date(2026, 3, 21), gross_pay=120000, tds=18000, social_security=6720, employer_social_security=10080, employee_name="Rohan Persaud")

    template = _build_gy_form_5_template(db, creator, approver)
    generated = service.generate_gy_form_5(db, organization.id, template.id, 2026, 3, actor_id=creator.id)

    assert generated.report_type == "GY_FORM_5"
    assert generated.payroll_run_id is None
    assert generated.scope_key == "PERIOD:2026-03-01:2026-03-31"
    assert generated.reporting_period == "2026-03"

    totals = generated.rendered_data["employerTotals"]
    assert totals["total_employee_count"] == 2
    assert totals["total_salary_wages"] == 220000.0
    assert totals["total_paye_tax_deducted"] == 32000.0
    assert totals["total_nis_employee"] == 12320.0
    assert totals["total_nis_employer"] == 18480.0

    rows = {r["employeeName"]: r for r in generated.rendered_data["employeeRows"]}
    assert rows["Amara Singh"]["salaryWages"] == 100000.0  # 2 runs summed into ONE row
    assert rows["Amara Singh"]["payeTaxDeducted"] == 14000.0
    assert rows["Amara Singh"]["graTin"] == "1234567"
    assert rows["Rohan Persaud"]["salaryWages"] == 120000.0


def test_generate_gy_form_5_excludes_other_months_and_unfinalized_runs(db, organization):
    creator = _make_user(db, "creator_gyf5b@test.example.com")
    approver = _make_user(db, "approver_gyf5b@test.example.com")
    _make_company(db, organization.id, country="GY")
    employee = _make_gy_employee(db, organization.id, code="GYF5B")

    _make_gy_run_with_payslip(db, organization.id, employee.id, date(2026, 3, 10), gross_pay=60000)
    # Outside March — must NOT be summed in.
    _make_gy_run_with_payslip(db, organization.id, employee.id, date(2026, 4, 5), gross_pay=99999)
    # Still Draft — must NOT be summed in.
    _make_gy_run_with_payslip(db, organization.id, employee.id, date(2026, 3, 20), gross_pay=99999, status="Draft")

    template = _build_gy_form_5_template(db, creator, approver, key="GY-FORM-5-EXCLUDE-TEST")
    generated = service.generate_gy_form_5(db, organization.id, template.id, 2026, 3, actor_id=creator.id)
    assert generated.rendered_data["employerTotals"]["total_salary_wages"] == 60000.0
    assert len(generated.rendered_data["employeeRows"]) == 1


def test_generate_gy_form_5_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_gyf5c@test.example.com")
    approver = _make_user(db, "approver_gyf5c@test.example.com")
    _make_company(db, organization.id, country="GY")
    template = _build_template(db, creator, approver, country="GY", version="gyf5-neg")  # TDS, not GY_FORM_5
    with pytest.raises(BadRequestException):
        service.generate_gy_form_5(db, organization.id, template.id, 2026, 3)


def test_generate_gy_form_5_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_gyf5d@test.example.com")
    approver = _make_user(db, "approver_gyf5d@test.example.com")
    _make_company(db, organization.id, country="GY")
    employee = _make_gy_employee(db, organization.id, code="GYF5D")
    _make_gy_run_with_payslip(db, organization.id, employee.id, date(2026, 3, 10))

    template = _build_gy_form_5_template(db, creator, approver, key="GY-FORM-5-SUPERSEDE-TEST")
    first = service.generate_gy_form_5(db, organization.id, template.id, 2026, 3, actor_id=creator.id)
    second = service.generate_gy_form_5(db, organization.id, template.id, 2026, 3, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── NIS Electronic Schedule ──────────────────────────────────────────

def test_generate_gy_nis_schedule_aggregates_employees_for_the_month(db, organization):
    creator = _make_user(db, "creator_gynis_a@test.example.com")
    approver = _make_user(db, "approver_gynis_a@test.example.com")
    _make_company(db, organization.id, country="GY")
    emp1 = _make_gy_employee(db, organization.id, code="GYNISA1", name="Amara Singh", compliance_fields={"nis_number": "NIS-100"})
    emp2 = _make_gy_employee(db, organization.id, code="GYNISA2", name="Rohan Persaud", compliance_fields={"nis_number": "NIS-200"})

    _make_gy_run_with_payslip(db, organization.id, emp1.id, date(2026, 5, 8), gross_pay=70000, social_security=3920, employer_social_security=5880, employee_name="Amara Singh")
    _make_gy_run_with_payslip(db, organization.id, emp2.id, date(2026, 5, 22), gross_pay=90000, social_security=5040, employer_social_security=7560, employee_name="Rohan Persaud")

    template = _build_gy_nis_schedule_template(db, creator, approver)
    generated = service.generate_gy_nis_schedule(db, organization.id, template.id, 2026, 5, actor_id=creator.id)

    assert generated.report_type == "GY_NIS_SCHEDULE"
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_employee_count"] == 2
    assert totals["total_insurable_earnings"] == 160000.0
    assert totals["total_nis_employee"] == 8960.0
    assert totals["total_nis_employer"] == 13440.0

    rows = {r["employeeName"]: r for r in generated.rendered_data["employeeRows"]}
    assert rows["Amara Singh"]["nisNumber"] == "NIS-100"
    assert rows["Amara Singh"]["insurableEarnings"] == 70000.0


def test_generate_gy_nis_schedule_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_gynis_b@test.example.com")
    approver = _make_user(db, "approver_gynis_b@test.example.com")
    _make_company(db, organization.id, country="GY")
    template = _build_template(db, creator, approver, country="GY", version="gynis-neg")
    with pytest.raises(BadRequestException):
        service.generate_gy_nis_schedule(db, organization.id, template.id, 2026, 5)


# ── Form 7B (generic mapper reuse) ───────────────────────────────────

def test_generate_gy_form_7b_sums_ytd_via_generic_mapper(db, organization):
    creator = _make_user(db, "creator_gy7b_a@test.example.com")
    approver = _make_user(db, "approver_gy7b_a@test.example.com")
    _make_company(db, organization.id, country="GY")
    employee = _make_gy_employee(db, organization.id, code="GY7BA", name="Amara Singh")

    _make_gy_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 31), gross_pay=100000, tds=14000, employee_name="Amara Singh")
    _make_gy_run_with_payslip(db, organization.id, employee.id, date(2026, 2, 28), gross_pay=100000, tds=14000, employee_name="Amara Singh")

    template = _build_gy_form_7b_template(db, creator, approver)
    generated = service.generate_uk_employee_report(
        db, organization.id, template.id, employee.id, date(2026, 12, 31), actor_id=creator.id,
    )
    assert generated.report_type == "FORM_7B"
    values = generated.rendered_data["employees"][0]["values"]
    assert values["employee_name"] == "Amara Singh"
    assert values["gross_pay_ytd"] == 200000.0
    assert values["tds_ytd"] == 28000.0

# ── GRA Form 2 (annual employer return) ─────────────────────────────────

def _build_gy_form_2_template(db, creator, approver, key="GY-FORM-2-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="GRA Form 2", reportType="GY_FORM_2",
            jurisdictionCountry="GY", reportingYear="2026", documentScope="AGGREGATE",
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


def test_generate_gy_form_2_sums_the_finalized_year_per_employee(db, organization):
    creator = _make_user(db, "creator_gy_f2a@test.example.com")
    approver = _make_user(db, "approver_gy_f2a@test.example.com")
    _make_company(db, organization.id, country="GY")
    alice = _make_gy_employee(db, organization.id, "GA", name="Alice")
    bob = _make_gy_employee(db, organization.id, "GB", name="Bob")
    _make_gy_run_with_payslip(db, organization.id, alice.id, date(2026, 1, 31), employee_name="Alice")
    _make_gy_run_with_payslip(db, organization.id, alice.id, date(2026, 12, 31), employee_name="Alice")
    _make_gy_run_with_payslip(db, organization.id, bob.id, date(2026, 6, 30), employee_name="Bob")
    # Excluded: another year, and a run that is not finalized.
    _make_gy_run_with_payslip(db, organization.id, bob.id, date(2025, 12, 31), employee_name="Bob")
    _make_gy_run_with_payslip(db, organization.id, bob.id, date(2026, 7, 31), status="Draft", employee_name="Bob")

    template = _build_gy_form_2_template(db, creator, approver)
    report = service.generate_gy_form_2(db, organization.id, template.id, 2026, actor_id=creator.id)

    assert report.report_type == "GY_FORM_2"
    assert report.scope_key == "YEAR:2026"
    rows = {r["employeeName"]: r for r in report.rendered_data["employeeRows"]}
    assert rows["Alice"]["salaryWages"] == 200000.0 and rows["Alice"]["payeTaxDeducted"] == 30000.0
    assert rows["Bob"]["salaryWages"] == 100000.0
    totals = report.rendered_data["employerTotals"]
    assert totals["total_employee_count"] == 2
    assert totals["total_paye_tax_deducted"] == 45000.0
    assert totals["total_nis_employer"] == 25200.0


def test_generate_gy_form_2_checks_against_monthly_form_5(db, organization):
    creator = _make_user(db, "creator_gy_f2b@test.example.com")
    approver = _make_user(db, "approver_gy_f2b@test.example.com")
    _make_company(db, organization.id, country="GY")
    employee = _make_gy_employee(db, organization.id, "GC")
    _make_gy_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 31))
    _make_gy_run_with_payslip(db, organization.id, employee.id, date(2026, 2, 28))

    form_5 = _build_gy_form_5_template(db, creator, approver)
    service.generate_gy_form_5(db, organization.id, form_5.id, 2026, 1)  # January filed; February not

    form_2 = _build_gy_form_2_template(db, creator, approver)
    report = service.generate_gy_form_2(db, organization.id, form_2.id, 2026)
    months = {m["month"]: m["status"] for m in report.rendered_data["form5Reconciliation"]["months"]}
    assert months[1] == "MATCHED"
    assert months[2] == "FORM_5_MISSING"
    assert months[3] == "NO_PAYROLL"
    assert report.reconciliation["status"] == "ATTENTION"


def test_generate_gy_form_2_regenerating_supersedes_and_rejects_wrong_type(db, organization):
    creator = _make_user(db, "creator_gy_f2c@test.example.com")
    approver = _make_user(db, "approver_gy_f2c@test.example.com")
    _make_company(db, organization.id, country="GY")
    template = _build_gy_form_2_template(db, creator, approver)
    first = service.generate_gy_form_2(db, organization.id, template.id, 2026)
    second = service.generate_gy_form_2(db, organization.id, template.id, 2026)
    db.refresh(first)
    assert first.status == "Superseded" and second.status == "Generated"
    assert first.reconciliation["status"] == "OK"  # no payroll at all: nothing to flag

    form_5 = _build_gy_form_5_template(db, creator, approver, key="GY-FORM-5-WRONG")
    with pytest.raises(BadRequestException):
        service.generate_gy_form_2(db, organization.id, form_5.id, 2026)


def test_gy_2026_filing_calendar_due_dates():
    from scripts.seed_statutory_report_templates import gy_filing_calendar_2026

    rows = {(r[0], r[1]): r[3] for r in gy_filing_calendar_2026()}
    assert len(rows) == 50                                       # + F200F6 / F200F3 each month (P5)
    assert rows[("GY_FORM_5", "2026-01")] == date(2026, 2, 16)   # 14 Feb 2026 is a Saturday -> Monday, as Form 5 shows
    assert rows[("GY_FORM_5", "2026-12")] == date(2027, 1, 14)
    assert rows[("GY_NIS_SCHEDULE", "2026-01")] == date(2026, 2, 16)   # 15 Feb is a Sunday
    assert rows[("GY_NIS_SCHEDULE", "2026-12")] == date(2027, 1, 15)
    assert rows[("GY_FORM_2", "ANNUAL")] == date(2027, 2, 1)         # 31 January 2027 is a Sunday
    assert rows[("GY_NIS_F200F3", "2026-12")] == date(2027, 1, 15)
    assert rows[("FORM_7B", "ANNUAL")] == date(2027, 2, 28)


def _seed_gy_template(db, creator, approver, report_type, key):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name=report_type, reportType=report_type,
            jurisdictionCountry="GY", reportingYear="2026", documentScope="AGGREGATE",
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


def test_gy_specimen_form_5_nis_schedules_payments_and_form_2(db, organization):
    """Caribbean reports 2 P5 (2026-12-28): specimen Rajesh G$400,000 a month -> NIS 15,680 (capped at G$280,000),
    PAYE 61,080 (allowance G$140,000), net 323,240; a weekly-paid employee goes on F200F6 only; F200F3 sums both and
    matches the NIS payment recorded; Form 5 matches the GRA payment."""
    from app.modules.payroll import statutory_records as records

    creator = _make_user(db, "creator_gy_spec@test.example.com")
    approver = _make_user(db, "approver_gy_spec@test.example.com")
    _make_company(db, organization.id, country="GY")
    rajesh = _make_gy_employee(db, organization.id, code="GYSP1", name="Rajesh Persaud")
    devi = _make_gy_employee(db, organization.id, code="GYSP2", name="Devi Ramsaroop",
                             compliance_fields={"gra_tin": "7654321"})
    _make_gy_run_with_payslip(db, organization.id, rajesh.id, date(2026, 1, 30), employee_name="Rajesh Persaud",
                              gross_pay=400000, tds=61080, social_security=15680, employer_social_security=23520,
                              total_deductions=76760, net_pay=323240)
    for day in (9, 16):
        run, _item = _make_gy_run_with_payslip(db, organization.id, devi.id, date(2026, 1, day), employee_name="Devi Ramsaroop",
                                               gross_pay=70000, tds=0, social_security=3618.44,
                                               employer_social_security=5427.66, total_deductions=3618.44, net_pay=66381.56)
        run.pay_schedule = "Weekly"
    db.commit()
    records.record(db, organization.id, record_type="GY_GRA_PAYMENT", period_key="2026-01",
                   data={"amount": 61080, "paidDate": "2026-02-13"})
    records.record(db, organization.id, record_type="GY_NIS_PAYMENT", period_key="2026-01",
                   data={"amount": 57292.20, "paidDate": "2026-02-13"})

    def make(report_type):
        return _seed_gy_template(db, creator, approver, report_type, f"{report_type}-SPEC").id

    form5 = service.generate_gy_form_5(db, organization.id, make("GY_FORM_5"), 2026, 1).rendered_data
    assert form5["dueDate"] == "2026-02-16"                      # 14 Feb 2026 is a Saturday
    assert "knownGaps" not in form5
    raj = [r for r in form5["formSections"][0]["rows"] if r.get("employee") == "Rajesh Persaud"][0]
    assert (raj["allowance"], raj["nis"], raj["chargeable"], raj["paye"]) == (140000, 15680, 244320, 61080)
    assert raj["gross"] - raj["nis"] - raj["paye"] == 323240
    summary = {r["key"]: r["value"] for r in form5["formSections"][1]["rows"]}
    assert summary["paid"] == 61080 and summary["balance"] == 0
    codes = {w["code"] for w in form5["validation"]}
    assert "EMPLOYEE_TIN_MISSING" not in codes

    f2_template = make("GY_NIS_SCHEDULE")
    f2 = service.generate_gy_nis_schedule(db, organization.id, f2_template, 2026, 1).rendered_data
    rows = f2["formSections"][0]["rows"]
    assert [r["employee"] for r in rows if not r.get("total")] == ["Rajesh Persaud"]
    # The NIS Number saved under Edit organization is the employer's number on the form's totals too.
    company = service.get_company_details(db, organization.id)
    company.tax_identifiers = {"nis_number": "NIS-7654321"}
    db.commit()
    again = service.generate_gy_nis_schedule(db, organization.id, f2_template, 2026, 1).rendered_data
    assert again["employerTotals"]["employer_nis_number"] == "NIS-7654321"
    assert "NIS_EMPLOYER_MISSING" not in {w["code"] for w in again["validation"]}
    assert (rows[0]["insurable"], rows[0]["employeeShare"], rows[0]["employerShare"]) == (280000, 15680, 23520)
    assert rows[0]["nis"] == "XXS-001"                            # last 4 letters/digits shown
    assert f2["dueDate"] == "2026-02-16"

    f6_template = make("GY_NIS_F200F6")
    f6 = service.generate_gy_nis_f200f6(db, organization.id, f6_template, 2026, 1).rendered_data
    weeks = [r for r in f6["formSections"][0]["rows"] if not r.get("total")]
    assert [(r["week"], r["insurable"]) for r in weeks] == [("2026-01-09", 64615), ("2026-01-16", 64615)]
    assert any(w["code"] == "NIS_NUMBER_MISSING" for w in f6["validation"])   # Devi has no NIS number
    february = service.generate_gy_nis_f200f6(db, organization.id, f6_template, 2026, 2).rendered_data
    assert february["formSections"][0]["key"] == "notRequired"

    f3 = service.generate_gy_nis_f200f3(db, organization.id, make("GY_NIS_F200F3"), 2026, 1).rendered_data
    total = f3["formSections"][0]["rows"][-1]
    assert total["total"] is True and total["employees"] == 2 and total["totalNis"] == 57292.20
    pay = {r["key"]: r["value"] for r in f3["formSections"][1]["rows"]}
    assert pay["paid"] == 57292.20 and pay["balance"] == 0

    form2 = service.generate_gy_form_2(db, organization.id, make("GY_FORM_2"), 2026).rendered_data
    assert form2["dueDate"] == "2027-02-01"                      # 31 Jan 2027 is a Sunday
    assert "knownGaps" not in form2
    check = form2["formSections"][1]["rows"]
    assert check[0]["month"] == "January 2026" and check[0]["result"] == "Matches"
    assert check[1]["result"] == "No payroll"

    from tests.test_ky_report_forms import _assert_form_pdfs_print

    _assert_form_pdfs_print(db, organization.id)   # Caribbean reports 2 P6: every form prints as a form-style PDF


def test_pr_tt_jm_gy_forms_have_a_form_style_pdf_on_both_sides():
    """Caribbean reports 2 P6 (2026-12-28): the PR / TT / JM / GY Category A and B forms are listed for the form-style
    PDF in the backend and the frontend; on forms where "nis" is an amount it is never swapped for a number."""
    from pathlib import Path

    from app.modules.payroll import uk_ca_form_pdf

    forms = {t for t, (country, *_rest) in uk_ca_form_pdf.FORMS.items() if country in ("PR", "TT", "JM", "GY")}
    assert len(forms) == 22
    renderer = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "modules" / "payroll" / "Reports"
                / "templateReportRenderer.js").read_text(encoding="utf-8")
    assert all(f'"{t}"' in renderer for t in forms)
    for amount_form in ("TT_MONTHLY_RETURN", "JM_S01", "GY_FORM_5"):
        assert "nis" not in (uk_ca_form_pdf._FORM_ID_KEYS.get(amount_form)
                             or uk_ca_form_pdf._ID_KEYS[uk_ca_form_pdf.FORMS[amount_form][0]])

