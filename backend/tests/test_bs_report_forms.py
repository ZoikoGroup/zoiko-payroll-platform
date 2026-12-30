"""
tests/test_bs_report_forms.py
------------------------------
The Bahamas's real named statutory form (Caribbean forms gap-closure,
country #6, 2026-09-23): C10 monthly NIB contribution statement
(non-hospitality variant) — bespoke, per-employee-row cross-run
aggregation (same shape as the prior 5 countries). No PAYE/ISR
equivalent — Bahamas has no personal income tax.
"""
from datetime import date

import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll import service
from app.modules.payroll.schemas import (
    ReportTemplateUpsert, ReportTemplateComponentUpsert, ReportTemplateFieldUpsert,
)

from tests.test_report_templates import _make_user, _make_company, _build_template


def _make_bs_employee(db, organization_id, code, name="BS Employee", **overrides):
    from app.modules.payroll.models import PayrollEmployee

    fields = dict(compliance_fields={"nib_number": "NIB-001"})
    fields.update(overrides)
    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=name, **fields)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def _make_bs_run_with_payslip(db, organization_id, employee_id, pay_date, *, status="Approved", employee_name="BS Employee", **overrides):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(
        organization_id=organization_id, period_label=str(pay_date),
        period_start=pay_date.replace(day=1), period_end=pay_date, pay_date=pay_date,
        status=status,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    fields = dict(gross_pay=100000, social_security=4650, employer_social_security=6650, total_deductions=4650, net_pay=95350)
    fields.update(overrides)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
        employee_name=employee_name, country_code="BS", **fields,
    )
    db.add(item)
    db.commit()
    return run, item


