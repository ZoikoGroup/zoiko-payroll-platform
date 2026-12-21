"""South Africa test-organization data filler: a default TEST statutory profile for every active ZA employee of a TEST organization that has none.
Part of the test-org filler family (synthetic_fill.py): refuses any organization that is not flagged is_test_org, writes no pack data, no employer
registration and no statutory figure, skips anything already present, and is audited.

Per employee without a South Africa statutory profile (all labelled TEST, never the company's facts):
  STANDARD, RESIDENT, director No, medical scheme member No (0 dependants), travel allowance >= 80% No, UIF excluded No, ETI eligible No, SEZ No,
  effective 2026-03-01 or the joining date if later, evidence reference "TEST".
Date of birth, only where the employee's own is empty: the YYMMDD of a valid SA ID number when one exists (century: 20YY unless that would make the
person younger than 15, else 19YY), otherwise 1990-01-01. Employees that already have a profile are never touched.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.payroll import synthetic_fill as sf

TEST_EVIDENCE = "TEST"
TEST_REASON = "TEST DATA - not statutory"
FALLBACK_DATE_OF_BIRTH = date(1990, 1, 1)
DEFAULT_START = date(2026, 3, 1)
_MIN_AGE = 15


def _za_td_employees(db: Session, org_id: int):
    from app.core.authz.scopes import organization_scoped
    from app.modules.payroll import models as m

    return (organization_scoped(db, m.PayrollEmployee, org_id)
            .filter(m.PayrollEmployee.country_code == "ZA", m.PayrollEmployee.status == "Active")
            .order_by(m.PayrollEmployee.id).all())


def _za_td_start(emp) -> date:
    joined = getattr(emp, "date_of_joining", None)
    return max(joined, DEFAULT_START) if joined else DEFAULT_START


def za_td_dob_from_id(national_id, today: Optional[date] = None) -> Optional[date]:
    """The date of birth in a VALID 13-digit SA ID number (first six digits YYMMDD), else None."""
    from app.modules.payroll.employee_validation import za_national_id_is_valid

    raw = re.sub(r"[\s-]", "", str(national_id or ""))
    if not za_national_id_is_valid(raw):
        return None
    today = today or date.today()
    yy, mm, dd = int(raw[0:2]), int(raw[2:4]), int(raw[4:6])
    for century in (2000, 1900):
        try:
            born = date(century + yy, mm, dd)
        except ValueError:
            continue
        if today.year - born.year >= _MIN_AGE:
            return born
    return None


def _za_td_dob(emp) -> tuple:
    """(date, source) for an employee with no date of birth."""
    born = za_td_dob_from_id((getattr(emp, "compliance_fields", None) or {}).get("national_id"))
    return (born, "SA ID number") if born else (FALLBACK_DATE_OF_BIRTH, "synthetic fallback")


def za_test_data_plan(db: Session, org_id: int) -> dict:
    """READ ONLY. Which employees would get a profile and which are skipped. Refuses a non-test organization."""
    from app.modules.payroll.models import EmployeeStatutoryProfile as P

    sf.assert_test_org(db, org_id)
    out = {"organizationId": org_id, "create": [], "skip": []}
    for emp in _za_td_employees(db, org_id):
        item = {"employeeId": emp.id, "employee": emp.name, "employeeCode": emp.employee_code, "effectiveFrom": _za_td_start(emp).isoformat(),
                "setsDateOfBirth": getattr(emp, "date_of_birth", None) is None}
        if item["setsDateOfBirth"]:
            born, source = _za_td_dob(emp)
            item.update({"dateOfBirth": born.isoformat(), "dateOfBirthSource": source})
        has = db.query(P.id).filter(P.employee_id == emp.id, P.country_code == "ZA").first() is not None
        (out["skip"] if has else out["create"]).append(item)
    return out


def create_za_test_profiles(db: Session, org_id: int, actor_id: Optional[int], confirm_name: Optional[str] = None) -> dict:
    """Record the default TEST profile for every active ZA employee without one. Audited. Refuses a non-test organization."""
    from app.modules.payroll import service
    from app.modules.payroll.models import EmployeeStatutoryProfile as P
    from app.modules.payroll.schemas import EmployeeStatutoryProfileCreate

    sf.assert_test_org(db, org_id, write=True, confirm_name=confirm_name)
    created = []
    for emp in _za_td_employees(db, org_id):
        if db.query(P.id).filter(P.employee_id == emp.id, P.country_code == "ZA").first() is not None:
            continue
        if getattr(emp, "date_of_birth", None) is None:
            emp.date_of_birth = _za_td_dob(emp)[0]                         # only where empty
        data = EmployeeStatutoryProfileCreate(
            effectiveFrom=_za_td_start(emp).isoformat(), countryCode="ZA", reason=TEST_REASON,
            zaEmploymentType="STANDARD", zaTaxResidency="RESIDENT", zaIsDirector=False, zaMedicalSchemeMember=False, zaMedicalDependants=0,
            zaTravelBusinessUse80=False, zaUifExcluded=False, zaEtiEligible=False, zaSezEmployee=False, zaEvidenceRef=TEST_EVIDENCE)
        row = service.create_employee_statutory_profile_version(db, emp.id, org_id, data, actor_id)
        created.append((emp, row))
    db.flush()
    sf._audit(db, "za_test_profiles", org_id, {"created": len(created), "employeeIds": [e.id for e, _ in created], "actorId": actor_id})
    db.commit()
    return {"created": len(created), "records": [{"employee": e.name, "employeeId": e.id, "profileId": r.id} for e, r in created]}
