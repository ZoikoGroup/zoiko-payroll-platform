"""Germany: the readiness cards match what the engine blocks on once the profile exists (health insurance status, children, church-tax
Land), and the engine's own block messages are plain language. Synthetic data only."""
from datetime import date

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))


def _emp(db, org, code="DE-R1"):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Emp {code}", country_code="DE", status="Active",
                        date_of_joining=date(2020, 1, 1), date_of_birth=date(1990, 1, 1))
    db.add(e)
    db.commit()
    return e


def _fund(db, code="X"):
    """A PUBLISHED health fund: a PUBLIC-insurance employee is calculated on it, so readiness asks for it (de.employee.health_fund_code)."""
    from tests.test_germany_functional_payroll_final import _publish_health_fund

    _publish_health_fund(db, code, effective_from=date(2020, 1, 1))


def _profile(db, emp, org, **kw):
    from app.modules.payroll import service
    from app.modules.payroll.schemas import EmployeeStatutoryProfileCreate

    base = dict(effective_from=date(2020, 1, 1), de_tax_class="I")
    base.update(kw)
    return service.create_employee_statutory_profile_version(db, emp.id, org.id, EmployeeStatutoryProfileCreate(**base), actor_id=None)


def _keys(db, org, emp):
    from app.modules.payroll.readiness import payroll_readiness

    out = payroll_readiness(db, org.id, "DE", PERIOD, employee_ids=[emp.id])
    return {f["key"] for f in out["employees"] if f["employeeId"] == emp.id} - {"de.employee.compliance_fields"}   # identifiers: a different card


def test_class_only_profile_asks_for_health_status_and_children(db, organization):
    emp = _emp(db, organization)
    _profile(db, emp, organization)
    assert _keys(db, organization, emp) == {"de.employee.health_insurance_status", "de.employee.pv_children"}


def test_complete_profile_asks_for_nothing(db, organization):
    emp = _emp(db, organization)
    _fund(db)
    _profile(db, emp, organization, de_health_insurance_status="PUBLIC", de_health_fund_code="X", de_childless=True,
             de_church_tax_liable=False, de_employment_classification="REGULAR")
    assert _keys(db, organization, emp) == set()


def test_private_insurance_needs_no_children_fact_and_minijob_needs_neither(db, organization):
    a, b = _emp(db, organization, "DE-R2"), _emp(db, organization, "DE-R3")
    _profile(db, a, organization, de_health_insurance_status="PRIVATE")
    _profile(db, b, organization, de_employment_classification="MINIJOB")
    assert _keys(db, organization, a) == set() and _keys(db, organization, b) == set()


def test_church_tax_liable_without_a_recognised_land_is_asked_for(db, organization):
    emp = _emp(db, organization)
    _fund(db)
    _profile(db, emp, organization, de_health_insurance_status="PUBLIC", de_health_fund_code="X", de_childless=True, de_church_tax_liable=True)
    assert _keys(db, organization, emp) == {"de.employee.church_tax_land"}
    emp2 = _emp(db, organization, "DE-R4")
    _profile(db, emp2, organization, de_health_insurance_status="PUBLIC", de_health_fund_code="X", de_childless=True,
             de_church_tax_liable=True, de_church_tax_land="DE-BY")
    assert _keys(db, organization, emp2) == set()


def test_no_profile_still_only_the_profile_card(db, organization):
    assert _keys(db, organization, _emp(db, organization, "DE-R5")) == {"de.employee.statutory_profile"}


def test_engine_block_messages_are_plain_language():
    import re

    from app.modules.payroll.engine.jurisdictions.germany.pap import core

    raised = []
    for fn, args in ((core.calculate_gkv, None), (core.resolve_church_tax_rate, ("XX",)), (core.resolve_pv_child_category, None)):
        try:
            if fn is core.calculate_gkv:
                from decimal import Decimal as D
                fn(annual_gross=D("1"), ceiling_gkv_pv=None, rate_map={}, health_insurance_status=None, health_fund=None,
                   gkv_employee_default=D("1"), gkv_employer_default=D("1"), months_per_year=12)
            elif fn is core.resolve_pv_child_category:
                from types import SimpleNamespace as N
                fn(N(de_childless=None, de_child_count=None))
            else:
                fn(*args)
        except core.GermanyStatutoryProfileMissingError as exc:
            raised.append(exc.message)
    assert len(raised) == 3
    for m in raised:
        assert "EmployeeStatutoryProfile" not in m and not re.search(r"\bde_[a-z_]+", m) and "Germany statutory profile" in m


def test_public_insurance_without_a_published_fund_asks_for_the_fund(db, organization):
    emp = _emp(db, organization, "DE-R6")
    _profile(db, emp, organization, de_health_insurance_status="PUBLIC", de_health_fund_code="X", de_childless=True)
    assert _keys(db, organization, emp) == {"de.employee.health_fund_code"}
    _fund(db)
    assert _keys(db, organization, emp) == set()
