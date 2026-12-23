"""
tests/test_super_admin_platform.py
------------------------------------
End-to-end coverage for the Super Admin platform section:

  1. Service Health — _service_health_report must report every registered
     background job, including the auth revoked-token cleanup sweep that
     runs at boot but was previously missing from the report (Gap #1).
  2. Integrations — list_integrations now reflects what this deployment
     actually has configured (Stripe/SMTP/Sentry/Assist), instead of an
     honest-but-empty placeholder.
  3. Security & Audit — security_audit_log applies actor/date filters at
     the SQL layer BEFORE paging (the old code filtered only the rows that
     survived `limit(page_size * page)`, so a filtered page could silently
     drop in-range rows), and total/pagination are exact across the four
     merged sources.

The two audit tables from assist/assisted_access must be registered on
Base.metadata BEFORE the `db` fixture runs create_all, so they are imported
at module level here (the fixture itself only imports organizations/auth/
payroll/billing models).
"""

from datetime import date, datetime

from app.config import settings
from app.modules.assist.models import AssistAuditEvent  # noqa: F401  (register table pre-create_all)
from app.modules.assisted_access.models import AssistedAccessAuditEvent  # noqa: F401
from app.modules.billing.models import BillingCommercialAuditEvent
from app.modules.payroll.models import TaxConfigurationAudit
from app.modules.super_admin.command_center_router import (
    _service_health_report,
    list_integrations,
    security_audit_log,
)


