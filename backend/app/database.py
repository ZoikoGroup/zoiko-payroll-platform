"""
database.py
-----------
SQLAlchemy engine/session bootstrap for the standalone Payroll Platform.

Uses PAYROLL_DATABASE_URL (PostgreSQL in production; SQLite fallback in
development when the URL is empty). The schema is created fresh via
migrations/create_all on an empty database — there is no migration from,
or sync with, the main platform's database.
"""

import logging
import os
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import create_engine, exc, text  # type: ignore[import]
from sqlalchemy.orm import declarative_base, sessionmaker  # type: ignore[import]

from app.config import settings

logger = logging.getLogger("zoiko_payroll")


def _is_development_environment() -> bool:
    env_name = (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "").strip().lower()
    debug_flag = str(getattr(settings, "DEBUG", False)).strip().lower()
    return env_name == "development" or debug_flag in {"1", "true", "yes", "on"}


def resolve_database_url(raw_url: str | None = None) -> str:
    candidate_url = (raw_url or settings.PAYROLL_DATABASE_URL or "").strip()
    if not candidate_url:
        if _is_development_environment():
            logger.warning("PAYROLL_DATABASE_URL is empty. Using development SQLite fallback.")
            fallback_path = Path(__file__).resolve().parent / "data" / "payroll_dev.sqlite3"
            fallback_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{fallback_path.resolve()}"
        raise RuntimeError(
            "PAYROLL_DATABASE_URL is not configured. SQLite fallback is disabled in production. "
            "Please set PAYROLL_DATABASE_URL in your .env file."
        )

    parsed = urlparse(candidate_url)
    scheme = parsed.scheme.split("+")[0]
    if scheme in {"postgresql", "postgres"}:
        return candidate_url
    if candidate_url.startswith("sqlite"):
        return candidate_url
    if _is_development_environment():
        logger.warning("PAYROLL_DATABASE_URL has unrecognized scheme '%s'. Using development SQLite fallback.", scheme)
        fallback_path = Path(__file__).resolve().parent / "data" / "payroll_dev.sqlite3"
        fallback_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{fallback_path.resolve()}"
    raise RuntimeError(
        f"PAYROLL_DATABASE_URL has unrecognized scheme '{parsed.scheme}'. "
        "Please verify your PAYROLL_DATABASE_URL configuration."
    )


resolved_database_url = resolve_database_url()

if resolved_database_url.startswith("sqlite"):
    engine = create_engine(
        resolved_database_url,
        connect_args={"check_same_thread": False},
    )
else:
    # Per process: with several uvicorn workers the database sees
    # workers x (pool_size + max_overflow) connections at most, so these are
    # settable to stay under the server's max_connections.
    engine = create_engine(
        resolved_database_url,
        connect_args={"sslmode": settings.PAYROLL_DB_SSL_MODE},
        pool_pre_ping=True,
        pool_size=settings.PAYROLL_DB_POOL_SIZE,
        max_overflow=settings.PAYROLL_DB_MAX_OVERFLOW,
        pool_recycle=1800,
    )


SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


Base = declarative_base()

def _tables_exist() -> bool:
    """Check if core tables already exist (skip create_all if so)."""
    try:
        with engine.connect() as conn:
            result = conn.execute(
                text("SELECT 1 FROM information_schema.tables WHERE table_name = 'users' LIMIT 1")
            )
            return result.fetchone() is not None
    except Exception:
        return False


def initialize_database() -> None:
    """Create all tables on the fresh, empty database (create_all).

    Skips schema creation when tables already exist (migrated DB).
    See migrations/create_all/README.md.
    """
    try:
        if _tables_exist():
            logger.info("Existing tables detected — skipping schema creation.")
        else:
            Base.metadata.create_all(bind=engine)
            logger.info("Database tables initialized successfully.")
        _seed_reference_content()
    except exc.SQLAlchemyError as exc_info:
        logger.error("Database initialization failed: %s", exc_info)
        raise


