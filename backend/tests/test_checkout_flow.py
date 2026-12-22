"""
tests/test_checkout_flow.py
-----------------------------
Integration tests for Path 2 (Self-Service Paid Checkout):

    1. POST /billing/checkout allows EVALUATION workspace upgrades
  2. POST /billing/checkout rejects a plan_code with no published version (404)
  3. POST /billing/checkout returns a checkout_url when Stripe is mocked (200)
  4. Stripe webhook checkout.session.completed → sub becomes ACTIVE, org → PRODUCTION
  5. Webhook is idempotent (second delivery of same event_id is no-op)
  6. invoice.paid refreshes current_period_end and recovers PAST_DUE → ACTIVE
  7. invoice.payment_failed → sub becomes PAST_DUE
  8. customer.subscription.deleted → sub becomes CANCELLED
  9. require_active_subscription allows EVALUATION orgs through
 10. require_active_subscription blocks PRODUCTION orgs without ACTIVE sub

Hermetic SQLite pattern (same as test_trial_lifecycle.py):
  env vars set BEFORE importing app.main, SQLite throwaway DB.
"""

import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

# ── Hermetic DB setup ──────────────────────────────────────────────────────

_TMP = tempfile.mkdtemp(prefix="checkout_flow_test_")
os.environ["PAYROLL_DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'test.sqlite3')}"
os.environ["ENVIRONMENT"] = "development"
os.environ["ASSIST_MODEL_PROVIDER"] = ""
os.environ["ASSIST_MODEL_BASE_URL"] = ""
os.environ["ASSIST_MODEL_API_KEY"] = ""
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_FROM_EMAIL"] = ""
os.environ["ASSIST_SUPPORT_EMAIL"] = ""
os.environ["ASSIST_SWEEP_ENABLED"] = "false"
os.environ["TRIAL_SWEEP_ENABLED"] = "false"
os.environ["STRIPE_SECRET_KEY"] = "sk_test_FAKE"
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_FAKEFAKEFAKE"
os.environ["STRIPE_CHECKOUT_SUCCESS_URL"] = "http://localhost:3000/billing/checkout/success"
os.environ["STRIPE_CHECKOUT_CANCEL_URL"] = "http://localhost:3000/billing/checkout/cancel"
os.environ["STRIPE_AUTOMATIC_TAX_ENABLED"] = "true"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_saved_app_modules = {
    _mod: _module
    for _mod, _module in sys.modules.items()
    if _mod == "app" or _mod.startswith("app.")
}
for _mod in list(_saved_app_modules):
    del sys.modules[_mod]

import pytest  # noqa: E402
import stripe  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine, initialize_database  # noqa: E402
from app.modules.auth.models import User, UserRole  # noqa: E402
from app.modules.billing import plan_catalog  # noqa: E402
from tests._mfa_login import mfa_login  # noqa: E402  ZP-PRIV B08: real MFA sign-in
from app.modules.billing.models import (  # noqa: E402
    BillingAuthority,
    BillingCommercialAuditEvent,
    BillingDunningState,
    BillingPriceCatalogItem,
    BillingSubscription,
    BillingSubscriptionItem,
    CatalogItemStatus,
    DunningStage,
    EnterpriseOrderForm,
    SubscriptionStatus,
)
from app.modules.organizations.models import Organization  # noqa: E402

from sqlalchemy.engine import make_url as _make_url  # noqa: E402

assert _make_url(engine.url).get_backend_name() == "sqlite", (
    f"test_checkout_flow must run on its own sqlite DB, got {engine.url}"
)

Base.metadata.create_all(bind=engine)
initialize_database()

_db = SessionLocal()

# ── Seed data ──────────────────────────────────────────────────────────────

_super = User(
    email="checkout-super@example.com",
    hashed_password=hash_password("strong-password"),
    role=UserRole.SUPER_ADMIN,
    first_name="Super",
    last_name="Admin",
    organization_id=None,
    is_active=True,
)
_db.add(_super)
_db.flush()

# PROFESSIONAL plan with a stripe_price_id
_plan = plan_catalog.create_plan(db=_db, code="PROFESSIONAL", name="Professional", actor_user_id=_super.id)
_version = plan_catalog.create_plan_version(
    db=_db,
    plan_id=_plan.id,
    feature_set={"features": ["payroll_runs"]},
    scale_limits={"max_entities": 5, "max_billable_worker_months": 1000},
    actor_user_id=_super.id,
)
# max_billable_worker_months: creating an employee is checked against it
# (payroll/router.py, require_scope_limit(MAX_BWM)). Without the flag the
# employee-creation tests passed only while BILLING_ENFORCEMENT_MODE was "warn";
# another module sets "enforce" at import, so the full suite saw 403 "Your plan
# does not include 'max_billable_worker_months'".
plan_catalog.add_entitlement_flag(_db, _version.id, "max_billable_worker_months", 1000, actor_user_id=_super.id)
plan_catalog.approve_plan_version(_db, _version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _version.id, published_by_user_id=_super.id)
_db.refresh(_version)
_version.stripe_price_id = "price_FAKE12345"
_db.commit()
_db.refresh(_version)

# Step 7 — a PUBLISHED price-catalog row for PROFESSIONAL, the only plan the
# checkout tests buy. GET /billing/plans and the webhook's subscription-item
# wiring both resolve the price from billing_price_catalog_items.
_catalog_item = BillingPriceCatalogItem(
    catalog_version="2026-STANDALONE",
    component_type="PROFESSIONAL",
    currency="USD",
    unit_amount=Decimal("50.00"),
    status=CatalogItemStatus.PUBLISHED.value,
)
_db.add(_catalog_item)
_db.commit()
_db.refresh(_catalog_item)

# EVALUATION org + admin
_eval_org = Organization(
    organization_name="Eval Corp",
    organization_code="EVALCHK",
    workspace_type="EVALUATION",
    country="DE",
    is_active=True,
)
_db.add(_eval_org)
_db.flush()

_eval_user = User(
    email="eval-admin@example.com",
    hashed_password=hash_password("strong-password"),
    role=UserRole.ORG_ADMIN,
    first_name="Eval",
    last_name="Admin",
    organization_id=_eval_org.id,
    is_active=True,
)
_db.add(_eval_user)
_db.flush()

# EVALUATION subscription for eval org
_db.add(BillingSubscription(
    organization_id=_eval_org.id,
    plan_version_id=_version.id,
    billing_authority=BillingAuthority.STANDALONE.value,
    status=SubscriptionStatus.TRIALING.value,
    current_period_start=datetime.utcnow() - timedelta(days=1),
    current_period_end=datetime.utcnow() + timedelta(days=29),
))
_db.flush()

# PRODUCTION org + admin (no active subscription yet)
_prod_org = Organization(
    organization_name="Prod Corp",
    organization_code="PRODCHK",
    workspace_type="PRODUCTION",
    country="DE",
    is_active=True,
)
_db.add(_prod_org)
_db.flush()

_prod_user = User(
    email="prod-admin@example.com",
    hashed_password=hash_password("strong-password"),
    role=UserRole.ORG_ADMIN,
    first_name="Prod",
    last_name="Admin",
    organization_id=_prod_org.id,
    is_active=True,
)
_db.add(_prod_user)
_db.flush()

# LEGACY-classified org — Part 1's is_billable() gate must refuse checkout
# for this classification even though it's a PRODUCTION workspace with a
# real country, distinct from the NON_CHARGEABLE default which checkout's
# own auto-promotion is supposed to let through.
_legacy_org = Organization(
    organization_name="Legacy Corp",
    organization_code="LEGACYCHK",
    workspace_type="PRODUCTION",
    country="DE",
    is_active=True,
    billing_classification="LEGACY",
    charge_enabled=False,
)
_db.add(_legacy_org)
_db.flush()
_legacy_user = User(
    email="legacy-admin@example.com",
    hashed_password=hash_password("strong-password"),
    role=UserRole.ORG_ADMIN,
    first_name="Legacy",
    last_name="Admin",
    organization_id=_legacy_org.id,
    is_active=True,
)
_db.add(_legacy_user)
_db.flush()

# Fresh, untouched NON_CHARGEABLE org, dedicated to the auto-promotion test
# below — _prod_org gets mutated by earlier tests in this file (each one
# calls checkout for it), so it can't be relied on to still be
# NON_CHARGEABLE by the time that test runs.
_fresh_org = Organization(
    organization_name="Fresh Corp",
    organization_code="FRESHCHK",
    workspace_type="PRODUCTION",
    country="DE",
    is_active=True,
)
_db.add(_fresh_org)
_db.flush()
_fresh_user = User(
    email="fresh-admin@example.com",
    hashed_password=hash_password("strong-password"),
    role=UserRole.ORG_ADMIN,
    first_name="Fresh",
    last_name="Admin",
    organization_id=_fresh_org.id,
    is_active=True,
)
_db.add(_fresh_user)
_db.flush()

# Enterprise Order Form org — Step 6 / Part 12's overlapping-ownership rule
# in the OTHER direction from test_record_order_form_rejected...: an org
# whose billing is already governed by a recorded Order Form must be
# refused self-service checkout, never silently handed a second route.
_enterprise_chk_org = Organization(
    organization_name="Enterprise Chk Corp",
    organization_code="ENTCHK",
    workspace_type="PRODUCTION",
    country="DE",
    is_active=True,
    billing_classification="COMMERCIAL_ACTIVE",
    charge_enabled=True,
    commercial_route=BillingAuthority.ENTERPRISE_ORDER_FORM.value,
)
_db.add(_enterprise_chk_org)
_db.flush()
_db.add(EnterpriseOrderForm(
    organization_id=_enterprise_chk_org.id,
    contract_reference="OF-CHK-001",
    negotiated_scale_limits={"max_entities": 25},
    negotiated_price_terms={"annual_usd": 250000},
    term_start=date.today(),
    signed_by=_super.id,
))
_db.add(BillingSubscription(
    organization_id=_enterprise_chk_org.id,
    plan_version_id=None,
    billing_authority=BillingAuthority.ENTERPRISE_ORDER_FORM.value,
    status=SubscriptionStatus.ACTIVE.value,
    current_period_start=datetime.utcnow() - timedelta(days=10),
    current_period_end=datetime.utcnow() + timedelta(days=355),
))
_db.flush()
_enterprise_chk_user = User(
    email="enterprise-admin@example.com",
    hashed_password=hash_password("strong-password"),
    role=UserRole.ORG_ADMIN,
    first_name="Enterprise",
    last_name="Admin",
    organization_id=_enterprise_chk_org.id,
    is_active=True,
)
_db.add(_enterprise_chk_user)
_db.flush()

# BUSINESS plan (own Stripe price) + an org already ACTIVE on PROFESSIONAL
# through a Stripe subscription — a self-service plan change moves that
# subscription in place instead of opening a second checkout.
_business_plan = plan_catalog.create_plan(db=_db, code="BUSINESS", name="Business", actor_user_id=_super.id)
_business_version = plan_catalog.create_plan_version(
    db=_db, plan_id=_business_plan.id, feature_set={"features": ["payroll_runs"]},
    scale_limits={"max_entities": 10}, actor_user_id=_super.id,
)
plan_catalog.approve_plan_version(_db, _business_version.id, actor_user_id=_super.id)
plan_catalog.publish_plan_version(_db, _business_version.id, published_by_user_id=_super.id)
_db.refresh(_business_version)
_business_version.stripe_price_id = "price_FAKE_BUSINESS"
_db.add(BillingPriceCatalogItem(
    catalog_version="2026-STANDALONE", component_type="BUSINESS", currency="USD",
    unit_amount=Decimal("150.00"), status=CatalogItemStatus.PUBLISHED.value,
))
_paid_org = Organization(
    organization_name="Paid Corp", organization_code="PAIDCHK", workspace_type="PRODUCTION",
    country="DE", is_active=True, billing_classification="COMMERCIAL_ACTIVE", charge_enabled=True,
)
_db.add(_paid_org)
_db.flush()
_db.add(User(
    email="paid-admin@example.com", hashed_password=hash_password("strong-password"), role=UserRole.ORG_ADMIN,
    first_name="Paid", last_name="Admin", organization_id=_paid_org.id, is_active=True,
))
_paid_sub = BillingSubscription(
    organization_id=_paid_org.id, plan_version_id=_version.id,
    billing_authority=BillingAuthority.STANDALONE.value, status=SubscriptionStatus.ACTIVE.value,
    current_period_start=datetime.utcnow() - timedelta(days=3),
    current_period_end=datetime.utcnow() + timedelta(days=27),
    stripe_subscription_id="sub_FAKE_PAID",
)
_db.add(_paid_sub)
_db.flush()

# Success-page confirmation (POST /billing/checkout/confirm): two
# subscription-less orgs — one that paid, one whose admin must not be able to
# claim the first org's session.
_confirm_org = Organization(
    organization_name="Confirm Corp", organization_code="CONFCHK", workspace_type="EVALUATION",
    country="DE", is_active=True, billing_classification="COMMERCIAL_ACTIVE", charge_enabled=True,
)
_deferred_org = Organization(
    organization_name="Deferred Corp", organization_code="DEFRCHK", workspace_type="EVALUATION",
    country="DE", is_active=True, billing_classification="COMMERCIAL_ACTIVE", charge_enabled=True,
)
_db.add_all([_confirm_org, _deferred_org])
_db.flush()
for _org, _email in ((_confirm_org, "confirm-admin@example.com"), (_deferred_org, "deferred-admin@example.com")):
    _db.add(User(
        email=_email, hashed_password=hash_password("strong-password"), role=UserRole.ORG_ADMIN,
        first_name="Confirm", last_name="Admin", organization_id=_org.id, is_active=True,
    ))
_db.flush()

_db.commit()

# This file's own app.* modules (bound to its SQLite file). Its tests must run
# against them: app code imports lazily (main.py's lifespan does
# `from app.database import ...`), and that resolves through sys.modules AT
# RUN TIME. Restoring another file's app.database there bound the lifespan to
# the URL in backend/.env, so the whole file errored at setup whenever an
# earlier test file had imported app.* — see _own_app_modules below.
_fresh_app_modules = {
    _mod: _module
    for _mod, _module in sys.modules.items()
    if _mod == "app" or _mod.startswith("app.")
}

# Restore pre-purge app modules so other test files don't get class-identity conflicts
for _mod in list(sys.modules):
    if _mod == "app" or _mod.startswith("app."):
        del sys.modules[_mod]
sys.modules.update(_saved_app_modules)
del _saved_app_modules


def _app_module_names():
    return [m for m in sys.modules if m == "app" or m.startswith("app.")]


# ── Fixtures ───────────────────────────────────────────────────────────────

@pytest.fixture(scope="module", autouse=True)
def _own_app_modules():
    """While this file's tests run, sys.modules holds THIS file's app.*
    modules (so lazy imports inside the app resolve to the same database and
    classes as `app`); afterwards every other test file's modules are put
    back exactly as they were."""
    outside = {m: sys.modules[m] for m in _app_module_names()}
    for m in outside:
        del sys.modules[m]
    sys.modules.update(_fresh_app_modules)
    try:
        yield
    finally:
        for m in _app_module_names():
            del sys.modules[m]
        sys.modules.update(outside)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def mock_stripe_pkg():
    mock_sub = MagicMock()
    mock_sub.current_period_start = int(datetime.utcnow().timestamp())
    mock_sub.current_period_end = int((datetime.utcnow() + timedelta(days=30)).timestamp())
    # Real Stripe API versions (2025-06-30+) no longer put current_period_end
    # on the Subscription object itself — only on each subscription item.
    # __getitem__ must match that shape since router.py reads it that way.
    mock_sub.__getitem__.side_effect = lambda key: {
        "items": {"data": [{"current_period_end": mock_sub.current_period_end}]},
    }[key]

    mock_session = MagicMock()
    mock_session.url = "https://checkout.stripe.com/pay/cs_test_FAKE"

    with patch.object(stripe.Subscription, "retrieve", return_value=mock_sub), \
         patch.object(stripe.checkout.Session, "create", return_value=mock_session):
        yield


_TOKENS: dict = {}


def _login(client, email, password="strong-password"):
    """One token per user for the whole module. The first few users sign in
    through the real MFA login; the rest get an MFA-complete token minted
    directly, because the module has more users than the login rate limit
    (10/minute) allows."""
    if email not in _TOKENS:
        if len(_TOKENS) < 5:
            r = mfa_login(client, json={"email": email, "password": password})
            assert r.status_code == 200, r.text
            _TOKENS[email] = r.json()["access_token"]
        else:
            _TOKENS[email] = _token_for(email)
    return _TOKENS[email]


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _make_stripe_webhook_payload(event_type: str, data: dict, event_id: str = None) -> tuple[bytes, str]:
    if event_id is None:
        event_id = f"evt_{event_type.replace('.', '_')}_{int(time.time())}"
    event_obj = {
        "id": event_id,
        "type": event_type,
        "data": {"object": data},
    }
    payload = json.dumps(event_obj).encode()
    ts = int(time.time())
    signed_payload = f"{ts}.{payload.decode()}"
    secret = os.environ["STRIPE_WEBHOOK_SECRET"].encode()
    sig = hmac.new(secret, signed_payload.encode(), hashlib.sha256).hexdigest()
    stripe_sig = f"t={ts},v1={sig}"
    return payload, stripe_sig


# ── Tests: POST /billing/checkout ─────────────────────────────────────────

def test_checkout_allows_evaluation_workspace_upgrade(client):
    """EVALUATION orgs can check out to upgrade their trial to a paid subscription."""
    token = _login(client, "eval-admin@example.com")
    r = client.post("/api/billing/checkout", json={"plan_code": "PROFESSIONAL"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert "checkout_url" in r.json()


def test_checkout_returns_404_for_unknown_plan(client):
    """A plan_code with no published version yields 404."""
    token = _login(client, "prod-admin@example.com")
    r = client.post("/api/billing/checkout", json={"plan_code": "NONEXISTENT"}, headers=_auth(token))
    assert r.status_code == 404


def test_checkout_returns_url_when_stripe_succeeds(client):
    """Happy path: Stripe is mocked, endpoint returns checkout_url."""
    token = _login(client, "prod-admin@example.com")
    r = client.post(
        "/api/billing/checkout",
        json={"plan_code": "PROFESSIONAL"},
        headers=_auth(token),
    )

    assert r.status_code == 200, r.text
    body = r.json()
    assert "checkout_url" in body
    assert body["checkout_url"].startswith("https://checkout.stripe.com/")

    # Step 5 / blockers #8/#9 — jurisdiction-aware SaaS tax must be
    # delegated to Stripe Tax on every checkout session, not bolted on
    # only sometimes.
    call_kwargs = stripe.checkout.Session.create.call_args.kwargs
    assert call_kwargs["automatic_tax"] == {"enabled": True}
    assert call_kwargs["tax_id_collection"] == {"enabled": True}
    assert call_kwargs["billing_address_collection"] == "required"


def test_checkout_auto_promotes_non_chargeable_org_to_commercial_active(client):
    """Part 1 (§A1) — _fresh_org starts NON_CHARGEABLE (the schema
    default). A successful checkout call must auto-promote it to
    COMMERCIAL_ACTIVE/charge_enabled=True/commercial_route=STANDALONE —
    this IS the bootstrap path, not a separate manual step."""
    db = SessionLocal()
    try:
        org = db.query(Organization).filter(Organization.id == _fresh_org.id).first()
        assert org.billing_classification == "NON_CHARGEABLE"
        assert org.charge_enabled is False
    finally:
        db.close()

    token = _login(client, "fresh-admin@example.com")
    r = client.post("/api/billing/checkout", json={"plan_code": "PROFESSIONAL"}, headers=_auth(token))
    assert r.status_code == 200, r.text

    db = SessionLocal()
    try:
        org = db.query(Organization).filter(Organization.id == _fresh_org.id).first()
        assert org.billing_classification == "COMMERCIAL_ACTIVE"
        assert org.charge_enabled is True
        assert org.commercial_route == "STANDALONE"
    finally:
        db.close()


def test_checkout_refuses_legacy_classified_org(client):
    """Part 1 (§A1) — is_billable() must fail closed for a LEGACY org even
    though nothing else about it (PRODUCTION workspace, real country) would
    otherwise block checkout. LEGACY must never be silently auto-promoted
    the way a fresh NON_CHARGEABLE org is."""
    token = _login(client, "legacy-admin@example.com")
    r = client.post("/api/billing/checkout", json={"plan_code": "PROFESSIONAL"}, headers=_auth(token))
    assert r.status_code == 403, r.text
    assert "not eligible for billing" in r.text.lower()

    db = SessionLocal()
    try:
        org = db.query(Organization).filter(Organization.id == _legacy_org.id).first()
        assert org.billing_classification == "LEGACY", "refused checkout must never mutate the org's classification"
        assert org.charge_enabled is False
    finally:
        db.close()


def test_checkout_refuses_org_with_enterprise_order_form(client):
    """Step 6 / Part 12 — the overlapping-ownership rule in the OTHER
    direction from record_order_form's own guard: an org whose billing is
    already governed by a recorded Enterprise Order Form must be refused
    self-service checkout. It's already COMMERCIAL_ACTIVE/charge_enabled
    (Step 1's fields, stamped by record_order_form), so it would sail
    straight through the is_billable() gate — the §12 route-overlap check
    must catch it before that happens."""
    db = SessionLocal()
    try:
        org = db.query(Organization).filter(Organization.id == _enterprise_chk_org.id).first()
        assert org.commercial_route == BillingAuthority.ENTERPRISE_ORDER_FORM.value
        assert org.billing_classification == "COMMERCIAL_ACTIVE"
        assert org.charge_enabled is True
    finally:
        db.close()

    token = _login(client, "enterprise-admin@example.com")
    r = client.post("/api/billing/checkout", json={"plan_code": "PROFESSIONAL"}, headers=_auth(token))
    assert r.status_code == 409, r.text
    assert "set by your contract" in r.text.lower()

    db = SessionLocal()
    try:
        org = db.query(Organization).filter(Organization.id == _enterprise_chk_org.id).first()
        assert org.commercial_route == BillingAuthority.ENTERPRISE_ORDER_FORM.value
        assert org.billing_classification == "COMMERCIAL_ACTIVE"
        assert org.charge_enabled is True, "rejected checkout must leave the Order Form org's ledger untouched"
        sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).first()
        assert sub.billing_authority == BillingAuthority.ENTERPRISE_ORDER_FORM.value
        assert sub.plan_version_id is None
    finally:
        db.close()


def test_my_subscription_loads_for_an_enterprise_order_form_org(client):
    """An Enterprise subscription has no plan version — my-subscription used
    to 500 on it (the Subscription page showed "Unable to load")."""
    token = _login(client, "enterprise-admin@example.com")
    r = client.get("/api/billing/my-subscription", headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["subscription"]["plan_version_id"] is None
    assert body["subscription"]["billing_authority"] == BillingAuthority.ENTERPRISE_ORDER_FORM.value
    assert body["entitlement_flags"] == {"max_entities": 25, "plan_code": "ENTERPRISE"}


# ── Tests: GET /billing/plans (Step 7 — catalog-driven pricing) ─────────────

def test_plans_list_resolves_prices_from_catalog(client):
    """Step 7 — /billing/plans is unauthenticated and must derive
    monthly_price_usd from billing_price_catalog_items (plus the per-line
    price_components breakdown), never from a hardcoded dict."""
    r = client.get("/api/billing/plans")
    assert r.status_code == 200, r.text

    prof = next((p for p in r.json() if p["code"] == "PROFESSIONAL"), None)
    assert prof is not None, "PROFESSIONAL has a published version and must appear"
    assert prof["monthly_price_usd"] == 50.0

    components = prof["price_components"]
    assert isinstance(components, list) and len(components) == 1
    assert components[0]["component_type"] == "PROFESSIONAL"
    assert components[0]["currency"] == "USD"
    assert float(components[0]["unit_amount"]) == 50.0


# ── Tests: POST /billing/webhooks/stripe ──────────────────────────────────

def _post_webhook(client, event_type: str, data: dict, event_id: str = None):
    event_id_final = event_id or f"evt_{int(time.time())}"
    event_obj = {
        "id": event_id_final,
        "type": event_type,
        "data": {"object": data},
    }

    payload, sig = _make_stripe_webhook_payload(event_type, data, event_id_final)
    with patch.object(stripe.Webhook, "construct_event", return_value=event_obj):
        r = client.post(
            "/api/billing/webhooks/stripe",
            content=payload,
            headers={
                "stripe-signature": sig,
                "content-type": "application/json",
            },
        )
    return r


def test_webhook_checkout_completed_activates_subscription(client):
    """checkout.session.completed → subscription ACTIVE, org → PRODUCTION."""
    db = SessionLocal()
    try:
        org_id = _prod_org.id
        data = {
            "metadata": {
                "organization_id": str(org_id),
                "plan_version_id": str(_version.id),
            },
            "subscription": "sub_FAKE001",
        }
        r = _post_webhook(client, "checkout.session.completed", data, event_id="evt_checkout_001")
        assert r.status_code == 200, r.text

        sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == org_id).first()
        assert sub is not None
        assert sub.status == SubscriptionStatus.ACTIVE.value
        assert sub.stripe_subscription_id == "sub_FAKE001"

        # Step 7 — the sub's base price is pinned to the PUBLISHED price
        # catalog via BillingSubscriptionItem.unit_price_catalog_ref.
        item = (
            db.query(BillingSubscriptionItem)
            .filter(BillingSubscriptionItem.subscription_id == sub.id)
            .first()
        )
        assert item is not None
        assert item.component_type == "RECURRING_BASE"
        assert item.quantity == 1
        assert item.unit_price_catalog_ref == _catalog_item.id

        org = db.query(Organization).filter(Organization.id == org_id).first()
        assert org.workspace_type == "PRODUCTION"

        audit = (
            db.query(BillingCommercialAuditEvent)
            .filter(
                BillingCommercialAuditEvent.stripe_event_id == "evt_checkout_001",
                BillingCommercialAuditEvent.event_type == "SELF_SERVICE_CHECKOUT_COMPLETED",
            )
            .first()
        )
        assert audit is not None
    finally:
        db.close()


def test_webhook_checkout_completed_is_idempotent(client):
    """Second delivery of same stripe_event_id is a no-op."""
    db = SessionLocal()
    try:
        audit_count_before = (
            db.query(BillingCommercialAuditEvent)
            .filter(BillingCommercialAuditEvent.stripe_event_id == "evt_checkout_001")
            .count()
        )
        data = {
            "metadata": {
                "organization_id": str(_prod_org.id),
                "plan_version_id": str(_version.id),
            },
            "subscription": "sub_FAKE001",
        }
        r = _post_webhook(client, "checkout.session.completed", data, event_id="evt_checkout_001")
        assert r.status_code == 200
        assert r.json() == {"status": "already processed"}

        audit_count_after = (
            db.query(BillingCommercialAuditEvent)
            .filter(BillingCommercialAuditEvent.stripe_event_id == "evt_checkout_001")
            .count()
        )
        assert audit_count_after == audit_count_before
    finally:
        db.close()


def test_webhook_payment_failed_sets_past_due(client):
    """invoice.payment_failed → sub PAST_DUE."""
    db = SessionLocal()
    try:
        data = {"subscription": "sub_FAKE001", "id": "in_FAKE_FAILED"}
        r = _post_webhook(client, "invoice.payment_failed", data, event_id="evt_pay_failed_001")
        assert r.status_code == 200, r.text

        sub = db.query(BillingSubscription).filter(BillingSubscription.stripe_subscription_id == "sub_FAKE001").first()
        assert sub is not None
        assert sub.status == SubscriptionStatus.PAST_DUE.value

        # Step 4 / blocker #17 — payment_failed must upsert a
        # BillingDunningState row, not just flip subscription.status.
        dunning_state = db.query(BillingDunningState).filter(BillingDunningState.organization_id == sub.organization_id).first()
        assert dunning_state is not None
        assert dunning_state.stage == DunningStage.RETRY.value
    finally:
        db.close()


def test_webhook_invoice_paid_recovers_to_active(client):
    """invoice.paid after PAST_DUE → sub back to ACTIVE.

    amount_paid must be a real, positive amount here — a genuine renewal
    charge, not the $0 invoice Stripe issues when a subscription is created
    with trial_end (see the invoice.paid handler's real_payment gate, which
    exists specifically so that harmless $0 trial-creation invoice doesn't
    prematurely flip an org to PRODUCTION; a real Stripe invoice.paid event
    for an actual charge always carries a positive amount_paid)."""
    db = SessionLocal()
    try:
        data = {"subscription": "sub_FAKE001", "id": "in_FAKE_PAID", "amount_paid": 5000}
        r = _post_webhook(client, "invoice.paid", data, event_id="evt_inv_paid_001")
        assert r.status_code == 200, r.text

        sub = db.query(BillingSubscription).filter(BillingSubscription.stripe_subscription_id == "sub_FAKE001").first()
        assert sub is not None
        assert sub.status == SubscriptionStatus.ACTIVE.value
    finally:
        db.close()


def test_webhook_subscription_deleted_cancels(client):
    """customer.subscription.deleted → sub CANCELLED."""
    db = SessionLocal()
    try:
        data = {"id": "sub_FAKE001"}
        r = _post_webhook(client, "customer.subscription.deleted", data, event_id="evt_sub_deleted_001")
        assert r.status_code == 200, r.text

        sub = db.query(BillingSubscription).filter(BillingSubscription.stripe_subscription_id == "sub_FAKE001").first()
        assert sub is not None
        assert sub.status == SubscriptionStatus.CANCELLED.value
    finally:
        db.close()


# ── Tests: require_active_subscription guard ───────────────────────────────

def test_require_active_subscription_allows_evaluation_org(client):
    """EVALUATION orgs pass require_active_subscription regardless of status."""
    token = _login(client, "eval-admin@example.com")
    r = client.get("/api/payroll/policy/active", headers=_auth(token))
    assert r.status_code not in (403,), f"Expected EVALUATION org to pass guard, got {r.status_code}: {r.text}"


def test_require_active_subscription_blocks_production_org_without_active_sub(client):
    """PRODUCTION org with no ACTIVE subscription gets 403 from guard."""
    db = SessionLocal()
    try:
        blocked_org = Organization(
            organization_name="Blocked Corp",
            organization_code="BLOCKEDCHK",
            workspace_type="PRODUCTION",
            country="DE",
            is_active=True,
        )
        db.add(blocked_org)
        db.flush()
        blocked_user = User(
            email="blocked-admin@example.com",
            hashed_password=hash_password("strong-password"),
            role=UserRole.ORG_ADMIN,
            first_name="Blocked",
            last_name="Admin",
            organization_id=blocked_org.id,
            is_active=True,
        )
        db.add(blocked_user)
        db.commit()
    finally:
        db.close()

    token = _login(client, "blocked-admin@example.com")
    r = client.get("/api/payroll/policy/active", headers=_auth(token))
    assert r.status_code == 403, f"Expected 403 for PRODUCTION org with no active sub, got {r.status_code}: {r.text}"
    # Actionable: the UI shows the message with a "Choose a plan" link off the trace.
    body = r.json()
    assert "doesn't have a plan yet" in r.text
    assert body["trace"] == {"resource": "subscription", "reason": "no_subscription"}


# ── Self-service plan change on an ACTIVE Stripe subscription ─────────────

def test_upgrade_whose_payment_fails_does_not_change_the_plan(client):
    """The plan only changes once the upgrade is paid: Stripe is asked to invoice and charge now
    (pending_if_incomplete); when the card is declined nothing changes at Stripe or locally."""
    stripe_sub = MagicMock()
    stripe_sub.to_dict.return_value = {"id": "sub_FAKE_PAID", "items": {"data": [{"id": "si_FAKE_ITEM"}]}}
    with patch.object(stripe.Subscription, "retrieve", return_value=stripe_sub), \
         patch.object(stripe.Subscription, "modify",
                      side_effect=stripe.error.CardError("Your card was declined.", "card", "card_declined")) as modify:
        token = _login(client, "paid-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 400, r.text
    assert "has not changed" in r.text
    assert modify.call_args.kwargs["proration_behavior"] == "always_invoice"
    assert modify.call_args.kwargs["payment_behavior"] == "pending_if_incomplete"
    _db.expire_all()
    sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _paid_org.id).one()
    assert sub.plan_version_id == _version.id                      # still on the old plan
    assert _db.query(BillingCommercialAuditEvent).filter(
        BillingCommercialAuditEvent.event_type == "SELF_SERVICE_PLAN_CHANGED").count() == 0


def test_active_subscription_changes_plan_in_place_not_a_second_checkout(client):
    """An org already paying through Stripe moves to another plan in place:
    its Stripe subscription item is swapped to the new price (prorated) and
    the local subscription follows immediately. No checkout URL, no second
    subscription — previously this was refused with "Contact support"."""
    stripe_sub = MagicMock()
    stripe_sub.to_dict.return_value = {"id": "sub_FAKE_PAID", "items": {"data": [{"id": "si_FAKE_ITEM"}]}}
    with patch.object(stripe.Subscription, "retrieve", return_value=stripe_sub), \
         patch.object(stripe.Subscription, "modify", return_value={      # paid: Stripe now shows the new price, nothing pending
             "id": "sub_FAKE_PAID", "items": {"data": [{"id": "si_FAKE_ITEM", "price": {"id": "price_FAKE_BUSINESS"}}]},
             "pending_update": None, "latest_invoice": {"id": "in_FAKE_UPGRADE", "status": "paid"}}) as modify, \
         patch.object(stripe.checkout.Session, "create") as session_create:
        token = _login(client, "paid-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plan_changed"] is True and body["checkout_url"] is None and body["plan_code"] == "BUSINESS"
    session_create.assert_not_called()
    modify.assert_called_once()
    assert modify.call_args.args[0] == "sub_FAKE_PAID"
    assert modify.call_args.kwargs["items"] == [{"id": "si_FAKE_ITEM", "price": "price_FAKE_BUSINESS"}]
    assert modify.call_args.kwargs["proration_behavior"] == "always_invoice"      # upgrade: invoiced + charged now
    assert modify.call_args.kwargs["payment_behavior"] == "pending_if_incomplete"

    _db.expire_all()
    sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _paid_org.id).one()
    assert sub.plan_version_id == _business_version.id
    assert _db.query(BillingCommercialAuditEvent).filter(
        BillingCommercialAuditEvent.organization_id == _paid_org.id,
        BillingCommercialAuditEvent.event_type == "SELF_SERVICE_PLAN_CHANGED",
    ).count() == 1


def test_choosing_the_current_plan_is_refused_not_a_duplicate_subscription(client):
    with patch.object(stripe.checkout.Session, "create") as session_create:
        token = _login(client, "paid-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 400, r.text
    assert "already on the Business plan" in r.text
    session_create.assert_not_called()


def test_checkout_prefills_the_admins_email_on_stripe(client):
    token = _login(client, "eval-admin@example.com")
    r = client.post("/api/billing/checkout", json={"plan_code": "PROFESSIONAL"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert stripe.checkout.Session.create.call_args.kwargs["customer_email"] == "eval-admin@example.com"


def test_webhook_for_another_environments_checkout_is_acknowledged_not_500(client):
    """A shared Stripe account delivers checkout.session.completed for an
    organization this database has never heard of. It must be acknowledged
    (200) and ignored — previously it failed on the subscriptions foreign
    key with a 500, which Stripe keeps retrying."""
    count_before = _db.query(BillingSubscription).count()
    r = _post_webhook(client, "checkout.session.completed", {
        "metadata": {"organization_id": "987654", "plan_version_id": str(_version.id)},
        "subscription": "sub_OTHER_ENV",
    }, event_id="evt_other_environment_001")
    assert r.status_code == 200, r.text
    _db.expire_all()
    assert _db.query(BillingSubscription).count() == count_before


# ── POST /billing/checkout/confirm (success-page reconciliation) ──────────
# The customer paid, Stripe redirected to the success page, and the webhook
# never reached this environment: the page must still activate the plan.

def _stripe_session(org_id, *, subscription="sub_CONFIRM_001", status="complete",
                    payment_status="paid", commencement=None):
    metadata = {"organization_id": str(org_id), "plan_version_id": str(_version.id)}
    if commencement is not None:
        metadata["service_commencement_at"] = commencement.isoformat()
    return stripe.StripeObject.construct_from({
        "id": "cs_test_CONFIRM", "mode": "subscription", "status": status,
        "payment_status": payment_status, "subscription": subscription, "metadata": metadata,
    }, "sk_test_FAKE")


def _confirm(client, email, session, token=None):
    with patch.object(stripe.checkout.Session, "retrieve", return_value=session):
        return client.post("/api/billing/checkout/confirm", json={"session_id": "cs_test_CONFIRM"},
                           headers=_auth(token or _login(client, email)))


def test_checkout_success_url_carries_the_session_id_template(client):
    token = _login(client, "prod-admin@example.com")
    client.post("/api/billing/checkout", json={"plan_code": "PROFESSIONAL"}, headers=_auth(token))
    success_url = stripe.checkout.Session.create.call_args.kwargs["success_url"]
    assert success_url == "http://localhost:3000/billing/checkout/success?session_id={CHECKOUT_SESSION_ID}"


def test_confirm_refuses_another_organizations_session(client):
    r = _confirm(client, "deferred-admin@example.com", _stripe_session(_confirm_org.id))
    assert r.status_code == 403, r.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _deferred_org.id).first() is None


def test_confirm_refuses_an_unpaid_session(client):
    r = _confirm(client, "confirm-admin@example.com",
                 _stripe_session(_confirm_org.id, status="open", payment_status="unpaid"))
    assert r.status_code == 400, r.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _confirm_org.id).first() is None


def test_confirm_activates_a_paid_checkout_without_the_webhook(client):
    r = _confirm(client, "confirm-admin@example.com", _stripe_session(_confirm_org.id))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ACTIVE" and body["workspace_type"] == "PRODUCTION"
    assert body["plan_code"] == "PROFESSIONAL" and body["deferred"] is False

    _db.expire_all()
    sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _confirm_org.id).one()
    assert sub.status == SubscriptionStatus.ACTIVE.value
    assert sub.stripe_subscription_id == "sub_CONFIRM_001"

    # The platform now reports the subscription — the reported bug.
    my = client.get("/api/billing/my-subscription", headers=_auth(_login(client, "confirm-admin@example.com")))
    assert my.status_code == 200, my.text
    assert my.json()["subscription"]["status"] == "ACTIVE"


def test_confirm_then_late_webhook_is_idempotent(client):
    again = _confirm(client, "confirm-admin@example.com", _stripe_session(_confirm_org.id))
    assert again.status_code == 200 and again.json()["status"] == "ACTIVE"

    r = _post_webhook(client, "checkout.session.completed", {
        "metadata": {"organization_id": str(_confirm_org.id), "plan_version_id": str(_version.id)},
        "subscription": "sub_CONFIRM_001",
    }, event_id="evt_confirm_late_webhook")
    assert r.status_code == 200, r.text

    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _confirm_org.id).count() == 1
    audit = _db.query(BillingCommercialAuditEvent).filter(
        BillingCommercialAuditEvent.stripe_event_id == "evt_confirm_late_webhook").one()
    assert audit.payload["already_applied"] is True


