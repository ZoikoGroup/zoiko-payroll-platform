"""
tests/privacy/test_multi_org_isolation.py
-----------------------------------------
Multi-organization sign-in (one email, one user row per organization) over
HTTP, through the real auth chain. Synthetic data only.

Tenant isolation must stay exactly as before: every session is ONE user row in
ONE organization. These tests prove the new ways in (choose organization,
switch organization, invite an existing login, create another organization)
never open an organization the person does not belong to, and that tokens and
links stay single-purpose.

  MO   one person ("multi@person.example"), payroll_admin in tenant A AND B
  TA / TB / SA from tests/privacy/conftest.py (other people)
"""

from __future__ import annotations

import pyotp
import pytest

from app.config import settings

PASSWORD = "Priv-Test-Password-1!"
MO_EMAIL = "multi@person.example"


@pytest.fixture()
def multi_org(monkeypatch):
    monkeypatch.setattr(settings, "MULTI_ORG_ENABLED", True)
    return settings


@pytest.fixture()
def person(world, multi_org):
    """MO: one person with a payroll_admin row in tenant A and one in tenant B."""
    from app.modules.auth import memberships
    from app.modules.auth.models import UserRole
    from tests.privacy.conftest import _user

    db = world.db
    row_a = _user(db, MO_EMAIL, "payroll_admin", world.orgs["A"].id)
    db.commit()
    row_b = memberships.new_membership(db, person=row_a, organization_id=world.orgs["B"].id,
                                       role=UserRole.PAYROLL_ADMIN, first_name="Multi", last_name="Person")
    db.commit()
    return {"A": row_a, "B": row_b}


