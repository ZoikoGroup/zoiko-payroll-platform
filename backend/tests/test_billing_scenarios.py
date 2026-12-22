"""
tests/test_billing_scenarios.py
---------------------------------
Billing overhaul P5: the end-to-end scenarios, through the HTTP API with
Stripe patched (webhooks via a patched stripe.Webhook.construct_event, as
tests/test_checkout_flow.py does). After every step the plan resolver
(billing/plan_resolver.py) is asserted - the one place every page reads.

   1  trial -> paid                 6  failed payment and retry
   2  paid immediately              7  multi-currency revenue
   3  paid sign-up, payment fails   8  enterprise order form
   4  trial expiry and grace        9a upgrade mid-trial (scheduled only)
   5  renewal                       9b downgrade mid-cycle (+ country guard)

Hermetic SQLite, SMTP off: no real charge, no real email.
"""

import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

_TMP = tempfile.mkdtemp(prefix="billing_scenarios_test_")
os.environ["PAYROLL_DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'test.sqlite3')}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_FROM_EMAIL"] = ""
os.environ["ASSIST_SWEEP_ENABLED"] = "false"
os.environ["TRIAL_SWEEP_ENABLED"] = "false"
os.environ["STRIPE_SECRET_KEY"] = "sk_test_FAKE"
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_FAKE"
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
from app.modules.auth import service as auth_service  # noqa: E402
from app.modules.auth.models import User, UserRole  # noqa: E402
from app.modules.billing import plan_catalog, plan_resolver, revenue_report  # noqa: E402
from app.modules.billing.enterprise_order_form import record_order_form  # noqa: E402
from app.modules.billing.feature_keys import MAX_ENTITIES, MAX_JURISDICTIONS, PAYROLL_RUNS  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingDocument,
    BillingDunningState,
    BillingInvoice,
    BillingPriceCatalogItem,
    BillingSubscription,
    CatalogItemStatus,
    OrganizationJurisdiction,
)
from app.modules.billing.trial_lifecycle import run_trial_expiry_sweep  # noqa: E402
from app.modules.communications.models import CommunicationEvent  # noqa: E402
from app.modules.organizations.models import Organization  # noqa: E402

assert _make_url(engine.url).get_backend_name() == "sqlite", engine.url

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="scen-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="S", last_name="A", is_active=True)
_db.add(_super)
_db.flush()


def _publish(code, name, countries, price, currency="USD"):
    plan = plan_catalog.create_plan(db=_db, code=code, name=name, actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={}, scale_limits={},
                                               actor_user_id=_super.id)
    for key, value in ((PAYROLL_RUNS, None), (MAX_ENTITIES, 10), (MAX_JURISDICTIONS, countries)):
        plan_catalog.add_entitlement_flag(_db, version.id, key, value, actor_user_id=_super.id)
    plan_catalog.approve_plan_version(_db, version.id, actor_user_id=_super.id)
    plan_catalog.publish_plan_version(_db, version.id, published_by_user_id=_super.id)
    _db.refresh(version)
    version.stripe_price_id = f"price_SCEN_{code}"
    _db.add(BillingPriceCatalogItem(catalog_version="2026-SCEN", component_type=code, currency=currency,
                                    unit_amount=Decimal(price), status=CatalogItemStatus.PUBLISHED.value))
    _db.commit()
    _db.refresh(version)
    return version


_core = _publish("CORE", "Core", 1, "20.00")
_pro = _publish("PROFESSIONAL", "Professional", 3, "50.00")
_business = _publish("BUSINESS", "Business", 10, "200.00")
_india = _publish("INDIA_STARTER", "India Starter", 1, "1500.00", currency="INR")
_n = {"i": 0}


def _org_admin(*, billable=False):
    _n["i"] += 1
    org = Organization(organization_name=f"Scenario Org {_n['i']}", organization_code=f"SCEN{_n['i']:02d}",
                       country="DE", is_active=True,
                       billing_classification="COMMERCIAL_ACTIVE" if billable else "NON_CHARGEABLE",
                       charge_enabled=billable)
    _db.add(org)
    _db.flush()
    user = User(email=f"scen-admin-{_n['i']}@example.com", hashed_password=hash_password("strong-password"),
                role=UserRole.ORG_ADMIN, first_name="Org", last_name="Admin", organization_id=org.id, is_active=True)
    _db.add(user)
    _db.commit()
    token = auth_service.issue_access_token(user, mfa_at=int(time.time()))
    return org, {"Authorization": f"Bearer {token}"}