def test_confirm_deferred_checkout_is_trialing_and_never_undoes_a_later_payment(client):
    later = datetime.utcnow() + timedelta(days=30)
    session = _stripe_session(_deferred_org.id, subscription="sub_DEFERRED_001",
                              payment_status="no_payment_required", commencement=later)
    r = _confirm(client, "deferred-admin@example.com", session)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "TRIALING" and r.json()["deferred"] is True
    assert r.json()["workspace_type"] == "EVALUATION"

    # The real charge lands (invoice.paid) — the sub becomes ACTIVE ...
    r = _post_webhook(client, "invoice.paid", {"subscription": "sub_DEFERRED_001", "id": "in_DEFERRED_PAID",
                                               "amount_paid": 4900}, event_id="evt_deferred_paid")
    assert r.status_code == 200, r.text
    # ... and a reload of the success page must not push it back to TRIALING.
    r = _confirm(client, "deferred-admin@example.com", session)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ACTIVE"
    _db.expire_all()
    sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _deferred_org.id).one()
    assert sub.status == SubscriptionStatus.ACTIVE.value


# ── The whole platform reflects the payment: add employees afterwards ──────
# The reported bug: payment succeeded, but the employee page kept answering
# "Your organization doesn't have a plan yet" (payroll_router's own
# require_active_subscription gate) because activation depended on the
# webhook. Confirming the success page must clear that gate for both an
# immediate charge and a deferred (TRIALING) commencement.

