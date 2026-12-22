"""Hong Kong test-organization data filler: a default statutory-profile version for every active HK employee of a TEST organization that has
none. Part of the test-org filler family (synthetic_fill.py): refuses any organization that is not flagged is_test_org, writes no pack data
and no statutory figure, skips anything already present, and is audited.

Per employee without a Hong Kong statutory profile (all labelled TEST, never the company's facts):
  EMPLOYEE, MONTHLY, 40 contractual weekly hours, overtime rate 0, identity document HKID, RESIDENT, MPF exemption NONE,
  MPF scheme reference "TEST-MPF-SCHEME", likely chargeable yes; effective from 2026-01-01 or the joining date if later.
A synthetic date of birth (1990-01-01) is set only where the employee's own is empty.
Employees that already have a profile (any version) are never touched.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.payroll import synthetic_fill as sf

TEST_REASON = "TEST DATA - not statutory"
TEST_MPF_SCHEME = "TEST-MPF-SCHEME"
TEST_DATE_OF_BIRTH = date(1990, 1, 1)
DEFAULT_START = date(2026, 1, 1)


def _hk_td_employees(db: Session, org_id: int):
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll import models as m

    return (organization_scoped(db, m.PayrollEmployee, org_id)
            .filter(m.PayrollEmployee.country_code == "HK", m.PayrollEmployee.status == "Active")
            .order_by(m.PayrollEmployee.id).all())


def _hk_td_start(emp) -> date:
    joined = getattr(emp, "date_of_joining", None)
    return max(joined, DEFAULT_START) if joined else DEFAULT_START


def hk_test_data_plan(db: Session, org_id: int) -> dict:
    """READ ONLY. Which employees would get a profile and which are skipped. Refuses a non-test organization."""
    from app.modules.payroll import hong_kong_service as hk

    sf.assert_test_org(db, org_id)
    out = {"organizationId": org_id, "create": [], "skip": []}
    for emp in _hk_td_employees(db, org_id):
        item = {"employeeId": emp.id, "employee": emp.name, "employeeCode": emp.employee_code,
                "effectiveFrom": _hk_td_start(emp).isoformat(), "setsDateOfBirth": getattr(emp, "date_of_birth", None) is None}
        (out["skip"] if hk._has_statutory_profile(db, emp.id) else out["create"]).append(item)
    return out


def create_hk_test_profiles(db: Session, org_id: int, actor_id: Optional[int], confirm_name: Optional[str] = None) -> dict:
    """Record the default TEST profile version for every active HK employee without one. Audited. Refuses a non-test organization."""
    from app.modules.payroll import hong_kong_service as hk
    from app.modules.payroll import service
    from app.modules.payroll.schemas import EmployeeStatutoryProfileCreate

    sf.assert_test_org(db, org_id, write=True, confirm_name=confirm_name)
    created = []
    for emp in _hk_td_employees(db, org_id):
        if hk._has_statutory_profile(db, emp.id):
            continue
        if getattr(emp, "date_of_birth", None) is None:
            emp.date_of_birth = TEST_DATE_OF_BIRTH                          # only where empty
        data = EmployeeStatutoryProfileCreate(
            effectiveFrom=_hk_td_start(emp).isoformat(), countryCode="HK", reason=TEST_REASON,
            hkgEmploymentRelationship="EMPLOYEE", hkgPayBasis="MONTHLY", hkgContractualWeeklyHours="40",
            hkgContractualOvertimeHourlyRate="0", hkgIdentityDocumentType="HKID", hkgResidencyStatus="RESIDENT",
            hkgMpfExemptionCode="NONE", hkgMpfSchemeRef=TEST_MPF_SCHEME, hkgLikelyChargeable=True)
        row = service.create_employee_statutory_profile_version(db, emp.id, org_id, data, actor_id)
        created.append((emp, row))
    db.flush()
    sf._audit(db, "hk_test_profiles", org_id, {"created": len(created), "employeeIds": [e.id for e, _ in created], "actorId": actor_id})
    db.commit()
    return {"created": len(created), "records": [{"employee": e.name, "employeeId": e.id, "profileId": r.id} for e, r in created]}
