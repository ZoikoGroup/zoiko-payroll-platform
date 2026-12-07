"""France PAS rates: an Org Admin / Payroll Admin may approve a rate they entered themselves (with a confirmation), singly or in bulk;
other roles may not; the legal range comes from the France pack; the audit says who entered, who approved, how, and when.
Maker-checker change: ZP-PRIV review (Rugvedh) required. Lazy app.* imports (tests/conftest.py)."""
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

TODAY = date.today()


def _emp(db, org_id, code="FR-SA"):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org_id, employee_code=code, name=f"Emp {code}", country_code="FR", status="Active",
                        ctc=Decimal("36000"), compliance_fields={})
    db.add(e)
    db.commit()
    return e


def _rate(emp_id, **kw):
    from app.modules.payroll.schemas import FrancePASRateUpsert

    base = dict(employeeId=emp_id, rateType="PERSONALIZED", ratePct=Decimal("7.5"), dgfipRateId="DG-1", crmReference="CRM-1",
                receivedDate=TODAY - timedelta(days=5), effectiveFrom=TODAY - timedelta(days=2))
    base.update(kw)
    return FrancePASRateUpsert(**base)


def _stage(db, org_id, emp_id, actor=1, **kw):
    from app.modules.payroll import service

    return service.ingest_france_pas_rate(db, org_id, _rate(emp_id, **kw), actor_id=actor, require_approval=True)


def _audit_new_value(db, rate_id, action):
    import json

    from sqlalchemy import text

    r = db.execute(text("SELECT new_value FROM payroll_tax_configuration_audit WHERE entity_type='france_pas_rate' AND entity_id=:i "
                        "AND action=:a ORDER BY id DESC"), {"i": rate_id, "a": action}).first()
    return json.loads(r[0]) if isinstance(r[0], str) else r[0]


def _pack_with_grid(db, top=Decimal("43")):
    from app.modules.payroll.models import JurisdictionPack, TaxSlab

    pack = JurisdictionPack(pack_id="FR-PAS-SA", jurisdiction_country="FR", pack_type="tax", version="1.0", status="Active",
                            effective_from=date(2020, 1, 1), effective_to=None, tax_year="2026-27", currency="EUR")
    db.add(pack)
    db.commit()
    for lo, hi, pct in ((0, 1000, 0), (1000, None, top)):
        db.add(TaxSlab(jurisdiction_pack_id=pack.id, jurisdiction_country="FR", organization_id=None, min_amount=Decimal(lo),
                       max_amount=None if hi is None else Decimal(hi), rate_pct=Decimal(pct), rate_label="band", tax_formula="",
                       rule_type="FR_PAS_NEUTRAL"))
    db.commit()
    return pack


# ── self-approval, single ────────────────────────────────────────────────────

def test_org_admin_self_approves_single_and_the_rate_is_used_in_preview(db, organization):
    from app.modules.payroll import readiness, service

    e = _emp(db, organization.id)
    row = _stage(db, organization.id, e.id, actor=1)
    assert service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY) is None
    done = service.approve_france_pas_rate(db, organization.id, row.id, approver_id=1, confirmed=True)
    assert done.status == "ACTIVE"
    assert (done.created_by_id, done.approved_by_id, done.approval_mode, done.approval_confirmed) == (1, 1, "SELF_APPROVED", True)
    assert done.approved_at is not None
    got = service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY)
    assert got.id == row.id and got.rate_pct == Decimal("7.5")
    period = (TODAY.replace(day=1), TODAY)
    keys = {f["key"] for f in readiness.payroll_readiness(db, organization.id, "FR", period, pay_date=TODAY)["employees"]}
    assert "fr.employee.pas_rate" not in keys                       # the approved rate resolves PAS normally


def test_self_approval_audit_records_who_how_and_the_tick(db, organization):
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    row = _stage(db, organization.id, e.id, actor=1)
    service.approve_france_pas_rate(db, organization.id, row.id, approver_id=1, confirmed=True)
    nv = _audit_new_value(db, row.id, "approve")
    assert nv["entered_by_id"] == 1 and nv["approved_by_id"] == 1
    assert nv["approval_mode"] == "SELF_APPROVED" and nv["confirmed_against_dgfip_return"] is True and nv["decided_at"]


# ── self-approval, bulk ──────────────────────────────────────────────────────

def test_org_admin_self_approves_bulk_import_rows_through_the_decision_route(db, organization):
    from app.modules.payroll import service
    from app.modules.payroll.tenant_statutory_router import decide_france_pas_rate, import_france_pas_rates

    emps = [_emp(db, organization.id, f"B{i}") for i in range(3)]
    me = SimpleNamespace(id=1)
    out = import_france_pas_rates(rows=[_rate(e.id) for e in emps], dry_run=False, organization_id=organization.id, current_user=me, db=db)
    assert len(out["accepted"]) == 3 and not out["refused"]
    for acc in out["accepted"]:
        decide_france_pas_rate(rate_id=acc["id"], decision="approve", reason=None, confirmed=True, organization_id=organization.id,
                               current_user=me, db=db)
    for e in emps:
        got = service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY)
        assert got is not None and got.approval_mode == "SELF_APPROVED"


