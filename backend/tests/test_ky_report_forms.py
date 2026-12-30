"""
tests/test_ky_report_forms.py
------------------------------
Cayman Islands's real named statutory forms (Caribbean forms
gap-closure, country #7 — the last of the 7, 2026-09-23): Wage/
Gratuity Statement (per-employee, per-run — uses the existing fully
generic generate_report_from_template mapper unchanged, gratuity
itself not populated) and monthly Pension contribution submission
(bespoke, per-employee-row cross-run aggregation, same shape as the
prior 6 countries).
"""
from datetime import date

import pytest

from app.core.exceptions import BadRequestException
from app.modules.payroll import service
from app.modules.payroll.schemas import (
    ReportTemplateUpsert, ReportTemplateComponentUpsert, ReportTemplateFieldUpsert,
)

from tests.test_report_templates import _make_user, _make_company, _build_template


def _make_ky_employee(db, organization_id, code, name="KY Employee", **overrides):
    from app.modules.payroll.models import PayrollEmployee

    fields = dict(compliance_fields={"nib_member_number": "PENSION-001"})
    fields.update(overrides)
    employee = PayrollEmployee(organization_id=organization_id, employee_code=code, name=name, **fields)
    db.add(employee)
    db.commit()
    db.refresh(employee)
    return employee


def _make_ky_run_with_payslip(db, organization_id, employee_id, pay_date, *, status="Approved", employee_name="KY Employee", **overrides):
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(
        organization_id=organization_id, period_label=str(pay_date),
        period_start=pay_date.replace(day=1), period_end=pay_date, pay_date=pay_date,
        status=status,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    fields = dict(gross_pay=100000, employee_pension=5000, employer_pension=5000, total_deductions=5000, net_pay=95000)
    fields.update(overrides)
    item = PayslipItem(
        payroll_run_id=run.id, employee_id=employee_id, organization_id=organization_id,
        employee_name=employee_name, country_code="KY", **fields,
    )
    db.add(item)
    db.commit()
    return run, item


def _build_ky_wage_gratuity_template(db, creator, approver, key="KY-WAGE-GRATUITY-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="Wage / Gratuity Statement", reportType="KY_WAGE_GRATUITY_STATEMENT",
            jurisdictionCountry="KY", reportingYear="2026", documentScope="PER_EMPLOYEE",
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
    employee_info = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="employee_info", label="Employee Information"),
        actor_id=creator.id,
    )
    service.upsert_report_field(
        db, employee_info.id, ReportTemplateFieldUpsert(
            fieldKey="employee_name", label="Employee Name", fieldType="text",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="employee_name",
        ), actor_id=creator.id,
    )
    earnings = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="earnings", label="Wages"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, earnings.id, ReportTemplateFieldUpsert(
            fieldKey="gross_pay", label="Gross Pay", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="gross_pay",
        ), actor_id=creator.id,
    )
    contributions = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="contributions", label="Mandatory Pension (Employee)"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, contributions.id, ReportTemplateFieldUpsert(
            fieldKey="employee_pension", label="Mandatory Pension (Employee)", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="employee_pension",
        ), actor_id=creator.id,
    )
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    return template


