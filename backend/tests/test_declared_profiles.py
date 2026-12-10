"""Part C: NZ / JP / MX facts declared on the employee form / import become DRAFT profile versions through the countries' own
services (a different user still approves); the template/validator fields come from the engines' content modules.
Lazy app.* imports (tests/conftest.py explains why)."""
from datetime import date
from decimal import Decimal

import pytest


def _emp(db, org_id, country, facts, **kw):
    from app.modules.payroll.models import PayrollEmployee

    kw.setdefault("date_of_joining", date(2026, 3, 1))
    kw.setdefault("employee_code", f"D-{country}")
    e = PayrollEmployee(organization_id=org_id, name=f"Emp {country}", country_code=country,
                        status="Active", ctc=Decimal("60000"), compliance_fields=facts, **kw)
    db.add(e)
    db.flush()
    return e


def test_every_declared_field_has_a_validator_spec_and_choices_come_from_the_engine():
    from app.modules.payroll import declared_profiles as d
    from app.modules.payroll.employee_validation import JPEmployeeValidation, MXEmployeeValidation, NZEmployeeValidation
    from app.modules.payroll.engine.countries import new_zealand_content as nz

    for country, strat in (("NZ", NZEmployeeValidation), ("JP", JPEmployeeValidation), ("MX", MXEmployeeValidation)):
        keys = {x.key for x in d.declared_fields(country)}
        assert keys and keys <= set(strat.FIELD_SPECS), country
    codes = next(x for x in d.declared_fields("NZ") if x.key == "nz_tax_code").choices
    assert set(codes) == set(nz.SUPPORTED_TAX_CODES)                                     # never a hand-kept list
    states = next(x for x in d.declared_fields("NZ") if x.key == "nz_ird_number_state").choices
    assert "VALID" not in states                                                          # IRD number is vault-only


def test_nz_declared_facts_create_active_profiles_and_set_pay_frequency(db, organization):
    from app.modules.payroll import declared_profiles as d
    from app.modules.payroll.models import PayrollNzEmployeeTaxProfile as T, PayrollNzKiwiSaverElection as K

    e = _emp(db, organization.id, "NZ", {"nz_tax_code": "M", "nz_tax_code_source": "IR330_DECLARATION",
                                        "nz_ird_number_state": "MISSING", "nz_pay_frequency": "FORTNIGHTLY",
                                        "nz_kiwisaver_state": "NOT_MEMBER"})
    done = d.apply_declared_profiles(db, e, actor_id=None)
    # Owner decision 2026-12-09 (like Sweden): in force at once, no second person.
    assert "tax profile" in done and "KiwiSaver election" in done and "pay frequency" in done
    assert e.pay_frequency == "Fortnightly"
    t = db.query(T).filter(T.employee_id == e.id).one()
    assert t.status == "ACTIVE" and t.tax_code == "M" and t.effective_from == date(2026, 3, 1)
    assert db.query(K).filter(K.employee_id == e.id).one().status == "ACTIVE"
    assert d.apply_declared_profiles(db, e, actor_id=None) == []                          # idempotent: never replaces


def test_nz_declared_profile_needs_its_companions_and_a_joining_date(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import declared_profiles as d

    e = _emp(db, organization.id, "NZ", {"nz_tax_code": "M"})
    with pytest.raises(BadRequestException, match="nz_tax_code_source"):
        d.apply_declared_profiles(db, e, None)
    e2 = _emp(db, organization.id, "NZ", {"nz_tax_code": "M", "nz_tax_code_source": "IR330_DECLARATION", "nz_ird_number_state": "MISSING"},
              date_of_joining=None, employee_code="D-NZ2")
    with pytest.raises(BadRequestException, match="Date of joining"):
        d.apply_declared_profiles(db, e2, None)


def test_jp_declared_facts_create_draft_profiles(db, organization):
    from app.modules.payroll import declared_profiles as d
    from app.modules.payroll.models import PayrollJpSocialInsuranceEnrollment as E, PayrollJpWorkerTaxProfile as P

    e = _emp(db, organization.id, "JP", {"jp_declaration_class": "PRIMARY", "jp_residency_status": "RESIDENT", "jp_dependants_count": "2",
                                        "jp_health_eligible": "YES", "jp_pension_eligible": "YES", "jp_care_state": "NOT_COVERED"})
    done = d.apply_declared_profiles(db, e, None)
    assert "worker tax profile (draft)" in done and "social insurance enrolment (draft)" in done
    p = db.query(P).filter(P.employee_id == e.id).one()
    assert p.status == "DRAFT" and p.declaration_class == "PRIMARY" and p.dependants_count == 2
    en = db.query(E).filter(E.employee_id == e.id).one()
    assert en.status == "DRAFT" and en.health_eligible is True and en.care_state == "NOT_COVERED"


def test_a_country_without_declared_fields_is_untouched(db, organization):
    from app.modules.payroll import declared_profiles as d

    e = _emp(db, organization.id, "FR", {})
    assert d.apply_declared_profiles(db, e, None) == []


def test_import_row_with_a_bad_declared_value_fails_with_the_field_named():
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.employee_validation import NZEmployeeValidation as V

    with pytest.raises(BadRequestException, match="nz_tax_code"):
        V.validate({"nz_tax_code": "ZZZ"})
    with pytest.raises(BadRequestException, match="KiwiSaver employee rate"):
        V.validate({"nz_kiwisaver_employee_rate": "lots"})


def test_frontend_generated_specs_are_current():
    """The form/import specs for the declared fields are generated from declared_profiles (single source): fails when stale."""
    import pathlib

    from app.modules.payroll.declared_profiles import render_frontend_specs

    path = pathlib.Path(__file__).resolve().parents[2] / "frontend/src/modules/payroll/Payroll_Employees/registryFields.generated.js"
    assert path.read_text(encoding="utf-8").replace("\r\n", "\n") == render_frontend_specs(), \
        "stale: run python backend/scripts/export_declared_fields_js.py"
