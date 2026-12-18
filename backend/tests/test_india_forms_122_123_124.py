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
                                     "totalGrossSalary": 178000.0}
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
