"""
config.py
---------
Environment configuration for the standalone Zoiko Payroll Platform.

Fully independent of the main ZoikoOne platform: its own database
(PAYROLL_DATABASE_URL), its own JWT secret (PAYROLL_SECRET_KEY), its own
CORS origins and its own token namespace. Nothing here is shared with the
old repo's app.config.
"""

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Database (own, separate from the main platform) ────────────────
    PAYROLL_DATABASE_URL: str = ""
    # Neon (production/dev default) always requires SSL. A local/docker-
    # compose Postgres container has no SSL configured at all, so this must
    # be overridable rather than hardcoded — see docker-compose.yml's
    # backend service, which sets this to "disable".
    PAYROLL_DB_SSL_MODE: str = "require"
    # Connection pool PER PROCESS. With N uvicorn workers (WEB_CONCURRENCY)
    # the total is N x (size + overflow); keep it under Postgres max_connections.
    PAYROLL_DB_POOL_SIZE: int = 5
    PAYROLL_DB_MAX_OVERFLOW: int = 10

    # ── JWT / Auth (own secret — never reuse the main platform's) ──────
    PAYROLL_SECRET_KEY: str = "change-me-payroll-platform-secret"
    # Hong Kong identity-token key (D-19): HMAC key for the pseudonymous HKID /
    # passport token. Unset → derived from PAYROLL_SECRET_KEY under a fixed
    # domain label. Set a dedicated value in production.
    HK_IDENTITY_TOKEN_KEY: str = ""
    # Mexico (ZP-MX-ENG-001 Phase 3, MX-035): CSD / PAC / IDSE / SUA / bank
    # credentials are stored only as references into GCP Secret Manager
    # (comma-separated allowed schemes — production is GCP), never the secret.
    MX_SECRET_REF_SCHEMES: str = "gcp-sm://"
    # Readiness WARNING window before a Mexican credential/certificate expires
    # (a product setting, not statutory content).
    MX_CREDENTIAL_EXPIRY_WARNING_DAYS: int = 30
    # Mexico dormancy switch (Phase 4a). False = no organisation can become
    # Mexican and the Mexico organisation API refuses. Leave UNSET in
    # production until G1–G8 are signed; tests / local harnesses set it.
    MX_TENANT_ONBOARDING_ENABLED: bool = False
    # Brazil (ZP-BR-ENG-001 Phase 3): the eSocial A1 certificate and bank
    # credentials are stored only as references into GCP Secret Manager
    # (comma-separated allowed schemes), never the secret itself.
    BR_SECRET_REF_SCHEMES: str = "gcp-sm://"
    # Readiness WARNING window before a Brazilian credential/certificate expires
    # (a product setting, not statutory content).
    BR_CREDENTIAL_EXPIRY_WARNING_DAYS: int = 30
    # Brazil dormancy switch (brazil_dormancy). False = no organisation can
    # become Brazilian and the Brazil organisation API refuses. Leave UNSET in
    # production until G1–G8 are signed; tests / local harnesses set it.
    BR_TENANT_ONBOARDING_ENABLED: bool = False
    # Italy pause switch (italy_dormancy, owner decision 2026-12-08). False = Italy is paused everywhere: sign-up,
    # add-country, Italian employees, Italy payroll runs and the Italy write endpoints refuse. Existing data is kept;
    # set true and restart to resume.
    IT_TENANT_ONBOARDING_ENABLED: bool = False
    # Mexico pause switch (mexico_dormancy, owner decision 2026-12-10, "pause Mexico like Italy"). False = Mexico is
    # paused everywhere whatever MX_TENANT_ONBOARDING_ENABLED says: sign-up, add-country, Mexican employees, Mexico
    # payroll runs and the Mexico API refuse. Existing data is kept; set true and restart to resume.
    MX_JURISDICTION_ENABLED: bool = False
    # Brazil pause switch (brazil_dormancy, owner decision 2026-12-10, "pause Brazil like Mexico and Italy"). False =
    # Brazil is paused everywhere whatever BR_TENANT_ONBOARDING_ENABLED says: sign-up, Super Admin create, add-country,
    # Brazilian employees, Brazil payroll runs and the Brazil API refuse. Existing data is kept; set true to resume.
    BR_JURISDICTION_ENABLED: bool = False
    # ZA, JP, NZ, PL, MY and BE have no dormancy switch or canary list (gate
    # removal, owner decision 2026-11-25): like Spain they open on an Active
    # pack. Old *_TENANT_ONBOARDING_ENABLED / *_CANARY_ORG_IDS environment
    # variables are ignored (extra="ignore") and can be removed from deployments.
    # Japan My Number vault (ZP-JP-ENG-001 Phase 2). JSON object mapping key
    # version -> 32-byte key, e.g. {"1": "<32-byte key>"} from Secret Manager.
    # Empty = encrypt/decrypt/fingerprint refuse, so set it before any My Number is
    # written.
    JP_MY_NUMBER_KEYRING: str = ""
    # Japan My Number duplicate-detection key (32 bytes, Secret Manager). Never
    # rotated: fingerprints must stay comparable across keyring rotations.
    JP_MY_NUMBER_FINGERPRINT_KEY: str = ""
    # New Zealand IRD-number vault (ZP-NZ-ENG-001 Phase 2, nz_ird_number). JSON
    # object mapping key version -> 32-byte key from Secret Manager. Empty =
    # encrypt/decrypt/fingerprint refuse: set it before any IRD number is written.
    NZ_IRD_KEYRING: str = ""
    # IRD-number duplicate-detection key (32 bytes, Secret Manager). Never
    # rotated: fingerprints must stay comparable across keyring rotations.
    NZ_IRD_FINGERPRINT_KEY: str = ""
    # Belgium identifier vault (ZP-BE-ENG-001 Block A1, be_identifiers; spec §15, D14):
    # NISS / BIS and the employer's ONSS number are encrypted at rest. JSON object
    # mapping key version -> 32-byte key from Secret Manager. Empty = encrypt /
    # decrypt / fingerprint refuse: set it before any NISS is written. No
    # fallback to PAYROLL_SECRET_KEY or any other country's keyring.
    BE_IDENTIFIER_KEYRING: str = ""
    # Belgium duplicate-detection key (32 bytes, Secret Manager). Never rotated:
    # fingerprints must stay comparable across keyring rotations.
    BE_IDENTIFIER_FINGERPRINT_KEY: str = ""
    # Belgium DEMO pack (ZP-BE-ENG-001 Block E4): BE-DEMO-2026 ("DEMO — NOT FOR
    # PAYROLL") exists and is used only when this is true AND the environment is
    # not production; only the organisations listed in BE_DEMO_ORG_IDS
    # (comma-separated ids) may use it. Leave both unset in production.
    BE_DEMO_PACKS_ENABLED: bool = False
    BE_DEMO_ORG_IDS: str = ""
    # Poland identifier vault (ZP-PL-ENG-001 Phase 2, pl_identifiers; spec §13):
    # PESEL, employee NIP and the employer's ZUS contribution account (NRS) are
    # encrypted at rest. JSON object mapping key version -> 32-byte key from
    # Secret Manager. Empty = encrypt/decrypt/fingerprint refuse: set it before
    # any PESEL/NIP is written. No fallback to PAYROLL_SECRET_KEY.
    PL_IDENTIFIER_KEYRING: str = ""
    # Poland duplicate-detection key (32 bytes, Secret Manager). Never rotated:
    # fingerprints must stay comparable across keyring rotations.
    PL_IDENTIFIER_FINGERPRINT_KEY: str = ""
    # Malaysia identifier vault (ZP-MY-ENG-001 §15, my_identifiers - Phase 2):
    # NRIC / passport / TIN / EPF / SOCSO / work-pass numbers are encrypted at
    # rest. JSON object mapping key version -> 32-byte key from Secret Manager.
    # Empty = the vault refuses. No fallback to PAYROLL_SECRET_KEY.
    MY_IDENTIFIER_KEYRING: str = ""
    # Malaysia duplicate-detection key (32 bytes, Secret Manager). Never rotated.
    MY_IDENTIFIER_FINGERPRINT_KEY: str = ""
    # HMAC key for Mexican identity tokens (RFC / CURP / NSS) on the statutory
    # profile (Phase 4b, Q7). Required outside development/test once Mexico is
    # enabled — there is NO derived fallback in production. Secret Manager.
    MX_IDENTITY_TOKEN_KEY: str = ""
    ALGORITHM: str = "HS256"
    # Distinct issuer/token-namespace so tokens from this platform can
    # never be confused with (or accepted by) the main platform.
    JWT_ISSUER: str = "zoiko-payroll-platform"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    # ZP-PRIV B08: privileged roles (super_admin, support_operator,
    # platform_security, org_admin) get short access tokens, mandatory TOTP
    # and idle/new-device re-authentication on refresh.
    PRIVILEGED_ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    PRIVILEGED_REFRESH_IDLE_MINUTES: int = 30
    # Refresh-token reuse grace window. 0 = OFF (default): any reuse of a
    # rotated refresh token revokes the whole family (ZP-PRIV B08 reuse
    # detection). A positive value lets a retry within that many seconds
    # succeed instead - a deliberate weakening of B08; enable only with sign-off.
    REFRESH_TOKEN_ROTATION_GRACE_SECONDS: int = 0
    # Comma-separated CIDRs of reverse proxies / load balancers whose
    # CF-Connecting-IP / X-Real-IP / X-Forwarded-For headers are trusted for
    # the client address (core/correlation.extract_client_ip). Empty = trust
    # none: the socket peer is the client address (headers are spoofable).
    TRUSTED_PROXY_CIDRS: str = ""
    MFA_STEP_UP_MAX_AGE_SECONDS: int = 300
    MFA_CHALLENGE_TOKEN_MINUTES: int = 5
    # Multi-organization sign-in (one email, one user row per organization).
    # Off (default): every email has at most one account, exactly as before.
    # On: an invite to an existing email adds that person to the organization,
    # a signed-in person can create another organization, and sign-in asks
    # which organization to open. Each session stays bound to ONE user row and
    # ONE organization; switching ends the old session.
    MULTI_ORG_ENABLED: bool = False
    MULTI_ORG_MAX_ORGS_PER_EMAIL: int = 200
    ORG_SELECTION_TOKEN_MINUTES: int = 5
    # "enforce": privileged roles must enrol and pass TOTP at login.
    # "off" exists only for local development; production refuses it.
    # Two-step verification is switched off (owner decision 2026-10-19,
    # DEC-11). Set MFA_ENFORCEMENT=enforce to require an authenticator app
    # at sign-in for privileged roles and fresh codes for sensitive actions.
    MFA_ENFORCEMENT: str = "off"
    MFA_ISSUER_NAME: str = "Zoiko Payroll"
    # ZP-PRIV C.2: refuse to start when the database role bypasses row-level
    # security (superuser or BYPASSRLS). Off by default until the dedicated
    # NOBYPASSRLS application role is provisioned (docs/privacy/rls_runbook.md);
    # a CRITICAL log line is written either way.
    DB_RLS_REQUIRE_ENFORCED: bool = False

    # ── App Info ──────────────────────────────────────────────────────
    APP_NAME: str = "Zoiko Payroll Platform Backend"
    APP_VERSION: str = "1.0.0"
    # Default OFF: a server whose .env forgets DEBUG must never come up in
    # debug/local mode — that blocks all outbound email (core/outbound.py),
    # allows the SQLite fallback and skips the fail-closed secret-key guard.
    # Local development sets DEBUG=true or ENVIRONMENT=development explicitly
    # (backend/.env.example); the test suite sets it in tests/conftest.py.
    DEBUG: bool = False

    @field_validator("DEBUG", mode="before")
    @classmethod
    def normalize_debug(cls, value):
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"release", "prod", "production"}:
                return False
            if normalized in {"dev", "development"}:
                return True
        return value

    # ── Error tracking (Sentry) ─────────────────────────────────────────
    # Empty by default -- Sentry init is a no-op until this is set (see
    # main.py). Same "graceful when unconfigured" pattern as
    # ASSIST_MODEL_PROVIDER below: no behavior change for any environment
    # that hasn't opted in.
    SENTRY_DSN: str = ""

    # ── CORS ──────────────────────────────────────────────────────────
    PAYROLL_CORS_ORIGINS: str = (
        "http://localhost:5173,http://localhost:5174,http://localhost:5175,"
        "http://127.0.0.1:5173,http://127.0.0.1:5174,http://127.0.0.1:5175,"
        "http://192.168.31.148:5173,http://192.168.31.148:5174,http://192.168.31.148:5175,"
        "http://192.168.31.149:5173,http://192.168.31.149:5174,http://192.168.31.149:5175"
    )

    # ── Public-facing links (e.g. "Send Template" form-fill emails) ────
    FRONTEND_URL: str = "http://localhost:5173"

    # ── Google Sign-In (OAuth 2.0) ─────────────────────────────────────
    # Client credentials from Google Cloud Console. Authorized redirect URIs
    # must include the /auth/google/callback route for each environment.
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:5173/auth/google/callback"
    # Google OAuth endpoints (stable, no env override needed).
    GOOGLE_AUTH_URL: str = "https://accounts.google.com/o/oauth2/v2/auth"
    GOOGLE_TOKEN_URL: str = "https://oauth2.googleapis.com/token"
    GOOGLE_USERINFO_URL: str = "https://www.googleapis.com/oauth2/v2/userinfo"

    # ── Microsoft sign-in (Microsoft identity platform, OIDC code flow) ─
    # App registration in Microsoft Entra ID → "Accounts in any organizational
    # directory and personal Microsoft accounts" for MICROSOFT_TENANT=common
    # (or a tenant id / "organizations" / "consumers" to narrow it). Web
    # redirect URI: the API's /api/auth/microsoft/callback. Sign-in stays off
    # (button shown as unavailable) until both the id and secret are set.
    MICROSOFT_CLIENT_ID: str = ""
    MICROSOFT_CLIENT_SECRET: str = ""
    MICROSOFT_TENANT: str = "common"
    MICROSOFT_REDIRECT_URI: str = "http://localhost:8000/api/auth/microsoft/callback"

    # ── Sign in with Apple ─────────────────────────────────────────────
    # APPLE_CLIENT_ID is the Services ID (not the App ID). The client secret is
    # a short-lived ES256 JWT this server signs with the .p8 key below
    # (APPLE_PRIVATE_KEY: the PEM text; "\n" escapes are accepted). Return URL:
    # the API's /api/auth/apple/callback — Apple requires https and a real
    # domain (no localhost). For the welcome / receipt / invoice emails to
    # reach "Hide My Email" (privaterelay.appleid.com) addresses, register the
    # sending domain and From address under Apple's Private Email Relay
    # Service; the registration page also asks those users for a work email.
    APPLE_CLIENT_ID: str = ""
    APPLE_TEAM_ID: str = ""
    APPLE_KEY_ID: str = ""
    APPLE_PRIVATE_KEY: str = ""
    APPLE_REDIRECT_URI: str = "http://localhost:8000/api/auth/apple/callback"

    # ── Company SSO ────────────────────────────────────────────────────
    # Off until organization SSO is fully built (an SSO sign-in endpoint that
    # receives users back from their identity provider, and an admin screen
    # to configure it). While off, the "Continue with Company SSO" button is
    # hidden on the sign-in and registration pages and POST /auth/sso/discover
    # answers 404.
    COMPANY_SSO_ENABLED: bool = False

    # ── Email / SMTP ──────────────────────────────────────────────────
    SMTP_HOST: str = ""
    SMTP_PORT: str = "587"
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "no-reply@payroll.zoiko.example"
    SMTP_USE_TLS: str = "true"
    # F-10: in test and local modes (see app/core/outbound.py) nothing is
    # delivered unless this is true, and then only to the sandbox below
    # (e.g. Mailpit: docker run -p 1025:1025 -p 8025:8025 axllent/mailpit).
    LOCAL_MAIL_SANDBOX_ENABLED: bool = False
    LOCAL_MAIL_SANDBOX_HOST: str = "127.0.0.1"
    LOCAL_MAIL_SANDBOX_PORT: int = 1025

    # G5 F-6 / ZP-PRIV E02: audit rows are append-only. Decision 7 (recorded
    # 2026-10-19 by venu@zoikogroup.com): default OFF - an organisation
    # hard-delete never purges audit or security-event rows (it is refused
    # while they exist). Audit is kept 7 years and removed only by the explicit,
    # logged retention job (scripts/audit_retention.py), never under legal hold.
    AUDIT_PURGE_ON_ORG_HARD_DELETE: bool = False
    AUDIT_RETENTION_YEARS: int = 7
    # ZP-PRIV E03: comma-separated platform security mailbox(es) for alert
    # email; empty = Super Admin Alerts page only (no secondary channel).
    SECURITY_ALERT_EMAILS: str = ""
    # Optional external anchor bucket (retention-locked) for the security
    # event hash chain; empty = anchors recorded in the database only.
    SECURITY_ANCHOR_BUCKET: str = ""
    # ZP-PRIV F02: this deployment's home data region (decision 9).
    DATA_REGION: str = "EU"
    # ZP-PRIV D05: Zoiko One federation (integration pending - disabled
    # until both are set). PEM of the IdP's RS256 public key.
    FEDERATION_ISSUER: str = ""
    FEDERATION_PUBLIC_KEY_PEM: str = ""
    FEDERATION_MAX_TOKEN_SECONDS: int = 300
    # Worker data retention after termination / offboarding (decision 10).
    WORKER_DATA_RETENTION_YEARS: int = 7
    # Optional public https URL of the email logo (a hosted copy of
    # app/email_assets/zoikopayroll-logo-email.png). Empty (default): the logo
    # is embedded in every message as an inline CID image, so it renders even
    # when FRONTEND_URL is not publicly reachable.
    EMAIL_LOGO_URL: str = ""

    # ── Redis Cache ──────────────────────────────────────────────────────
    REDIS_URL: str = ""
    REDIS_TTL_SECONDS: int = 3600

    # ── Super Admin setup key ─────────────────────────────────────────
    # Required to run scripts/seed_super_admin.py and to create Super
    # Admin accounts. Never create a Super Admin through public /auth/register.
    SETUP_KEY: str = ""

    # ── Zoiko Payroll Assist ───────────────────────────────────────────
    # Deterministic engine is always available. When an OpenAI-compatible
    # provider is configured, the model gateway uses it to generate grounded
    # answers (with deterministic fallback on failure). Left empty by default.
    ASSIST_MODEL_PROVIDER: str = ""                 # "openai-compatible" | "" (deterministic only)
    ASSIST_MODEL_BASE_URL: str = ""                 # e.g. https://api.openai.com/v1
    ASSIST_MODEL_API_KEY: str = ""
    ASSIST_MODEL_NAME: str = "gpt-4o-mini"
    ASSIST_MODEL_TIMEOUT_SECONDS: int = 30
    ASSIST_POLICY_VERSION: str = "1.0.0"
    # Inbox that receives a notification whenever a chat conversation is
    # escalated to support (see confirm_handoff in modules/assist/service.py).
    # Left empty to skip the support-side notification (the requester's own
    # confirmation email still sends regardless).
    ASSIST_SUPPORT_EMAIL: str = ""
    # Background sweep of expired KB items / retention-expired sessions,
    # mirroring the existing manual admin endpoints (run_kb_expiry_sweep,
    # run_retention_cleanup) on a timer instead of requiring a click.
    ASSIST_SWEEP_ENABLED: bool = True
    ASSIST_SWEEP_INTERVAL_HOURS: int = 24
    # Platform-wide incident kill-switch for Assist (see modules/assist/router.py).
    # Live-toggleable via PlatformSetting, not just this startup default.
    ASSIST_KILL_SWITCH_ENABLED: bool = False

    # ── Trial lifecycle (modules/billing/trial_lifecycle.py) ────────────
    # GRACE_READONLY window length. Confirmed with product as the default;
    # the sweep stamps grace_period_ends_at = current_period_end + this many
    # days the first time it observes an expired trial.
    TRIAL_GRACE_PERIOD_DAYS: int = 7
    # Which plans the free trial uses. Configured here (not hardcoded in the
    # billing code) so adding custom plan codes never changes trial behaviour.
    TRIAL_EFFECTIVE_PLAN_CODE: str = "CORE"          # entitlements a trial runs on
    TRIAL_TARGET_PLAN_CODE: str = "PROFESSIONAL"     # plan scheduled at trial end by default
    # Background sweep of expired trials (ACTIVE → GRACE_READONLY → CLOSED),
    # mirroring the manual admin endpoint (POST /super-admin/billing/
    # trial-expiry-run) on a timer — same pattern as ASSIST_SWEEP_ENABLED.
    TRIAL_SWEEP_ENABLED: bool = True
    TRIAL_SWEEP_INTERVAL_HOURS: int = 24
    # BIL-005 "your free trial ends soon" for NO-CARD trials, N calendar days
    # (UTC) before the trial end (comma-separated). Trials with a card get it
    # from Stripe's customer.subscription.trial_will_end event instead.
    # Idempotent: each (trial, N) is emailed once however often the job runs.
    # Also off whenever TRIAL_SWEEP_ENABLED is off (same trial automation).
    TRIAL_REMINDER_ENABLED: bool = True
    LIFECYCLE_EMAIL_ENABLED: bool = True      # the daily date-based billing email job
    TRIAL_REMINDER_DAYS: str = "7,1"
    TRIAL_REMINDER_INTERVAL_HOURS: int = 6

    # ── Internal pack-expiry alert (modules/payroll/pack_expiry_alert.py) ─
    # Daily 06:00 UTC digest to Zoiko compliance ops when a statutory pack is within
    # PACK_EXPIRY_ALERT_DAYS of ending and no Active successor exists. Alert only: payroll
    # behaviour is unchanged. Recipients are comma-separated; empty = logged, no email.
    PACK_EXPIRY_ALERT_ENABLED: bool = True
    PACK_EXPIRY_ALERT_DAYS: int = 60
    PACK_EXPIRY_ALERT_EMAILS: str = ""

    # ── Revoked-token cleanup (modules/auth/scheduler.py) ───────────────
    # Deletes revoked_tokens rows once their own expires_at has passed --
    # same pattern as ASSIST_SWEEP_ENABLED/TRIAL_SWEEP_ENABLED above.
    TOKEN_CLEANUP_SWEEP_ENABLED: bool = True
    TOKEN_CLEANUP_SWEEP_INTERVAL_HOURS: int = 24

    # ── Entitlement enforcement rollout (modules/billing/entitlements.py) ──
    # "off": require_entitlement/require_scope_limit always pass. "warn"
    # (default): run the real check but only record a
    # BillingCommercialAuditEvent (ENTITLEMENT_WOULD_HAVE_BLOCKED) instead
    # of raising, so orgs already over a limit surface in the audit log
    # before anything actually blocks them. "enforce": raise
    # ForbiddenException as coded. Flipping "warn" -> "enforce" in
    # production is a deliberate, separate step (set the env var) once the
    # audit log shows no unexpected would-have-blocked events.
    BILLING_ENFORCEMENT_MODE: str = "warn"

    # ── Dunning (modules/billing/dunning.py) — Part 9 ───────────────────
    # PLACEHOLDER defaults, not a confirmed Finance decision — the spec
    # this was built from is explicit: "confirm exact timing with Finance,
    # don't invent silently." Named settings, not a hardcoded number, so
    # approving the real cadence is a config change, not a code change.
    # DEPRECATED and ignored: dunning days are now a Super Admin setting
    # (billing/dunning_policy.py). Kept only so an old .env still loads.
    DUNNING_WARN_AFTER_DAYS: int = 1
    DUNNING_RESTRICT_AFTER_DAYS: int = 7
    DUNNING_SUSPEND_AFTER_DAYS: int = 21
    DUNNING_SWEEP_ENABLED: bool = True
    DUNNING_SWEEP_INTERVAL_HOURS: int = 24

    # ── BWM aggregation (modules/billing/bwm.py) ─────────────────────────
    # Materializes billing_worker_month_records (Compute-only — never calls
    # a gateway), the persistence that feeds the Exceptions & Reconciliation
    # bwm_invoice_mismatches view and future invoicing. Runs the same batch
    # function the manual POST /super-admin/billing/aggregate-bwm admin
    # endpoint calls, mirroring ASSIST_SWEEP_ENABLED/TRIAL_SWEEP_ENABLED.
    BWM_AGGREGATION_ENABLED: bool = True
    BWM_AGGREGATION_INTERVAL_HOURS: int = 24

    # ── Self-service checkout (Stripe) ──────────────────────────────────
    STRIPE_SECRET_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    STRIPE_CHECKOUT_SUCCESS_URL: str = ""   # frontend route, e.g. .../checkout/success
    STRIPE_CHECKOUT_CANCEL_URL: str = ""    # frontend route, e.g. .../checkout/cancelled
    # Stripe Tax requires a configured account head-office address and tax
    # registration. Keep it opt-in so Checkout still works in local/test
    # accounts that have not completed that Stripe Dashboard setup.
    STRIPE_AUTOMATIC_TAX_ENABLED: bool = True

    # ── Assisted Access (SafeGuard — session takeover, time-boxed) ──────
    # Hard cap on how long a single support-assist session may live. The
    # spec treats indefinite access as unacceptable by construction: a
    # session is created with a fixed expires_at and MUST be re-requested
    # (new reason, new session, new token) once it lapses. The background
    # sweep auto-ends anything past this cap even if nobody manually ends it.
    ASSISTED_ACCESS_SESSION_MINUTES: int = 30
    # Consent / break-glass (launch readiness G5): how long a tenant has to
    # approve a CONSENT request (and the requester to activate it), and the
    # length of an emergency BREAK_GLASS session.
    ASSISTED_ACCESS_APPROVAL_WINDOW_MINUTES: int = 60
    ASSISTED_ACCESS_BREAK_GLASS_MINUTES: int = 60
    ASSISTED_ACCESS_SWEEP_ENABLED: bool = True
    ASSISTED_ACCESS_SWEEP_INTERVAL_MINUTES: int = 60

    # ── JIT Support Access (ZP-PRIV Part D) ─────────────────────────────
    # Hard maximum 30 minutes: a documented alternative to the checklist's
    # proposed 60, approved by venu@zoikogroup.com on 2026-10-15.
    SUPPORT_ACCESS_ALLOWED_MINUTES: str = "5,15,30"
    SUPPORT_ACCESS_MAX_MINUTES: int = 30
    SUPPORT_ACCESS_APPROVAL_WINDOW_MINUTES: int = 60
    # After approval the requester has this long to press Start session; the
    # 5/15/30-minute session clock only starts then.
    SUPPORT_ACCESS_START_WINDOW_MINUTES: int = 60
    SUPPORT_ACCESS_BREAK_GLASS_MINUTES: int = 30
    SUPPORT_ACCESS_BREAK_GLASS_REVIEW_HOURS: int = 24
    SUPPORT_ACCESS_MAX_EMPLOYEES: int = 10
    SUPPORT_ACCESS_LOGIN_DOMAIN: str = "support.zoikopayroll.com"
    SUPPORT_ACCESS_SWEEP_ENABLED: bool = True
    SUPPORT_ACCESS_SWEEP_INTERVAL_SECONDS: int = 60

    # ── Staging/test billing isolation (Part 11) ────────────────────────
    # When true: refuse to boot with a Stripe LIVE key, force seed/demo
    # data to synthetic values, and sandbox outbound billing email. See
    # the startup guard below and modules/billing/staging.py.
    STAGING_MODE: bool = False

    # Database hosts that are production. A development process (DEBUG=true or
    # ENVIRONMENT=development) refuses to start against any of them — see the
    # startup guard below. Comma-separated host names / IPs.
    PRODUCTION_DATABASE_HOSTS: str = "34.88.166.225"
    STAGING_SANDBOX_EMAIL: str = ""   # every outbound billing email is redirected here in staging

