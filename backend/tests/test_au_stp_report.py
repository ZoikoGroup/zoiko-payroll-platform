"""
tests/test_au_stp_report.py
------------------------------
Phase 9 (Forms & Reports, ZP-TAX-AU-2026-27-001 §12, 2026-09-17) —
proves the seeded "AU-STP" ReportTemplate (scripts/seed_statutory_
report_templates.py) generates correctly through the SAME generic
generate_report_from_template engine every other country's reports
already use (CA T4/RL1/ROE/PD7A, India Form 130/138/123, UK P60) — no
new generation code was needed for Australia, only the template
authoring this test reproduces inline. Also proves RtiSubmission's
widened submission_type set (now including "STP"/"SUPERSTREAM") and its
new schema_version column work end to end.
"""
from datetime import date

from app.modules.payroll import service
from app.modules.payroll.schemas import ReportTemplateUpsert, ReportTemplateComponentUpsert, ReportTemplateFieldUpsert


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


def _make_au_run_with_payslip(db, organization_id, status="Approved"):
    from app.modules.payroll.models import PayrollEmployee, PayrollRun, PayslipItem

    employee = PayrollEmployee(organization_id=organization_id, employee_code="AU-E001", name="Jamie Chen")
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
        employee_name="Jamie Chen", basic_salary=8000, gross_pay=8000,
        tds=1600, study_loan_deduction=400, employer_pension=960,
        total_deductions=2000, net_pay=6000,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return run, employee, item


def _build_au_stp_template(db, creator, approver):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="AU-STP", name="Single Touch Payroll (STP) Pay Event", reportType="STP",
            jurisdictionCountry="AU", reportingYear="2026-27", documentScope="AGGREGATE",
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
    earnings = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="earnings", label="Earnings"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, earnings.id, ReportTemplateFieldUpsert(
            fieldKey="gross_pay", label="Gross Pay", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="gross_pay",
        ), actor_id=creator.id,
    )
    payg = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="payg", label="PAYG Withholding"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, payg.id, ReportTemplateFieldUpsert(
            fieldKey="payg_withholding", label="PAYG Withholding", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="tds",
        ), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, payg.id, ReportTemplateFieldUpsert(
            fieldKey="stsl_component", label="STSL Component", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="study_loan_deduction",
        ), actor_id=creator.id,
    )
    superann = service.upsert_report_component(
        db, template.id, ReportTemplateComponentUpsert(componentKey="super", label="Superannuation"), actor_id=creator.id,
    )
    service.upsert_report_field(
        db, superann.id, ReportTemplateFieldUpsert(
            fieldKey="sg_amount", label="Superannuation Guarantee", fieldType="currency",
            dataSourceKind="PAYSLIP_ITEM", sourceColumn="employer_pension",
        ), actor_id=creator.id,
    )
    template = service.set_report_template_approver(db, template.id, actor_id=approver.id)
    assert template.status == "Approved"
    template = service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    template = service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    assert template.status == "Active"
    return template


def test_generate_au_stp_report_end_to_end(db, organization):
    """No new generation code exists for AU — this proves the fully
    generic generate_report_from_template engine (already proven for
    CA/IN/UK/US) produces correct AU figures with zero AU-specific
    branching anywhere in that function."""
    creator = _make_user(db, "au-stp-creator@test.example.com")
    approver = _make_user(db, "au-stp-approver@test.example.com")
    _make_au_company(db, organization.id)
    run, employee, item = _make_au_run_with_payslip(db, organization.id, status="Approved")
    template = _build_au_stp_template(db, creator, approver)

    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )
    assert generated.status == "Generated"
    assert generated.report_type == "STP"
    assert generated.jurisdiction_country == "AU"

    employees = generated.rendered_data["employees"]
    assert len(employees) == 1
    assert employees[0]["values"]["gross_pay"] == float(item.gross_pay)
    assert employees[0]["values"]["payg_withholding"] == float(item.tds)
    assert employees[0]["values"]["stsl_component"] == float(item.study_loan_deduction)
    assert employees[0]["values"]["sg_amount"] == float(item.employer_pension)
    assert generated.rendered_data["employer"]["employer_name"] == "Acme Australia Pty Ltd"