def _build_ky_pension_submission_template(db, creator, approver, key="KY-PENSION-SUBMISSION-TEST"):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey=key, name="Monthly Pension Contribution Submission", reportType="KY_PENSION_SUBMISSION",
            jurisdictionCountry="KY", reportingYear="2026", documentScope="AGGREGATE",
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
        db, template.id, ReportTemplateComponentUpsert(componentKey="totals", label="Employer Totals (Pensionable Earnings / Pension)"),
        actor_id=creator.id,
    )
    for field_key, source_column in (
        ("total_employee_count", "gross_pay"),
        ("total_pensionable_earnings", "gross_pay"),
        ("total_pension_employee", "employee_pension"),
        ("total_pension_employer", "employer_pension"),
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


# ── Wage/Gratuity Statement (generic mapper reuse) ────────────────────

def test_generate_ky_wage_gratuity_statement_via_generic_mapper(db, organization):
    creator = _make_user(db, "creator_kywg_a@test.example.com")
    approver = _make_user(db, "approver_kywg_a@test.example.com")
    _make_company(db, organization.id, country="KY")
    employee = _make_ky_employee(db, organization.id, code="KYWGA", name="Trevor Ebanks")
    run, item = _make_ky_run_with_payslip(db, organization.id, employee.id, date(2026, 10, 31), gross_pay=80000, employee_pension=4000, employer_pension=4000, employee_name="Trevor Ebanks")

    template = _build_ky_wage_gratuity_template(db, creator, approver)
    generated = service.generate_report_from_template(db, organization.id, template.id, run.id, actor_id=creator.id)

    assert generated.report_type == "KY_WAGE_GRATUITY_STATEMENT"
    assert generated.payroll_run_id == run.id


def test_generate_ky_wage_gratuity_statement_blocked_for_unfinalized_run(db, organization):
    creator = _make_user(db, "creator_kywg_b@test.example.com")
    approver = _make_user(db, "approver_kywg_b@test.example.com")
    _make_company(db, organization.id, country="KY")
    employee = _make_ky_employee(db, organization.id, code="KYWGB")
    run, item = _make_ky_run_with_payslip(db, organization.id, employee.id, date(2026, 10, 31), status="Draft")

    template = _build_ky_wage_gratuity_template(db, creator, approver, key="KY-WAGE-GRATUITY-BLOCKED-TEST")
    with pytest.raises(BadRequestException):
        service.generate_report_from_template(db, organization.id, template.id, run.id, actor_id=creator.id)


# ── Monthly Pension contribution submission ───────────────────────────

def test_generate_ky_pension_submission_aggregates_two_employees_across_multiple_runs_same_month(db, organization):
    creator = _make_user(db, "creator_kyps_a@test.example.com")
    approver = _make_user(db, "approver_kyps_a@test.example.com")
    _make_company(db, organization.id, country="KY")
    emp1 = _make_ky_employee(db, organization.id, code="KYPSA1", name="Trevor Ebanks")
    emp2 = _make_ky_employee(db, organization.id, code="KYPSA2", name="Marlene Bodden")

    _make_ky_run_with_payslip(db, organization.id, emp1.id, date(2026, 11, 7), gross_pay=50000, employee_pension=2500, employer_pension=2500, employee_name="Trevor Ebanks")
    _make_ky_run_with_payslip(db, organization.id, emp1.id, date(2026, 11, 14), gross_pay=50000, employee_pension=2500, employer_pension=2500, employee_name="Trevor Ebanks")
    _make_ky_run_with_payslip(db, organization.id, emp2.id, date(2026, 11, 21), gross_pay=120000, employee_pension=6000, employer_pension=6000, employee_name="Marlene Bodden")

    template = _build_ky_pension_submission_template(db, creator, approver)
    generated = service.generate_ky_pension_submission(db, organization.id, template.id, 2026, 11, actor_id=creator.id)

    assert generated.report_type == "KY_PENSION_SUBMISSION"
    assert generated.scope_key == "PERIOD:2026-11-01:2026-11-30"
    totals = generated.rendered_data["employerTotals"]
    assert totals["total_employee_count"] == 2
    assert totals["total_pensionable_earnings"] == 220000.0
    assert totals["total_pension_employee"] == 11000.0
    assert totals["total_pension_employer"] == 11000.0

    rows = {r["employeeName"]: r for r in generated.rendered_data["employeeRows"]}
    assert rows["Trevor Ebanks"]["pensionableEarnings"] == 100000.0  # 2 runs summed into ONE row
    assert rows["Trevor Ebanks"]["pensionMemberNumber"] == "PENSION-001"
    assert rows["Marlene Bodden"]["pensionableEarnings"] == 120000.0


def test_generate_ky_pension_submission_excludes_other_months_and_unfinalized_runs(db, organization):
    creator = _make_user(db, "creator_kyps_b@test.example.com")
    approver = _make_user(db, "approver_kyps_b@test.example.com")
    _make_company(db, organization.id, country="KY")
    employee = _make_ky_employee(db, organization.id, code="KYPSB")

    _make_ky_run_with_payslip(db, organization.id, employee.id, date(2026, 11, 10), gross_pay=60000)
    _make_ky_run_with_payslip(db, organization.id, employee.id, date(2026, 12, 5), gross_pay=99999)
    _make_ky_run_with_payslip(db, organization.id, employee.id, date(2026, 11, 20), gross_pay=99999, status="Draft")

    template = _build_ky_pension_submission_template(db, creator, approver, key="KY-PENSION-SUBMISSION-EXCLUDE-TEST")
    generated = service.generate_ky_pension_submission(db, organization.id, template.id, 2026, 11, actor_id=creator.id)
    assert generated.rendered_data["employerTotals"]["total_pensionable_earnings"] == 60000.0
    assert len(generated.rendered_data["employeeRows"]) == 1


def test_generate_ky_pension_submission_rejects_wrong_report_type(db, organization):
    creator = _make_user(db, "creator_kyps_c@test.example.com")
    approver = _make_user(db, "approver_kyps_c@test.example.com")
    _make_company(db, organization.id, country="KY")
    template = _build_template(db, creator, approver, country="KY", version="kyps-neg")
    with pytest.raises(BadRequestException):
        service.generate_ky_pension_submission(db, organization.id, template.id, 2026, 11)


def test_generate_ky_pension_submission_regenerating_supersedes_prior(db, organization):
    creator = _make_user(db, "creator_kyps_d@test.example.com")
    approver = _make_user(db, "approver_kyps_d@test.example.com")
    _make_company(db, organization.id, country="KY")
    employee = _make_ky_employee(db, organization.id, code="KYPSD")
    _make_ky_run_with_payslip(db, organization.id, employee.id, date(2026, 11, 10))

    template = _build_ky_pension_submission_template(db, creator, approver, key="KY-PENSION-SUBMISSION-SUPERSEDE-TEST")
    first = service.generate_ky_pension_submission(db, organization.id, template.id, 2026, 11, actor_id=creator.id)
    second = service.generate_ky_pension_submission(db, organization.id, template.id, 2026, 11, actor_id=creator.id)
    db.refresh(first)
    assert first.status == "Superseded"
    assert second.status == "Generated"


# ── Caribbean reports P5 (2026-12-27): pension schedule, events, reconciliation, health register and premium ─────

def _seed_ky_template(db, report_type, creator, approver):
    from scripts.seed_statutory_report_templates import _ky_templates, _seed_template

    employer = ("employer_info", "Employer Information", [
        ("employer_name", "Employer Name", "text", "EMPLOYER_PROFILE", "name", None),
    ])
    (definition,) = [t for t in _ky_templates(employer) if t["report_type"] == report_type]
    template = _seed_template(db, country="KY", reporting_year="2026", **definition)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_ky_specimen_pension_and_health_reports(db, organization):
    """Specimen employee Michelle: CI$5,400 a month, pension 270 / 270 (under the CI$7,250 monthly cap). The schedule
    masks the member number and shows no income tax; the reconciliation flags a late remittance; events list a
    Caymanian from day one and a work-permit holder after 9 months; the health reports warn on a late notice and keep
    the premium out of pay."""
    from app.modules.payroll import statutory_records as records

    creator = _make_user(db, "creator_kyp5@test.example.com")
    approver = _make_user(db, "approver_kyp5@test.example.com")
    _make_company(db, organization.id, country="KY")
    michelle = _make_ky_employee(db, organization.id, code="KYP5A", name="Michelle Ebanks", country_code="KY",
                                 date_of_joining=date(2026, 5, 4), compliance_fields={
                                     "pension_member_number": "PM-778812", "ky_status": "CAYMANIAN",
                                     "health_insurer": "CINICO", "health_policy_number": "POL-1",
                                     "health_effective_date": "2026-05-04", "health_notice_date": "2026-05-29",
                                     "health_monthly_premium": "400", "health_recovery_pct": "50"})
    _make_ky_employee(db, organization.id, code="KYP5B", name="Ravi Permit", country_code="KY",
                      date_of_joining=date(2025, 8, 10), compliance_fields={"ky_status": "WORK_PERMIT"})
    _make_ky_run_with_payslip(db, organization.id, michelle.id, date(2026, 5, 29), employee_name="Michelle Ebanks",
                              gross_pay=5400, employee_pension=270, employer_pension=270)

    schedule = service.generate_ky_pension_submission(
        db, organization.id, _build_ky_pension_submission_template(db, creator, approver, key="KY-P5-SCHEDULE").id,
        2026, 5, actor_id=creator.id).rendered_data
    assert schedule["formSections"][0]["key"] == "categoryA"
    row = {r["employee"]: r for r in schedule["formSections"][1]["rows"]}["Michelle Ebanks"]
    assert (row["pensionable"], row["employeePension"], row["employerPension"]) == (5400.0, 270.0, 270.0)
    assert row["member"] == "XX-XX8812" and schedule["dueDate"] == "2026-06-15"
    assert "PENSION_EMPLOYER_MISSING" in [w["code"] for w in schedule["validation"]]
    assert "knownGaps" not in schedule

    records.record(db, organization.id, record_type="KY_PENSION_REMITTANCE", period_key="2026-05",
                   data={"amount": 540, "paidDate": "2026-06-20", "reference": "R-5", "allocatedAmount": 540})
    recon = service.generate_ky_pension_recon(
        db, organization.id, _seed_ky_template(db, "KY_PENSION_RECON", creator, approver).id, 2026, 5,
        actor_id=creator.id).rendered_data
    rrow = {r["employee"]: r for r in recon["formSections"][1]["rows"]}["Michelle Ebanks"]
    assert (rrow["required"], rrow["deducted"], rrow["difference"]) == (540.0, 540.0, 0.0)
    codes = [w["code"] for w in recon["validation"]]
    assert "LATE_REMITTANCE" in codes and "REMITTANCE_DIFFERS" not in codes

    events = service.generate_ky_pension_events(
        db, organization.id, _seed_ky_template(db, "KY_PENSION_EVENTS", creator, approver).id, 2026, 5,
        actor_id=creator.id).rendered_data
    starts = {e["employee"]: e["eventDate"] for e in events["formSections"][1]["rows"]}
    assert starts == {"Michelle Ebanks": "2026-05-04", "Ravi Permit": "2026-05-10"}

    register = service.generate_ky_health_register(
        db, organization.id, _seed_ky_template(db, "KY_HEALTH_REGISTER", creator, approver).id, 2026, 5,
        actor_id=creator.id).rendered_data
    status = {r["employee"]: r["status"] for r in register["formSections"][0]["rows"]}
    assert status == {"Michelle Ebanks": "Notice late", "Ravi Permit": "No cover recorded"}

    premium = service.generate_ky_health_premium(
        db, organization.id, _seed_ky_template(db, "KY_HEALTH_PREMIUM", creator, approver).id, 2026, 5,
        actor_id=creator.id).rendered_data
    prow = {r["employee"]: r for r in premium["formSections"][0]["rows"]}["Michelle Ebanks"]
    assert (prow["premium"], prow["recovered"], prow["employerCost"]) == (400.0, 200.0, 200.0)
    codes = [w["code"] for w in premium["validation"]]
    assert "PREMIUM_NOT_DEDUCTED" in codes and "HEALTH_PREMIUM_MISSING" in codes
    assert service._catalog_generator("KY", "KY_HEALTH_PREMIUM") == "ky_month"
    _assert_form_pdfs_print(db, organization.id)


def _ky_health_premium(employees, payments=()):
    from app.modules.payroll import caribbean_reports as cr

    built = cr.ky_health_premium_sections(employees, list(payments), "October 2026")
    summary = {r["key"]: r["value"] for r in built["formSections"][1]["rows"]}
    return built, summary, {w["code"]: w for w in built["warnings"]}


def test_ky_health_premium_never_shows_a_missing_premium_as_zero():
    """Bug 56: with no premium recorded the report said CI$0.00 and "Nothing due"."""
    from types import SimpleNamespace

    people = [{"employeeId": i, "name": f"Employee {i}", "fields": {}} for i in range(1, 8)]
    built, summary, codes = _ky_health_premium(people)
    assert built["totals"] == {"premium": None, "recovered": None, "employerCost": None}
    assert summary["premium"] == "Not recorded" and summary["result"] == "Premiums not recorded"
    rows = built["formSections"][0]["rows"]
    assert len(rows) == 7 and {r["premium"] for r in rows} == {"Not recorded"}          # every employee is listed, no total
    missing = codes["HEALTH_PREMIUM_MISSING"]
    assert missing["fix"] == "employee" and [e["id"] for e in missing["employees"]] == [1, 2, 3, 4, 5, 6, 7]
    assert "7 of 7 employees" in missing["message"]
    # Money already paid is shown, but not called an overpayment while the premiums are unknown.
    paid = SimpleNamespace(data={"amount": 900, "paidDate": "2026-10-20"})
    _built, summary, codes = _ky_health_premium(people, [paid])
    assert summary["paid"] == 900.0 and summary["balance"] == "Not recorded" and "PAYMENT_OVER" not in codes

    # Some recorded: the totals say how many employees they cover. A 0% share is 0, not the 50% default.
    people[0]["fields"] = {"health_monthly_premium": "400"}
    people[1]["fields"] = {"health_monthly_premium": "300", "health_recovery_pct": "0"}
    built, summary, codes = _ky_health_premium(people)
    assert built["totals"] == {"premium": 700.0, "recovered": 200.0, "employerCost": 500.0}
    assert summary["result"] == "Incomplete: 2 of 7 employees have a premium"
    assert built["formSections"][0]["rows"][-1]["employee"] == "Total (2 of 7 employees)"
    assert codes["PAYMENT_NOT_RECORDED"]["fix"] == "records"

    # All recorded and paid.
    built, summary, codes = _ky_health_premium(people[:2], [SimpleNamespace(data={"amount": 700})])
    assert summary["result"] == "Paid in full" and set(codes) == {"PREMIUM_NOT_DEDUCTED"}


def test_ky_health_reports_do_not_ask_for_pension_details(db, organization):
    """Bug 56: the health reports go to the insurer. The preview and the PDF say the form is incomplete."""
    from app.modules.payroll import caribbean_reports as cr, uk_ca_form_pdf

    creator = _make_user(db, "creator_ky56@test.example.com")
    approver = _make_user(db, "approver_ky56@test.example.com")
    _make_company(db, organization.id, country="KY")
    _make_ky_employee(db, organization.id, code="KY56A", name="Alex Morgan", country_code="KY",
                      date_of_joining=date(2026, 1, 5), compliance_fields={})
    for key, generate in (("KY_HEALTH_PREMIUM", service.generate_ky_health_premium),
                          ("KY_HEALTH_REGISTER", service.generate_ky_health_register)):
        report = generate(db, organization.id, _seed_ky_template(db, key, creator, approver).id, 2026, 10, actor_id=creator.id)
        data = report.rendered_data
        assert [d["key"] for d in data["formDetails"]] == ["employer", "period"]
        assert "PENSION_EMPLOYER_MISSING" not in [w["code"] for w in data["validation"]]
        assert cr.is_incomplete(data["validation"])
        assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report).startswith(b"%PDF")
        if key == "KY_HEALTH_PREMIUM":
            assert data["employer"]["total_premium"] == "Not recorded" == data["employer"]["total_paid"]