settings = Settings()


def _is_development_environment() -> bool:
    # Deliberately NOT identical to app/database.py's same-named function:
    # that one treats DEBUG=true as sufficient to count as "development"
    # even when ENVIRONMENT is explicitly set to something else (e.g.
    # "production") — fine for choosing a DB fallback, but it would make this
    # fail-closed secret-key guard never fire when ENVIRONMENT is set
    # correctly and DEBUG=true was left in .env. Here, an explicit ENVIRONMENT/APP_ENV
    # value is authoritative; DEBUG is consulted only when neither is set.
    import os
    env_name = (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "").strip().lower()
    if env_name:
        return env_name == "development"
    return bool(settings.DEBUG)


if settings.PAYROLL_SECRET_KEY == "change-me-payroll-platform-secret" and not _is_development_environment():
    raise RuntimeError(
        "PAYROLL_SECRET_KEY is still the placeholder default. Refusing to start outside a "
        "development environment — set a real PAYROLL_SECRET_KEY in your .env file."
    )


def _database_host(url: str) -> str:
    from urllib.parse import urlsplit

    try:
        return (urlsplit(url).hostname or "").strip().lower()
    except ValueError:
        return ""


def _production_database_hosts() -> set:
    return {h.strip().lower() for h in settings.PRODUCTION_DATABASE_HOSTS.split(",") if h.strip()}


