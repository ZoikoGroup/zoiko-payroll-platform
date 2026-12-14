"""Employee import template completeness: a Germany employee imported with ONLY the template's columns has nothing left missing for payroll
(health-insurance status + children are template columns now); a Japan employee imported with the template's facts is reported as
"waiting for a second approver", not as missing data. Lazy app.* imports."""
from datetime import date

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))


def _import(db, organization, country, fields):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import BulkEmployeeRequest

    db.connection().connection.dbapi_connection.create_function("pg_advisory_xact_lock", 1, lambda k: 1)
    row = {"name": "Template Worker", "email": f"tw-{country}@example.com", "countryCode": country, "ctc": "600000",
           "dateOfJoining": "2025-01-06", "designation": "Analyst", "complianceFields": fields}
    res = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[row]), organization.id)
    assert res["created"] == 1 and not res["failed"], res["failed"]
    return res["employees"][0]


def _findings(db, organization, country, emp):
    from app.modules.payroll import readiness

    out = readiness.payroll_readiness(db, organization.id, country, PERIOD, pay_date=PERIOD[1])
    return [f for f in out["employees"] if f.get("employeeId") == emp.id]


def test_germany_template_columns_leave_nothing_missing(db, organization):
    """The employee is stored directly (bank fields are not what readiness reads); the declared profile facts go through the same
    apply step the import and the form use."""
    from decimal import Decimal

    from app.modules.payroll import declared_profiles
    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=organization.id, employee_code="DE-T1", name="Template Worker", country_code="DE", ctc=Decimal("600000"),
                          status="Active", date_of_joining=date(2025, 1, 6),
                          compliance_fields={"steuer_id": "12345678901", "rv_nummer": "12345678A123", "steuerklasse": "I", "krankenkasse": "AOK",
                                             "health_insurance_status": "PUBLIC", "children_count": "0",
                                             "health_fund_code": "AOK-TEST", "iban": "DE00000000000000000000"})
    db.add(emp)
    db.commit()
    declared_profiles.apply_declared_profiles(db, emp, None)
    _publish_fund(db, "AOK-TEST")
    assert _findings(db, organization, "DE", emp) == []


def test_japan_template_facts_show_waiting_for_approval_not_missing_data(db, organization):
    emp = _import(db, organization, "JP", {"jp_residency_status": "RESIDENT", "jp_declaration_class": "PRIMARY", "jp_dependants_count": "0",
                                           "jp_health_eligible": "YES", "jp_pension_eligible": "YES"})
    profile, enrolment = _findings(db, organization, "JP", emp)           # the tax profile and the social-insurance enrolment both wait
    for finding in (profile, enrolment):
        assert "waits for approval" in finding["reason"] and "Org Admin can approve it" in finding["reason"]
    assert "tax profile" in profile["reason"] and "enrolment" in enrolment["reason"]


def test_japan_without_any_facts_is_still_plainly_missing(db, organization):
    emp = _import(db, organization, "JP", {})
    profile, enrolment = _findings(db, organization, "JP", emp)
    assert "no Japan worker tax profile is in force" in profile["reason"]
    assert "no Japan social-insurance enrolment is in force" in enrolment["reason"]


def _jp_profile_effective(db, organization, emp, effective_from, status="ACTIVE"):
    from app.modules.payroll.models import PayrollJpWorkerTaxProfile as P

    db.add(P(organization_id=organization.id, employee_id=emp.id, effective_from=effective_from, status=status, declaration_class="PRIMARY",
             residency_status="RESIDENT", dependants_count=0))
    db.commit()


def test_japan_profile_effective_after_the_pay_date_says_so_instead_of_missing(db, organization):
    emp = _import(db, organization, "JP", {})
    _jp_profile_effective(db, organization, emp, date(2026, 12, 10))
    profile, _enrolment = _findings(db, organization, "JP", emp)
    assert "starts on 2026-12-10, after the pay date 2026-11-30" in profile["reason"]


