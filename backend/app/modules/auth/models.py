"""
modules/auth/models.py
----------------------
User + single-use security action tokens.

User is the login-user record for the whole platform. It replaces the old
platform's `employees` table as the target of every created_by/approved_by
style FK in the Payroll module (those FK strings are remapped from
"employees.id" to "users.id").

Roles:
    super_admin   → platform-level, organization_id is NULL
    org_admin     → owns an organization
    payroll_admin → runs payroll day-to-day inside an org
    employee      → self-service inside an org
"""

import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import relationship

from app.database import Base


class UserRole(str, enum.Enum):
    SUPER_ADMIN = "super_admin"
    ORG_ADMIN = "org_admin"
    PAYROLL_ADMIN = "payroll_admin"
    # ZP-PRIV A.1 platform roles: never any tenant payroll permission.
    SUPPORT_OPERATOR = "support_operator"
    PLATFORM_SECURITY = "platform_security"
    # Temporary, read-only, grant-bound tenant user (JIT Support Access).
    SUPPORT_TEMP = "support_temp"
    # Employee own-record persona (policy only; self-service login stays
    # disabled - ZP-PRIV decision 2).
    EMPLOYEE = "employee"


class User(Base):
    __tablename__ = "users"
    # Multi-organization (step M2, 2026-12-12): one email may have one row per
    # organization. Uniqueness is now: (email, organization_id) for tenant rows,
    # email alone for platform rows (organization_id NULL), and one row per
    # login identity per organization. The model listeners below refuse a second
    # row for an email unless the multi-organization flow joins it on purpose.
    __table_args__ = (
        Index("uq_users_email_organization", "email", "organization_id", unique=True),
        Index("uq_users_email_platform", "email", unique=True,
              postgresql_where=text("organization_id IS NULL"), sqlite_where=text("organization_id IS NULL")),
        Index("uq_users_identity_organization", "identity_id", "organization_id", unique=True),
    )

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(200), index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)

    role = Column(Enum(UserRole), nullable=False, default=UserRole.PAYROLL_ADMIN)
    # NULL for super_admin; required for every org-scoped role.
    organization_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )

    first_name = Column(String(120), nullable=False)
    last_name = Column(String(120), nullable=False)
    phone = Column(String(40), nullable=True)

    is_active = Column(Boolean, default=True, nullable=False)
    is_verified = Column(Boolean, default=False, nullable=False)

    # ── Sign-in provider ───────────────────────────────────────────────
    # "email" (password) or "google" (Google OAuth). google_id is only set
    # for Google-signed-in users and lets us link an existing email account
    # to a Google identity without forcing a password reset.
    auth_provider = Column(String(20), nullable=False, default="email", server_default="email")
    google_id = Column(String(255), unique=True, nullable=True, index=True)
    avatar_url = Column(String(500), nullable=True)

    # ZP-PRIV D.2: temporary support accounts. Login, refresh and the
    # per-request auth check all refuse a user whose access_expires_at has
    # passed; the account is also deactivated when its grant ends.
    access_expires_at = Column(DateTime, nullable=True)
    is_temporary = Column(Boolean, default=False, nullable=False, server_default="0")
    support_grant_id = Column(Integer, nullable=True, index=True)
    # Employee persona only: the PayrollEmployee this login represents.
    self_service_employee_id = Column(Integer, nullable=True)
    # Multi-organization step M1 (2026-12-12): the person behind this login. One
    # LoginIdentity per email; today every identity has exactly one user row (the
    # email stays unique on users). NULL = a legacy row the backfill left unlinked
    # (a case-variant duplicate email) - it keeps working exactly as before.
    identity_id = Column(Integer, ForeignKey("login_identities.id", ondelete="RESTRICT"), nullable=True, index=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    organization = relationship(
        "Organization",
        back_populates="users",
        foreign_keys=[organization_id],
    )

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    def __repr__(self):
        return f"<User id={self.id} email={self.email!r} role={self.role}>"


class LoginIdentity(Base):
    """The person behind one or more login users (multi-organization, step M1).

    One row per email (compared lower-cased and trimmed). Each organization keeps
    its own ``users`` row for that person (role, active flag, organization_id), so
    every request stays bound to exactly one user row and one organization: tenant
    isolation is unchanged. In M1 this table only anchors the person; passwords,
    MFA and sign-in links still live on ``users``. Holds no organization data; it
    is deleted together with the last user row that points at it (user delete and
    organization delete), so no email outlives its accounts.
    """

    __tablename__ = "login_identities"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(200), nullable=False)
    email_normalized = Column(String(200), nullable=False, unique=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


def normalize_login_email(email) -> str:
    return str(email or "").strip().lower()


class SecurityActionPurpose(str, enum.Enum):
    INVITE = "invite"
    RESET = "reset"


class SecurityActionToken(Base):
    """Single-use action token (invite / password reset). Only the SHA-256
    hash is stored; the raw token goes in the emailed link."""

    __tablename__ = "security_action_tokens"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(200), index=True, nullable=False)
    organization_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
    )
    purpose = Column(Enum(SecurityActionPurpose), nullable=False)
    token_hash = Column(String(64), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    # §04 supersession: set when a newer token for the same email+purpose is
    # issued. A superseded token can never be consumed or validated.
    superseded_at = Column(DateTime, nullable=True)
    # §04 idempotency key: tenant|event|recipient|template|material version.
    idempotency_key = Column(String(160), index=True, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class RevokedToken(Base):
    """A JWT revoked before its own `exp` -- currently only via explicit
    logout (see auth/router.py). `jti` is the token's own random id claim
    (added to every access/refresh token at issuance, core/security.py),
    not a secret, so it's stored as-is rather than hashed like
    SecurityActionToken.token_hash above. `expires_at` mirrors the
    token's original `exp` claim purely so the cleanup sweep
    (auth/scheduler.py) knows when a row is safe to delete -- once the
    token itself would have expired naturally, keeping its revocation
    record around serves no purpose."""

    __tablename__ = "revoked_tokens"

    id = Column(Integer, primary_key=True, index=True)
    jti = Column(String(64), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class AuthEmailEvent(Base):
    """Persisted audit + double-send guard for every auth-module email.

    The row is INSERTed (outcome="pending") BEFORE any SMTP call; the UNIQUE
    idempotency_key is the structural guard — a duplicate request hits the
    constraint, records outcome="skipped_duplicate", and never reaches SMTP.
    After the send the same row's outcome is updated from the real smtplib
    result. This table is auth's record of truth; every send is also written
    to the platform-wide communication_events table (modules/communications),
    which carries retry attempt counts. The old log-only "email_audit" lines
    have been removed (§04).

    Two idempotency key families (see auth/service.py):
      - link-free notification events (password changed / replaced / reset
        completed / role changed / deactivated): strict unique on the base
        key, so a double-click or retried request collapses to one send.
      - token-link flows (reset request / invite): the base key is suffixed
        with the fresh token's hash prefix, so every legitimate re-request
        (each mints a new superseding token, and the latest email carries the
        only live link) records its own row while still being structurally
        unique.
    """

    __tablename__ = "auth_email_events"

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String(80), nullable=False, index=True)
    template_id = Column(String(20), nullable=False)
    recipient_email = Column(String(200), index=True, nullable=False)
    # NULL before a User row exists (e.g. mid-registration).
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    organization_id = Column(
        Integer,
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Who triggered the event (e.g. the org admin who deactivated someone).
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    # tenant | event | recipient | template | material version (+ token hash
    # prefix for token-link flows).
    idempotency_key = Column(String(220), unique=True, index=True, nullable=False)
    # sent / failed / skipped_duplicate (pending is the transient in-flight state).
    outcome = Column(String(24), nullable=False, default="pending")
    # SMTP provider detail on failure (e.g. "smtplib.SMTPAuthenticationError: ...").
    provider_response = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    def __repr__(self):
        return f"<AuthEmailEvent id={self.id} event_type={self.event_type} outcome={self.outcome} recipient={self.recipient_email}>"


class AuthAuditEvent(Base):
    """G5 F-5: append-only login / authentication audit (immutable, F-6).

    Never stores a password or token. An email that matches no account is kept
    only as a SHA-256 (`email_sha256`), so typos of other people's addresses are
    not collected in clear."""

    __tablename__ = "auth_audit_events"

    id = Column(Integer, primary_key=True, index=True)
    occurred_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    event_type = Column(String(40), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    organization_id = Column(Integer, nullable=True, index=True)
    email_sha256 = Column(String(64), nullable=True)
    reason = Column(String(80), nullable=True)
    client_address = Column(String(64), nullable=True)
    user_agent = Column(String(300), nullable=True)


class AuthzDecisionEvent(Base):
    """ZP-PRIV A04: append-only record of every PDP denial (immutable, F-6).

    Deliberately stores no payload and no token. The reason code lives only
    here, never in the response body, so a caller cannot learn whether an
    object exists in another tenant. One row per denied request."""

    __tablename__ = "authz_decision_events"

    id = Column(Integer, primary_key=True, index=True)
    decision_id = Column(String(64), unique=True, index=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    principal_user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    principal_role = Column(String(40), nullable=False)
    organization_id = Column(Integer, nullable=True, index=True)
    method = Column(String(10), nullable=False)
    route_template = Column(String(300), nullable=False)
    action = Column(String(20), nullable=False)
    resource = Column(String(80), nullable=False)
    data_class = Column(String(40), nullable=False)
    reason_code = Column(String(60), nullable=False, index=True)
    status_code = Column(Integer, nullable=False)
    client_address = Column(String(64), nullable=True)
    user_agent = Column(String(300), nullable=True)
    correlation_id = Column(String(64), nullable=True, index=True)
    path_params = Column(Text, nullable=True)



class MfaCredential(Base):
    """ZP-PRIV B08: one TOTP credential per user. The seed is encrypted with
    core/secretbox (purpose "mfa-totp"); confirmed_at is set only after the
    user proves possession with a valid code. last_used_step blocks replay
    of a code inside its own 30-second window."""

    __tablename__ = "mfa_credentials"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    type = Column(String(20), nullable=False, default="TOTP")
    secret_encrypted = Column(Text, nullable=False)
    enrolled_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    confirmed_at = Column(DateTime, nullable=True)
    last_used_step = Column(Integer, nullable=True)


class MfaRecoveryCode(Base):
    """Single-use recovery codes, stored only as SHA-256 hashes. Shown to the
    user exactly once, at generation."""

    __tablename__ = "mfa_recovery_codes"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    code_hash = Column(String(64), nullable=False, unique=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    used_at = Column(DateTime, nullable=True)


class RefreshTokenRecord(Base):
    """ZP-PRIV B08: refresh-token rotation with reuse detection. Every issued
    refresh token is a row; using one marks it used and issues its successor
    in the same family. Presenting an already-used (or revoked) token revokes
    the whole family — the signature of a stolen token being replayed."""

    __tablename__ = "auth_refresh_tokens"

    id = Column(Integer, primary_key=True, index=True)
    jti = Column(String(64), nullable=False, unique=True, index=True)
    family_id = Column(String(64), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    issued_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)
    revoke_reason = Column(String(40), nullable=True)
    # Risk signals for privileged re-authentication (hashes, never raw).
    client_fingerprint = Column(String(64), nullable=True)
    mfa_at = Column(Integer, nullable=True)


class GooglePending(Base):
    """Short-lived hold for a Google profile between the OAuth callback and
    the registration page. A user who signs in with Google but has no Zoiko
    account yet is sent to /register?pending=<token> to finish org signup.
    Single-use and short-lived (10 minutes)."""

    __tablename__ = "google_pending"

    id = Column(Integer, primary_key=True, index=True)
    # Unguessable one-time token passed as ?pending= on the register URL.
    token = Column(String(64), unique=True, index=True, nullable=False)
    email = Column(String(200), nullable=False, index=True)
    google_id = Column(String(255), nullable=False)
    given_name = Column(String(120), nullable=True)
    family_name = Column(String(120), nullable=True)
    picture = Column(String(500), nullable=True)
    # "register" (finish org signup) or "login" (no account, offered signup).
    mode = Column(String(20), nullable=False, default="register", server_default="register")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    consumed_at = Column(DateTime, nullable=True)


class OAuthIdentity(Base):
    """A Microsoft or Apple identity linked to a user (Google keeps its own
    users.google_id column). One row per (provider, subject); a user may have
    several. ``provider_email`` is the address the provider reported, kept so
    an Apple "Hide My Email" relay address stays known even when the user
    registered with a separate work email."""

    __tablename__ = "user_oauth_identities"
    __table_args__ = (UniqueConstraint("provider", "subject", name="uq_user_oauth_identity_provider_subject"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(20), nullable=False)  # "microsoft" | "apple"
    subject = Column(String(255), nullable=False)
    provider_email = Column(String(200), nullable=True)
    is_private_relay = Column(Boolean, nullable=False, default=False, server_default=false())
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class OAuthPending(Base):
    """Short-lived hold for a Microsoft / Apple profile between the provider's
    callback and the registration page — the same role GooglePending plays for
    Google. Single-use, 10 minutes."""

    __tablename__ = "oauth_pending"

    id = Column(Integer, primary_key=True, index=True)
    token = Column(String(64), unique=True, index=True, nullable=False)
    provider = Column(String(20), nullable=False)
    subject = Column(String(255), nullable=False)
    email = Column(String(200), nullable=False, index=True)
    given_name = Column(String(120), nullable=True)
    family_name = Column(String(120), nullable=True)
    is_private_relay = Column(Boolean, nullable=False, default=False, server_default=false())
    mode = Column(String(20), nullable=False, default="register", server_default="register")
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    consumed_at = Column(DateTime, nullable=True)


class OrganizationSsoDomain(Base):
    """An email domain whose users sign in through their organization's own
    identity provider. ``login_url`` is the IdP-initiated sign-in address the
    "Continue with Company SSO" button sends them to. Rows are created when an
    organization's SSO is set up (after its account exists); a domain belongs
    to at most one organization."""

    __tablename__ = "organization_sso_domains"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    domain = Column(String(253), nullable=False, unique=True, index=True)
    login_url = Column(String(500), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default=true())
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


# ── Login identity bookkeeping (multi-organization M1/M2) ───────────────────
# Every new user row is linked to the identity of its email. An identity that is
# already used by ANOTHER user row is joined ONLY when the multi-organization
# code (auth/memberships.py) marks the new row with that identity on purpose
# (``user._join_identity_id``), after checking who is asking. Anything else that
# tries to create a second row for an existing email is refused with an
# IntegrityError - the same outcome as the old UNIQUE(users.email), now also for
# case variants. So no code path can silently attach an account to somebody
# else's login.
from sqlalchemy import event as _sa_event  # noqa: E402

DUPLICATE_LOGIN_EMAIL = "An account with this email already exists."


def _refuse_duplicate_email():
    from sqlalchemy.exc import IntegrityError

    raise IntegrityError("users.email", None, Exception(DUPLICATE_LOGIN_EMAIL))


def _identity_table():
    return LoginIdentity.__table__


def _link_identity(connection, user) -> None:
    normalized = normalize_login_email(user.email)
    if not normalized:
        return
    ident, users_t = _identity_table(), User.__table__
    row = connection.execute(ident.select().where(ident.c.email_normalized == normalized)).first()
    if row is None:
        now = datetime.utcnow()
        result = connection.execute(ident.insert().values(email=str(user.email).strip(), email_normalized=normalized,
                                                          created_at=now, updated_at=now))
        user.identity_id = result.inserted_primary_key[0]
        return
    in_use = connection.execute(users_t.select().where(users_t.c.identity_id == row.id)
                                .with_only_columns(users_t.c.id).limit(1)).first()
    if in_use is None:
        user.identity_id = row.id                      # an orphan identity of this email: reuse it
        return
    if getattr(user, "_join_identity_id", None) == row.id:
        user.identity_id = row.id                      # a deliberate membership (auth/memberships.py)
        return
    _refuse_duplicate_email()


def _delete_identity_if_orphan(connection, identity_id) -> None:
    if identity_id is None:
        return
    users_t = User.__table__
    still_used = connection.execute(users_t.select().where(users_t.c.identity_id == identity_id)
                                    .with_only_columns(users_t.c.id).limit(1)).first()
    if still_used is None:
        connection.execute(_identity_table().delete().where(_identity_table().c.id == identity_id))


@_sa_event.listens_for(User, "before_insert")
def _user_before_insert(_mapper, connection, user):
    if getattr(user, "identity_id", None) is None:
        _link_identity(connection, user)


@_sa_event.listens_for(User, "before_update")
def _user_before_update(_mapper, connection, user):
    """An email change moves the row to the identity of the new email (never edits a shared identity)."""
    from sqlalchemy import inspect as _inspect

    history = _inspect(user).attrs.email.history
    if not history.has_changes():
        return
    user.identity_id = None
    _link_identity(connection, user)


@_sa_event.listens_for(User, "after_update")
def _user_after_update(_mapper, _connection, user):
    """After the row's UPDATE: the identity it left is removed if nobody else uses it."""
    from sqlalchemy import inspect as _inspect

    for old_identity in _inspect(user).attrs.identity_id.history.deleted or ():
        if old_identity is not None and old_identity != user.identity_id:
            _delete_identity_if_orphan(_connection, old_identity)


def hand_over_person_factor(connection, leaving_user_ids) -> int:
    """Multi-organization: the person's MFA authenticator (and recovery codes)
    is stored on ONE of their user rows. Before rows are deleted (user delete,
    organization delete), a confirmed authenticator on a leaving row moves to
    a surviving row of the same person, so deleting one organization never
    removes the person's authenticator for the others. Returns how many moved.
    A row with no other rows of the same person keeps today's behaviour (the
    factor is deleted with it)."""
    leaving = {int(i) for i in leaving_user_ids if i is not None}
    if not leaving:
        return 0
    users_t, cred_t, codes_t = User.__table__, MfaCredential.__table__, MfaRecoveryCode.__table__
    moved = 0
    for user_id in sorted(leaving):
        cred = connection.execute(cred_t.select().where(cred_t.c.user_id == user_id,
                                                        cred_t.c.confirmed_at.isnot(None))).first()
        if cred is None:
            continue
        identity_id = connection.execute(users_t.select().with_only_columns(users_t.c.identity_id)
                                         .where(users_t.c.id == user_id)).scalar()
        if identity_id is None:
            continue
        heir = connection.execute(users_t.select().with_only_columns(users_t.c.id)
                                  .where(users_t.c.identity_id == identity_id, users_t.c.id.notin_(leaving))
                                  .order_by(users_t.c.id).limit(1)).scalar()
        if heir is None:
            continue
        # The heir may hold an unfinished (unconfirmed) setup of its own: the
        # person's confirmed authenticator replaces it.
        connection.execute(codes_t.delete().where(codes_t.c.user_id == heir))
        connection.execute(cred_t.delete().where(cred_t.c.user_id == heir))
        connection.execute(cred_t.update().where(cred_t.c.user_id == user_id).values(user_id=heir))
        connection.execute(codes_t.update().where(codes_t.c.user_id == user_id).values(user_id=heir))
        moved += 1
    return moved


@_sa_event.listens_for(User, "before_delete")
def _user_before_delete(_mapper, connection, user):
    hand_over_person_factor(connection, {user.id})


@_sa_event.listens_for(User, "after_delete")
def _user_after_delete(_mapper, connection, user):
    _delete_identity_if_orphan(connection, getattr(user, "identity_id", None))


def delete_orphan_identities(db, identity_ids) -> int:
    """For raw-SQL deletes of users (organization delete): remove the identities left with no user row."""
    removed = 0
    for identity_id in {i for i in identity_ids if i is not None}:
        before = db.query(LoginIdentity.id).filter(LoginIdentity.id == identity_id).first()
        _delete_identity_if_orphan(db.connection(), identity_id)
        if before is not None and db.query(LoginIdentity.id).filter(LoginIdentity.id == identity_id).first() is None:
            removed += 1
    return removed


from app.core import audit_immutability as _audit_immutability  # noqa: E402

_audit_immutability.register(Base.metadata)
