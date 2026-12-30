"""
core/dependencies.py
--------------------
Auth dependencies for the standalone Payroll Platform.

Role hierarchy (lowest = highest privilege):
    super_admin      → platform-level, organization_id is None
    org_admin        → full control inside their own org
    payroll_admin    → day-to-day payroll operations inside their own org

Employee self-service logins were removed from the platform — an
organization's PayrollEmployee records remain (payroll master data used to
run payroll), but there is no login role for them anymore.

Every payroll query for a non-super-admin role MUST be scoped by
organization_id. Super Admin never reads through the org-scoped helpers;
it must explicitly pass an organization_id (get_super_admin_organization_id
or require_organization_access), or it is blocked.
"""

from datetime import datetime
from dataclasses import dataclass, field
from typing import Optional

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.core.security import decode_access_token, decode_assisted_access_token
from app.core.exceptions import ForbiddenException, UnauthorizedException, ZoikoException

# Tokens are issued by this platform only (see core/security.py).
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

ROLE_SUPER_ADMIN = "super_admin"
ROLE_ORG_ADMIN = "org_admin"
ROLE_PAYROLL_ADMIN = "payroll_admin"

# NOT a DB role. Assigned exclusively to the in-memory principal built from
# a validated SafeGuard assisted-access token (core/dependencies.py), never
# to a stored User row — there is no way for any account to hold it. It
# exists so role gates can treat assisted sessions as org-scoped operators
# WITHOUT ever conflating them with a real super_admin (who bypasses org
# scoping). Because it is not super_admin, assisted tokens are rejected by
# every Super-Admin-only endpoint.
ROLE_ASSISTED_ACCESS = "assisted_access"

VALID_ROLES = {ROLE_SUPER_ADMIN, ROLE_ORG_ADMIN, ROLE_PAYROLL_ADMIN}

# ZP-PRIV A.1 platform plane (never any tenant payroll permission).
ROLE_SUPPORT_OPERATOR = "support_operator"
ROLE_PLATFORM_SECURITY = "platform_security"
ROLE_SUPPORT_TEMP = "support_temp"
PLATFORM_ROLES = frozenset({ROLE_SUPER_ADMIN, ROLE_SUPPORT_OPERATOR, ROLE_PLATFORM_SECURITY})

# What each role may create (org admin manages org users; super admin
# manages org admins platform-wide).
ROLE_CREATION_RULES = {
    ROLE_SUPER_ADMIN: [ROLE_ORG_ADMIN],
    ROLE_ORG_ADMIN: [ROLE_PAYROLL_ADMIN],
    ROLE_PAYROLL_ADMIN: [],
}

# Default landing route per role (mirrored in the frontend roles.js).
ROLE_DEFAULT_REDIRECT = {
    ROLE_SUPER_ADMIN: "/super-admin/dashboard",
    ROLE_ORG_ADMIN: "/organization-admin/dashboard",
    ROLE_PAYROLL_ADMIN: "/payroll-admin/dashboard",
}


@dataclass
class AssistedAccessPrincipal:
    """Principal built from a validated assisted-access token. Deliberately
    a lightweight dataclass, NOT a User ORM row: handing endpoints a real
    SA row with mutated role/org fields would risk accidentally persisting
    that mutation on a later commit. Carries just the attributes org-scoped
    endpoints reliably use, pinned to the session's organization."""
    id: int
    email: str
    first_name: str = ""
    last_name: str = ""
    phone: Optional[str] = None
    role: str = ROLE_ASSISTED_ACCESS
    organization_id: Optional[int] = None
    is_active: bool = True
    assisted_access_session: object = field(default=None, repr=False)

    @property
    def name(self):
        return f"{self.first_name} {self.last_name}".strip() or self.email


def can_create_role(creator_role, target_role) -> bool:
    return target_role in ROLE_CREATION_RULES.get(creator_role, [])


def _role_value(user) -> str:
    role = getattr(user, "role", "") or ""
    return role.value if hasattr(role, "value") else str(role)


def role_value(user) -> str:
    """Public alias of _role_value for modules outside core that need to
    re-check a live user's current role (e.g. at confirmation time, when
    role may have changed since an earlier request)."""
    return _role_value(user)