if _is_development_environment() and _database_host(settings.PAYROLL_DATABASE_URL) in _production_database_hosts():
    # A development process (local server, alembic, a script) must never run
    # against the production database: startup jobs (trial / dunning sweeps,
    # usage aggregation, token cleanup) and every click would write real rows.
    # Point PAYROLL_DATABASE_URL at a local or staging database instead.
    raise RuntimeError(
        "Refusing to start: this is a development environment (DEBUG=true or "
        "ENVIRONMENT=development) but PAYROLL_DATABASE_URL points at the PRODUCTION database host "
        f"({_database_host(settings.PAYROLL_DATABASE_URL)}). Use a local or staging database."
    )


if settings.STAGING_MODE and settings.STRIPE_SECRET_KEY.startswith("sk_live_"):
    # Part 11 — a simple prefix check, hard-failing rather than warning.
    # A staging environment charging a real card (or a staging dunning
    # sweep emailing a real customer) is exactly the failure this guard
    # exists to make structurally impossible, not just logged.
    raise RuntimeError(
        "STAGING_MODE is enabled but STRIPE_SECRET_KEY is a LIVE key (sk_live_...). "
        "Refusing to start — staging must only ever use a Stripe TEST key (sk_test_...)."
    )


if settings.SUPPORT_ACCESS_MAX_MINUTES > 30 or settings.SUPPORT_ACCESS_BREAK_GLASS_MINUTES > 30:
    # ZP-PRIV D: 30 minutes is the hard maximum (approved alternative to 60).
    raise RuntimeError("Support access durations are capped at 30 minutes.")
