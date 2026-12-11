"""Japan org-level records: an Org Admin may approve a DRAFT they created themselves, after a confirmation (same approach as the France
PAS rates). Other roles keep four-eyes; Super Admin pack approval is untouched. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal

import pytest

ME, OTHER = 7, 8


@pytest.fixture()
def emp(db, organization):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=organization.id, employee_code="JP-1", name="Hanako Sato", country_code="JP")
    db.add(e)
    db.commit()
    return e


def _records(db, org, emp):
    """One DRAFT of each org-level record type, all created by ME: (label, approve function name, id, expected ACTIVE status)."""
    from app.modules.payroll import japan_service as jp

    d = date(2026, 1, 1)
    out = []
    r = jp.record_employer_registration(db, org.id, {"effective_from": d, "health_insurer_type": "KYOKAI_KENPO", "health_insurer_prefecture": "13",
                                                     "ei_industry_class": "GENERAL"}, ME)
    out.append(("jp_employer_registration", "approve_employer_registration", r, "ACTIVE"))
    r = jp.record_work_conditions(db, org.id, {"effective_from": d, "working_time_system": "STANDARD", "week_start_day": 0,
                                               "scheduled_daily_minutes": 480, "scheduled_monthly_hours": Decimal("160"),
                                               "workplace_prefecture": "13"}, ME)
    out.append(("jp_work_conditions", "approve_work_conditions", r, "ACTIVE"))
    r = jp.record_worker_tax_profile(db, org.id, emp.id, {"effective_from": d, "residency_status": "RESIDENT", "declaration_class": "PRIMARY",
                                                          "dependants_count": 0}, ME)
    out.append(("jp_worker_tax_profile", "approve_worker_tax_profile", r, "ACTIVE"))
    r = jp.record_social_insurance_enrollment(db, org.id, emp.id, {"effective_from": d, "health_eligible": True, "pension_eligible": True}, ME)
    out.append(("jp_social_insurance_enrollment", "approve_social_insurance_enrollment", r, "ACTIVE"))
    r = jp.record_employment_insurance_profile(db, org.id, emp.id, {"effective_from": d, "insured": True, "industry_class": "GENERAL"}, ME)
    out.append(("jp_employment_insurance_profile", "approve_employment_insurance_profile", r, "ACTIVE"))
    r = jp.record_resident_tax_assessment(db, org.id, emp.id, {
        "municipality_code": "131016", "fiscal_notice_year": 2026, "notice_id": "N-1", "received_on": date(2026, 5, 20),
        "first_deduction_month": date(2026, 6, 1), "monthly_amounts": {f"2026-{m:02d}": "1000" for m in range(1, 13)},
        "total_amount": "12000", "source_hash": "a" * 64}, ME)
    out.append(("jp_resident_tax_assessment", "approve_resident_tax_assessment", r, "APPROVED"))
    db.commit()
    return out


def _audit(db, entity_type, entity_id, action="approved"):
    from app.modules.payroll.models import TaxConfigurationAudit as A

    return db.query(A).filter(A.entity_type == entity_type, A.entity_id == entity_id, A.action == action).all()


def test_an_org_admin_self_approves_each_record_type_with_confirmation_and_it_is_audited(db, organization, emp):
    from app.modules.payroll import japan_service as jp

    for label, fn, row, active in _records(db, organization, emp):
        getattr(jp, fn)(db, organization.id, row.id, ME, actor_role="org_admin", confirmed=True)
        db.commit()
        db.refresh(row)
        assert row.status == active, label
        assert row.approval_mode == "SELF_APPROVED" and row.approval_confirmed is True and row.approved_by_id == ME and row.approved_at, label
        (entry,) = _audit(db, label, row.id)
        assert entry.actor_id == ME and entry.old_value["status"] in ("DRAFT", "IMPORTED") and entry.new_value["status"] == active
        assert entry.new_value["approval_mode"] == "SELF_APPROVED" and entry.new_value["entered_by_id"] == ME
        assert entry.new_value["approved_by_id"] == ME and entry.new_value["confirmed"] is True and entry.new_value["decided_at"]


def test_a_self_approval_without_the_confirmation_is_refused_and_audited(db, organization, emp):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_service as jp

    for label, fn, row, _active in _records(db, organization, emp):
        with pytest.raises(BadRequestException, match="confirmation"):
            getattr(jp, fn)(db, organization.id, row.id, ME, actor_role="org_admin", confirmed=False)
        db.refresh(row)
        assert row.status in ("DRAFT", "IMPORTED") and row.approval_mode is None, label
        assert len(_audit(db, label, row.id, "refused")) == 1, label


def test_a_creator_who_is_not_an_org_admin_cannot_self_approve(db, organization, emp):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_service as jp

    for role in ("payroll_admin", "employee", None):
        records = _records(db, organization, emp)
        for label, fn, row, _active in records[:1]:
            with pytest.raises(BadRequestException, match="four-eyes"):
                getattr(jp, fn)(db, organization.id, row.id, ME, actor_role=role, confirmed=True)
            db.refresh(row)
            assert row.status == "DRAFT" and row.approval_mode is None
        for _label, _fn, row, _active in records:       # one waiting draft per effective date: clear them before the next role
            db.delete(row)
        db.commit()


def test_a_different_person_approves_as_second_user_without_any_confirmation(db, organization, emp):
    from app.modules.payroll import japan_service as jp

    for label, fn, row, active in _records(db, organization, emp):
        getattr(jp, fn)(db, organization.id, row.id, OTHER, actor_role="org_admin")
        db.commit()
        db.refresh(row)
        assert row.status == active and row.approval_mode == "SECOND_USER" and row.approval_confirmed is False and row.approved_by_id == OTHER, label
        assert _audit(db, label, row.id)[0].new_value["approval_mode"] == "SECOND_USER"


def test_the_original_service_calls_without_a_role_keep_four_eyes(db, organization, emp):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_service as jp

    for label, fn, row, _active in _records(db, organization, emp):
        with pytest.raises(BadRequestException, match="four-eyes"):
            getattr(jp, fn)(db, organization.id, row.id, ME)


def test_super_admin_pack_approval_still_rejects_the_same_user(db):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service
    from app.modules.payroll.japan_service import seed_japan_pack

    from tests.test_japan_super_admin import _import, _wht

    pack = seed_japan_pack(db)
    _import(db, pack, "JP_WHT_MONTHLY", [_wht()], dry_run=False, actor=ME)       # ME entered pack data: ME cannot approve it
    with pytest.raises(BadRequestException, match="maker-checker"):
        service.set_jurisdiction_pack_approver(db, pack.id, actor_id=ME)


def test_the_routes_pass_the_callers_role_and_the_confirmation(db, organization, emp):
    from types import SimpleNamespace

    from app.core.exceptions import BadRequestException
    from app.modules.payroll import japan_org_router as router

    (_label, _fn, row, _active) = _records(db, organization, emp)[0]
    admin = SimpleNamespace(id=ME, organization_id=organization.id, role="org_admin")
    with pytest.raises(BadRequestException, match="confirmation"):
        router.jp_approve_employer_registration(row.id, confirmed=False, current_user=admin, db=db)
    out = router.jp_approve_employer_registration(row.id, confirmed=True, current_user=admin, db=db)
    assert out["status"] == "ACTIVE" and out["approval_mode"] == "SELF_APPROVED"