def _seed_reference_content() -> None:
    """Seed Assist reference content (governed KB, capabilities, suggestions)."""
    try:
        from app.modules.assist import knowledge as assist_knowledge
        from app.modules.assist.models import (
            AssistCapability,
            AssistNotice,
            AssistSuggestion,
        )

        db = SessionLocal()
        try:
            assist_knowledge.ensure_default_kb(db)

            if db.query(AssistCapability).count() == 0:
                db.add_all(
                    [
                        AssistCapability(
                            capability_id="assist.answer",
                            name="Ask about payroll",
                            description="Explain payroll concepts and procedures using governed knowledge.",
                            risk_tier="A1",
                            requires_confirmation=0,
                            enabled=1,
                            order_index=1,
                        ),
                        AssistCapability(
                            capability_id="payroll.getRunReadiness",
                            name="Run readiness summary",
                            description="Summarize payroll run readiness and blockers.",
                            risk_tier="A1",
                            requires_confirmation=0,
                            enabled=1,
                            order_index=2,
                        ),
                        AssistCapability(
                            capability_id="payroll.listExceptions",
                            name="List exceptions",
                            description="List exceptions for a payroll run.",
                            risk_tier="A1",
                            requires_confirmation=0,
                            enabled=1,
                            order_index=3,
                        ),
                        AssistCapability(
                            capability_id="payroll.assignException",
                            name="Assign exception",
                            description="Assign an exception to an owner for follow-up.",
                            risk_tier="A3",
                            requires_confirmation=1,
                            enabled=1,
                            order_index=4,
                        ),
                        AssistCapability(
                            capability_id="payroll.addExceptionNote",
                            name="Add exception note",
                            description="Attach a note to an exception.",
                            risk_tier="A3",
                            requires_confirmation=1,
                            enabled=1,
                            order_index=5,
                        ),
                        AssistCapability(
                            capability_id="case.createHandoff",
                            name="Create handoff",
                            description="Create a handoff to a support or compliance team.",
                            risk_tier="A3",
                            requires_confirmation=1,
                            enabled=1,
                            order_index=6,
                        ),
                    ]
                )
                db.commit()

            if db.query(AssistSuggestion).count() == 0:
                db.add_all(
                    [
                        AssistSuggestion(
                            intent_id="run.readiness",
                            context_type="PAYROLL_RUN",
                            prompt="Is the payroll run ready for approval?",
                            position=1,
                        ),
                        AssistSuggestion(
                            intent_id="exception.list",
                            context_type="PAYROLL_RUN",
                            prompt="What exceptions exist on this run?",
                            position=2,
                        ),
                        AssistSuggestion(
                            intent_id="run.status",
                            context_type="PAYROLL_RUN",
                            prompt="What is the current status of this run?",
                            position=3,
                        ),
                        AssistSuggestion(
                            intent_id="kb.answer",
                            context_type="GLOBAL",
                            prompt="Can Assist approve payroll or release payments?",
                            position=4,
                        ),
                        AssistSuggestion(
                            intent_id="variance.compare",
                            context_type="GLOBAL",
                            prompt="Compare this payroll period with the previous one.",
                            position=5,
                        ),
                    ]
                )
                db.commit()

            if db.query(AssistNotice).count() == 0:
                db.add(
                    AssistNotice(
                        notice_version="assist-policy-1.0.0",
                        title="Assist policy notice",
                        content=(
                            "Zoiko Payroll Assist is governed: it explains, finds and prepares payroll work, "
                            "but it can never approve payroll, release payments, submit filings or change "
                            "protected data. All controlled actions are previewed and confirmed by you before "
                            "execution. Verify material decisions against the authoritative payroll record."
                        ),
                        required=1,
                    )
                )
                db.commit()
        finally:
            db.close()
    except Exception as exc_info:  # noqa: BLE001
        logger.error("Failed to seed Assist reference content: %s", exc_info)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ── One scheduler process per database ──────────────────────────────────────
# The in-process schedulers (billing dunning / trial / lifecycle emails, token
# cleanup, Assist, Support Access, pack-expiry alert) and the one-off startup
# jobs must run in ONE process only: with several uvicorn workers each would
# otherwise send every email once per worker.
#
# The process holding a PostgreSQL transaction-level advisory lock leads. The
# lock lives in a transaction that stays open (a SELECT 1 every heartbeat), so
# it also holds through a transaction-mode pooler (PgBouncer / Neon pooler),
# where a session-level lock would follow the pooled server connection to
# other clients. Followers retry; if the leader's connection dies, the leader
# stops its schedulers and another process takes over. SQLite (local dev and
# tests) is one process: it always leads, exactly as before.

SCHEDULER_LOCK_KEY = 7_204_311_028  # fixed, arbitrary bigint for pg_try_advisory_xact_lock

# True in the process that currently runs the schedulers (always, on SQLite).
# Service Health reads it: a follower reports the leader's published job status.
scheduler_leader_active = False