class _Obj(dict):
    """dict with attribute access, like a StripeObject."""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc

    def to_dict(self):
        return self


def _epoch(naive_utc):
    # Naive datetimes here are UTC; .timestamp() alone would read them as local time.
    return int(naive_utc.replace(tzinfo=timezone.utc).timestamp())


def _stripe_sub(sub_id, end, *, status="active", price="price_SCEN_PROFESSIONAL"):
    start = _epoch(datetime.utcnow() - timedelta(minutes=1))
    item = _Obj(id="si_1", current_period_start=start, current_period_end=_epoch(end), price=_Obj(id=price))
    return _Obj(id=sub_id, status=status, items=_Obj(data=[item]))


def _stripe_invoice(inv_id, cents, currency="usd"):
    return SimpleNamespace(id=inv_id, total=cents, total_excluding_tax=cents, currency=currency,
                           created=_epoch(datetime.utcnow()), lines=SimpleNamespace(data=[]))


def _state(org):
    _db.expire_all()
    return plan_resolver.resolve_commercial_state(_db, org.id)


def _sub(org):
    _db.expire_all()
    return _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).one()


def _emails(org, event):
    _db.expire_all()
    return _db.query(CommunicationEvent).filter(CommunicationEvent.organization_id == org.id,
                                                CommunicationEvent.event_type == event).count()


_evt = {"i": 0}


def _webhook(client, event_type, obj, *, stripe_sub=None, stripe_invoice=None):
    _evt["i"] += 1
    event = {"id": f"evt_scen_{_evt['i']}", "type": event_type, "data": {"object": obj}}
    patches = [patch.object(stripe.Webhook, "construct_event", return_value=event)]
    if stripe_sub is not None:
        patches.append(patch.object(stripe.Subscription, "retrieve", return_value=stripe_sub))
    if stripe_invoice is not None:
        patches.append(patch.object(stripe.Invoice, "retrieve", return_value=stripe_invoice))
    for p in patches:
        p.start()
    try:
        r = client.post("/api/billing/webhooks/stripe", content=b"{}", headers={"stripe-signature": "t=1,v1=x"})
    finally:
        for p in reversed(patches):
            p.stop()
    assert r.status_code == 200, r.text
    return r


def _checkout(client, headers, plan_code, **body):
    with patch.object(stripe.checkout.Session, "create", return_value=MagicMock(url="https://stripe.test/c")) as create:
        r = client.post("/api/billing/checkout", headers=headers, json={"plan_code": plan_code, **body})
    assert r.status_code == 200, r.text
    return create.call_args.kwargs if create.called else None, r.json()


def _complete(client, kwargs, sub_id, end, *, payment_status="paid", event="checkout.session.completed"):
    session = {"id": f"cs_{sub_id}", "subscription": sub_id, "payment_status": payment_status,
               "metadata": kwargs["metadata"]}
    _webhook(client, event, session, stripe_sub=_stripe_sub(sub_id, end))


def _invoice_paid(client, sub_id, inv_id, cents, end, *, price="price_SCEN_PROFESSIONAL"):
    _webhook(client, "invoice.paid", {"id": inv_id, "subscription": sub_id, "amount_paid": cents},
             stripe_sub=_stripe_sub(sub_id, end, price=price), stripe_invoice=_stripe_invoice(inv_id, cents))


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


# ── 1. Trial -> paid ─────────────────────────────────────────────────────────

