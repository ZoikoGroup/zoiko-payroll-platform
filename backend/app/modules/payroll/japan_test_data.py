"""Japan test-organization data filler: DRAFT statutory records for every active JP employee of a TEST organization, then "Approve all"
through the Org Admin self-approval. Part of the test-org filler family (synthetic_fill.py); refuses any organization that is not flagged
is_test_org, never writes pack data, and skips anything already present.

What is created (all labelled "TEST DATA - not statutory" in the evidence reference / notice id):
  * per active JP employee: worker tax profile (PRIMARY, RESIDENT, the employee's own dependants count if the record has one, else 0),
    social-insurance enrolment (health + pension SMR grade read from the TEST pack's synthetic grades by monthly salary),
    employment-insurance profile (insured, GENERAL), resident-tax notice (synthetic, June-May, labelled TEST);
  * once per organization, only if absent (the payslip cannot calculate without them): employer registration (Kyokai Kenpo, prefecture 13,
    GENERAL) and work conditions (STANDARD, 8 h / 160 h a month, prefecture 13). These are SYNTHETIC placeholders, not the company's facts.
Needs the TEST pack to be loaded (Super Admin > Compliance > Japan > Test mode): the SMR grade comes from it.
"""
from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.payroll import synthetic_fill as sf

TEST_REF = "TEST DATA - not statutory"
TAX_YEAR = 2026
RESIDENT_TAX_MONTHS = [f"{TAX_YEAR}-{m:02d}" for m in range(6, 13)] + [f"{TAX_YEAR + 1}-{m:02d}" for m in range(1, 6)]
RESIDENT_TAX_MONTHLY = Decimal("1000")


def _jp_td_models():
    from app.modules.payroll import models

    return models


def _jp_td_employees(db: Session, org_id: int):
    from app.core.authz.scopes import organization_scoped

    m = _jp_td_models()
    return (organization_scoped(db, m.PayrollEmployee, org_id)
            .filter(m.PayrollEmployee.country_code == "JP", m.PayrollEmployee.status == "Active")
            .order_by(m.PayrollEmployee.id).all())


def _jp_td_monthly_salary(emp) -> Decimal:
    if getattr(emp, "ctc", None):
        return (Decimal(str(emp.ctc)) / Decimal("12")).quantize(Decimal("1"))
    return Decimal(str(getattr(emp, "basic", 0) or 0))


def _jp_td_start(emp) -> date:
    joined = getattr(emp, "date_of_joining", None)
    return max(joined, date(TAX_YEAR, 1, 1)) if joined else date(TAX_YEAR, 1, 1)


def _jp_td_test_pack(db: Session):
    from app.modules.payroll.engine.countries import japan_content as c

    m = _jp_td_models()
    return (db.query(m.JurisdictionPack)
            .filter(m.JurisdictionPack.pack_id == c.JP_TEST_PACK[0], m.JurisdictionPack.is_test_pack.is_(True)).first())


def _jp_td_grade(db: Session, pack, scheme: str, salary: Decimal) -> Optional[int]:
    """The grade whose band contains `salary` in the TEST pack's synthetic table (min inclusive, max exclusive, open last band)."""
    m = _jp_td_models()
    rows = (db.query(m.TaxSlab).filter(m.TaxSlab.jurisdiction_pack_id == pack.id, m.TaxSlab.rule_type == "JP_SMR_GRADE",
                                       m.TaxSlab.filing_status == scheme).all())
    for r in rows:
        if Decimal(str(r.min_amount)) <= salary and (r.max_amount is None or salary < Decimal(str(r.max_amount))):
            return int(r.tax_table_number)
    return None


def _jp_td_dependants(emp) -> int:
    value = (getattr(emp, "compliance_fields", None) or {}).get("jp_dependants_count")
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _jp_td_present(db: Session, model, org_id: int, employee_id: Optional[int] = None, **where) -> bool:
    q = db.query(model).filter(model.organization_id == org_id)
    if employee_id is not None:
        q = q.filter(model.employee_id == employee_id)
    for k, v in where.items():
        q = q.filter(getattr(model, k) == v)
    if hasattr(model, "status"):
        q = q.filter(model.status.notin_(["SUPERSEDED", "REJECTED"]))
    return db.query(q.exists()).scalar()