class SchedulerLeader:
    def __init__(self, start, stop, *, publish=None, bind=None, heartbeat_seconds: float = 30.0):
        import threading

        self._start, self._stop, self._publish = start, stop, publish
        self._bind = bind if bind is not None else engine
        self._heartbeat = heartbeat_seconds
        self._conn = None
        self._trans = None
        self._closing = threading.Event()
        self._thread = None
        self.leading = False

    def _try_acquire(self) -> bool:
        conn = self._bind.connect()
        trans = conn.begin()
        try:
            got = bool(conn.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": SCHEDULER_LOCK_KEY}).scalar())
        except Exception:
            trans.rollback()
            conn.close()
            raise
        if not got:
            trans.rollback()
            conn.close()
            return False
        self._conn, self._trans = conn, trans
        return True

    def _release(self) -> None:
        for close in (lambda: self._trans.rollback(), lambda: self._conn.close()):
            try:
                close()
            except Exception:  # noqa: BLE001 - the connection may already be gone
                pass
        self._conn = self._trans = None

    def _set_leading(self, value: bool) -> None:
        global scheduler_leader_active
        self.leading = value
        scheduler_leader_active = value

    def _lead(self) -> None:
        self._set_leading(True)
        logger.info("[scheduler-leader] this process runs the schedulers (pid %s)", os.getpid())
        try:
            self._start()
        except Exception:  # noqa: BLE001
            logger.exception("[scheduler-leader] a scheduler failed to start")
        self._publish_status()

    def _publish_status(self) -> None:
        if self._publish is None:
            return
        try:
            self._publish()
        except Exception:  # noqa: BLE001 - status sharing must never stop the schedulers
            logger.warning("[scheduler-leader] could not publish the job status", exc_info=True)

    def _step_down(self) -> None:
        self._set_leading(False)
        try:
            self._stop()
        except Exception:  # noqa: BLE001
            logger.exception("[scheduler-leader] a scheduler failed to stop")
        self._release()

    def _watch(self) -> None:
        while not self._closing.wait(self._heartbeat):
            try:
                if self.leading:
                    self._conn.execute(text("SELECT 1"))
                    self._publish_status()
                elif self._try_acquire():
                    self._lead()
            except Exception:  # noqa: BLE001
                if self.leading:
                    logger.warning("[scheduler-leader] lost the lock connection; stopping schedulers here")
                    self._step_down()
                else:
                    logger.warning("[scheduler-leader] could not check the scheduler lock; retrying", exc_info=True)

    def begin(self) -> None:
        import threading

        if self._bind.dialect.name != "postgresql":
            self._lead()
            return
        try:
            got = self._try_acquire()
        except Exception:  # noqa: BLE001
            logger.warning("[scheduler-leader] could not take the scheduler lock; will retry", exc_info=True)
            got = False
        if got:
            self._lead()
        else:
            logger.info("[scheduler-leader] another process runs the schedulers (pid %s waits)", os.getpid())
        self._thread = threading.Thread(target=self._watch, name="scheduler-leader", daemon=True)
        self._thread.start()

    def end(self) -> None:
        self._closing.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        if self.leading:
            self._step_down()


def check_connection() -> bool:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


# ── Model registration ─────────────────────────────────────────────────────
# Imported LAST (after every helper is defined) so that the payroll
# sub-package __init__ files — which eagerly import their routers, which in
# turn import get_db/SessionLocal from app.database — never see this module
# in a partially-initialized state. The standalone platform owns exactly
# these modules; nothing from the old platform (hr / employee / billing /
# comply / insights / time) is imported at runtime.
import app.modules.auth.models  # noqa: F401,E402
import app.modules.organizations.models  # noqa: F401,E402
import app.modules.super_admin.models  # noqa: F401,E402
import app.modules.payroll.models  # noqa: F401,E402
import app.modules.payroll.policy.models  # noqa: F401,E402
import app.modules.payroll.enterprise.models  # noqa: F401,E402
import app.modules.payroll.mail.models  # noqa: F401,E402
import app.modules.assist.models  # noqa: F401,E402
import app.modules.billing.models  # noqa: F401,E402
import app.modules.assisted_access.models  # noqa: F401,E402
import app.modules.support_access.models  # noqa: F401,E402
import app.modules.security.models  # noqa: F401,E402
import app.modules.communications.models  # noqa: F401,E402

# Registers the Session "after_begin" listener that sets app.rls_mode /
# app.tenant_id on every PostgreSQL transaction. It used to be imported only
# lazily (inside app.core.authz.policy functions), so until the first
# authenticated request ran, public requests - registration among them - ran
# with no mode at all: under strict RLS (zoiko_rls_settings.unset_mode = '')
# they were denied ("new row violates row-level security policy for table
# organization_jurisdictions"). Importing it here makes it independent of
# request order.
import app.core.authz.tenant_context  # noqa: F401,E402



def check_row_level_security(bind=None) -> dict:
    """ZP-PRIV C.2: report whether PostgreSQL will actually enforce the RLS
    policies for this connection's role. Superusers and BYPASSRLS roles skip
    every policy, so the data-layer guarantee depends on the role."""
    target = bind or engine
    if target.dialect.name != "postgresql":
        return {"dialect": target.dialect.name, "enforced": None}
    with target.connect() as conn:
        row = conn.execute(text(
            "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
        )).first()
        policies = conn.execute(text(
            "SELECT count(*) FROM pg_policies WHERE schemaname = current_schema() AND policyname = 'zoiko_rls'"
        )).scalar() or 0
    role, is_super, bypass = (row or (None, None, None))
    enforced = bool(policies) and not is_super and not bypass
    report = {"dialect": "postgresql", "role": role, "superuser": bool(is_super),
              "bypassRls": bool(bypass), "policies": int(policies), "enforced": enforced}
    if not enforced:
        logger.critical(
            "[rls] Row-level security is NOT enforced for role %s (superuser=%s bypassrls=%s policies=%s). "
            "Connect as the NOBYPASSRLS application role - see docs/privacy/rls_runbook.md.",
            role, is_super, bypass, policies)
        if settings.DB_RLS_REQUIRE_ENFORCED:
            raise RuntimeError("Row-level security is not enforced for the database role; refusing to start.")
    return report
