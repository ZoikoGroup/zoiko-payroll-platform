"""
tests/test_batchC2_lifecycle_emails.py
-------------------------------
Billing lifecycle emails: each event sends once to the right people, with a bell; daily job; switches.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="lc_test_")
os.environ["PAYROLL_DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'test.sqlite3')}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_FROM_EMAIL"] = ""
os.environ["ASSIST_SWEEP_ENABLED"] = "false"
os.environ["TRIAL_SWEEP_ENABLED"] = "false"
os.environ["STRIPE_SECRET_KEY"] = "sk_test_FAKE"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_saved_app_modules = {m: mod for m, mod in sys.modules.items() if m == "app" or m.startswith("app.")}
for _m in list(_saved_app_modules):
    del sys.modules[_m]

import pytest  # noqa: E402
import stripe  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.engine import make_url as _make_url  # noqa: E402

from app.main import app  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine, initialize_database  # noqa: E402
from app.modules.auth.models import User, UserRole  # noqa: E402
from app.modules.billing import plan_catalog  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent,
    BillingPriceCatalogItem,
    BillingSubscription,
    CatalogItemStatus,
    SubscriptionStatus,
)
from app.modules.organizations.models import Organization  # noqa: E402
from tests._mfa_login import mfa_login  # noqa: E402

assert _make_url(engine.url).get_backend_name() == "sqlite", engine.url

import json  # noqa: E402
from datetime import date  # noqa: E402

from app.modules.auth.models import User as _User, UserRole as _Role  # noqa: E402
from app.modules.billing import lifecycle_emails as le  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent as _Audit, BillingSubscription as _Sub, InAppNotification)
from app.modules.communications.models import CommunicationEvent  # noqa: E402
from app.services import email_service  # noqa: E402

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="lc-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Lc", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_LC_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-LC", component_type="PROFESSIONAL", currency="USD",
                                unit_amount=Decimal("50.00"), status=CatalogItemStatus.PUBLISHED.value))
_db.commit()
_n = {"i": 0}



# ── Module isolation (same pattern as test_billing_sync_stripe.py) ───────────
_fresh_app_modules = {m: mod for m, mod in sys.modules.items() if m == "app" or m.startswith("app.")}
for _m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
    del sys.modules[_m]
sys.modules.update(_saved_app_modules)
del _saved_app_modules


@pytest.fixture(scope="module", autouse=True)
def _own_app_modules():
    outside = {m: sys.modules[m] for m in list(sys.modules) if m == "app" or m.startswith("app.")}
    for m in outside:
        del sys.modules[m]
    sys.modules.update(_fresh_app_modules)
    try:
        yield
    finally:
        for m in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
            del sys.modules[m]
        sys.modules.update(outside)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c



_k = {"i": 0}
_SENT = []          # every email the template layer was asked to send: (to, template, context, attachments)


@pytest.fixture(autouse=True)
def _capture_mail():
    _SENT.clear()

    def fake(email, template_name, context, db=None, organization_id=None, attachments=None, **kw):
        _SENT.append((email, template_name, context, attachments))
        return True

    with patch.object(email_service, "send_approval_email", side_effect=fake):
        yield


def _org(admins=2):
    _k["i"] += 1
    org = Organization(organization_name=f"Lc Org {_k['i']}", organization_code=f"LC{_k['i']:03d}", country="Singapore",
                       is_active=True, billing_classification="COMMERCIAL_ACTIVE", charge_enabled=True)
    _db.add(org)
    _db.flush()
    for n in range(admins):
        _db.add(_User(email=f"lc{org.id}-{n}@example.com", hashed_password=hash_password("strong-password"),
                      role=_Role.ORG_ADMIN, first_name="O", last_name="A", organization_id=org.id, is_active=True))
    _db.commit()
    return org


def _sub(org, *, end_in=30, status="ACTIVE", stripe="sub_x", cancel=False, trial_end_ago=None):
    now = datetime.utcnow()
    end = now - timedelta(days=trial_end_ago) if trial_end_ago is not None else now + timedelta(days=end_in)
    s = _Sub(organization_id=org.id, plan_version_id=_version.id, status=status,
             stripe_subscription_id=(stripe + str(org.id)) if stripe else None,
             current_period_start=end - timedelta(days=30), current_period_end=end,
             cancel_requested_at=now if cancel else None)
    _db.add(s)
    _db.commit()
    return s


def _to(org):
    return sorted(e for e, *_ in _SENT)


def _dups(event):
    _db.expire_all()
    return _db.query(CommunicationEvent).filter_by(event_type=event, outcome="skipped_duplicate").count()


def _bells(org, kind):
    _db.expire_all()
    return _db.query(InAppNotification).filter_by(organization_id=org.id, kind=kind).count()


def test_plan_started_sends_once_to_every_billing_contact_with_a_bell_and_the_tax_label():
    org = _org()
    sub = _sub(org)
    assert le.notify_subscription_started(_db, sub) == 2
    assert _to(org) == sorted([f"lc{org.id}-0@example.com", f"lc{org.id}-1@example.com"])
    ctx = _SENT[0][2]
    assert "Tax (not configured)" in ctx["details_panel"] and "USD 50.00 per month" in ctx["details_panel"]
    assert "Next invoice" in ctx["details_panel"] and _SENT[0][1] == "billing_lifecycle.html"
    assert _bells(org, "subscription_started") == 2
    n = len(_SENT)
    le.notify_subscription_started(_db, sub)                                   # a retry / second webhook
    assert len(_SENT) == n and _dups("billing.subscription_started") == 2      # logged as Duplicate skipped, nothing sent
    assert _bells(org, "subscription_started") == 2


def test_plan_changed_cancellation_scheduled_and_ended_each_send_once_with_a_bell():
    org = _org(admins=1)
    sub = _sub(org)
    le.notify_plan_changed(_db, sub, _version.id, _version.id)
    le.notify_cancellation_scheduled(_db, sub)
    le.notify_subscription_ended(_db, org.id, date.today(), obj=f"sub:{sub.id}:ended")
    for _ in range(2):                                                         # repeated deliveries change nothing
        le.notify_cancellation_scheduled(_db, sub)
        le.notify_subscription_ended(_db, org.id, date.today(), obj=f"sub:{sub.id}:ended")
    assert [t[2]["heading"] for t in _SENT] == ["Your plan was changed", "Your cancellation is scheduled", "Your subscription has ended"]
    assert "Access until" in _SENT[1][2]["details_panel"]
    for kind in ("plan_changed", "cancellation_scheduled", "subscription_ended"):
        assert _bells(org, kind) == 1


def test_issuing_entity_fills_the_footer_and_is_empty_when_not_configured():
    from app.modules.billing import issuing_entity
    org = _org(admins=1)
    le.notify_cancellation_scheduled(_db, _sub(org))
    assert _SENT[-1][2]["issuer_footer"] == ""                                  # nothing invented
    issuing_entity.save_entity(_db, {"legal_name": "Zoiko Test Pte Ltd", "address_lines": ["1 Test Road"],
                                     "tax_id": "T-1", "countries": [], "currencies": ["USD"]},
                               actor_user_id=_super.id, reason="test entity")
    org2 = _org(admins=1)
    le.notify_cancellation_scheduled(_db, _sub(org2))
    assert "Zoiko Test Pte Ltd" in _SENT[-1][2]["issuer_footer"]


def test_daily_job_sends_each_reminder_once_and_a_rerun_sends_nothing_new():
    d30, d7, other = _org(admins=1), _org(admins=1), _org(admins=1)
    _sub(d30, end_in=30)
    _sub(d7, end_in=7, cancel=True)
    _sub(other, end_in=20)                                                      # not a reminder day
    r1 = le.run_daily(_db)
    assert r1["sent"]["renewal_coming"] >= 1 and r1["sent"]["plan_ending"] >= 1
    heads = sorted(t[2]["heading"] for t in _SENT)
    assert "Your plan renews in 30 days" in heads and "Your plan ends in 7 days" in heads
    assert all(t[0] != f"lc{other.id}-0@example.com" for t in _SENT)
    n = len(_SENT)
    le.run_daily(_db)
    assert len(_SENT) == n                                                      # re-run: no new emails
    assert _dups("billing.renewal_upcoming") >= 1


def test_no_backlog_a_trial_that_ended_before_the_feature_ran_gets_no_email_but_one_ending_today_does():
    from app.modules.super_admin.models import PlatformSetting
    _db.query(PlatformSetting).filter_by(key=le.SINCE_KEY).delete()
    _db.commit()
    old, today_org = _org(admins=1), _org(admins=1)
    _sub(old, status="TRIALING", stripe=None, trial_end_ago=1)                  # ended yesterday, BEFORE the first run
    le.run_daily(_db)                                                           # first run: records today as "since"
    assert not any(t[0] == f"lc{old.id}-0@example.com" for t in _SENT)
    _sub(today_org, status="TRIALING", stripe=None, trial_end_ago=0)            # ends today, on/after "since"
    le.run_daily(_db)
    assert any(t[0] == f"lc{today_org.id}-0@example.com" and t[2]["heading"] == "Your trial has ended" for t in _SENT)
    assert _bells(today_org, "trial_ended") == 1


def test_a_type_switched_off_sends_nothing_and_no_bell_and_the_change_is_audited():
    org = _org(admins=1)
    sub = _sub(org)
    assert all(t["enabled"] for t in le.list_types(_db))                        # all ON by default
    with pytest.raises(Exception):
        le.save_switch(_db, "plan_changed", False, actor_user_id=_super.id, reason="x")      # reason required
    le.save_switch(_db, "plan_changed", False, actor_user_id=_super.id, reason="paused for wording review")
    le.notify_plan_changed(_db, sub, _version.id, _version.id)
    assert _SENT == [] and _bells(org, "plan_changed") == 0
    assert not any(t[2]["heading"].startswith("Your plan was") for t in _SENT)
    ev = _db.query(_Audit).filter_by(event_type="BILLING_EMAIL_SWITCH_UPDATED").one()
    assert ev.payload["type"] == "plan_changed" and ev.payload["before"] is True and ev.payload["after"] is False
    le.save_switch(_db, "plan_changed", True, actor_user_id=_super.id, reason="wording approved")
    le.notify_plan_changed(_db, sub, _version.id, _version.id)
    assert any(t[2]["heading"].startswith("Your plan was") for t in _SENT)


def test_dunning_notices_are_not_controlled_by_these_switches():
    assert "billing.dunning_notice" not in {e for _l, evs in le.SWITCHABLE.values() for e in evs}
    assert le.is_enabled(_db, "billing.dunning_notice") is True


def test_super_admin_panel_lists_every_type_switches_with_a_reason_and_tests_only_to_me(client):
    _db.rollback()
    _db.close()
    h = _headers(client)
    listed = client.get("/api/super-admin/billing/billing-email-settings", headers=h).json()["types"]
    assert {t["key"] for t in listed} == set(le.SWITCHABLE) and all(t["enabled"] for t in listed)
    bad = client.put("/api/super-admin/billing/billing-email-settings", json={"key": "trial_ended", "enabled": False, "reason": ""}, headers=h)
    assert bad.status_code == 400
    r = client.post("/api/super-admin/billing/billing-email-settings/test", json={"key": "plan_changed"}, headers=h)
    assert r.status_code == 200 and r.json()["sent_to"] == "lc-super@example.com"
    assert [t[0] for t in _SENT] == ["lc-super@example.com"] and _SENT[0][2]["subject"].startswith("[TEST]")


def _headers(client):
    login = mfa_login(client, json={"email": "lc-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}
