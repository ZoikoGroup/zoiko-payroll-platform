"""
tests/test_plan_resolution.py
-------------------------------
Phase 1 of the billing overhaul: one plan resolver (billing/plan_resolver.py)
and sign-up paths that create the right subscription state.

    free trial            TRIALING    effective Core      scheduled = chosen
    paid immediately      ACTIVE      effective = chosen  nothing scheduled
    paid, payment pending INCOMPLETE  effective Core      scheduled = chosen
    trial + card added    TRIALING    effective kept      scheduled = chosen
    first real charge     ACTIVE      scheduled -> effective
    enterprise order form ACTIVE      ENTERPRISE          nothing scheduled

Also: a Stripe-backed trial is never expired by the app (a late invoice.paid
must not lock a paying org out), trials started before this change keep
their plan (decision D1), and a client-sent service_commencement_at can no
longer turn a paid sign-up into a trial.

Hermetic SQLite pattern (same as test_checkout_flow.py). No Stripe calls:
every Stripe API used is patched.
"""

import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

_TMP = tempfile.mkdtemp(prefix="plan_resolution_test_")
os.environ["PAYROLL_DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'test.sqlite3')}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_FROM_EMAIL"] = ""
os.environ["ASSIST_SWEEP_ENABLED"] = "false"
os.environ["TRIAL_SWEEP_ENABLED"] = "false"
os.environ["STRIPE_SECRET_KEY"] = "sk_test_FAKE"
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_FAKEFAKEFAKE"
os.environ["STRIPE_CHECKOUT_SUCCESS_URL"] = "http://localhost:3000/billing/checkout/success"
os.environ["STRIPE_CHECKOUT_CANCEL_URL"] = "http://localhost:3000/billing/checkout/cancel"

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
from app.modules.billing import entitlements, jurisdiction_entitlement as je, plan_catalog, plan_resolver  # noqa: E402
from app.modules.billing import router as billing_router  # noqa: E402
from app.modules.billing.feature_keys import MAX_ENTITIES, MAX_JURISDICTIONS, PAYROLL_RUNS  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCommercialAuditEvent,
    BillingPriceCatalogItem,
    BillingSubscription,
    CatalogItemStatus,
    SubscriptionStatus,
)
from app.modules.billing.schemas import BillingCheckoutRequest, BillingStartTrialRequest  # noqa: E402
from app.modules.billing.trial_lifecycle import (  # noqa: E402
    TRIAL_STAGE_ACTIVE,
    resolve_trial_stage,
    run_trial_expiry_sweep,
)
from app.modules.organizations.models import Organization  # noqa: E402

assert _make_url(engine.url).get_backend_name() == "sqlite", engine.url

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="resolver-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Super", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()


def _publish(code, name, countries, price):
    plan = plan_catalog.create_plan(db=_db, code=code, name=name, actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={}, scale_limits={},
                                               actor_user_id=_super.id)
    for key, value in ((PAYROLL_RUNS, None), (MAX_ENTITIES, 10), (MAX_JURISDICTIONS, countries)):
        plan_catalog.add_entitlement_flag(_db, version.id, key, value, actor_user_id=_super.id)
    plan_catalog.approve_plan_version(_db, version.id, actor_user_id=_super.id)
    plan_catalog.publish_plan_version(_db, version.id, published_by_user_id=_super.id)
    _db.refresh(version)
    version.stripe_price_id = f"price_FAKE_{code}"
    _db.add(BillingPriceCatalogItem(catalog_version="2026-TEST", component_type=code, currency="USD",
                                    unit_amount=Decimal(price), status=CatalogItemStatus.PUBLISHED.value))
    _db.commit()
    _db.refresh(version)
    return version


_core = _publish("CORE", "Core", 1, "20.00")
_pro = _publish("PROFESSIONAL", "Professional", 3, "50.00")
_business = _publish("BUSINESS", "Business", 10, "200.00")

_counter = {"n": 0}