def _seed_org_with_admin(org_code, email, *, workspace_type="PRODUCTION"):
    db = SessionLocal()
    try:
        org = Organization(
            organization_name=f"{org_code.title()} Corp",
            organization_code=org_code,
            workspace_type=workspace_type,
            country="DE",
            is_active=True,
            billing_classification="COMMERCIAL_ACTIVE",
            charge_enabled=True,
        )
        db.add(org)
        db.flush()
        user = User(
            email=email,
            hashed_password=hash_password("strong-password"),
            role=UserRole.ORG_ADMIN,
            first_name="Employee",
            last_name="Admin",
            organization_id=org.id,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(org)
        return org.id
    finally:
        db.close()


def _token_for(email):
    """Mint an MFA-complete token directly — this module already signs in nine
    users and the login endpoint is rate-limited to 10/minute."""
    from app.modules.auth import service as auth_service

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == email).first()
        assert user is not None
        return auth_service.issue_access_token(user, mfa_at=int(time.time()))
    finally:
        db.close()


def _de_employee_payload(steuer_id, employee_code="EMP001"):
    """Minimal valid German employee (DE validation requires Steuer-ID,
    Steuerklasse, Krankenkasse and IBAN)."""
    return {
        "employee_code": employee_code,
        "name": "Post Payment Employee",
        "email": "post-payment.employee@example.com",
        "designation": "Engineer",
        "employmentType": "Full-time",
        "dateOfJoining": "2026-01-15",
        "ctc": 60000,
        "complianceFields": {
            "steuer_id": steuer_id,
            "steuerklasse": "I",
            "krankenkasse": "TK",
            # SYNTHETIC: check digits 00 never pass mod-97, so this is not a real
            # account (privacy gate, ZP-PRIV D09); DE validation checks the shape only.
            "iban": "DE00370400440532013000",
        },
    }


