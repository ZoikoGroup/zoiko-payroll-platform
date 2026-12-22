"""
tests/test_india_forms_122_123_124.py
---------------------------------------
Coverage for Forms 122 (SalaryTdsDeclaration), 124 (SalaryTdsClaim), 123
(EmployeeBenefitValuation) — ZP-TAX-IN-2026-27-001 §6.2, gap-closure
Phase E (2026-09-10) — CRUD/status-transition service functions, the
get_india_salary_tds_inputs resolver that feeds them into the salary TDS
projection, and the engine-level consumption in india.py.
"""

from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.payroll import service
from app.modules.payroll.models import PayrollEmployee


def _make_in_employee(db, org_id, code="F1"):
    emp = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Employee {code}", country_code="IN")
    db.add(emp)
    db.commit()
    db.refresh(emp)
    return emp


def _make_approver(db, email="approver_forms@test.example.com"):
    from app.modules.auth.models import User, UserRole
    user = User(email=email, hashed_password="x", role=UserRole.PAYROLL_ADMIN, first_name="A", last_name="B")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


# ── Form 122: SalaryTdsDeclaration ───────────────────────────────────────

def test_declaration_lifecycle_draft_submit_approve(db, organization):
    emp = _make_in_employee(db, organization.id)
    approver = _make_approver(db, "approver_f122a@test.example.com")

    declaration = service.create_salary_tds_declaration(
        db, organization.id, emp.id, "2026-27",
        prior_employer_salary=Decimal("200000"), prior_employer_tds_deducted=Decimal("10000"),
    )
    assert declaration.status == "Draft"

    submitted = service.submit_salary_tds_declaration(db, organization.id, declaration.id)
    assert submitted.status == "Submitted"

    approved = service.approve_salary_tds_declaration(db, organization.id, declaration.id, approver.id)
    assert approved.status == "Approved"
    assert approved.approved_by_id == approver.id


def test_declaration_cannot_approve_before_submit(db, organization):
    emp = _make_in_employee(db, organization.id)
    approver = _make_approver(db, "approver_f122b@test.example.com")
    declaration = service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27")
    with pytest.raises(BadRequestException):
        service.approve_salary_tds_declaration(db, organization.id, declaration.id, approver.id)


def test_declaration_approving_new_one_supersedes_prior_approved(db, organization):
    emp = _make_in_employee(db, organization.id)
    approver = _make_approver(db, "approver_f122c@test.example.com")

    first = service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27", other_income=Decimal("1000"))
    service.submit_salary_tds_declaration(db, organization.id, first.id)
    service.approve_salary_tds_declaration(db, organization.id, first.id, approver.id)

    second = service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27", other_income=Decimal("5000"))
    service.submit_salary_tds_declaration(db, organization.id, second.id)
    service.approve_salary_tds_declaration(db, organization.id, second.id, approver.id)

    db.refresh(first)
    assert first.status == "Superseded"
    inputs = service.get_india_salary_tds_inputs(db, organization.id, emp.id, "2026-27")
    assert inputs["other_income_for_tds"] == Decimal("5000")


# ── Form 124: SalaryTdsClaim ──────────────────────────────────────────────

def test_claim_rejects_unknown_claim_type(db, organization):
    emp = _make_in_employee(db, organization.id)
    with pytest.raises(BadRequestException):
        service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", "NOT_A_REAL_TYPE", Decimal("1000"))


def test_claim_lifecycle_submit_approve(db, organization):
    emp = _make_in_employee(db, organization.id)
    approver = _make_approver(db, "approver_f124a@test.example.com")
    claim = service.create_salary_tds_claim(
        db, organization.id, emp.id, "2026-27", "SECTION_80C", Decimal("150000"), evidence_reference="LIC receipt #123",
    )
    service.submit_salary_tds_claim(db, organization.id, claim.id)
    approved = service.approve_salary_tds_claim(db, organization.id, claim.id, approver.id)
    assert approved.status == "Approved"


def test_claim_reject_records_reason(db, organization):
    emp = _make_in_employee(db, organization.id)
    claim = service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", "LTA", Decimal("20000"))
    service.submit_salary_tds_claim(db, organization.id, claim.id)
    rejected = service.reject_salary_tds_claim(db, organization.id, claim.id, "Evidence not sufficient")
    assert rejected.status == "Rejected"
    assert rejected.rejection_reason == "Evidence not sufficient"


def test_only_approved_claims_count_toward_tds_inputs(db, organization):
    emp = _make_in_employee(db, organization.id)
    approver = _make_approver(db, "approver_f124b@test.example.com")
    approved_claim = service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", "SECTION_80C", Decimal("100000"))
    service.submit_salary_tds_claim(db, organization.id, approved_claim.id)
    service.approve_salary_tds_claim(db, organization.id, approved_claim.id, approver.id)

    draft_claim = service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", "LTA", Decimal("999999"))

    inputs = service.get_india_salary_tds_inputs(db, organization.id, emp.id, "2026-27")
    assert inputs["claims_total"] == Decimal("100000")  # draft_claim's 999999 excluded


# ── Form 123: EmployeeBenefitValuation ────────────────────────────────────

def test_benefit_valuation_rejects_unknown_type(db, organization):
    emp = _make_in_employee(db, organization.id)
    with pytest.raises(BadRequestException):
        service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026-27", "SPACESHIP", Decimal("1000"))


def test_only_issued_benefit_valuations_count_toward_tds_inputs(db, organization):
    emp = _make_in_employee(db, organization.id)
    issued = service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026-27", "CAR", Decimal("50000"))
    service.issue_employee_benefit_valuation(db, organization.id, issued.id)
    service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026-27", "ACCOMMODATION", Decimal("999999"))  # stays Draft

    inputs = service.get_india_salary_tds_inputs(db, organization.id, emp.id, "2026-27")
    assert inputs["perquisites_total"] == Decimal("50000")


# ── Resolver defaults + org isolation ─────────────────────────────────────

