"""Hong Kong test-organization filler: a default TEST statutory profile for every active HK employee without one. Refuses a non-test org,
skips employees that already have a profile, fills a date of birth only where empty, is audited. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from types import SimpleNamespace

ADMIN = 7


def _emp(db, org, code, **kw):
    from app.modules.payroll.models import PayrollEmployee

    fields = dict(organization_id=org.id, employee_code=code, name=f"Tester {code}", country_code="HK", status="Active",
                  date_of_joining=date(2024, 4, 1), date_of_birth=date(1985, 5, 5), compliance_fields={})
    fields.update(kw)
    e = PayrollEmployee(**fields)
    db.add(e)
    db.commit()
    return e


def _user(org):
    return SimpleNamespace(id=ADMIN, role="org_admin", organization_id=org.id)


def _flag(db, org):
    org.is_test_org = True
    db.commit()


def test_a_non_test_organization_is_refused_and_nothing_is_written(db, organization):
    import pytest
    from app.core.exceptions import ForbiddenException
    from app.modules.payroll import router
    from app.modules.payroll.models import EmployeeStatutoryProfile

    _emp(db, organization, "HK1")
    for call in (lambda: router.hk_test_data_plan(db=db, current_user=_user(organization)),
                 lambda: router.hk_test_data_create(confirm_org_name=organization.organization_name, db=db, current_user=_user(organization))):
        with pytest.raises(ForbiddenException, match="NOT marked as a test organization"):
            call()
    assert db.query(EmployeeStatutoryProfile).count() == 0


def test_the_filler_records_the_specified_default_profile_and_skips_existing(db, organization):
    from app.modules.payroll import hong_kong_service as hk, hong_kong_test_data as td, router
    from app.modules.payroll.models import EmployeeStatutoryProfile

    _flag(db, organization)
    fresh = _emp(db, organization, "HK1", date_of_joining=date(2024, 4, 1), date_of_birth=None)
    late = _emp(db, organization, "HK2", date_of_joining=date(2026, 3, 16))
    has = _emp(db, organization, "HK3")
    other_country = _emp(db, organization, "FR1", country_code="FR")
    from tests.test_hong_kong_e2e import _profile

    _profile(db, has, organization.id, "2026-01-01", hkgPayBasis="DAILY")
    before = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == has.id).count()

    plan = router.hk_test_data_plan(db=db, current_user=_user(organization))
    assert sorted(i["employeeCode"] for i in plan["create"]) == ["HK1", "HK2"] and [i["employeeCode"] for i in plan["skip"]] == ["HK3"]

    out = router.hk_test_data_create(confirm_org_name=organization.organization_name, db=db, current_user=_user(organization))
    assert out["created"] == 2
    p1 = hk.worker_facts(db, fresh, date(2026, 6, 30))
    assert p1["employmentRelationship"] == "EMPLOYEE" and p1["payBasis"] == "MONTHLY" and p1["contractualWeeklyHours"] in ("40", "40.00")
    assert p1["contractualOvertimeHourlyRate"] in ("0", "0.00") and p1["identityDocumentType"] == "HKID" and p1["residencyStatus"] == "RESIDENT"
    assert p1["mpfExemptionCode"] == "NONE" and p1["mpfSchemeRef"] == td.TEST_MPF_SCHEME and p1["likelyChargeable"] == "True" or p1["likelyChargeable"] is True
    assert p1["profileEffectiveFrom"] == "2026-01-01"                                      # joining date 2024 is earlier than 2026-01-01
    assert hk.worker_facts(db, late, date(2026, 6, 30))["profileEffectiveFrom"] == "2026-03-16"   # the joining date, when later
    db.refresh(fresh)
    assert fresh.date_of_birth == td.TEST_DATE_OF_BIRTH                                    # synthetic DOB where it was empty
    assert db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == has.id).count() == before   # untouched
    assert db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == other_country.id).count() == 0
    prof = db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == fresh.id).first()
    assert "TEST" in (prof.reason or "")

    again = router.hk_test_data_create(confirm_org_name=organization.organization_name, db=db, current_user=_user(organization))
    assert again["created"] == 0                                                           # idempotent


def test_an_existing_date_of_birth_is_never_overwritten_and_the_fill_is_audited(db, organization):
    from app.modules.payroll import router
    from app.modules.payroll.models import TaxConfigurationAudit

    _flag(db, organization)
    e = _emp(db, organization, "HK1", date_of_birth=date(1979, 9, 9))
    router.hk_test_data_create(confirm_org_name=organization.organization_name, db=db, current_user=_user(organization))
    db.refresh(e)
    assert e.date_of_birth == date(1979, 9, 9)
    rows = db.query(TaxConfigurationAudit).filter(TaxConfigurationAudit.entity_type == "hk_test_profiles", TaxConfigurationAudit.action == "test_data_fill").all()
    assert len(rows) == 1 and "TEST DATA" in (rows[0].reason or "")


def test_a_filled_employee_is_no_longer_missing_a_profile_in_readiness(db, organization):
    from app.modules.payroll import readiness, router

    _flag(db, organization)
    e = _emp(db, organization, "HK1")
    args = (db, organization.id, "HK", (date(2026, 4, 1), date(2026, 4, 30)))
    assert any(f["key"] == "hk.employee.statutory_profile" for f in readiness.payroll_readiness(*args)["employees"])
    router.hk_test_data_create(confirm_org_name=organization.organization_name, db=db, current_user=_user(organization))
    assert not any(f["key"] == "hk.employee.statutory_profile" and f["employeeId"] == e.id for f in readiness.payroll_readiness(*args)["employees"])