def jp_test_data_plan(db: Session, org_id: int) -> dict:
    """READ ONLY. What would be created and what is skipped. Refuses a non-test organization."""
    sf.assert_test_org(db, org_id)
    m = _jp_td_models()
    pack = _jp_td_test_pack(db)
    employees = _jp_td_employees(db, org_id)
    out = {"organizationId": org_id, "testPackLoaded": pack is not None, "employees": len(employees), "create": [], "skip": [], "problems": []}
    if pack is None:
        out["problems"].append("The TEST pack is not loaded: a Super Admin loads it under Compliance > Japan > Test mode. The SMR grade comes from it.")
    for label, model in (("employer registration", m.PayrollJpEmployerRegistration), ("work conditions", m.PayrollJpWorkConditions)):
        (out["skip"] if _jp_td_present(db, model, org_id) else out["create"]).append({"record": label, "employee": None})
    kinds = (("worker tax profile", m.PayrollJpWorkerTaxProfile, {}), ("social-insurance enrolment", m.PayrollJpSocialInsuranceEnrollment, {}),
             ("employment-insurance profile", m.PayrollJpEmploymentInsuranceProfile, {}),
             ("resident-tax notice", m.PayrollJpResidentTaxAssessment, {"fiscal_notice_year": TAX_YEAR}))
    for emp in employees:
        for label, model, where in kinds:
            item = {"record": label, "employee": emp.name, "employeeId": emp.id}
            (out["skip"] if _jp_td_present(db, model, org_id, emp.id, **where) else out["create"]).append(item)
        if pack is not None and _jp_td_grade(db, pack, "HEALTH", _jp_td_monthly_salary(emp)) is None:
            out["problems"].append(f"{emp.name}: no TEST SMR grade covers a monthly salary of {_jp_td_monthly_salary(emp)}.")
    return out


def create_jp_test_drafts(db: Session, org_id: int, actor_id: int, confirm_name: Optional[str] = None) -> dict:
    """Create the DRAFT records (created_by = the acting Org Admin, so approving them is a self-approval). Skips what exists. Audited."""
    from app.modules.payroll import japan_service as jp

    sf.assert_test_org(db, org_id, write=True, confirm_name=confirm_name)
    m = _jp_td_models()
    pack = _jp_td_test_pack(db)
    if pack is None:
        raise sf.FillRefused("The TEST pack is not loaded: a Super Admin loads it under Compliance > Japan > Test mode.")
    created = []
    start = date(TAX_YEAR, 1, 1)
    if not _jp_td_present(db, m.PayrollJpEmployerRegistration, org_id):
        r = jp.record_employer_registration(db, org_id, {"effective_from": start, "health_insurer_type": "KYOKAI_KENPO",
                                                         "health_insurer_prefecture": "13", "ei_industry_class": "GENERAL",
                                                         "evidence_ref": TEST_REF}, actor_id)
        created.append(("employer registration", None, r))
    if not _jp_td_present(db, m.PayrollJpWorkConditions, org_id):
        r = jp.record_work_conditions(db, org_id, {"effective_from": start, "working_time_system": "STANDARD", "week_start_day": 0,
                                                   "scheduled_daily_minutes": 480, "scheduled_monthly_hours": Decimal("160"),
                                                   "workplace_prefecture": "13", "evidence_ref": TEST_REF}, actor_id)
        created.append(("work conditions", None, r))
    for emp in _jp_td_employees(db, org_id):
        eff = _jp_td_start(emp)
        if not _jp_td_present(db, m.PayrollJpWorkerTaxProfile, org_id, emp.id):
            r = jp.record_worker_tax_profile(db, org_id, emp.id, {"effective_from": eff, "residency_status": "RESIDENT",
                                                                  "declaration_class": "PRIMARY", "dependants_count": _jp_td_dependants(emp),
                                                                  "evidence_ref": TEST_REF}, actor_id)
            created.append(("worker tax profile", emp, r))
        if not _jp_td_present(db, m.PayrollJpSocialInsuranceEnrollment, org_id, emp.id):
            salary = _jp_td_monthly_salary(emp)
            hg, pg = _jp_td_grade(db, pack, "HEALTH", salary), _jp_td_grade(db, pack, "PENSION", salary)
            if hg is None or pg is None:
                raise sf.FillRefused(f"{emp.name}: no TEST SMR grade covers a monthly salary of {salary}; nothing more was created.")
            r = jp.record_social_insurance_enrollment(db, org_id, emp.id, {
                "effective_from": eff, "health_eligible": True, "pension_eligible": True, "smr_health_grade": hg, "smr_pension_grade": pg,
                "evidence_ref": TEST_REF}, actor_id)
            created.append(("social-insurance enrolment", emp, r))
        if not _jp_td_present(db, m.PayrollJpEmploymentInsuranceProfile, org_id, emp.id):
            r = jp.record_employment_insurance_profile(db, org_id, emp.id, {"effective_from": eff, "insured": True,
                                                                            "industry_class": "GENERAL", "evidence_ref": TEST_REF}, actor_id)
            created.append(("employment-insurance profile", emp, r))
        if not _jp_td_present(db, m.PayrollJpResidentTaxAssessment, org_id, emp.id, fiscal_notice_year=TAX_YEAR):
            r = jp.record_resident_tax_assessment(db, org_id, emp.id, {
                "municipality_code": "131016", "fiscal_notice_year": TAX_YEAR, "notice_id": f"TEST-{org_id}-{emp.id}",
                "received_on": date(TAX_YEAR, 5, 20), "first_deduction_month": date(TAX_YEAR, 6, 1),
                "monthly_amounts": {k: str(RESIDENT_TAX_MONTHLY) for k in RESIDENT_TAX_MONTHS},
                "total_amount": str(RESIDENT_TAX_MONTHLY * 12), "source_hash": hashlib.sha256(TEST_REF.encode()).hexdigest(),
                "evidence_ref": TEST_REF}, actor_id)
            created.append(("resident-tax notice", emp, r))
    db.flush()
    sf._audit(db, "jp_test_drafts", org_id, {"created": len(created), "actorId": actor_id})
    db.commit()
    return {"created": len(created), "records": [{"record": k, "employee": getattr(e, "name", None), "id": r.id} for k, e, r in created]}