def test_salary_tds_inputs_all_zero_when_nothing_configured(db, organization):
    emp = _make_in_employee(db, organization.id)
    inputs = service.get_india_salary_tds_inputs(db, organization.id, emp.id, "2026-27")
    assert inputs == {
        "other_income_for_tds": Decimal("0"), "tds_already_deducted": Decimal("0"),
        "claims_total": Decimal("0"), "perquisites_total": Decimal("0"),
    }


def test_india_tax_year_for_date():
    assert service.india_tax_year_for_date(date(2026, 6, 15)) == "2026-27"
    assert service.india_tax_year_for_date(date(2027, 3, 31)) == "2026-27"
    assert service.india_tax_year_for_date(date(2027, 4, 1)) == "2027-28"



# ── India Standard Prompt (2026-12-17): versions, accepted amounts, valuation detail ──

def test_declaration_versions_regime_and_latest_approved_wins(db, organization):
    emp = _make_in_employee(db, organization.id, "V122")
    approver = _make_approver(db, "approver_v122@test.example.com")
    with pytest.raises(BadRequestException, match="negative"):
        service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27", other_income=Decimal("-1"))
    with pytest.raises(BadRequestException, match="tax year"):
        service.create_salary_tds_declaration(db, organization.id, emp.id, "FY2026")

    v1 = service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27", other_income=Decimal("1000"),
                                               actor_id=approver.id)
    service.submit_salary_tds_declaration(db, organization.id, v1.id)
    service.approve_salary_tds_declaration(db, organization.id, v1.id, approver.id)
    v2 = service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27", other_income=Decimal("4000"))
    service.submit_salary_tds_declaration(db, organization.id, v2.id)
    approved = service.approve_salary_tds_declaration(db, organization.id, v2.id, approver.id)
    assert (v1.version_no, approved.version_no) == (1, 2)
    assert approved.previous_version_id == v1.id
    assert approved.tax_regime == "new"          # no regime on the employee = the default regime
    assert v1.created_by_id == approver.id
    assert service.get_india_salary_tds_inputs(db, organization.id, emp.id, "2026-27")["other_income_for_tds"] == Decimal("4000")


def test_claim_approved_amount_drives_tds_and_reviewer_is_recorded(db, organization):
    emp = _make_in_employee(db, organization.id, "C124")
    approver = _make_approver(db, "approver_c124@test.example.com")
    with pytest.raises(BadRequestException, match="more than zero"):
        service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", "SECTION_80C", Decimal("0"))
    claim = service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", "SECTION_80C", Decimal("150000"))
    submitted = service.submit_salary_tds_claim(db, organization.id, claim.id)
    assert submitted.submitted_at is not None
    with pytest.raises(BadRequestException, match="more than the amount claimed"):
        service.approve_salary_tds_claim(db, organization.id, claim.id, approver.id, approved_amount=Decimal("200000"))
    approved = service.approve_salary_tds_claim(db, organization.id, claim.id, approver.id, approved_amount=Decimal("60000"))
    assert approved.approved_amount == Decimal("60000") and approved.reviewed_by_id == approver.id
    assert service.get_india_salary_tds_inputs(db, organization.id, emp.id, "2026-27")["claims_total"] == Decimal("60000")

    other = service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", "LTA", Decimal("10000"))
    service.submit_salary_tds_claim(db, organization.id, other.id)
    rejected = service.reject_salary_tds_claim(db, organization.id, other.id, "No tickets", reviewer_id=approver.id)
    assert rejected.reviewed_by_id == approver.id and rejected.reviewed_at is not None


def test_india_benefit_valuation_detail_and_country_filter(db, organization):
    emp = _make_in_employee(db, organization.id, "B123")
    with pytest.raises(BadRequestException, match="Valuation date"):
        service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026-27", "CAR", Decimal("1000"),
                                                  valuation_date=date(2027, 4, 1), india=True)
    row = service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026-27", "CAR", Decimal("0"),
                                                    exempt_value=Decimal("24000"), valuation_date=date(2026, 6, 1),
                                                    india=True)
    assert (row.taxability, row.exempt_value) == ("EXEMPT", Decimal("24000"))
    # The shared (Singapore) path keeps its calendar-year tax year and leaves the India fields empty.
    sg_style = service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026", "OTHER", Decimal("10"))
    assert sg_style.taxability is None
    sg_emp = PayrollEmployee(organization_id=organization.id, employee_code="SG1", name="SG", country_code="SG")
    db.add(sg_emp)
    db.commit()
    service.create_employee_benefit_valuation(db, organization.id, sg_emp.id, "2026", "CAR", Decimal("5"))
    listed = service.list_employee_benefit_valuations(db, organization.id, country_code="IN")
    assert {v.employee_id for v in listed} == {emp.id}


def test_form_123_states_no_benefits_and_pending_valuation(db, organization):
    from app.modules.payroll.models import CompanyComplianceDetails
    from app.modules.payroll.schemas import ReportTemplateComponentUpsert, ReportTemplateUpsert

    approver = _make_approver(db, "approver_f123state@test.example.com")
    creator = _make_approver(db, "creator_f123state@test.example.com")
    db.add(CompanyComplianceDetails(organization_id=organization.id, name="Acme India", tax_no="BLRA12345B",
                                    jurisdiction_country="IN", jurisdiction_state=""))
    db.commit()
    emp = _make_in_employee(db, organization.id, "S123")
    template = service.upsert_report_template(db, ReportTemplateUpsert(
        templateKey="IN-FORM-123-STATE", name="Form 123", reportType="FORM_123", jurisdictionCountry="IN",
        reportingYear="2026-27", documentScope="PER_EMPLOYEE"), actor_id=creator.id)
    service.upsert_report_component(db, template.id, ReportTemplateComponentUpsert(
        componentKey="benefits", label="Perquisites"), actor_id=creator.id)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)

    none = service.generate_india_form_123(db, organization.id, template.id, emp.id, "2026-27")
    assert none.rendered_data["employees"][0]["benefitState"] == "NO_BENEFITS"
    service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026-27", "CAR", Decimal("1000"), india=True)
    pending = service.generate_india_form_123(db, organization.id, template.id, emp.id, "2026-27")
    assert pending.rendered_data["employees"][0]["benefitState"] == "PENDING_VALUATION"
    assert pending.rendered_data["employees"][0]["benefits"] == []


