"""The dunning READ_ONLY stage (the 'Read-Only Mode' banner) must block workspace writes, not only show a banner."""
import pytest

from app.core.exceptions import ForbiddenException


def _user(org_id, role=None):
    from types import SimpleNamespace
    from app.modules.auth.models import UserRole
    return SimpleNamespace(role=role or UserRole.ORG_ADMIN, organization_id=org_id)


def _state(db, org_id, stage, past_due=True):
    from app.modules.billing.models import BillingDunningState, BillingSubscription
    from datetime import datetime, timedelta
    db.add(BillingDunningState(organization_id=org_id, stage=stage, entered_at=datetime.utcnow()))
    db.add(BillingSubscription(organization_id=org_id, status="PAST_DUE" if past_due else "ACTIVE",
                               current_period_start=datetime.utcnow() - timedelta(days=40),
                               current_period_end=datetime.utcnow() - timedelta(days=10)))
    db.commit()


def _check():
    from app.modules.billing.entitlements import require_writeable_workspace
    return require_writeable_workspace()


def test_read_only_dunning_stage_blocks_writes(db, organization):
    _state(db, organization.id, "READ_ONLY")
    with pytest.raises(ForbiddenException):
        _check()(current_user=_user(organization.id), db=db)


def test_earlier_dunning_stages_and_no_state_still_allow_writes(db, organization):
    assert _check()(current_user=_user(organization.id), db=db) is True
    _state(db, organization.id, "RESTRICT_NEW_RUN")
    assert _check()(current_user=_user(organization.id), db=db) is True


def test_super_admin_is_never_blocked(db, organization):
    from app.modules.auth.models import UserRole
    _state(db, organization.id, "READ_ONLY")
    assert _check()(current_user=_user(organization.id, UserRole.SUPER_ADMIN), db=db) is True


def test_stale_read_only_row_on_a_recovered_org_does_not_lock_it(db, organization):
    _state(db, organization.id, "READ_ONLY", past_due=False)
    assert _check()(current_user=_user(organization.id), db=db) is True