def _build_bs_c10_template(db, creator, approver, key="BS-C10-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="C10", reportType="BS_C10",
            jurisdictionCountry="BS", reportingYear="2026", documentScope="AGGREGATE",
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
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="Employer Totals (Insurable Earnings / NIB)"),
        actor_id=creator.id,
    )
    for field_key, source_column in (
        ("total_employee_count", "gross_pay"),
        ("total_insurable_earnings", "gross_pay"),
        ("total_nib_employee", "social_security"),
        ("total_nib_employer", "employer_social_security"),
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


def test_generate_bs_c10_aggregates_two_employees_across_multiple_runs_same_month(db, organization):
    creator = _make_user(db, "creator_bsc10a@test.example.com")
    approver = _make_user(db, "approver_bsc10a@test.example.com")
    _make_company(db, organization.id, country="BS")
    emp1 = _make_bs_employee(db, organization.id, code="BSC10A1", name="Latoya Pinder")
    emp2 = _make_bs_employee(db, organization.id, code="BSC10A2", name="Anton Rolle")

    _make_bs_run_with_payslip(db, organization.id, emp1.id, date(2026, 8, 7), gross_pay=50000, social_security=2325, employer_social_security=3325, employee_name="Latoya Pinder")
    _make_bs_run_with_payslip(db, organization.id, emp1.id, date(2026, 8, 14), gross_pay=50000, social_security=2325, employer_social_security=3325, employee_name="Latoya Pinder")
    _make_bs_run_with_payslip(db, organization.id, emp2.id, date(2026, 8, 21), gross_pay=120000, social_security=5580, employer_social_security=7980, employee_name="Anton Rolle")

    template = _build_bs_c10_template(db, creator, approver)
    generated = service.generate_bs_c10(db, organization.id, template.id, 2026, 8, actor_id=creator.id)

    assert generated.report_type == "BS_C10"
    assert generated.scope_key == "PERIOD:2026-08-01:2026-08-31"
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_employee_count"] == 2
    assert totals["total_insurable_earnings"] == 220000.0
    assert totals["total_nib_employee"] == 10230.0
    assert totals["total_nib_employer"] == 14630.0

    rows = {r["employeeName"]: r for r in generated.rendered_data["employeeRows"]}
    assert rows["Latoya Pinder"]["insurableEarnings"] == 100000.0  # 2 runs summed into ONE row
    assert rows["Latoya Pinder"]["nibNumber"] == "NIB-001"
    assert rows["Anton Rolle"]["insurableEarnings"] == 120000.0


def test_generate_bs_c10_excludes_other_months_and_unfinalized_runs(db, organization):
    creator = _make_user(db, "creator_bsc10b@test.example.com")
    approver = _make_user(db, "approver_bsc10b@test.example.com")
    _make_company(db, organization.id, country="BS")
    employee = _make_bs_employee(db, organization.id, code="BSC10B")

    _make_bs_run_with_payslip(db, organization.id, employee.id, date(2026, 8, 10), gross_pay=60000)
    _make_bs_run_with_payslip(db, organization.id, employee.id, date(2026, 9, 5), gross_pay=99999)
    _make_bs_run_with_payslip(db, organization.id, employee.id, date(2026, 8, 20), gross_pay=99999, status="Draft")

    template = _build_bs_c10_template(db, creator, approver, key="BS-C10-EXCLUDE-TEST")
    generated = service.generate_bs_c10(db, organization.id, template.id, 2026, 8, actor_id=creator.id)
    assert generated.rendered_data["employerTotals"]["total_insurable_earnings"] == 60000.0
    assert len(generated.rendered_data["employeeRows"]) == 1


def test_generate_bs_c10_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_bsc10c@test.example.com")
    approver = _make_user(db, "approver_bsc10c@test.example.com")
    _make_company(db, organization.id, country="BS")
    template = _build_template(db, creator, approver, country="BS", version="bsc10-neg")
    with pytest.raises(BadRequestException):
        service.generate_bs_c10(db, organization.id, template.id, 2026, 8)


def test_generate_bs_c10_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_bsc10d@test.example.com")
    approver = _make_user(db, "approver_bsc10d@test.example.com")
    _make_company(db, organization.id, country="BS")
    employee = _make_bs_employee(db, organization.id, code="BSC10D")
    _make_bs_run_with_payslip(db, organization.id, employee.id, date(2026, 8, 10))

    template = _build_bs_c10_template(db, creator, approver, key="BS-C10-SUPERSEDE-TEST")
    first = service.generate_bs_c10(db, organization.id, template.id, 2026, 8, actor_id=creator.id)
    second = service.generate_bs_c10(db, organization.id, template.id, 2026, 8, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── ZP-BS-ENG-001 §1 items 3-7: payslip, wage register, NIB payment
# evidence, bank payment statement, payroll journal (2026-12-15) ────────

def _build_bs_nib_evidence_template(db, creator, approver, key="BS-NIB-EVIDENCE-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="NIB Contribution Payment Evidence", reportType="BS_NIB_PAYMENT_EVIDENCE",
            jurisdictionCountry="BS", reportingYear="2026", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    totals = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="NIB Due for the Month"),
        actor_id=creator.id,
    )
    for field_key, source_column in (("total_nib_employee", "social_security"), ("total_nib_due", "social_security")):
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


def test_bs_nib_payment_evidence_amounts_due_date_and_c10_link(db, organization):
    creator = _make_user(db, "creator_bsnib1@test.example.com")
    approver = _make_user(db, "approver_bsnib1@test.example.com")
    _make_company(db, organization.id, country="BS")
    emp1 = _make_bs_employee(db, organization.id, code="BSNIB1", name="Latoya Pinder")
    emp2 = _make_bs_employee(db, organization.id, code="BSNIB2", name="Anton Rolle")
    _make_bs_run_with_payslip(db, organization.id, emp1.id, date(2026, 12, 7), social_security=2325, employer_social_security=3325)
    _make_bs_run_with_payslip(db, organization.id, emp2.id, date(2026, 12, 21), social_security=5580, employer_social_security=7980)
    _make_bs_run_with_payslip(db, organization.id, emp2.id, date(2026, 12, 28), social_security=9999, status="Draft")

    template = _build_bs_nib_evidence_template(db, creator, approver)
    first = service.generate_bs_nib_payment_evidence(db, organization.id, template.id, 2026, 12, actor_id=creator.id)
    data = first.rendered_data
    assert data["amountDue"] == {"nibEmployee": 7905.0, "nibEmployer": 11305.0, "total": 19210.0, "employeeCount": 2}
    assert data["dueDate"] == "2027-01-15"                      # 15th of the following month, across the year end
    assert data["employer"]["total_nib_due"] == 19210.0
    assert data["payment"] == {"paidOn": None, "amountPaid": None, "receiptReference": None, "paidBy": None}
    assert data["c10"] is None and any("No C10" in n for n in data["notes"])
    fixes = {w["code"]: w.get("fix") for w in data["validation"]}
    assert fixes["PAYMENT_NOT_RECORDED"] == "records" and fixes.get("NIB_EMPLOYER_MISSING") == "organization"
    assert first.reporting_period == "2026-12"

    c10_template = _build_bs_c10_template(db, creator, approver, key="BS-C10-EVIDENCE-LINK")
    c10 = service.generate_bs_c10(db, organization.id, c10_template.id, 2026, 12, actor_id=creator.id)
    second = service.generate_bs_nib_payment_evidence(db, organization.id, template.id, 2026, 12, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded" and second.status == "Generated"
    assert second.rendered_data["c10"]["reportId"] == c10.id
    assert second.rendered_data["c10"]["total"]["total_nib_employee"] == 7905.0


def test_bs_nib_payment_evidence_rejects_other_template_types(db, organization):
    creator = _make_user(db, "creator_bsnib2@test.example.com")
    approver = _make_user(db, "approver_bsnib2@test.example.com")
    _make_company(db, organization.id, country="BS")
    c10_template = _build_bs_c10_template(db, creator, approver, key="BS-C10-NOT-EVIDENCE")
    with pytest.raises(BadRequestException):
        service.generate_bs_nib_payment_evidence(db, organization.id, c10_template.id, 2026, 8)


def test_bs_filing_calendar_2026_c10_due_15th_of_next_month():
    from scripts.seed_statutory_report_templates import bs_filing_calendar_2026

    rows = {(r[0], r[1]): r[3] for r in bs_filing_calendar_2026()}
    assert len(rows) == 24
    assert {r[0] for r in rows} == {"BS_C10", "BS_NIB_ARREARS"}
    assert rows[("BS_NIB_ARREARS", "2026-05")] == rows[("BS_C10", "2026-05")]
    assert rows[("BS_C10", "2026-01")] == date(2026, 2, 15)
    assert rows[("BS_C10", "2026-12")] == date(2027, 1, 15)
    assert service.bs_nib_payment_due_date(2026, 6) == date(2026, 7, 15)


def _seed_bs_template(db, report_type, creator, approver):
    from scripts.seed_statutory_report_templates import _bs_templates, _seed_template

    (definition,) = [t for t in _bs_templates() if t["report_type"] == report_type]
    template = _seed_template(db, country="BS", reporting_year="2026", **definition)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_bs_seeded_record_templates_pass_the_component_and_field_allow_lists(db, organization):
    from scripts.seed_statutory_report_templates import _bs_templates

    creator = _make_user(db, "creator_bsseed@test.example.com")
    approver = _make_user(db, "approver_bsseed@test.example.com")
    types = [t["report_type"] for t in _bs_templates()]
    assert types == ["BS_PAYSLIP", "BS_WAGE_REGISTER", "BS_BANK_PAYMENT", "BS_PAYROLL_JOURNAL", "BS_NIB_PAYMENT_EVIDENCE",
                     "BS_NIB_ARREARS", "BS_NIB_ANNUAL_STATEMENT"]
    for report_type in types:
        template = _seed_bs_template(db, report_type, creator, approver)
        assert template.status == "Active" and template.jurisdiction_country == "BS"


def test_bs_bank_payment_statement_masks_the_account_number(db, organization):
    creator = _make_user(db, "creator_bsbank@test.example.com")
    approver = _make_user(db, "approver_bsbank@test.example.com")
    _make_company(db, organization.id, country="BS")
    employee = _make_bs_employee(db, organization.id, code="BSBANK1", name="Latoya Pinder")
    run, _item = _make_bs_run_with_payslip(
        db, organization.id, employee.id, date(2026, 8, 28), employee_name="Latoya Pinder",
        bank_name="Bank of The Bahamas", bank_account="0012345678", net_pay=95350,
    )
    template = _seed_bs_template(db, "BS_BANK_PAYMENT", creator, approver)
    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    (row,) = generated.rendered_data["employees"]
    assert row["values"]["bank_account"] == "******5678"
    assert row["values"]["bank_name"] == "Bank of The Bahamas"
    assert row["values"]["net_pay"] == 95350.0
    assert generated.rendered_data["employer"]["total_net_pay"] == 95350.0
    assert "0012345678" not in str(generated.rendered_data)


# ── Caribbean reports P4 (2026-12-27): C10 schedule, annual NIB statement, payment and arrears ────────────────────

def test_bs_specimen_c10_arrears_and_annual_statement(db, organization):
    """Specimen employee Marcus: B$3,800 a month, insurable wages capped at the monthly ceiling, NIB employee 167.25.
    C10 matches the NIB payment; the arrears reconciliation adds an arrears item (employer borne) to the amount due;
    the annual statement totals the year by quarter with the weeks credited."""
    from app.modules.payroll import statutory_records as records

    creator = _make_user(db, "creator_bsp4@test.example.com")
    approver = _make_user(db, "approver_bsp4@test.example.com")
    _make_company(db, organization.id, country="BS")
    marcus = _make_bs_employee(db, organization.id, code="BSP4A", name="Marcus Rolle", country_code="BS")
    for month in (4, 5, 7):
        _make_bs_run_with_payslip(db, organization.id, marcus.id, date(2026, month, 28), employee_name="Marcus Rolle",
                                  gross_pay=3800, social_security=167.25, employer_social_security=239.20)

    c10_template = _build_bs_c10_template(db, creator, approver)
    records.record(db, organization.id, record_type="BS_NIB_PAYMENT", period_key="2026-05",
                   data={"amount": 406.45, "paidDate": "2026-06-12", "reference": "NIB-5"})
    c10 = service.generate_bs_c10(db, organization.id, c10_template.id, 2026, 5, actor_id=creator.id).rendered_data
    rows = {r["employee"]: r for r in c10["formSections"][0]["rows"]}
    assert (rows["Marcus Rolle"]["insurable"], rows["Marcus Rolle"]["nibEmployee"]) == (3597.0, 167.25)
    assert rows["Marcus Rolle"]["totalNib"] == 406.45 and rows["Marcus Rolle"]["nib"] == "XXB-001"
    assert {r["key"]: r["value"] for r in c10["formSections"][1]["rows"]}["result"] == "Paid in full"
    assert c10["dueDate"] == "2026-06-15" and "NIB_EMPLOYER_MISSING" in [w["code"] for w in c10["validation"]]

    records.record(db, organization.id, record_type="BS_NIB_ARREARS_ITEM", period_key="2026-05", employee_id=marcus.id,
                   data={"amount": 50, "paidWithMonth": "2026-06", "treatment": "Borne by the employer"})
    arrears = service.generate_bs_nib_arrears(
        db, organization.id, _seed_bs_template(db, "BS_NIB_ARREARS", creator, approver).id, 2026, 5,
        actor_id=creator.id).rendered_data
    arow = {r["employee"]: r for r in arrears["formSections"][0]["rows"]}["Marcus Rolle"]
    assert (arow["arrears"], arow["totalDue"]) == (50.0, 456.45)
    codes = [w["code"] for w in arrears["validation"]]
    assert "PAYMENT_SHORT" in codes and "ARREARS_EMPLOYER_BORNE" in codes

    statement = service.generate_bs_nib_annual_statement(
        db, organization.id, _seed_bs_template(db, "BS_NIB_ANNUAL_STATEMENT", creator, approver).id, marcus.id, "2026",
        actor_id=creator.id)
    quarters = {r["quarter"]: r for r in statement.rendered_data["formSections"][1]["rows"]}
    assert quarters["Q2 2026"]["weeks"] == 4 + 4                 # Mondays in April and May 2026
    assert quarters["Q3 2026"]["nibEmployee"] == 167.25 and quarters["Q1 2026"]["weeks"] == 0
    assert quarters["Total"]["nibEmployee"] == 501.75 and statement.reporting_year == "2026"
    assert service._catalog_generator("BS", "BS_NIB_ANNUAL_STATEMENT") == "bs_employee_year"
    _assert_form_pdfs_print(db, organization.id)


def test_bs_wage_register_shows_the_nib_wage_apart_from_gross_and_the_final_pay_of_leavers(db, organization):
    """Catalogue Bahamas D (2026-12-30): one row per employee for the month with basic, overtime, other pay, gross, the
    NIB contribution wage capped at the monthly ceiling and the rest "not subject to NIB"; a leaver's final pay with
    the leaving and pay dates; a leaver with no final pay is flagged. Other months, unfinalized runs and another
    organization's employees never appear, and the form prints."""
    from app.modules.organizations.models import Organization

    creator = _make_user(db, "creator_bswage@test.example.com")
    approver = _make_user(db, "approver_bswage@test.example.com")
    _make_company(db, organization.id, country="BS")
    marcus = _make_bs_employee(db, organization.id, code="BSW1", name="Marcus Rolle", country_code="BS")
    ava = _make_bs_employee(db, organization.id, code="BSW2", name="Ava Knowles", country_code="BS",
                            date_of_leaving=date(2026, 5, 20))
    gone = _make_bs_employee(db, organization.id, code="BSW3", name="Noel Ferguson", country_code="BS",
                             date_of_leaving=date(2026, 5, 9))
    _make_bs_run_with_payslip(db, organization.id, marcus.id, date(2026, 5, 28), employee_name="Marcus Rolle",
                              basic_salary=3500, overtime=300, gross_pay=3800, social_security=167.25,
                              employer_social_security=239.20, total_deductions=167.25, net_pay=3632.75)
    _make_bs_run_with_payslip(db, organization.id, ava.id, date(2026, 5, 20), employee_name="Ava Knowles",
                              basic_salary=1000, gross_pay=1200, social_security=55.80, employer_social_security=79.80,
                              total_deductions=55.80, net_pay=1144.20)
    _make_bs_run_with_payslip(db, organization.id, marcus.id, date(2026, 6, 28), employee_name="Marcus Rolle")
    _make_bs_run_with_payslip(db, organization.id, marcus.id, date(2026, 5, 15), status="Draft", employee_name="Marcus Rolle")
    other = Organization(organization_name="Other BS Org", organization_code="OTHERBSW")
    db.add(other)
    db.commit()
    outsider = _make_bs_employee(db, other.id, code="BSW9", name="Outsider", country_code="BS",
                                 date_of_leaving=date(2026, 5, 10))
    _make_bs_run_with_payslip(db, other.id, outsider.id, date(2026, 5, 28), employee_name="Outsider")

    template = _seed_bs_template(db, "BS_WAGE_REGISTER", creator, approver)
    report = service.generate_bs_wage_register(db, organization.id, template.id, 2026, 5, actor_id=creator.id)
    data = report.rendered_data
    register = {r["employee"]: r for r in data["formSections"][0]["rows"]}
    assert set(register) == {"Marcus Rolle", "Ava Knowles", "Total"}
    m = register["Marcus Rolle"]
    assert (m["basic"], m["overtime"], m["other"], m["gross"]) == (3500.0, 300.0, 0.0, 3800.0)
    assert (m["nibWage"], m["notNib"], m["nibEmployee"], m["net"]) == (3597.0, 203.0, 167.25, 3632.75)
    assert register["Ava Knowles"]["other"] == 200.0 and register["Total"]["gross"] == 5000.0
    final = {r["employee"]: r for r in data["formSections"][1]["rows"]}
    assert set(final) == {"Noel Ferguson", "Ava Knowles"}                # never the other organization's leaver
    assert (final["Ava Knowles"]["leftOn"], final["Ava Knowles"]["finalPayDate"], final["Ava Knowles"]["net"]) == (
        "2026-05-20", "2026-05-20", 1144.2)
    assert final["Noel Ferguson"]["finalPayDate"] == "Not recorded"
    codes = [w["code"] for w in data["validation"]]
    assert "FINAL_PAY_MISSING" in codes and "BS_WAGE_ELEMENTS" in codes
    assert data["employerTotals"]["leaver_count"] == 2 and data["employerTotals"]["total_employee_count"] == 2
    assert service._catalog_generator("BS", "BS_WAGE_REGISTER") == "bs_month"
    _assert_form_pdfs_print(db, organization.id)


def test_bs_wage_register_reseed_drops_the_old_per_run_sections_from_an_unedited_draft(db):
    """Production's BS-WAGE-REGISTER v1.0 is still the per-run Draft; re-seeding gives it the monthly sections and
    removes the old ones. A Draft a person edited keeps its sections."""
    from app.modules.payroll.models import ReportTemplate, ReportTemplateComponent
    from scripts.seed_statutory_report_templates import _bs_templates, _seed_template

    def keys(t):
        return sorted(c.component_key for c in db.query(ReportTemplateComponent)
                      .filter(ReportTemplateComponent.report_template_id == t.id))

    current = next(t for t in _bs_templates() if t["report_type"] == "BS_WAGE_REGISTER")
    old = dict(current, components=[current["components"][0], ("earnings", "Wages", [
        ("gross_pay", "Gross Wages", "currency", "PAYSLIP_ITEM", "gross_pay", None)])])
    template = _seed_template(db, country="BS", reporting_year="2026", **old)
    assert keys(template) == ["earnings", "employer_info"]
    template = _seed_template(db, country="BS", reporting_year="2026", **current)
    assert keys(template) == ["employer_info", "register"] and template.version == "1.0"
    assert template.name == "Payroll Wage Register and Final Pay Report"

    template.content_editor_id = 1                               # a person edited it: nothing is removed
    db.commit()
    _seed_template(db, country="BS", reporting_year="2026", **old)
    assert keys(db.query(ReportTemplate).get(template.id)) == ["earnings", "employer_info", "register"]


def _assert_form_pdfs_print(db, organization_id):
    """Caribbean reports P6: every form generated in the test prints as a form-style PDF."""
    from app.modules.payroll import uk_ca_form_pdf
    from app.modules.payroll.models import GeneratedReport

    reports = [r for r in db.query(GeneratedReport).filter(GeneratedReport.organization_id == organization_id).all()
               if r.report_type in uk_ca_form_pdf.FORMS]
    assert reports
    for r in reports:
        assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization_id, r)[:4] == b"%PDF", r.report_type