def test_confirm_immediate_checkout_unlocks_employee_creation(client):
    org_id = _seed_org_with_admin("EMPAYCHK", "emp-after-pay@example.com")
    token = _token_for("emp-after-pay@example.com")

    # Before confirmation this PRODUCTION org has no subscription at all —
    # payroll_router's require_active_subscription gate is exactly what the
    # user saw as "can't add employees".
    blocked = client.get("/api/payroll/employees", headers=_auth(token))
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["trace"]["reason"] == "no_subscription"

    r = _confirm(client, "emp-after-pay@example.com",
                 _stripe_session(org_id, subscription="sub_EMPLOYEE_PAID"), token=token)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ACTIVE" and r.json()["workspace_type"] == "PRODUCTION"

    listed = client.get("/api/payroll/employees", headers=_auth(token))
    assert listed.status_code == 200, listed.text
    assert listed.json() == []

    created = client.post("/api/payroll/employees", json=_de_employee_payload("12345678901"),
                          headers=_auth(token))
    assert created.status_code == 200, created.text
    assert created.json()["name"] == "Post Payment Employee"


def test_confirm_deferred_checkout_unlocks_employee_creation(client):
    org_id = _seed_org_with_admin("EMPDEFCHK", "emp-after-deferred@example.com", workspace_type="EVALUATION")
    token = _token_for("emp-after-deferred@example.com")

    later = datetime.utcnow() + timedelta(days=30)
    r = _confirm(client, "emp-after-deferred@example.com",
                 _stripe_session(org_id, subscription="sub_EMPLOYEE_DEFERRED",
                                 payment_status="no_payment_required", commencement=later),
                 token=token)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "TRIALING" and r.json()["deferred"] is True

    # TRIALING is within its active window (not GRACE_READONLY/CLOSED) and
    # the EVALUATION workspace passes require_active_subscription — the
    # customer gets full payroll access while nothing is charged yet.
    listed = client.get("/api/payroll/employees", headers=_auth(token))
    assert listed.status_code == 200, listed.text
    created = client.post("/api/payroll/employees", json=_de_employee_payload("12345678902"),
                          headers=_auth(token))
    assert created.status_code == 200, created.text