def test_1_trial_then_paid(client):
    org, h = _org_admin()
    r = client.post("/api/billing/start-trial", headers=h, json={"plan_code": "professional"})
    assert r.status_code == 200, r.text
    s = _state(org)
    assert (s["status"], s["effective_plan"]["code"], s["scheduled_plan"]["code"]) == ("TRIALING", "CORE", "PROFESSIONAL")
    assert s["signup_path"] == "trial" and s["next_charge_date"] is None        # no card yet
    trial_end = s["trial_end"]

    kwargs, _ = _checkout(client, h, "PROFESSIONAL")
    assert kwargs["subscription_data"]["trial_end"] == _epoch(trial_end)
    _complete(client, kwargs, "sub_s1", trial_end, payment_status="no_payment_required")
    s = _state(org)
    assert (s["status"], s["effective_plan"]["code"], s["scheduled_plan"]["code"]) == ("TRIALING", "CORE", "PROFESSIONAL")
    assert s["has_payment_method"] and s["next_charge_date"] is not None

    _invoice_paid(client, "sub_s1", "in_s1_zero", 0, trial_end)              # Stripe's $0 trial invoice
    assert _state(org)["effective_plan"]["code"] == "CORE"
    _invoice_paid(client, "sub_s1", "in_s1_first", 5000, trial_end + timedelta(days=30))
    s = _state(org)
    assert (s["status"], s["effective_plan"]["code"], s["scheduled_plan"]) == ("ACTIVE", "PROFESSIONAL", None)
    assert s["signup_path"] == "trial"                                         # recorded once


# ── 2. Paid immediately ──────────────────────────────────────────────────────

def test_2_paid_immediately(client):
    org, h = _org_admin()
    later = (datetime.utcnow() + timedelta(days=30)).isoformat() + "Z"
    kwargs, _ = _checkout(client, h, "PROFESSIONAL", service_commencement_at=later)
    assert "subscription_data" not in kwargs                                   # never a Stripe trial
    end = datetime.utcnow() + timedelta(days=30)
    _complete(client, kwargs, "sub_s2", end)
    s = _state(org)
    assert (s["status"], s["effective_plan"]["code"], s["scheduled_plan"], s["is_trial"]) == ("ACTIVE", "PROFESSIONAL", None, False)
    assert s["signup_path"] == "paid_immediately"

    _invoice_paid(client, "sub_s2", "in_s2_1", 5000, end)
    _db.expire_all()
    assert _db.query(BillingInvoice).filter(BillingInvoice.organization_id == org.id, BillingInvoice.status == "PAID").count() == 1
    assert _db.query(BillingDocument).filter(BillingDocument.organization_id == org.id, BillingDocument.source == "stripe").count() == 1
    assert _emails(org, "billing.payment_succeeded") == 1 and _emails(org, "billing.invoice_issued") == 1


# ── 3. Paid sign-up, payment fails ───────────────────────────────────────────

def test_3_paid_signup_payment_failure(client):
    org, h = _org_admin()
    kwargs, _ = _checkout(client, h, "PROFESSIONAL")
    end = datetime.utcnow() + timedelta(days=30)
    _complete(client, kwargs, "sub_s3", end, payment_status="unpaid")
    s = _state(org)
    assert (s["status"], s["effective_plan"]["code"], s["scheduled_plan"]["code"], s["is_trial"]) == ("INCOMPLETE", "CORE", "PROFESSIONAL", False)

    _webhook(client, "checkout.session.async_payment_failed", {"id": "cs_sub_s3", "subscription": "sub_s3", "metadata": {}})
    assert _state(org)["status"] == "INCOMPLETE"                               # never turned into a trial

    _complete(client, kwargs, "sub_s3", end, event="checkout.session.async_payment_succeeded")
    s = _state(org)
    assert (s["status"], s["effective_plan"]["code"], s["scheduled_plan"]) == ("ACTIVE", "PROFESSIONAL", None)


# ── 4. Trial expiry and grace ────────────────────────────────────────────────

def test_4_trial_expiry_and_grace(client):
    org, h = _org_admin()
    assert client.post("/api/billing/start-trial", headers=h, json={"plan_code": "professional"}).status_code == 200
    card_org, card_h = _org_admin()
    assert client.post("/api/billing/start-trial", headers=card_h, json={"plan_code": "professional"}).status_code == 200
    kwargs, _ = _checkout(client, card_h, "PROFESSIONAL")
    _complete(client, kwargs, "sub_s4_card", _sub(card_org).current_period_end, payment_status="no_payment_required")

    for o in (org, card_org):
        sub = _sub(o)
        sub.current_period_end = datetime.utcnow() - timedelta(days=1)
        _db.commit()
    run_trial_expiry_sweep(_db)
    assert _state(org)["status"] == "GRACE" and _state(org)["effective_plan"]["code"] == "CORE"
    assert _state(card_org)["status"] == "TRIALING"                            # Stripe ends card trials

    sub = _sub(org)
    sub.grace_period_ends_at = datetime.utcnow() - timedelta(minutes=1)
    _db.commit()
    run_trial_expiry_sweep(_db)
    _db.expire_all()
    assert _state(org)["status"] == "TRIAL_CLOSED"
    assert _db.query(Organization).filter(Organization.id == org.id).one().is_active is False
    assert _db.query(Organization).filter(Organization.id == card_org.id).one().is_active is True