def _login(client, email=MO_EMAIL, password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def _select(client, token, org_id):
    return client.post("/api/auth/select-organization", json={"selectionToken": token, "organizationId": org_id})


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _session_in(client, world, org_key):
    first = _login(client).json()
    assert first["organization_selection_required"] is True
    body = _select(client, first["selection_token"], world.orgs[org_key].id)
    assert body.status_code == 200, body.text
    return body.json()


# ── Flag off: nothing changes ───────────────────────────────────────────────

def test_flag_off_a_second_row_for_an_email_is_refused_and_login_is_unchanged(client, world, monkeypatch):
    from sqlalchemy.exc import IntegrityError

    from app.modules.auth import memberships
    from app.modules.auth.models import UserRole
    from tests.privacy.conftest import _user

    monkeypatch.setattr(settings, "MULTI_ORG_ENABLED", False)
    db = world.db
    row_a = _user(db, MO_EMAIL, "payroll_admin", world.orgs["A"].id)
    db.commit()
    with pytest.raises(IntegrityError):                       # any other path: refused like UNIQUE(email)
        _user(db, MO_EMAIL.upper(), "payroll_admin", world.orgs["B"].id)
    db.rollback()
    with pytest.raises(Exception):                            # the membership code is off too
        memberships.new_membership(db, person=row_a, organization_id=world.orgs["B"].id,
                                   role=UserRole.PAYROLL_ADMIN, first_name="M", last_name="P")
    db.rollback()
    body = _login(client).json()
    assert body["access_token"] and not body.get("organization_selection_required")
    invite = client.post("/api/auth/admin/users", headers=world.headers("TB"),
                         json={"email": MO_EMAIL, "first_name": "M", "last_name": "P", "role": "payroll_admin",
                               "send_invite": False})
    assert invite.status_code == 409


# ── Choosing an organization at sign-in ─────────────────────────────────────

def test_password_sign_in_asks_which_organization_and_lists_only_the_persons_own(client, world, person):
    body = _login(client).json()
    assert body["organization_selection_required"] is True
    assert not body.get("access_token") and not body.get("refresh_token")
    listed = {o["organization_id"] for o in body["organizations"]}
    assert listed == {world.orgs["A"].id, world.orgs["B"].id}
    assert all(set(o) == {"organization_id", "organization_name", "organization_code", "country", "role", "current"}
               for o in body["organizations"])


def test_wrong_password_never_gives_a_selection_token(client, world, person):
    resp = _login(client, password="wrong-password-1!")
    assert resp.status_code == 401 and "selection_token" not in resp.text


def test_selected_session_is_bound_to_that_one_organization(client, world, person):
    session = _session_in(client, world, "B")
    me = client.get("/api/auth/me", headers=_bearer(session["access_token"])).json()
    assert me["organization_id"] == world.orgs["B"].id and me["id"] == person["B"].id
    # Tenant data stays tenant data: B's session sees B's workers only and
    # cannot name tenant A by id, query string or header.
    own = client.get("/api/payroll/employees", headers=_bearer(session["access_token"]))
    assert own.status_code == 200
    assert {e["id"] for e in own.json()} <= {world.employees["B1"].id}
    other = client.get(f"/api/payroll/employees/{world.employees['A1'].id}", headers=_bearer(session["access_token"]))
    assert other.status_code == 404
    smuggled = client.get(f"/api/payroll/employees?organization_id={world.orgs['A'].id}",
                          headers=_bearer(session["access_token"]))
    assert smuggled.status_code == 404


def test_selection_token_is_single_use(client, world, person):
    token = _login(client).json()["selection_token"]
    assert _select(client, token, world.orgs["A"].id).status_code == 200
    again = _select(client, token, world.orgs["B"].id)
    assert again.status_code == 401


def test_selection_token_cannot_open_an_organization_the_person_is_not_in(client, world, person):
    from app.modules.organizations.models import Organization

    stranger_org = Organization(organization_name="Tenant C", organization_code="PRIVC", is_active=True)
    world.db.add(stranger_org)
    world.db.commit()
    token = _login(client).json()["selection_token"]
    for org_id in (stranger_org.id, 987654321):
        resp = _select(client, token, org_id)
        assert resp.status_code == 403 and "access_token" not in resp.text
    # A refused choice does not use the token up: the person can still pick their own.
    assert _select(client, token, world.orgs["A"].id).status_code == 200


def test_selection_token_is_not_an_access_token_and_vice_versa(client, world, person):
    token = _login(client).json()["selection_token"]
    assert client.get("/api/auth/me", headers=_bearer(token)).status_code == 401
    session = _session_in(client, world, "A")
    assert _select(client, session["access_token"], world.orgs["B"].id).status_code == 401
    choices = client.post("/api/auth/organization-choices", json={"selectionToken": session["access_token"]})
    assert choices.status_code == 401


def test_organization_choices_lists_without_using_the_token(client, world, person):
    token = _login(client).json()["selection_token"]
    listed = client.post("/api/auth/organization-choices", json={"selectionToken": token})
    assert listed.status_code == 200
    assert {o["organization_id"] for o in listed.json()["organizations"]} == {world.orgs["A"].id, world.orgs["B"].id}
    assert _select(client, token, world.orgs["B"].id).status_code == 200


def test_selection_is_audited(client, world, person):
    from app.modules.auth.models import AuthAuditEvent

    _session_in(client, world, "A")
    kinds = {row.event_type for row in world.db.query(AuthAuditEvent).all()}
    assert {"ORG_SELECTION_ISSUED", "ORG_SELECTED", "LOGIN_SUCCESS"} <= kinds


def test_deactivated_or_suspended_membership_is_not_offered_and_cannot_be_chosen(client, world, person):
    db = world.db
    token = _login(client).json()["selection_token"]
    person["B"].is_active = False                            # org B's admin deactivated the person there
    db.commit()
    assert _select(client, token, world.orgs["B"].id).status_code == 403
    # Only A is left: sign-in goes straight to A, no choice.
    body = _login(client).json()
    assert body["access_token"] and not body.get("organization_selection_required")
    person["B"].is_active = True
    world.orgs["B"].is_active = False                        # tenant B suspended
    db.commit()
    body = _login(client).json()
    assert body["access_token"] and not body.get("organization_selection_required")
    assert client.get("/api/auth/me", headers=_bearer(body["access_token"])).json()["organization_id"] == world.orgs["A"].id


# ── Switching organization ──────────────────────────────────────────────────

def test_switch_moves_the_browser_and_ends_the_old_session(client, world, person):
    session = _session_in(client, world, "A")
    listing = client.get("/api/auth/organizations", headers=_bearer(session["access_token"])).json()
    assert {o["organization_id"] for o in listing["organizations"]} == {world.orgs["A"].id, world.orgs["B"].id}
    assert [o["current"] for o in listing["organizations"] if o["organization_id"] == world.orgs["A"].id] == [True]

    switched = client.post("/api/auth/switch-organization", headers=_bearer(session["access_token"]),
                           json={"organizationId": world.orgs["B"].id, "refreshToken": session["refresh_token"]})
    assert switched.status_code == 200, switched.text
    new = switched.json()
    me = client.get("/api/auth/me", headers=_bearer(new["access_token"])).json()
    assert me["organization_id"] == world.orgs["B"].id
    # The old access token and the old refresh token are both dead.
    assert client.get("/api/auth/me", headers=_bearer(session["access_token"])).status_code == 401
    assert client.post("/api/auth/refresh", json={"refresh_token": session["refresh_token"]}).status_code == 401


def test_switch_refuses_an_organization_the_person_is_not_in(client, world, person):
    session = _session_in(client, world, "A")
    resp = client.post("/api/auth/switch-organization", headers=_bearer(session["access_token"]),
                       json={"organizationId": world.orgs["B"].id + 1000})
    assert resp.status_code == 403
    same = client.post("/api/auth/switch-organization", headers=_bearer(session["access_token"]),
                       json={"organizationId": world.orgs["A"].id})
    assert same.status_code == 400
    # A refused switch leaves the current session working.
    assert client.get("/api/auth/me", headers=_bearer(session["access_token"])).status_code == 200


def test_another_persons_session_cannot_switch_into_this_persons_organization(client, world, person):
    # TA is org_admin of A only; MO's membership in B does not help TA.
    resp = client.post("/api/auth/switch-organization", headers=world.headers("TA"),
                       json={"organizationId": world.orgs["B"].id})
    assert resp.status_code == 403
    listing = client.get("/api/auth/organizations", headers=world.headers("TA")).json()
    assert [o["organization_id"] for o in listing["organizations"]] == [world.orgs["A"].id]


def test_platform_accounts_cannot_switch_or_list(client, world, person):
    resp = client.post("/api/auth/switch-organization", headers=world.headers("SA"),
                       json={"organizationId": world.orgs["A"].id})
    assert resp.status_code == 403
    assert client.get("/api/auth/organizations", headers=world.headers("SA")).json()["organizations"] == []


# ── One password for the person ─────────────────────────────────────────────

def test_password_change_applies_to_every_organization_of_the_person(client, world, person):
    session = _session_in(client, world, "A")
    new_password = "Another-Strong-Pass-2!"
    changed = client.post("/api/auth/change-password", headers=_bearer(session["access_token"]),
                          json={"current_password": PASSWORD, "new_password": new_password})
    assert changed.status_code == 200, changed.text
    world.db.refresh(person["A"])
    world.db.refresh(person["B"])
    assert person["A"].hashed_password == person["B"].hashed_password
    assert _login(client).status_code == 401
    assert _login(client, password=new_password).json()["organization_selection_required"] is True


def test_reset_link_sets_the_persons_password_everywhere(world, person):
    from app.modules.auth import service
    from app.modules.auth.models import SecurityActionPurpose

    raw, _ = service._issue_action_token(world.db, MO_EMAIL, world.orgs["B"].id, SecurityActionPurpose.RESET)
    world.db.commit()
    service.complete_action_token(world.db, raw, SecurityActionPurpose.RESET, "Reset-Strong-Pass-3!")
    world.db.refresh(person["A"])
    world.db.refresh(person["B"])
    assert person["A"].hashed_password == person["B"].hashed_password
    from app.core.security import verify_password

    assert verify_password("Reset-Strong-Pass-3!", person["A"].hashed_password)


def test_an_invite_link_never_replaces_a_set_up_persons_password(world, person):
    from app.core.exceptions import ZoikoException
    from app.modules.auth import service
    from app.modules.auth.models import SecurityActionPurpose

    before = person["A"].hashed_password
    raw, _ = service._issue_action_token(world.db, MO_EMAIL, world.orgs["B"].id, SecurityActionPurpose.INVITE)
    world.db.commit()
    with pytest.raises(ZoikoException):
        service.complete_action_token(world.db, raw, SecurityActionPurpose.INVITE, "Hijack-Strong-Pass-4!")
    world.db.refresh(person["A"])
    assert person["A"].hashed_password == before


# ── MFA belongs to the person ───────────────────────────────────────────────

def test_one_authenticator_serves_every_organization(client, world, multi_org):
    """org_admin needs MFA (tests run with MFA_ENFORCEMENT=enforce): the person
    sets it up once, in A, and the same app works when they open B."""
    import time as _time

    from app.modules.auth import memberships
    from app.modules.auth.models import UserRole
    from tests.privacy.conftest import _user

    db = world.db
    row_a = _user(db, "admin.both@person.example", "org_admin", world.orgs["A"].id)
    db.commit()
    memberships.new_membership(db, person=row_a, organization_id=world.orgs["B"].id, role=UserRole.ORG_ADMIN,
                               first_name="Admin", last_name="Both")
    db.commit()

    first = _login(client, "admin.both@person.example").json()
    step = _select(client, first["selection_token"], world.orgs["A"].id).json()
    assert step["mfa_enrollment_required"] is True
    begin = client.post("/api/auth/mfa/enroll/begin", json={"mfaToken": step["mfa_token"]}).json()
    secret = begin["secret"]
    done = client.post("/api/auth/mfa/enroll/confirm",
                       json={"mfaToken": step["mfa_token"], "code": pyotp.TOTP(secret).now()})
    assert done.status_code == 200, done.text

    again = _login(client, "admin.both@person.example").json()
    step_b = _select(client, again["selection_token"], world.orgs["B"].id).json()
    assert step_b["mfa_required"] is True and not step_b.get("mfa_enrollment_required")
    code = pyotp.TOTP(secret).at((int(_time.time() // 30) + 1) * 30)
    session_b = client.post("/api/auth/mfa/challenge", json={"mfaToken": step_b["mfa_token"], "code": code})
    assert session_b.status_code == 200, session_b.text
    me = client.get("/api/auth/me", headers=_bearer(session_b.json()["access_token"])).json()
    assert me["organization_id"] == world.orgs["B"].id

    # Switching back to A keeps the verified factor (same person) and the
    # privileged token still carries mfa_at.
    switched = client.post("/api/auth/switch-organization", headers=_bearer(session_b.json()["access_token"]),
                           json={"organizationId": world.orgs["A"].id,
                                 "refreshToken": session_b.json()["refresh_token"]})
    assert switched.status_code == 200 and switched.json()["access_token"]
    assert client.get("/api/auth/me", headers=_bearer(switched.json()["access_token"])).status_code == 200


# ── Invites and creating organizations ──────────────────────────────────────

def test_inviting_an_existing_login_adds_the_person_without_a_link(client, world, multi_org, monkeypatch):
    from app.modules.auth import service
    from app.modules.auth.models import SecurityActionToken, User
    from tests.privacy.conftest import _user

    sent = []
    monkeypatch.setattr(service, "_send_membership_added_email",
                        lambda db, u, **kw: sent.append((u.email, kw["organization_name"])) or True)
    db = world.db
    _user(db, MO_EMAIL, "payroll_admin", world.orgs["A"].id)
    db.commit()
    resp = client.post("/api/auth/admin/users", headers=world.headers("TB"),
                       json={"email": MO_EMAIL, "first_name": "Multi", "last_name": "Person",
                             "role": "payroll_admin", "send_invite": True})
    assert resp.status_code == 200, resp.text
    rows = db.query(User).filter(User.email == MO_EMAIL).order_by(User.id).all()
    assert [r.organization_id for r in rows] == [world.orgs["A"].id, world.orgs["B"].id]
    assert rows[0].identity_id == rows[1].identity_id and rows[1].is_verified
    assert rows[0].hashed_password == rows[1].hashed_password
    assert db.query(SecurityActionToken).filter(SecurityActionToken.email == MO_EMAIL).count() == 0
    assert sent == [(MO_EMAIL, "Tenant B")]
    again = client.post("/api/auth/admin/users", headers=world.headers("TB"),
                        json={"email": MO_EMAIL, "first_name": "M", "last_name": "P", "role": "payroll_admin",
                              "send_invite": False})
    assert again.status_code == 409
    resend = client.post(f"/api/auth/admin/users/{rows[1].id}/resend-invite", headers=world.headers("TB"))
    assert resend.status_code == 400


def test_platform_and_support_emails_never_join_an_organization(client, world, multi_org):
    resp = client.post("/api/auth/admin/users", headers=world.headers("TB"),
                       json={"email": world.users["SA"].email, "first_name": "S", "last_name": "A",
                             "role": "payroll_admin", "send_invite": False})
    assert resp.status_code == 403


def test_organization_limit_per_email(client, world, person, monkeypatch):
    from app.modules.organizations.models import Organization
    from tests.privacy.conftest import _user

    monkeypatch.setattr(settings, "MULTI_ORG_MAX_ORGS_PER_EMAIL", 2)
    org_c = Organization(organization_name="Tenant C", organization_code="PRIVC", is_active=True)
    world.db.add(org_c)
    world.db.flush()
    _user(world.db, "tc@tenant-c.example", "org_admin", org_c.id)
    world.db.commit()
    from app.modules.auth import memberships
    from app.modules.auth.models import UserRole
    from app.core.exceptions import ZoikoException

    with pytest.raises(ZoikoException) as refused:
        memberships.new_membership(world.db, person=person["A"], organization_id=org_c.id,
                                   role=UserRole.PAYROLL_ADMIN, first_name="M", last_name="P")
    assert "2 organizations" in str(refused.value.detail)


def test_public_sign_up_with_an_existing_login_is_sent_to_sign_in(client, world, person):
    resp = client.post("/api/auth/register-trial", json={"organization": "New Co", "name": "Multi Person",
                                                          "email": MO_EMAIL.upper(), "password": "Strong-Pass-55!",
                                                          "country": "GB"})
    assert resp.status_code == 409
    assert "Create another organization" in resp.text


def test_create_another_organization_makes_the_person_its_admin(client, world, person, monkeypatch):
    from app.modules.auth import service
    from app.modules.auth.models import User, UserRole

    from app.modules.payroll.engine import tax_resolver

    monkeypatch.setattr(service, "_dispatch_email_guarded", lambda *a, **k: True)
    # The synthetic database has no compliance packs; the country check itself is covered elsewhere.
    monkeypatch.setattr(tax_resolver, "get_jurisdiction_onboarding_block_reason", lambda db, country: None)
    session = _session_in(client, world, "A")
    created = client.post("/api/auth/organizations", headers=_bearer(session["access_token"]),
                          json={"organization": "Person Holdings", "country": "GB", "terms_accepted": True})
    assert created.status_code == 200, created.text
    org_id = created.json()["organization_id"]
    row = world.db.query(User).filter(User.organization_id == org_id).one()
    assert row.email == MO_EMAIL and row.role == UserRole.ORG_ADMIN
    assert row.identity_id == person["A"].identity_id
    assert row.hashed_password == person["A"].hashed_password
    listing = client.get("/api/auth/organizations", headers=_bearer(session["access_token"])).json()
    assert org_id in {o["organization_id"] for o in listing["organizations"]}
    # The current session is still the A session - creating does not switch.
    assert client.get("/api/auth/me", headers=_bearer(session["access_token"])).json()["organization_id"] == \
        world.orgs["A"].id


def test_org_admin_actions_stay_inside_their_own_organization(client, world, person):
    """TB (admin of B) deactivates the person in B: the person's A access is untouched."""
    resp = client.delete(f"/api/auth/admin/users/{person['B'].id}", headers=world.headers("TB"))
    assert resp.status_code == 200
    # TB cannot touch the person's A row at all.
    other = client.put(f"/api/auth/admin/users/{person['A'].id}", headers=world.headers("TB"),
                       json={"first_name": "Changed"})
    assert other.status_code == 404
    body = _login(client).json()
    assert body["access_token"]
    assert client.get("/api/auth/me", headers=_bearer(body["access_token"])).json()["organization_id"] == \
        world.orgs["A"].id


def test_legacy_unlinked_row_works_alone_and_cannot_be_joined(client, world, multi_org):
    from app.core.exceptions import ZoikoException
    from app.modules.auth import memberships
    from app.modules.auth.models import UserRole
    from tests.privacy.conftest import _user

    row = _user(world.db, "legacy@person.example", "payroll_admin", world.orgs["A"].id)
    world.db.commit()
    row.identity_id = None                                   # what the M1 backfill leaves for a case-variant pair
    world.db.commit()
    body = _login(client, "legacy@person.example").json()
    assert body["access_token"]
    with pytest.raises(ZoikoException):
        memberships.new_membership(world.db, person=row, organization_id=world.orgs["B"].id,
                                   role=UserRole.PAYROLL_ADMIN, first_name="L", last_name="P")


def test_google_sign_in_with_two_organizations_asks_which_one(world, person, monkeypatch):
    """A provider is a first factor like a password: a person with two
    organizations gets a selection token, never a session for a guessed one."""
    from app.modules.auth import service

    monkeypatch.setattr(service, "_google_tokens", lambda code: {"access_token": "synthetic"})
    monkeypatch.setattr(service, "_google_userinfo", lambda token: {
        "id": "google-synthetic-1", "email": MO_EMAIL, "verified_email": True,
        "given_name": "Multi", "family_name": "Person"})
    result = service.google_sign_in(world.db, "code", mode="login")
    assert result["action"] == "select" and result["selection_token"]
    assert "session" not in result


def test_forgot_password_reaches_a_person_deactivated_in_one_organization(world, person, monkeypatch):
    from app.modules.auth import service
    from app.modules.auth.models import SecurityActionToken

    monkeypatch.setattr(service, "_dispatch_email_guarded", lambda *a, **k: True)
    person["A"].is_active = False                            # deactivated in A, still active in B
    world.db.commit()
    service.request_password_reset(world.db, MO_EMAIL)
    token = world.db.query(SecurityActionToken).filter(SecurityActionToken.email == MO_EMAIL).one()
    assert token.organization_id == world.orgs["B"].id


def _confirmed_factor(db, user_id):
    from datetime import datetime

    from app.modules.auth.models import MfaCredential, MfaRecoveryCode

    db.add(MfaCredential(user_id=user_id, type="TOTP", secret_encrypted="synthetic", confirmed_at=datetime.utcnow()))
    db.add(MfaRecoveryCode(user_id=user_id, code_hash="a" * 64))
    db.commit()


def test_deleting_the_account_that_holds_the_authenticator_keeps_it_for_the_person(world, person):
    from app.modules.auth import mfa
    from app.modules.auth.models import MfaCredential, MfaRecoveryCode

    db = world.db
    _confirmed_factor(db, person["A"].id)
    row_b_id = person["B"].id
    db.delete(person["A"])                                    # the person's account in A goes away
    db.commit()
    cred = db.query(MfaCredential).one()
    assert cred.user_id == row_b_id and cred.confirmed_at is not None
    assert db.query(MfaRecoveryCode).one().user_id == row_b_id
    from app.modules.auth.models import User

    assert mfa.is_enrolled(db, db.query(User).get(row_b_id))


def test_organization_delete_hands_the_authenticator_over_first(world, person):
    """Same rule for the raw-SQL organization delete: hand_over_person_factor runs before
    DELETE FROM users (source order check + behaviour on the leaving rows)."""
    import inspect

    from app.modules.auth.models import MfaCredential, hand_over_person_factor
    from app.modules.organizations import router as org_router

    source = inspect.getsource(org_router.delete_organization)
    assert source.index("hand_over_person_factor") < source.index('DELETE FROM "users" WHERE organization_id')
    db = world.db
    _confirmed_factor(db, person["A"].id)
    assert hand_over_person_factor(db.connection(), [person["A"].id]) == 1
    db.commit()
    assert db.query(MfaCredential).one().user_id == person["B"].id


def test_a_person_with_one_account_loses_nothing_new(world, multi_org):
    """No other account: hand-over does nothing (the factor is deleted with the row, as before)."""
    from app.modules.auth.models import hand_over_person_factor
    from tests.privacy.conftest import _user

    row = _user(world.db, "single@person.example", "payroll_admin", world.orgs["A"].id)
    world.db.commit()
    _confirmed_factor(world.db, row.id)
    assert hand_over_person_factor(world.db.connection(), [row.id]) == 0


def test_create_another_organization_needs_the_countrys_registration_id(client, world, person, monkeypatch):
    """Germany needs its Steuernummer at sign-up; the in-app form sends it the same way."""
    from app.modules.auth import service
    from app.modules.payroll.engine import tax_resolver

    monkeypatch.setattr(service, "_dispatch_email_guarded", lambda *a, **k: True)
    monkeypatch.setattr(tax_resolver, "get_jurisdiction_onboarding_block_reason", lambda db, country: None)
    session = _session_in(client, world, "A")
    body = {"organization": "Person GmbH", "country": "Germany", "terms_accepted": True}
    missing = client.post("/api/auth/organizations", headers=_bearer(session["access_token"]), json=body)
    assert missing.status_code == 400 and "Steuernummer" in missing.text
    ok = client.post("/api/auth/organizations", headers=_bearer(session["access_token"]),
                     json={**body, "tax_identifiers": {"steuernummer": "143/123/45678"}})
    assert ok.status_code == 200, ok.text
