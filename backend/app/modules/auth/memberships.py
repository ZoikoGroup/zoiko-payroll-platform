"""
modules/auth/memberships.py
---------------------------
Multi-organization sign-in (steps M2-M4, behind settings.MULTI_ORG_ENABLED).

One person (``LoginIdentity``) may have one ``users`` row per organization. The
security model does NOT change: every token is still minted for exactly ONE user
row and ONE organization, and ``core/dependencies._resolve_access_user``
re-checks that row and organization on every request. This module only decides
WHICH row a person may open, under these rules:

* The person proves who they are once (password, Google / Microsoft / Apple,
  MFA). Password and MFA belong to the person: a password change or reset is
  written to every row of the identity, and an MFA factor enrolled under any
  row serves all of them (see mfa.factor_user_id).
* Choosing an organization at sign-in needs a short-lived, single-use selection
  token (core/security.ORG_SELECTION_TOKEN_TYPE) bound to the identity; the
  chosen organization must be one where that identity has an active row.
* Switching organization needs a live session of the same identity; the old
  session (access token + refresh family) is ended first.
* Only the multi-organization code adds a second row for an email
  (``_join_identity_id``); the model listener refuses every other attempt.
* Platform accounts (super_admin, support_operator, platform_security) and
  temporary support accounts never share an email with organization accounts.
* At most settings.MULTI_ORG_MAX_ORGS_PER_EMAIL organizations per email.
* Every selection, switch and membership is written to auth_audit_events.

With MULTI_ORG_ENABLED off every function here behaves as the single-account
platform always did.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    ForbiddenException,
    UnauthorizedException,
)
from app.modules.auth.models import LoginIdentity, User, UserRole, normalize_login_email
from app.modules.organizations.models import Organization

logger = logging.getLogger("zoiko_payroll.auth.memberships")

PLATFORM_ROLE_VALUES = frozenset({"super_admin", "support_operator", "platform_security"})
JOINABLE_ROLES = frozenset({UserRole.ORG_ADMIN, UserRole.PAYROLL_ADMIN})

SELECTION_EXPIRED_MESSAGE = "Your sign-in step has expired. Please sign in again."
NO_ACCESS_MESSAGE = "You don't have access to that organization."

# auth_audit_events.event_type values written here.
ORG_SELECTION_ISSUED = "ORG_SELECTION_ISSUED"
ORG_SELECTED = "ORG_SELECTED"
ORG_SELECTION_REFUSED = "ORG_SELECTION_REFUSED"
ORG_SWITCHED = "ORG_SWITCHED"
ORG_SWITCH_REFUSED = "ORG_SWITCH_REFUSED"
MEMBERSHIP_ADDED = "MEMBERSHIP_ADDED"
ORGANIZATION_CREATED_BY_MEMBER = "ORGANIZATION_CREATED_BY_MEMBER"


def enabled() -> bool:
    return bool(getattr(settings, "MULTI_ORG_ENABLED", False))


def max_orgs_per_email() -> int:
    return max(1, int(getattr(settings, "MULTI_ORG_MAX_ORGS_PER_EMAIL", 200) or 200))


def _role(user) -> str:
    role = getattr(user, "role", "") or ""
    return role.value if hasattr(role, "value") else str(role)


def _audit(db: Session, event_type: str, *, user=None, request=None, reason=None, required: bool = False) -> None:
    from app.modules.auth import audit as auth_audit

    auth_audit.record(db, event_type, user=user, request=request, reason=reason, required=required)


# ── Who belongs to the same person ──────────────────────────────────────────

def identity_rows(db: Session, identity_id: Optional[int]) -> List[User]:
    if identity_id is None:
        return []
    return db.query(User).filter(User.identity_id == identity_id).order_by(User.id).all()


def sibling_rows(db: Session, user) -> List[User]:
    """Every user row of the same person, the given row included (a legacy
    unlinked row - identity_id NULL - is only itself)."""
    rows = identity_rows(db, getattr(user, "identity_id", None))
    return rows or [user]


def has_other_memberships(db: Session, user) -> bool:
    identity_id = getattr(user, "identity_id", None)
    if identity_id is None:
        return False
    return (db.query(User.id)
            .filter(User.identity_id == identity_id, User.id != user.id)
            .first()) is not None


def refusal_reason(db: Session, user) -> Optional[str]:
    """None when this row may be opened by its person right now, else why not."""
    if user is None:
        return "NO_ROW"
    if not user.is_active:
        return "ACCOUNT_DEACTIVATED"
    if getattr(user, "is_temporary", False):
        return "TEMPORARY_ACCOUNT"
    if _role(user) in PLATFORM_ROLE_VALUES or user.organization_id is None:
        return "PLATFORM_ACCOUNT"
    org = db.query(Organization).filter(Organization.id == user.organization_id).first()
    if org is None or not org.is_active:
        return "ORGANIZATION_SUSPENDED"
    return None


def selectable_rows(db: Session, rows: List[User]) -> List[User]:
    return [row for row in rows if refusal_reason(db, row) is None]


def organizations_payload(db: Session, rows: List[User], current_user_id: Optional[int] = None) -> List[dict]:
    """Name, code, country and role per organization - nothing else about the
    organization is shown before it is opened."""
    org_ids = [row.organization_id for row in rows if row.organization_id is not None]
    orgs = {o.id: o for o in db.query(Organization).filter(Organization.id.in_(org_ids)).all()} if org_ids else {}
    items = []
    for row in rows:
        org = orgs.get(row.organization_id)
        if org is None:
            continue
        items.append({
            "organization_id": org.id,
            "organization_name": org.organization_name,
            "organization_code": org.organization_code,
            "country": org.country,
            "role": _role(row),
            "current": row.id == current_user_id,
        })
    items.sort(key=lambda item: (not item["current"], (item["organization_name"] or "").lower()))
    return items


# ── Sign-in: which rows a first factor opens ────────────────────────────────

def password_login_rows(db: Session, email: str) -> List[User]:
    """The rows a password sign-in for ``email`` may open. Flag off: exactly the
    old look-up (one row, exact email). Flag on: every row of the person."""
    exact = db.query(User).filter(User.email == email).first()
    if not enabled():
        return [exact] if exact is not None else []
    if exact is not None and exact.identity_id is None:
        return [exact]                      # legacy unlinked row: works alone, as before
    ident = (db.query(LoginIdentity)
             .filter(LoginIdentity.email_normalized == normalize_login_email(email)).first())
    rows = identity_rows(db, ident.id) if ident is not None else []
    if rows:
        return rows
    return [exact] if exact is not None else []


def rows_matching_password(rows: List[User], password: str) -> List[User]:
    """Rows whose stored hash accepts ``password``. Rows of one person carry the
    same hash, so this is one bcrypt check in practice."""
    from app.core.security import verify_password

    verdict: dict = {}
    matched = []
    for row in rows:
        hashed = row.hashed_password or ""
        if hashed not in verdict:
            try:
                verdict[hashed] = bool(hashed) and verify_password(password, hashed)
            except (ValueError, TypeError):
                verdict[hashed] = False
        if verdict[hashed]:
            matched.append(row)
    return matched


def selection_needed(db: Session, user) -> Optional[List[User]]:
    """After a first factor proved ``user``'s person: the rows to choose from
    when there is more than one, else None (sign in to ``user`` as before)."""
    if not enabled() or getattr(user, "identity_id", None) is None:
        return None
    rows = selectable_rows(db, identity_rows(db, user.identity_id))
    return rows if len(rows) > 1 else None


def selection_response(db: Session, identity_id: int, rows: List[User], *, request=None,
                       via: str = "password") -> dict:
    from app.core.security import create_org_selection_token

    _audit(db, ORG_SELECTION_ISSUED, user=rows[0], request=request, reason=f"VIA:{via}:ORGS:{len(rows)}")
    return {
        "organization_selection_required": True,
        "selection_token": create_org_selection_token(identity_id, via),
        "organizations": organizations_payload(db, rows),
    }


def _selection_payload(db: Session, selection_token: str) -> dict:
    from app.core.security import decode_org_selection_token
    from app.modules.auth.service import is_token_revoked

    payload = decode_org_selection_token(selection_token or "")
    if payload is None or not enabled() or is_token_revoked(db, payload.get("jti")):
        raise UnauthorizedException(SELECTION_EXPIRED_MESSAGE)
    return payload


def selection_choices(db: Session, selection_token: str) -> dict:
    """The organizations a still-valid selection token may open (does not use it up).
    Used by the sign-in page after a Google / Microsoft / Apple redirect."""
    payload = _selection_payload(db, selection_token)
    rows = selectable_rows(db, identity_rows(db, payload.get("identity_id")))
    return {"organizations": organizations_payload(db, rows)}


def redeem_selection(db: Session, selection_token: str, organization_id: int, request=None) -> User:
    """Use a selection token (once) to pick the row of ``organization_id``.
    Refused unless that organization has an active row of the token's person."""
    from app.modules.auth.service import revoke_token

    payload = _selection_payload(db, selection_token)
    identity_id = payload.get("identity_id")
    user = (db.query(User)
            .filter(User.identity_id == identity_id, User.organization_id == organization_id)
            .first()) if identity_id is not None and organization_id is not None else None
    reason = refusal_reason(db, user)
    if reason is not None:
        _audit(db, ORG_SELECTION_REFUSED, user=user, request=request, reason=f"{reason}:ORG:{organization_id}")
        raise ForbiddenException(NO_ACCESS_MESSAGE)
    revoke_token(db, payload["jti"], datetime.utcfromtimestamp(payload["exp"]))
    _audit(db, ORG_SELECTED, user=user, request=request, reason=f"VIA:{payload.get('via') or 'password'}")
    return user


