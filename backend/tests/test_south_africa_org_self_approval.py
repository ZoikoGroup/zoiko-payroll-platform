"""ZA employer registration + tax directive: an Org Admin may approve a record they entered themselves, after a confirmation. Other roles,
and any caller that passes no role, keep four-eyes. Lazy app.* imports (tests/conftest.py)."""
from datetime import date

import pytest

ME, OTHER = 1, 2          # the helpers below record actor 1 as the entering operator


def _rec(db, organization):
    from tests.test_south_africa_directives import _capture, _employee
    from tests.test_south_africa_service import _registration

    emp = _employee(db, organization)
    out = [("za_employer_registration", "approve_za_employer_registration", _registration(db, organization), "ACTIVE"),
           ("za_tax_directive", "approve_za_directive", _capture(db, organization, emp), "APPROVED")]
    db.commit()
    return out


def _call(fn, db, row, who, **kw):
    from app.modules.payroll import south_africa_service as za

    name = "registration_id" if "registration" in fn else "directive_id"
    return getattr(za, fn)(db, row.id, approver_id=who, **kw)


def _audit(db, entity_type, entity_id, action="approved"):
    from app.modules.payroll.models import TaxConfigurationAudit as A

    return db.query(A).filter(A.entity_type == entity_type, A.entity_id == entity_id, A.action == action).all()


def test_org_admin_self_approves_with_confirmation_and_it_is_audited(db, organization):
    for label, fn, row, active in _rec(db, organization):
        _call(fn, db, row, ME, actor_role="org_admin", confirmed=True)
        db.commit()
        db.refresh(row)
        assert row.status == active and row.approval_mode == "SELF_APPROVED" and row.approval_confirmed is True
        assert row.approved_by_id == ME and row.approved_at
        (entry,) = _audit(db, label, row.id)
        assert entry.actor_id == ME and entry.old_value["status"] != active and entry.new_value["status"] == active
        n = entry.new_value
        assert n["approval_mode"] == "SELF_APPROVED" and n["entered_by_id"] == ME and n["approved_by_id"] == ME and n["confirmed"] is True and n["decided_at"]


def test_self_approval_without_the_confirmation_is_refused_and_audited(db, organization):
    from app.core.exceptions import BadRequestException

    for label, fn, row, _a in _rec(db, organization):
        with pytest.raises(BadRequestException, match="confirmation"):
            _call(fn, db, row, ME, actor_role="org_admin", confirmed=False)
        db.refresh(row)
        assert row.approval_mode is None and row.status in ("DRAFT", "CAPTURED")
        assert len(_audit(db, label, row.id, "refused")) == 1


@pytest.mark.parametrize("role", ["payroll_admin", "employee", None])
def test_a_creator_who_is_not_an_org_admin_keeps_four_eyes(db, organization, role):
    from app.core.exceptions import BadRequestException

    for label, fn, row, _a in _rec(db, organization):
        with pytest.raises(BadRequestException, match="four-eyes"):
            _call(fn, db, row, ME, actor_role=role, confirmed=True)
        db.refresh(row)
        assert row.approval_mode is None and row.status in ("DRAFT", "CAPTURED")
        db.delete(row)
        db.commit()


def test_a_different_person_approves_as_second_user(db, organization):
    for label, fn, row, active in _rec(db, organization):
        _call(fn, db, row, OTHER, actor_role="org_admin")
        db.commit()
        db.refresh(row)
        assert row.status == active and row.approval_mode == "SECOND_USER" and row.approval_confirmed is False and row.approved_by_id == OTHER
        assert _audit(db, label, row.id)[0].new_value["approval_mode"] == "SECOND_USER"


def test_the_route_passes_the_role_and_the_confirmation(db, organization):
    from types import SimpleNamespace

    from app.modules.payroll import tenant_statutory_router as r

    reg = _rec(db, organization)[0][2]
    admin = SimpleNamespace(id=ME, role="org_admin")
    from app.core.exceptions import BadRequestException

    with pytest.raises(BadRequestException, match="confirmation"):
        r.approve_za_employer_registration(reg.id, confirmed=False, organization_id=organization.id, current_user=admin, db=db)
    out = r.approve_za_employer_registration(reg.id, confirmed=True, organization_id=organization.id, current_user=admin, db=db)
    assert out["status"] == "ACTIVE" and out["approval_mode"] == "SELF_APPROVED"
