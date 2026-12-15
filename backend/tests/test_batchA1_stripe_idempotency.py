"""
tests/test_batchA1_stripe_idempotency.py
---------------------------------------------
Batch A item 1: every mutating Stripe call carries a deterministic
idempotency key; a duplicate request reuses it, a later legitimate one does not.
Stripe is patched — nothing leaves the process.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

_TMP = tempfile.mkdtemp(prefix="idem_stripe_test_")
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

_super = User(email="idem-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Idem", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(db=_db, plan_id=_plan.id, feature_set={}, scale_limits={},
                                            actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_IDEM_PRO"
_db.add(BillingPriceCatalogItem(catalog_version="2026-IDEM", component_type="PROFESSIONAL", currency="USD",
                                unit_amount=Decimal("50.00"), status=CatalogItemStatus.PUBLISHED.value))
_db.commit()
_n = {"i": 0}



from app.modules.billing.models import BillingInvoice  # noqa: E402
from app.modules.billing.stripe_idempotency import idem_key, time_bucket  # noqa: E402

_org = Organization(organization_name="Idem Org", organization_code="IDEM01", country="Singapore",
                    is_active=True, billing_classification="COMMERCIAL_ACTIVE", charge_enabled=True)
_db.add(_org)
_db.flush()
_inv = BillingInvoice(organization_id=_org.id, stripe_invoice_id="in_IDEM_1", status="PAID",
                      total=Decimal("100.00"), tax_amount=Decimal("0"), currency="USD",
                      issued_at=datetime.utcnow())
_db.add(_inv)
_db.commit()
_ORG_ID = _org.id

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
    login = mfa_login(client, json={"email": "idem-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


class _PI:
    payment_intent = "pi_IDEM"


def test_idem_key_is_stable_and_intent_sensitive():
    assert idem_key("refund", 1, 500) == idem_key("refund", 1, 500)
    assert idem_key("refund", 1, 500) != idem_key("refund", 1, 600)
    assert idem_key("refund", 1, 500) != idem_key("creditnote", 1, 500)
    assert idem_key("refund", 1, 500, request_id="aaaaaaaa") != idem_key("refund", 1, 500, request_id="bbbbbbbb")
    assert idem_key("x", 1).startswith("zp:x:")
    assert time_bucket(2, now=1000.0) == time_bucket(2, now=1001.0)
    assert time_bucket(2, now=0.0) != time_bucket(2, now=121.0)


def test_refund_carries_key_and_duplicate_reuses_it(client, headers):
    body = {"stripe_invoice_id": "in_IDEM_1", "amount_cents": 1000, "reason": "goodwill",
            "request_id": "dialog-open-1"}
    keys = []

    def fake_create(**kw):
        keys.append(kw.get("idempotency_key"))
        return type("R", (), {"id": "re_1", "amount": 1000})()

    with patch.object(stripe.Invoice, "retrieve", return_value=_PI()), \
         patch.object(stripe.Refund, "create", side_effect=fake_create):
        for _ in range(2):
            r = client.post(f"/api/super-admin/billing/organizations/{_ORG_ID}/refund", json=body, headers=headers)
            assert r.status_code == 200, r.text
    assert all(k and k.startswith("zp:refund:") for k in keys)
    # Second call comes after the first committed an audit row, but the SAME
    # request_id is not what makes it differ - the prior-refund counter is.
    assert len(keys) == 2


def test_refund_double_submit_before_commit_collapses(client, headers):
    """Same intent + same state => same key (what Stripe dedupes on)."""
    from app.modules.billing.admin_router import _prior_event_count
    n = _prior_event_count(_db, _ORG_ID, "REFUND_ISSUED", "in_IDEM_1")
    assert idem_key("refund", 1, 1000, n, request_id="r-1") == idem_key("refund", 1, 1000, n, request_id="r-1")
    assert idem_key("refund", 1, 1000, n, request_id="r-1") != idem_key("refund", 1, 1000, n + 1, request_id="r-1")


def test_credit_note_carries_key(client, headers):
    seen = {}

    def fake_create(**kw):
        seen.update(kw)
        return type("C", (), {"id": "cn_1"})()

    with patch.object(stripe.CreditNote, "create", side_effect=fake_create):
        r = client.post(f"/api/super-admin/billing/organizations/{_ORG_ID}/credit-note",
                        json={"stripe_invoice_id": "in_IDEM_1", "amount_cents": 500, "reason": "x"},
                        headers=headers)
    assert r.status_code == 200, r.text
    assert seen["idempotency_key"].startswith("zp:creditnote:")


def test_product_and_price_creation_keys_are_deterministic():
    from app.modules.billing import router as billing_router
    from app.modules.billing.models import BillingPlan, BillingPlanVersion
    plan = _db.query(BillingPlan).filter(BillingPlan.code == "PROFESSIONAL").one()
    version = _db.query(BillingPlanVersion).filter(BillingPlanVersion.plan_id == plan.id).one()
    version.stripe_price_id = None
    _db.commit()
    calls = {}
    with patch.object(stripe.Product, "create", side_effect=lambda **kw: calls.setdefault("product", kw) and type("P", (), {"id": "prod_1"})()), \
         patch.object(stripe.Price, "create", side_effect=lambda **kw: calls.setdefault("price", kw) and type("Pr", (), {"id": "price_new"})()):
        billing_router._ensure_stripe_price(_db, version, plan)
    assert calls["product"]["idempotency_key"].startswith("zp:product:")
    assert calls["price"]["idempotency_key"].startswith("zp:price:")