# ── QA bug #6: billing shows a different plan / double checkout ─────────────

def _make_org_with_admin(code, email, *, sub_status=None, stripe_sub_id=None, version=None,
                         workspace_type="PRODUCTION"):
    org = Organization(
        organization_name=f"{code} Corp", organization_code=code, workspace_type=workspace_type,
        country="DE", is_active=True, billing_classification="COMMERCIAL_ACTIVE", charge_enabled=True,
    )
    _db.add(org)
    _db.flush()
    _db.add(User(email=email, hashed_password=hash_password("strong-password"), role=UserRole.ORG_ADMIN,
                 first_name="T", last_name="Admin", organization_id=org.id, is_active=True))
    sub = None
    if sub_status:
        sub = BillingSubscription(
            organization_id=org.id, plan_version_id=(version or _version).id,
            billing_authority=BillingAuthority.STANDALONE.value, status=sub_status,
            current_period_start=datetime.utcnow() - timedelta(days=1),
            current_period_end=datetime.utcnow() + timedelta(days=20),
            stripe_subscription_id=stripe_sub_id,
        )
        _db.add(sub)
    _db.commit()
    return org, sub


def test_trialing_subscription_with_card_changes_plan_in_place_not_second_checkout(client):
    """A paid plan whose first charge is deferred is TRIALING with a Stripe
    subscription. Choosing another plan used to open a SECOND Checkout:
    a second Stripe subscription that keeps billing after the webhook
    overwrote the first subscription id locally."""
    org, sub = _make_org_with_admin("DEFCHK", "defchk-admin@example.com",
                                    sub_status=SubscriptionStatus.TRIALING.value, stripe_sub_id="sub_FAKE_DEFERRED")
    stripe_sub = MagicMock()
    stripe_sub.to_dict.return_value = {"id": "sub_FAKE_DEFERRED", "items": {"data": [{"id": "si_DEFERRED"}]}}
    with patch.object(stripe.Subscription, "retrieve", return_value=stripe_sub), \
         patch.object(stripe.Subscription, "modify") as modify, \
         patch.object(stripe.checkout.Session, "create") as session_create:
        token = _login(client, "defchk-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["plan_changed"] is True
    session_create.assert_not_called()
    assert modify.call_args.args[0] == "sub_FAKE_DEFERRED"
    # Before the first charge only the SCHEDULED plan changes (no proration);
    # the trial keeps its effective plan until Stripe charges.
    assert modify.call_args.kwargs["proration_behavior"] == "none"
    _db.expire_all()
    row = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).one()
    assert row.scheduled_plan_version_id == _business_version.id
    assert row.plan_version_id == sub.plan_version_id
    assert "scheduled" in r.json()["message"]