# ── Switching organization inside a signed-in browser ───────────────────────

def my_organizations(db: Session, user) -> dict:
    if not enabled() or getattr(user, "identity_id", None) is None or refusal_reason(db, user) == "PLATFORM_ACCOUNT":
        rows = [user] if user.organization_id is not None else []
    else:
        rows = selectable_rows(db, identity_rows(db, user.identity_id))
        if user not in rows and user.organization_id is not None:
            rows = [user] + rows
    return {
        "multi_org_enabled": enabled(),
        "can_create_organization": can_create_organization(db, user),
        "organizations": organizations_payload(db, rows, current_user_id=user.id),
    }


def switch_target(db: Session, user, organization_id: int, request=None) -> User:
    """The row of ``organization_id`` that ``user``'s person may switch to."""
    def refuse(reason: str, message: str = NO_ACCESS_MESSAGE, exc=ForbiddenException):
        _audit(db, ORG_SWITCH_REFUSED, user=user, request=request, reason=f"{reason}:ORG:{organization_id}")
        raise exc(message)

    if not enabled():
        refuse("DISABLED", "Switching organization is not available.")
    if not isinstance(user, User) or getattr(user, "identity_id", None) is None:
        refuse("NO_IDENTITY")
    if _role(user) in PLATFORM_ROLE_VALUES or user.organization_id is None or getattr(user, "is_temporary", False):
        refuse("NOT_A_TENANT_ACCOUNT")
    if organization_id == user.organization_id:
        refuse("SAME_ORGANIZATION", "You are already working in this organization.", BadRequestException)
    target = (db.query(User)
              .filter(User.identity_id == user.identity_id, User.organization_id == organization_id)
              .first())
    reason = refusal_reason(db, target)
    if reason is not None:
        refuse(reason)
    return target


