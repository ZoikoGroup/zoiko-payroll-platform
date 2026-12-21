"""Japan test-organization filler (DRAFT records for every active JP employee, then Approve all) and the Super Admin TEST pack / test-org
actions. Lazy app.* imports (tests/conftest.py)."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

ADMIN = 7
PAY_DATE, START = date(2026, 12, 31), date(2026, 12, 1)


@pytest.fixture(autouse=True)
def _log_session_on_the_test_database(monkeypatch, db):
    import app.database as database
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(database, "SessionLocal", sessionmaker(bind=db.get_bind(), autoflush=False, autocommit=False))


def _employees(db, org, salaries=(3600000, 6000000, 12000000), extra_fact=None):
    from app.modules.payroll.models import PayrollEmployee

    rows = []
    for i, ctc in enumerate(salaries):
        e = PayrollEmployee(organization_id=org.id, employee_code=f"JP{i:02d}", name=f"Tester {i}", country_code="JP", status="Active",
                            ctc=Decimal(ctc), basic=Decimal(ctc) / 12, date_of_joining=date(2024, 4, 1), date_of_birth=date(1990, 1, 1),
                            compliance_fields=dict(extra_fact or {}) if i == 0 else {})
        db.add(e)
        rows.append(e)
    db.commit()
    return rows


def _pack(db):
    from app.modules.payroll import japan_test_pack

    japan_test_pack.apply_jp_test_pack_plan(db, japan_test_pack.build_jp_test_pack_plan())
    db.commit()


def _admin():
    return SimpleNamespace(id=ADMIN, role="org_admin")


def test_a_non_test_organization_is_refused_by_every_action(db, organization):
    from app.core.exceptions import ForbiddenException
    from app.modules.payroll import japan_org_router as router

    _pack(db)
    _employees(db, organization)
    user = SimpleNamespace(id=ADMIN, role="org_admin", organization_id=organization.id)
    for call in (lambda: router.jp_test_data_plan(current_user=user, db=db), lambda: router.jp_test_data_create(current_user=user, db=db),
                 lambda: router.jp_test_data_approve_all(confirmed=True, current_user=user, db=db)):
        with pytest.raises(ForbiddenException, match="NOT marked as a test organization"):
            call()
    from app.modules.payroll.models import PayrollJpWorkerTaxProfile

    assert db.query(PayrollJpWorkerTaxProfile).count() == 0


def test_a_test_org_needs_the_test_pack_first(db, organization):
    from app.modules.payroll import japan_test_data as jtd, synthetic_fill as sf

    organization.is_test_org = True
    db.commit()
    _employees(db, organization)
    assert jtd.jp_test_data_plan(db, organization.id)["testPackLoaded"] is False and jtd.jp_test_data_plan(db, organization.id)["problems"]
    with pytest.raises(sf.FillRefused, match="TEST pack is not loaded"):
        jtd.create_jp_test_drafts(db, organization.id, ADMIN, confirm_name=organization.organization_name)


def test_drafts_for_every_active_jp_employee_skip_what_exists_then_approve_all_and_the_run_calculates(db, organization, monkeypatch):
    from app.modules.payroll import japan_service as jp, japan_test_data as jtd, service
    from app.modules.payroll.models import (PayrollEmployee, PayrollJpEmploymentInsuranceProfile as EI, PayrollJpResidentTaxAssessment as RT,
                                            PayrollJpSocialInsuranceEnrollment as SI, PayrollJpWorkerTaxProfile as WP)

    monkeypatch.setattr(service, "enforce_attendance_readiness", lambda *a, **k: None)
    _pack(db)
    organization.is_test_org = True
    db.commit()
    rows = _employees(db, organization, extra_fact={"jp_dependants_count": "2"})
    db.add(PayrollEmployee(organization_id=organization.id, employee_code="FR1", name="French", country_code="FR", status="Active"))
    db.add(PayrollEmployee(organization_id=organization.id, employee_code="JPX", name="Left", country_code="JP", status="Inactive"))
    db.commit()
    # one record already present: it is skipped, never duplicated
    existing = jp.record_worker_tax_profile(db, organization.id, rows[1].id, {"effective_from": date(2026, 1, 1), "residency_status": "RESIDENT",
                                                                              "declaration_class": "SECONDARY", "dependants_count": 1}, 99)
    db.commit()

    preview = jtd.jp_test_data_plan(db, organization.id)
    assert preview["employees"] == 3 and any(s["record"] == "worker tax profile" and s["employeeId"] == rows[1].id for s in preview["skip"])
    out = jtd.create_jp_test_drafts(db, organization.id, ADMIN, confirm_name=organization.organization_name)
    assert out["created"] == 2 + 3 * 4 - 1                                     # org records + 4 per employee - the one that existed
    assert jtd.create_jp_test_drafts(db, organization.id, ADMIN, confirm_name=organization.organization_name)["created"] == 0        # idempotent
    profiles = {p.employee_id: p for p in db.query(WP).all()}
    assert len(profiles) == 3 and profiles[rows[0].id].dependants_count == 2 and profiles[rows[2].id].dependants_count == 0
    assert profiles[rows[1].id].id == existing.id and profiles[rows[1].id].declaration_class == "SECONDARY"
    grades = {s.employee_id: s.smr_health_grade for s in db.query(SI).all()}
    assert grades[rows[0].id] < grades[rows[1].id] < grades[rows[2].id]         # grade rises with monthly salary (300k < 500k < 1m)
    assert all(p.status == "DRAFT" for p in db.query(WP).filter(WP.employee_id != rows[1].id).all())
    notice = db.query(RT).filter(RT.employee_id == rows[0].id).one()
    assert notice.status == "IMPORTED" and notice.notice_id.startswith("TEST-") and len(notice.monthly_amounts) == 12
    assert sorted(notice.monthly_amounts)[0] == "2026-06" and sorted(notice.monthly_amounts)[-1] == "2027-05"
    assert db.query(EI).count() == 3 and all(e.insured and e.industry_class == "GENERAL" for e in db.query(EI).all())

    refused = jtd.approve_all_jp_test_records(db, organization.id, ADMIN, "org_admin", confirmed=False, confirm_name=organization.organization_name)      # self-approval needs the confirmation
    # only the record ANOTHER user created goes through (as a second-user approval); the 13 own records wait for the confirmation
    assert refused["approved"] == 1 and len(refused["failed"]) == 13 and all("confirmation" in f["reason"] for f in refused["failed"])
    done = jtd.approve_all_jp_test_records(db, organization.id, ADMIN, "org_admin", confirmed=True, confirm_name=organization.organization_name)
    assert done["approved"] == 13 and not done["failed"]
    db.expire_all()
    assert {p.status for p in db.query(WP).filter(WP.id != existing.id).all()} == {"ACTIVE"}
    assert {p.approval_mode for p in db.query(WP).filter(WP.id != existing.id).all()} == {"SELF_APPROVED"}
    assert db.get(WP, existing.id).approval_mode == "SECOND_USER"

    ids = [r.id for r in rows]
    result = service.preview_payroll_run(db, organization.id, ids, "JP", START, PAY_DATE, pay_date=PAY_DATE)
    blocked = [(e.get("blockedReasonCode"), e.get("blockedReasonMessage")) for e in result["employees"] if e.get("blocked")]
    assert len(result["employees"]) == 3 and not blocked, blocked[:3]


def test_super_admin_preview_then_load_is_confirmed_audited_idempotent_and_refuses_a_non_test_pack(db):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll.models import JurisdictionPack, TaxConfigurationAudit
    from app.modules.super_admin import router

    admin = SimpleNamespace(id=1)
    before = router.japan_test_pack_preview(current_user=admin, db=db)
    assert before["state"] == "ABSENT" and before["wouldDo"] == "create" and before["tableRows"] > 700
    assert db.query(JurisdictionPack).count() == 0                                   # the preview wrote nothing
    with pytest.raises(BadRequestException, match="Confirm"):
        router.japan_test_pack_load(router.JapanTestPackLoad(reason="walkthrough", confirmed=False), current_user=admin, db=db)
    first = router.japan_test_pack_load(router.JapanTestPackLoad(reason="walkthrough", confirmed=True), current_user=admin, db=db)
    second = router.japan_test_pack_load(router.JapanTestPackLoad(reason="refresh it", confirmed=True), current_user=admin, db=db)
    assert first["created"] is True and second["created"] is False and first["packId"] == second["packId"]
    assert router.japan_test_pack_preview(current_user=admin, db=db)["state"] == "PRESENT"
    assert db.query(JurisdictionPack).filter(JurisdictionPack.is_test_pack.is_(True)).count() == 1
    audits = db.query(TaxConfigurationAudit).filter(TaxConfigurationAudit.entity_type == "jp_test_pack").order_by(TaxConfigurationAudit.id).all()
    assert [a.actor_id for a in audits] == [1, 1] and audits[0].new_value["tableRows"] == first["slabs"] and audits[0].reason == "walkthrough"

    pack = db.query(JurisdictionPack).one()
    pack.is_test_pack = False                                                         # now a NON-test pack carries the id
    db.commit()
    assert router.japan_test_pack_preview(current_user=admin, db=db)["state"] == "BLOCKED"
    with pytest.raises(BadRequestException, match="Refused"):
        router.japan_test_pack_load(router.JapanTestPackLoad(reason="again", confirmed=True), current_user=admin, db=db)
    assert db.query(JurisdictionPack).one().is_test_pack is False                     # untouched


def test_the_test_flag_toggle_is_audited_and_lists_the_organization(db, organization):
    from app.modules.payroll.models import TaxConfigurationAudit
    from app.modules.super_admin import router

    admin = SimpleNamespace(id=3)
    out = router.set_test_organization_flag(organization.id, router.TestOrgFlagRequest(isTestOrg=True, reason="zoiko japan test org"),
                                            current_user=admin, db=db)
    assert out["isTestOrg"] is True
    assert [o["id"] for o in router.list_test_organizations(current_user=admin, db=db)] == [organization.id]
    audit = db.query(TaxConfigurationAudit).filter(TaxConfigurationAudit.entity_type == "organization_test_flag").one()
    assert audit.actor_id == 3 and audit.new_value == {"is_test_org": True}