# ── 5. Renewal ───────────────────────────────────────────────────────────────

def test_5_renewal(client):
    org, h = _org_admin()
    kwargs, _ = _checkout(client, h, "PROFESSIONAL")
    end = datetime.utcnow() + timedelta(days=30)
    _complete(client, kwargs, "sub_s5", end)
    sub = _sub(org)
    sub.current_period_end = datetime.utcnow() - timedelta(days=2)           # renewal webhook not yet in
    _db.commit()
    assert revenue_report.build_revenue_report(_db)["paying_subscriptions"]  # sanity
    row = next(r for r in revenue_report.build_revenue_report(_db)["paying_subscriptions"] if r["organization_id"] == org.id)
    assert row["renewal_overdue"] is True

    renewed_end = datetime.utcnow() + timedelta(days=28)
    _invoice_paid(client, "sub_s5", "in_s5_renew", 5000, renewed_end)
    assert abs((_sub(org).current_period_end - renewed_end).total_seconds()) < 5
    row = next(r for r in revenue_report.build_revenue_report(_db)["paying_subscriptions"] if r["organization_id"] == org.id)
    assert row["renewal_overdue"] is False and row["invoices_total"] == 1
    assert _state(org)["next_charge_date"] == _sub(org).current_period_end


# ── 6. Failed payment and retry ──────────────────────────────────────────────

def test_6_failed_payment_and_retry(client):
    org, h = _org_admin()
    kwargs, _ = _checkout(client, h, "PROFESSIONAL")
    end = datetime.utcnow() + timedelta(days=30)
    _complete(client, kwargs, "sub_s6", end)

    _webhook(client, "invoice.payment_failed", {"id": "in_s6", "subscription": "sub_s6", "amount_due": 5000},
             stripe_invoice=_stripe_invoice("in_s6", 5000))
    assert _state(org)["status"] == "PAST_DUE"
    _db.expire_all()
    assert _db.query(BillingDunningState).filter(BillingDunningState.organization_id == org.id).count() == 1
    assert org.id in {r["organization_id"] for r in revenue_report.past_due_organizations(_db)}
    assert _emails(org, "billing.payment_failed") == 1
    assert _db.query(BillingInvoice).filter(BillingInvoice.stripe_invoice_id == "in_s6").one().status == "FAILED"

    _invoice_paid(client, "sub_s6", "in_s6", 5000, end)                       # the retry collects it
    _db.expire_all()
    assert _state(org)["status"] == "ACTIVE"
    assert _db.query(BillingInvoice).filter(BillingInvoice.stripe_invoice_id == "in_s6").one().status == "PAID"
    assert _db.query(BillingDunningState).filter(BillingDunningState.organization_id == org.id).one().stage == "RETRY"
    assert org.id not in {r["organization_id"] for r in revenue_report.past_due_organizations(_db)}


# ── 7. Multi-currency ────────────────────────────────────────────────────────

def test_7_multi_currency_never_sums(client):
    usd_org, _ = _org_admin(billable=True)
    inr_org, _ = _org_admin(billable=True)
    for org, version in ((usd_org, _pro), (inr_org, _india)):
        org.country = "Scenarioland"
        _db.add(BillingSubscription(organization_id=org.id, plan_version_id=version.id, status="ACTIVE",
                                    current_period_start=datetime.utcnow(),
                                    current_period_end=datetime.utcnow() + timedelta(days=30)))
    _db.commit()
    report = revenue_report.build_revenue_report(_db, jurisdiction="Scenarioland")
    by_currency = {r["currency"]: r["total"] for r in report["mrr_by_currency"]}
    assert by_currency == {"USD": "50.00", "INR": "1500.00"}
    assert report["mrr_this_month"] is None                                    # never a cross-currency sum
    inr_only = revenue_report.build_revenue_report(_db, jurisdiction="Scenarioland", currency="INR")
    assert [r["currency"] for r in inr_only["mrr_by_currency"]] == ["INR"]