# ── Sample-PDF Phase 1 (2026-12-18): details and summaries shown on 122 / 123 ──

def _active_in_template(db, report_type, key, creator, approver, component="employer_info"):
    from app.modules.payroll.schemas import ReportTemplateComponentUpsert, ReportTemplateUpsert

    template = service.upsert_report_template(db, ReportTemplateUpsert(
        templateKey=key, name=report_type, reportType=report_type, jurisdictionCountry="IN",
        reportingYear="2026-27", documentScope="PER_EMPLOYEE"), actor_id=creator.id)
    service.upsert_report_component(db, template.id, ReportTemplateComponentUpsert(
        componentKey=component, label="Main"), actor_id=creator.id)
    service.set_report_template_approver(db, template.id, actor_id=approver.id)
    service.set_report_template_status(db, template.id, "Published", actor_id=creator.id)
    service.set_report_template_status(db, template.id, "Active", actor_id=creator.id)
    return template


def test_form_123_salary_summary_and_form_122_details_and_payroll_impact(db, organization):
    from app.modules.payroll.models import CompanyComplianceDetails, PayrollRun, PayslipItem

    approver = _make_approver(db, "approver_p1forms@test.example.com")
    creator = _make_approver(db, "creator_p1forms@test.example.com")
    db.add(CompanyComplianceDetails(organization_id=organization.id, name="Acme India", tax_no="BLRA12345B",
                                    jurisdiction_country="IN", jurisdiction_state="", address="Plot 42, Hyderabad"))
    db.commit()
    emp = _make_in_employee(db, organization.id, "SUN-1187")
    emp.designation = "Engineer"
    emp.date_of_joining = date(2026, 10, 1)
    emp.uan = "101234567890"
    db.commit()
    for status, gross in (("Approved", 130000), ("Draft", 99999)):     # a Draft run never counts
        run = PayrollRun(organization_id=organization.id, period_label="Oct 2026", period_start=date(2026, 10, 1),
                         period_end=date(2026, 10, 31), pay_date=date(2026, 10, 31), status=status)
        db.add(run)
        db.commit()
        db.add(PayslipItem(payroll_run_id=run.id, employee_id=emp.id, organization_id=organization.id,
                           employee_name=emp.name, country_code="IN", gross_pay=gross, tds=0, total_deductions=0,
                           net_pay=gross))
        db.commit()
    car = service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026-27", "CAR", Decimal("48000"),
                                                    india=True)
    service.issue_employee_benefit_valuation(db, organization.id, car.id)

    f123 = _active_in_template(db, "FORM_123", "IN-FORM-123-P1", creator, approver)
    data = service.generate_india_form_123(db, organization.id, f123.id, emp.id, "2026-27").rendered_data["employees"][0]
    assert data["salarySummary"] == {"salaryExcludingPerquisites": 130000.0, "perquisites": 48000.0,
                                     "profitsInLieu": 0.0, "totalGrossSalary": 178000.0}
    assert data["details"]["employeeCode"] == "SUN-1187"
    assert data["details"]["designation"] == "Engineer"
    assert data["details"]["employerAddress"] == "Plot 42, Hyderabad"

    declaration = service.create_salary_tds_declaration(
        db, organization.id, emp.id, "2026-27", prior_employer_salary=Decimal("368800"),
        prior_employer_tds_deducted=Decimal("4160"))
    service.submit_salary_tds_declaration(db, organization.id, declaration.id)
    service.approve_salary_tds_declaration(db, organization.id, declaration.id, approver.id)
    f122 = _active_in_template(db, "FORM_122", "IN-FORM-122-P1", creator, approver)
    data = service.generate_india_form_122(db, organization.id, f122.id, emp.id, "2026-27").rendered_data["employees"][0]
    assert data["payrollImpact"] == {"incomeAddedToProjection": 368800.0, "tdsCreditGiven": 4160.0}
    assert data["details"]["dateOfJoining"] == "2026-10-01"
    assert data["details"]["uan"] == "101234567890"
    assert data["details"]["declarationDate"] is not None


def test_form_124_never_shows_the_employer_signatory_form_123_does(db, organization):
    """Forms 122 / 124 are signed by the employee; the employer's signatory
    (Company Compliance setting) is shown on Form 123 only."""
    from app.modules.payroll.models import CompanyComplianceDetails

    approver = _make_approver(db, "approver_p2sig@test.example.com")
    creator = _make_approver(db, "creator_p2sig@test.example.com")
    db.add(CompanyComplianceDetails(organization_id=organization.id, name="Acme India", tax_no="BLRA12345B",
                                    jurisdiction_country="IN", jurisdiction_state="",
                                    tax_identifiers={"signatory_name": "A. Kumar", "signatory_place": "Pune"}))
    db.commit()
    emp = _make_in_employee(db, organization.id, "SIG124")
    service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", "SECTION_80C", Decimal("1000"))
    f124 = _active_in_template(db, "FORM_124", "IN-FORM-124-P2", creator, approver)
    f123 = _active_in_template(db, "FORM_123", "IN-FORM-123-P2", creator, approver)
    d124 = service.generate_india_form_124(db, organization.id, f124.id, emp.id, "2026-27").rendered_data
    assert "signatoryName" not in d124["employees"][0]["details"]
    d123 = service.generate_india_form_123(db, organization.id, f123.id, emp.id, "2026-27").rendered_data
    assert d123["employees"][0]["details"]["signatoryName"] == "A. Kumar"
    assert d123["employees"][0]["details"]["signatoryPlace"] == "Pune"


# ── Sample-PDF Phase 3 (2026-12-18): optional record detail on Forms 122 / 123 / 124 ──