def _resolve_assisted_principal(token: str, db: Session, request: Optional[Request] = None):
    """Validate a SafeGuard assisted-access token and build its principal.

    Every gate that matters lives here, not in the endpoint that happens to
    use it: the session must exist, be un-ended, un-expired, and match the
    token's own organization binding; the requesting Super Admin must still
    be active. Failing any check is an unauthorized error — no fallback.
    """
    from app.modules.assisted_access.models import AssistedAccessSession
    from app.modules.auth.models import User

    payload = decode_assisted_access_token(token)
    if payload is None:
        raise UnauthorizedException("Invalid or expired token. Please log in again.")

    session_id = payload.get("assisted_access_session_id")
    user_id = payload.get("user_id")
    if session_id is None or user_id is None:
        raise UnauthorizedException("Token is missing assisted-access session information.")

    session = db.query(AssistedAccessSession).filter(AssistedAccessSession.id == session_id).first()
    if session is None:
        raise UnauthorizedException("Assisted access session not found.")
    if getattr(session, "approval_status", "APPROVED") != "APPROVED":
        raise UnauthorizedException("This assisted access session has not been approved.")
    if session.ended_at is not None:
        raise UnauthorizedException("This assisted access session has ended.")
    if session.expires_at <= datetime.utcnow():
        raise UnauthorizedException("This assisted access session has expired.")

    # Defense in depth: the token's org claim must equal the session's org.
    if payload.get("organization_id") != session.organization_id:
        raise UnauthorizedException("Assisted access token does not match its session.")

    sa = db.query(User).filter(User.id == session.requested_by_user_id).first()
    if sa is None or not sa.is_active:
        raise UnauthorizedException("The requesting Super Admin is no longer active.")

    if request is not None:
        _record_assisted_intent(db, session, request)

    return AssistedAccessPrincipal(
        id=sa.id,
        email=sa.email,
        first_name=sa.first_name,
        last_name=sa.last_name,
        phone=getattr(sa, "phone", None),
        role=ROLE_ASSISTED_ACCESS,
        organization_id=session.organization_id,
        assisted_access_session=session,
    )


def _record_assisted_intent(db: Session, session, request: Request) -> None:
    """G5 F-4 (fail closed): before any endpoint runs under an assisted-access
    token, commit an ORG_API_CALL_STARTED audit row on its own session. If it
    cannot be written, the request is refused (503) — no assisted action
    happens without an audit record. The post-response ORG_API_CALL row
    (assisted_access/audit.py) carries this row's id as `intent_id`; a start
    with no completion raises a Super Admin security alert."""
    import logging

    from sqlalchemy.orm import Session as _Session

    from app.modules.assisted_access.audit import redact
    from app.modules.assisted_access.models import AssistedAccessAuditEvent

    if getattr(request.state, "assisted_intent_id", None):
        return  # already recorded for this request
    audit_db = _Session(bind=db.get_bind())
    try:
        event = AssistedAccessAuditEvent(
            assisted_access_session_id=session.id,
            organization_id=session.organization_id,
            actor_user_id=session.requested_by_user_id,
            event_type="ORG_API_CALL_STARTED",
            method=request.method,
            path=redact(request.url.path)[:300],
            payload={"query": redact(request.url.query), "assisting": True},
        )
        audit_db.add(event)
        audit_db.commit()
        request.state.assisted_intent_id = event.id
    except Exception:  # noqa: BLE001
        audit_db.rollback()
        logging.getLogger("zoiko_payroll.assisted_access.audit").exception(
            "[assisted-access] intent audit write failed - request refused (F-4 fail closed)")
        raise ZoikoException(503, "ASSISTED_AUDIT_UNAVAILABLE",
                             "Assisted access is unavailable: the audit record could not be written. Nothing was changed.")
    finally:
        audit_db.close()


def _resolve_access_user(db: Session, payload: dict):
    """Look up and validate the User behind a normal access token."""
    from app.modules.auth.service import is_token_revoked

    if is_token_revoked(db, payload.get("jti")):
        raise UnauthorizedException("You have been logged out. Please log in again.")

    user_id = payload.get("user_id")
    if user_id is None:
        raise UnauthorizedException("Token is missing user information.")

    from app.modules.auth.models import User

    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise UnauthorizedException("User account not found. Please log in again.")
    if not user.is_active:
        raise UnauthorizedException("Your account is disabled. Contact your administrator.")

    # Reject tokens issued for a different role/org than the DB currently
    # holds — a role demotion or org transfer must invalidate stale sessions.
    jwt_role = payload.get("role")
    if jwt_role != _role_value(user):
        raise UnauthorizedException("Your role changed. Please log in again.")

    jwt_org_id = payload.get("organization_id")
    if jwt_org_id != user.organization_id:
        raise UnauthorizedException("Your organization assignment changed. Please log in again.")

    # A platform-role token must not carry an organization_id; a tenant
    # role must carry exactly the one it holds (checked above).
    if _role_value(user) in PLATFORM_ROLES and user.organization_id is not None:
        raise UnauthorizedException("Platform token is invalid.")

    # ZP-PRIV D: a temporary support user stops working the moment its
    # window passes, on every request - not only when the sweep runs.
    if getattr(user, "is_temporary", False):
        expires = getattr(user, "access_expires_at", None)
        if expires is None or expires <= datetime.utcnow():
            raise UnauthorizedException("This temporary support access has ended.")

    # ZP-PRIV B08: a role with mandatory MFA needs a token minted after a
    # second factor. A password-only token (or one from before MFA was
    # enforced) is refused.
    from app.modules.auth.mfa import mfa_required_for

    if mfa_required_for(user) and not payload.get("mfa_at"):
        raise ZoikoException(401, "MFA_REQUIRED", "Multi-factor authentication is required. Please sign in again.")

    return user