def end_current_session(db: Session, user, access_payload: dict, refresh_token: Optional[str]) -> None:
    """Switching replaces the browser's session: the access token in use and
    the refresh family it came with are ended."""
    from app.core.security import decode_refresh_token
    from app.modules.auth.models import RefreshTokenRecord
    from app.modules.auth.service import _revoke_family, revoke_token

    if refresh_token:
        payload = decode_refresh_token(refresh_token)
        if payload is not None:
            record = db.query(RefreshTokenRecord).filter(RefreshTokenRecord.jti == payload.get("jti")).first()
            if record is not None and record.user_id == user.id:
                _revoke_family(db, record.family_id, "ORG_SWITCH")
    if access_payload and access_payload.get("jti") and access_payload.get("exp"):
        revoke_token(db, access_payload["jti"], datetime.utcfromtimestamp(access_payload["exp"]))


# ── Adding the same person to another organization ──────────────────────────

def _platform_conflict(rows: List[User], role=None) -> bool:
    role_value = role.value if hasattr(role, "value") else (str(role) if role else "")
    return role_value in PLATFORM_ROLE_VALUES or any(
        _role(r) in PLATFORM_ROLE_VALUES or r.organization_id is None or getattr(r, "is_temporary", False)
        for r in rows)


def can_create_organization(db: Session, user) -> bool:
    if not enabled() or not isinstance(user, User) or getattr(user, "identity_id", None) is None:
        return False
    rows = identity_rows(db, user.identity_id)
    if _platform_conflict(rows) or not user.is_active:
        return False
    return len([r for r in rows if r.organization_id is not None]) < max_orgs_per_email()