# ── Module isolation (same pattern as test_checkout_flow.py) ─────────────────
# This file imported a fresh copy of app.* bound to its own SQLite database.
# Put the other test files' modules back now, and swap this file's copy in
# only while its own tests run, so no other file sees two copies of the same
# classes (that broke unrelated tests sharing an xdist worker).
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


def _org_and_admin(*, workspace_type="PRODUCTION", billable=False):
    _counter["n"] += 1
    n = _counter["n"]
    org = Organization(organization_name=f"Resolver Org {n}", organization_code=f"RES{n:03d}", country="DE",
                       workspace_type=workspace_type, is_active=True,
                       billing_classification="COMMERCIAL_ACTIVE" if billable else "NON_CHARGEABLE",
                       charge_enabled=billable)
    _db.add(org)
    _db.flush()
    admin = User(email=f"resolver-admin-{n}@example.com", hashed_password=hash_password("strong-password"),
                 role=UserRole.ORG_ADMIN, first_name="Org", last_name="Admin", organization_id=org.id, is_active=True)
    _db.add(admin)
    _db.commit()
    return org, admin


class _Obj(dict):
    """dict that also answers attribute access, like a StripeObject."""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc

    def to_dict(self):
        return self


def _stripe_sub(sub_id, end, *, status="active", price_id=None):
    start = int((datetime.utcnow() - timedelta(minutes=1)).timestamp())
    item = _Obj(id="si_1", current_period_start=start, current_period_end=int(end.timestamp()),
                price=_Obj(id=price_id) if price_id else None)
    return _Obj(id=sub_id, status=status, items=_Obj(data=[item]))


def _complete_checkout(org, version, sub_id, *, payment_status="paid", commencement=None):
    end = commencement or (datetime.utcnow() + timedelta(days=30))
    session = {
        "id": f"cs_{sub_id}",
        "subscription": sub_id,
        "payment_status": payment_status,
        "metadata": {"organization_id": str(org.id), "plan_version_id": str(version.id),
                     "service_commencement_at": (commencement or datetime.utcnow()).isoformat()},
    }
    with patch.object(stripe.Subscription, "retrieve", return_value=_stripe_sub(sub_id, end)):
        return billing_router._apply_checkout_session_completed(_db, org.id, version.id, session,
                                                                stripe_event_id=None, source="test")


def _sub(org):
    _db.expire_all()
    return _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).one()


def _state(org):
    _db.expire_all()
    return plan_resolver.resolve_commercial_state(_db, org.id)


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _post_webhook(client, event_type, data, event_id):
    event = {"id": event_id, "type": event_type, "data": {"object": data}}
    with patch.object(stripe.Webhook, "construct_event", return_value=event):
        return client.post("/api/billing/webhooks/stripe", content=b"{}",
                           headers={"stripe-signature": "t=1,v1=x", "content-type": "application/json"})


# ── Free trial ───────────────────────────────────────────────────────────────

def test_free_trial_runs_on_core_with_the_chosen_plan_scheduled():
    org, admin = _org_and_admin()
    resp = billing_router.start_trial(BillingStartTrialRequest(plan_code="business"), _db, admin)
    assert resp.effective_plan_code == "CORE" and resp.scheduled_plan_code == "BUSINESS"

    sub = _sub(org)
    assert sub.status == SubscriptionStatus.TRIALING.value
    assert sub.plan_version_id == _core.id
    assert sub.scheduled_plan_version_id == _business.id

    state = _state(org)
    assert state["status"] == "TRIALING" and state["is_trial"] is True
    assert state["effective_plan"]["code"] == "CORE"
    assert state["entitlements"][MAX_JURISDICTIONS] == 1          # Core's limits, not Business's
    assert state["scheduled_plan"]["code"] == "BUSINESS"
    assert state["scheduled_price"] == Decimal("200.00") and state["currency"] == "USD"
    assert state["trial_end"] == sub.current_period_end
    assert state["next_charge_date"] is None                       # no card yet
    assert state["signup_path"] == "trial" and state["signup_path_inferred"] is False
    # Entitlement checks see Core too.
    assert je.resolve_country_limit(_db, org.id) == 1
    assert entitlements._resolve_entitlement(_db, sub, MAX_JURISDICTIONS) == (True, 1)