def test_au_stp_submission_tracking_lifecycle(db, organization):
    """RtiSubmission's widened submission_type set now accepts "STP" —
    same DRAFT->READY->SUBMITTED->ACKNOWLEDGED status-tracker-only
    lifecycle UK's FPS/EPS/P45 already use (never a real ATO
    transmission — see RtiSubmission's own docstring), plus the new
    schema_version column closing AU-AC23."""
    creator = _make_user(db, "au-stp-submit-creator@test.example.com")
    approver = _make_user(db, "au-stp-submit-approver@test.example.com")
    _make_au_company(db, organization.id)
    run, employee, item = _make_au_run_with_payslip(db, organization.id, status="Approved")
    template = _build_au_stp_template(db, creator, approver)
    generated = service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )

    submission = service.create_rti_submission(
        db, organization.id, generated.id, created_by_id=creator.id, schema_version="NAT-STP-2026-27",
    )
    assert submission.submission_type == "STP"
    assert submission.status == "DRAFT"
    assert submission.schema_version == "NAT-STP-2026-27"

    ready = service.set_rti_submission_status(db, organization.id, submission.id, "READY")
    assert ready.status == "READY"
    submitted = service.set_rti_submission_status(db, organization.id, submission.id, "SUBMITTED")
    assert submitted.status == "SUBMITTED"
    assert submitted.submitted_at is not None


def test_au_stp_appears_in_rti_forms_summary(db, organization):
    """_RTI_FORMS_SUMMARY_REPORT_TYPES's widened set gives Super Admin
    cross-org visibility into AU STP generation, the same way India's
    Form 130/138/123 were widened in 2026-09-10 — no schema change."""
    creator = _make_user(db, "au-stp-summary-creator@test.example.com")
    approver = _make_user(db, "au-stp-summary-approver@test.example.com")
    _make_au_company(db, organization.id)
    run, employee, item = _make_au_run_with_payslip(db, organization.id, status="Approved")
    template = _build_au_stp_template(db, creator, approver)
    service.generate_report_from_template(
        db, organization.id, template.id, run.id, reporting_period=run.period_label, actor_id=creator.id,
    )

    summary = service.get_rti_forms_summary(db, organization.id)
    assert any(row["reportType"] == "STP" for row in summary)


# ── Australia reports P1 (2026-12-24): STP Pay Event generator (specimen page 5) ────────────────────────────────

def _au_payslip_with_liability(db, organization_id, employee, period, pay_date, gross, tds, sg, qe, status="Approved"):
    from decimal import Decimal
    from app.modules.payroll.models import PayrollRun, PayslipItem

    run = PayrollRun(organization_id=organization_id, period_label=period, period_start=pay_date.replace(day=1),
                     period_end=pay_date, pay_date=pay_date, status=status,
                     total_gross=gross, total_deductions=tds, total_net=gross - tds)
    db.add(run)
    db.commit()
    db.refresh(run)
    item = PayslipItem(payroll_run_id=run.id, employee_id=employee.id, organization_id=organization_id,
                       employee_name=employee.name, country_code="AU", basic_salary=gross, gross_pay=gross,
                       tds=tds, study_loan_deduction=0, employer_pension=sg, total_deductions=tds, net_pay=gross - tds)
    db.add(item)
    db.commit()
    db.refresh(item)
    service.create_au_sg_liability(db, organization_id, employee.id, pay_date, Decimal(str(qe)), Decimal("12"),
                                   Decimal(str(sg)), payslip_item_id=item.id)
    db.commit()
    return run, item