def test_no_card_trial_upgrade_defers_first_charge_to_trial_end(client):
    token = _login(client, "eval-admin@example.com")
    r = client.post("/api/billing/checkout", json={"plan_code": "PROFESSIONAL"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    kwargs = stripe.checkout.Session.create.call_args.kwargs
    _db.expire_all()
    trial_sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _eval_org.id).one()
    expected = int(trial_sub.current_period_end.replace(tzinfo=timezone.utc).timestamp())
    assert kwargs["subscription_data"]["trial_end"] == expected
    # Tagged so another deployment sharing the Stripe account ignores it.
    assert kwargs["metadata"]["organization_code"] == "EVALCHK"
    assert kwargs["metadata"]["zp_environment"] == "development"


def test_webhook_checkout_from_another_environment_is_ignored(client):
    org, _ = _make_org_with_admin("ENVCHK", "env-admin@example.com")
    r = _post_webhook(client, "checkout.session.completed", {
        "metadata": {"organization_id": str(org.id), "organization_code": "ENVCHK",
                     "zp_environment": "production", "plan_version_id": str(_version.id)},
        "subscription": "sub_PROD_ENV",
    }, event_id="evt_env_mismatch_001")
    assert r.status_code == 200, r.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).count() == 0


def test_webhook_checkout_for_a_colliding_org_id_is_ignored(client):
    """Same org id, but a different organization in this database."""
    org, _ = _make_org_with_admin("IDCHK", "id-admin@example.com")
    r = _post_webhook(client, "checkout.session.completed", {
        "metadata": {"organization_id": str(org.id), "organization_code": "SOMEONE-ELSE",
                     "zp_environment": "development", "plan_version_id": str(_version.id)},
        "subscription": "sub_COLLIDE",
    }, event_id="evt_org_collision_001")
    assert r.status_code == 200, r.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).count() == 0


def _core_plan_with_retired_v1():
    plan = plan_catalog.create_plan(db=_db, code="CORE", name="Core", actor_user_id=_super.id)
    versions = []
    for _n in (1, 2):
        v = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={"features": []},
                                             scale_limits={}, actor_user_id=_super.id)
        plan_catalog.approve_plan_version(_db, v.id, actor_user_id=_super.id)
        plan_catalog.publish_plan_version(_db, v.id, published_by_user_id=_super.id)
        _db.refresh(v)
        versions.append(v)
    v1, v2 = versions
    v1.stripe_price_id = "price_FAKE_CORE_V1"
    v1.status = "RETIRED"
    v2.stripe_price_id = "price_FAKE_CORE_V2"
    _db.commit()
    return v1, v2


def test_subscription_updated_with_old_version_price_keeps_current_version(client):
    """After the v2 version migration Stripe still bills the v1 price; every
    subscription update used to move the customer back to the RETIRED v1."""
    v1, v2 = _core_plan_with_retired_v1()
    org, sub = _make_org_with_admin("CORECHK", "core-admin@example.com", sub_status=SubscriptionStatus.ACTIVE.value,
                                    stripe_sub_id="sub_FAKE_CORE", version=v2)
    r = _post_webhook(client, "customer.subscription.updated", {
        "id": "sub_FAKE_CORE", "status": "active",
        "items": {"data": [{"price": {"id": "price_FAKE_CORE_V1"}}]},
    }, event_id="evt_core_v1_price_001")
    assert r.status_code == 200, r.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one().plan_version_id == v2.id


def test_subscription_updated_applies_current_stripe_state_not_a_stale_event(client):
    """A delayed event still naming the old price must not roll back a newer
    plan change: the handler re-reads the subscription from Stripe."""
    org, sub = _make_org_with_admin("STALECHK", "stale-admin@example.com",
                                    sub_status=SubscriptionStatus.ACTIVE.value, stripe_sub_id="sub_FAKE_STALE",
                                    version=_business_version)
    current = MagicMock()
    current.to_dict.return_value = {"id": "sub_FAKE_STALE", "status": "active",
                                    "items": {"data": [{"price": {"id": "price_FAKE_BUSINESS"}}]}}
    with patch.object(stripe.Subscription, "retrieve", return_value=current):
        r = _post_webhook(client, "customer.subscription.updated", {
            "id": "sub_FAKE_STALE", "status": "active",
            "items": {"data": [{"price": {"id": "price_FAKE12345"}}]},  # stale: old Professional price
        }, event_id="evt_stale_001")
    assert r.status_code == 200, r.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one() \
        .plan_version_id == _business_version.id


def test_my_subscription_reports_trial_plan_price_and_payment_facts(client):
    token = _login(client, "eval-admin@example.com")
    r = client.get("/api/billing/my-subscription", headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["plan_code"] == "PROFESSIONAL" and body["plan_name"] == "Professional"
    assert float(body["monthly_price_usd"]) == 50.0
    assert body["is_trial"] is True and body["has_payment_method"] is False

    status = client.get("/api/billing/trial-status", headers=_auth(token)).json()
    assert status["has_payment_method"] is False


def test_start_trial_records_the_plan_the_admin_picked(client):
    _make_org_with_admin("STARTCHK", "start-admin@example.com")
    token = _login(client, "start-admin@example.com")
    r = client.post("/api/billing/start-trial", json={"plan_code": "business"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    body = client.get("/api/billing/my-subscription", headers=_auth(token)).json()
    # The trial runs on Core (Professional when Core isn't published, as in
    # parts of this module) - never on the bigger chosen plan, which is the
    # SCHEDULED plan.
    assert body["is_trial"] is True
    assert body["plan_code"] in ("CORE", "PROFESSIONAL")
    assert body["commercial_state"]["scheduled_plan"]["code"] == "BUSINESS"
    assert body["commercial_state"]["signup_path"] == "trial"
    assert body["intended_plan_code"] == "BUSINESS"


def test_start_trial_still_works_without_a_body(client):
    _make_org_with_admin("NOBODYCHK", "nobody-admin@example.com")
    token = _login(client, "nobody-admin@example.com")
    r = client.post("/api/billing/start-trial", headers=_auth(token))
    assert r.status_code == 200, r.text
    assert client.get("/api/billing/my-subscription", headers=_auth(token)).json()["intended_plan_code"] is None


# ── Stripe event aliases ────────────────────────────────────────────────────
# Stripe accounts on different API versions emit async_payment_succeeded for
# delayed payment methods and payment_succeeded instead of invoice.paid. Both
# carry the same payload as their better-known counterparts, so they must
# activate/recover a subscription identically.

def test_webhook_async_payment_succeeded_activates_checkout(client):
    org, _ = _make_org_with_admin("ASYNCPAY", "async-pay-admin@example.com")
    r = _post_webhook(client, "checkout.session.async_payment_succeeded", {
        "metadata": {"organization_id": str(org.id), "plan_version_id": str(_version.id)},
        "subscription": "sub_ASYNC_PAY_001",
    }, event_id="evt_async_pay_001")
    assert r.status_code == 200, r.text
    _db.expire_all()
    sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).one()
    assert sub.status == SubscriptionStatus.ACTIVE.value
    assert sub.stripe_subscription_id == "sub_ASYNC_PAY_001"


def test_webhook_invoice_payment_succeeded_recovers_to_active(client):
    org, _ = _make_org_with_admin("INVSUCC", "inv-succ-admin@example.com")
    token = _token_for("inv-succ-admin@example.com")
    r = _confirm(client, "inv-succ-admin@example.com",
                 _stripe_session(org.id, subscription="sub_INV_SUCC_001"), token=token)
    assert r.status_code == 200, r.text

    failed = _post_webhook(client, "invoice.payment_failed", {
        "subscription": "sub_INV_SUCC_001", "id": "in_INV_SUCC_FAILED",
    }, event_id="evt_inv_succ_failed_001")
    assert failed.status_code == 200, failed.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).one() \
        .status == SubscriptionStatus.PAST_DUE.value

    paid = _post_webhook(client, "invoice.payment_succeeded", {
        "subscription": "sub_INV_SUCC_001", "id": "in_INV_SUCC_PAID", "amount_paid": 5000,
    }, event_id="evt_inv_succ_paid_001")
    assert paid.status_code == 200, paid.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).one() \
        .status == SubscriptionStatus.ACTIVE.value


# ── Customer-facing plan name on Stripe Checkout / invoices (QA 2026-12-15: "Core v2") ───────────

def test_the_stripe_product_is_named_after_the_plan_not_its_internal_version(client):
    """Checkout and the invoice line show the Stripe Product name: it must be 'Core', never 'Core v2'."""
    from app.modules.billing.router import _ensure_stripe_price

    plan = plan_catalog.create_plan(db=_db, code="NAMECHK", name="Namechk", actor_user_id=_super.id)
    for _n in (1, 2):                                                           # version 2, as in "Core v2"
        v2 = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={"features": []}, scale_limits={},
                                              actor_user_id=_super.id)
    assert v2.version == 2 and v2.stripe_price_id is None
    product, price = MagicMock(id="prod_FAKE"), MagicMock(id="price_FAKE_NEW")
    with patch.object(stripe.Product, "create", return_value=product) as create_product, \
         patch.object(stripe.Price, "create", return_value=price), \
         patch.object(plan_catalog, "resolve_plan_monthly_price_cents", return_value=5000):
        assert _ensure_stripe_price(_db, v2, plan) == "price_FAKE_NEW"
    kwargs = create_product.call_args.kwargs
    assert kwargs["name"] == plan.name and not kwargs["name"].endswith(f"v{v2.version}")
    assert kwargs["metadata"]["plan_version_id"] == str(v2.id)                  # the version is kept as metadata only


