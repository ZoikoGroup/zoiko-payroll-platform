"""The dunning READ_ONLY stage (the 'Read-Only Mode' banner) must block workspace writes, not only show a banner."""
import pytest

from app.core.exceptions import ForbiddenException


def _user(org_id, role=None):
    from types import SimpleNamespace
    from app.modules.auth.models import UserRole
    return SimpleNamespace(role=role or UserRole.ORG_ADMIN, organization_id=org_id)


def _state(db, org_id, stage):
    from app.modules.billing.models import BillingDunningState
    from datetime import datetime
    db.add(BillingDunningState(organization_id=org_id, stage=stage, entered_at=datetime.utcnow()))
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
