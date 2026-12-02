"""
tests/test_billing_sync_stripe.py
-----------------------------------
Phase 3: Super Admin "Re-sync from Stripe"
(POST /super-admin/billing/organizations/{id}/sync-stripe).

A paying org whose renewal looks overdue usually missed a webhook. Re-sync
reads the subscription from Stripe and applies it with the same function the
customer.subscription.updated webhook uses (billing/router.py
apply_stripe_subscription_state). It never charges and never changes Stripe.

Hermetic SQLite, real MFA sign-in, Stripe patched.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="sync_stripe_test_")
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

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="sync-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Sync", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_SYNC_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-SYNC", component_type="PROFESSIONAL", currency="USD",
                                unit_amount=Decimal("50.00"), status=CatalogItemStatus.PUBLISHED.value))
_db.commit()
_n = {"i": 0}


def _org_with_sub(*, stripe_id="sub_sync", period_end_days=-40, status="ACTIVE"):
    _n["i"] += 1
    org = Organization(organization_name=f"Sync Org {_n['i']}", organization_code=f"SYNC{_n['i']:02d}",
                       country="Singapore", is_active=True, billing_classification="COMMERCIAL_ACTIVE",
                       charge_enabled=True)
    _db.add(org)
    _db.flush()
    sub = BillingSubscription(organization_id=org.id, plan_version_id=_version.id, status=status,
                              stripe_subscription_id=f"{stripe_id}_{_n['i']}" if stripe_id else None,
                              current_period_start=datetime.utcnow() - timedelta(days=70),
                              current_period_end=datetime.utcnow() + timedelta(days=period_end_days))
    _db.add(sub)
    _db.commit()
    return org, sub


def _stripe_state(sub_id, *, status="active", end_days=29):
    start = int((datetime.utcnow() - timedelta(days=1)).timestamp())
    end = int((datetime.utcnow() + timedelta(days=end_days)).timestamp())
    return {"id": sub_id, "status": status,
            "items": {"data": [{"current_period_start": start, "current_period_end": end,
                                "price": {"id": "price_SYNC_PRO"}}]}}


# ── Module isolation (same pattern as test_checkout_flow.py) ─────────────────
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


@pytest.fixture(scope="module")
def headers(client):
    login = mfa_login(client, json={"email": "sync-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def _registry_row(client, headers, org_id):
    r = client.get("/api/super-admin/billing/subscriptions", headers=headers)
    assert r.status_code == 200, r.text
    return next(row for row in r.json()["subscriptions"] if row["organization_id"] == org_id)


def test_overdue_renewal_is_cleared_by_resync(client, headers):
    org, sub = _org_with_sub()
    before = _registry_row(client, headers, org.id)
    assert before["renewal_overdue"] is True and before["billing_route"] == "stripe"

    with patch.object(stripe.Subscription, "retrieve", return_value=_stripe_state(sub.stripe_subscription_id)) as get, \
         patch.object(stripe.Subscription, "modify") as modify:
        r = client.post(f"/api/super-admin/billing/organizations/{org.id}/sync-stripe", headers=headers)
    assert r.status_code == 200, r.text
    row = r.json()
    assert row["organization_id"] == org.id and row["resolved_status"] == "ACTIVE"
    assert row["renewal_overdue"] is False
    get.assert_called_once_with(sub.stripe_subscription_id)
    modify.assert_not_called()                      # never changes anything on Stripe

    _db.expire_all()
    event = (_db.query(BillingCommercialAuditEvent)
             .filter(BillingCommercialAuditEvent.organization_id == org.id,
                     BillingCommercialAuditEvent.event_type == "SUBSCRIPTION_RESYNCED_FROM_STRIPE").one())
    assert event.actor_user_id == _super.id
    assert event.payload["before"]["status"] == "ACTIVE"
    assert event.payload["current_period_end"] > event.payload["before"]["current_period_end"]


def test_resync_applies_stripe_past_due(client, headers):
    org, sub = _org_with_sub()
    state = _stripe_state(sub.stripe_subscription_id, status="past_due", end_days=-5)
    with patch.object(stripe.Subscription, "retrieve", return_value=state):
        r = client.post(f"/api/super-admin/billing/organizations/{org.id}/sync-stripe", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["resolved_status"] == SubscriptionStatus.PAST_DUE.value
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one().status == "PAST_DUE"


def test_resync_without_a_stripe_subscription_is_404(client, headers):
    org, _ = _org_with_sub(stripe_id=None)
    with patch.object(stripe.Subscription, "retrieve") as get:
        r = client.post(f"/api/super-admin/billing/organizations/{org.id}/sync-stripe", headers=headers)
    assert r.status_code == 404, r.text
    get.assert_not_called()


def test_resync_requires_super_admin(client):
    org, _ = _org_with_sub()
    r = client.post(f"/api/super-admin/billing/organizations/{org.id}/sync-stripe")
    assert r.status_code in (401, 403), r.text
