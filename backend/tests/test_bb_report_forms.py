"""
tests/test_bb_report_forms.py
------------------------------
Barbados's real named statutory forms (Caribbean forms gap-closure,
country #4, 2026-09-23): TAMIS Monthly PAYE return + NIS Earnings
Schedule — both bespoke, per-employee-row cross-run aggregations (same
shape as Guyana's Form 5/Trinidad's Monthly Return/Jamaica's S01).
"""
from datetime import date

import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll import service
from app.modules.payroll.schemas import (
    ReportTemplateUpsert, ReportTemplateComponentUpsert, ReportTemplateFieldUpsert,
)

from tests.test_report_templates import _make_user, _make_company, _build_template


def _make_bb_employee(db, organization_id, code, name="BB Employee", **overrides):
    from app.modules.payroll.models import PayrollEmployee

    fields = dict(compliance_fields={"tamis_tin": "123456789", "nis_number": "NIS-001"})
    fields.update(overrides)
    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=name, **fields)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def _make_bb_run_with_payslip(db, organization_id, employee_id, pay_date, *, status="Approved", employee_name="BB Employee", **overrides):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(
        organization_id=organization_id, period_label=str(pay_date),
        period_start=pay_date.replace(day=1), period_end=pay_date, pay_date=pay_date,
        status=status,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    fields = dict(gross_pay=100000, basic_salary=90000, tds=15000, social_security=3000, employer_social_security=3000, employee_pension=1000, employer_pension=1500, total_deductions=22000, net_pay=78000)
    fields.update(overrides)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
        employee_name=employee_name, country_code="BB", **fields,
    )
    db.add(item)
    db.commit()
    return run, item


