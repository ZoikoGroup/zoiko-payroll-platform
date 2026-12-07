"""France PAS rates entered by the organization: staged AWAITING_APPROVAL, resolved by no payroll until a DIFFERENT user approves;
every write/approval audited; corrections apply on approval only. Lazy app.* imports (tests/conftest.py)."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

TODAY = date.today()


def _emp(db, org_id):
    from app.modules.payroll.models import PayrollEmployee

    e = PayrollEmployee(organization_id=org_id, employee_code="FR-PAS", name="Pas Test", country_code="FR", status="Active",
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


def _audits(db, rate_id):
    from sqlalchemy import text

    return [r[0] for r in db.execute(text("SELECT action FROM payroll_tax_configuration_audit WHERE entity_type='france_pas_rate' "
                                          "AND entity_id=:i ORDER BY id"), {"i": rate_id})]


def test_entered_rate_waits_and_resolves_for_nobody(db, organization):
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    row = service.ingest_france_pas_rate(db, organization.id, _rate(e.id), actor_id=1, require_approval=True)
    assert row.status == "AWAITING_APPROVAL" and row.created_by_id == 1
    assert service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY) is None
    assert _audits(db, row.id) == ["create"]


def test_self_approval_without_the_confirmation_is_refused_and_audited(db, organization):
    """The rule changed (Org Admin self-approval, ZP-PRIV review pending): the person who entered a rate may approve it, but only with the
    confirmation tick. Without it the rate stays unusable and the refusal is audited."""
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    row = service.ingest_france_pas_rate(db, organization.id, _rate(e.id), actor_id=1, require_approval=True)
    with pytest.raises(BadRequestException, match="confirmation"):
        service.approve_france_pas_rate(db, organization.id, row.id, approver_id=1)
    db.expire_all()
    assert row.status == "AWAITING_APPROVAL"
    assert "refused" in _audits(db, row.id)
    assert service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY) is None


def test_different_user_approval_activates_and_is_audited(db, organization):
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    row = service.ingest_france_pas_rate(db, organization.id, _rate(e.id), actor_id=1, require_approval=True)
    service.approve_france_pas_rate(db, organization.id, row.id, approver_id=2)
    got = service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY)
    assert got is not None and got.id == row.id and got.status == "ACTIVE" and got.rate_pct == Decimal("7.5")
    assert _audits(db, row.id) == ["create", "approve"]


def test_reject_needs_a_reason_and_never_resolves(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    row = service.ingest_france_pas_rate(db, organization.id, _rate(e.id), actor_id=1, require_approval=True)
    with pytest.raises(BadRequestException, match="why"):
        service.approve_france_pas_rate(db, organization.id, row.id, approver_id=2, decision="reject")
    service.approve_france_pas_rate(db, organization.id, row.id, approver_id=2, decision="reject", reason="Wrong employee")
    assert row.status == "REJECTED" and service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY) is None
    with pytest.raises(BadRequestException, match="awaiting approval"):
        service.approve_france_pas_rate(db, organization.id, row.id, approver_id=3)


def test_entry_keeps_every_provenance_rule(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    with pytest.raises(BadRequestException, match="provenance"):
        service.ingest_france_pas_rate(db, organization.id, _rate(e.id, crmReference=None), actor_id=1, require_approval=True)
    with pytest.raises(BadRequestException, match="60 days"):
        service.ingest_france_pas_rate(db, organization.id, _rate(e.id, effectiveFrom=TODAY + timedelta(days=90)),
                                       actor_id=1, require_approval=True)


def test_correction_changes_nothing_until_approved(db, organization):
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    first = service.ingest_france_pas_rate(db, organization.id, _rate(e.id), actor_id=1, require_approval=True)
    service.approve_france_pas_rate(db, organization.id, first.id, approver_id=2)
    fix = service.ingest_france_pas_rate(db, organization.id, _rate(e.id, ratePct=Decimal("9.0"), dgfipRateId="DG-2",
                                                                   correctionOfId=first.id), actor_id=1, require_approval=True)
    db.refresh(first)
    assert first.status == "ACTIVE"                                                    # still the governing rate
    assert service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY).id == first.id
    service.approve_france_pas_rate(db, organization.id, fix.id, approver_id=2)
    db.refresh(first)
    assert first.status == "CORRECTED"
    assert service.get_active_france_pas_rate(db, organization.id, e.id, as_of=TODAY).id == fix.id


def test_readiness_flips_once_the_rate_is_approved(db, organization):
    from app.modules.payroll import readiness, service

    e = _emp(db, organization.id)
    period = (TODAY.replace(day=1), TODAY)
    keys = lambda: {f["key"] for f in readiness.payroll_readiness(db, organization.id, "FR", period, pay_date=TODAY)["employees"]}  # noqa: E731
    assert "fr.employee.pas_rate" in keys()
    row = service.ingest_france_pas_rate(db, organization.id, _rate(e.id), actor_id=1, require_approval=True)
    assert "fr.employee.pas_rate" in keys()                                           # awaiting approval is still missing
    service.approve_france_pas_rate(db, organization.id, row.id, approver_id=2)
    assert "fr.employee.pas_rate" not in keys()


def test_import_reports_each_refused_row_and_stages_the_rest(db, organization):
    from types import SimpleNamespace

    from app.modules.payroll.tenant_statutory_router import import_france_pas_rates

    e = _emp(db, organization.id)
    out = import_france_pas_rates(rows=[_rate(e.id), _rate(e.id, crmReference=None, effectiveFrom=TODAY - timedelta(days=3)), _rate(99999)], organization_id=organization.id,
                                  current_user=SimpleNamespace(id=1), db=db)
    assert [a["row"] for a in out["accepted"]] == [1]
    assert [r["row"] for r in out["refused"]] == [2, 3]
    assert "provenance" in out["refused"][0]["reason"]


# ── Issue 2 (2026-12-07): an earlier, non-overlapping period can be recorded after the fact ──

D = date  # short alias for the dated cases below


def _dated(emp_id, start, end=None, **kw):
    # received shortly before the start so every provenance rule (60-day window) passes for any start date
    return _rate(emp_id, effectiveFrom=start, effectiveTo=end, receivedDate=start - timedelta(days=3), **kw)


def _approved_from(db, org_id, emp_id, start):
    from app.modules.payroll import service

    row = service.ingest_france_pas_rate(db, org_id, _dated(emp_id, start), actor_id=1, require_approval=True)
    return service.approve_france_pas_rate(db, org_id, row.id, approver_id=2)


def test_earlier_closed_period_before_an_open_ended_rate_is_accepted_staged_and_approved(db, organization):
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    dec = _approved_from(db, organization.id, e.id, D(2026, 12, 1))
    row = service.ingest_france_pas_rate(db, organization.id, _dated(e.id, D(2026, 9, 1), D(2026, 11, 30), dgfipRateId="DG-SEP"),
                                         actor_id=1, require_approval=True)
    assert row.status == "AWAITING_APPROVAL"
    service.approve_france_pas_rate(db, organization.id, row.id, approver_id=2)
    db.refresh(dec)
    assert dec.status == "ACTIVE" and dec.effective_to is None and dec.effective_from == D(2026, 12, 1)      # the December rate is untouched
    assert service.get_active_france_pas_rate(db, organization.id, e.id, as_of=D(2026, 10, 15)).id == row.id   # Sept-Nov uses it
    assert service.get_active_france_pas_rate(db, organization.id, e.id, as_of=D(2026, 12, 15)).id == dec.id
    assert _audits(db, row.id) == ["create", "approve"]                                                       # same audit and approval path


def test_earlier_period_through_the_import_preview_and_import(db, organization):
    from types import SimpleNamespace

    from app.modules.payroll.tenant_statutory_router import import_france_pas_rates

    e = _emp(db, organization.id)
    _approved_from(db, organization.id, e.id, D(2026, 12, 1))
    rows = [_dated(e.id, D(2026, 9, 1), D(2026, 11, 30))]
    me = SimpleNamespace(id=1)
    preview = import_france_pas_rates(rows=rows, dry_run=True, organization_id=organization.id, current_user=me, db=db)
    assert [a["row"] for a in preview["accepted"]] == [1] and not preview["refused"]
    done = import_france_pas_rates(rows=rows, dry_run=False, organization_id=organization.id, current_user=me, db=db)
    assert len(done["accepted"]) == 1 and not done["refused"]


def test_overlapping_earlier_period_is_refused_naming_the_conflict(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    _approved_from(db, organization.id, e.id, D(2026, 12, 1))
    with pytest.raises(BadRequestException) as exc:
        service.ingest_france_pas_rate(db, organization.id, _dated(e.id, D(2026, 9, 1), D(2026, 12, 1)), actor_id=1, require_approval=True)
    msg = str(exc.value.detail if hasattr(exc.value, "detail") else exc.value)
    assert "2026-12-01 onwards" in msg and "2026-09-01 to 2026-12-01" in msg and "overlaps" in msg


def test_open_ended_earlier_rate_blocks_a_closed_period_inside_it(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    _approved_from(db, organization.id, e.id, D(2026, 9, 1))                         # open-ended, earlier
    with pytest.raises(BadRequestException, match="overlaps"):
        service.ingest_france_pas_rate(db, organization.id, _dated(e.id, D(2026, 10, 1), D(2026, 10, 31)), actor_id=1, require_approval=True)


def test_replacement_that_starts_after_still_closes_the_previous_one(db, organization):
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    first = _approved_from(db, organization.id, e.id, D(2026, 9, 1))
    new = service.ingest_france_pas_rate(db, organization.id, _dated(e.id, D(2026, 12, 1), ratePct=Decimal("9")), actor_id=1, require_approval=True)
    service.approve_france_pas_rate(db, organization.id, new.id, approver_id=2)
    db.refresh(first)
    assert first.status == "STALE" and first.effective_to == D(2026, 11, 30)


def test_replacement_that_does_not_start_after_keeps_the_old_message(db, organization):
    from app.core.exceptions import BadRequestException
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    _approved_from(db, organization.id, e.id, D(2026, 12, 1))
    with pytest.raises(BadRequestException, match="a replacement must start after it"):
        service.ingest_france_pas_rate(db, organization.id, _dated(e.id, D(2026, 9, 1)), actor_id=1, require_approval=True)   # open-ended too


def test_a_correction_is_not_a_conflict_with_the_row_it_corrects(db, organization):
    from app.modules.payroll import service

    e = _emp(db, organization.id)
    first = _approved_from(db, organization.id, e.id, D(2026, 12, 1))
    fix = service.ingest_france_pas_rate(db, organization.id, _dated(e.id, D(2026, 12, 1), correctionOfId=first.id, ratePct=Decimal("8")),
                                         actor_id=1, require_approval=True)
    service.approve_france_pas_rate(db, organization.id, fix.id, approver_id=2)
    db.refresh(first)
    assert first.status == "CORRECTED" and service.get_active_france_pas_rate(db, organization.id, e.id, as_of=D(2026, 12, 15)).id == fix.id