def test_expired_no_card_trial_is_grace_and_stays_core():
    org, admin = _org_and_admin()
    billing_router.start_trial(BillingStartTrialRequest(plan_code="professional"), _db, admin)
    sub = _sub(org)
    sub.current_period_end = datetime.utcnow() - timedelta(days=1)
    _db.commit()
    state = _state(org)
    assert state["status"] == "GRACE"
    assert state["effective_plan"]["code"] == "CORE"
    assert state["scheduled_plan"]["code"] == "PROFESSIONAL"


# ── Paid immediately ─────────────────────────────────────────────────────────

def test_checkout_ignores_client_deferral_for_a_paid_signup():
    """PlanReviewPage used to send now+30 days for every paid plan, which
    Stripe turned into a trial. A paid sign-up is charged now."""
    org, admin = _org_and_admin()
    later = datetime.utcnow() + timedelta(days=30)
    with patch.object(stripe.checkout.Session, "create", return_value=MagicMock(url="https://stripe.test/x")) as create:
        billing_router.create_checkout_session(
            BillingCheckoutRequest(plan_code="PROFESSIONAL", service_commencement_at=later), _db, admin)
    kwargs = create.call_args.kwargs
    assert "subscription_data" not in kwargs                       # no Stripe trial_end
    commencement = datetime.fromisoformat(kwargs["metadata"]["service_commencement_at"])
    assert commencement < datetime.utcnow() + timedelta(minutes=1)


def test_paid_immediately_is_active_on_the_chosen_plan():
    org, _ = _org_and_admin(billable=True)
    _complete_checkout(org, _business, "sub_PAID_NOW")
    sub = _sub(org)
    assert sub.status == SubscriptionStatus.ACTIVE.value
    assert sub.plan_version_id == _business.id and sub.scheduled_plan_version_id is None

    state = _state(org)
    assert state["status"] == "ACTIVE" and state["is_trial"] is False
    assert state["effective_plan"]["code"] == "BUSINESS"
    assert state["scheduled_plan"] is None and state["trial_end"] is None
    assert state["next_charge_date"] == sub.current_period_end
    assert state["signup_path"] == "paid_immediately"
    org = _db.query(Organization).filter(Organization.id == org.id).one()
    assert org.workspace_type == "PRODUCTION" and org.signup_plan_code == "BUSINESS"
    assert org.signup_billing_cycle == "MONTHLY" and org.signup_currency == "USD"


# ── Paid, payment pending / failed ───────────────────────────────────────────

def test_unpaid_checkout_is_incomplete_on_core_not_a_trial(client):
    org, _ = _org_and_admin(billable=True)
    _complete_checkout(org, _pro, "sub_UNPAID", payment_status="unpaid")
    sub = _sub(org)
    assert sub.status == SubscriptionStatus.INCOMPLETE.value
    assert sub.plan_version_id == _core.id and sub.scheduled_plan_version_id == _pro.id
    state = _state(org)
    assert state["status"] == "INCOMPLETE" and state["is_trial"] is False
    assert state["effective_plan"]["code"] == "CORE" and state["scheduled_plan"]["code"] == "PROFESSIONAL"
    assert state["signup_path"] == "paid_immediately"
    org_row = _db.query(Organization).filter(Organization.id == org.id).one()
    assert org_row.workspace_type == "PRODUCTION" and org_row.billing_onboarding_status == "PENDING_PAYMENT"
    # Core access, not a lock-out.
    entitlements.require_active_subscription(organization_id=org.id, db=_db)

    # Delayed payment failing keeps it INCOMPLETE (never a trial).
    r = _post_webhook(client, "checkout.session.async_payment_failed",
                      {"id": "cs_sub_UNPAID", "subscription": "sub_UNPAID", "metadata": {}}, "evt_async_fail_1")
    assert r.status_code == 200, r.text
    assert _sub(org).status == SubscriptionStatus.INCOMPLETE.value

    # The payment succeeding later makes the chosen plan effective.
    _complete_checkout(org, _pro, "sub_UNPAID", payment_status="paid")
    sub = _sub(org)
    assert sub.status == SubscriptionStatus.ACTIVE.value
    assert sub.plan_version_id == _pro.id and sub.scheduled_plan_version_id is None