@pytest.mark.parametrize("failure", [
    stripe.error.CardError("Your card was declined.", "card", "card_declined"),
    stripe.error.CardError("Authentication required.", "card", "authentication_required"),   # 3-D Secure not completed
    stripe.error.InvalidRequestError("This customer has no attached payment source.", "payment_method"),
    stripe.error.APIConnectionError("network"),
], ids=["declined", "3ds-required", "no-payment-method", "stripe-unreachable"])
def test_a_paid_upgrade_never_changes_the_plan_unless_the_payment_succeeds(client, failure):
    """Bug 46: whatever way the payment cannot complete, the organization stays on its old plan, locally and at Stripe."""
    _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _paid_org.id).update(
        {"plan_version_id": _version.id, "scheduled_plan_version_id": None, "status": SubscriptionStatus.ACTIVE.value})
    _db.commit()                                                                # earlier tests moved it to BUSINESS
    changed_before = _db.query(BillingCommercialAuditEvent).filter(
        BillingCommercialAuditEvent.event_type == "SELF_SERVICE_PLAN_CHANGED").count()
    stripe_sub = MagicMock()
    stripe_sub.to_dict.return_value = {"id": "sub_FAKE_PAID", "items": {"data": [{"id": "si_FAKE_ITEM"}]}}
    with patch.object(stripe.Subscription, "retrieve", return_value=stripe_sub), \
         patch.object(stripe.Subscription, "modify", side_effect=failure) as modify:
        token = _login(client, "paid-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 400, r.text
    assert modify.call_args.kwargs["payment_behavior"] == "pending_if_incomplete"        # Stripe must collect it now
    _db.expire_all()
    sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == _paid_org.id).one()
    assert sub.plan_version_id == _version.id
    assert _db.query(BillingCommercialAuditEvent).filter(
        BillingCommercialAuditEvent.event_type == "SELF_SERVICE_PLAN_CHANGED").count() == changed_before