def _decode_required(token: str, db: Session):
    """Decode a bearer token. Returns (payload, is_assisted).

    A valid assisted-access token is NOT returned as a normal payload: it
    only flows through the org-scoped dependency below, so every endpoint
    that depends on plain get_current_user keeps normal-login semantics.
    """
    payload = decode_access_token(token)
    if payload is not None:
        return payload, False
    if decode_assisted_access_token(token) is not None:
        raise UnauthorizedException(
            "Assisted access has been replaced by Support Access. Request access from the Support Access page."
        )
    raise UnauthorizedException("Invalid or expired token. Please log in again.")


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    """Any authenticated, active user. Returns the User ORM row.

    Does NOT resolve assisted-access tokens — those are accepted only by
    get_current_org_scoped_principal (and the org gates built on it), so a
    SafeGuard session can never reach plain get_current_user endpoints that
    serialize or depend on full User ORM fields."""
    if token and token.startswith("zpmc_"):
        return _resolve_machine(token, db)
    payload, _is_assisted = _decode_required(token, db)
    return _resolve_access_user(db, payload)


def _resolve_machine(token: str, db: Session):
    """ZP-PRIV D06: a tenant-pinned machine credential. The PDP then limits
    it to its scopes' routes, read-only, inside its own organization."""
    from app.core.correlation import client_ip
    from app.modules.security.machine_clients import resolve

    return resolve(db, token, client_ip.get())