def _in_company(db, organization_id):
    from app.modules.payroll.models import CompanyComplianceDetails

    db.add(CompanyComplianceDetails(organization_id=organization_id, name="Acme India", tax_no="BLRA12345B",
                                    jurisdiction_country="IN", jurisdiction_state=""))
    db.commit()


def _pdf_text(db, organization_id, report):
    import io

    from pypdf import PdfReader
    from app.modules.payroll import india_form_pdf

    reader = PdfReader(io.BytesIO(india_form_pdf.india_form_pdf_bytes(db, organization_id, report)))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_form_122_previous_employer_and_twelve_lines_without_changing_tds_inputs(db, organization):
    approver = _make_approver(db, "approver_p3f122@test.example.com")
    creator = _make_approver(db, "creator_p3f122@test.example.com")
    _in_company(db, organization.id)
    emp = _make_in_employee(db, organization.id, "P3122")
    emp.date_of_joining = date(2026, 10, 1)
    db.commit()
    details = {"prev_employer_name": "Bluewave Software Ltd.", "prev_employer_tan": "blrb04412e",
               "prev_employer_address": "Outer Ring Road, Bengaluru", "prev_employment_from": date(2026, 4, 1),
               "prev_employment_to": date(2026, 9, 30), "prev_salary_paid": Decimal("480000"),
               "prev_hra_exempt": Decimal("60000"), "prev_standard_deduction": Decimal("50000"),
               "prev_professional_tax": Decimal("1200"), "prev_deductions_claimed": Decimal("28800"),
               "prev_pf_transferred": True}
    with pytest.raises(BadRequestException, match="not a valid TAN"):
        service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27",
                                              details={**details, "prev_employer_tan": "BLR123"})
    with pytest.raises(BadRequestException, match="before the date of joining"):
        service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27",
                                              details={**details, "prev_employment_to": date(2026, 10, 15)})
    with pytest.raises(BadRequestException, match="Unknown field"):
        service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27", details={"salary": 1})

    row = service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27",
                                                prior_employer_salary=Decimal("368800"),
                                                prior_employer_tds_deducted=Decimal("4160"), details=details)
    assert row.prev_employer_tan == "BLRB04412E" and row.prev_pf_transferred is True
    service.submit_salary_tds_declaration(db, organization.id, row.id)
    service.approve_salary_tds_declaration(db, organization.id, row.id, approver.id)
    # The TDS projection reads exactly the same two amounts as before.
    inputs = service.get_india_salary_tds_inputs(db, organization.id, emp.id, "2026-27")
    assert (inputs["other_income_for_tds"], inputs["tds_already_deducted"]) == (Decimal("368800"), Decimal("4160"))

    f122 = _active_in_template(db, "FORM_122", "IN-FORM-122-P3", creator, approver)
    data = service.generate_india_form_122(db, organization.id, f122.id, emp.id, "2026-27").rendered_data
    block = data["employees"][0]
    lines = {l["no"]: l.get("amount", l.get("text")) for l in block["incomeDetails"]}
    assert (lines["1"], lines["2"], lines["4"], lines["6"], lines["9"], lines["11"], lines["12"]) == (
        480000.0, 0.0, 480000.0, 420000.0, 368800.0, 4160.0, "Yes")
    assert block["previousEmployer"]["period"] == "2026-04-01 to 2026-09-30"
    assert not any(v["code"] == "BREAKDOWN_DIFFERS" for v in data["validation"])   # 420000 - 50000 - 1200 = 368800
    text = _pdf_text(db, organization.id, service.generate_india_form_122(db, organization.id, f122.id, emp.id, "2026-27"))
    for expected in ("FORM 122", "Replaces Form 12B", "Bluewave Software Ltd.", "BLRB04412E", "4,80,000", "Nil",
                     "Income and tax details from the previous employer", "do hereby certify"):
        assert expected in text, expected


def test_form_122_breakdown_mismatch_warns_and_old_declaration_shows_dashes(db, organization):
    approver = _make_approver(db, "approver_p3mis@test.example.com")
    creator = _make_approver(db, "creator_p3mis@test.example.com")
    _in_company(db, organization.id)
    emp = _make_in_employee(db, organization.id, "P3MIS")
    old = service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27", prior_employer_salary=Decimal("1000"))
    service.submit_salary_tds_declaration(db, organization.id, old.id)
    service.approve_salary_tds_declaration(db, organization.id, old.id, approver.id)
    f122 = _active_in_template(db, "FORM_122", "IN-FORM-122-P3M", creator, approver)
    data = service.generate_india_form_122(db, organization.id, f122.id, emp.id, "2026-27").rendered_data
    lines = {l["no"]: l.get("amount") for l in data["employees"][0]["incomeDetails"]}
    assert lines["1"] is None and lines["4"] is None and lines["9"] == 1000.0     # no breakdown entered: '—'

    new = service.create_salary_tds_declaration(db, organization.id, emp.id, "2026-27", prior_employer_salary=Decimal("1000"),
                                                details={"prev_salary_paid": Decimal("5000")})
    service.submit_salary_tds_declaration(db, organization.id, new.id)
    service.approve_salary_tds_declaration(db, organization.id, new.id, approver.id)
    data = service.generate_india_form_122(db, organization.id, f122.id, emp.id, "2026-27").rendered_data
    assert any(v["code"] == "BREAKDOWN_DIFFERS" for v in data["validation"])
    assert {l["no"]: l.get("amount") for l in data["employees"][0]["incomeDetails"]}["9"] == 1000.0   # never adjusted