def new_membership(db: Session, *, person: User, organization_id: int, role, first_name: str,
                   last_name: str, phone: Optional[str] = None) -> User:
    """A new user row for ``person`` in ``organization_id`` (flushed, not
    committed). The caller has already checked that the requester may add
    people to that organization; this checks everything about the person."""
    if not enabled():
        raise AlreadyExistsException("User", "email")
    if person is None or person.identity_id is None:
        raise BadRequestException(
            "This email can't be added to another organization yet. Please contact Zoiko support.")
    if role not in JOINABLE_ROLES:
        raise ForbiddenException("Only organization and payroll administrators can belong to more than one organization.")
    rows = identity_rows(db, person.identity_id)
    if _platform_conflict(rows, role):
        raise ForbiddenException(
            "This email belongs to a Zoiko platform or support account and can't be used in an organization.")
    if any(r.organization_id == organization_id for r in rows):
        raise AlreadyExistsException("User", "email")
    if len([r for r in rows if r.organization_id is not None]) >= max_orgs_per_email():
        raise BadRequestException(
            f"This email already belongs to {max_orgs_per_email()} organizations, the most allowed.")

    template = rows[0]
    user = User(
        email=template.email,
        # The person's own credentials: same password hash and sign-in method as
        # their other rows. No new password is created and none is sent.
        hashed_password=template.hashed_password or "",
        auth_provider=template.auth_provider or "email",
        role=role,
        organization_id=organization_id,
        first_name=(first_name or template.first_name or "").strip() or template.first_name,
        last_name=(last_name or template.last_name or "").strip() or template.last_name,
        phone=phone or "",
        is_active=True,
        is_verified=any(r.is_verified for r in rows),
    )
    user._join_identity_id = person.identity_id
    db.add(user)
    db.flush()
    return user


def record_membership_added(db: Session, user: User, actor=None, request=None, *, created_org: bool = False) -> None:
    _audit(db, ORGANIZATION_CREATED_BY_MEMBER if created_org else MEMBERSHIP_ADDED, user=user, request=request,
           reason=f"BY_USER:{getattr(actor, 'id', None)}")


# ── Person-level credentials ────────────────────────────────────────────────

def set_password_for_person(db: Session, user, hashed_password: str, *, mark_verified: bool = False) -> List[User]:
    """Write one password hash to every row of the person (not committed)."""
    rows = sibling_rows(db, user)
    for row in rows:
        row.hashed_password = hashed_password
        if mark_verified:
            row.is_verified = True
    return rows


def person_has_claimed_account(db: Session, user) -> bool:
    """True when any row of the person is already set up (verified). An invite
    link can then never set a new password for that person."""
    return any(r.is_verified for r in sibling_rows(db, user))


def row_for_action_token(db: Session, email: str, organization_id) -> Optional[User]:
    """The row an emailed invite / reset link was issued for: the exact email in
    the link's organization when there is one, else the email's single row."""
    query = db.query(User).filter(User.email == email)
    if organization_id is not None:
        row = query.filter(User.organization_id == organization_id).first()
        if row is not None:
            return row
    return query.order_by(User.id).first()


def federated_pick(db: Session, user):
    """For a Google / Microsoft / Apple sign-in that matched ``user``: returns
    (row to open, rows to choose from or None). A person with one openable
    organization goes straight there, even when the provider is linked to a
    different (for example suspended) organization's row."""
    if not enabled() or getattr(user, "identity_id", None) is None:
        return user, None
    rows = selectable_rows(db, identity_rows(db, user.identity_id))
    if len(rows) > 1:
        return user, rows
    if len(rows) == 1:
        return rows[0], None
    return user, None


def federated_selection(db: Session, user, rows: List[User], request=None, via: str = "Google") -> dict:
    """The provider-callback form of a selection: {"action": "select", ...}."""
    response = selection_response(db, user.identity_id, rows, request=request, via=via.lower())
    return {"action": "select", "selection_token": response["selection_token"]}