def test_japan_profile_in_force_on_the_pay_date_leaves_nothing_missing(db, organization):
    emp = _import(db, organization, "JP", {})
    _jp_profile_effective(db, organization, emp, date(2026, 11, 1))
    from app.modules.payroll.models import PayrollJpSocialInsuranceEnrollment as E

    db.add(E(organization_id=organization.id, employee_id=emp.id, effective_from=date(2026, 11, 1), status="ACTIVE", health_eligible=True,
             pension_eligible=True, smr_health_grade=20, smr_pension_grade=20))
    db.commit()
    assert _findings(db, organization, "JP", emp) == []


def test_hong_kong_template_columns_leave_nothing_missing(db, organization):
    emp = _import(db, organization, "HK", {"hkid": "A123456(3)", "mpf_member_account": "MB-1", "date_of_birth": "1990-03-03",
                                           "hk_employment_relationship": "EMPLOYEE", "hk_pay_basis": "MONTHLY", "hk_mpf_exemption_code": "NONE",
                                           "hk_contractual_weekly_hours": "44"})
    assert emp.date_of_birth is not None
    assert _findings(db, organization, "HK", emp) == []


def test_south_africa_template_columns_leave_nothing_missing(db, organization):
    emp = _import(db, organization, "ZA", {"national_id": "8001015009087", "tax_number": "1234567890", "date_of_birth": "1980-01-01",
                                           "za_tax_residency": "RESIDENT", "za_employment_type": "STANDARD", "za_is_director": "NO",
                                           "za_medical_scheme_member": "NO", "za_medical_dependants": "0"})
    assert emp.date_of_birth is not None
    assert _findings(db, organization, "ZA", emp) == []


def test_a_date_of_birth_already_on_file_is_not_overwritten_by_the_template(db, organization):
    from datetime import date as d
    from app.modules.payroll import declared_profiles

    emp = _import(db, organization, "ZA", {"national_id": "8001015009087", "tax_number": "1234567890"})
    emp.date_of_birth = d(1975, 5, 5)
    emp.compliance_fields = {**emp.compliance_fields, "date_of_birth": "1999-09-09"}
    db.commit()
    declared_profiles.apply_declared_profiles(db, emp, None)
    assert emp.date_of_birth == d(1975, 5, 5)


def _publish_fund(db, code):
    from decimal import Decimal

    from app.modules.payroll.models import GermanyHealthFund

    db.add(GermanyHealthFund(health_fund_id=code, fund_name=f"Fund {code}", supplementary_rate_pct=Decimal("2.5"),
                             effective_from=date(2026, 1, 1), status="PUBLISHED"))
    db.commit()


def _de_employee(db, organization, health_fund_code=None):
    from decimal import Decimal

    from app.modules.payroll import declared_profiles
    from app.modules.payroll.models import EmployeeStatutoryProfile, PayrollEmployee

    emp = PayrollEmployee(organization_id=organization.id, employee_code="DE-HF", name="Fund Worker", country_code="DE", ctc=Decimal("600000"),
                          status="Active", date_of_joining=date(2025, 1, 6),
                          compliance_fields={"steuer_id": "12345678901", "rv_nummer": "12345678A123", "steuerklasse": "I", "krankenkasse": "AOK",
                                             "health_insurance_status": "PUBLIC", "children_count": "0", "iban": "DE00000000000000000000"})
    db.add(emp)
    db.commit()
    declared_profiles.apply_declared_profiles(db, emp, None)
    if health_fund_code:
        prof = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp.id).one()
        prof.de_health_fund_code = health_fund_code
        db.commit()
    return emp


def test_germany_public_employee_without_a_health_fund_is_reported(db, organization):
    emp = _de_employee(db, organization)
    keys = {f["key"] for f in _findings(db, organization, "DE", emp)}
    assert "de.employee.health_fund_code" in keys