def approve_all_jp_test_records(db: Session, org_id: int, actor_id: int, actor_role: str, confirmed: bool, confirm_name: Optional[str] = None) -> dict:
    """Approve every DRAFT / IMPORTED org-level Japan record of a TEST organization through the normal approval (self-approval for the
    creator who is an Org Admin, with the confirmation; a second user is recorded as such)."""
    from app.modules.payroll import japan_service as jp

    sf.assert_test_org(db, org_id, write=True, confirm_name=confirm_name)
    m = _jp_td_models()
    plan_ = (("employer registration", m.PayrollJpEmployerRegistration, "DRAFT", jp.approve_employer_registration),
             ("work conditions", m.PayrollJpWorkConditions, "DRAFT", jp.approve_work_conditions),
             ("worker tax profile", m.PayrollJpWorkerTaxProfile, "DRAFT", jp.approve_worker_tax_profile),
             ("social-insurance enrolment", m.PayrollJpSocialInsuranceEnrollment, "DRAFT", jp.approve_social_insurance_enrollment),
             ("employment-insurance profile", m.PayrollJpEmploymentInsuranceProfile, "DRAFT", jp.approve_employment_insurance_profile),
             ("resident-tax notice", m.PayrollJpResidentTaxAssessment, "IMPORTED", jp.approve_resident_tax_assessment))
    approved, failed = [], []
    for label, model, status, fn in plan_:
        for row in db.query(model).filter(model.organization_id == org_id, model.status == status).order_by(model.id).all():
            try:
                fn(db, org_id, row.id, actor_id, actor_role=actor_role, confirmed=confirmed)
                db.commit()
                approved.append({"record": label, "id": row.id})
            except Exception as exc:                                   # one refused record never blocks the others
                db.rollback()
                failed.append({"record": label, "id": row.id, "reason": str(getattr(exc, "detail", None) or getattr(exc, "message", None) or exc)})
    return {"approved": len(approved), "failed": failed}