def test_stripe_incomplete_status_maps_to_incomplete(client):
    org, _ = _org_and_admin(billable=True)
    _complete_checkout(org, _pro, "sub_INC_STRIPE")
    fresh = _stripe_sub("sub_INC_STRIPE", datetime.utcnow() + timedelta(days=30), status="incomplete",
                        price_id="price_FAKE_PROFESSIONAL")
    with patch.object(stripe.Subscription, "retrieve", return_value=fresh):
        r = _post_webhook(client, "customer.subscription.updated", {"id": "sub_INC_STRIPE"}, "evt_inc_1")
    assert r.status_code == 200, r.text
    assert _sub(org).status == SubscriptionStatus.INCOMPLETE.value


# ── Trial + card, first charge, plan change ──────────────────────────────────

def test_trial_adding_a_card_keeps_core_until_the_first_real_charge(client):
    org, admin = _org_and_admin()
    billing_router.start_trial(BillingStartTrialRequest(plan_code="professional"), _db, admin)
    trial_end = _sub(org).current_period_end
    _complete_checkout(org, _business, "sub_TRIAL_CARD", commencement=trial_end)

    sub = _sub(org)
    assert sub.status == SubscriptionStatus.TRIALING.value
    assert sub.plan_version_id == _core.id and sub.scheduled_plan_version_id == _business.id
    state = _state(org)
    assert state["effective_plan"]["code"] == "CORE" and state["scheduled_plan"]["code"] == "BUSINESS"
    assert state["next_charge_date"] == sub.current_period_end
    assert state["signup_path"] == "trial"                      # recorded once, at start-trial

    # Stripe reporting the (trialing) subscription maps its price to the
    # SCHEDULED plan, never to what the org has now.
    fresh = _stripe_sub("sub_TRIAL_CARD", trial_end, status="trialing", price_id="price_FAKE_PROFESSIONAL")
    with patch.object(stripe.Subscription, "retrieve", return_value=fresh):
        r = _post_webhook(client, "customer.subscription.updated", {"id": "sub_TRIAL_CARD"}, "evt_trial_upd_1")
    assert r.status_code == 200, r.text
    sub = _sub(org)
    assert sub.plan_version_id == _core.id and sub.scheduled_plan_version_id == _pro.id

    # The $0 trial-start invoice changes nothing; the first real charge
    # promotes the scheduled plan.
    with patch.object(stripe.Subscription, "retrieve", return_value=fresh), \
         patch.object(stripe.Invoice, "retrieve", side_effect=stripe.error.StripeError("offline")):
        _post_webhook(client, "invoice.paid", {"id": "in_zero", "subscription": "sub_TRIAL_CARD", "amount_paid": 0},
                      "evt_paid_zero")
        assert _sub(org).plan_version_id == _core.id
        r = _post_webhook(client, "invoice.paid", {"id": "in_first", "subscription": "sub_TRIAL_CARD",
                                                   "amount_paid": 5000}, "evt_paid_first")
    assert r.status_code == 200, r.text
    sub = _sub(org)
    assert sub.status == SubscriptionStatus.ACTIVE.value
    assert sub.plan_version_id == _pro.id and sub.scheduled_plan_version_id is None
    state = _state(org)
    assert state["effective_plan"]["code"] == "PROFESSIONAL" and state["scheduled_plan"] is None
    assert je.resolve_country_limit(_db, org.id) == 3