def test_c7_super_admin_renames_existing_stripe_products_with_a_reason_and_an_audit_row(client):
    """C7: an audited action renames "Core v2" products to the plan's display name; Prices are never touched."""
    plan = plan_catalog.create_plan(db=_db, code="RENAMECHK", name="Renamechk", actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={"features": []}, scale_limits={},
                                               actor_user_id=_super.id)
    version.stripe_price_id = "price_RENAME_OLD"
    _db.commit()
    token = _login(client, _super.email)
    from app.modules.billing.models import BillingPlan, BillingPlanVersion
    names = {f"prod_{v.stripe_price_id}": p.name for v, p in _db.query(BillingPlanVersion, BillingPlan)
             .join(BillingPlan, BillingPlan.id == BillingPlanVersion.plan_id).filter(
                 BillingPlanVersion.stripe_price_id.isnot(None)).all()}
    names["prod_price_RENAME_OLD"] = "Renamechk v2"                             # every other product is already clean
    with patch.object(stripe.Price, "retrieve", side_effect=lambda pid: {"product": f"prod_{pid}"}), \
         patch.object(stripe.Product, "retrieve", side_effect=lambda pid: {"id": pid, "name": names[pid]}), \
         patch.object(stripe.Product, "modify") as modify, \
         patch.object(stripe.Price, "modify") as price_modify:
        preview = client.get("/api/super-admin/billing/stripe-products/renames", headers=_auth(token))
        assert preview.status_code == 200, preview.text
        assert preview.json()["renames"] == [{"product_id": "prod_price_RENAME_OLD", "current_name": "Renamechk v2",
                                              "new_name": "Renamechk", "plan_code": "RENAMECHK",
                                              "plan_version_id": version.id, "plan_version": version.version}]
        modify.assert_not_called()                                              # the preview changes nothing
        assert client.post("/api/super-admin/billing/stripe-products/rename", json={"reason": ""},
                           headers=_auth(token)).status_code == 422             # a reason is required
        r = client.post("/api/super-admin/billing/stripe-products/rename",
                        json={"reason": "Customers saw 'v2' at checkout"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert modify.call_args.args[0] == "prod_price_RENAME_OLD" and modify.call_args.kwargs["name"] == "Renamechk"
    assert modify.call_args.kwargs["metadata"]["plan_version"] == str(version.version)
    price_modify.assert_not_called()
    audit = _db.query(BillingCommercialAuditEvent).filter(
        BillingCommercialAuditEvent.event_type == "STRIPE_PRODUCTS_RENAMED").one()
    assert audit.payload["reason"] == "Customers saw 'v2' at checkout" and audit.payload["stripe_mode"] == "test"


# ── 2026-12-21: no plan change without payment (plan_change.py) ──────────

def _events(org_id, event_type):
    _db.expire_all()
    return _db.query(BillingCommercialAuditEvent).filter(
        BillingCommercialAuditEvent.organization_id == org_id,
        BillingCommercialAuditEvent.event_type == event_type).order_by(BillingCommercialAuditEvent.id).all()


def _stripe_sub_obj(sub_id, price_id="price_FAKE12345", **extra):
    obj = MagicMock()
    obj.to_dict.return_value = {"id": sub_id, "customer": "cus_FAKE", "items": {"data": [{"id": "si_X", "price": {"id": price_id}, "quantity": 1}]}, **extra}
    return obj


def test_upgrade_is_applied_only_after_the_payment_arrives(client):
    """The upgrade is invoiced now with pending_if_incomplete. While the payment is pending the org stays on its old plan and gets a
    pay link; the new plan arrives with the Stripe subscription update that follows the payment, with the invoice as the reference."""
    org, sub = _make_org_with_admin("UPGPAY", "upgpay-admin@example.com", sub_status=SubscriptionStatus.ACTIVE.value,
                                    stripe_sub_id="sub_FAKE_UPGPAY")
    pending = {"id": "sub_FAKE_UPGPAY", "items": {"data": [{"id": "si_X", "price": {"id": "price_FAKE12345"}}]},
               "pending_update": {"subscription_items": [{"price": {"id": "price_FAKE_BUSINESS"}}]},
               "latest_invoice": {"id": "in_FAKE_UP1", "status": "open", "hosted_invoice_url": "https://pay.stripe.test/in_FAKE_UP1"}}
    with patch.object(stripe.Subscription, "retrieve", return_value=_stripe_sub_obj("sub_FAKE_UPGPAY")), \
         patch.object(stripe.Subscription, "modify", return_value=pending) as modify:
        token = _login(client, "upgpay-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["payment_required"] is True and body["plan_changed"] is False
    assert body["payment_url"] == "https://pay.stripe.test/in_FAKE_UP1" and "Payment needed" in body["message"]
    assert modify.call_args.kwargs["payment_behavior"] == "pending_if_incomplete"
    assert modify.call_args.kwargs["idempotency_key"]
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one().plan_version_id == _version.id   # still the old plan
    assert len(_events(org.id, "UPGRADE_PENDING_PAYMENT")) == 1
    me = client.get("/api/billing/my-subscription", headers=_auth(token)).json()["commercial_state"]["plan_change"]
    assert me["pending_upgrade"]["plan_code"] == "BUSINESS" and me["pending_upgrade"]["payment_url"].endswith("in_FAKE_UP1")

    # The payment succeeds: Stripe updates the subscription to the new price.
    paid = _stripe_sub_obj("sub_FAKE_UPGPAY", "price_FAKE_BUSINESS", status="active", latest_invoice="in_FAKE_UP1")
    with patch.object(stripe.Subscription, "retrieve", return_value=paid):
        w = _post_webhook(client, "customer.subscription.updated", {
            "id": "sub_FAKE_UPGPAY", "status": "active", "items": {"data": [{"price": {"id": "price_FAKE_BUSINESS"}}]}},
            event_id="evt_upgpay_paid_001")
    assert w.status_code == 200, w.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one().plan_version_id == _business_version.id
    upgraded = _events(org.id, "PLAN_UPGRADED")
    assert len(upgraded) == 1 and upgraded[0].payload["payment_reference"] == "in_FAKE_UP1"
    me = client.get("/api/billing/my-subscription", headers=_auth(token)).json()["commercial_state"]["plan_change"]
    assert me["pending_upgrade"] is None


def test_a_subscription_update_with_a_pending_payment_never_applies_the_new_plan(client):
    org, sub = _make_org_with_admin("UPGPEND", "upgpend-admin@example.com", sub_status=SubscriptionStatus.ACTIVE.value,
                                    stripe_sub_id="sub_FAKE_UPGPEND")
    state = {"id": "sub_FAKE_UPGPEND", "status": "active", "items": {"data": [{"price": {"id": "price_FAKE_BUSINESS"}}]},
             "pending_update": {"subscription_items": []}}
    with patch.object(stripe.Subscription, "retrieve", return_value=MagicMock(to_dict=MagicMock(return_value=state))):
        w = _post_webhook(client, "customer.subscription.updated", state, event_id="evt_upgpend_001")
    assert w.status_code == 200, w.text
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one().plan_version_id == _version.id


def test_a_paying_org_without_a_card_cannot_upgrade_and_is_sent_to_add_one(client):
    org, sub = _make_org_with_admin("NOCARDUP", "nocardup-admin@example.com", sub_status=SubscriptionStatus.ACTIVE.value,
                                    stripe_sub_id="sub_FAKE_NOCARD")
    with patch.object(stripe.Subscription, "retrieve", return_value=_stripe_sub_obj("sub_FAKE_NOCARD")), \
         patch.object(stripe.Customer, "retrieve", return_value={"id": "cus_FAKE", "invoice_settings": {}}), \
         patch.object(stripe.PaymentMethod, "list", return_value={"data": []}), \
         patch.object(stripe.billing_portal.Session, "create", return_value=MagicMock(url="https://portal.stripe.test/add")), \
         patch.object(stripe.Subscription, "modify") as modify:
        token = _login(client, "nocardup-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["needs_card"] is True and r.json()["plan_changed"] is False and r.json()["payment_url"].endswith("/add")
    modify.assert_not_called()
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one().plan_version_id == _version.id
    assert len(_events(org.id, "PLAN_CHANGE_REFUSED")) == 1


def test_a_downgrade_waits_for_the_end_of_the_period_and_can_be_cancelled(client):
    org, sub = _make_org_with_admin("DOWNSCH", "downsch-admin@example.com", sub_status=SubscriptionStatus.ACTIVE.value,
                                    stripe_sub_id="sub_FAKE_DOWN", version=_business_version)
    current = _stripe_sub_obj("sub_FAKE_DOWN", "price_FAKE_BUSINESS", default_payment_method="pm_FAKE")
    with patch.object(stripe.Subscription, "retrieve", return_value=current), \
         patch.object(stripe.Subscription, "modify") as modify, \
         patch.object(stripe.SubscriptionSchedule, "create", return_value={"id": "sched_FAKE", "phases": [{"start_date": 1700000000, "end_date": 1702600000}]}) as create, \
         patch.object(stripe.SubscriptionSchedule, "modify") as sched_modify:
        token = _login(client, "downsch-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "PROFESSIONAL"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["scheduled"] is True and body["plan_changed"] is False and body["message"].startswith("Changes to Professional on ")
    modify.assert_not_called()                                         # the subscription itself is untouched now
    assert create.call_args.kwargs["idempotency_key"] and sched_modify.call_args.kwargs["idempotency_key"]
    phases = sched_modify.call_args.kwargs["phases"]
    assert phases[0]["items"][0]["price"] == "price_FAKE_BUSINESS" and phases[1]["items"][0]["price"] == "price_FAKE12345"
    _db.expire_all()
    row = _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one()
    assert row.plan_version_id == _business_version.id and row.scheduled_plan_version_id == _version.id   # entitlements unchanged now
    assert len(_events(org.id, "DOWNGRADE_SCHEDULED")) == 1
    state = client.get("/api/billing/my-subscription", headers=_auth(token)).json()["commercial_state"]["plan_change"]
    assert state["scheduled_change"]["plan_code"] == "PROFESSIONAL"

    # Stripe attaching the schedule must not wipe the scheduled change; a mid-period invoice must not apply it early.
    with_schedule = {"id": "sub_FAKE_DOWN", "status": "active", "schedule": "sched_FAKE",
                     "items": {"data": [{"price": {"id": "price_FAKE_BUSINESS"}}]}}
    with patch.object(stripe.Subscription, "retrieve", return_value=MagicMock(to_dict=MagicMock(return_value=with_schedule))):
        assert _post_webhook(client, "customer.subscription.updated", with_schedule, event_id="evt_down_sched_001").status_code == 200
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one().scheduled_plan_version_id == _version.id

    # Cancel the scheduled change.
    with patch.object(stripe.Subscription, "retrieve", return_value=_stripe_sub_obj("sub_FAKE_DOWN", "price_FAKE_BUSINESS", schedule="sched_FAKE")), \
         patch.object(stripe.SubscriptionSchedule, "release") as release:
        c = client.post("/api/billing/my-subscription/scheduled-change/cancel", headers=_auth(token))
    assert c.status_code == 200, c.text
    release.assert_called_once()
    assert release.call_args.kwargs["idempotency_key"]
    _db.expire_all()
    assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one().scheduled_plan_version_id is None
    assert len(_events(org.id, "SCHEDULED_CHANGE_CANCELLED")) == 1


def test_a_mid_period_invoice_does_not_apply_a_waiting_downgrade_but_the_renewal_does(client):
    org, sub = _make_org_with_admin("DOWNREN", "downren-admin@example.com", sub_status=SubscriptionStatus.ACTIVE.value,
                                    stripe_sub_id="sub_FAKE_DOWNREN", version=_business_version)
    sub.scheduled_plan_version_id = _version.id
    _db.commit()
    live = MagicMock()
    live.__getitem__.side_effect = lambda k: {"items": {"data": [{"current_period_end": int(time.time()) + 86400 * 30}]}}[k]
    def invoice(reason):
        return {"id": f"in_{reason}", "subscription": "sub_FAKE_DOWNREN", "amount_paid": 5000, "billing_reason": reason,
                "status": "paid", "parent": {"subscription_details": {"subscription": "sub_FAKE_DOWNREN"}}}
    with patch.object(stripe.Subscription, "retrieve", return_value=live):
        _post_webhook(client, "invoice.paid", invoice("subscription_update"), event_id="evt_downren_001")
        _db.expire_all()
        assert _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one().plan_version_id == _business_version.id
        _post_webhook(client, "invoice.paid", invoice("subscription_cycle"), event_id="evt_downren_002")
    _db.expire_all()
    row = _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one()
    assert row.plan_version_id == _version.id and row.scheduled_plan_version_id is None


def test_a_trial_org_choosing_a_plan_goes_to_checkout_and_keeps_trial_entitlements(client):
    org, sub = _make_org_with_admin("TRIALPAY", "trialpay-admin@example.com", sub_status=SubscriptionStatus.TRIALING.value,
                                    workspace_type="EVALUATION")
    with patch.object(stripe.checkout.Session, "create", return_value=MagicMock(url="https://checkout.stripe.test/c")) as create, \
         patch.object(stripe.Subscription, "modify") as modify:
        token = _login(client, "trialpay-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 200, r.text
    assert r.json()["checkout_url"] == "https://checkout.stripe.test/c" and r.json()["plan_changed"] is False
    modify.assert_not_called()
    assert create.call_args.kwargs["idempotency_key"]
    _db.expire_all()
    row = _db.query(BillingSubscription).filter(BillingSubscription.id == sub.id).one()
    assert row.plan_version_id == _version.id and row.scheduled_plan_version_id is None      # nothing assigned before payment


def test_a_contract_org_cannot_change_plan_and_the_page_says_why(client):
    token = _login(client, "enterprise-admin@example.com")
    r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 409 and "set by your contract" in r.text
    assert r.json().get("detail") and _events(_enterprise_chk_org.id, "PLAN_CHANGE_REFUSED")
    me = client.get("/api/billing/my-subscription", headers=_auth(token)).json()["commercial_state"]["plan_change"]
    assert me["allowed"] is False and me["code"] == "PLAN_SET_BY_CONTRACT"
    cancel = client.post("/api/billing/my-subscription/scheduled-change/cancel", headers=_auth(token))
    assert cancel.status_code == 409


def test_an_overdue_org_cannot_change_plan_until_it_pays(client):
    org, sub = _make_org_with_admin("OVERDUE1", "overdue1-admin@example.com", sub_status=SubscriptionStatus.PAST_DUE.value,
                                    stripe_sub_id="sub_FAKE_OVERDUE")
    with patch.object(stripe.checkout.Session, "create") as create, patch.object(stripe.Subscription, "modify") as modify:
        token = _login(client, "overdue1-admin@example.com")
        r = client.post("/api/billing/checkout", json={"plan_code": "BUSINESS"}, headers=_auth(token))
    assert r.status_code == 409 and "overdue" in r.text.lower()
    create.assert_not_called(); modify.assert_not_called()


def test_the_api_has_no_org_admin_route_that_assigns_a_plan_directly(client):
    """Every write route an Org Admin can reach under /api/billing goes through Stripe. A new one must be reviewed on purpose."""
    from app.main import app
    routes = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        if path.startswith("/api/billing/") and not path.startswith("/api/billing/webhooks"):
            for m in (getattr(route, "methods", None) or ()):
                if m in {"POST", "PUT", "PATCH", "DELETE"}:
                    routes.add((m, path))
    assert routes == {
        ("POST", "/api/billing/checkout"), ("POST", "/api/billing/checkout/confirm"), ("POST", "/api/billing/start-trial"),
        ("POST", "/api/billing/cancel"), ("POST", "/api/billing/my-subscription/billing-portal"),
        ("POST", "/api/billing/my-subscription/scheduled-change/cancel"),
        ("POST", "/api/billing/my-subscription/invoices/{invoice_id}/resend"),
        ("POST", "/api/billing/my-notifications/read-all"), ("POST", "/api/billing/my-notifications/{notification_id}/read"),
    }, routes
    # start-trial never makes the chosen paid plan effective.
    org, sub = _make_org_with_admin("NOPLAN", "noplan-admin@example.com")
    token = _login(client, "noplan-admin@example.com")
    client.post("/api/billing/start-trial", json={"plan_code": "BUSINESS", "plan_version_id": _business_version.id}, headers=_auth(token))
    _db.expire_all()
    row = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).first()
    assert row is None or row.plan_version_id != _business_version.id