def test_caribbean_warnings_carry_the_screen_that_fixes_them():
    from app.modules.payroll import caribbean_reports as cr

    who = [{"employeeId": 4, "employeeName": "A"}, {"employeeId": 4, "employeeName": "A"}]
    employee = cr.warning("WARNING", "X", f"Add it under {cr.EMPLOYEE_FIX}.", who=who)
    assert employee["fix"] == "employee" and employee["employees"] == [{"id": 4, "name": "A"}]
    records = cr.payment_missing("the BIR", "May 2026", f"{cr.TT_RECORDS_FIX} -> BIR payment")
    assert records["fix"] == "records" and not cr.is_incomplete([records])       # complete before it is paid
    for missing in (cr.do_missing_employer_ids(None), cr.bb_missing_employer_ids(None), cr.bs_missing_employer_ids(None),
                    cr.pr_missing_ein(None), cr.tt_missing_employer_ids(None), cr.jm_missing_trn(None),
                    cr.gy_missing_employer_ids(None)):
        assert missing[0]["fix"] == "organization" and cr.is_incomplete(missing)
    # Information and differences have nothing to enter.
    assert "fix" not in cr.warning("INFO", "X", f"Add it under {cr.EMPLOYER_FIX}.")
    assert "fix" not in cr.warning("WARNING", "X", "The totals differ.")