# ── 8. Enterprise order form ─────────────────────────────────────────────────

def test_8_enterprise_order_form(client):
    org, _ = _org_admin()
    record_order_form(_db, organization_id=org.id, contract_reference="OF-SCEN-8",
                      negotiated_scale_limits={MAX_JURISDICTIONS: 5}, negotiated_price_terms={"annual_usd": 60000},
                      term_start=date.today(), term_end=None, signed_by_user_id=_super.id)
    s = _state(org)
    assert (s["status"], s["effective_plan"]["code"], s["signup_path"]) == ("ACTIVE", "ENTERPRISE", "enterprise_order_form")
    assert s["entitlements"][MAX_JURISDICTIONS] == 5 and s["scheduled_plan"] is None
    _db.expire_all()
    doc = _db.query(BillingDocument).filter(BillingDocument.organization_id == org.id, BillingDocument.kind == "order_form").one()
    assert doc.number.startswith("ZP-OF-") and doc.total == Decimal("60000.00")
    assert _emails(org, "billing.order_form_issued") == 1


# ── 9. Plan changes ──────────────────────────────────────────────────────────

def test_9a_upgrade_mid_trial_changes_only_the_scheduled_plan(client):
    org, h = _org_admin()
    assert client.post("/api/billing/start-trial", headers=h, json={"plan_code": "professional"}).status_code == 200
    kwargs, _ = _checkout(client, h, "PROFESSIONAL")
    trial_end = _sub(org).current_period_end
    _complete(client, kwargs, "sub_s9a", trial_end, payment_status="no_payment_required")

    stripe_sub = MagicMock()
    stripe_sub.to_dict.return_value = {"id": "sub_s9a", "items": {"data": [{"id": "si_s9a"}]}}
    with patch.object(stripe.Subscription, "retrieve", return_value=stripe_sub), \
         patch.object(stripe.Subscription, "modify") as modify:
        r = client.post("/api/billing/checkout", headers=h, json={"plan_code": "BUSINESS"})
    assert r.status_code == 200 and r.json()["plan_changed"] is True, r.text
    assert modify.call_args.kwargs["proration_behavior"] == "none"
    s = _state(org)
    assert (s["status"], s["effective_plan"]["code"], s["scheduled_plan"]["code"]) == ("TRIALING", "CORE", "BUSINESS")


def test_9b_downgrade_mid_cycle_and_country_guard(client):
    org, h = _org_admin()
    kwargs, _ = _checkout(client, h, "BUSINESS")
    _complete(client, kwargs, "sub_s9b", datetime.utcnow() + timedelta(days=30))
    assert _state(org)["effective_plan"]["code"] == "BUSINESS"

    # Four active countries: Professional (3) is refused until one is removed.
    for i, code in enumerate(("DE", "FR", "NL", "BE")):
        _db.add(OrganizationJurisdiction(organization_id=org.id, country_code=code, is_primary=i == 0, status="ACTIVE"))
    _db.commit()
    with patch.object(stripe.Subscription, "modify") as modify:
        r = client.post("/api/billing/checkout", headers=h, json={"plan_code": "PROFESSIONAL"})
    assert r.status_code == 409, r.text
    modify.assert_not_called()

    _db.query(OrganizationJurisdiction).filter(OrganizationJurisdiction.organization_id == org.id,
                                               OrganizationJurisdiction.country_code == "BE").delete()
    _db.commit()
    # A downgrade waits for the end of the period: a Stripe schedule, nothing changes now.
    stripe_sub = MagicMock()
    stripe_sub.to_dict.return_value = {"id": "sub_s9b", "items": {"data": [{"id": "si_s9b", "quantity": 1}]}}
    created = MagicMock()
    created.to_dict.return_value = {"id": "sched_s9b", "phases": [{"start_date": 1700000000, "end_date": 1800000000}]}
    with patch.object(stripe.Subscription, "retrieve", return_value=stripe_sub), \
         patch.object(stripe.Subscription, "modify") as modify, \
         patch.object(stripe.SubscriptionSchedule, "create", return_value=created) as create, \
         patch.object(stripe.SubscriptionSchedule, "modify") as sched_modify:
        r = client.post("/api/billing/checkout", headers=h, json={"plan_code": "PROFESSIONAL"})
    assert r.status_code == 200 and r.json()["scheduled"] is True and r.json()["plan_changed"] is False, r.text
    modify.assert_not_called()
    create.assert_called_once()
    assert len(sched_modify.call_args.kwargs["phases"]) == 2
    s = _state(org)
    assert (s["status"], s["effective_plan"]["code"]) == ("ACTIVE", "BUSINESS")
    _db.expire_all()
    assert _sub(org).scheduled_plan_version_id is not None            # the waiting downgrade
    assert client.get("/api/billing/my-subscription", headers=h).json()["commercial_state"]["plan_change"]["scheduled_change"]["plan_code"] == "PROFESSIONAL"