def test_au_stp_pay_event_reports_year_to_date_qualifying_earnings_and_masked_tfn(db, organization):
    from app.modules.payroll.models import PayrollEmployee

    creator = _make_user(db, "au-stp-p1-creator@test.example.com")
    approver = _make_user(db, "au-stp-p1-approver@test.example.com")
    _make_au_company(db, organization.id)  # legacy tax_no 51824753556 = the ABN
    employee = PayrollEmployee(organization_id=organization.id, employee_code="AU-E101", name="Olivia Thompson",
                               country_code="AU", compliance_fields={"tfn": "987654321"})
    db.add(employee)
    db.commit()
    db.refresh(employee)
    # June 2026 belongs to the previous financial year and must not count.
    _au_payslip_with_liability(db, organization.id, employee, "Jun 2026", date(2026, 6, 26), 9999, 999, 999, 9999)
    _au_payslip_with_liability(db, organization.id, employee, "Jul 2026", date(2026, 7, 31), 3500, 755, 420, 3500)
    run, _item = _au_payslip_with_liability(db, organization.id, employee, "Aug 2026", date(2026, 8, 28),
                                            3500, 755, 420, 3500)
    template = _build_au_stp_template(db, creator, approver)  # the first (v1.0) AU-STP definition

    report = service.generate_au_stp_pay_event(db, organization.id, template.id, run.id, actor_id=creator.id)

    data = report.rendered_data
    assert report.report_type == "STP" and report.payroll_run_id == run.id and report.reporting_year == "2026-27"
    payee = data["employees"][0]["values"]
    assert payee["grossYtd"] == 7000.0 and payee["paygYtd"] == 1510.0
    assert payee["superYtd"] == 840.0 and payee["qeYtd"] == 7000.0
    assert payee["tfn"] == "XXX XXX 321"  # never the full TFN on screen
    details = {d["key"]: d["value"] for d in data["formDetails"]}
    assert details["abn"] == "51 824 753 556" and details["payees"] == "1"
    assert data["formSections"][0]["title"] == "Payee amounts (year to date, after 2 pay events)"
    # The v1.0 template's own fields still fill in (this pay event's figures).
    assert data["employer"]["gross_pay"] == 3500.0 and data["employer"]["sg_amount"] == 420.0
    assert any(w["code"] == "BMS_ID_MISSING" for w in data["validation"])
    # Date of birth (2026-12-24): carried for each payee; none recorded -> "Not recorded" plus a warning with the fix.
    payee_row = data["formSections"][0]["rows"][0]
    assert payee_row["dateOfBirth"] == "Not recorded"
    assert any(c[0] == "dateOfBirth" for c in data["formSections"][0]["columns"])
    assert any(w["code"] == "DOB_MISSING" and "Olivia Thompson" in w["message"] for w in data["validation"])

    # Regenerating the same run supersedes the first report.
    again = service.generate_au_stp_pay_event(db, organization.id, template.id, run.id, actor_id=creator.id)
    db.refresh(report)
    assert report.status == "Superseded" and again.status == "Generated"

    employee.date_of_birth = date(1991, 3, 14)
    db.commit()
    third = service.generate_au_stp_pay_event(db, organization.id, template.id, run.id, actor_id=creator.id)
    assert third.rendered_data["formSections"][0]["rows"][0]["dateOfBirth"] == "1991-03-14"
    assert not any(w["code"] == "DOB_MISSING" for w in third.rendered_data["validation"])


def test_au_stp_pay_event_refuses_an_unfinalized_run_or_a_missing_abn(db, organization):
    import pytest
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import CompanyComplianceDetails, PayrollEmployee

    creator = _make_user(db, "au-stp-p1r-creator@test.example.com")
    approver = _make_user(db, "au-stp-p1r-approver@test.example.com")
    company = _make_au_company(db, organization.id)
    employee = PayrollEmployee(organization_id=organization.id, employee_code="AU-E102", name="Mia Patel",
                               country_code="AU", compliance_fields={})
    db.add(employee)
    db.commit()
    db.refresh(employee)
    draft, _ = _au_payslip_with_liability(db, organization.id, employee, "Sep 2026", date(2026, 9, 25),
                                          2500, 435, 300, 2500, status="Draft")
    template = _build_au_stp_template(db, creator, approver)

    with pytest.raises(BadRequestException, match="is Draft"):
        service.generate_au_stp_pay_event(db, organization.id, template.id, draft.id)

    approved, _ = _au_payslip_with_liability(db, organization.id, employee, "Oct 2026", date(2026, 10, 30),
                                             2500, 435, 300, 2500)
    db.query(CompanyComplianceDetails).filter(CompanyComplianceDetails.id == company.id).update({"tax_no": "n/a"})
    db.commit()
    with pytest.raises(BadRequestException, match="ABN"):
        service.generate_au_stp_pay_event(db, organization.id, template.id, approved.id)


def _build_au_bas_template(db, creator, approver):
    template = service.upsert_report_template(
        db, ReportTemplateUpsert(
            templateKey="AU-BAS-PAYG", name="BAS PAYG Withholding (W1 / W2)", reportType="AU_BAS",
            jurisdictionCountry="AU", reportingYear="2026-27", documentScope="AGGREGATE",
        ), actor_id=creator.id,
    )
    template = service.set_report_template_approver(db, template.id, actor_id=approver.id)
    template = service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    return service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)