def test_ky_filing_calendar_2026_pension_due_15th_of_next_month():
    """Caribbean reports P6: pension schedule and reconciliation for month M by the 15th of M+1 (weekend -> Monday)."""
    from scripts.seed_statutory_report_templates import ky_filing_calendar_2026

    rows = {(r[0], r[1]): r[3] for r in ky_filing_calendar_2026()}
    assert len(rows) == 24
    assert rows[("KY_PENSION_SUBMISSION", "2026-01")] == rows[("KY_PENSION_RECON", "2026-01")] == date(2026, 2, 16)
    assert rows[("KY_PENSION_SUBMISSION", "2026-05")] == date(2026, 6, 15)
    assert all(d.weekday() < 5 for d in rows.values())


def test_caribbean_forms_print_as_form_pdfs_with_the_full_id_on_the_pdf_only(db, organization):
    """Caribbean reports P6: every DO / BB / BS / KY Category A and B form has a form-style PDF (backend and frontend
    lists agree); the member number stays masked in the report and the PDF prints the full one, falling back to the
    older NIB member field when the pension member number is blank."""
    from pathlib import Path

    from app.modules.payroll import uk_ca_form_pdf

    caribbean = {t for t, (country, *_rest) in uk_ca_form_pdf.FORMS.items() if country in ("DO", "BB", "BS", "KY")}
    assert len(caribbean) == 19       # + BS_WAGE_REGISTER (wage register and final pay, 2026-12-30)
    renderer = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "modules" / "payroll" / "Reports"
                / "templateReportRenderer.js").read_text(encoding="utf-8")
    assert all(f'"{t}"' in renderer for t in caribbean)

    creator = _make_user(db, "creator_kypdf@test.example.com")
    approver = _make_user(db, "approver_kypdf@test.example.com")
    _make_company(db, organization.id, country="KY")
    employee = _make_ky_employee(db, organization.id, code="KYPDF", name="Old Field", country_code="KY",
                                 compliance_fields={"nib_member_number": "pen-445566"})
    _make_ky_run_with_payslip(db, organization.id, employee.id, date(2026, 5, 29), employee_name="Old Field",
                              gross_pay=5400, employee_pension=270, employer_pension=270)
    report = service.generate_ky_pension_submission(
        db, organization.id, _build_ky_pension_submission_template(db, creator, approver, key="KY-PDF").id, 2026, 5,
        actor_id=creator.id)
    assert report.rendered_data["formSections"][1]["rows"][0]["member"] == "XXX-XX5566"
    assert uk_ca_form_pdf._full_ids(db, organization.id, [employee.id],
                                    ("pension_member_number", "nib_member_number")) == {employee.id: "PEN-445566"}
    assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report)[:4] == b"%PDF"
    assert uk_ca_form_pdf.filename(report) == "Pension-schedule-2026.pdf"


def _assert_form_pdfs_print(db, organization_id):
    """Caribbean reports P6: every form generated in the test prints as a form-style PDF."""
    from app.modules.payroll import uk_ca_form_pdf
    from app.modules.payroll.models import GeneratedReport

    reports = [r for r in db.query(GeneratedReport).filter(GeneratedReport.organization_id == organization_id).all()
               if r.report_type in uk_ca_form_pdf.FORMS]
    assert reports
    for r in reports:
        assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization_id, r)[:4] == b"%PDF", r.report_type
