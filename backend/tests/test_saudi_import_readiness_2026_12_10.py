"""2026-12-10 Saudi fixes: import / bulk / the employee form create the Saudi statutory profile from the declared facts
(sa_worker_class, sa_cohort, sa_cohort_evidence_ref), and readiness lists a missing profile / worker class / cohort per
employee before the run (same words as the engine).

Option 2 (owner decision 2026-12-10): the GOSI classification stays as the spec has it (other allowances REVIEW), the
registered GOSI contributory wage is importable, and readiness runs the engine's GOSI resolution on the employee's monthly
pay split, so the blocked allowance is listed before the run. Synthetic data only."""
from datetime import date
from decimal import Decimal

from app.modules.payroll import readiness, service
from app.modules.payroll.declared_profiles import apply_declared_profiles, declared_fields
from app.modules.payroll.engine.tax_resolver import CARRY_FORWARD_COUNTRIES
from app.modules.payroll.models import EmployeeStatutoryProfile, PayrollEmployee
from app.modules.payroll.schemas import BulkEmployeeRequest

PERIOD = (date(2026, 12, 1), date(2026, 12, 31))


def _emp(db, org, code, facts):
    e = PayrollEmployee(organization_id=org.id, employee_code=code, name=f"Worker {code}", country_code="SA",
                        ctc=Decimal("120000"), status="Active", date_of_joining=date(2025, 1, 1),
                        compliance_fields=dict(facts))
    db.add(e)
    db.commit()
    db.refresh(e)
    return e


def _profiles(db, emp):
    return db.query(EmployeeStatutoryProfile).filter(EmployeeStatutoryProfile.employee_id == emp.id).all()


def _sa_findings(db, org, emp):
    out = readiness.payroll_readiness(db, org.id, "SA", PERIOD, employee_ids=[emp.id], pay_date=PERIOD[1])
    return [f for f in out["employees"] if f["key"] == "sa.employee.statutory_profile"]


def test_saudi_declares_worker_class_cohort_and_evidence():
    assert [d.key for d in declared_fields("SA")] == ["sa_worker_class", "sa_cohort", "sa_cohort_evidence_ref",
                                                      "sa_contributory_wage", "sa_contributory_wage_gosi_ref"]


def test_saudi_pack_carries_forward_into_2027():
    assert "SA" in CARRY_FORWARD_COUNTRIES


def test_declared_facts_create_the_saudi_profile(db, organization):
    emp = _emp(db, organization, "SA-1", {"sa_worker_class": "non_saudi"})
    apply_declared_profiles(db, emp, actor_id=1)
    db.commit()
    [profile] = _profiles(db, emp)
    assert profile.country_code == "SA"
    assert _sa_findings(db, organization, emp) == []


# Skip-and-continue (owner decisions 2026-12-10): a missing profile / cohort / classification uses the documented
# fallbacks and is not listed; only an employee the run would still block is.

def test_an_employee_without_a_profile_or_identity_is_listed_before_the_run(db, organization):
    emp = _emp(db, organization, "SA-2", {})
    [finding] = _sa_findings(db, organization, emp)
    assert finding["severity"] == "blocking"
    assert "no worker class and no National ID / Iqama" in finding["reason"]


def test_an_employee_without_a_profile_but_with_an_iqama_is_not_listed(db, organization):
    emp = _emp(db, organization, "SA-2B", {"identity_type": "IQAMA"})
    assert _sa_findings(db, organization, emp) == []


def test_a_saudi_worker_without_a_cohort_is_not_listed(db, organization):
    emp = _emp(db, organization, "SA-3", {"sa_worker_class": "SAUDI"})
    apply_declared_profiles(db, emp, actor_id=1)
    db.commit()
    assert _sa_findings(db, organization, emp) == []


def test_a_gcc_worker_is_still_listed(db, organization):
    emp = _emp(db, organization, "SA-3G", {"sa_worker_class": "GCC"})
    apply_declared_profiles(db, emp, actor_id=1)
    db.commit()
    [finding] = _sa_findings(db, organization, emp)
    assert "GCC" in finding["reason"]


def test_import_with_saudi_facts_creates_employee_and_profile(db, organization, monkeypatch):
    original = db.execute

    def no_lock(statement, *args, **kwargs):
        if "pg_advisory_xact_lock" in str(statement):
            return None
        return original(statement, *args, **kwargs)
    monkeypatch.setattr(db, "execute", no_lock)

    rows = [{"name": "Imp SA", "email": "imp.sa@example.com", "countryCode": "SA", "ctc": 120000,
             "dateOfJoining": "2025-01-06", "complianceFields": {"sa_worker_class": "NON_SAUDI", "identity_type": "NATIONAL_ID",
                                                         "national_id_iqama": "1012345672"}}]  # privacy-scan: allow (template example ID)
    out = service.bulk_create_employees(db, BulkEmployeeRequest(employees=rows), organization.id, actor_id=1)

    assert out["failed"] == [], out["failed"]
    [emp] = out["employees"]
    assert len(_profiles(db, emp)) == 1


# ── Option 2: registered GOSI wage importable; readiness runs the engine's GOSI resolution ────

def _active_pack(db):
    from app.modules.payroll.saudi_arabia_service import seed_saudi_arabia_pack

    pack = seed_saudi_arabia_pack(db)          # Draft content, then Active as production has it
    pack.status = "Active"
    db.commit()
    return pack


def _with_profile(db, org, code, facts):
    emp = _emp(db, org, code, facts)
    apply_declared_profiles(db, emp, actor_id=1)
    db.commit()
    return emp


def test_policy_split_allowance_without_registered_wage_is_not_listed(db, organization):
    # The REVIEW allowance is excluded from the GOSI wage (basic + housing) instead of blocking (2026-12-10).
    _active_pack(db)
    emp = _with_profile(db, organization, "SA-W1", {"sa_worker_class": "NON_SAUDI"})   # 10,000/month: 30% special allowance
    assert _sa_findings(db, organization, emp) == []


def test_registered_gosi_wage_clears_the_finding(db, organization):
    _active_pack(db)
    emp = _with_profile(db, organization, "SA-W2", {"sa_worker_class": "NON_SAUDI", "sa_contributory_wage": "7000"})
    [profile] = _profiles(db, emp)
    assert profile.sa_contributory_wage == Decimal("7000")
    assert _sa_findings(db, organization, emp) == []


def test_basic_and_housing_only_needs_no_registered_wage(db, organization):
    _active_pack(db)
    emp = _emp(db, organization, "SA-W3", {"sa_worker_class": "NON_SAUDI"})
    emp.basic, emp.hra = Decimal("84000"), Decimal("36000")             # the whole CTC: no special allowance
    db.commit()
    apply_declared_profiles(db, emp, actor_id=1)
    db.commit()
    assert _sa_findings(db, organization, emp) == []


def test_saudi_worker_wage_below_the_gosi_minimum_is_not_listed(db, organization):
    # Below a branch minimum is charged on the minimum (FLOOR), also where an older pack says BLOCK (2026-12-10).
    _active_pack(db)
    emp = _with_profile(db, organization, "SA-W4", {"sa_worker_class": "SAUDI", "sa_cohort": "NEW",
                                                     "sa_cohort_evidence_ref": "GOSI-REF-1", "sa_contributory_wage": "1000"})
    assert _sa_findings(db, organization, emp) == []