def _build_bb_tamis_template(db, creator, approver, key="BB-TAMIS-MONTHLY-PAYE-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="TAMIS Monthly PAYE Return", reportType="BB_TAMIS_MONTHLY_PAYE",
            jurisdictionCountry="BB", reportingYear="2026", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    employer_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employer_info", label="Employer Information"),
        actor_id=creator.id,
    )
    for field_key, label, source_column in (
        ("employer_name", "Employer Name", "name"),
        ("employer_tamis_tin", "TAMIS TIN", "tax_no"),
    ):
        service.upsert_report_field(
            db, employer_info.id, ReportTemplateFieldUpsert(
                fieldKey=field_key, label=label, fieldType="text",
                dataSourceKind="EMPLOYER_PROFILE", sourceColumn=source_column,
            ), actor_id=creator.id,
        )
    totals = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="Employer Totals (PAYE / NIS / R&R Levy)"),
        actor_id=creator.id,
    )
    for field_key, source_column in (
        ("total_employee_count", "gross_pay"),
        ("total_remuneration", "gross_pay"),
        ("total_paye_tax_deducted", "tds"),
        ("total_nis_employee", "social_security"),
        ("total_nis_employer", "employer_social_security"),
        ("total_rr_levy_employee", "employee_pension"),
        ("total_rr_levy_employer", "employer_pension"),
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


def _build_bb_nis_schedule_template(db, creator, approver, key="BB-NIS-EARNINGS-SCHEDULE-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="NIS Earnings Schedule", reportType="BB_NIS_EARNINGS_SCHEDULE",
            jurisdictionCountry="BB", reportingYear="2026", documentScope="AGGREGATE",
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


# ── TAMIS Monthly PAYE return ─────────────────────────────────────────

def test_generate_bb_tamis_monthly_paye_aggregates_two_employees_across_multiple_runs_same_month(db, organization):
    creator = _make_user(db, "creator_bbtamisa@test.example.com")
    approver = _make_user(db, "approver_bbtamisa@test.example.com")
    _make_company(db, organization.id, country="BB")
    emp1 = _make_bb_employee(db, organization.id, code="BBTAMISA1", name="Shonda Griffith")
    emp2 = _make_bb_employee(db, organization.id, code="BBTAMISA2", name="Dario Forde")

    _make_bb_run_with_payslip(db, organization.id, emp1.id, date(2026, 7, 7), gross_pay=50000, tds=7000, social_security=1500, employer_social_security=1500, employee_pension=500, employer_pension=750, employee_name="Shonda Griffith")
    _make_bb_run_with_payslip(db, organization.id, emp1.id, date(2026, 7, 14), gross_pay=50000, tds=7000, social_security=1500, employer_social_security=1500, employee_pension=500, employer_pension=750, employee_name="Shonda Griffith")
    _make_bb_run_with_payslip(db, organization.id, emp2.id, date(2026, 7, 21), gross_pay=120000, tds=18000, social_security=3600, employer_social_security=3600, employee_pension=1200, employer_pension=1800, employee_name="Dario Forde")

    template = _build_bb_tamis_template(db, creator, approver)
    generated = service.generate_bb_tamis_monthly_paye(db, organization.id, template.id, 2026, 7, actor_id=creator.id)

    assert generated.report_type == "BB_TAMIS_MONTHLY_PAYE"
    assert generated.scope_key == "PERIOD:2026-07-01:2026-07-31"
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_employee_count"] == 2
    assert totals["total_remuneration"] == 220000.0
    assert totals["total_paye_tax_deducted"] == 32000.0

    rows = {r["employeeName"]: r for r in generated.rendered_data["employeeRows"]}
    assert rows["Shonda Griffith"]["totalRemuneration"] == 100000.0  # 2 runs summed into ONE row
    assert rows["Shonda Griffith"]["tamisTin"] == "123456789"
    assert rows["Dario Forde"]["totalRemuneration"] == 120000.0


def test_generate_bb_tamis_monthly_paye_excludes_other_months_and_unfinalized_runs(db, organization):
    creator = _make_user(db, "creator_bbtamisb@test.example.com")
    approver = _make_user(db, "approver_bbtamisb@test.example.com")
    _make_company(db, organization.id, country="BB")
    employee = _make_bb_employee(db, organization.id, code="BBTAMISB")

    _make_bb_run_with_payslip(db, organization.id, employee.id, date(2026, 7, 10), gross_pay=60000)
    _make_bb_run_with_payslip(db, organization.id, employee.id, date(2026, 8, 5), gross_pay=99999)
    _make_bb_run_with_payslip(db, organization.id, employee.id, date(2026, 7, 20), gross_pay=99999, status="Draft")

    template = _build_bb_tamis_template(db, creator, approver, key="BB-TAMIS-EXCLUDE-TEST")
    generated = service.generate_bb_tamis_monthly_paye(db, organization.id, template.id, 2026, 7, actor_id=creator.id)
    assert generated.rendered_data["employerTotals"]["total_remuneration"] == 60000.0
    assert len(generated.rendered_data["employeeRows"]) == 1


def test_generate_bb_tamis_monthly_paye_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_bbtamisc@test.example.com")
    approver = _make_user(db, "approver_bbtamisc@test.example.com")
    _make_company(db, organization.id, country="BB")
    template = _build_template(db, creator, approver, country="BB", version="bbtamis-neg")
    with pytest.raises(BadRequestException):
        service.generate_bb_tamis_monthly_paye(db, organization.id, template.id, 2026, 7)


def test_generate_bb_tamis_monthly_paye_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_bbtamisd@test.example.com")
    approver = _make_user(db, "approver_bbtamisd@test.example.com")
    _make_company(db, organization.id, country="BB")
    employee = _make_bb_employee(db, organization.id, code="BBTAMISD")
    _make_bb_run_with_payslip(db, organization.id, employee.id, date(2026, 7, 10))

    template = _build_bb_tamis_template(db, creator, approver, key="BB-TAMIS-SUPERSEDE-TEST")
    first = service.generate_bb_tamis_monthly_paye(db, organization.id, template.id, 2026, 7, actor_id=creator.id)
    second = service.generate_bb_tamis_monthly_paye(db, organization.id, template.id, 2026, 7, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── NIS Earnings Schedule ─────────────────────────────────────────────

def test_generate_bb_nis_earnings_schedule_buckets_weeks_and_aggregates_employees(db, organization):
    creator = _make_user(db, "creator_bbnis_a@test.example.com")
    approver = _make_user(db, "approver_bbnis_a@test.example.com")
    _make_company(db, organization.id, country="BB")
    emp1 = _make_bb_employee(db, organization.id, code="BBNISA1", name="Shonda Griffith", compliance_fields={"nis_number": "NIS-100"})

    _make_bb_run_with_payslip(db, organization.id, emp1.id, date(2026, 9, 5), gross_pay=25000, social_security=1400, employer_social_security=2100, employee_name="Shonda Griffith")
    _make_bb_run_with_payslip(db, organization.id, emp1.id, date(2026, 9, 12), gross_pay=25000, social_security=1400, employer_social_security=2100, employee_name="Shonda Griffith")

    template = _build_bb_nis_schedule_template(db, creator, approver)
    generated = service.generate_bb_nis_earnings_schedule(db, organization.id, template.id, 2026, 9, actor_id=creator.id)

    assert generated.report_type == "BB_NIS_EARNINGS_SCHEDULE"
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_insurable_earnings"] == 50000.0
    assert totals["total_nis_employee"] == 2800.0
    assert totals["total_nis_employer"] == 4200.0

    row = generated.rendered_data["employeeRows"][0]
    assert row["nisNumber"] == "NIS-100"
    assert row["roundedEarnings"] == 50000
    assert "week1" in row["weeks"]
    assert "week2" in row["weeks"]
    assert row["weeks"]["week1"]["earnings"] == 25000.0
    assert row["weeks"]["week2"]["earnings"] == 25000.0


def test_generate_bb_nis_earnings_schedule_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_bbnis_b@test.example.com")
    approver = _make_user(db, "approver_bbnis_b@test.example.com")
    _make_company(db, organization.id, country="BB")
    template = _build_template(db, creator, approver, country="BB", version="bbnis-neg")
    with pytest.raises(BadRequestException):
        service.generate_bb_nis_earnings_schedule(db, organization.id, template.id, 2026, 9)


# ── Bugs 28 / 29 (2026-12-16): annual PAYE return, NIS payment record, NIS termination certificate, calendar ────────

def _seed_bb_template(db, report_type, creator, approver):
    from scripts.seed_statutory_report_templates import _bb_templates, _seed_template

    (definition,) = [t for t in _bb_templates() if t["report_type"] == report_type]
    template = _seed_template(db, country="BB", reporting_year="2026", **definition)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_bb_seeded_templates_pass_the_allow_lists(db, organization):
    from scripts.seed_statutory_report_templates import _bb_templates

    creator = _make_user(db, "creator_bbseed@test.example.com")
    approver = _make_user(db, "approver_bbseed@test.example.com")
    assert [t["report_type"] for t in _bb_templates()] == ["BB_ANNUAL_PAYE_RETURN", "BB_NIS_PAYMENT_RECORD",
                                                           "BB_NIS_TERMINATION_CERTIFICATE", "BB_A47_001"]
    for t in _bb_templates():
        assert _seed_bb_template(db, t["report_type"], creator, approver).status == "Active"


def test_bb_annual_paye_return_sums_the_year_from_finalized_payslips(db, organization):
    creator = _make_user(db, "creator_bbannual@test.example.com")
    approver = _make_user(db, "approver_bbannual@test.example.com")
    _make_company(db, organization.id, country="BB")
    a = _make_bb_employee(db, organization.id, code="BBA1", name="Keisha Clarke")
    b = _make_bb_employee(db, organization.id, code="BBA2", name="Andre Holder")
    _make_bb_run_with_payslip(db, organization.id, a.id, date(2026, 1, 31), employee_name="Keisha Clarke")
    _make_bb_run_with_payslip(db, organization.id, a.id, date(2026, 2, 28), employee_name="Keisha Clarke")
    _make_bb_run_with_payslip(db, organization.id, b.id, date(2026, 6, 30), gross_pay=50000, tds=5000, employee_name="Andre Holder")
    _make_bb_run_with_payslip(db, organization.id, b.id, date(2026, 7, 31), status="Draft", employee_name="Andre Holder")
    _make_bb_run_with_payslip(db, organization.id, b.id, date(2027, 1, 31), employee_name="Andre Holder")
    report = service.generate_bb_annual_paye_return(
        db, organization.id, _seed_bb_template(db, "BB_ANNUAL_PAYE_RETURN", creator, approver).id, 2026, actor_id=creator.id)
    rows = {r["employeeName"]: r for r in report.rendered_data["employeeRows"]}
    assert rows["Keisha Clarke"]["payeTaxDeducted"] == 30000.0 and rows["Andre Holder"]["totalRemuneration"] == 50000.0
    assert report.rendered_data["employerTotals"]["total_remuneration"] == 250000.0
    assert report.rendered_data["dueDate"] == "2027-03-31"


def test_bb_nis_payment_record_amounts_and_due_date(db, organization):
    creator = _make_user(db, "creator_bbnis@test.example.com")
    approver = _make_user(db, "approver_bbnis@test.example.com")
    _make_company(db, organization.id, country="BB")
    employee = _make_bb_employee(db, organization.id, code="BBN1", name="Keisha Clarke")
    _make_bb_run_with_payslip(db, organization.id, employee.id, date(2026, 1, 30), employee_name="Keisha Clarke")
    record = service.generate_bb_nis_payment_record(
        db, organization.id, _seed_bb_template(db, "BB_NIS_PAYMENT_RECORD", creator, approver).id, 2026, 1, actor_id=creator.id)
    assert record.rendered_data["amountDue"] == {"nisEmployee": 3000.0, "nisEmployer": 3000.0, "total": 6000.0, "employeeCount": 1}
    assert record.rendered_data["dueDate"] == "2026-02-16"                      # Sun 15 Feb -> Mon 16 Feb
    assert record.rendered_data["payment"]["receiptReference"] is None
    fixes = {w["code"]: w.get("fix") for w in record.rendered_data["validation"]}
    assert fixes["PAYMENT_NOT_RECORDED"] == "records"


def test_bb_nis_termination_certificate_covers_twelve_months_and_needs_a_leaving_date(db, organization):
    creator = _make_user(db, "creator_bbcert@test.example.com")
    approver = _make_user(db, "approver_bbcert@test.example.com")
    _make_company(db, organization.id, country="BB")
    template = _seed_bb_template(db, "BB_NIS_TERMINATION_CERTIFICATE", creator, approver)
    still = _make_bb_employee(db, organization.id, code="BBC1", name="Andre Holder", country_code="BB")
    with pytest.raises(BadRequestException, match="no leaving date"):
        service.generate_bb_nis_termination_certificate(db, organization.id, template.id, still.id, actor_id=creator.id)

    left = _make_bb_employee(db, organization.id, code="BBC2", name="Keisha Clarke", country_code="BB",
                             date_of_joining=date(2024, 5, 1), date_of_leaving=date(2026, 10, 15),
                             compliance_fields={"nis_number": "123456789"})
    _make_bb_run_with_payslip(db, organization.id, left.id, date(2025, 10, 31), employee_name="Keisha Clarke")   # in window
    _make_bb_run_with_payslip(db, organization.id, left.id, date(2025, 9, 30), employee_name="Keisha Clarke")    # before it
    _make_bb_run_with_payslip(db, organization.id, left.id, date(2026, 9, 30), gross_pay=60000, social_security=1800,
                              employee_name="Keisha Clarke")
    report = service.generate_bb_nis_termination_certificate(db, organization.id, template.id, left.id, actor_id=creator.id)
    assert report.rendered_data["period"] == {"from": "2025-11-01", "to": "2026-10-15"}
    assert [r["month"] for r in report.rendered_data["earningsByMonth"]] == ["2026-09"]
    assert report.rendered_data["totals"]["insurableEarnings"] == 60000.0
    assert report.rendered_data["employee"]["nisNumber"] == "1****6789"
    assert "NIS_MISSING" not in [w["code"] for w in report.rendered_data["validation"]]
    left.compliance_fields = {}
    db.commit()
    unnumbered = service.generate_bb_nis_termination_certificate(db, organization.id, template.id, left.id, actor_id=creator.id)
    (missing,) = [w for w in unnumbered.rendered_data["validation"] if w["code"] == "NIS_MISSING"]
    assert missing["fix"] == "employee" and missing["employees"] == [{"id": left.id, "name": "Keisha Clarke"}]
    assert report.rendered_data["employment"] == {"startDate": "2024-05-01", "endDate": "2026-10-15"}


def test_bb_filing_calendar_2026_has_the_confirmed_due_dates():
    """Bug 29: no Barbados due dates were seeded at all."""
    from scripts.seed_statutory_report_templates import bb_filing_calendar_2026

    rows = {(r[0], r[1]): r[3] for r in bb_filing_calendar_2026()}
    assert len(rows) == 12 * 3 + 1
    assert rows[("BB_TAMIS_MONTHLY_PAYE", "2026-01")] == rows[("BB_NIS_PAYMENT_RECORD", "2026-01")] == date(2026, 2, 16)
    assert rows[("BB_NIS_EARNINGS_SCHEDULE", "2026-04")] == date(2026, 5, 15)
    assert rows[("BB_ANNUAL_PAYE_RETURN", "ANNUAL")] == date(2027, 3, 31)
    assert all(d.weekday() < 5 for d in rows.values())


# ── Caribbean reports P3 (2026-12-27): A47:001, A47:004, PAYE annual reconciliation, NIS schedule ──────────────────

def test_bb_specimen_a47_004_nis_schedule_and_annual_reconciliation_with_payments(db, organization):
    """Specimen employee Kemar: BBD 4,500 a month, NIS 11% = 495.00, PAYE 277.92. A47:004 shows allowances (gross -
    basic) and matches the BRA payment; the NIS schedule caps insurable earnings at the monthly ceiling, adds R&R on
    both sides and matches the NIS payment; the annual reconciliation compares PAYE withheld and remitted by month."""
    from app.modules.payroll import statutory_records as records

    creator = _make_user(db, "creator_bbp3@test.example.com")
    approver = _make_user(db, "approver_bbp3@test.example.com")
    _make_company(db, organization.id, country="BB")
    kemar = _make_bb_employee(db, organization.id, code="BBP3A", name="Kemar Clarke", country_code="BB")
    high = _make_bb_employee(db, organization.id, code="BBP3B", name="Anya Best", country_code="BB",
                             compliance_fields={"tamis_tin": "987654321"})
    _make_bb_run_with_payslip(db, organization.id, kemar.id, date(2026, 4, 30), employee_name="Kemar Clarke",
                              gross_pay=4500, basic_salary=4000, tds=277.92, social_security=495,
                              employer_social_security=573.75, employee_pension=11.25, employer_pension=11.25)
    _make_bb_run_with_payslip(db, organization.id, high.id, date(2026, 4, 30), employee_name="Anya Best",
                              gross_pay=8000, basic_salary=8000, tds=1200, social_security=589.60,
                              employer_social_security=683.40, employee_pension=20, employer_pension=20)

    tamis = _build_bb_tamis_template(db, creator, approver)
    records.record(db, organization.id, record_type="BB_PAYE_PAYMENT", period_key="2026-04",
                   data={"amount": 1477.92, "paidDate": "2026-05-14", "reference": "BRA-4"})
    a47 = service.generate_bb_tamis_monthly_paye(db, organization.id, tamis.id, 2026, 4, actor_id=creator.id).rendered_data
    rows = {r["employee"]: r for r in a47["formSections"][0]["rows"]}
    assert (rows["Kemar Clarke"]["allowances"], rows["Kemar Clarke"]["paye"]) == (500.0, 277.92)
    assert rows["Kemar Clarke"]["tin"] == "XXXXX6789"
    assert {r["key"]: r["value"] for r in a47["formSections"][1]["rows"]}["result"] == "Paid in full"
    assert a47["dueDate"] == "2026-05-15" and "knownGaps" not in a47

    nis_template = service.upsert_report_template(db, ReportTemplateUpsert(
        templateKey="BB-NIS-P3", name="NIS schedule", reportType="BB_NIS_EARNINGS_SCHEDULE",
        jurisdictionCountry="BB", reportingYear="2026", documentScope="AGGREGATE"), actor_id=creator.id)
    service.set_report_template_approver(db, nis_template.id, actor_id=approver.id)
    service.set_report_template_status(db, nis_template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, nis_template.id, "Active", actor_id=creator.id)
    nis = service.generate_bb_nis_earnings_schedule(db, organization.id, nis_template.id, 2026, 4,
                                                   actor_id=creator.id).rendered_data
    nrows = {r["employee"]: r for r in nis["formSections"][0]["rows"]}
    assert (nrows["Kemar Clarke"]["insurable"], nrows["Kemar Clarke"]["nisEmployee"]) == (4500.0, 495.0)
    assert nrows["Anya Best"]["insurable"] == 5360.0                     # capped at the monthly ceiling
    assert nrows["Anya Best"]["rrEmployee"] == 20.0                      # R&R on all earnings
    codes = [w["code"] for w in nis["validation"]]
    assert "PAYMENT_NOT_RECORDED" in codes and "NIS_FORM_NUMBER" in codes and "NIS_MISSING" in codes
    assert nis["employeeRows"][0]["weeks"]                               # week-by-week earnings kept

    annual = service.generate_bb_annual_paye_return(
        db, organization.id, _seed_bb_template(db, "BB_ANNUAL_PAYE_RETURN", creator, approver).id, 2026,
        actor_id=creator.id).rendered_data
    months = {r["month"]: r for r in annual["formSections"][1]["rows"]}
    assert (months["April"]["withheld"], months["April"]["remitted"], months["April"]["difference"]) == (
        1477.92, 1477.92, 0.0)
    assert months["May"]["remitted"] == "Not recorded" and months["Total"]["withheld"] == 1477.92
    assert "PAYE_NOT_FULLY_REMITTED" not in [w["code"] for w in annual["validation"]]
    _assert_form_pdfs_print(db, organization.id)


def test_bb_a47_001_declaration_from_the_employee_fields_and_a_new_version_each_time(db, organization):
    creator = _make_user(db, "creator_bba47@test.example.com")
    approver = _make_user(db, "approver_bba47@test.example.com")
    _make_company(db, organization.id, country="BB")
    kemar = _make_bb_employee(db, organization.id, code="BBA47", name="Kemar Clarke", country_code="BB",
                              compliance_fields={"tamis_tin": "123456789", "a47_personal_allowance": "25000"})
    template = _seed_bb_template(db, "BB_A47_001", creator, approver)
    first = service.generate_bb_a47_001(db, organization.id, template.id, kemar.id, actor_id=creator.id)
    claims = {r["key"]: r["value"] for r in first.rendered_data["formSections"][1]["rows"]}
    assert claims["personal"] == 25000.0 and claims["other"] == "Not recorded"
    assert [w["code"] for w in first.rendered_data["validation"]] == ["A47_NOT_SIGNED"]

    kemar.compliance_fields = {**kemar.compliance_fields, "a47_signed_date": "2026-01-05"}
    db.commit()
    second = service.generate_bb_a47_001(db, organization.id, template.id, kemar.id, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded" and second.rendered_data["validation"] == []
    assert service._catalog_generator("BB", "BB_A47_001") == "bb_a47"
    _assert_form_pdfs_print(db, organization.id)


def _assert_form_pdfs_print(db, organization_id):
    """Caribbean reports P6: every form generated in the test prints as a form-style PDF."""
    from app.modules.payroll import uk_ca_form_pdf
    from app.modules.payroll.models import GeneratedReport

    reports = [r for r in db.query(GeneratedReport).filter(GeneratedReport.organization_id == organization_id).all()
               if r.report_type in uk_ca_form_pdf.FORMS]
    assert reports
    for r in reports:
        assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization_id, r)[:4] == b"%PDF", r.report_type