def test_form_123_eight_rows_and_profits_in_lieu_singapore_types_untouched(db, organization):
    approver = _make_approver(db, "approver_p3f123@test.example.com")
    creator = _make_approver(db, "creator_p3f123@test.example.com")
    _in_company(db, organization.id)
    emp = _make_in_employee(db, organization.id, "P3123")
    with pytest.raises(BadRequestException, match="Unknown benefit_type"):     # Singapore path: India-only type refused
        service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026", "MEALS_GIFTS", Decimal("1"))
    with pytest.raises(BadRequestException, match="India Form 123 only"):
        service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026", "CAR", Decimal("1"),
                                                  details={"amount_recovered": Decimal("1")})
    entries = [("CAR", Decimal("48000"), {"value_as_per_rules": Decimal("48000")}, "Company car, 1.6 L"),
               ("CONCESSIONAL_LOAN", Decimal("9400"), {}, "Loan 2,35,000 at 4% below"),
               ("EMPLOYER_PAID_OBLIGATION", Decimal("5000"), {"value_as_per_rules": Decimal("6000"),
                                                             "amount_recovered": Decimal("1000")}, None),
               ("PROFITS_IN_LIEU", Decimal("20000"), {}, "Notice pay")]
    for btype, value, extra, desc in entries:
        b = service.create_employee_benefit_valuation(db, organization.id, emp.id, "2026-27", btype, value,
                                                      description=desc, india=True, details=extra)
        service.issue_employee_benefit_valuation(db, organization.id, b.id)
    f123 = _active_in_template(db, "FORM_123", "IN-FORM-123-P3", creator, approver)
    block = service.generate_india_form_123(db, organization.id, f123.id, emp.id, "2026-27").rendered_data["employees"][0]
    rows = {r["no"]: r for r in block["perquisiteRows"]}
    assert len(rows) == 8
    assert (rows[2]["valueAsPerRules"], rows[2]["chargeable"], rows[2]["details"]) == (48000.0, 48000.0, "Company car, 1.6 L")
    assert (rows[4]["valueAsPerRules"], rows[4]["chargeable"]) == (9400.0, 9400.0)          # value falls back to chargeable
    assert (rows[7]["valueAsPerRules"], rows[7]["amountRecovered"], rows[7]["chargeable"]) == (6000.0, 1000.0, 5000.0)
    assert rows[1]["chargeable"] == 0.0 and rows[8]["chargeable"] == 0.0                     # Nil rows still printed
    assert block["perquisiteTotals"] == {"valueAsPerRules": 63400.0, "amountRecovered": 1000.0, "chargeable": 62400.0}
    assert block["profitsInLieu"] == {"amount": 20000.0, "details": "Notice pay"}
    assert block["salarySummary"]["totalGrossSalary"] == 82400.0                             # no payroll + 62400 + 20000
    text = _pdf_text(db, organization.id, service.generate_india_form_123(db, organization.id, f123.id, emp.id, "2026-27"))
    for expected in ("FORM 123", "Replaces Form 12BA", "Company car, 1.6 L", "48,000", "Notice pay", "Verification"):
        assert expected in text, expected


def test_form_124_four_rows_landlord_and_chapter_via_breakup(db, organization):
    approver = _make_approver(db, "approver_p3f124@test.example.com")
    creator = _make_approver(db, "creator_p3f124@test.example.com")
    _in_company(db, organization.id)
    emp = _make_in_employee(db, organization.id, "P3124")
    emp.tax_regime = "old"
    db.commit()
    with pytest.raises(BadRequestException, match="landlord's PAN"):
        service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", "HRA_EXEMPTION", Decimal("312000"),
                                        details={"rent_per_month": Decimal("26000"), "rent_months": 12})

    def claim(ctype, amount, approve=None, reject=False, **details):
        c = service.create_salary_tds_claim(db, organization.id, emp.id, "2026-27", ctype, Decimal(amount),
                                            evidence_reference=f"proof-{ctype}", details=details)
        service.submit_salary_tds_claim(db, organization.id, c.id)
        if reject:
            service.reject_salary_tds_claim(db, organization.id, c.id, "No proof", reviewer_id=approver.id)
        elif approve is not None:
            service.approve_salary_tds_claim(db, organization.id, c.id, approver.id, approved_amount=Decimal(approve))
        return c

    claim("HRA_EXEMPTION", "312000", approve="240000", rent_per_month=Decimal("26000"), rent_months=12,
          landlord_name="Suresh Naidu", landlord_pan="ABCDE1234F", landlord_address="Banjara Hills, Hyderabad")
    claim("SECTION_80D", "25000", approve="25000", description="Health insurance - self and family")
    claim("SECTION_80C", "86400", approve="86400", description="Employee provident fund")
    claim("SECTION_80C", "90000", approve="63600", description="LIC + ELSS")
    claim("SECTION_80CCD_1B", "50000", approve="50000", description="NPS Tier I")
    claim("LTA", "10000", reject=True)
    # The projection still adds up every approved amount — new types included.
    assert service.get_india_salary_tds_inputs(db, organization.id, emp.id, "2026-27")["claims_total"] == Decimal("465000")

    f124 = _active_in_template(db, "FORM_124", "IN-FORM-124-P3", creator, approver)
    block = service.generate_india_form_124(db, organization.id, f124.id, emp.id, "2026-27").rendered_data["employees"][0]
    rows = {r["no"]: r for r in block["claimRows"]}
    assert (rows[1]["declared"], rows[1]["allowed"], rows[1]["detail"]) == (312000.0, 240000.0, "₹26,000 × 12 months")
    assert (rows[2]["declared"], rows[2]["allowed"]) == (0.0, 0.0)                          # rejected LTA adds nothing
    assert (rows[4]["declared"], rows[4]["allowed"]) == (251400.0, 225000.0)
    assert block["landlord"]["name"] == "Suresh Naidu" and block["landlord"]["pan"] != "ABCDE1234F"   # masked
    assert block["landlord"]["rentPerMonth"] == 26000.0
    assert [b["section"] for b in block["chapterViaBreakup"]] == ["80C", "80C", "80CCD(1B)", "80D"]
    assert block["subtotal80c"]["declared"] == 176400.0 and block["subtotal80c"]["allowed"] == 150000.0
    assert block["lender"] is None
    text = _pdf_text(db, organization.id, service.generate_india_form_124(db, organization.id, f124.id, emp.id, "2026-27"))
    for expected in ("FORM 124", "Replaces Form 12BB", "Suresh Naidu", "26,000", "80CCD(1B)", "1,50,000"):
        assert expected in text, expected
    assert "ABCDE1234F" not in text                                                   # landlord PAN stays masked


