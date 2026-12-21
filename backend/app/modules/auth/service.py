"""
modules/auth/service.py
-----------------------
Auth business logic: login, org registration, action tokens (invite /
reset), change password, and org-admin user management.
"""

import hashlib
import inspect
import logging
import os
import secrets
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Callable, Optional

from fastapi import BackgroundTasks
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core import google_oauth
from app.core.code_generation import generate_employee_code, generate_organization_code
from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    ForbiddenException,
    NotFoundException,
    UnauthorizedException,
)
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
    hash_password,
    verify_password,
)
from app.modules.auth.models import (
    AuthEmailEvent,
    GooglePending,
    RevokedToken,
    SecurityActionPurpose,
    SecurityActionToken,
    User,
    UserRole,
)
from app.modules.auth.schemas import RegisterRequest, TrialRegisterRequest
from app.modules.organizations.models import Organization

logger = logging.getLogger("zoiko_payroll.auth")

TOKEN_TTL_HOURS = 24
INVALID_TOKEN_MESSAGE = "This link is no longer valid. Please request a new one."

# Governance: Zoiko Payroll Email Communications System v2.0.0 — template
# IAM-007 (Password reset requested, Class P1, family IAM).
RESET_TEMPLATE_ID = "IAM-007"
RESET_EVENT_TYPE = "identity.password_reset_requested"
# Same IAM-007 template, admin-initiated copy variant (Super Admin forced reset).
ADMIN_RESET_EVENT_TYPE = "identity.password_reset_admin_initiated"
# Governance: template IAM-002 (User invitation, Class P1, family IAM).
INVITE_TEMPLATE_ID = "IAM-002"
INVITE_EVENT_TYPE = "identity.invitation_created"
# Governance: template IAM-008 (Password changed notice, Class P1, family IAM).
PASSWORD_CHANGED_TEMPLATE_ID = "IAM-008"
PASSWORD_CHANGED_EVENT_TYPE = "identity.password_changed"
# Governance: the next four notices are NOT yet catalog-assigned. They
# previously cited IAM-009..IAM-012, but in the Email Communications System
# spec those IDs belong to MFA enrolled / MFA method changed / recovery codes
# regenerated / new sign-in (all unbuilt — MFA does not exist yet). Explicit
# placeholders until the spec owner allocates real IDs; never reuse the MFA
# IDs for these.
# Self-service password replacement notice (Class P1) — catalog ID pending.
PASSWORD_REPLACED_TEMPLATE_ID = "IAM-TBD-PWD-REPLACED"
PASSWORD_REPLACED_EVENT_TYPE = "identity.password_reset_self_service"
# Password reset completed notice (Class P1) — catalog ID pending.
RESET_COMPLETED_TEMPLATE_ID = "IAM-TBD-RESET-DONE"
RESET_COMPLETED_EVENT_TYPE = "identity.password_reset_completed"
# Role change notice (Class P1) — catalog ID pending.
ROLE_CHANGED_TEMPLATE_ID = "IAM-TBD-ROLE-CHANGED"
ROLE_CHANGED_EVENT_TYPE = "identity.role_changed"
# Account deactivation notice (Class P1) — catalog ID pending.
DEACTIVATED_TEMPLATE_ID = "IAM-TBD-DEACTIVATED"
DEACTIVATED_EVENT_TYPE = "identity.account_deactivated"
# Multi-organization: "you were added to another organization" notice (Class P1,
# no link) - catalog ID pending, same placeholder rule as above.
MEMBERSHIP_ADDED_TEMPLATE_ID = "IAM-TBD-ORG-ACCESS-ADDED"
MEMBERSHIP_ADDED_EVENT_TYPE = "identity.organization_access_added"
# Bump when the template copy or TTL changes materially (§04 idempotency key).
TOKEN_MATERIAL_VERSION = "v2"

# Human-readable role names for invitation copy (IAM-002 {{role_name}}).
ROLE_DISPLAY_LABELS = {
    UserRole.SUPER_ADMIN: "Platform Administrator",
    UserRole.ORG_ADMIN: "Organization Administrator",
    UserRole.PAYROLL_ADMIN: "Payroll Administrator",
}


# ── Token revocation (logout) ───────────────────────────────────────────────

def revoke_token(db: Session, jti: str, expires_at: datetime) -> None:
    """Records a token as revoked. `expires_at` is the token's own `exp`
    claim (already a datetime, decoded by jose) -- stored so the cleanup
    sweep (auth/scheduler.py) knows once the token would have expired
    naturally anyway, at which point the revocation row is dead weight.
    Idempotent: logging out twice with the same still-valid token is a
    no-op the second time, not an error."""
    if db.query(RevokedToken).filter(RevokedToken.jti == jti).first() is not None:
        return
    db.add(RevokedToken(jti=jti, expires_at=expires_at))
    db.commit()


def is_token_revoked(db: Session, jti: Optional[str]) -> bool:
    if not jti:
        return False
    return db.query(RevokedToken).filter(RevokedToken.jti == jti).first() is not None


def run_revoked_token_cleanup_sweep(db: Session) -> dict:
    """Deletes revoked_tokens rows whose own expires_at has passed -- once
    a token would have expired naturally, its revocation record has
    nothing left to guard against. Called on a timer by
    auth/scheduler.py, mirroring modules/billing/trial_lifecycle.py's
    run_trial_expiry_sweep."""
    deleted = (
        db.query(RevokedToken)
        .filter(RevokedToken.expires_at <= datetime.utcnow())
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"deleted": deleted}


def logout_user(db: Session, access_token: str, refresh_token: Optional[str] = None, *, user=None, request=None) -> None:
    """Revokes the access token that authenticated this request, and the
    refresh token too if the caller sends one (frontend's choice -- a
    refresh token that's never presented here simply expires naturally
    at its own exp, same as before this feature existed)."""
    access_payload = decode_access_token(access_token)
    if access_payload and access_payload.get("jti"):
        revoke_token(db, access_payload["jti"], datetime.utcfromtimestamp(access_payload["exp"]))

    if refresh_token:
        refresh_payload = decode_refresh_token(refresh_token)
        if refresh_payload and refresh_payload.get("jti"):
            revoke_token(db, refresh_payload["jti"], datetime.utcfromtimestamp(refresh_payload["exp"]))
            from app.modules.auth.models import RefreshTokenRecord

            record = (db.query(RefreshTokenRecord)
                      .filter(RefreshTokenRecord.jti == refresh_payload["jti"]).first())
            if record is not None:
                _revoke_family(db, record.family_id, "LOGOUT")

    # ZP-PRIV D.1 step 7: an operator logging out of their admin account
    # ends their live support grant (and its temporary login) immediately.
    if user is not None:
        from app.modules.support_access.service import end_grants_on_logout

        end_grants_on_logout(db, user, request=request)

    from app.modules.auth import audit as auth_audit

    auth_audit.record(db, auth_audit.LOGOUT, user=user, request=request)


# ── Action tokens (invite / password reset) ────────────────────────────────

def _token_hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _action_link(purpose: SecurityActionPurpose, raw_token: str, base_url: Optional[str] = None) -> str:
    """Reset links open the React app's /reset-password page (which calls the
    JSON API). Invite links open the backend-hosted claim page that issues a
    one-time temporary password. NOTE: routers are mounted under "/api" in
    main.py, so backend URLs must include that prefix."""
    from app.config import settings

    # §07 secure-action: opaque random token only — no email/user_id or any
    # readable data in the query string.
    query = f"token={raw_token}"
    if purpose == SecurityActionPurpose.INVITE:
        api_base = os.environ.get("API_BASE_URL", "http://localhost:8000").rstrip("/")
        return f"{api_base}/api/auth/accept-invite?{query}"
    # Explicit config wins; then the SPA origin the request came from (already
    # validated against the CORS allowlist by the router); then FRONTEND_URL.
    base = (os.environ.get("ACTION_BASE_URL", "").rstrip("/")
            or (base_url or "").rstrip("/")
            or settings.FRONTEND_URL.rstrip("/"))
    return f"{base}/reset-password?{query}"


def _format_expiry_local(expires_at: datetime) -> str:
    """Absolute expiry rendered with a named time zone (§10 copy standard).
    Never a relative 'in N hours' string."""
    return f"{expires_at.strftime('%d %B %Y at %H:%M')} UTC"


def _reference_id(raw_token: str, prefix: str = "ZK", suffix: str = "SEC") -> str:
    """Short non-secret reference for support conversations. Derived from the
    token hash prefix — reveals nothing about the token itself."""
    return f"{prefix}-{int(_token_hash(raw_token)[:8], 16) % 10000:04d}-{suffix}"


def _idempotency_key(organization_id, event_type: str, email: str, template_id: str) -> str:
    """§04 idempotency key: tenant | event | recipient | template | material
    version. Delegates to the platform-wide format in communications so auth
    and every other module produce identical keys."""
    from app.modules.communications.service import idempotency_key

    return idempotency_key(organization_id, event_type, email, template_id)


# ── Persisted email audit + structural idempotency (Part 1) ────────────────

# Every auth-module email send goes through _dispatch_email_guarded, which
# enforces the record-of-truth contract:
#   1. INSERT a row into auth_email_events (outcome="pending") BEFORE any SMTP
#      call — the UNIQUE constraint on idempotency_key is the double-send guard.
#   2. If a row for the same idempotency_key already exists (double-click /
#      retried request), persist a skipped_duplicate row and do NOT send.
#   3. Send (via communications.queue_email, which also writes the
#      platform-wide communication_events row and retries transient SMTP
#      failures), then UPDATE that row's outcome from the real result.
# The old log-only "email_audit" lines are gone: the tables are the record of
# truth.

def _token_link_idempotency_key(base_key: str, raw_token: str) -> str:
    """Token-link flows (reset request / invite-resend) must be able to send
    again on every legitimate request: each request mints a fresh superseding
    token and only the latest email carries a live link — a strict unique on
    the base key would serve stale links. Appending the fresh token's hash
    prefix gives every attempt its own row while a literal replayed attempt
    still hits the UNIQUE constraint."""
    return f"{base_key}|{_token_hash(raw_token)[:12]}"


def _claim_audit_row(
    db: Session,
    *,
    event_type: str,
    template_id: str,
    recipient_email: str,
    idempotency_key: str,
    user_id=None,
    organization_id=None,
    actor_user_id=None,
):
    """INSERT the pending audit row — the dedup gate. Returns the row, or None
    when the idempotency_key already exists (duplicate request: do not send)."""
    existing = db.query(AuthEmailEvent).filter(
        AuthEmailEvent.idempotency_key == idempotency_key
    ).first()
    if existing is not None:
        return None
    row = AuthEmailEvent(
        event_type=event_type,
        template_id=template_id,
        recipient_email=recipient_email,
        user_id=user_id,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        idempotency_key=idempotency_key,
        outcome="pending",
    )
    db.add(row)
    try:
        db.flush()
        db.commit()
        return row
    except IntegrityError:
        # A concurrent request won the race for this key — treat as duplicate.
        db.rollback()
        return None