def test_bulk_approval_without_the_tick_approves_nothing(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service
    from app.modules.payroll.tenant_statutory_router import decide_france_pas_rate

    e = _emp(db, organization.id)
    row = _stage(db, organization.id, e.id, actor=1)
    with pytest.raises(BadRequestException, match="confirmation"):
        decide_france_pas_rate(rate_id=row.id, decision="approve", reason=None, confirmed=False, organization_id=organization.id,
                               current_user=SimpleNamespace(id=1), db=db)
    assert service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY) is None


# ── the second-user path still works and is recorded as such ─────────────────

def test_second_user_approval_still_works_and_is_recorded_as_second_user(db, organization):
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    row = _stage(db, organization.id, e.id, actor=1)
    done = service.approve_france_pas_rate(db, organization.id, row.id, approver_id=2)             # no tick needed for a second person
    assert (done.created_by_id, done.approved_by_id, done.approval_mode, done.approval_confirmed) == (1, 2, "SECOND_USER", False)
    assert _audit_new_value(db, row.id, "approve")["approval_mode"] == "SECOND_USER"


def test_rejecting_your_own_entry_needs_no_tick_but_a_reason(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    row = _stage(db, organization.id, e.id, actor=1)
    with pytest.raises(BadRequestException, match="why"):
        service.approve_france_pas_rate(db, organization.id, row.id, approver_id=1, decision="reject")
    service.approve_france_pas_rate(db, organization.id, row.id, approver_id=1, decision="reject", reason="typo")
    assert row.status == "REJECTED" and row.approval_mode is None


# ── who may approve ──────────────────────────────────────────────────────────

def test_only_org_admin_and_payroll_admin_pass_the_operator_gate():
    from app.core.dependencies import get_current_payroll_operator
    from app.core.exceptions import ForbiddenException

    for role in ("org_admin", "payroll_admin"):
        assert get_current_payroll_operator(SimpleNamespace(role=role)).role == role
    for role in ("super_admin", "employee", "viewer", ""):
        with pytest.raises(ForbiddenException):
            get_current_payroll_operator(SimpleNamespace(role=role))


def test_the_decision_route_is_gated_by_the_operator_not_by_super_admin():
    import inspect

    from app.core.dependencies import get_current_payroll_operator
    from app.modules.payroll.tenant_statutory_router import decide_france_pas_rate

    defaults = [p.default.dependency for p in inspect.signature(decide_france_pas_rate).parameters.values()
                if hasattr(p.default, "dependency")]
    assert get_current_payroll_operator in defaults


def test_an_approver_cannot_touch_another_organizations_rate(db, organization):
    from app.core.exceptions import NotFoundException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    row = _stage(db, organization.id, e.id, actor=1)
    with pytest.raises(NotFoundException):
        service.approve_france_pas_rate(db, organization.id + 999, row.id, approver_id=1, confirmed=True)


# ── sanity range, read from the France pack ──────────────────────────────────

def test_rate_above_the_pack_maximum_is_rejected_and_the_maximum_is_the_packs(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    _pack_with_grid(db, top=Decimal("43"))
    with pytest.raises(BadRequestException, match="legal maximum of 43"):
        _stage(db, organization.id, e.id, ratePct=Decimal("50"))
    assert _stage(db, organization.id, e.id, ratePct=Decimal("43")).status == "AWAITING_APPROVAL"   # the maximum itself is legal


def test_the_maximum_follows_the_pack_not_a_constant_in_code(db, organization):
    from app.core.exceptions import BadRequestException

    e = _emp(db, organization.id)
    _pack_with_grid(db, top=Decimal("30"))
    with pytest.raises(BadRequestException, match="legal maximum of 30"):
        _stage(db, organization.id, e.id, ratePct=Decimal("35"))


def test_high_rate_warns_and_normal_rate_does_not(db, organization):
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    _pack_with_grid(db, top=Decimal("40"))
    assert service.france_pas_rate_warnings(db, _rate(e.id, ratePct=Decimal("7.5"))) == []
    warn = service.france_pas_rate_warnings(db, _rate(e.id, ratePct=Decimal("35")))
    assert len(warn) == 1 and "high PAS rate" in warn[0] and "40" in warn[0]


def test_without_a_pack_grid_only_0_to_100_is_enforced_and_a_warning_says_so(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    assert "could not be read" in service.france_pas_rate_warnings(db, _rate(e.id, ratePct=Decimal("7.5")))[0]
    assert _stage(db, organization.id, e.id, ratePct=Decimal("7.5")).status == "AWAITING_APPROVAL"
    with pytest.raises(BadRequestException, match="between 0 and 100"):
        _stage(db, organization.id, e.id, ratePct=Decimal("101"), effectiveFrom=TODAY - timedelta(days=1))


def test_import_preview_reports_range_refusals_and_warnings_per_row(db, organization):
    from app.modules.payroll.tenant_statutory_router import import_france_pas_rates

    a, b, c = (_emp(db, organization.id, f"P{i}") for i in range(3))
    _pack_with_grid(db, top=Decimal("40"))
    out = import_france_pas_rates(rows=[_rate(a.id, ratePct=Decimal("5")), _rate(b.id, ratePct=Decimal("35")), _rate(c.id, ratePct=Decimal("90"))],
                                  dry_run=True, organization_id=organization.id, current_user=SimpleNamespace(id=1), db=db)
    assert [x["row"] for x in out["accepted"]] == [1, 2] and [r["row"] for r in out["refused"]] == [3]
    assert out["accepted"][0]["warnings"] == [] and "high PAS rate" in out["accepted"][1]["warnings"][0]
    assert "legal maximum" in out["refused"][0]["reason"]