# ── Registration IDs reach the forms: sign-up + "Edit organization" (2026-12-18) ──

_IN_IDS = {"gstin": "36ABCDE1234F1Z5", "pan": "ABCDE1234F", "tan": "BLRA12345B",
           "signatory_name": "A. Kumar", "signatory_place": "Hyderabad"}


def _in_admin(db, organization, email):
    from app.modules.auth.models import User, UserRole

    user = User(email=email, hashed_password="x", role=UserRole.ORG_ADMIN, organization_id=organization.id,
                first_name="Org", last_name="Admin", is_active=True, is_verified=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_india_sign_up_creates_the_compliance_record_so_forms_read_the_tan(db):
    from app.modules.auth.schemas import RegisterRequest
    from app.modules.auth.service import register_enterprise
    from app.modules.organizations.models import Organization
    from app.modules.payroll.models import CompanyComplianceDetails, ContributionRate, JurisdictionPack

    pack = JurisdictionPack(pack_id="IN-SIGNUP", jurisdiction_country="IN", pack_type="tax", version="1.0",
                            status="Active")
    db.add(pack)
    db.commit()
    db.add(ContributionRate(organization_id=None, jurisdiction_country="IN", jurisdiction_pack_id=pack.id,
                            component_key="pf", label="PF", employee_share="-", employer_share="-", total="-",
                            employee_rate_pct=Decimal("12.00")))
    db.commit()

    register_enterprise(db, RegisterRequest(
        organization="Signup India Co", name="Ada Admin", email="signup-in@example.com",
        password="a-strong-password-1", country="India", terms_accepted=True, tax_identifiers=dict(_IN_IDS)))

    org = db.query(Organization).filter(Organization.organization_name == "Signup India Co").one()
    company = db.query(CompanyComplianceDetails).filter(CompanyComplianceDetails.organization_id == org.id).one()
    assert company.tax_identifiers["tan"] == "BLRA12345B"
    assert company.tax_identifiers["signatory_name"] == "A. Kumar"
    assert company.configured_at is None          # onboarding step / jurisdiction lock unchanged
    assert service._india_employer_identity(db, org.id)["employer_tax_no"] == "BLRA12345B"


def test_india_forms_read_the_organisation_ids_when_no_compliance_record_exists(db, organization):
    from app.modules.payroll.models import CompanyComplianceDetails

    organization.country = "India"
    organization.tax_identifiers = dict(_IN_IDS)
    db.commit()
    identity = service._india_employer_identity(db, organization.id)
    assert identity["employer_tax_no"] == "BLRA12345B"
    # Read only: nothing was created.
    assert db.query(CompanyComplianceDetails).filter(
        CompanyComplianceDetails.organization_id == organization.id).first() is None


def test_edit_organization_tax_ids_are_checked_copied_and_main_id_cannot_be_cleared(db, organization):
    from app.modules.organizations.router import update_my_organization
    from app.modules.organizations.schemas import OrganizationUpdate
    from app.modules.payroll.schemas import CompanyDetailsUpdate

    organization.country = "India"
    organization.tax_identifiers = {"gstin": "36ABCDE1234F1Z5", "pan": "ABCDE1234F"}
    organization.tax_no = "36ABCDE1234F1Z5"
    db.commit()
    company = service.get_company_details(db, organization.id)
    company.tax_identifiers = {**(company.tax_identifiers or {}), "signatory_name": "Kept Signatory"}
    db.commit()
    admin = _in_admin(db, organization, "edit-org-in@example.com")

    # Adding the TAN: saved on the organisation AND in Company Compliance; other IDs kept.
    org = update_my_organization(OrganizationUpdate(tax_identifiers={"tan": "BLRA12345B"}), current_user=admin, db=db)
    assert org.tax_identifiers["tan"] == "BLRA12345B" and org.tax_identifiers["gstin"] == "36ABCDE1234F1Z5"
    assert org.tax_no == "36ABCDE1234F1Z5"
    db.refresh(company)
    assert company.tax_identifiers["tan"] == "BLRA12345B"
    assert company.tax_identifiers["signatory_name"] == "Kept Signatory"
    assert service._india_employer_identity(db, organization.id)["employer_tax_no"] == "BLRA12345B"

    # A bad format is refused and nothing changes.
    with pytest.raises(BadRequestException, match="TAN"):
        update_my_organization(OrganizationUpdate(tax_identifiers={"tan": "BAD"}), current_user=admin, db=db)
    db.refresh(organization)
    assert organization.tax_identifiers["tan"] == "BLRA12345B"

    # The main ID (GSTIN) can be changed but not cleared.
    with pytest.raises(BadRequestException, match="cannot be cleared"):
        update_my_organization(OrganizationUpdate(tax_identifiers={"gstin": ""}), current_user=admin, db=db)

    # Clearing an optional ID removes it from both places.
    org = update_my_organization(OrganizationUpdate(tax_identifiers={"tan": ""}), current_user=admin, db=db)
    assert "tan" not in org.tax_identifiers
    db.refresh(company)
    assert "tan" not in company.tax_identifiers and company.tax_identifiers["signatory_name"] == "Kept Signatory"

    # Unknown keys are ignored, other fields still save.
    org = update_my_organization(OrganizationUpdate(city="Hyderabad", tax_identifiers={"not_a_field": "x"}),
                                 current_user=admin, db=db)
    assert org.city == "Hyderabad" and "not_a_field" not in (org.tax_identifiers or {})

    # The other direction: a Company Compliance save updates "My Organization".
    service.update_company_details(db, organization.id, CompanyDetailsUpdate(
        jurisdictionCountry="IN", taxIdentifiers={"gstin": "36ABCDE1234F1Z5", "pan": "ABCDE1234F",
                                                  "tan": "HYDA12345B"}))
    db.refresh(organization)
    assert organization.tax_identifiers["tan"] == "HYDA12345B"


# ── Forms 122 / 124 / 123: import from a sheet (2026-12-21) ──────────────

def _import_rows(org_id):
    year = service.india_tax_year_for_date(date.today())
    declarations = [
        {"row_number": 2, "employee_code": "imp1", "prior_employer_salary": "3,00,000", "prior_employer_tds_deducted": "150000",
         "prev_employer_name": "ABC Technologies", "prev_employer_tan": "HYDA12345B"},
        {"row_number": 3, "employee_code": "IMP1", "prior_employer_salary": "1", "prior_employer_tds_deducted": "0"},
        {"row_number": 4, "employee_code": "NOPE", "prior_employer_salary": "1", "prior_employer_tds_deducted": "0"},
    ]
    claims = [
        {"row_number": 2, "employee_code": "IMP1", "tax_year": year, "claim_type": "80C", "claimed_amount": "100000",
         "evidence_reference": "RCPT-1"},
        {"row_number": 3, "employee_code": "IMP1", "claim_type": "Section 80C", "claimed_amount": "80000",
         "evidence_reference": "RCPT-2"},
        {"row_number": 4, "employee_code": "IMP1", "claim_type": "HRA", "claimed_amount": "180000",
         "evidence_reference": "RENT-1", "rent_per_month": "15000", "rent_months": "12"},
        {"row_number": 5, "employee_code": "IMP1", "claim_type": "PIZZA", "claimed_amount": "10", "evidence_reference": "X"},
        {"row_number": 6, "employee_code": "IMP1", "tax_year": "2001-02", "claim_type": "80D", "claimed_amount": "10",
         "evidence_reference": "X"},
        {"row_number": 7, "employee_code": "IMP1", "claim_type": "80C", "claimed_amount": "100000",
         "evidence_reference": "rcpt-1"},
        {"row_number": 8, "employee_code": "GB1", "claim_type": "80C", "claimed_amount": "10", "evidence_reference": "X"},
    ]
    benefits = [
        {"row_number": 2, "employee_code": "IMP1", "benefit_type": "Accommodation", "taxable_value": "24000",
         "valuation_date": f"{year[:4]}-04-01"},
        {"row_number": 3, "employee_code": "IMP1", "benefit_type": "CAR", "taxable_value": "abc"},
    ]
    return declarations, claims, benefits


def test_import_check_only_saves_nothing_and_reports_each_row(db, organization):
    from app.modules.payroll.models import EmployeeBenefitValuation, SalaryTdsClaim, SalaryTdsDeclaration

    emp = _make_in_employee(db, organization.id, code="IMP1")
    emp.tax_regime = "new"
    gb = PayrollEmployee(organization_id=organization.id, employee_code="GB1", name="UK Person", country_code="GB")
    db.add(gb)
    db.commit()
    declarations, claims, benefits = _import_rows(organization.id)

    result = service.import_india_statutory_records(db, organization.id, declarations, claims, benefits, dry_run=True)

    assert result["dryRun"] is True
    for model in (SalaryTdsDeclaration, SalaryTdsClaim, EmployeeBenefitValuation):
        assert db.query(model).count() == 0
    # Form 122: Employee ID matched ignoring case; 50% previous TDS is warned; a second row for him and an unknown ID refused.
    accepted = result["declarations"]["accepted"]
    assert [a["row"] for a in accepted] == [2] and accepted[0]["id"] is None
    assert any("more than 30%" in w for w in accepted[0]["warnings"])
    refused = {r["row"]: r["reason"] for r in result["declarations"]["refused"]}
    assert "more than one Form 122 row" in refused[3] and "No employee with Employee ID 'NOPE'" in refused[4]
    # Form 124: short and long type names; 80C over ₹1,50,000 warned; new regime noted; bad rows each named.
    accepted = {a["row"]: a["warnings"] for a in result["claims"]["accepted"]}
    assert sorted(accepted) == [2, 3]
    assert any("above the ₹1,50,000 limit" in w for w in accepted[3])
    assert any("new regime" in w for w in accepted[2])
    refused = {r["row"]: r["reason"] for r in result["claims"]["refused"]}
    assert "landlord's PAN" in refused[4]
    assert "not a claim type" in refused[5]
    assert "only the current tax year" in refused[6]
    assert "appears twice" in refused[7]
    assert "not an India employee" in refused[8]
    # Form 123: a value that is not a number refuses that row only.
    assert [a["row"] for a in result["benefits"]["accepted"]] == [2]
    assert "is not a number" in result["benefits"]["refused"][0]["reason"]


def test_import_saves_draft_refuses_a_repeat_and_save_and_approve_feeds_tds(db, organization):
    emp = _make_in_employee(db, organization.id, code="IMP1")
    emp.tax_regime = "old"
    db.commit()
    approver = _make_approver(db, "approver_import@test.example.com")
    year = service.india_tax_year_for_date(date.today())
    declarations = [{"row_number": 2, "employee_code": "IMP1", "prior_employer_salary": "300000",
                     "prior_employer_tds_deducted": "5000"}]
    claims = [{"row_number": 2, "employee_code": "IMP1", "claim_type": "80C", "claimed_amount": "50000",
               "evidence_reference": "RCPT-1"}]
    benefits = [{"row_number": 2, "employee_code": "IMP1", "benefit_type": "CAR", "taxable_value": "12000"}]

    saved = service.import_india_statutory_records(db, organization.id, declarations, claims, benefits,
                                                   dry_run=False, actor_id=approver.id)
    ids = {k: [a["id"] for a in saved[k]["accepted"]] for k in ("declarations", "claims", "benefits")}
    assert all(len(v) == 1 and v[0] for v in ids.values())
    # Draft records change nothing until approved.
    assert service.get_india_salary_tds_inputs(db, organization.id, emp.id, year)["claims_total"] == Decimal("0")

    # The same file again: every row is "Already recorded", nothing doubled.
    again = service.import_india_statutory_records(db, organization.id, declarations, claims, benefits, dry_run=False)
    for k in ("declarations", "claims", "benefits"):
        assert not again[k]["accepted"] and "Already recorded" in again[k]["refused"][0]["reason"]

    done = service.approve_india_statutory_records(db, organization.id, approver.id, declaration_ids=ids["declarations"],
                                                   claim_ids=ids["claims"], benefit_ids=ids["benefits"])
    assert len(done["approved"]) == 3 and not done["refused"]
    inputs = service.get_india_salary_tds_inputs(db, organization.id, emp.id, year)
    assert inputs["claims_total"] == Decimal("50000")
    assert inputs["tds_already_deducted"] == Decimal("5000")
    assert inputs["perquisites_total"] == Decimal("12000")
    # Approving again is refused per record (already Approved / Issued), never as a whole.
    twice = service.approve_india_statutory_records(db, organization.id, approver.id, claim_ids=ids["claims"] + [999999])
    assert not twice["approved"] and len(twice["refused"]) == 2


def test_import_routes_are_wired(db, organization):
    from app.modules.payroll import router as payroll_router_module
    from app.modules.payroll.schemas import IndiaStatutoryApproveRequest, IndiaStatutoryImportRequest

    _make_in_employee(db, organization.id, code="IMP1")
    admin = _in_admin(db, organization, "import-routes-in@example.com")
    body = IndiaStatutoryImportRequest(claims=[{"row_number": 2, "employee_code": "IMP1", "claim_type": "80D",
                                                "claimed_amount": "25000", "evidence_reference": "POL-1"}])
    checked = payroll_router_module.import_india_statutory_records(body, dry_run=True, db=db, current_user=admin)
    assert checked["dryRun"] and checked["claims"]["accepted"][0]["id"] is None
    saved = payroll_router_module.import_india_statutory_records(body, dry_run=False, db=db, current_user=admin)
    claim_id = saved["claims"]["accepted"][0]["id"]
    done = payroll_router_module.approve_india_statutory_records(
        IndiaStatutoryApproveRequest(claim_ids=[claim_id]), db=db, current_user=admin)
    assert done["approved"] == [{"kind": "claim", "id": claim_id}]


# ── Overview for the import template and the Reports status line (2026-12-22) ──

def test_overview_lists_india_employees_facts_and_records(db, organization):
    import json

    from app.core import synthetic

    pan = synthetic.pan(41)
    approver = _make_approver(db, "approver_overview@test.example.com")
    emp = _make_in_employee(db, organization.id, code="OV1")
    emp.tax_regime, emp.pan, emp.date_of_joining = "old", pan, date(2026, 7, 1)
    db.add(PayrollEmployee(organization_id=organization.id, employee_code="GB9", name="UK Person", country_code="GB"))
    db.commit()
    year = "2026-27"
    old = service.create_salary_tds_declaration(db, organization.id, emp.id, year, prior_employer_salary=Decimal("100"))
    service.submit_salary_tds_declaration(db, organization.id, old.id)
    service.approve_salary_tds_declaration(db, organization.id, old.id, approver.id)
    new = service.create_salary_tds_declaration(db, organization.id, emp.id, year, prior_employer_salary=Decimal("368800"),
                                                details={"prev_employer_name": "ABC Technologies"})
    service.submit_salary_tds_declaration(db, organization.id, new.id)
    service.approve_salary_tds_declaration(db, organization.id, new.id, approver.id)      # supersedes `old`
    claim = service.create_salary_tds_claim(db, organization.id, emp.id, year, "SECTION_80C", Decimal("150000"),
                                            evidence_reference="RCPT-1")
    service.submit_salary_tds_claim(db, organization.id, claim.id)
    service.approve_salary_tds_claim(db, organization.id, claim.id, approver.id, approved_amount=Decimal("120000"))
    service.create_salary_tds_claim(db, organization.id, emp.id, year, "SECTION_80D", Decimal("25000"), evidence_reference="P1")
    service.create_employee_benefit_valuation(db, organization.id, emp.id, year, "CAR", Decimal("48000"), india=True)

    out = service.india_statutory_records_overview(db, organization.id, year)

    assert [e["employeeCode"] for e in out["employees"]] == ["OV1"]
    row = out["employees"][0]
    assert (row["taxRegime"], row["panOnFile"], row["dateOfJoining"]) == ("old", True, "2026-07-01")
    assert row["counts"]["declarations"]["Approved"] == 1 and "Superseded" not in row["counts"]["declarations"]
    assert row["counts"]["claims"]["Approved"] == 1 and row["counts"]["claims"]["Draft"] == 1
    assert row["counts"]["benefits"]["Draft"] == 1
    by_form = {(r["form"], r["type"]): r for r in out["records"]}
    assert len(out["records"]) == 4
    assert by_form[("122", "PREVIOUS_EMPLOYER")]["amount"] == "368800.00"
    assert by_form[("122", "PREVIOUS_EMPLOYER")]["reference"] == "ABC Technologies"
    assert by_form[("124", "SECTION_80C")]["amount"] == "120000.00"            # the approved amount
    assert by_form[("124", "SECTION_80D")]["status"] == "Draft"
    # The PAN itself never leaves the server.
    assert pan not in json.dumps(out) and pan[-5:] not in json.dumps(out)


def test_overview_refuses_a_bad_tax_year_and_route_is_wired(db, organization):
    from app.modules.payroll import router as payroll_router_module

    _make_in_employee(db, organization.id, code="OV2")
    admin = _in_admin(db, organization, "overview-route-in@example.com")
    with pytest.raises(BadRequestException):
        service.india_statutory_records_overview(db, organization.id, "2026")
    out = payroll_router_module.india_statutory_records_overview(taxYear="2026-27", db=db, current_user=admin)
    assert out["employees"][0]["employeeCode"] == "OV2" and out["employees"][0]["panOnFile"] is False
    assert out["employees"][0]["taxRegime"] == "new" and out["records"] == []
