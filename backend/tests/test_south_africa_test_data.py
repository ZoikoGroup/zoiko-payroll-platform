"""ZA test-organization filler: default TEST profile per active ZA employee without one. Refuses a non-test org, skips existing profiles, takes the
date of birth from a valid SA ID (YYMMDD) only where empty, else 1990-01-01, is audited. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from types import SimpleNamespace

VALID_ID = "8001015009087"          # 1980-01-01, Luhn-valid (also used by the ZA validation tests)


def _emp(db, org, code, **kw):
    from app.modules.payroll.models import PayrollEmployee

    fields = dict(organization_id=org.id, employee_code=code, name=f"Tester {code}", country_code="ZA", status="Active",
                  date_of_joining=date(2024, 4, 1), compliance_fields={})
    fields.update(kw)
    e = PayrollEmployee(**fields)
    db.add(e)
    db.commit()
    return e


def _call(fn, db, org):
    extra = {"confirm_org_name": org.organization_name} if fn.__name__.endswith("_create") else {}
    return fn(organization_id=org.id, current_user=SimpleNamespace(id=7, role="org_admin"), db=db, **extra)


def _flag(db, org):
    org.is_test_org = True
    db.commit()


def test_dob_from_a_valid_id_and_century_rule():
    from app.modules.payroll import south_africa_test_data as td

    assert td.za_td_dob_from_id(VALID_ID, today=date(2026, 12, 8)) == date(1980, 1, 1)
    assert td.za_td_dob_from_id("8001015009086") is None                       # fails the Luhn check
    assert td.za_td_dob_from_id("12345") is None and td.za_td_dob_from_id(None) is None


def test_a_non_test_organization_is_refused_and_nothing_is_written(db, organization):
    import pytest
    from app.core.exceptions import ForbiddenException
    from app.modules.payroll import tenant_statutory_router as r
    from app.modules.payroll.models import EmployeeStatutoryProfile

    _emp(db, organization, "ZA1")
    for fn in (r.za_test_data_plan, r.za_test_data_create):
        with pytest.raises(ForbiddenException, match="NOT marked as a test organization"):
            _call(fn, db, organization)
    assert db.query(EmployeeStatutoryProfile).count() == 0


def test_the_filler_records_the_specified_profile_dob_rules_and_skips_existing(db, organization):
    from app.modules.payroll import south_africa_test_data as td, tenant_statutory_router as r
    from app.modules.payroll.models import EmployeeStatutoryProfile as P
    from app.modules.payroll.south_africa_service import ZA_PROFILE_COLUMNS
    from tests.test_south_africa_service import _profile

    _flag(db, organization)
    with_id = _emp(db, organization, "ZA1", compliance_fields={"national_id": VALID_ID})
    no_id = _emp(db, organization, "ZA2", date_of_joining=date(2026, 7, 15))
    has_dob = _emp(db, organization, "ZA3", date_of_birth=date(1975, 5, 5), compliance_fields={"national_id": VALID_ID})
    has_profile = _emp(db, organization, "ZA4")
    _emp(db, organization, "HK1", country_code="HK")
    _profile(db, organization, has_profile)
    db.commit()

    plan = _call(r.za_test_data_plan, db, organization)
    assert sorted(i["employeeCode"] for i in plan["create"]) == ["ZA1", "ZA2", "ZA3"] and [i["employeeCode"] for i in plan["skip"]] == ["ZA4"]
    by = {i["employeeCode"]: i for i in plan["create"]}
    assert by["ZA1"]["dateOfBirth"] == "1980-01-01" and by["ZA1"]["dateOfBirthSource"] == "SA ID number"
    assert by["ZA2"]["dateOfBirth"] == "1990-01-01" and by["ZA3"]["setsDateOfBirth"] is False

    out = _call(r.za_test_data_create, db, organization)
    assert out["created"] == 3
    row = db.query(P).filter(P.employee_id == no_id.id, P.country_code == "ZA").one()
    assert (row.za_employment_type, row.za_tax_residency) == ("STANDARD", "RESIDENT")
    assert row.za_is_director is False and row.za_medical_scheme_member is False and row.za_travel_business_use_80 is False
    assert row.za_uif_excluded is False and row.za_eti_eligible is False and row.za_sez_employee is False and row.za_evidence_ref == "TEST"
    assert row.effective_from == date(2026, 7, 15)                                          # joining date, when later
    first = db.query(P).filter(P.employee_id == with_id.id, P.country_code == "ZA").one()
    assert first.effective_from == date(2026, 3, 1)                                          # 2024 joiner: the 1 March default
    for e in (with_id, no_id, has_dob):
        db.refresh(e)
    assert with_id.date_of_birth == date(1980, 1, 1) and no_id.date_of_birth == td.FALLBACK_DATE_OF_BIRTH
    assert has_dob.date_of_birth == date(1975, 5, 5)                                         # never overwritten
    assert db.query(P).filter(P.employee_id == has_profile.id, P.country_code == "ZA").count() == 1
    assert _call(r.za_test_data_create, db, organization)["created"] == 0                    # idempotent


def test_the_fill_is_audited_and_clears_the_readiness_profile_row(db, organization):
    from app.modules.payroll import readiness, tenant_statutory_router as r
    from app.modules.payroll.models import TaxConfigurationAudit

    _flag(db, organization)
    e = _emp(db, organization, "ZA1")
    args = (db, organization.id, "ZA", (date(2026, 11, 1), date(2026, 11, 30)))
    assert any(f["key"] == "za.employee.statutory_profile" for f in readiness.payroll_readiness(*args)["employees"])
    _call(r.za_test_data_create, db, organization)
    assert not any(f["key"] == "za.employee.statutory_profile" and f["employeeId"] == e.id for f in readiness.payroll_readiness(*args)["employees"])
    rows = db.query(TaxConfigurationAudit).filter(TaxConfigurationAudit.entity_type == "za_test_profiles", TaxConfigurationAudit.action == "test_data_fill").all()
    assert len(rows) == 1 and "TEST DATA" in (rows[0].reason or "")