def test_germany_health_fund_code_without_a_published_rate_is_reported_then_clears(db, organization):
    emp = _de_employee(db, organization, "AOK-TEST")
    (finding,) = [f for f in _findings(db, organization, "DE", emp) if f["key"] == "de.employee.health_fund_code"]
    assert "no PUBLISHED supplementary-rate record" in finding["reason"]
    _publish_fund(db, "AOK-TEST")
    assert not [f for f in _findings(db, organization, "DE", emp) if f["key"] == "de.employee.health_fund_code"]


def test_france_template_facts_leave_no_employee_level_facts_missing(db, organization):
    """An FR employee imported with the template's fact columns is never reported for missing cadre / contract facts."""
    emp = _import(db, organization, "FR", {"nir": "123456789012345", "cadre": "YES", "short_contract": "NO", "apprentice": "NO"})
    assert not [f for f in _findings(db, organization, "FR", emp) if "facts missing" in f.get("reason", "")]


def test_france_without_facts_names_the_missing_facts(db, organization):
    emp = _import(db, organization, "FR", {"nir": "123456789012345"})
    reasons = " ".join(f.get("reason", "") for f in _findings(db, organization, "FR", emp))
    assert "France employee facts not recorded" in reasons and "cadre" in reasons


def _ae_keys(db, organization, emp):
    from app.modules.payroll import readiness

    out = readiness.payroll_readiness(db, organization.id, "AE", PERIOD, pay_date=PERIOD[1])
    return [f for f in out["employees"] if f.get("employeeId") == emp.id and f["key"] == "ae.employee.end_of_service"]


def test_uae_expatriate_with_the_templates_eos_columns_has_no_end_of_service_finding(db, organization):
    emp = _import(db, organization, "AE", {"nationality_category": "EXPATRIATE", "eos_regime": "TRADITIONAL", "work_pattern": "FULL_TIME"})
    assert _ae_keys(db, organization, emp) == []


def test_uae_import_refuses_an_expatriate_without_eos_and_names_the_column(db, organization):
    """UAE item 8: an expatriate row with no end-of-service regime is not imported silently incomplete; the import result says which
    column to fill (eos_regime is a template column), so the "flagged but cannot be filled in" state never arises from an import."""
    from app.modules.payroll import service
    from app.modules.payroll.schemas import BulkEmployeeRequest

    db.connection().connection.dbapi_connection.create_function("pg_advisory_xact_lock", 1, lambda k: 1)
    row = {"name": "Template Worker", "email": "tw-ae2@example.com", "countryCode": "AE", "ctc": "600000", "dateOfJoining": "2025-01-06",
           "designation": "Analyst", "complianceFields": {"nationality_category": "EXPATRIATE", "work_pattern": "FULL_TIME"}}
    res = service.bulk_create_employees(db, BulkEmployeeRequest(employees=[row]), organization.id)
    assert res["created"] == 0 and "eos_regime" in res["failed"][0]["reason"]


def test_uae_expatriate_without_eos_on_the_record_is_flagged_and_fixable_on_the_employee_form(db, organization):
    """An employee that exists without the regime (created before the rule, or by another path) is flagged, and the finding's fix is the
    employee form field that exists (countryFieldSpecs AE eos_regime)."""
    from decimal import Decimal

    from app.modules.payroll.models import PayrollEmployee

    emp = PayrollEmployee(organization_id=organization.id, employee_code="AE-T1", name="Old Record", country_code="AE", ctc=Decimal("600000"),
                          status="Active", date_of_joining=date(2025, 1, 6),
                          compliance_fields={"nationality_category": "EXPATRIATE", "work_pattern": "FULL_TIME"})
    db.add(emp)
    db.commit()
    (finding,) = _ae_keys(db, organization, emp)
    assert "eos_regime" in finding["reason"]
    assert finding["fix"]["kind"] == "employee_form" and finding["fix"]["available"] is True