def test_a4_flags_cannot_change_on_published_retired_or_approved_versions():
    """A4: only a DRAFT takes flags; a published / retired / approved version is refused."""
    from app.core.exceptions import BadRequestException

    plan = plan_catalog.create_plan(db=_db, code="A4PLAN", name="A4 plan", actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={}, scale_limits={},
                                               actor_user_id=_super.id)
    plan_catalog.add_entitlement_flag(_db, version.id, "assist", 1, actor_user_id=_super.id)      # draft: fine
    plan_catalog.approve_plan_version(_db, version.id, actor_user_id=_super.id)
    with pytest.raises(BadRequestException):                                                        # approved
        plan_catalog.add_entitlement_flag(_db, version.id, "api_access", 1, actor_user_id=_super.id)
    plan_catalog.publish_plan_version(_db, version.id, published_by_user_id=_super.id)
    with pytest.raises(BadRequestException):                                                        # published
        plan_catalog.add_entitlement_flag(_db, version.id, "api_access", 1, actor_user_id=_super.id)
    plan_catalog.retire_plan_version(_db, version.id, actor_user_id=_super.id)
    with pytest.raises(BadRequestException):                                                        # retired
        plan_catalog.add_entitlement_flag(_db, version.id, "api_access", 1, actor_user_id=_super.id)


def test_c2_c3_legacy_schedule_key_is_the_same_entitlement_everywhere():
    """C2/C3: a plan seeded with max_payroll_schedules=2 reads as max_schedules=2 in the matrix, /billing/plans data
    and enforcement - one row, one value; adding the legacy spelling to a draft stores the canonical key."""
    from app.modules.billing import entitlement_matrix, entitlements, feature_keys
    from app.modules.billing.models import BillingEntitlementFlag

    plan = plan_catalog.create_plan(db=_db, code="C3PLAN", name="C3 plan", actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={}, scale_limits={},
                                               actor_user_id=_super.id)
    _db.add(BillingEntitlementFlag(plan_version_id=version.id, feature_key="max_payroll_schedules", limit_value=2))
    _db.commit()                                                          # as scripts/seed_core_plan.py wrote it
    assert plan_catalog.list_entitlement_flags(_db, version.id)[feature_keys.MAX_SCHEDULES] == 2
    assert "max_payroll_schedules" not in plan_catalog.list_entitlement_flags(_db, version.id)

    matrix = entitlement_matrix.build_entitlement_matrix(_db)
    assert "max_payroll_schedules" not in [k["key"] for k in matrix["keys"]]          # no duplicate "Max payroll schedules" row
    col = next(c for c in matrix["columns"] if c["plan_version_id"] == version.id)
    assert col["cells"][feature_keys.MAX_SCHEDULES] == {"state": "limit", "value": 2}

    assert feature_keys.key_spellings("max_schedules") == ("max_schedules", "max_payroll_schedules")
    flag = plan_catalog.add_entitlement_flag(_db, plan_catalog.create_plan_version(
        db=_db, plan_id=plan.id, feature_set={}, scale_limits={}, actor_user_id=_super.id).id,
        "max_payroll_schedules", 5, actor_user_id=_super.id)
    assert flag.feature_key == "max_schedules"
