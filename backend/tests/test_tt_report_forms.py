"""
tests/test_tt_report_forms.py
------------------------------
Trinidad and Tobago's real named statutory forms (Caribbean forms
gap-closure, country #2, 2026-09-23): Monthly PAYE/Health Surcharge
Return + NIBTT contribution data — both bespoke, per-employee-row
cross-run aggregations (same shape as Guyana's Form 5/NIS Schedule) —
and TD4 (annual employee certificate), which reuses the existing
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


def _make_tt_employee(db, organization_id, code, name="TT Employee", **overrides):
    from app.modules.payroll.models import PayrollEmployee

    fields = dict(compliance_fields={"bir_file_number": "123456789", "nibtt_number": "NIBTT-001"})
    fields.update(overrides)
    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=name, **fields)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def _make_tt_run_with_payslip(db, organization_id, employee_id, pay_date, *, status="Approved", employee_name="TT Employee", **overrides):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(
        organization_id=organization_id, period_label=str(pay_date),
        period_start=pay_date.replace(day=1), period_end=pay_date, pay_date=pay_date,
        status=status,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    fields = dict(gross_pay=100000, tds=15000, professional_tax=469, social_security=5600, employer_social_security=8400, total_deductions=21069, net_pay=78931)
    fields.update(overrides)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
        employee_name=employee_name, country_code="TT", **fields,
    )
    db.add(item)
    db.commit()
    return run, item


def _build_tt_monthly_return_template(db, creator, approver, key="TT-MONTHLY-RETURN-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="Monthly PAYE / Health Surcharge Return", reportType="TT_MONTHLY_RETURN",
            jurisdictionCountry="TT", reportingYear="2026", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("employer_name", "Employer Name", "name"),
        ("employer_bir_number", "BIR File Number", "tax_no"),
    ):
        service.upsert_report_field(
            db, employer_info.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="text",
                dataSourceKind="EMPLOYER_PROFILE", sourceColumn=source_column,
            ), actor_id=creator.id,
        )
    totals = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="Employer Totals (PAYE / Health Surcharge / NIS)"),
        actor_id=creator.id,
    )
    for field_key, source_column in (
        ("total_employee_count", "gross_pay"),
        ("total_salary_wages", "gross_pay"),
        ("total_paye_tax_deducted", "tds"),
        ("total_health_surcharge", "professional_tax"),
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


def _build_tt_nibtt_data_template(db, creator, approver, key="TT-NIBTT-DATA-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="NIBTT Contribution Data", reportType="TT_NIBTT_DATA",
            jurisdictionCountry="TT", reportingYear="2026", documentScope="AGGREGATE",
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


def _build_tt_td4_template(db, creator, approver, key="TT-TD4-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="TD4", reportType="TD4",
            jurisdictionCountry="TT", reportingYear="2026", documentScope="PER_EMPLOYEE",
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
    tax = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="tax", label="PAYE / Health Surcharge (YTD)"), actor_id=creator.id,
    )
    for field_key, source_column in (("tds_ytd", "tds"), ("professional_tax_ytd", "professional_tax")):
        service.upsert_report_field(
            db, tax.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=field_key, fieldType="currency",
                dataSourceKind="PAYSLIP_ITEM", sourceColumn=source_column, aggregation="SUM_YTD",
            ), actor_id=creator.id,
        )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


# ── Monthly PAYE / Health Surcharge Return ───────────────────────────

def test_generate_tt_monthly_return_aggregates_two_employees_across_multiple_runs_same_month(db, organization):
    creator = _make_user(db, "creator_ttmra@test.example.com")
    approver = _make_user(db, "approver_ttmra@test.example.com")
    _make_company(db, organization.id, country="TT")
    emp1 = _make_tt_employee(db, organization.id, code="TTMRA1", name="Kavita Ramnarine")
    emp2 = _make_tt_employee(db, organization.id, code="TTMRA2", name="Marcus Bharath")

    _make_tt_run_with_payslip(db, organization.id, emp1.id, date(2026, 4, 7), gross_pay=50000, tds=7000, professional_tax=469, social_security=2800, employer_social_security=4200, employee_name="Kavita Ramnarine")
    _make_tt_run_with_payslip(db, organization.id, emp1.id, date(2026, 4, 14), gross_pay=50000, tds=7000, professional_tax=469, social_security=2800, employer_social_security=4200, employee_name="Kavita Ramnarine")
    _make_tt_run_with_payslip(db, organization.id, emp2.id, date(2026, 4, 21), gross_pay=120000, tds=18000, professional_tax=469, social_security=6720, employer_social_security=10080, employee_name="Marcus Bharath")

    template = _build_tt_monthly_return_template(db, creator, approver)
    generated = service.generate_tt_monthly_return(db, organization.id, template.id, 2026, 4, actor_id=creator.id)

    assert generated.report_type == "TT_MONTHLY_RETURN"
    assert generated.scope_key == "PERIOD:2026-04-01:2026-04-30"
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_employee_count"] == 2
    assert totals["total_salary_wages"] == 220000.0
    assert totals["total_paye_tax_deducted"] == 32000.0
    assert totals["total_health_surcharge"] == 1407.0

    rows = {r["employeeName"]: r for r in generated.rendered_data["employeeRows"]}
    assert rows["Kavita Ramnarine"]["salaryWages"] == 100000.0  # 2 runs summed into ONE row
    assert rows["Kavita Ramnarine"]["birFileNumber"] == "123456789"
    assert rows["Marcus Bharath"]["salaryWages"] == 120000.0


def test_generate_tt_monthly_return_excludes_other_months_and_unfinalized_runs(db, organization):
    creator = _make_user(db, "creator_ttmrb@test.example.com")
    approver = _make_user(db, "approver_ttmrb@test.example.com")
    _make_company(db, organization.id, country="TT")
    employee = _make_tt_employee(db, organization.id, code="TTMRB")

    _make_tt_run_with_payslip(db, organization.id, employee.id, date(2026, 4, 10), gross_pay=60000)
    _make_tt_run_with_payslip(db, organization.id, employee.id, date(2026, 5, 5), gross_pay=99999)
    _make_tt_run_with_payslip(db, organization.id, employee.id, date(2026, 4, 20), gross_pay=99999, status="Draft")

    template = _build_tt_monthly_return_template(db, creator, approver, key="TT-MONTHLY-RETURN-EXCLUDE-TEST")
    generated = service.generate_tt_monthly_return(db, organization.id, template.id, 2026, 4, actor_id=creator.id)
    assert generated.rendered_data["employerTotals"]["total_salary_wages"] == 60000.0
    assert len(generated.rendered_data["employeeRows"]) == 1


def test_generate_tt_monthly_return_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_ttmrc@test.example.com")
    approver = _make_user(db, "approver_ttmrc@test.example.com")
    _make_company(db, organization.id, country="TT")
    template = _build_template(db, creator, approver, country="TT", version="ttmr-neg")
    with pytest.raises(BadRequestException):
        service.generate_tt_monthly_return(db, organization.id, template.id, 2026, 4)


def test_generate_tt_monthly_return_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_ttmrd@test.example.com")
    approver = _make_user(db, "approver_ttmrd@test.example.com")
    _make_company(db, organization.id, country="TT")
    employee = _make_tt_employee(db, organization.id, code="TTMRD")
    _make_tt_run_with_payslip(db, organization.id, employee.id, date(2026, 4, 10))

    template = _build_tt_monthly_return_template(db, creator, approver, key="TT-MONTHLY-RETURN-SUPERSEDE-TEST")
    first = service.generate_tt_monthly_return(db, organization.id, template.id, 2026, 4, actor_id=creator.id)
    second = service.generate_tt_monthly_return(db, organization.id, template.id, 2026, 4, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── NIBTT contribution data ───────────────────────────────────────────

def test_generate_tt_nibtt_data_buckets_weeks_and_aggregates_employees(db, organization):
    creator = _make_user(db, "creator_ttnis_a@test.example.com")
    approver = _make_user(db, "approver_ttnis_a@test.example.com")
    _make_company(db, organization.id, country="TT")
    emp1 = _make_tt_employee(db, organization.id, code="TTNISA1", name="Kavita Ramnarine", compliance_fields={"nibtt_number": "NIBTT-100"})

    # Two weeks within the same month for the same employee — must both
    # be captured (in separate week buckets) AND correctly summed into
    # the employer/employee totals.
    _make_tt_run_with_payslip(db, organization.id, emp1.id, date(2026, 6, 5), gross_pay=25000, social_security=1400, employer_social_security=2100, employee_name="Kavita Ramnarine")
    _make_tt_run_with_payslip(db, organization.id, emp1.id, date(2026, 6, 12), gross_pay=25000, social_security=1400, employer_social_security=2100, employee_name="Kavita Ramnarine")

    template = _build_tt_nibtt_data_template(db, creator, approver)
    generated = service.generate_tt_nibtt_data(db, organization.id, template.id, 2026, 6, actor_id=creator.id)

    assert generated.report_type == "TT_NIBTT_DATA"
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_insurable_earnings"] == 50000.0
    assert totals["total_nis_employee"] == 2800.0
    assert totals["total_nis_employer"] == 4200.0

    row = generated.rendered_data["employeeRows"][0]
    assert row["nibttNumber"] == "NIBTT-100"
    assert row["insurableEarnings"] == 50000.0
    assert "week1" in row["weeks"]
    assert "week2" in row["weeks"]
    assert row["weeks"]["week1"]["earnings"] == 25000.0
    assert row["weeks"]["week2"]["earnings"] == 25000.0


def test_generate_tt_nibtt_data_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_ttnis_b@test.example.com")
    approver = _make_user(db, "approver_ttnis_b@test.example.com")
    _make_company(db, organization.id, country="TT")
    template = _build_template(db, creator, approver, country="TT", version="ttnis-neg")
    with pytest.raises(BadRequestException):
        service.generate_tt_nibtt_data(db, organization.id, template.id, 2026, 6)


# ── TD4 (generic mapper reuse) ────────────────────────────────────────

def test_generate_tt_td4_sums_ytd_via_generic_mapper(db, organization):
    creator = _make_user(db, "creator_tttd4_a@test.example.com")
    approver = _make_user(db, "approver_tttd4_a@test.example.com")
    _make_company(db, organization.id, country="TT")
    employee = _make_tt_employee(db, organization.id, code="TTTD4A", name="Kavita Ramnarine")

    _make_tt_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 31), gross_pay=100000, tds=14000, professional_tax=469, employee_name="Kavita Ramnarine")
    _make_tt_run_with_payslip(db, organization.id, employee.id, date(2026, 2, 28), gross_pay=100000, tds=14000, professional_tax=469, employee_name="Kavita Ramnarine")

    template = _build_tt_td4_template(db, creator, approver)
    generated = service.generate_uk_employee_report(
        db, organization.id, template.id, employee.id, date(2026, 12, 31), actor_id=creator.id,
    )
    assert generated.report_type == "TD4"
    values = generated.rendered_data["employees"][0]["values"]
    assert values["employee_name"] == "Kavita Ramnarine"
    assert values["tds_ytd"] == 28000.0
    assert values["professional_tax_ytd"] == 938.0


# ── Bugs 17 / 18 (2026-12-16): PAYE annual return / TD4 summary, NIS remittance, payslip / bank / journal, calendar ──

def _seed_tt_template(db, report_type, creator, approver):
    from scripts.seed_statutory_report_templates import _seed_template, _tt_templates

    (definition,) = [t for t in _tt_templates() if t["report_type"] == report_type]
    template = _seed_template(db, country="TT", reporting_year="2026", **definition)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_tt_seeded_templates_pass_the_component_and_field_allow_lists(db, organization):
    from scripts.seed_statutory_report_templates import _tt_templates

    creator = _make_user(db, "creator_ttseed@test.example.com")
    approver = _make_user(db, "approver_ttseed@test.example.com")
    types = [t["report_type"] for t in _tt_templates()]
    assert types == ["TT_PAYE_ANNUAL_RETURN", "TT_NIS_REMITTANCE", "TT_PAYSLIP", "TT_BANK_PAYMENT", "TT_PAYROLL_JOURNAL"]
    for report_type in types:
        template = _seed_tt_template(db, report_type, creator, approver)
        assert template.status == "Active" and template.jurisdiction_country == "TT"


def test_tt_paye_annual_return_rows_are_each_employees_td4_figures(db, organization):
    creator = _make_user(db, "creator_ttannual@test.example.com")
    approver = _make_user(db, "approver_ttannual@test.example.com")
    _make_company(db, organization.id, country="TT")
    kavita = _make_tt_employee(db, organization.id, code="TTANN1", name="Kavita Ramnarine")
    marcus = _make_tt_employee(db, organization.id, code="TTANN2", name="Marcus Joseph")
    for month_end in (date(2026, 1, 31), date(2026, 2, 28)):
        _make_tt_run_with_payslip(db, organization.id, kavita.id, month_end, gross_pay=100000, tds=14000, professional_tax=469,
                                  employee_name="Kavita Ramnarine")
    _make_tt_run_with_payslip(db, organization.id, marcus.id, date(2026, 6, 30), gross_pay=50000, tds=5000, employee_name="Marcus Joseph")
    _make_tt_run_with_payslip(db, organization.id, marcus.id, date(2026, 7, 31), status="Draft", employee_name="Marcus Joseph")
    _make_tt_run_with_payslip(db, organization.id, marcus.id, date(2027, 1, 31), employee_name="Marcus Joseph")   # next year

    generated = service.generate_tt_paye_annual_return(
        db, organization.id, _seed_tt_template(db, "TT_PAYE_ANNUAL_RETURN", creator, approver).id, 2026, actor_id=creator.id)
    rows = {r["employeeName"]: r for r in generated.rendered_data["employeeRows"]}
    assert rows["Kavita Ramnarine"]["payeTaxDeducted"] == 28000.0 and rows["Kavita Ramnarine"]["healthSurcharge"] == 938.0
    assert rows["Marcus Joseph"]["salaryWages"] == 50000.0                     # Draft run and next year left out
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_salary_wages"] == 250000.0 and totals["total_paye_tax_deducted"] == 33000.0
    assert generated.rendered_data["employer"]["total_paye_tax_deducted"] == 33000.0
    assert generated.rendered_data["dueDate"] == "2027-03-01"                   # Sun 28 Feb 2027 -> Mon 1 Mar
    assert generated.reporting_period == "2026" and generated.scope_key == "PERIOD:2026-01-01:2026-12-31"

    # the TD4 certificate shows the same figures as the employee's row
    td4 = service.generate_uk_employee_report(db, organization.id, _build_tt_td4_template(db, creator, approver).id,
                                              kavita.id, date(2026, 12, 31), actor_id=creator.id)
    assert td4.rendered_data["employees"][0]["values"]["tds_ytd"] == rows["Kavita Ramnarine"]["payeTaxDeducted"]


def test_tt_nis_remittance_amounts_due_date_and_nibtt_link(db, organization):
    creator = _make_user(db, "creator_ttnis@test.example.com")
    approver = _make_user(db, "approver_ttnis@test.example.com")
    _make_company(db, organization.id, country="TT")
    employee = _make_tt_employee(db, organization.id, code="TTNIS1", name="Kavita Ramnarine")
    _make_tt_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 30), employee_name="Kavita Ramnarine")
    remittance = service.generate_tt_nis_remittance(
        db, organization.id, _seed_tt_template(db, "TT_NIS_REMITTANCE", creator, approver).id, 2026, 1, actor_id=creator.id)
    assert remittance.rendered_data["amountDue"] == {"nisEmployee": 5600.0, "nisEmployer": 8400.0, "total": 14000.0,
                                                     "employeeCount": 1}
    assert remittance.rendered_data["dueDate"] == "2026-02-16"                  # Sun 15 Feb -> Mon 16
    assert remittance.rendered_data["nibttData"] is None
    assert remittance.rendered_data["payment"] == {"paidOn": None, "amountPaid": None, "receiptReference": None, "paidBy": None}


def test_tt_new_generators_refuse_other_template_types(db, organization):
    creator = _make_user(db, "creator_ttwrong@test.example.com")
    approver = _make_user(db, "approver_ttwrong@test.example.com")
    monthly = _build_tt_monthly_return_template(db, creator, approver)
    with pytest.raises(BadRequestException):
        service.generate_tt_paye_annual_return(db, organization.id, monthly.id, 2026, actor_id=creator.id)
    with pytest.raises(BadRequestException):
        service.generate_tt_nis_remittance(db, organization.id, monthly.id, 2026, 1, actor_id=creator.id)


def test_tt_filing_calendar_2026_has_the_catalogue_due_dates():
    """Bug 18: no Trinidad and Tobago due dates were seeded at all."""
    from scripts.seed_statutory_report_templates import tt_filing_calendar_2026

    rows = {(r[0], r[1]): r[3] for r in tt_filing_calendar_2026()}
    assert len(rows) == 12 * 3 + 2
    assert rows[("TT_MONTHLY_RETURN", "2026-01")] == rows[("TT_NIBTT_DATA", "2026-01")] \
        == rows[("TT_NIS_REMITTANCE", "2026-01")] == date(2026, 2, 16)            # Sun 15 Feb -> Mon 16
    assert rows[("TT_MONTHLY_RETURN", "2026-05")] == date(2026, 6, 15)
    assert rows[("TT_NIBTT_DATA", "2026-12")] == date(2027, 1, 15)
    assert rows[("TT_PAYE_ANNUAL_RETURN", "ANNUAL")] == rows[("TD4", "ANNUAL")] == date(2027, 3, 1)
    assert all(d.weekday() < 5 for d in rows.values())


def test_tt_specimen_forms_show_sections_payments_and_the_nis_relief(db, organization):
    """Caribbean reports 2 P3 (2026-12-28). Specimen employee Anil, TT$20,000 a month: NIS 734.50, Health Surcharge
    35.75; payroll's PAYE is 3,125.00 (no 70% NIS relief - the report shows the relief, 514.15, and says so; pay is
    not changed). Monthly return and NIB schedule matched to the BIR / NIBTT payments; TD4 Summary and TD4."""
    from app.modules.payroll import statutory_records as records

    creator = _make_user(db, "creator_ttp3@test.example.com")
    approver = _make_user(db, "approver_ttp3@test.example.com")
    _make_company(db, organization.id, country="TT")
    anil = _make_tt_employee(db, organization.id, code="TTP3A", name="Anil Ramdass", country_code="TT",
                             compliance_fields={"bir_file_number": "100234567", "nibtt_number": "NIS-778899"})
    _make_tt_run_with_payslip(db, organization.id, anil.id, date(2026, 1, 30), employee_name="Anil Ramdass",
                              gross_pay=20000, tds=3125, professional_tax=35.75, social_security=734.50,
                              employer_social_security=1469.00, total_deductions=3895.25, net_pay=16104.75)
    records.record(db, organization.id, record_type="TT_BIR_PAYMENT", period_key="2026-01",
                   data={"amount": 3160.75, "paidDate": "2026-02-13", "reference": "BIR-01"})
    records.record(db, organization.id, record_type="TT_NIB_PAYMENT", period_key="2026-01",
                   data={"amount": 2203.50, "paidDate": "2026-02-13"})

    monthly = service.generate_tt_monthly_return(
        db, organization.id, _build_tt_monthly_return_template(db, creator, approver).id, 2026, 1).rendered_data
    row = monthly["formSections"][0]["rows"][0]
    assert (row["paye"], row["hs"], row["nis"], row["relief"]) == (3125.0, 35.75, 734.5, 514.15)
    assert row["id"] == "XXXXX4567" and monthly["dueDate"] == "2026-02-16"
    summary = {r["key"]: r["value"] for r in monthly["formSections"][1]["rows"]}
    assert summary["due"] == 3160.75 and summary["result"] == "Paid in full"
    assert "NIS_RELIEF_NOT_APPLIED" in {w["code"] for w in monthly["validation"]}
    assert "knownGaps" not in monthly

    nib = service.generate_tt_nibtt_data(
        db, organization.id, _build_tt_nibtt_data_template(db, creator, approver).id, 2026, 1).rendered_data
    row = nib["formSections"][0]["rows"][0]
    assert (row["weeks"], row["totalNis"], row["nis"]) == (4, 2203.5, "XXX-XX8899")
    remittance = service.generate_tt_nis_remittance(
        db, organization.id, _seed_tt_template(db, "TT_NIS_REMITTANCE", creator, approver).id, 2026, 1).rendered_data
    assert remittance["payment"]["amountPaid"] == 2203.5 and remittance["payment"]["paidOn"] == "2026-02-13"

    summary = service.generate_tt_paye_annual_return(
        db, organization.id, _seed_tt_template(db, "TT_PAYE_ANNUAL_RETURN", creator, approver).id, 2026).rendered_data
    rows = {r["key"]: r["value"] for r in summary["formSections"][1]["rows"]}
    assert rows["withheld"] == 3160.75 and rows["remitted"] == 3160.75 and rows["difference"] == 0

    td4 = service.generate_tt_td4(db, organization.id, _build_tt_td4_template(db, creator, approver).id, anil.id, "2026")
    boxes = {r["key"]: r["value"] for r in td4.rendered_data["formSections"][0]["rows"]}
    assert boxes["paye"] == 3125.0 and boxes["relief"] == 514.15 and boxes["bir"] == "XXXXX4567"
    assert td4.rendered_data["employees"][0]["values"]["tds_ytd"] == 3125.0

    from tests.test_ky_report_forms import _assert_form_pdfs_print

    _assert_form_pdfs_print(db, organization.id)   # Caribbean reports 2 P6: every form prints as a form-style PDF
