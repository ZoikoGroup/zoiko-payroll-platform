"""
tests/test_do_report_forms.py
------------------------------
Dominican Republic's real named statutory forms (Caribbean forms
gap-closure, country #5, 2026-09-23): DGII IR-3 (monthly withholding
declaration) + TSS/SUIR contribution submission — both bespoke,
per-employee-row cross-run aggregations (same shape as Guyana's Form
5/Trinidad's Monthly Return/Jamaica's S01/Barbados's TAMIS return) —
and IR-13 (annual withholding declaration), which reuses the existing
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


def _make_do_employee(db, organization_id, code, name="DO Employee", **overrides):
    from app.modules.payroll.models import PayrollEmployee

    fields = dict(compliance_fields={"cedula": "001-1234567-8"})
    fields.update(overrides)
    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=name, **fields)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def _make_do_run_with_payslip(db, organization_id, employee_id, pay_date, *, status="Approved", employee_name="DO Employee", **overrides):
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
        gross_pay=100000, tds=12000, social_security=3800, employer_social_security=3800,
        employee_pension=2870, employer_pension=2870, employer_payroll_tax=1780, employer_ni=1000,
        total_deductions=18670, net_pay=81330,
    )
    fields.update(overrides)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
        employee_name=employee_name, country_code="DO", **fields,
    )
    db.add(item)
    db.commit()
    return run, item


def _build_do_ir3_template(db, creator, approver, key="DO-IR3-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="DGII IR-3", reportType="DO_IR3",
            jurisdictionCountry="DO", reportingYear="2026", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("employer_name", "Employer Name", "name"),
        ("employer_rnc", "RNC", "tax_no"),
    ):
        service.upsert_report_field(
            db, employer_info.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="text",
                dataSourceKind="EMPLOYER_PROFILE", sourceColumn=source_column,
            ), actor_id=creator.id,
        )
    totals = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="Employer Totals (Gross Pay / ISR)"),
        actor_id=creator.id,
    )
    for field_key, source_column in (
        ("total_employee_count", "gross_pay"),
        ("total_gross_pay", "gross_pay"),
        ("total_isr_withheld", "tds"),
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


def _build_do_tss_suir_template(db, creator, approver, key="DO-TSS-SUIR-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="TSS/SUIR", reportType="DO_TSS_SUIR",
            jurisdictionCountry="DO", reportingYear="2026", documentScope="AGGREGATE",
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
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="Employer Totals"), actor_id=creator.id,
    )
    for field_key, source_column in (
        ("total_employee_count", "gross_pay"),
        ("total_gross_pay", "gross_pay"),
        ("total_sfs_employee", "social_security"),
        ("total_sfs_employer", "employer_social_security"),
        ("total_pension_employee", "employee_pension"),
        ("total_pension_employer", "employer_pension"),
        ("total_srl_employer", "employer_payroll_tax"),
        ("total_infotep_employer", "employer_ni"),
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


def _build_do_ir13_template(db, creator, approver, key="DO-IR13-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="DGII IR-13", reportType="IR13",
            jurisdictionCountry="DO", reportingYear="2026", documentScope="PER_EMPLOYEE",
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
        db, template.id, ReportTemplateComponentUpsert(componentKey="tax", label="ISR (YTD)"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, tax.id, ReportTemplateFieldUpsert(
            fieldKey="tds_ytd", label="ISR YTD", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds", aggregation="SUM_YTD",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


# ── DGII IR-3 ────────────────────────────────────────────────────────

def test_generate_do_ir3_aggregates_two_employees_across_multiple_runs_same_month(db, organization):
    creator = _make_user(db, "creator_doir3a@test.example.com")
    approver = _make_user(db, "approver_doir3a@test.example.com")
    _make_company(db, organization.id, country="DO")
    emp1 = _make_do_employee(db, organization.id, code="DOIR3A1", name="Yolanda Peña")
    emp2 = _make_do_employee(db, organization.id, code="DOIR3A2", name="Rafael Cruz")

    _make_do_run_with_payslip(db, organization.id, emp1.id, date(2026, 3, 7), gross_pay=50000, tds=6000, employee_name="Yolanda Peña")
    _make_do_run_with_payslip(db, organization.id, emp1.id, date(2026, 3, 14), gross_pay=50000, tds=6000, employee_name="Yolanda Peña")
    _make_do_run_with_payslip(db, organization.id, emp2.id, date(2026, 3, 21), gross_pay=120000, tds=18000, employee_name="Rafael Cruz")

    template = _build_do_ir3_template(db, creator, approver)
    generated = service.generate_do_ir3(db, organization.id, template.id, 2026, 3, actor_id=creator.id)

    assert generated.report_type == "DO_IR3"
    assert generated.scope_key == "PERIOD:2026-03-01:2026-03-31"
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_employee_count"] == 2
    assert totals["total_gross_pay"] == 220000.0
    assert totals["total_isr_withheld"] == 30000.0

    rows = {r["employeeName"]: r for r in generated.rendered_data["employeeRows"]}
    assert rows["Yolanda Peña"]["grossPay"] == 100000.0  # 2 runs summed into ONE row
    assert rows["Yolanda Peña"]["cedula"] == "001-1234567-8"
    assert rows["Rafael Cruz"]["grossPay"] == 120000.0


def test_generate_do_ir3_excludes_other_months_and_unfinalized_runs(db, organization):
    creator = _make_user(db, "creator_doir3b@test.example.com")
    approver = _make_user(db, "approver_doir3b@test.example.com")
    _make_company(db, organization.id, country="DO")
    employee = _make_do_employee(db, organization.id, code="DOIR3B")

    _make_do_run_with_payslip(db, organization.id, employee.id, date(2026, 3, 10), gross_pay=60000)
    _make_do_run_with_payslip(db, organization.id, employee.id, date(2026, 4, 5), gross_pay=99999)
    _make_do_run_with_payslip(db, organization.id, employee.id, date(2026, 3, 20), gross_pay=99999, status="Draft")

    template = _build_do_ir3_template(db, creator, approver, key="DO-IR3-EXCLUDE-TEST")
    generated = service.generate_do_ir3(db, organization.id, template.id, 2026, 3, actor_id=creator.id)
    assert generated.rendered_data["employerTotals"]["total_gross_pay"] == 60000.0
    assert len(generated.rendered_data["employeeRows"]) == 1


def test_generate_do_ir3_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_doir3c@test.example.com")
    approver = _make_user(db, "approver_doir3c@test.example.com")
    _make_company(db, organization.id, country="DO")
    template = _build_template(db, creator, approver, country="DO", version="doir3-neg")
    with pytest.raises(BadRequestException):
        service.generate_do_ir3(db, organization.id, template.id, 2026, 3)


def test_generate_do_ir3_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_doir3d@test.example.com")
    approver = _make_user(db, "approver_doir3d@test.example.com")
    _make_company(db, organization.id, country="DO")
    employee = _make_do_employee(db, organization.id, code="DOIR3D")
    _make_do_run_with_payslip(db, organization.id, employee.id, date(2026, 3, 10))

    template = _build_do_ir3_template(db, creator, approver, key="DO-IR3-SUPERSEDE-TEST")
    first = service.generate_do_ir3(db, organization.id, template.id, 2026, 3, actor_id=creator.id)
    second = service.generate_do_ir3(db, organization.id, template.id, 2026, 3, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── TSS/SUIR ─────────────────────────────────────────────────────────

def test_generate_do_tss_suir_aggregates_employees_for_the_month(db, organization):
    creator = _make_user(db, "creator_dotss_a@test.example.com")
    approver = _make_user(db, "approver_dotss_a@test.example.com")
    _make_company(db, organization.id, country="DO")
    emp1 = _make_do_employee(db, organization.id, code="DOTSSA1", name="Yolanda Peña")
    emp2 = _make_do_employee(db, organization.id, code="DOTSSA2", name="Rafael Cruz")

    _make_do_run_with_payslip(db, organization.id, emp1.id, date(2026, 5, 8), gross_pay=70000, social_security=2660, employer_social_security=2660, employee_name="Yolanda Peña")
    _make_do_run_with_payslip(db, organization.id, emp2.id, date(2026, 5, 22), gross_pay=90000, social_security=3420, employer_social_security=3420, employee_name="Rafael Cruz")

    template = _build_do_tss_suir_template(db, creator, approver)
    generated = service.generate_do_tss_suir(db, organization.id, template.id, 2026, 5, actor_id=creator.id)

    assert generated.report_type == "DO_TSS_SUIR"
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_employee_count"] == 2
    assert totals["total_gross_pay"] == 160000.0
    assert totals["total_sfs_employee"] == 6080.0
    assert totals["total_sfs_employer"] == 6080.0


def test_generate_do_tss_suir_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_dotss_b@test.example.com")
    approver = _make_user(db, "approver_dotss_b@test.example.com")
    _make_company(db, organization.id, country="DO")
    template = _build_template(db, creator, approver, country="DO", version="dotss-neg")
    with pytest.raises(BadRequestException):
        service.generate_do_tss_suir(db, organization.id, template.id, 2026, 5)


# ── IR-13 (generic mapper reuse) ─────────────────────────────────────

def test_generate_do_ir13_sums_ytd_via_generic_mapper(db, organization):
    creator = _make_user(db, "creator_doir13_a@test.example.com")
    approver = _make_user(db, "approver_doir13_a@test.example.com")
    _make_company(db, organization.id, country="DO")
    employee = _make_do_employee(db, organization.id, code="DOIR13A", name="Yolanda Peña")

    _make_do_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 31), gross_pay=100000, tds=12000, employee_name="Yolanda Peña")
    _make_do_run_with_payslip(db, organization.id, employee.id, date(2026, 2, 28), gross_pay=100000, tds=12000, employee_name="Yolanda Peña")

    template = _build_do_ir13_template(db, creator, approver)
    generated = service.generate_uk_employee_report(
        db, organization.id, template.id, employee.id, date(2026, 12, 31), actor_id=creator.id,
    )
    assert generated.report_type == "IR13"
    values = generated.rendered_data["employees"][0]["values"]
    assert values["employee_name"] == "Yolanda Peña"
    assert values["tds_ytd"] == 24000.0


# ── Bugs 15 / 16 (2026-12-16): IR-4, TSS novelties, TSS payment, INFOTEP, payslip / bank / journal, filing calendar ──

def _seed_do_template(db, report_type, creator, approver):
    from scripts.seed_statutory_report_templates import _do_templates, _seed_template

    (definition,) = [t for t in _do_templates() if t["report_type"] == report_type]
    template = _seed_template(db, country="DO", reporting_year="2026", **definition)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_do_seeded_templates_pass_the_component_and_field_allow_lists(db, organization):
    from scripts.seed_statutory_report_templates import _do_templates

    creator = _make_user(db, "creator_doseed@test.example.com")
    approver = _make_user(db, "approver_doseed@test.example.com")
    types = [t["report_type"] for t in _do_templates()]
    assert types == ["DO_IR4", "DO_TSS_NOVELTIES", "DO_TSS_PAYMENT", "DO_INFOTEP", "DO_PAYSLIP", "DO_BANK_PAYMENT",
                     "DO_PAYROLL_JOURNAL"]
    for report_type in types:
        template = _seed_do_template(db, report_type, creator, approver)
        assert template.status == "Active" and template.jurisdiction_country == "DO"


def test_do_ir4_is_the_per_employee_detail_ir3_totals(db, organization):
    creator = _make_user(db, "creator_doir4@test.example.com")
    approver = _make_user(db, "approver_doir4@test.example.com")
    _make_company(db, organization.id, country="DO")
    emp1 = _make_do_employee(db, organization.id, code="DOIR4A", name="Yolanda Peña")
    emp2 = _make_do_employee(db, organization.id, code="DOIR4B", name="Rafael Cruz")
    _make_do_run_with_payslip(db, organization.id, emp1.id, date(2026, 3, 14), gross_pay=50000, tds=6000, employee_name="Yolanda Peña")
    _make_do_run_with_payslip(db, organization.id, emp2.id, date(2026, 3, 21), gross_pay=120000, tds=18000, employee_name="Rafael Cruz")
    _make_do_run_with_payslip(db, organization.id, emp2.id, date(2026, 3, 28), status="Draft", employee_name="Rafael Cruz")

    ir4 = service.generate_do_ir4(db, organization.id, _seed_do_template(db, "DO_IR4", creator, approver).id, 2026, 3,
                                  actor_id=creator.id)
    ir3 = service.generate_do_ir3(db, organization.id, _build_do_ir3_template(db, creator, approver).id, 2026, 3,
                                  actor_id=creator.id)
    totals = ir4.rendered_data["employerTotals"]
    assert totals["total_gross_pay"] == ir3.rendered_data["employerTotals"]["total_gross_pay"] == 170000.0
    assert totals["total_isr_withheld"] == ir3.rendered_data["employerTotals"]["total_isr_withheld"] == 24000.0
    rows = {r["employeeName"]: r for r in ir4.rendered_data["employeeRows"]}
    assert rows["Yolanda Peña"]["taxableBase"] == 50000 - 3800 - 2870        # gross - SFS - pension (the engine's ISR base)
    assert ir4.rendered_data["dueDate"] == "2026-04-10"
    assert ir4.rendered_data["employer"]["total_taxable_base"] == totals["total_taxable_base"]


def test_do_tss_novelties_lists_hires_and_exits_with_the_next_business_day(db, organization):
    creator = _make_user(db, "creator_donov@test.example.com")
    approver = _make_user(db, "approver_donov@test.example.com")
    _make_company(db, organization.id, country="DO")
    _make_do_employee(db, organization.id, code="DONOV1", name="Ana Hire", country_code="DO", date_of_joining=date(2026, 5, 8))   # Friday
    _make_do_employee(db, organization.id, code="DONOV2", name="Luis Exit", country_code="DO", date_of_joining=date(2024, 1, 2),
                      date_of_leaving=date(2026, 5, 20))                                                                     # Wednesday
    _make_do_employee(db, organization.id, code="DONOV3", name="Old Hire", country_code="DO", date_of_joining=date(2026, 4, 30))
    _make_do_employee(db, organization.id, code="DONOV4", name="Other Country", country_code="JM", date_of_joining=date(2026, 5, 4))

    generated = service.generate_do_tss_novelties(
        db, organization.id, _seed_do_template(db, "DO_TSS_NOVELTIES", creator, approver).id, 2026, 5, actor_id=creator.id)
    assert [(r["employeeName"], r["event"], r["eventDate"], r["reportBy"]) for r in generated.rendered_data["novelties"]] == [
        ("Ana Hire", "HIRE", "2026-05-08", "2026-05-11"),          # Friday -> Monday
        ("Luis Exit", "EXIT", "2026-05-20", "2026-05-21"),
    ]
    assert generated.rendered_data["employerTotals"]["total_hires"] == 1
    assert generated.rendered_data["employerTotals"]["total_exits"] == 1


def test_do_tss_payment_equals_tss_suir_and_is_due_the_third_business_day(db, organization):
    creator = _make_user(db, "creator_dopay@test.example.com")
    approver = _make_user(db, "approver_dopay@test.example.com")
    _make_company(db, organization.id, country="DO")
    employee = _make_do_employee(db, organization.id, code="DOPAY1", name="Yolanda Peña")
    _make_do_run_with_payslip(db, organization.id, employee.id, date(2026, 7, 28), employee_name="Yolanda Peña")
    tss = service.generate_do_tss_suir(db, organization.id, _build_do_tss_suir_template(db, creator, approver).id, 2026, 7,
                                       actor_id=creator.id)
    pay = service.generate_do_tss_payment(
        db, organization.id, _seed_do_template(db, "DO_TSS_PAYMENT", creator, approver).id, 2026, 7, actor_id=creator.id)
    due = pay.rendered_data["amountDue"]
    t = tss.rendered_data["employerTotals"]
    assert due["sfsEmployee"] + due["sfsEmployer"] == t["total_sfs_employee"] + t["total_sfs_employer"]
    assert due["total"] == 3800 + 3800 + 2870 + 2870 + 1780 + 1000
    assert pay.rendered_data["dueDate"] == "2026-08-05"                 # Mon 3, Tue 4, Wed 5 August
    assert pay.rendered_data["tssSuir"]["reportId"] == tss.id
    assert pay.rendered_data["payment"] == {"paidOn": None, "amountPaid": None, "receiptReference": None, "paidBy": None}


def test_do_infotep_is_the_employer_one_percent(db, organization):
    creator = _make_user(db, "creator_doinf@test.example.com")
    approver = _make_user(db, "approver_doinf@test.example.com")
    _make_company(db, organization.id, country="DO")
    employee = _make_do_employee(db, organization.id, code="DOINF1", name="Yolanda Peña")
    _make_do_run_with_payslip(db, organization.id, employee.id, date(2026, 2, 27), gross_pay=100000, employer_ni=1000,
                              employee_name="Yolanda Peña")
    generated = service.generate_do_infotep(
        db, organization.id, _seed_do_template(db, "DO_INFOTEP", creator, approver).id, 2026, 2, actor_id=creator.id)
    (row,) = generated.rendered_data["employeeRows"]
    assert row["infotepEmployer"] == 1000.0 == row["grossPay"] * 0.01
    assert generated.rendered_data["employerTotals"]["total_infotep_employer"] == 1000.0
    assert generated.rendered_data["dueDate"] == "2026-03-04"


def test_do_monthly_generators_refuse_other_template_types(db, organization):
    creator = _make_user(db, "creator_dowrong@test.example.com")
    approver = _make_user(db, "approver_dowrong@test.example.com")
    ir3 = _build_do_ir3_template(db, creator, approver)
    for generate in (service.generate_do_ir4, service.generate_do_tss_novelties, service.generate_do_tss_payment,
                     service.generate_do_infotep):
        with pytest.raises(BadRequestException):
            generate(db, organization.id, ir3.id, 2026, 3, actor_id=creator.id)


def test_do_filing_calendar_2026_has_the_catalogue_due_dates():
    """Bug 16: no Dominican Republic due dates were seeded at all."""
    from scripts.seed_statutory_report_templates import do_filing_calendar_2026

    rows = {(r[0], r[1]): r[3] for r in do_filing_calendar_2026()}
    assert len(rows) == 12 * 5 + 1
    assert rows[("DO_IR3", "2026-01")] == rows[("DO_IR4", "2026-01")] == date(2026, 2, 10)
    assert rows[("DO_IR3", "2026-09")] == date(2026, 10, 12)                       # Sat 10 Oct -> Mon 12
    assert rows[("DO_TSS_SUIR", "2026-07")] == rows[("DO_TSS_PAYMENT", "2026-07")] == rows[("DO_INFOTEP", "2026-07")] \
        == date(2026, 8, 5)
    assert rows[("DO_TSS_SUIR", "2026-12")] == date(2027, 1, 5)
    assert rows[("IR13", "ANNUAL")] == date(2027, 3, 1)                            # Sun 28 Feb 2027 -> Mon 1 Mar
    assert all(d.weekday() < 5 for d in rows.values())
    assert not any(k[0] == "DO_TSS_NOVELTIES" for k in rows)                       # event-driven