def get_current_org_scoped_principal(
    request: Request,
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    """The access principal for org-scoped endpoints: a User ORM row from a
    normal login token, re-validated against the database on every request.

    ZP-PRIV Part D retired SafeGuard assisted-access tokens: platform staff
    reach tenant data only through a JIT Support Access grant, whose
    temporary login is a normal (grant-bound) user. A legacy assisted token
    is refused outright."""
    if token and token.startswith("zpmc_"):
        return _resolve_machine(token, db)
    raw = decode_access_token(token)
    if raw is not None:
        return _resolve_access_user(db, raw)
    if decode_assisted_access_token(token) is not None:
        raise UnauthorizedException(
            "Assisted access has been replaced by Support Access. Request access from the Support Access page."
        )
    raise UnauthorizedException("Invalid or expired token. Please log in again.")


def get_current_super_admin(current_user=Depends(get_current_user)):
    """Only platform-level Super Admin. Bypasses all org scoping."""
    if _role_value(current_user) != ROLE_SUPER_ADMIN:
        raise ForbiddenException("This action requires Super Admin privileges.")
    if current_user.organization_id is not None:
        raise ForbiddenException("Super Admin must not belong to an organization.")
    return current_user


def get_current_org_admin(current_user=Depends(get_current_org_scoped_principal)):
    """Org-scoped admin: org_admin only. Platform roles (super_admin) are
    deliberately excluded (ZP-PRIV A05): a platform principal holds no tenant
    permission and must go through a JIT support grant to touch tenant data
    (whose temporary login is read-only and never an admin)."""
    role = _role_value(current_user)
    if role != ROLE_ORG_ADMIN:
        raise ForbiddenException(
            f"This action requires organization admin privileges. Your role: {role}"
        )
    return current_user


def get_current_payroll_operator(
    current_user=Depends(get_current_org_scoped_principal), request: Request = None
):
    """Org-scoped payroll operator: org_admin or payroll_admin. Platform roles
    (super_admin) are deliberately excluded (ZP-PRIV A05) - this gate replaces
    the old platform's get_current_org_admin for payroll ops.

    A temporary support user passes only for a GET/HEAD (2026-12-30, Support
    Access by module): the policy decision point has already allowed that
    read for the grant's organization and granted modules, and refused every
    write, export and other module. It never passes for any other method."""
    role = _role_value(current_user)
    if role == ROLE_SUPPORT_TEMP and request is not None and request.method in ("GET", "HEAD"):
        return current_user
    if role not in (ROLE_ORG_ADMIN, ROLE_PAYROLL_ADMIN):
        raise ForbiddenException(
            f"This action requires payroll operator privileges. Your role: {role}"
        )
    return current_user


def get_organization_id(current_user=Depends(get_current_user)) -> int:
    """Return the current user's organization_id.

    Super Admin MUST use get_super_admin_organization_id instead — using
    this helper with a super_admin token is blocked, because a Super Admin
    belongs to no single org.
    """
    role = _role_value(current_user)
    if role == ROLE_SUPER_ADMIN:
        raise ForbiddenException(
            "Super Admin must use get_super_admin_organization_id() to explicitly select an organization."
        )
    if current_user.organization_id is None:
        raise ForbiddenException("User is not associated with any organization.")
    return current_user.organization_id


def get_super_admin_organization_id(
    organization_id: int = None,
    current_user=Depends(get_current_user),
) -> int:
    """Super Admin must explicitly provide organization_id; non-super admins
    cannot use this helper."""
    role = _role_value(current_user)
    if role != ROLE_SUPER_ADMIN:
        raise ForbiddenException("Only Super Admin can use this dependency.")
    if organization_id is None:
        raise ForbiddenException(
            "Super Admin must provide an organization_id query parameter to access organization data."
        )
    return organization_id


def require_organization_access(
    target_organization_id: int,
    current_user=Depends(get_current_user),
) -> bool:
    """Super Admin may access any org; every other role is confined to its own
    organization_id. Cross-org attempts are rejected."""
    role = _role_value(current_user)
    if role == ROLE_SUPER_ADMIN:
        return True
    if current_user.organization_id != target_organization_id:
        raise ForbiddenException(
            f"Access denied: you can only access data from your own organization "
            f"(ID: {current_user.organization_id})."
        )
    return True




def _token_payload(token: str) -> dict:
    payload = decode_access_token(token)
    if payload is None:
        raise UnauthorizedException("Invalid or expired token. Please log in again.")
    return payload


def require_recent_mfa(
    token: str = Depends(oauth2_scheme),
    current_user=Depends(get_current_user),
):
    """ZP-PRIV B08 step-up: the caller passed a second factor within the last
    MFA_STEP_UP_MAX_AGE_SECONDS (the token's mfa_at claim, minted by
    /auth/mfa/challenge or /auth/mfa/step-up). 403 STEP_UP_REQUIRED tells the
    frontend to open the step-up dialog and retry."""
    import time

    from app.config import settings
    from app.modules.auth.mfa import enforcement_on

    if not enforcement_on():
        return current_user  # two-step verification switched off: no step-up
    mfa_at = _token_payload(token).get("mfa_at")
    if not mfa_at or time.time() - int(mfa_at) > settings.MFA_STEP_UP_MAX_AGE_SECONDS:
        raise ZoikoException(403, "STEP_UP_REQUIRED",
                             "Please confirm it is you with a fresh authentication code.")
    return current_user


def get_current_support_requester(current_user=Depends(get_current_user)):
    """Platform principals who may request JIT support access (ZP-PRIV D)."""
    if _role_value(current_user) not in (ROLE_SUPER_ADMIN, ROLE_SUPPORT_OPERATOR, ROLE_PLATFORM_SECURITY):
        raise ForbiddenException("This action requires a platform support role.")
    if current_user.organization_id is not None:
        raise ForbiddenException("Platform roles must not belong to an organization.")
    return current_user


def get_current_platform_security(current_user=Depends(get_current_user)):
    """platform_security only: Zoiko approvals, live sessions, revoke,
    break-glass and its reviews (ZP-PRIV D)."""
    if _role_value(current_user) != ROLE_PLATFORM_SECURITY:
        raise ForbiddenException("This action requires the Platform Security role.")
    if current_user.organization_id is not None:
        raise ForbiddenException("Platform roles must not belong to an organization.")
    return current_user


def get_current_security_reader(current_user=Depends(get_current_user)):
    """Who may read platform security data (security events, alerts,
    privileged inventory): super_admin and platform_security only, never a
    tenant or a support operator (ZP-PRIV E02 'restrict who can read')."""
    if _role_value(current_user) not in (ROLE_SUPER_ADMIN, ROLE_PLATFORM_SECURITY):
        raise ForbiddenException("This action requires the Super Admin or Platform Security role.")
    if current_user.organization_id is not None:
        raise ForbiddenException("Platform roles must not belong to an organization.")
    return current_user