def test_au_bas_payg_w1_w2_for_a_quarter_reconciles_to_stp_and_shows_the_ato_payment(db, organization):
    """Australia reports P2: BAS W1/W2 for Q1 2026-27 (Jul-Sep by pay date) from finalized pay only, each run checked
    against its STP Pay Event, the ATO payment recorded for 2026-27-Q1, and the quarterly due date (28 Oct)."""
    from app.modules.payroll import au_reports, statutory_records
    from app.modules.payroll.models import PayrollEmployee

    creator = _make_user(db, "au-bas-creator@test.example.com")
    approver = _make_user(db, "au-bas-approver@test.example.com")
    _make_au_company(db, organization.id)
    employee = PayrollEmployee(organization_id=organization.id, employee_code="AU-E201", name="Jack Wilson",
                               country_code="AU", compliance_fields={"tfn": "123456782"})
    db.add(employee)
    db.commit()
    db.refresh(employee)
    jul, _ = _au_payslip_with_liability(db, organization.id, employee, "Jul 2026", date(2026, 7, 31), 4000, 800, 480, 4000)
    _au_payslip_with_liability(db, organization.id, employee, "Aug 2026", date(2026, 8, 28), 4000, 800, 480, 4000)
    _au_payslip_with_liability(db, organization.id, employee, "Sep 2026", date(2026, 9, 25), 4000, 800, 480, 4000,
                               status="Draft")  # not finalized: left out
    _au_payslip_with_liability(db, organization.id, employee, "Oct 2026", date(2026, 10, 30), 4000, 800, 480, 4000)
    service.generate_au_stp_pay_event(db, organization.id, _build_au_stp_template(db, creator, approver).id, jul.id)
    statutory_records.record(db, organization.id, record_type="AU_BAS_PAYMENT", period_key="2026-27-q1",
                             data={"amount": "1000", "paidDate": date.today().isoformat(), "reference": "PRN-1"})
    template = _build_au_bas_template(db, creator, approver)

    report = service.generate_au_bas_payg(db, organization.id, template.id, "2026-27", "QUARTERLY", 1,
                                          actor_id=creator.id)

    data = report.rendered_data
    assert report.report_type == "AU_BAS" and report.reporting_period == "2026-27-Q1"
    assert data["employerTotals"]["w1"] == 8000.0 and data["employerTotals"]["w2"] == 1600.0
    assert data["employerTotals"]["paid_to_ato"] == 1000.0
    assert data["dueDate"] == "2026-10-28"
    summary = {r["key"]: r["value"] for r in data["formSections"][0]["rows"]}
    assert summary["balance"] == 600.0
    recon = {r["run"]: r["result"] for r in data["formSections"][1]["rows"]}
    assert recon == {"Jul 2026": "Matches", "Aug 2026": "No STP Pay Event"}
    codes = {w["code"] for w in data["validation"]}
    assert "STP_NOT_GENERATED" in codes and "BAS_CYCLE_NOT_SET" in codes

    # Monthly: October 2026 is month 4 of the financial year, due 21 November; nothing paid yet.
    monthly = service.generate_au_bas_payg(db, organization.id, template.id, "2026-27", "MONTHLY", 4)
    assert monthly.rendered_data["employerTotals"]["w1"] == 4000.0
    assert monthly.rendered_data["dueDate"] == "2026-11-23"  # 21 Nov 2026 is a Saturday
    assert "BAS_PAYMENT_NOT_RECORDED" in {w["code"] for w in monthly.rendered_data["validation"]}
    assert au_reports.bas_period("2026-27", "QUARTERLY", 2)["dueDate"] == date(2027, 3, 1)  # 28 Feb 2027 is a Sunday