def _record_duplicate(
    db: Session,
    *,
    event_type: str,
    template_id: str,
    recipient_email: str,
    idempotency_key: str,
    user_id=None,
    organization_id=None,
    actor_user_id=None,
) -> None:
    """Persist a suppressed attempt as its own skipped_duplicate row. The
    original send keeps its outcome='sent' row; each duplicate gets a distinct
    suffix key so it audibly records the attempt without touching the sent row."""
    dup_key = f"{idempotency_key}#dup:{uuid.uuid4().hex[:8]}"
    db.add(AuthEmailEvent(
        event_type=event_type,
        template_id=template_id,
        recipient_email=recipient_email,
        user_id=user_id,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        idempotency_key=dup_key,
        outcome="skipped_duplicate",
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()


def _update_audit_outcome(
    db: Session,
    row,
    outcome: str,
    provider_response: Optional[str] = None,
) -> None:
    db.query(AuthEmailEvent).filter(AuthEmailEvent.id == row.id).update(
        {"outcome": outcome, "provider_response": provider_response},
        synchronize_session=False,
    )
    try:
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.error("[email] Failed to persist audit outcome for id=%s: %s", row.id, exc)


def _user_snapshot(user):
    """Plain-value copy of the User fields the notice senders read. Sends may
    run in a BackgroundTasks task after the request session is closed, where
    touching an expired attribute on the live ORM object would raise."""
    if user is None:
        return None
    return SimpleNamespace(
        id=getattr(user, "id", None),
        email=getattr(user, "email", None),
        first_name=getattr(user, "first_name", None),
        last_name=getattr(user, "last_name", None),
        full_name=getattr(user, "full_name", None),
        organization_id=getattr(user, "organization_id", None),
        role=getattr(user, "role", None),
    )


def _send_and_mirror(auth_row_id: int, send: Callable, db: Session = None) -> bool:
    """communications send_fn for auth: performs the send (handing it the
    dispatcher's session) and mirrors the outcome onto the auth_email_events
    row claimed at request time. Exceptions propagate so the dispatcher can
    classify and retry them; a later successful retry overwrites 'failed'."""
    try:
        takes_db = len(inspect.signature(send).parameters) >= 1
    except (TypeError, ValueError):
        takes_db = False
    try:
        sent = send(db) if takes_db else send()
    except Exception as exc:  # noqa: BLE001
        _update_audit_outcome(db, SimpleNamespace(id=auth_row_id), "failed", f"{type(exc).__name__}: {exc}")
        raise
    outcome, detail = ("sent" if sent else "failed"), None
    if sent:
        # Mirror communications' honest outcome: a mock send (no SMTP host)
        # or a blocked one (test/local mode) did not reach the recipient.
        from app.modules.communications import service as communications
        from app.services import email_service

        disposition = (email_service.last_send_disposition() or {}).get("disposition")
        if disposition in communications._NOT_DELIVERED_REASONS:
            outcome, detail = communications.OUTCOME_NOT_DELIVERED, communications._NOT_DELIVERED_REASONS[disposition]
    _update_audit_outcome(db, SimpleNamespace(id=auth_row_id), outcome, detail)
    return sent


def _dispatch_email_guarded(
    db: Session,
    *,
    event_type: str,
    template_id: str,
    recipient_email: str,
    idempotency_key: str,
    send: Callable[..., bool],
    user_id=None,
    organization_id=None,
    actor_user_id=None,
) -> bool:
    """Part 1.2 contract for a single auth email, now layered on the shared
    communications dispatcher:
      - the auth_email_events row is still claimed synchronously (the
        historical dedup gate + record for this module), then
      - the send itself goes through communications.queue_email, which writes
        the platform-wide communication_events row, retries transient SMTP
        failures, and runs after the HTTP response when called in a request.
    `send` receives the session to use (`lambda db: ...`) — it must not close
    over live ORM objects (see _user_snapshot).

    Returns True when the send delivered, was queued, or was deliberately
    skipped as a duplicate; False only on a real inline send failure."""
    from app.modules.communications import service as communications

    row = _claim_audit_row(
        db,
        event_type=event_type,
        template_id=template_id,
        recipient_email=recipient_email,
        idempotency_key=idempotency_key,
        user_id=user_id,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
    )
    if row is None:
        _record_duplicate(
            db,
            event_type=event_type,
            template_id=template_id,
            recipient_email=recipient_email,
            idempotency_key=idempotency_key,
            user_id=user_id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
        )
        communications.record_skipped_duplicate(
            db,
            module="auth",
            event_type=event_type,
            template_id=template_id,
            recipient_email=recipient_email,
            idempotency_key=idempotency_key,
            recipient_user_id=user_id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
        )
        return True
    result = communications.queue_email(
        "auth", event_type, template_id, recipient_email, idempotency_key,
        _send_and_mirror, row.id, send,
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        recipient_user_id=user_id,
        db=db,
    )
    return True if result is None else result


def _supersede_active_tokens(db: Session, email: str, purpose) -> int:
    """§04 supersession: invalidate every still-live (unused, unexpired,
    un-superseded) token for this email+purpose before issuing a new one, so
    at most one valid link is ever outstanding."""
    from sqlalchemy import text

    result = db.execute(
        text(
            """
            UPDATE security_action_tokens
            SET superseded_at = CURRENT_TIMESTAMP
            WHERE email = :email
              AND purpose = :purpose
              AND used_at IS NULL
              AND superseded_at IS NULL
              AND expires_at > :now
            """
        ),
        {"email": email, "purpose": purpose.name, "now": datetime.utcnow()},
    )
    return result.rowcount or 0


def _issue_action_token(
    db: Session,
    email: str,
    organization_id,
    purpose,
    idempotency_key: Optional[str] = None,
) -> tuple[str, datetime]:
    superseded = _supersede_active_tokens(db, email, purpose)
    if superseded:
        logger.info(
            "identity_audit event=%s recipient=%s purpose=%s superseded_tokens=%d",
            RESET_EVENT_TYPE if purpose == SecurityActionPurpose.RESET else INVITE_EVENT_TYPE,
            email,
            purpose.name,
            superseded,
        )
    raw_token = secrets.token_urlsafe(32)
    expires_at = datetime.utcnow() + timedelta(hours=TOKEN_TTL_HOURS)
    db.add(SecurityActionToken(
        email=email,
        organization_id=organization_id,
        purpose=purpose,
        token_hash=_token_hash(raw_token),
        expires_at=expires_at,
        idempotency_key=idempotency_key,
    ))
    db.flush()
    return raw_token, expires_at


def _consume_action_token(db: Session, raw_token: str, purpose) -> Optional[dict]:
    """Atomically consume a single-use token (UPDATE ... RETURNING). Returns
    {"email":..., "organization_id":...} or None for every invalid state.
    Click-time state (used/expired/superseded) is rechecked here."""
    from sqlalchemy import text

    row = db.execute(
        text(
            """
            UPDATE security_action_tokens
            SET used_at = CURRENT_TIMESTAMP
            WHERE token_hash = :hash
              AND purpose = :purpose
              AND used_at IS NULL
              AND superseded_at IS NULL
              AND expires_at > :now
            RETURNING email, organization_id
            """
        ),
        {"hash": _token_hash(raw_token), "purpose": purpose.name, "now": datetime.utcnow()},
    ).fetchone()
    if row is None:
        return None
    return {"email": row[0], "organization_id": row[1]}


def validate_action_token(db: Session, raw_token: str, purpose) -> Optional[dict]:
    from sqlalchemy import text

    row = db.execute(
        text("SELECT email, organization_id, expires_at, used_at, purpose, superseded_at FROM security_action_tokens WHERE token_hash = :hash"),
        {"hash": _token_hash(raw_token)},
    ).fetchone()
    if row is None:
        return None
    email, organization_id, expires_at, used_at, purpose_stored, superseded_at = row
    # Raw SQL on SQLite yields naive datetimes as strings; normalise so the
    # expiry comparison works identically on Postgres and SQLite.
    if isinstance(expires_at, str):
        try:
            expires_at = datetime.fromisoformat(expires_at)
        except ValueError:
            return None
    if (
        used_at is not None
        or superseded_at is not None
        or purpose_stored != purpose.name
        or expires_at <= datetime.utcnow()
    ):
        return None
    return {"token": raw_token, "email": email, "organization_id": organization_id}


def claim_invitation(db: Session, raw_token: str) -> Optional[tuple[User, str]]:
    """One-click invite acceptance (IAM-002): atomically consume the token,
    generate a one-time temporary password for the invited user, mark the
    account active + claimed. Returns (user, temp_password) or None for every
    invalid state. The temporary password is returned exactly once and never
    stored in plaintext."""
    consumed = _consume_action_token(db, raw_token, SecurityActionPurpose.INVITE)
    if consumed is None:
        return None

    from app.modules.auth import memberships

    user = memberships.row_for_action_token(db, consumed["email"], consumed["organization_id"])
    # §06 accept-time re-resolution: claimed (verified) or deactivated
    # accounts can never be taken over by replaying a still-live link. With
    # multi-organization sign-in "claimed" means ANY row of the person: an
    # invite link never replaces the password of someone already set up.
    if user is None or not user.is_active or memberships.person_has_claimed_account(db, user):
        db.rollback()
        return None

    temp_password = secrets.token_urlsafe(12)
    memberships.set_password_for_person(db, user, hash_password(temp_password), mark_verified=True)
    user.is_active = True
    db.commit()
    db.refresh(user)
    logger.info(
        "identity_audit event=identity.invitation_accepted recipient=%s user_id=%s organization_id=%s",
        user.email,
        user.id,
        user.organization_id,
    )
    return user, temp_password


def complete_action_token(db: Session, raw_token: str, purpose, new_password: str) -> dict:
    consumed = _consume_action_token(db, raw_token, purpose)
    if consumed is None:
        raise BadRequestException(INVALID_TOKEN_MESSAGE)

    from app.modules.auth import memberships

    user = memberships.row_for_action_token(db, consumed["email"], consumed["organization_id"])
    # §06 recipient resolution: re-check existence AND active state at the
    # moment the password is set, not only at request time.
    if user is None or not user.is_active:
        raise BadRequestException(INVALID_TOKEN_MESSAGE)
    # §06 invite claim-guard: a claimed (already set-up) account can never be
    # taken over by replaying a still-circulating invite link - for a person
    # with several organizations, "claimed" means any of their rows.
    if purpose == SecurityActionPurpose.INVITE and memberships.person_has_claimed_account(db, user):
        raise BadRequestException(INVALID_TOKEN_MESSAGE)

    # The link was emailed to the person, so it sets the PERSON's password
    # (every organization row of that email), never only one row.
    memberships.set_password_for_person(db, user, hash_password(new_password),
                                        mark_verified=purpose == SecurityActionPurpose.INVITE)
    user.is_active = True
    db.commit()
    db.refresh(user)
    from app.modules.auth import audit as auth_audit

    auth_audit.record(db, auth_audit.PASSWORD_RESET if purpose == SecurityActionPurpose.RESET
                      else auth_audit.INVITATION_ACCEPTED, user=user)
    logger.info(
        "identity_audit event=%s recipient=%s user_id=%s",
        "identity.password_reset_completed" if purpose == SecurityActionPurpose.RESET
        else "identity.invitation_accepted",
        user.email,
        user.id,
    )
    if purpose == SecurityActionPurpose.RESET:
        # Reset-completed notice (catalog ID pending): confirm the reset to the account owner right after the
        # identity_audit line above. Notice only — no link.
        _dispatch_email_guarded(
            db,
            event_type=RESET_COMPLETED_EVENT_TYPE,
            template_id=RESET_COMPLETED_TEMPLATE_ID,
            recipient_email=user.email,
            user_id=user.id,
            organization_id=user.organization_id,
            actor_user_id=None,
            idempotency_key=_idempotency_key(
                user.organization_id, RESET_COMPLETED_EVENT_TYPE, user.email, RESET_COMPLETED_TEMPLATE_ID,
            ),
            send=lambda db, _u=_user_snapshot(user): _send_password_reset_completed_email(db, _u),
        )
    return {"message": "Password set successfully. You can now sign in."}


# ── Sessions (ZP-PRIV B08) ──────────────────────────────────────────────────

TEMPORARY_ACCESS_ENDED_MESSAGE = "This temporary support access has ended."


def _role_str(user) -> str:
    role = getattr(user, "role", "") or ""
    return role.value if hasattr(role, "value") else str(role)


def is_privileged(user) -> bool:
    from app.modules.auth.mfa import MFA_REQUIRED_ROLES

    return _role_str(user) in MFA_REQUIRED_ROLES


def temporary_access_ended(user) -> bool:
    """A temporary support user whose window has passed (or was never set)."""
    if not getattr(user, "is_temporary", False):
        return False
    expires = getattr(user, "access_expires_at", None)
    return expires is None or expires <= datetime.utcnow()


def _client_fingerprint(request) -> Optional[str]:
    if request is None:
        return None
    from app.core.correlation import extract_client_ip
    host = extract_client_ip(request) or ""
    agent = request.headers.get("user-agent", "") if hasattr(request, "headers") else ""
    # Subnet-level IP stability (/24 for IPv4, /48 for IPv6) to avoid edge proxy / mobile tower IP jitter
    ip_prefix = ""
    if host:
        if "." in host:
            ip_prefix = ".".join(host.split(".")[:3])
        elif ":" in host:
            ip_prefix = ":".join(host.split(":")[:3])
        else:
            ip_prefix = host
    ua_hash = hashlib.sha256(agent.encode("utf-8")).hexdigest()[:24]
    ip_hash = hashlib.sha256(ip_prefix.encode("utf-8")).hexdigest()[:24]
    return f"{ua_hash}:{ip_hash}"


def _access_lifetime(user) -> timedelta:
    minutes = (settings.PRIVILEGED_ACCESS_TOKEN_EXPIRE_MINUTES if is_privileged(user)
               else settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    lifetime = timedelta(minutes=minutes)
    if getattr(user, "is_temporary", False) and user.access_expires_at is not None:
        # A temporary support token never outlives the grant window.
        remaining = user.access_expires_at - datetime.utcnow()
        lifetime = max(min(lifetime, remaining), timedelta(seconds=1))
    return lifetime


def refresh_idle_timeout_seconds(user) -> Optional[int]:
    """How long a privileged session may go without a refresh before
    refresh_user_token demands a fresh sign-in (PRIVILEGED_REFRESH_IDLE_MINUTES).
    Sent with every session so the client can warn the user before the
    deadline instead of silently signing them out. None = no idle limit."""
    if not is_privileged(user):
        return None
    return int(settings.PRIVILEGED_REFRESH_IDLE_MINUTES) * 60


def _claims(user, mfa_at: Optional[int]) -> dict:
    claims = {
        "sub": user.email,
        "role": user.role.value,
        "user_id": user.id,
        "organization_id": user.organization_id,
    }
    if mfa_at:
        claims["mfa_at"] = int(mfa_at)
    return claims


def issue_access_token(user, mfa_at: Optional[int] = None) -> str:
    return create_access_token(data=_claims(user, mfa_at), expires_delta=_access_lifetime(user))


def issue_session(db: Session, user, request=None, *, mfa_at: Optional[int] = None,
                  family_id: Optional[str] = None) -> dict:
    """Access token + a rotating refresh token recorded for reuse detection."""
    import secrets as _secrets

    from app.core.security import decode_refresh_token
    from app.modules.auth.models import RefreshTokenRecord

    refresh_token = create_refresh_token(data=_claims(user, mfa_at))
    payload = decode_refresh_token(refresh_token)
    expires_at = datetime.utcfromtimestamp(payload["exp"])
    if getattr(user, "is_temporary", False) and user.access_expires_at is not None:
        expires_at = min(expires_at, user.access_expires_at)
    db.add(RefreshTokenRecord(
        jti=payload["jti"], family_id=family_id or _secrets.token_hex(16), user_id=user.id,
        expires_at=expires_at, client_fingerprint=_client_fingerprint(request), mfa_at=mfa_at,
    ))
    db.commit()
    return {
        "access_token": issue_access_token(user, mfa_at),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": user,
        "refresh_idle_timeout_seconds": refresh_idle_timeout_seconds(user),
    }


def _revoke_family(db: Session, family_id: str, reason: str) -> None:
    from app.modules.auth.models import RefreshTokenRecord

    now = datetime.utcnow()
    (db.query(RefreshTokenRecord)
     .filter(RefreshTokenRecord.family_id == family_id, RefreshTokenRecord.revoked_at.is_(None))
     .update({RefreshTokenRecord.revoked_at: now, RefreshTokenRecord.revoke_reason: reason[:40]},
             synchronize_session=False))
    db.commit()


def revoke_user_sessions(db: Session, user_id: int, reason: str) -> None:
    """End every refresh family of a user (role/org change, deactivation,
    temporary access ending). Access tokens die on their own per-request
    DB check; this stops new ones being minted."""
    from app.modules.auth.models import RefreshTokenRecord

    now = datetime.utcnow()
    (db.query(RefreshTokenRecord)
     .filter(RefreshTokenRecord.user_id == user_id, RefreshTokenRecord.revoked_at.is_(None))
     .update({RefreshTokenRecord.revoked_at: now, RefreshTokenRecord.revoke_reason: reason[:40]},
             synchronize_session=False))
    db.commit()


def _post_registration_session(db: Session, admin) -> dict:
    """A new organization admin must set up MFA before the first session
    (ZP-PRIV B08): registration returns the same enrolment step as login."""
    from app.core.security import MFA_ENROLL_TOKEN_TYPE, create_mfa_token
    from app.modules.auth import mfa

    if mfa.mfa_required_for(admin):
        return {"mfa_enrollment_required": True,
                "mfa_token": create_mfa_token(admin.id, MFA_ENROLL_TOKEN_TYPE),
                "user": admin}
    return issue_session(db, admin)


# ── Login ───────────────────────────────────────────────────────────────────

def login_user(db: Session, email: str, password: str, request=None) -> dict:
    from app.modules.auth import audit as auth_audit
    from app.modules.auth import memberships

    if memberships.enabled():
        # Multi-organization: the password proves the PERSON; with more than one
        # organization they choose which one to open (selection token, single use).
        rows = memberships.password_login_rows(db, email)
        if len(rows) > 1:
            matched = memberships.rows_matching_password(rows, password)
            if not matched:
                auth_audit.record(db, auth_audit.LOGIN_FAILED, user=rows[0], request=request, reason="BAD_PASSWORD")
                raise UnauthorizedException("Invalid email or password.")
            choices = memberships.selectable_rows(db, matched)
            if len(choices) > 1:
                return memberships.selection_response(db, rows[0].identity_id, choices, request=request)
            # One organization (or none) can be opened: the usual checks below say why not.
            return finish_sign_in(db, choices[0] if choices else matched[0], request)
        user = rows[0] if rows else None
    else:
        user = db.query(User).filter(User.email == email).first()
    if user is None:
        auth_audit.record(db, auth_audit.LOGIN_FAILED, email=email, request=request, reason="UNKNOWN_EMAIL")
        raise UnauthorizedException("Invalid email or password.")
    if not verify_password(password, user.hashed_password):
        auth_audit.record(db, auth_audit.LOGIN_FAILED, user=user, request=request, reason="BAD_PASSWORD")
        raise UnauthorizedException("Invalid email or password.")
    return finish_sign_in(db, user, request)


def finish_sign_in(db: Session, user, request=None) -> dict:
    """After the first factor proved ``user`` (password, or an organization
    chosen with a selection token): account and organization checks, then the
    second factor or a session. Same rules for every way in."""
    from app.core.security import MFA_CHALLENGE_TOKEN_TYPE, MFA_ENROLL_TOKEN_TYPE, create_mfa_token
    from app.modules.auth import audit as auth_audit
    from app.modules.auth import mfa

    if user.organization_id:
        org = db.query(Organization).filter(Organization.id == user.organization_id).first()
        if org is not None and not org.is_active:
            auth_audit.record(db, auth_audit.LOGIN_FAILED, user=user, request=request, reason="ORGANIZATION_SUSPENDED")
            raise UnauthorizedException(
                "Your organization has been suspended. Please contact support."
            )

    if temporary_access_ended(user):
        auth_audit.record(db, auth_audit.TEMPORARY_ACCESS_ENDED, user=user, request=request, reason="LOGIN")
        raise UnauthorizedException(TEMPORARY_ACCESS_ENDED_MESSAGE)

    if not user.is_active:
        auth_audit.record(db, auth_audit.ACCOUNT_INACTIVE, user=user, request=request, reason="ACCOUNT_DEACTIVATED")
        raise UnauthorizedException("Your account has been deactivated.")

    # ZP-PRIV B08: with MFA_ENFORCEMENT=enforce a password alone never yields
    # a session for an MFA user. Off (the default): password sign-in only.
    if mfa.enforcement_on() and mfa.is_enrolled(db, user):
        auth_audit.record(db, auth_audit.MFA_CHALLENGE_ISSUED, user=user, request=request)
        return {"mfa_required": True, "mfa_token": create_mfa_token(user.id, MFA_CHALLENGE_TOKEN_TYPE)}
    if mfa.mfa_required_for(user):
        auth_audit.record(db, auth_audit.MFA_CHALLENGE_ISSUED, user=user, request=request, reason="ENROLL")
        return {"mfa_enrollment_required": True, "mfa_token": create_mfa_token(user.id, MFA_ENROLL_TOKEN_TYPE)}

    auth_audit.record(db, auth_audit.LOGIN_SUCCESS, user=user, request=request, required=True)
    logger.info("User %s (%s) logged in", user.email, user.role.value)
    return issue_session(db, user, request)


# ── Google Sign-In ─────────────────────────────────────────────────────

GOOGLE_PENDING_TTL_MINUTES = 10


def _google_tokens(code: str) -> dict:
    """Exchange an authorization code for Google OAuth tokens."""
    data = {
        "code": code,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "grant_type": "authorization_code",
    }
    resp = google_oauth.exchange_code(settings.GOOGLE_TOKEN_URL, data)
    if resp.status_code >= 400:
        logger.warning("Google token exchange failed: %s", resp.text[:200])
        raise UnauthorizedException("Google sign-in failed. Please try again.")
    return resp.json()


def _google_userinfo(access_token: str) -> dict:
    """Fetch the authenticated user's profile from Google."""
    resp = google_oauth.fetch_userinfo(settings.GOOGLE_USERINFO_URL, access_token)
    if resp.status_code >= 400:
        logger.warning("Google userinfo fetch failed: %s", resp.text[:200])
        raise UnauthorizedException("Google sign-in failed. Please try again.")
    return resp.json()


def _find_google_user(db: Session, profile: dict):
    """Find an existing Zoiko user for a Google profile (never creates).

    Matching priority:
      1. existing user with the same google_id (re-sign in)
      2. existing user with the same verified email (link accounts)
    Returns None when there is no Zoiko account for this Google identity."""
    google_id = profile["id"]
    email = profile.get("email")

    user = db.query(User).filter(User.google_id == google_id).first()
    if user is not None:
        return user

    if email:
        # Case-insensitive: Google returns the address lower-cased, while an
        # account may have been registered as "Name@Company.com".
        user = db.query(User).filter(func.lower(User.email) == email.strip().lower()).first()
        if user is not None:
            # Link the Google identity to this existing email account. A
            # password account stays a password account (both sign-ins work).
            if not user.google_id:
                user.google_id = google_id
                if not user.hashed_password:
                    user.auth_provider = "google"
            user.avatar_url = profile.get("picture")
            db.commit()
            db.refresh(user)
            return user

    return None


def _create_google_pending(db: Session, profile: dict, mode: str) -> str:
    """Store the Google profile under a single-use token so the registration
    page can pre-fill the form and finish org signup. Token lives 10 minutes."""
    from datetime import timedelta

    token = secrets.token_urlsafe(32)
    expires_at = datetime.utcnow() + timedelta(minutes=GOOGLE_PENDING_TTL_MINUTES)
    db.add(GooglePending(
        token=token,
        email=profile.get("email"),
        google_id=profile["id"],
        given_name=profile.get("given_name"),
        family_name=profile.get("family_name"),
        picture=profile.get("picture"),
        mode=mode,
        expires_at=expires_at,
    ))
    db.commit()
    return token


def _consume_google_pending(db: Session, token: str):
    """Mark a pending Google registration as consumed and return its profile,
    or None when missing/expired/already consumed."""
    from datetime import datetime as _dt

    row = db.query(GooglePending).filter(GooglePending.token == token).first()
    if row is None:
        return None
    if row.consumed_at is not None or row.expires_at <= _dt.utcnow():
        return None
    row.consumed_at = _dt.utcnow()
    db.commit()
    return {
        "email": row.email,
        "google_id": row.google_id,
        "given_name": row.given_name,
        "family_name": row.family_name,
        "picture": row.picture,
        "mode": row.mode,
    }


def get_google_pending(db: Session, token: str):
    """Read a pending Google profile without consuming it. Returns the profile
    dict or None when missing/expired. The token is consumed only when the
    registration actually succeeds (see register_enterprise)."""
    from datetime import datetime as _dt

    row = db.query(GooglePending).filter(GooglePending.token == token).first()
    if row is None:
        return None
    if row.consumed_at is not None or row.expires_at <= _dt.utcnow():
        return None
    return {
        "email": row.email,
        "google_id": row.google_id,
        "given_name": row.given_name,
        "family_name": row.family_name,
        "picture": row.picture,
        "mode": row.mode,
    }


def consume_google_pending_by_google_id(db: Session, google_id: str) -> bool:
    """Consume the pending row tied to a Google id after a successful
    registration. Returns True when a row was consumed."""
    from datetime import datetime as _dt

    row = (
        db.query(GooglePending)
        .filter(GooglePending.google_id == google_id, GooglePending.consumed_at.is_(None))
        .first()
    )
    if row is None or row.expires_at <= _dt.utcnow():
        return False
    row.consumed_at = _dt.utcnow()
    db.commit()
    return True


def _profile_display(profile: dict) -> tuple[str, str]:
    first_name = (profile.get("given_name") or "").strip() or "Google"
    last_name = (profile.get("family_name") or "").strip() or "User"
    return first_name, last_name


def refuse_inactive_federated_user(db: Session, user, request=None) -> None:
    """The account checks every provider sign-in (Google, Microsoft, Apple)
    makes before a session or second factor: deactivated user, ended
    temporary access, suspended organization. Raises UnauthorizedException."""
    from app.modules.auth import audit as auth_audit

    if not user.is_active:
        auth_audit.record(db, auth_audit.ACCOUNT_INACTIVE, user=user, request=request, reason="ACCOUNT_DEACTIVATED")
        raise UnauthorizedException("Your account has been deactivated.")
    if temporary_access_ended(user):
        auth_audit.record(db, auth_audit.TEMPORARY_ACCESS_ENDED, user=user, request=request, reason="LOGIN")
        raise UnauthorizedException(TEMPORARY_ACCESS_ENDED_MESSAGE)
    if user.organization_id:
        org = db.query(Organization).filter(Organization.id == user.organization_id).first()
        if org is not None and not org.is_active:
            auth_audit.record(db, auth_audit.LOGIN_FAILED, user=user, request=request,
                              reason="ORGANIZATION_SUSPENDED")
            raise UnauthorizedException("Your organization has been suspended. Please contact support.")


def federated_session_or_mfa(db: Session, user, request=None, via: str = "Google") -> dict:
    """A provider is the first factor only (ZP-PRIV B08): the same second
    factor rule as password sign-in (login_user) applies. Returns the
    {"action": "mfa", ...} or {"action": "session", ...} result."""
    from app.core.security import MFA_CHALLENGE_TOKEN_TYPE, MFA_ENROLL_TOKEN_TYPE, create_mfa_token
    from app.modules.auth import audit as auth_audit
    from app.modules.auth import mfa

    if mfa.enforcement_on() and mfa.is_enrolled(db, user):
        auth_audit.record(db, auth_audit.MFA_CHALLENGE_ISSUED, user=user, request=request)
        return {"action": "mfa", "mfa_mode": "challenge",
                "mfa_token": create_mfa_token(user.id, MFA_CHALLENGE_TOKEN_TYPE)}
    if mfa.mfa_required_for(user):
        auth_audit.record(db, auth_audit.MFA_CHALLENGE_ISSUED, user=user, request=request, reason="ENROLL")
        return {"action": "mfa", "mfa_mode": "enroll",
                "mfa_token": create_mfa_token(user.id, MFA_ENROLL_TOKEN_TYPE)}

    auth_audit.record(db, auth_audit.LOGIN_SUCCESS, user=user, request=request, required=True)
    logger.info("User %s (%s) signed in via %s", user.email, user.role.value, via)
    return {"action": "session", "session": issue_session(db, user, request)}


def google_sign_in(db: Session, code: str, request=None, mode: str = "login") -> dict:
    """Full Google OAuth sign-in.

    ``mode`` is "login" (existing account → session) or "register" (no
    account yet → send to the registration page pre-filled with Google info).

    Returns one of:
      {"action": "session", "session": {...}}   — account exists, logged in
      {"action": "mfa", "mfa_token": str, "mfa_mode": "challenge"|"enroll"}
                                                — account exists, second factor
                                                  due (same policy as password)
      {"action": "pending", "token": str, ...}  — no account, needs signup
    """
    tokens = _google_tokens(code)
    profile = _google_userinfo(tokens["access_token"])
    email = profile.get("email")
    if not email or not profile.get("verified_email", False):
        raise UnauthorizedException("Google account email is not verified. Please use email/password sign-in.")

    user = _find_google_user(db, profile)
    if user is not None:
        from app.modules.auth import memberships

        user, choices = memberships.federated_pick(db, user)
        if choices:
            return memberships.federated_selection(db, user, choices, request, via="Google")
        refuse_inactive_federated_user(db, user, request)

        # Refresh Google-sourced names/avatar in case they changed.
        first_name, last_name = _profile_display(profile)
        if first_name:
            user.first_name = first_name
        if last_name:
            user.last_name = last_name
        user.avatar_url = profile.get("picture")
        db.commit()

        return federated_session_or_mfa(db, user, request, via="Google")

    # No Zoiko account for this Google identity → hold the profile and send
    # the user to the registration page to finish org signup.
    token = _create_google_pending(db, profile, mode)
    first_name, last_name = _profile_display(profile)
    logger.info("New Google identity needs registration (mode=%s)", mode)
    return {
        "action": "pending",
        "token": token,
        "email": email,
        "first_name": first_name,
        "last_name": last_name,
        "picture": profile.get("picture"),
        "mode": mode,
    }


def _redeem_mfa_token(db: Session, mfa_token: str, token_type: str):
    """The user behind a valid, unused MFA challenge/enrolment token. The
    token is single-use: its jti is revoked by the caller once redeemed."""
    from app.core.security import decode_mfa_token

    payload = decode_mfa_token(mfa_token or "", token_type)
    if payload is None or is_token_revoked(db, payload.get("jti")):
        raise UnauthorizedException("Your sign-in step has expired. Please sign in again.")
    user = db.query(User).filter(User.id == payload.get("user_id")).first()
    if user is None or not user.is_active or temporary_access_ended(user):
        raise UnauthorizedException("Your sign-in step has expired. Please sign in again.")
    return user, payload


def complete_mfa_challenge(db: Session, mfa_token: str, code: Optional[str], recovery_code: Optional[str],
                           request=None) -> dict:
    import time as _time

    from app.core.security import MFA_CHALLENGE_TOKEN_TYPE
    from app.modules.auth import audit as auth_audit
    from app.modules.auth import mfa

    user, payload = _redeem_mfa_token(db, mfa_token, MFA_CHALLENGE_TOKEN_TYPE)
    if not mfa.verify_second_factor(db, user, code=code, recovery_code=recovery_code, request=request):
        raise UnauthorizedException("That code is not valid. Please try again.")
    revoke_token(db, payload["jti"], datetime.utcfromtimestamp(payload["exp"]))
    auth_audit.record(db, auth_audit.MFA_VERIFIED, user=user, request=request)
    auth_audit.record(db, auth_audit.LOGIN_SUCCESS, user=user, request=request, required=True)
    return issue_session(db, user, request, mfa_at=int(_time.time()))


def begin_mfa_enrollment_at_login(db: Session, mfa_token: str) -> dict:
    from app.core.security import MFA_ENROLL_TOKEN_TYPE
    from app.modules.auth import mfa

    user, _ = _redeem_mfa_token(db, mfa_token, MFA_ENROLL_TOKEN_TYPE)
    return mfa.begin_enrollment(db, user)


def confirm_mfa_enrollment_at_login(db: Session, mfa_token: str, code: str, request=None) -> dict:
    import time as _time

    from app.core.security import MFA_ENROLL_TOKEN_TYPE
    from app.modules.auth import audit as auth_audit
    from app.modules.auth import mfa

    user, payload = _redeem_mfa_token(db, mfa_token, MFA_ENROLL_TOKEN_TYPE)
    codes = mfa.confirm_enrollment(db, user, code, request=request)
    revoke_token(db, payload["jti"], datetime.utcfromtimestamp(payload["exp"]))
    auth_audit.record(db, auth_audit.LOGIN_SUCCESS, user=user, request=request, required=True)
    session = issue_session(db, user, request, mfa_at=int(_time.time()))
    session["recovery_codes"] = codes
    return session


_REAUTH_MESSAGES = {
    "IDLE": (f"For your security, admin sessions end after {settings.PRIVILEGED_REFRESH_IDLE_MINUTES} minutes "
             "without activity. Please sign in again."),
    "NEW_DEVICE": ("For your security, please sign in again: this browser looks different from the one you "
                   "signed in with (for example after a browser update)."),
    "MFA_MISSING": "For your security, please sign in again with two-factor authentication.",
}
REUSE_MESSAGE = ("Please sign in again: this session was ended because an older copy of it was used "
                 "(for example a restored tab or a second browser window).")


def refresh_user_token(db: Session, refresh_token: str, request=None) -> dict:
    """Rotate a refresh token (ZP-PRIV B08).

    * revoked, unknown or already-used token -> 401; a reused token revokes
      its whole family (a stolen token being replayed);
    * role / organization changed since issue -> family revoked, 401;
    * temporary support access ended -> 401;
    * privileged role idle longer than PRIVILEGED_REFRESH_IDLE_MINUTES, or on
      a new client fingerprint -> family revoked, re-authentication required.
    The MFA time (mfa_at) is carried forward unchanged, so refreshing never
    refreshes a step-up."""
    from app.core.security import decode_refresh_token
    from app.modules.auth import audit as auth_audit
    from app.modules.auth import mfa
    from app.modules.auth.models import RefreshTokenRecord

    payload = decode_refresh_token(refresh_token)
    if payload is None:
        auth_audit.record(db, auth_audit.REFRESH_FAILED, request=request, reason="INVALID_TOKEN")
        raise UnauthorizedException("Invalid or expired refresh token.")

    record = db.query(RefreshTokenRecord).filter(RefreshTokenRecord.jti == payload.get("jti")).first()
    if record is None:
        auth_audit.record(db, auth_audit.REFRESH_FAILED, request=request, reason="UNKNOWN_TOKEN")
        raise UnauthorizedException("Please sign in again.")
    if record.used_at is not None or record.revoked_at is not None or is_token_revoked(db, payload.get("jti")):
        # Check grace window (RFC 6819 Section 5.2.2.3):
        # If the token was used recently (within REFRESH_TOKEN_ROTATION_GRACE_SECONDS),
        # this is likely a concurrent in-flight request or network retry, not token theft.
        grace_window = getattr(settings, "REFRESH_TOKEN_ROTATION_GRACE_SECONDS", 0)
        now = datetime.utcnow()
        if (
            grace_window > 0
            and record.used_at is not None
            and record.revoked_at is None
            and not is_token_revoked(db, payload.get("jti"))
            and (now - record.used_at) <= timedelta(seconds=grace_window)
        ):
            user = db.query(User).filter(User.id == payload.get("user_id")).first()
            if user and user.is_active and not temporary_access_ended(user):
                logger.info(
                    "Refresh token retry within grace window (%ss) for user id %s; issuing fresh access token",
                    grace_window,
                    user.id,
                )
                return {
                    "access_token": issue_access_token(user, record.mfa_at),
                    "refresh_token": refresh_token,
                    "token_type": "bearer",
                    "user": user,
                    "refresh_idle_timeout_seconds": refresh_idle_timeout_seconds(user),
                }

        _revoke_family(db, record.family_id, "REUSE_DETECTED")
        auth_audit.record(db, auth_audit.REFRESH_REUSE_DETECTED, request=request,
                          user=db.query(User).filter(User.id == record.user_id).first(), reason="REUSE")
        raise UnauthorizedException(REUSE_MESSAGE)

    user = db.query(User).filter(User.id == payload.get("user_id")).first()
    if user is None or not user.is_active:
        _revoke_family(db, record.family_id, "USER_INACTIVE")
        auth_audit.record(db, auth_audit.REFRESH_FAILED, user=user, request=request, reason="USER_MISSING_OR_INACTIVE")
        raise UnauthorizedException("User not found or inactive.")
    if temporary_access_ended(user):
        _revoke_family(db, record.family_id, "TEMPORARY_ACCESS_ENDED")
        auth_audit.record(db, auth_audit.TEMPORARY_ACCESS_ENDED, user=user, request=request, reason="REFRESH")
        raise UnauthorizedException(TEMPORARY_ACCESS_ENDED_MESSAGE)
    if payload.get("role") != user.role.value or payload.get("organization_id") != user.organization_id:
        _revoke_family(db, record.family_id, "ROLE_OR_ORG_CHANGED")
        auth_audit.record(db, auth_audit.REFRESH_FAILED, user=user, request=request, reason="ROLE_OR_ORG_CHANGED")
        raise UnauthorizedException("Your access changed. Please sign in again.")

    if user.organization_id:
        org = db.query(Organization).filter(Organization.id == user.organization_id).first()
        if org is not None and not org.is_active:
            auth_audit.record(db, auth_audit.REFRESH_FAILED, user=user, request=request, reason="ORGANIZATION_SUSPENDED")
            raise UnauthorizedException("Your organization has been suspended.")

    if is_privileged(user):
        idle = datetime.utcnow() - record.issued_at
        current_fp = _client_fingerprint(request)
        new_device = False
        if record.client_fingerprint is not None and request is not None and current_fp != record.client_fingerprint:
            # If both fingerprints use ua:ip format, only flag new_device if the user agent changed
            if ":" in record.client_fingerprint and ":" in (current_fp or ""):
                old_ua = record.client_fingerprint.split(":", 1)[0]
                new_ua = current_fp.split(":", 1)[0]
                if old_ua != new_ua:
                    new_device = True
            else:
                new_device = True

        missing_mfa = mfa.mfa_required_for(user) and not record.mfa_at
        if idle > timedelta(minutes=settings.PRIVILEGED_REFRESH_IDLE_MINUTES) or new_device or missing_mfa:
            reason = "IDLE" if not (new_device or missing_mfa) else ("NEW_DEVICE" if new_device else "MFA_MISSING")
            _revoke_family(db, record.family_id, f"REAUTH_{reason}")
            auth_audit.record(db, auth_audit.REAUTH_REQUIRED, user=user, request=request, reason=reason)
            # Say which rule ended the session: the client shows this on the
            # sign-in page (one generic message made every case look alike).
            raise UnauthorizedException(_REAUTH_MESSAGES[reason])

    record.used_at = datetime.utcnow()
    db.commit()
    auth_audit.record(db, auth_audit.REFRESH, user=user, request=request, required=True)
    return issue_session(db, user, request, mfa_at=record.mfa_at, family_id=record.family_id)


# ── Registration (public self-serve onboarding) ─────────────────────────────

EXISTING_LOGIN_MESSAGE = ("This email already has a Zoiko Payroll login. Sign in, then choose "
                          "\"Create another organization\" to add a new organization to it.")


def _refuse_existing_login():
    from app.core.exceptions import ZoikoException
    from app.modules.auth import memberships

    if memberships.enabled():
        raise ZoikoException(409, "ALREADY_EXISTS", EXISTING_LOGIN_MESSAGE)
    raise AlreadyExistsException("User", "email")


def register_enterprise(db: Session, data: RegisterRequest, background_tasks: Optional[BackgroundTasks] = None,
                        *, member_of: Optional[User] = None) -> dict:
    """Public sign-up (``member_of`` None), or - multi-organization - a signed-in
    person creating another organization (``member_of`` = their current row):
    the new organization gets that person as its admin, with their own login."""
    from app.modules.auth import memberships

    if member_of is None:
        existing = db.query(User).filter(func.lower(User.email) == str(data.email).strip().lower()).first()
        if existing:
            # D3: an existing email signs in first and creates the organization from inside.
            _refuse_existing_login()
    elif not memberships.can_create_organization(db, member_of):
        raise ForbiddenException("You can't create another organization with this login.")
    if not data.terms_accepted:
        raise BadRequestException("You must accept the registration terms.")

    # Google sign-up is accepted only with the pending token the Google
    # callback issued: the Google id and verified email come from that row,
    # never from the request body. Without this, anyone could create a
    # "verified", passwordless account for any email address and attach
    # their own Google identity to it.
    provider = data.auth_provider or "email"
    is_google = provider == "google"
    google_profile = None
    # Microsoft / Apple: same rule as Google — the identity comes from the
    # pending row their callback created, never from this request.
    social_profile = None
    if provider in ("microsoft", "apple"):
        from app.modules.auth import social

        label = social.PROVIDER_LABELS[provider]
        social_profile = social.get_pending(db, data.oauth_pending_token or "", provider)
        if social_profile is None:
            raise BadRequestException(
                f"Your {label} sign-up has expired. Please choose \"Continue with {label}\" again.")
        # An Apple "Hide My Email" user may register with a work email
        # instead (welcome, receipt and invoice emails then go there); the
        # relay address stays on the linked identity. Anyone else must use
        # the provider's own address.
        if not social_profile["is_private_relay"] and \
                social_profile["email"].strip().lower() != str(data.email).strip().lower():
            raise BadRequestException(
                f"The admin email must be the {label} account's email address ({social_profile['email']}).")
        if social.find_identity_user(db, provider, social_profile["subject"]) is not None:
            raise AlreadyExistsException("User", f"{label} account")
    if is_google:
        google_profile = get_google_pending(db, data.google_pending_token or "")
        if google_profile is None:
            raise BadRequestException(
                "Your Google sign-up has expired. Please choose \"Continue with Google\" again.")
        if (google_profile.get("email") or "").strip().lower() != str(data.email).strip().lower():
            raise BadRequestException(
                "The admin email must be the Google account's email address ("
                f"{google_profile.get('email')}).")
        if db.query(User.id).filter(User.google_id == google_profile["google_id"]).first():
            raise AlreadyExistsException("User", "Google account")
    elif social_profile is None and not data.password and member_of is None:
        raise BadRequestException("A password is required.")

    # Reject registration outright for a jurisdiction with no valid Active
    # canonical compliance pack — never silently register the org and let
    # it fall back to hardcoded statutory defaults at payroll time. Checked
    # before validate_tax_identifiers_or_raise below so an unsupported
    # country surfaces this clear message, not a confusing tax-ID error.
    from app.modules.payroll.engine.tax_resolver import get_jurisdiction_onboarding_block_reason
    from app.modules.payroll.italy_dormancy import refusal as italy_refusal
    from app.modules.payroll.mexico_dormancy import pause_refusal as mexico_refusal
    from app.modules.payroll.brazil_dormancy import pause_refusal as brazil_refusal

    block_reason = (italy_refusal(data.country) or mexico_refusal(data.country) or brazil_refusal(data.country)
                    or get_jurisdiction_onboarding_block_reason(db, data.country))
    if block_reason:
        raise BadRequestException(block_reason)

    # Deduplication / reuse rule: only ever persist tax identifiers that match
    # the selected jurisdiction's schema. Unknown keys and blank values are
    # dropped rather than stored — so repeated registrations / resubmissions
    # never create redundant tax records. The org itself is keyed uniquely by
    # its generated code and the admin email (checked above).
    from app.core.jurisdiction import (
        primary_tax_value, require_registration_tax_identifiers, validate_tax_identifiers_or_raise,
    )

    # A country's required sign-up ID (Germany: the Steuernummer payroll files
    # wage tax under) must be present; format is checked just below.
    require_registration_tax_identifiers(data.country, data.tax_identifiers)
    tax_identifiers = validate_tax_identifiers_or_raise(data.country, data.tax_identifiers) \
        if data.tax_identifiers else None
    tax_no = data.tax_no or primary_tax_value(data.country, tax_identifiers)

    org_code = generate_organization_code(data.organization, db)

    org = Organization(
        organization_name=data.organization,
        organization_code=org_code,
        industry=data.industry,
        company_type=data.company_type,
        tax_no=tax_no,
        tax_identifiers=tax_identifiers,
        registration_number=data.registration_number,
        address=data.address,
        city=data.city,
        state=data.state,
        country=data.country,
        email=data.email,
        phone=data.phone,
        timezone=data.timezone,
        is_active=True,
        billing_onboarding_status="PENDING_CHECKOUT",
        terms_accepted_at=datetime.utcnow(),
        # Registration intent: the plan picked on the sign-up form, recorded
        # now so it is never inferred later. signup_path (trial vs paid) is
        # recorded when the admin takes one (billing/plan_resolver.py).
        signup_plan_code=(getattr(data, "plan_code", None) or "").strip().upper()[:30] or None,
        signup_at=datetime.utcnow(),
    )
    db.add(org)
    db.flush()

    # The registered country is the org's first (primary) entitled country —
    # same transaction as the org itself.
    from app.modules.billing.jurisdiction_entitlement import create_primary_for_new_org

    create_primary_for_new_org(db, org.id, data.country)

    name_parts = data.name.strip().split(" ", 1)
    first_name = name_parts[0]
    last_name = name_parts[1] if len(name_parts) > 1 else "Admin"

    passwordless = is_google or social_profile is not None
    if member_of is not None:
        admin = memberships.new_membership(
            db, person=member_of, organization_id=org.id, role=UserRole.ORG_ADMIN,
            first_name=member_of.first_name, last_name=member_of.last_name, phone=data.phone,
        )
    else:
        admin = User(
            email=data.email,
            # Provider-signed-up accounts have no usable password — the provider
            # (Google / Microsoft / Apple) is the IdP.
            hashed_password="" if passwordless else hash_password(data.password),
            role=UserRole.ORG_ADMIN,
            organization_id=org.id,
            first_name=first_name,
            last_name=last_name,
            phone=data.phone or "",
            is_active=True,
            is_verified=True,
            auth_provider=provider if passwordless else "email",
            google_id=google_profile["google_id"] if is_google else None,
            avatar_url=google_profile.get("picture") if is_google else None,
        )
        db.add(admin)
    if social_profile is not None:
        # Same transaction as the user: an account never exists without the
        # identity it was created to sign in with.
        db.flush()
        from app.modules.auth.models import OAuthIdentity

        db.add(OAuthIdentity(
            user_id=admin.id,
            provider=provider,
            subject=social_profile["subject"],
            provider_email=social_profile["email"],
            is_private_relay=social_profile["is_private_relay"],
        ))
    db.commit()
    db.refresh(admin)
    db.refresh(org)

    # Consume the pending token now that the account exists, so the
    # one-time registration hold can't be reused.
    # The Company Compliance record the reports and forms read (TAN, PAN, ...),
    # filled from the sign-up details now instead of on the page's first visit.
    from app.modules.payroll.service import ensure_company_compliance_record

    ensure_company_compliance_record(db, org.id)

    if is_google:
        _consume_google_pending(db, data.google_pending_token)
    elif social_profile is not None:
        social.consume_pending(db, data.oauth_pending_token)

    logger.info("New organization %s registered by %s (auth_provider=%s)",
                org.organization_code, data.email, admin.auth_provider)

    # Plain-value snapshots taken NOW, while the request session is live.
    # The welcome email runs as a background task AFTER the response — by
    # then _post_registration_session's commit has expired `org`/`admin` and
    # get_db has closed the session, so touching `org.id` there raised
    # DetachedInstanceError and (inside the old except, which read org.id
    # again) killed the task: no welcome email, no audit row, no clear log.
    from app.modules.communications.service import snapshot as _snapshot
    from app.modules.organizations.notifications import _ADMIN_ALERT_FIELDS, _ORG_ALERT_FIELDS

    org_snap = _snapshot(org, *_ORG_ALERT_FIELDS)
    admin_snap = _snapshot(admin, "id", *_ADMIN_ALERT_FIELDS)
    # data.plan_code is Stage 1's plan-picker choice, carried through purely
    # so the welcome email can name the actual plan — checkout hasn't
    # happened yet. Resolve it to the real BillingPlan.name (never show the
    # raw code — "PROFESSIONAL" means nothing to a customer).
    plan_display_name = None
    if data.plan_code:
        from app.modules.billing.models import BillingPlan

        plan_row = db.query(BillingPlan).filter(BillingPlan.code == data.plan_code.upper()).first()
        if plan_row is not None:
            plan_display_name = plan_row.name
    bind = db.get_bind()

    def _dispatch_org_created_emails() -> None:
        # Runs after the HTTP response is sent (or synchronously if no
        # background_tasks was supplied — e.g. direct/test callers). Doing
        # this inline used to block the register response on a live SMTP
        # round-trip. Uses its OWN session: the request's is closed by now.
        from contextlib import nullcontext

        from app.modules.communications.service import dispatch_inline

        session = Session(bind=bind) if background_tasks is not None else db
        try:
            with (dispatch_inline() if background_tasks is not None else nullcontext()):
                from app.services.email_service import send_organization_created_email
                ref_id = f"ORG-{org_snap.id:04d}-INIT"

                _dispatch_email_guarded(
                    session,
                    event_type="commercial.organization_created",
                    template_id="COM-001",
                    recipient_email=admin_snap.email,
                    user_id=admin_snap.id,
                    organization_id=org_snap.id,
                    actor_user_id=admin_snap.id,
                    idempotency_key=_idempotency_key(
                        org_snap.id, "commercial.organization_created", admin_snap.email, "COM-001",
                    ),
                    send=lambda send_db: send_organization_created_email(
                        email=admin_snap.email,
                        recipient_first_name=first_name,
                        organization_name=org_snap.organization_name,
                        reference_id=ref_id,
                        plan_display_name=plan_display_name,
                        organization_id=org_snap.id,
                        db=send_db,
                    ),
                )
                # Notify Super Admins with full org & primary admin metadata
                # (ADM-001) — one audited communication_events row per recipient.
                from app.modules.organizations.notifications import queue_super_admin_org_created_alerts

                queue_super_admin_org_created_alerts(session, org_snap, admin_snap, module="auth", actor_user_id=admin_snap.id)
        except Exception:
            logger.exception("Failed to dispatch org created emails for org %s", org_snap.id)
        finally:
            if session is not db:
                session.close()

    if background_tasks is not None:
        background_tasks.add_task(_dispatch_org_created_emails)
    else:
        _dispatch_org_created_emails()

    if member_of is not None:
        # The person keeps working in their current organization; the browser
        # switches to the new one with POST /auth/switch-organization (D8).
        memberships.record_membership_added(db, admin, member_of, created_org=True)
        return {
            "organization_id": org_snap.id,
            "organization_name": org_snap.organization_name,
            "organization_code": org_snap.organization_code,
        }
    return _post_registration_session(db, admin)


def register_trial(db: Session, data: TrialRegisterRequest, background_tasks: Optional[BackgroundTasks] = None) -> dict:
    """30-day free trial signup (/auth/register-trial): Core now, Professional
    scheduled (billing/plan_resolver.py).

    Same JWT + email pipeline as register_enterprise, but the evaluation path
    is exempt from the production jurisdiction readiness gate — it may onboard
    into any REGISTRATION_COUNTRIES country even when no Active canonical
    compliance pack exists yet. Tax/registration identifiers are not collected
    at all (TrialRegisterRequest forbids them at the schema level), so nothing
    here can persist compliance data by mistake.

    The org is also wired into the billing layer in the same transaction: a
    BillingSubscription (TRIALING, 30 days) whose effective plan is the
    latest PUBLISHED CORE version and whose scheduled plan is PROFESSIONAL,
    plus a TRIAL_SUBSCRIPTION_CREATED billing_commercial_audit_events row.
    If no PUBLISHED PROFESSIONAL version exists the signup fails loudly
    rather than committing an org with no commercial relationship; if CORE
    has none, the trial runs on Professional and TRIAL_CORE_PLAN_UNAVAILABLE
    is audited.
    """
    from app.core.jurisdiction import REGISTRATION_COUNTRIES

    # One trial per email (D7), letter case ignored: an email that already has a
    # login signs in instead (and creates further organizations from inside).
    existing = db.query(User).filter(func.lower(User.email) == str(data.email).strip().lower()).first()
    if existing:
        _refuse_existing_login()

    if data.country not in REGISTRATION_COUNTRIES:
        raise BadRequestException(
            f"'{data.country}' is not supported for a Zoiko Payroll evaluation yet — "
            "please select a supported country."
        )

    # Brazil is listed in the registration picker, but remains closed until
    # its release gates are complete. Evaluation signup must not bypass the
    # same registry and canonical-pack readiness check used for production.
    from app.core.jurisdiction import get_jurisdiction_code
    from app.modules.payroll.italy_dormancy import refusal as italy_refusal
    if italy_refusal(data.country):                     # Italy paused (2026-12-08)
        raise BadRequestException(italy_refusal(data.country))
    from app.modules.payroll.mexico_dormancy import pause_refusal as mexico_refusal
    if mexico_refusal(data.country):                    # Mexico paused (2026-12-10)
        raise BadRequestException(mexico_refusal(data.country))
    from app.modules.payroll.brazil_dormancy import pause_refusal as brazil_refusal
    if brazil_refusal(data.country):                    # Brazil paused (2026-12-10)
        raise BadRequestException(brazil_refusal(data.country))
    if get_jurisdiction_code(data.country) == "BR":
        from app.modules.payroll.engine.tax_resolver import get_jurisdiction_onboarding_block_reason

        block_reason = get_jurisdiction_onboarding_block_reason(db, data.country)
        if block_reason:
            raise BadRequestException(block_reason)

    org_code = generate_organization_code(data.organization, db)

    org = Organization(
        organization_name=data.organization,
        organization_code=org_code,
        country=data.country,
        email=data.email,
        is_active=True,
        workspace_type="EVALUATION",
    )
    db.add(org)
    db.flush()

    from app.modules.billing.jurisdiction_entitlement import create_primary_for_new_org

    create_primary_for_new_org(db, org.id, data.country)

    name_parts = data.name.strip().split(" ", 1)
    first_name = name_parts[0]
    last_name = name_parts[1] if len(name_parts) > 1 else "Admin"

    admin = User(
        email=data.email,
        hashed_password=hash_password(data.password),
        role=UserRole.ORG_ADMIN,
        organization_id=org.id,
        first_name=first_name,
        last_name=last_name,
        is_active=True,
        is_verified=True,
    )
    db.add(admin)
    db.flush()

    from app.modules.billing.models import (
        BillingAuthority,
        BillingCommercialAuditEvent,
        BillingSubscription,
        SubscriptionStatus,
    )
    from app.modules.billing import plan_resolver
    from app.modules.billing.plan_catalog import get_published_plan_version

    scheduled_version = get_published_plan_version(db, "PROFESSIONAL")
    if scheduled_version is None:
        db.rollback()
        raise BadRequestException(
            "The Professional plan is not available for evaluation yet — "
            "please try again later."
        )
    plan_version, core_missing = plan_resolver.trial_effective_version(db, scheduled_version)

    trial_start = datetime.utcnow()
    trial_end = trial_start + timedelta(days=30)
    subscription = BillingSubscription(
        organization_id=org.id,
        plan_version_id=plan_version.id,
        scheduled_plan_version_id=scheduled_version.id if scheduled_version.id != plan_version.id else None,
        billing_authority=BillingAuthority.STANDALONE.value,
        status=SubscriptionStatus.TRIALING.value,
        current_period_start=trial_start,
        current_period_end=trial_end,
    )
    db.add(subscription)
    org.billing_onboarding_status = "TRIALING"
    plan_resolver.record_signup_path(org, plan_resolver.SIGNUP_PATH_TRIAL, "PROFESSIONAL")
    db.flush()

    db.add(
        BillingCommercialAuditEvent(
            organization_id=org.id,
            actor_user_id=admin.id,
            event_type="TRIAL_SUBSCRIPTION_CREATED",
            payload={
                "subscription_id": subscription.id,
                "plan_code": "PROFESSIONAL" if core_missing else plan_resolver.TRIAL_EFFECTIVE_PLAN_CODE,
                "plan_version_id": plan_version.id,
                "scheduled_plan_code": "PROFESSIONAL",
                "scheduled_plan_version_id": scheduled_version.id,
                "trial_days": 30,
                "current_period_end": trial_end.isoformat(),
            },
        )
    )
    if core_missing:
        db.add(BillingCommercialAuditEvent(
            organization_id=org.id, actor_user_id=admin.id,
            event_type="TRIAL_CORE_PLAN_UNAVAILABLE",
            payload={"used_plan_version_id": plan_version.id, "source": "register_trial"},
        ))
    db.commit()
    db.refresh(admin)
    db.refresh(org)
    # The Company Compliance record the reports and forms read (TAN, PAN, ...),
    # filled from the sign-up details now instead of on the page's first visit.
    from app.modules.payroll.service import ensure_company_compliance_record

    ensure_company_compliance_record(db, org.id)

    logger.info("New evaluation organization %s registered by %s", org.organization_code, data.email)

    # Snapshot plain values while the session is live — see register_enterprise:
    # the background task runs after the request session is closed.
    org_id, org_name = org.id, org.organization_name
    admin_id, admin_email = admin.id, admin.email
    bind = db.get_bind()

    def _dispatch_trial_org_created_email() -> None:
        # See register_enterprise's identical wrapper for why this is
        # deferred to a background task rather than blocking the response
        # on a live SMTP round-trip.
        from contextlib import nullcontext

        from app.modules.communications.service import dispatch_inline

        session = Session(bind=bind) if background_tasks is not None else db
        try:
            with (dispatch_inline() if background_tasks is not None else nullcontext()):
                from app.services.email_service import send_trial_organization_created_email

                evaluation_end = (datetime.utcnow() + timedelta(days=30)).strftime("%d %B %Y")
                ref_id = f"TRIAL-{org_id:04d}-INIT"
                _dispatch_email_guarded(
                    session,
                    event_type="commercial.evaluation_created",
                    template_id="COM-003",
                    recipient_email=admin_email,
                    user_id=admin_id,
                    organization_id=org_id,
                    actor_user_id=admin_id,
                    idempotency_key=_idempotency_key(
                        org_id, "commercial.evaluation_created", admin_email, "COM-003",
                    ),
                    send=lambda send_db: send_trial_organization_created_email(
                        email=admin_email,
                        recipient_first_name=first_name,
                        organization_name=org_name,
                        reference_id=ref_id,
                        evaluation_days=30,
                        evaluation_end_date=evaluation_end,
                        organization_id=org_id,
                        db=send_db,
                    ),
                )
                from app.modules.billing import lifecycle_emails

                lifecycle_emails.bell(session, org_id, "commercial.evaluation_created", title="Your 30-day trial has started",
                                      body=f"Your trial ends on {evaluation_end}.", obj=f"org:{org_id}:trial-started")
                session.commit()
        except Exception:
            logger.exception("Failed to dispatch trial org created email for org %s", org_id)
        finally:
            if session is not db:
                session.close()

    if background_tasks is not None:
        background_tasks.add_task(_dispatch_trial_org_created_email)
    else:
        _dispatch_trial_org_created_email()

    return _post_registration_session(db, admin)


# ── Password flows ──────────────────────────────────────────────────────────

def request_password_reset(db: Session, email: str, base_url: Optional[str] = None) -> dict:
    email = (email or "").strip()
    user = db.query(User).filter(User.email == email).first()
    if user is None:
        user = db.query(User).filter(func.lower(User.email) == email.lower()).first()
    if user is not None and not user.is_active:
        # Multi-organization: deactivated in one organization, active in
        # another - the reset (which sets the person's password) still goes out.
        from app.modules.auth import memberships

        user = next((row for row in memberships.sibling_rows(db, user) if row.is_active), user)
    if user is not None and user.is_active:
        # §04 idempotency key: tenant | event | recipient | template | material
        # version — a double "Forgot password" submit can never leave two live,
        # independently-valid tokens (the older one is superseded).
        idempotency_key = _idempotency_key(
            user.organization_id, RESET_EVENT_TYPE, user.email, RESET_TEMPLATE_ID,
        )
        raw_token, expires_at = _issue_action_token(
            db,
            user.email,
            user.organization_id,
            SecurityActionPurpose.RESET,
            idempotency_key=idempotency_key,
        )
        link = _action_link(SecurityActionPurpose.RESET, raw_token, base_url)
        db.commit()
        _dispatch_email_guarded(
            db,
            event_type=RESET_EVENT_TYPE,
            template_id=RESET_TEMPLATE_ID,
            recipient_email=user.email,
            user_id=user.id,
            organization_id=user.organization_id,
            actor_user_id=None,
            # Token-link flow: per-attempt key so every legitimate re-request
            # still mints+sends the fresh (superseding) link's email.
            idempotency_key=_token_link_idempotency_key(idempotency_key, raw_token),
            send=lambda db, _u=_user_snapshot(user): _send_reset_email(
                db, _u, link,
                expires_at_local=_format_expiry_local(expires_at),
                reference_id=_reference_id(raw_token),
            ),
        )
    else:
        db.rollback()
    # Always return the same message to avoid email enumeration.
    return {"message": "If that email is registered, a password reset link has been sent."}


def admin_initiated_password_reset(db: Session, user: User, actor) -> bool:
    """Super Admin forced reset (super_admin/router.py admin_reset_password):
    same IAM-007 template and single-use/superseding token as the self-service
    flow, with the "a platform administrator reset this for you" copy
    variant, audited through the same guarded path. Its own event type keeps
    it distinguishable from a user-requested reset in the audit tables.
    Token-link key family (per-attempt), like request_password_reset."""
    base_key = _idempotency_key(
        user.organization_id, ADMIN_RESET_EVENT_TYPE, user.email, RESET_TEMPLATE_ID,
    )
    raw_token, expires_at = _issue_action_token(
        db, user.email, user.organization_id, SecurityActionPurpose.RESET, idempotency_key=base_key,
    )
    link = _action_link(SecurityActionPurpose.RESET, raw_token)
    db.commit()
    return _dispatch_email_guarded(
        db,
        event_type=ADMIN_RESET_EVENT_TYPE,
        template_id=RESET_TEMPLATE_ID,
        recipient_email=user.email,
        user_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=actor.id if actor is not None else None,
        idempotency_key=_token_link_idempotency_key(base_key, raw_token),
        send=lambda db, _u=_user_snapshot(user): _send_reset_email(
            db, _u, link,
            expires_at_local=_format_expiry_local(expires_at),
            reference_id=_reference_id(raw_token),
            admin_initiated=True,
        ),
    )


def change_password(db: Session, user_id: int, current_password: str, new_password: str) -> dict:
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    if not verify_password(current_password, user.hashed_password):
        raise BadRequestException("Current password is incorrect.")
    from app.modules.auth import memberships

    # The signed-in person changes their own password: one password for all
    # their organizations.
    memberships.set_password_for_person(db, user, hash_password(new_password))
    db.commit()
    db.refresh(user)
    # IAM-008: notify the owner after the change is committed. Strict
    # idempotency key — a double-click / retried request resolves to exactly
    # one email (the second attempt records skipped_duplicate and doesn't send).
    _dispatch_email_guarded(
        db,
        event_type=PASSWORD_CHANGED_EVENT_TYPE,
        template_id=PASSWORD_CHANGED_TEMPLATE_ID,
        recipient_email=user.email,
        user_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        idempotency_key=_idempotency_key(
            user.organization_id, PASSWORD_CHANGED_EVENT_TYPE, user.email, PASSWORD_CHANGED_TEMPLATE_ID,
        ),
        send=lambda db, _u=_user_snapshot(user): _send_password_changed_email(db, _u),
    )
    return {"message": "Password changed successfully."}


def generate_random_password(db: Session, user_id: int) -> dict:
    """Self-service: immediately replace the caller's own password with a
    freshly generated random one and return it once, in-band — for use when
    email delivery can't be relied on (e.g. SMTP unconfigured). Never stored
    or logged in plaintext beyond this single response."""
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise NotFoundException("User", "id")
    new_password = secrets.token_urlsafe(12)
    from app.modules.auth import memberships

    memberships.set_password_for_person(db, user, hash_password(new_password))
    db.commit()
    db.refresh(user)
    logger.info("User %s generated a new random password for their own account.", user.email)
    # Password-replaced notice (catalog ID pending): same security-notice
    # family as IAM-008, strict idempotency.
    _dispatch_email_guarded(
        db,
        event_type=PASSWORD_REPLACED_EVENT_TYPE,
        template_id=PASSWORD_REPLACED_TEMPLATE_ID,
        recipient_email=user.email,
        user_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=user.id,
        idempotency_key=_idempotency_key(
            user.organization_id, PASSWORD_REPLACED_EVENT_TYPE, user.email, PASSWORD_REPLACED_TEMPLATE_ID,
        ),
        send=lambda db, _u=_user_snapshot(user): _send_password_reset_self_service_email(db, _u),
    )
    return {"password": new_password}


def invite_user(db: Session, actor, data) -> User:
    """Org admin invites a payroll_admin / employee into their own org."""
    from app.modules.auth.schemas import UserCreateRequest
    from app.core.dependencies import can_create_role

    if not can_create_role(actor.role.value, data.role.value):
        raise ForbiddenException(
            f"Role {actor.role.value} cannot create users with role {data.role.value}."
        )
    if actor.organization_id is None:
        raise ForbiddenException("Super Admin must create users via the super-admin API.")

    existing = db.query(User).filter(func.lower(User.email) == data.email.lower()).order_by(User.id).first()
    if existing:
        from app.modules.auth import memberships

        if not memberships.enabled():
            raise AlreadyExistsException("User", "email")
        return _add_existing_person(db, actor, existing, data)

    user = User(
        email=data.email,
        hashed_password=hash_password(secrets.token_urlsafe(24)),
        role=data.role,
        organization_id=actor.organization_id,
        first_name=data.first_name,
        last_name=data.last_name,
        phone=data.phone or "",
        is_active=True,
        is_verified=False,
    )
    db.add(user)
    # Commit the account before the invite email work. The invite path
    # (token supersede/insert + audit-row claim, which commits or rolls back
    # on its own) used to share this transaction: a DB error there left the
    # transaction aborted, or its rollback discarded the just-flushed user,
    # and the final commit/refresh raised — an HTTP 500 on "Invite Payroll
    # Admin". The account is now durable first; an invite failure only
    # rolls back the invite's own work and the user can be re-invited.
    db.commit()
    user_id = user.id

    if data.send_invite:
        try:
            _dispatch_invite_email(db, user, actor)
            db.commit()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            logger.warning(
                "Invite email failed for user %s (%s): %s — account created but invite email not sent",
                data.email, user_id, exc,
            )

    return db.query(User).filter(User.id == user_id).one()


def _add_existing_person(db: Session, actor, existing: User, data) -> User:
    """Multi-organization (D4): the invited email already has a Zoiko login, so
    the person is added to the actor's organization with their OWN sign-in -
    no invite link and no new password are created. They get a notice email
    naming the organization and who added them."""
    from app.modules.auth import memberships

    user = memberships.new_membership(
        db, person=existing, organization_id=actor.organization_id, role=data.role,
        first_name=data.first_name, last_name=data.last_name, phone=data.phone,
    )
    db.commit()
    user_id = user.id
    memberships.record_membership_added(db, user, actor)
    logger.info("identity_audit event=identity.membership_added user_id=%s organization_id=%s actor_user_id=%s",
                user_id, actor.organization_id, getattr(actor, "id", None))
    org = db.query(Organization).filter(Organization.id == actor.organization_id).first()
    org_name = org.organization_name if org is not None else "an organization"
    actor_name = getattr(actor, "full_name", None) or "an organization administrator"
    try:
        _dispatch_email_guarded(
            db,
            event_type=MEMBERSHIP_ADDED_EVENT_TYPE,
            template_id=MEMBERSHIP_ADDED_TEMPLATE_ID,
            recipient_email=user.email,
            user_id=user_id,
            organization_id=actor.organization_id,
            actor_user_id=getattr(actor, "id", None),
            idempotency_key=_idempotency_key(
                actor.organization_id, MEMBERSHIP_ADDED_EVENT_TYPE, user.email, MEMBERSHIP_ADDED_TEMPLATE_ID,
            ),
            send=lambda db, _u=_user_snapshot(user): _send_membership_added_email(
                db, _u, organization_name=org_name, actor_name=actor_name, role=data.role),
        )
        db.commit()
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        logger.warning("Membership notice failed for user %s: %s - access was added, notice not sent", user_id, exc)
    return db.query(User).filter(User.id == user_id).one()


def _send_membership_added_email(db: Session, user, *, organization_name: str, actor_name: str, role) -> bool:
    from app.services.email_service import send_organization_access_added_email

    return send_organization_access_added_email(
        db=db,
        email=user.email,
        first_name=user.first_name,
        organization_name=organization_name,
        role_label=_role_label(role),
        actor_name=actor_name,
        added_at_display=_format_expiry_local(datetime.utcnow()),
        organization_id=user.organization_id,
    )


def resend_user_invite(db: Session, actor, user: User) -> None:
    """Re-send an invitation for an existing, not-yet-claimed user. Same
    supersession + idempotency + audit path as the original invite (§04):
    the fresh link invalidates any earlier one."""
    raw = _dispatch_invite_email(db, user, actor)
    db.commit()
    return raw


def _dispatch_invite_email(db: Session, user: User, actor) -> bool:
    """Issue the invite token and send IAM-002. Shared by invite_user and
    the resend endpoint so both get identical §04 treatment:
    - prior live INVITE tokens for this email are superseded
    - idempotency key = tenant|identity.invitation_created|recipient|IAM-002|v2
      (per-attempt token-hash suffix — resends are legitimate, each fresh link
      supersedes the last and only the latest email carries a live link)
    - persisted audit + outcome via auth_email_events; never logs the token."""
    base_key = _idempotency_key(
        user.organization_id, INVITE_EVENT_TYPE, user.email, INVITE_TEMPLATE_ID,
    )
    raw_token, expires_at = _issue_action_token(
        db,
        user.email,
        user.organization_id,
        SecurityActionPurpose.INVITE,
        idempotency_key=base_key,
    )
    link = _action_link(SecurityActionPurpose.INVITE, raw_token)
    sent = _dispatch_email_guarded(
        db,
        event_type=INVITE_EVENT_TYPE,
        template_id=INVITE_TEMPLATE_ID,
        recipient_email=user.email,
        user_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=actor.id if actor is not None else None,
        idempotency_key=_token_link_idempotency_key(base_key, raw_token),
        send=lambda db, _u=_user_snapshot(user), _a=_user_snapshot(actor): _send_invite_email(
            db, _u, _a, link,
            expires_at_local=_format_expiry_local(expires_at),
            reference_id=_reference_id(raw_token, prefix="INV", suffix="ORG"),
        ),
    )
    return sent


# ── Email notifications ─────────────────────────────────────────────────────

def _send_reset_email(
    db: Session,
    user: User,
    link: str,
    expires_at_local: str = "",
    reference_id: str = "",
    admin_initiated: bool = False,
) -> bool:
    from app.services.email_service import send_org_admin_password_reset_email

    # One canonical IAM-007 template serves both org_admin and payroll_admin
    # recipients — resolution is by user record, not role.
    return send_org_admin_password_reset_email(
        db=db,
        email=user.email,
        first_name=user.first_name,
        reset_link=link,
        expires_at_local=expires_at_local or _format_expiry_local(datetime.utcnow() + timedelta(hours=TOKEN_TTL_HOURS)),
        reference_id=reference_id,
        organization_id=user.organization_id,
        admin_initiated=admin_initiated,
    )


def _send_invite_email(
    db: Session,
    user: User,
    actor,
    link: str,
    expires_at_local: str = "",
    reference_id: str = "",
) -> bool:
    from app.services.email_service import send_user_invite_email

    return send_user_invite_email(
        db=db,
        email=user.email,
        first_name=user.first_name,
        invite_link=link,
        inviter_name=actor.full_name if actor is not None else "",
        role_name=ROLE_DISPLAY_LABELS.get(user.role, user.role.value.replace("_", " ").title()),
        expires_at_local=expires_at_local,
        reference_id=reference_id,
        organization_id=user.organization_id,
    )


# ── Notice senders (IAM-008 + four catalog-ID-pending notices) ───────────────────────────────────────────
# Each is a thin wrapper around the email_service function of the same name so
# tests can monkeypatch the service module (same pattern as the reset/invite
# wrappers) and so the audit guard has a single callable to invoke.

def _send_password_changed_email(db: Session, user: User) -> bool:
    from app.services.email_service import send_password_changed_email

    return send_password_changed_email(
        db=db,
        email=user.email,
        first_name=user.first_name,
        changed_at_display=_format_expiry_local(datetime.utcnow()),
        organization_id=user.organization_id,
    )


def _send_password_reset_self_service_email(db: Session, user: User) -> bool:
    from app.services.email_service import send_password_reset_self_service_email

    return send_password_reset_self_service_email(
        db=db,
        email=user.email,
        first_name=user.first_name,
        changed_at_display=_format_expiry_local(datetime.utcnow()),
        organization_id=user.organization_id,
    )


def _send_password_reset_completed_email(db: Session, user: User) -> bool:
    from app.services.email_service import send_password_reset_completed_email

    return send_password_reset_completed_email(
        db=db,
        email=user.email,
        first_name=user.first_name,
        reset_at_display=_format_expiry_local(datetime.utcnow()),
        organization_id=user.organization_id,
    )


def _send_role_changed_email(
    db: Session,
    user: User,
    old_role,
    new_role,
    actor_name: str = "an organization administrator",
) -> bool:
    from app.services.email_service import send_role_changed_email

    return send_role_changed_email(
        db=db,
        email=user.email,
        first_name=user.first_name,
        old_role_label=_role_label(old_role),
        new_role_label=_role_label(new_role),
        actor_name=actor_name,
        changed_at_display=_format_expiry_local(datetime.utcnow()),
        organization_id=user.organization_id,
    )


def _send_account_deactivated_email(
    db: Session,
    user: User,
    actor_name: str = "an organization administrator",
) -> bool:
    from app.services.email_service import send_account_deactivated_email

    return send_account_deactivated_email(
        db=db,
        email=user.email,
        first_name=user.first_name,
        actor_name=actor_name,
        deactivated_at_display=_format_expiry_local(datetime.utcnow()),
        organization_id=user.organization_id,
    )


def _role_label(role) -> str:
    return ROLE_DISPLAY_LABELS.get(role, role.value.replace("_", " ").title())


def notify_role_changed(db: Session, *, user: User, actor, old_role, new_role) -> bool:
    """Role-changed notice (catalog ID pending): tell the affected user their role changed (old -> new), by
    whom and when. Fired from router.update_user() after the commit that
    applied the role change. Strict idempotency — a retried role-change
    request only notifies once."""
    actor_name = actor.full_name if actor is not None else "an organization administrator"
    return _dispatch_email_guarded(
        db,
        event_type=ROLE_CHANGED_EVENT_TYPE,
        template_id=ROLE_CHANGED_TEMPLATE_ID,
        recipient_email=user.email,
        user_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=actor.id if actor is not None else None,
        idempotency_key=_idempotency_key(
            user.organization_id, ROLE_CHANGED_EVENT_TYPE, user.email, ROLE_CHANGED_TEMPLATE_ID,
        ),
        send=lambda db, _u=_user_snapshot(user): _send_role_changed_email(db, _u, old_role, new_role, actor_name),
    )


def notify_user_deactivated(db: Session, *, user: User, actor) -> bool:
    """Account-deactivated notice (catalog ID pending): tell the deactivated user their account access was revoked,
    by whom (same-org admin) and when. Fired from router.deactivate_user()
    after the commit. Strict idempotency."""
    actor_name = actor.full_name or "an organization administrator"
    return _dispatch_email_guarded(
        db,
        event_type=DEACTIVATED_EVENT_TYPE,
        template_id=DEACTIVATED_TEMPLATE_ID,
        recipient_email=user.email,
        user_id=user.id,
        organization_id=user.organization_id,
        actor_user_id=actor.id if actor is not None else None,
        idempotency_key=_idempotency_key(
            user.organization_id, DEACTIVATED_EVENT_TYPE, user.email, DEACTIVATED_TEMPLATE_ID,
        ),
        send=lambda db, _u=_user_snapshot(user): _send_account_deactivated_email(db, _u, actor_name),
    )


# ── Trial banner payload ────────────────────────────────────────────────────

from app.modules.billing.models import SubscriptionStatus  # noqa: E402

def get_my_trial_status(db: Session, organization_id: int):
    """Payload for GET /auth/me/trial-status — all values derived from the
    org's live rows, never cached/duplicated.

    - workspace_type: Organization.workspace_type (defaults to
      PRODUCTION for a missing org — safe for banner rendering).
        - trial_status: derived by the billing trial lifecycle state machine, or
            null when no subscription exists or the org is not an evaluation
            workspace. This keeps the banner and expiry sweep on one vocabulary.
    - trial_started_at: BillingSubscription.current_period_start (needed by
      the dashboard's remaining-time bar to render elapsed-vs-remaining).
    - trial_expires_at: BillingSubscription.current_period_end (single
      source of truth for the expiry date — no second date field is added).
    """
    trial_status = None
    trial_started_at = None
    trial_expires_at = None
    has_payment_method = False

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    workspace_type = org.workspace_type if org is not None else "PRODUCTION"

    if workspace_type == "EVALUATION":
        from app.modules.billing.entitlements import get_active_subscription
        from app.modules.billing.trial_lifecycle import resolve_trial_stage

        subscription = get_active_subscription(db, organization_id)
        if subscription is not None:
            trial_status = resolve_trial_stage(subscription)
            trial_started_at = subscription.current_period_start
            trial_expires_at = subscription.current_period_end
            has_payment_method = bool(subscription.stripe_subscription_id)

    from app.modules.auth.schemas import TrialStatusResponse

    return TrialStatusResponse(
        workspace_type=workspace_type,
        trial_status=trial_status,
        trial_started_at=trial_started_at,
        trial_expires_at=trial_expires_at,
        has_payment_method=has_payment_method,
    )