def _make_admin(db):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole

    admin = User(
        email="platform-auditor@example.com",
        hashed_password=hash_password("a-strong-password-1"),
        role=UserRole.SUPER_ADMIN,
        first_name="Super",
        last_name="Admin",
        phone="",
        is_active=True,
        is_verified=True,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return admin


def _make_second_user(db):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole

    other = User(
        email="other-actor@example.com",
        hashed_password=hash_password("a-strong-password-1"),
        role=UserRole.ORG_ADMIN,
        first_name="Other",
        last_name="Actor",
        phone="",
        is_active=True,
        is_verified=True,
    )
    db.add(other)
    db.commit()
    db.refresh(other)
    return other


def _seed_one_per_source(db, admin, org):
    """One row per audit source, at distinct ascending dates,
    so merge behavior and sorting are observable."""
    db.add(
        TaxConfigurationAudit(
            actor_id=admin.id,
            action="update",
            entity_type="tax_slab",
            entity_id=1,
            old_value={"rate": 0.1},
            new_value={"rate": 0.12},
            reason="Rate refresh",
            created_at=datetime(2026, 8, 1, 12, 0, 0),
        )
    )
    db.add(
        BillingCommercialAuditEvent(
            organization_id=org.id,
            actor_user_id=admin.id,
            event_type="subscription.created",
            payload={"plan": "professional"},
            created_at=datetime(2026, 8, 2, 12, 0, 0),
        )
    )
    db.add(
        AssistAuditEvent(
            organization_id=org.id,
            user_id=admin.id,
            event_type="assist.query",
            payload={"intent_id": "INT-1"},
            recorded_at=datetime(2026, 8, 3, 12, 0, 0),
        )
    )
    db.add(
        AssistedAccessAuditEvent(
            assisted_access_session_id=1,
            organization_id=org.id,
            actor_user_id=admin.id,
            event_type="ASSISTED_ACCESS_STARTED",
            method="GET",
            path="/api/v1/employees",
            status_code=200,
            recorded_at=datetime(2026, 8, 4, 12, 0, 0),
        )
    )
    db.commit()


# ── Service Health ─────────────────────────────────────────────────────────

def test_service_health_reports_all_seven_jobs(db):
    report = _service_health_report(db)

    assert report["database"]["status"] == "healthy"
    job_names = {job["job"] for job in report["scheduled_jobs"]}
    assert job_names == {
        "trial_expiry_sweep",
        "dunning_sweep",
        "bwm_aggregation",
        "assist_sweep",
        "support_access_sweep",
        "token_cleanup_sweep",
        "trial_reminder",          # billing overhaul P4: BIL-005 trial-ending reminders
    }
    for job in report["scheduled_jobs"]:
        assert job["state"] in {"unknown", "healthy", "stale", "error"}   # stale: a sweep run earlier in this process missed its schedule


# ── Integrations ───────────────────────────────────────────────────────────

def test_integrations_lists_configured_providers():
    result = list_integrations(_admin=None)

    slugs = {it["slug"] for it in result["integrations"]}
    assert {"stripe_billing", "email_smtp", "sentry", "assist_model"} <= slugs
    assert {"stripe_webhooks", "job_queue", "audit_anchor", "security_alert_email", "zoiko_one"} <= slugs
    for it in result["integrations"]:
        assert {"slug", "name", "configured", "status", "description"} <= set(it)
        assert isinstance(it["configured"], bool)
        assert it["status"]

    by_slug = {it["slug"]: it for it in result["integrations"]}
    assert by_slug["stripe_billing"]["configured"] == bool(settings.STRIPE_SECRET_KEY)
    assert by_slug["email_smtp"]["configured"] == bool(settings.SMTP_HOST)
    assert by_slug["sentry"]["configured"] == bool(settings.SENTRY_DSN)
    assert by_slug["assist_model"]["configured"] == bool(settings.ASSIST_MODEL_PROVIDER)

    connected = sum(1 for it in result["integrations"] if it["configured"])
    assert f"{connected} of {len(result['integrations'])}" in result["message"]


# ── Security & Audit ───────────────────────────────────────────────────────

def _ts(entry):
    return datetime.fromisoformat(entry["timestamp"].rstrip("Z"))


def test_audit_merges_all_sources_sorted_desc(db, organization):
    admin = _make_admin(db)
    _seed_one_per_source(db, admin, organization)

    result = security_audit_log(db=db, _admin=None)

    assert result["total"] == 4
    assert result["returned"] == 4
    sources = {e["source"] for e in result["entries"]}
    assert sources == {"compliance", "billing", "assist", "assisted_access"}

    assert all(e["timestamp"].endswith("Z") for e in result["entries"])
    stamps = [_ts(e) for e in result["entries"]]
    assert stamps == sorted(stamps, reverse=True)

    ordered = {e["source"]: e for e in result["entries"]}
    assert ordered["compliance"]["action"] == "update"
    assert ordered["assisted_access"]["detail"]["method"] == "GET"


def test_audit_source_filter_narrows(db, organization):
    admin = _make_admin(db)
    _seed_one_per_source(db, admin, organization)

    result = security_audit_log(source="billing", db=db, _admin=None)
    assert result["total"] == 1
    assert result["entries"][0]["source"] == "billing"
    assert result["entries"][0]["action"] == "subscription.created"


def test_audit_actor_filter_matches_across_sources(db, organization):
    admin = _make_admin(db)
    other = _make_second_user(db)
    _seed_one_per_source(db, admin, organization)
    db.add(
        TaxConfigurationAudit(
            actor_id=other.id,
            action="create",
            # A platform entity type: tenant/worker audit rows never reach the
            # Super Admin feed (ZP-PRIV B.1).
            entity_type="tax_slab",
            entity_id=2,
            created_at=datetime(2026, 8, 5, 12, 0, 0),
        )
    )
    db.commit()

    result = security_audit_log(actor_id=other.id, db=db, _admin=None)
    assert result["total"] == 1
    assert result["entries"][0]["actor_id"] == other.id
    assert result["entries"][0]["source"] == "compliance"


def test_audit_date_range_is_exact_when_many_out_of_range(db, organization):
    admin = _make_admin(db)
    # 5 rows inside range 08-10..08-12, plus 20 rows on 08-01 (outside).
    for i in range(20):
        db.add(
            TaxConfigurationAudit(
                actor_id=admin.id,
                action="create",
                entity_type="tax_slab",
                entity_id=100 + i,
                created_at=datetime(2026, 8, 1, 9, 0, 0),
            )
        )
    for day in range(10, 13):
        db.add(
            TaxConfigurationAudit(
                actor_id=admin.id,
                action="update",
                entity_type="tax_slab",
                entity_id=day,
                created_at=datetime(2026, 8, day, 9, 0, 0),
            )
        )
    db.commit()

    result = security_audit_log(
        start_date=date(2026, 8, 10),
        end_date=date(2026, 8, 12),
        db=db,
        _admin=None,
    )
    assert result["total"] == 3
    entry_days = sorted(_ts(e).day for e in result["entries"])
    assert entry_days == [10, 11, 12]


def test_audit_pagination_is_exact_over_union(db, organization):
    admin = _make_admin(db)
    for day in range(1, 8):
        db.add(
            TaxConfigurationAudit(
                actor_id=admin.id,
                action="create",
                entity_type="tax_slab",
                entity_id=day,
                created_at=datetime(2026, 7, day, 9, 0, 0),
            )
        )
    db.commit()

    page1 = security_audit_log(page=1, page_size=3, db=db, _admin=None)
    page2 = security_audit_log(page=2, page_size=3, db=db, _admin=None)
    page3 = security_audit_log(page=3, page_size=3, db=db, _admin=None)

    assert page1["total"] == 7
    assert [_ts(e).day for e in page1["entries"]] == [7, 6, 5]
    assert [_ts(e).day for e in page2["entries"]] == [4, 3, 2]
    assert [_ts(e).day for e in page3["entries"]] == [1]

    past_end = security_audit_log(page=3, page_size=5, db=db, _admin=None)
    assert past_end["returned"] == 0
    assert past_end["total"] == 7

def test_service_health_labels_summary_stale_and_utc(db):
    from datetime import datetime, timedelta

    from app.modules.super_admin.command_center_router import _job_health, service_health

    report = service_health(db=db, _admin=None)
    assert report["checked_at"].endswith("Z") and report["overall"] in ("healthy", "degraded", "error")
    assert sum(report["summary"].values()) == len(report["scheduled_jobs"]) == 7
    assert all(j["label"] and j["description"] and j["interval_seconds"] > 0 for j in report["scheduled_jobs"])
    now = datetime.utcnow()
    fresh = _job_health("support_access_sweep", {"last_run_at": now - timedelta(seconds=30)}, now)
    stale = _job_health("support_access_sweep", {"last_run_at": now - timedelta(hours=2)}, now)
    failed = _job_health("dunning_sweep", {"last_run_at": now, "last_error": "boom"}, now)
    assert (fresh["state"], stale["state"], failed["state"]) == ("healthy", "unknown", "error")
    assert stale["detail"] and "stale" in stale["detail"].lower()
    assert fresh["last_run_at"].endswith("Z")


def test_audit_includes_support_access_and_rejects_unknown_source(db, organization):
    import pytest

    from app.core.exceptions import BadRequestException
    from app.modules.super_admin.command_center_router import security_audit_log
    from app.modules.support_access.models import SupportAccessAuditEvent

    db.add(SupportAccessAuditEvent(event_type="REQUESTED", grant_id=7, organization_id=organization.id,
                                   actor_user_id=5, actor_role="support_operator", reason="r"))
    db.commit()
    result = security_audit_log(source="support_access", db=db, _admin=None)
    assert result["total"] == 1 and result["entries"][0]["entity_id"] == 7
    assert result["entries"][0]["detail"] == {"actor_role": "support_operator", "requested_by_user_id": None}
    assert {s["key"] for s in result["sources"]} >= {"support_access", "compliance"}
    with pytest.raises(BadRequestException):
        security_audit_log(source="nope", db=db, _admin=None)


# ── Several worker processes: one scheduler leader ─────────────────────────

class _FakeLockDb:
    """Stands in for PostgreSQL pg_try_advisory_xact_lock across 'processes':
    the lock belongs to whichever open transaction took it first."""

    def __init__(self):
        self.holder = None
        self.dialect = type("D", (), {"name": "postgresql"})()

    def connect(self):
        db = self

        class Conn:
            def begin(self):
                conn = self

                class Trans:
                    def rollback(self):
                        if db.holder is conn:
                            db.holder = None
                return Trans()

            def execute(self, statement, params=None):
                if "pg_try_advisory_xact_lock" in str(statement):
                    got = db.holder in (None, self)
                    if got:
                        db.holder = self
                    return type("R", (), {"scalar": lambda _self: got})()
                return None

            def close(self):
                if db.holder is self:
                    db.holder = None
        return Conn()


def test_only_one_worker_runs_the_schedulers_and_another_takes_over():
    import time

    from app.database import SchedulerLeader

    lock_db, events = _FakeLockDb(), []
    first = SchedulerLeader(lambda: events.append("start-1"), lambda: events.append("stop-1"),
                            bind=lock_db, heartbeat_seconds=0.05)
    second = SchedulerLeader(lambda: events.append("start-2"), lambda: events.append("stop-2"),
                             bind=lock_db, heartbeat_seconds=0.05)
    first.begin()
    second.begin()
    time.sleep(0.2)
    assert events == ["start-1"] and first.leading and not second.leading

    first.end()                       # the leading worker exits: its lock is released
    deadline = time.time() + 2
    while not second.leading and time.time() < deadline:
        time.sleep(0.05)
    second.end()
    assert events == ["start-1", "stop-1", "start-2", "stop-2"]


def test_sqlite_single_process_always_runs_the_schedulers(db):
    from app.database import SchedulerLeader

    events = []
    leader = SchedulerLeader(lambda: events.append("start"), lambda: events.append("stop"), bind=db.get_bind())
    leader.begin()
    leader.end()
    assert events == ["start", "stop"]


def test_follower_reports_the_job_status_the_leader_published(db, monkeypatch):
    import json
    from datetime import timedelta

    from app import database
    from app.modules.super_admin.command_center_router import SCHEDULER_STATUS_KEY
    from app.modules.super_admin.models import PlatformSetting

    now = datetime.utcnow()
    db.add(PlatformSetting(key=SCHEDULER_STATUS_KEY, value=json.dumps({
        "published_at": now.isoformat(),
        "jobs": {"dunning_sweep": {"last_run_at": (now - timedelta(seconds=30)).isoformat(),
                                   "last_success_at": now.isoformat(), "last_error": None}},
    })))
    db.commit()

    monkeypatch.setattr(database, "scheduler_leader_active", False)
    jobs = {j["job"]: j for j in _service_health_report(db)["scheduled_jobs"]}
    assert jobs["dunning_sweep"]["state"] == "healthy"
    assert len(jobs) == 7

    # The leader reports its own trackers, never the stored snapshot.
    monkeypatch.setattr(database, "scheduler_leader_active", True)
    from app.modules.billing import scheduler as billing_scheduler
    monkeypatch.setattr(billing_scheduler, "dunning_last_run_status",
                        {"last_run_at": None, "last_success_at": None, "last_error": None})
    jobs = {j["job"]: j for j in _service_health_report(db)["scheduled_jobs"]}
    assert jobs["dunning_sweep"]["state"] == "unknown"


def test_follower_ignores_an_old_published_status(db, monkeypatch):
    import json
    from datetime import timedelta

    from app import database
    from app.modules.billing import scheduler as billing_scheduler
    from app.modules.super_admin.command_center_router import SCHEDULER_STATUS_KEY
    from app.modules.super_admin.models import PlatformSetting

    old = datetime.utcnow() - timedelta(hours=1)
    db.add(PlatformSetting(key=SCHEDULER_STATUS_KEY, value=json.dumps({
        "published_at": old.isoformat(),
        "jobs": {"dunning_sweep": {"last_run_at": old.isoformat(), "last_success_at": None, "last_error": None}},
    })))
    db.commit()
    monkeypatch.setattr(database, "scheduler_leader_active", False)
    monkeypatch.setattr(billing_scheduler, "dunning_last_run_status",
                        {"last_run_at": None, "last_success_at": None, "last_error": None})
    jobs = {j["job"]: j for j in _service_health_report(db)["scheduled_jobs"]}
    assert jobs["dunning_sweep"]["state"] == "unknown"