def test_stripe_backed_trial_is_never_expired_by_the_app():
    """D8 hotfix: Stripe ends a card-on-file trial. A late invoice.paid used
    to let the sweep make a paying org read-only and then close it."""
    org, admin = _org_and_admin()
    billing_router.start_trial(BillingStartTrialRequest(plan_code="professional"), _db, admin)
    _complete_checkout(org, _pro, "sub_LATE_WEBHOOK", commencement=_sub(org).current_period_end)
    sub = _sub(org)
    sub.current_period_end = datetime.utcnow() - timedelta(days=10)   # Stripe's trial end passed
    _db.commit()

    assert resolve_trial_stage(sub) == TRIAL_STAGE_ACTIVE
    result = run_trial_expiry_sweep(_db)
    assert org.id not in result["grace_started"] and org.id not in result["closed"]
    sub = _sub(org)
    assert sub.grace_period_ends_at is None
    assert _db.query(Organization).filter(Organization.id == org.id).one().is_active is True


# ── Organizations created before this change (D1) ────────────────────────────

def test_legacy_trial_keeps_professional_and_scheduled_plan_is_inferred():
    org, _ = _org_and_admin(workspace_type="EVALUATION")
    _db.add(BillingSubscription(organization_id=org.id, plan_version_id=_pro.id, status="TRIALING",
                                current_period_start=datetime.utcnow(),
                                current_period_end=datetime.utcnow() + timedelta(days=10)))
    _db.add(BillingCommercialAuditEvent(organization_id=org.id, event_type="TRIAL_SUBSCRIPTION_CREATED",
                                        payload={"plan_code": "PROFESSIONAL", "intended_plan_code": "BUSINESS"}))
    _db.commit()
    state = _state(org)
    assert state["effective_plan"]["code"] == "PROFESSIONAL"          # grandfathered until the trial ends
    assert je.resolve_country_limit(_db, org.id) == 3
    assert state["scheduled_plan"]["code"] == "BUSINESS" and state["scheduled_plan_inferred"] is True
    assert state["signup_path"] == "trial" and state["signup_path_inferred"] is True


def test_legacy_deferred_paid_trial_schedules_its_own_plan():
    org, _ = _org_and_admin(workspace_type="EVALUATION", billable=True)
    _db.add(BillingSubscription(organization_id=org.id, plan_version_id=_business.id, status="TRIALING",
                                stripe_subscription_id="sub_LEGACY_DEFERRED",
                                current_period_start=datetime.utcnow(),
                                current_period_end=datetime.utcnow() + timedelta(days=10)))
    _db.commit()
    state = _state(org)
    assert state["effective_plan"]["code"] == "BUSINESS"
    assert state["scheduled_plan"]["code"] == "BUSINESS" and state["scheduled_plan_inferred"] is True
    assert state["next_charge_date"] is not None


# ── Enterprise / none ────────────────────────────────────────────────────────

def test_enterprise_order_form_path():
    from app.modules.billing.enterprise_order_form import record_order_form

    org, _ = _org_and_admin()
    record_order_form(_db, organization_id=org.id, contract_reference="OF-T-1",
                      negotiated_scale_limits={MAX_JURISDICTIONS: 5}, negotiated_price_terms={"annual_usd": 1},
                      term_start=date.today(), term_end=None, signed_by_user_id=_super.id)
    state = _state(org)
    assert state["status"] == "ACTIVE" and state["signup_path"] == "enterprise_order_form"
    assert state["effective_plan"]["code"] == "ENTERPRISE"
    assert state["entitlements"][MAX_JURISDICTIONS] == 5
    assert state["scheduled_plan"] is None and state["trial_end"] is None and state["next_charge_date"] is None


def test_org_without_subscription_resolves_to_none():
    org, _ = _org_and_admin()
    state = _state(org)
    assert state["status"] == "NONE" and state["effective_plan"] is None and state["signup_path"] is None


def test_signup_path_is_recorded_only_once():
    org, _ = _org_and_admin()
    plan_resolver.record_signup_path(org, plan_resolver.SIGNUP_PATH_TRIAL, "PROFESSIONAL")
    plan_resolver.record_signup_path(org, plan_resolver.SIGNUP_PATH_PAID_IMMEDIATELY, "BUSINESS")
    assert org.signup_path == "trial" and org.signup_plan_code == "PROFESSIONAL"
