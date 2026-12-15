"""
tests/test_batchA2_webhook_safety.py
------------------------------
Batch A item 2: insert-first webhook dedupe (unique event id), livemode/key
mismatch rejection, every branch leaves an audit row. Stripe is patched.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="wh_stripe_test_")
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

_super = User(email="wh-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Wh", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_WH_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-WH", component_type="PROFESSIONAL", currency="USD",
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


@pytest.fixture(scope="module")
def headers(client):
    login = mfa_login(client, json={"email": "wh-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}



from app.modules.billing.models import BillingCommercialAuditEvent as _Audit, BillingStripeEvent  # noqa: E402


def _post(client, event):
    with patch.object(stripe.Webhook, "construct_event", return_value=event):
        return client.post("/api/billing/webhooks/stripe", content=b"{}",
                           headers={"stripe-signature": "t=1,v1=x"})


def _ev(eid, etype="customer.subscription.deleted", livemode=False, obj=None):
    return {"id": eid, "type": etype, "livemode": livemode, "data": {"object": obj or {"id": "sub_unknown"}}}


def test_duplicate_delivery_processed_once_and_ledger_row_unique(client):
    r1 = _post(client, _ev("evt_dup_1"))
    r2 = _post(client, _ev("evt_dup_1"))
    assert r1.status_code == 200 and r1.json()["status"] == "success"
    assert r2.status_code == 200 and r2.json()["status"] == "already processed"
    _db.expire_all()
    rows = _db.query(BillingStripeEvent).filter(BillingStripeEvent.event_id == "evt_dup_1").all()
    assert len(rows) == 1 and rows[0].status == "processed"


def test_unique_index_exists_on_event_id():
    from sqlalchemy import inspect
    idx = inspect(engine).get_indexes("billing_stripe_events")
    assert any(i["unique"] and i["column_names"] == ["event_id"] for i in idx)


def test_every_branch_writes_an_audit_row_even_when_no_local_match(client):
    # unknown subscription => the branch itself records nothing; the safety net must.
    r = _post(client, _ev("evt_nomatch_1", "invoice.paid", obj={"id": "in_x", "subscription": "sub_nope"}))
    assert r.status_code == 200, r.text
    _db.expire_all()
    assert _db.query(_Audit).filter(_Audit.stripe_event_id == "evt_nomatch_1").count() == 1


def test_live_event_on_test_key_is_rejected_and_audited(client):
    r = _post(client, _ev("evt_live_1", livemode=True))
    assert r.status_code == 200 and r.json() == {"status": "rejected", "reason": "livemode_mismatch"}
    _db.expire_all()
    ev = _db.query(_Audit).filter(_Audit.stripe_event_id == "evt_live_1").one()
    assert ev.event_type == "STRIPE_EVENT_REJECTED_LIVEMODE"
    assert _db.query(BillingStripeEvent).filter_by(event_id="evt_live_1").one().status == "rejected"
    # replay of a rejected event stays rejected / not processed
    assert _post(client, _ev("evt_live_1", livemode=True)).json()["status"] == "already processed"


def test_test_event_on_live_key_is_rejected(client):
    from app.config import settings
    with patch.object(settings, "STRIPE_SECRET_KEY", "sk_live_FAKE"):
        r = _post(client, _ev("evt_testonlive_1", livemode=False))
    assert r.json()["status"] == "rejected"


def test_failed_processing_is_marked_failed_and_retry_reclaims(client):
    from app.modules.billing import router as billing_router
    boom = {"n": 0}
    real = billing_router._process_stripe_event

    def flaky(*a, **k):
        boom["n"] += 1
        if boom["n"] == 1:
            raise RuntimeError("db down")
        return real(*a, **k)

    with patch.object(billing_router, "_process_stripe_event", side_effect=flaky):
        with pytest.raises(RuntimeError):
            _post(client, _ev("evt_retry_1"))
        _db.expire_all()
        row = _db.query(BillingStripeEvent).filter_by(event_id="evt_retry_1").one()
        assert row.status == "failed" and "db down" in row.error
        r = _post(client, _ev("evt_retry_1"))           # Stripe's retry
    assert r.status_code == 200 and r.json()["status"] == "success"
    _db.expire_all()
    assert _db.query(BillingStripeEvent).filter_by(event_id="evt_retry_1").one().status == "processed"


def test_in_flight_duplicate_is_not_processed_twice(client):
    from datetime import datetime as _dt
    _db.add(BillingStripeEvent(event_id="evt_inflight_1", event_type="x", status="processing",
                               received_at=_dt.utcnow()))
    _db.commit()
    r = _post(client, _ev("evt_inflight_1"))
    assert r.json()["status"] == "in progress"