def test_au_stp_update_finalisation_income_statement_and_tfn_declaration(db, organization):
    """Australia reports P4/P5: an STP Update Event shows each payee's YTD now against what the last STP report sent
    (v1, v2 lineage); the STP Finalisation lists final YTD with the declaration and the 14 July due date; the income
    statement is tax ready only once a finalisation includes the employee; the TFN declaration masks the TFN."""
    import pytest
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import PayrollEmployee, PayslipItem

    creator = _make_user(db, "au-p45-creator@test.example.com")
    approver = _make_user(db, "au-p45-approver@test.example.com")
    company = _make_au_company(db, organization.id)
    company.tax_identifiers = {"abn": "51824753556", "signatory_name": "K. Doyle", "signatory_title": "Payroll Manager"}
    db.commit()
    employee = PayrollEmployee(organization_id=organization.id, employee_code="AU-E301", name="Noah Lee",
                               country_code="AU", au_tfn_status="PROVIDED", au_residency_status="RESIDENT",
                               au_tax_free_threshold_claimed=True,
                               compliance_fields={"tfn": "123456782", "tfn_declaration_signed": "2025-07-01"})
    db.add(employee)
    db.commit()
    db.refresh(employee)
    run, item = _au_payslip_with_liability(db, organization.id, employee, "Jul 2025", date(2025, 7, 31), 5000, 1000, 600, 5000)
    stp = service.generate_au_stp_pay_event(db, organization.id, _build_au_stp_template(db, creator, approver).id, run.id)
    assert stp.reporting_year == "2025-26"

    def template(key, report_type, scope="AGGREGATE"):
        t = service.upsert_report_template(db, ReportTemplateUpsert(
            templateKey=key, name=key, reportType=report_type, jurisdictionCountry="AU", reportingYear="2025-26",
            documentScope=scope), actor_id=creator.id)
        service.set_report_template_approver(db, t.id, actor_id=approver.id)
        service.set_report_template_status(db, t.id, "Published", actor_id=creator.id)
        return service.set_report_template_status(db, t.id, "Active", actor_id=creator.id)

    update_template = template("AU-STP-UPDATE", "AU_STP_UPDATE")
    # A correction after the pay event: gross 5000 -> 5200.
    db.query(PayslipItem).filter(PayslipItem.id == item.id).update({"gross_pay": 5200})
    db.commit()
    v1 = service.generate_au_stp_update_event(db, organization.id, update_template.id, "2025-26", date(2025, 8, 15))
    row = v1.rendered_data["formSections"][0]["rows"][0]
    assert row["grossYtdBefore"] == 5000.0 and row["grossYtd"] == 5200.0 and row["result"] == "Changed"
    assert {d["key"]: d["value"] for d in v1.rendered_data["formDetails"]}["version"] == "v1"
    v2 = service.generate_au_stp_update_event(db, organization.id, update_template.id, "2025-26", date(2025, 8, 20))
    details = {d["key"]: d["value"] for d in v2.rendered_data["formDetails"]}
    assert details["version"] == "v2" and v2.rendered_data["formSections"][0]["rows"][0]["result"] == "No change"
    with pytest.raises(BadRequestException, match="financial year"):
        service.generate_au_stp_update_event(db, organization.id, update_template.id, "2025-26", date(2026, 7, 1))

    statement_template = template("AU-INCOME-STATEMENT", "AU_INCOME_STATEMENT", "PER_EMPLOYEE")
    before = service.generate_au_income_statement(db, organization.id, statement_template.id, employee.id, "2025-26")
    assert {d["key"]: d["value"] for d in before.rendered_data["formDetails"]}["status"] == "Not tax ready"

    final = service.generate_au_stp_finalisation(db, organization.id, template("AU-STP-FINAL", "AU_STP_FINALISATION").id,
                                                 "2025-26")
    fd = {d["key"]: d["value"] for d in final.rendered_data["formDetails"]}
    assert final.rendered_data["dueDate"] == "2026-07-14"
    assert "K. Doyle, Payroll Manager" in fd["declaration"]
    assert final.rendered_data["formSections"][0]["rows"][0]["final"] == "Yes"

    after = service.generate_au_income_statement(db, organization.id, statement_template.id, employee.id, "2025-26")
    after_details = {d["key"]: d["value"] for d in after.rendered_data["formDetails"]}
    assert after_details["status"] == "Tax ready" and after_details["tfn"] == "XXX XXX 782"
    amounts = {r["key"]: r["value"] for r in after.rendered_data["formSections"][0]["rows"]}
    assert amounts["gross"] == 5200.0 and amounts["payg"] == 1000.0

    tfn = service.generate_au_tfn_declaration(db, organization.id,
                                              template("AU-TFN-DECL", "AU_TFN_DECLARATION", "PER_EMPLOYEE").id, employee.id)
    decl = {r["key"]: r["value"] for r in tfn.rendered_data["formSections"][0]["rows"]}
    assert decl["tfn"] == "XXX XXX 782" and decl["threshold"] == "Yes"
    assert decl["residency"] == "Australian resident for tax purposes" and decl["signed"] == "2025-07-01"
    assert "123456782" not in str(tfn.rendered_data)

    # Australia reports P6: every one of these prints as a form-style PDF.
    from app.modules.payroll import uk_ca_form_pdf
    for report in (stp, v2, final, after, tfn):
        assert uk_ca_form_pdf.uk_ca_form_pdf_bytes(db, organization.id, report)[:4] == b"%PDF"
