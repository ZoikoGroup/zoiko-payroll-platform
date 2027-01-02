"""
tests/test_revenue_report.py
------------------------------
Phase 2 of the billing overhaul: Super Admin > Revenue & Collections
(billing/revenue_report.py via GET /super-admin/commercial/revenue-collections).

  - "currency" means the BILLING currency (what the org is charged in), so an
    India org on a USD Stripe price is USD, never INR; amounts never mix
  - MRR = paying (ACTIVE) subscriptions only; trials are a separate pipeline
    figure (scheduled plan price) and are listed as $0 rows
  - pending-payment (INCOMPLETE) sign-ups are neither revenue nor trials
  - every paying subscription is listed with its billing route and invoice
    counts, so "paying but $0 collected" is explained (manual / no invoices)
  - country rows are returned even with no invoices
  - churn counts real cancellation events in the period
  - a PAST_DUE subscription without a dunning row is still past due
  - an invoice that failed and was later paid is PAID

Each test works in its own made-up country (jurisdiction filter), so the
module's shared database never makes one test depend on another.
"""

import os
import sys
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal

_TMP = tempfile.mkdtemp(prefix="revenue_report_test_")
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
from sqlalchemy.engine import make_url as _make_url  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine, initialize_database  # noqa: E402
from app.modules.auth.models import User, UserRole  # noqa: E402
from app.modules.billing import plan_catalog  # noqa: E402
from app.modules.billing import router as billing_router  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingAuthority,
    BillingCommercialAuditEvent,
    BillingInvoice,
    BillingPriceCatalogItem,
    BillingSubscription,
    CatalogItemStatus,
    SubscriptionStatus,
)
from app.modules.billing.schemas import BillingStartTrialRequest  # noqa: E402
from app.modules.organizations.models import Organization  # noqa: E402
from app.modules.super_admin.command_center_router import revenue_collections  # noqa: E402

assert _make_url(engine.url).get_backend_name() == "sqlite", engine.url

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="revenue-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Super", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()


def _publish(code, name, price):
    plan = plan_catalog.create_plan(db=_db, code=code, name=name, actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={}, scale_limits={},
                                               actor_user_id=_super.id)
    plan_catalog.approve_plan_version(_db, version.id, actor_user_id=_super.id)
    plan_catalog.publish_plan_version(_db, version.id, published_by_user_id=_super.id)
    _db.add(BillingPriceCatalogItem(catalog_version="2026-TEST", component_type=code, currency="USD",
                                    unit_amount=Decimal(price), status=CatalogItemStatus.PUBLISHED.value))
    _db.commit()
    _db.refresh(version)
    return version


_core = _publish("CORE", "Core", "20.00")
_pro = _publish("PROFESSIONAL", "Professional", "50.00")
_business = _publish("BUSINESS", "Business", "200.00")
_n = {"i": 0}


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


def _org(country, *, payroll_currency=None, billable=True):
    _n["i"] += 1
    org = Organization(organization_name=f"Rev Org {_n['i']}", organization_code=f"REV{_n['i']:03d}",
                       country=country, currency=payroll_currency, workspace_type="PRODUCTION", is_active=True,
                       billing_classification="COMMERCIAL_ACTIVE" if billable else "NON_CHARGEABLE",
                       charge_enabled=billable, service_commencement_at=datetime.utcnow() - timedelta(days=40))
    _db.add(org)
    _db.commit()
    return org


def _sub(org, version, status="ACTIVE", *, stripe_id=None, period_end_days=20):
    sub = BillingSubscription(organization_id=org.id, plan_version_id=version.id,
                              billing_authority=BillingAuthority.STANDALONE.value, status=status,
                              stripe_subscription_id=stripe_id,
                              current_period_start=datetime.utcnow() - timedelta(days=10),
                              current_period_end=datetime.utcnow() + timedelta(days=period_end_days))
    _db.add(sub)
    _db.commit()
    return sub


def _invoice(org, sub, status, total, *, days_ago=1, stripe_id=None):
    inv = BillingInvoice(organization_id=org.id, subscription_id=sub.id, status=status, total=Decimal(total),
                         tax_amount=Decimal("0"), currency="USD", stripe_invoice_id=stripe_id,
                         issued_at=datetime.utcnow() - timedelta(days=days_ago))
    _db.add(inv)
    _db.commit()
    return inv


def _report(**kw):
    """The report over the last 60 days up to today. (It used the calendar quarter, which starts on 1 Jan / 1 Apr / 1 Jul / 1 Oct, so on
    a quarter's first day the test invoices dated yesterday fell outside it and these tests failed: seen on 2027-01-01.)"""
    _db.expire_all()
    today = datetime.utcnow().date()
    return revenue_collections(db=_db, _admin=_super, period="custom", start_date=today - timedelta(days=60), end_date=today, **kw)


def test_india_org_on_a_usd_price_is_usd_never_inr():
    """The reported bug: MRR "$200" next to Country = India (INR)."""
    org = _org("Testland India", payroll_currency="INR")
    _sub(org, _business, stripe_id="sub_IN_USD")

    usd = _report(jurisdiction="Testland India")
    assert usd["mrr_by_currency"] == [{"currency": "USD", "total": "200.00", "subscriptions": 1, "invoices": 0}]
    [row] = usd["paying_subscriptions"]
    assert row["billing_currency"] == "USD" and row["billing_route"] == "stripe"
    assert [(r["jurisdiction"], r["currency"]) for r in usd["revenue_by_jurisdiction"]] == [("Testland India", "USD")]

    inr = _report(jurisdiction="Testland India", currency="INR")
    assert inr["mrr_by_currency"] == [] and inr["paying_subscriptions"] == []
    assert "USD" in inr["filter_options"]["currencies"]


def test_trials_are_listed_as_zero_revenue_rows_and_counted_as_pipeline_not_mrr():
    org = _org("Testland Trial", billable=False)
    admin = User(email="rev-trial-admin@example.com", hashed_password=hash_password("strong-password"),
                 role=UserRole.ORG_ADMIN, first_name="T", last_name="A", organization_id=org.id, is_active=True)
    _db.add(admin)
    _db.commit()
    billing_router.start_trial(BillingStartTrialRequest(plan_code="business"), _db, admin)

    r = _report(jurisdiction="Testland Trial")
    assert r["mrr_by_currency"] == [] and r["active_subscriptions"] == 0
    assert r["trialing_subscriptions"] == 1
    assert r["trial_pipeline"]["by_currency"] == [{"currency": "USD", "total": "200.00", "trials": 1}]
    assert r["trial_pipeline"]["with_card"] == 0
    [row] = r["trials"]
    assert row["status"] == "TRIALING" and row["revenue"] == "0"
    assert row["effective_plan_code"] == "CORE" and row["scheduled_plan_code"] == "BUSINESS"
    assert row["scheduled_price"] == "200.00" and row["currency"] == "USD"
    assert row["trial_end"] is not None and row["organization_code"] == org.organization_code
    # The country row exists although nothing was invoiced.
    [country] = r["revenue_by_jurisdiction"]
    assert country["in_trial"] == 1 and country["billed"] == "0" and country["organizations"] == 1
    # Filtering by the scheduled plan still finds the trial.
    assert len(_report(jurisdiction="Testland Trial", plan="BUSINESS")["trials"]) == 1


def test_pending_payment_is_neither_revenue_nor_a_trial():
    org = _org("Testland Pending")
    sub = _sub(org, _core, status=SubscriptionStatus.INCOMPLETE.value, stripe_id="sub_PENDING")
    sub.scheduled_plan_version_id = _pro.id
    _db.commit()
    r = _report(jurisdiction="Testland Pending")
    assert r["mrr_by_currency"] == [] and r["trialing_subscriptions"] == 0
    assert r["pending_payment"] == {"count": 1, "by_currency": [{"currency": "USD", "total": "50.00"}]}
    [row] = r["trials"]
    assert row["status"] == "INCOMPLETE" and row["scheduled_plan_code"] == "PROFESSIONAL"
    assert row["in_pipeline"] is False


def test_paying_without_invoices_is_explained_by_its_billing_route():
    """The reported "3 paying, $0 collected, 0 invoices": a manually billed
    subscription (e.g. Super Admin trial conversion) has no Stripe invoices,
    and its renewal date is overdue once the period ends."""
    org = _org("Testland Manual")
    _sub(org, _pro, period_end_days=-40)
    r = _report(jurisdiction="Testland Manual")
    [row] = r["paying_subscriptions"]
    assert row["billing_route"] == "manual"
    assert row["invoices_total"] == 0 and row["invoices_in_period"] == 0 and row["collected_in_period"] == []
    assert row["renewal_overdue"] is True
    assert r["mrr_by_currency"][0]["total"] == "50.00"


def test_collected_and_outstanding_by_invoice_status():
    org = _org("Testland Invoices")
    sub = _sub(org, _pro, stripe_id="sub_INV")
    _invoice(org, sub, "PAID", "50.00")
    _invoice(org, sub, "PARTIALLY_REFUNDED", "50.00")
    _invoice(org, sub, "FAILED", "50.00")
    _invoice(org, sub, "REFUNDED", "50.00")
    _invoice(org, sub, "VOID", "50.00")
    r = _report(jurisdiction="Testland Invoices")
    assert r["invoice_totals_by_currency"] == [
        {"currency": "USD", "billed": "200.00", "paid": "100.00", "outstanding": "50.00", "overdue": "0",
         "tax_billed": "0", "tax_collected": "0", "refunded": "0"}
    ]
    [row] = r["paying_subscriptions"]
    assert row["invoices_in_period"] == 5 and row["collected_in_period"] == [{"currency": "USD", "total": "100.00"}]
    assert {"PARTIALLY_REFUNDED", "DISPUTED"} <= set(r["filter_options"]["invoice_statuses"])


def test_refunds_come_off_collected_and_are_shown_separately():
    org = _org("Testland Refunds")
    sub = _sub(org, _pro, stripe_id="sub_RFD")
    _invoice(org, sub, "PAID", "100.00")
    part = _invoice(org, sub, "PARTIALLY_REFUNDED", "100.00")
    part.amount_refunded = Decimal("30.00")
    full = _invoice(org, sub, "REFUNDED", "100.00")
    full.amount_refunded = Decimal("100.00")
    _db.commit()
    r = _report(jurisdiction="Testland Refunds")
    [t] = r["invoice_totals_by_currency"]
    assert t["paid"] == "170.00"                 # 100 + (100 - 30); the fully refunded invoice collected nothing
    assert t["refunded"] == "130.00"             # shown on its own line
    [row] = r["paying_subscriptions"]
    assert row["collected_in_period"] == [{"currency": "USD", "total": "170.00"}]


def test_h3_revenue_is_net_of_tax_and_tax_is_shown_separately():
    org = _org("Testland Taxed")
    sub = _sub(org, _pro, stripe_id="sub_TAX")
    for status in ("PAID", "OPEN"):
        inv = BillingInvoice(organization_id=org.id, subscription_id=sub.id, status=status, total=Decimal("118.00"),
                             subtotal=Decimal("100.00"), tax_amount=Decimal("18.00"), currency="USD",
                             issued_at=datetime.utcnow() - timedelta(days=1))
        _db.add(inv)
    _db.commit()
    r = _report(jurisdiction="Testland Taxed")
    [t] = r["invoice_totals_by_currency"]
    assert (t["billed"], t["paid"], t["outstanding"]) == ("200.00", "100.00", "100.00")        # net of the 18.00 tax each
    assert (t["tax_billed"], t["tax_collected"]) == ("36.00", "18.00")
    assert t["refunded"] == "0"
    [row] = r["paying_subscriptions"]
    assert row["collected_in_period"] == [{"currency": "USD", "total": "100.00"}]


def test_failed_invoice_later_paid_becomes_paid():
    org = _org("Testland Retry")
    sub = _sub(org, _pro, stripe_id="sub_RETRY")
    inv = _invoice(org, sub, "FAILED", "50.00", stripe_id="in_retry_1")
    billing_router._write_invoice_from_stripe(_db, sub, "in_retry_1", status="PAID")
    _db.commit()
    _db.refresh(inv)
    assert inv.status == "PAID"
    assert _report(jurisdiction="Testland Retry")["invoice_totals_by_currency"][0]["outstanding"] == "0"


def test_churn_counts_cancellation_events_in_the_period():
    org = _org("Testland Churn")
    _sub(org, _pro, status=SubscriptionStatus.CANCELLED.value, stripe_id="sub_CHURN")
    _db.add(BillingCommercialAuditEvent(organization_id=org.id, event_type="SUBSCRIPTION_CANCELLED", payload={}))
    stayer = _org("Testland Churn")
    _sub(stayer, _pro, stripe_id="sub_STAY")
    # Cancelled long ago: an unrelated later update must not count as churn now.
    old = _org("Testland Churn")
    _sub(old, _pro, status=SubscriptionStatus.CANCELLED.value)
    _db.add(BillingCommercialAuditEvent(organization_id=old.id, event_type="SUBSCRIPTION_CANCELLED", payload={},
                                        created_at=datetime.utcnow() - timedelta(days=400)))
    _db.commit()
    r = _report(jurisdiction="Testland Churn")
    assert r["cancelled_in_period"] == 1 and r["active_subscriptions"] == 1
    assert r["churn_pct"] == 50.0


def test_past_due_without_a_dunning_row_is_still_listed():
    org = _org("Testland PastDue")
    _sub(org, _pro, status=SubscriptionStatus.PAST_DUE.value, stripe_id="sub_PD")
    r = _report(jurisdiction="Testland PastDue")
    [row] = r["past_due"]
    assert row["organization_id"] == org.id and row["dunning_stage"] is None
    assert row["billing_currency"] == "USD" and row["organization_code"] == org.organization_code


def test_overdue_is_outstanding_and_past_its_due_date():
    from datetime import date
    org = _org("Testland Overdue")
    sub = _sub(org, _pro, stripe_id="sub_OD")
    late = _invoice(org, sub, "OPEN", "30.00")
    late.due_date = date.today() - timedelta(days=3)
    soon = _invoice(org, sub, "OPEN", "20.00")
    soon.due_date = date.today() + timedelta(days=3)
    paid = _invoice(org, sub, "PAID", "10.00")
    paid.due_date = date.today() - timedelta(days=9)
    _db.commit()
    r = _report(jurisdiction="Testland Overdue")
    [t] = r["invoice_totals_by_currency"]
    assert (t["outstanding"], t["overdue"], t["paid"]) == ("50.00", "30.00", "10.00")
    assert {i["due_date"] for i in r["invoices"]} >= {late.due_date.isoformat()}


def test_organization_filter_limits_every_number_to_one_org():
    a, b = _org("Testland OrgFilter"), _org("Testland OrgFilter")
    sa, sb = _sub(a, _pro, stripe_id="sub_OFA"), _sub(b, _pro, stripe_id="sub_OFB")
    _invoice(a, sa, "PAID", "40.00")
    _invoice(b, sb, "PAID", "70.00")
    both = _report(jurisdiction="Testland OrgFilter")
    only_a = _report(jurisdiction="Testland OrgFilter", organization_id=a.id)
    assert both["invoice_totals_by_currency"][0]["paid"] == "110.00"
    assert only_a["invoice_totals_by_currency"][0]["paid"] == "40.00"
    assert {r["organization_id"] for r in only_a["paying_subscriptions"]} == {a.id}
    assert {"id": a.id, "name": a.organization_name} in only_a["filter_options"]["organizations"]


def test_a3_test_orgs_are_excluded_from_kpis_unless_included():
    """A3: an org a Super Admin flagged is_test_org is out of MRR, counts and lists by default."""
    real = _org("Testland A3")
    _sub(real, _business, stripe_id="sub_A3_REAL")
    fake = _org("Testland A3")
    fake.is_test_org = True
    _db.commit()
    _sub(fake, _business, stripe_id="sub_A3_TEST")

    hidden = _report(jurisdiction="Testland A3")
    assert hidden["active_subscriptions"] == 1 and hidden["paying_subscription_count"] == 1
    assert hidden["mrr_by_currency"][0]["total"] == "200.00"
    assert {r["organization_id"] for r in hidden["paying_subscriptions"]} == {real.id}

    shown = _report(jurisdiction="Testland A3", include_test=True)
    assert shown["active_subscriptions"] == 2 and shown["paying_subscription_count"] == 2 and shown["mrr_by_currency"][0]["total"] == "400.00"
    flags = {r["organization_id"]: r["is_test_org"] for r in shown["paying_subscriptions"]}
    assert flags == {real.id: False, fake.id: True}


def test_a3_subscriptions_registry_hides_test_orgs_by_default():
    from app.modules.super_admin.command_center_router import list_all_subscriptions

    org = _org("Testland A3b")
    org.is_test_org = True
    _db.commit()
    kw = dict(status=None, workspace_type=None, billing_classification=None, charge_enabled=None, dunning_stage=None,
              country_limit=None, renewal=None, signup_path=None, search=org.organization_code, db=_db, _admin=_super)
    assert list_all_subscriptions(include_test=False, **kw)["total"] == 0
    rows = list_all_subscriptions(include_test=True, **kw)["subscriptions"]
    assert [r["organization_id"] for r in rows] == [org.id] and rows[0]["is_test_org"] is True


def test_b1_one_status_definition_for_both_pages():
    """B1: a $0 plan is "free plan", not paying; an ended trial is not "in trial"; both pages agree."""
    from app.modules.billing import status_definitions as sd
    from app.modules.super_admin.command_center_router import list_all_subscriptions

    free = _publish("FREEB1", "Free B1", "0.00")
    paying_org, free_org = _org("Testland B1"), _org("Testland B1")
    _sub(paying_org, _business, stripe_id="sub_B1_PAY")
    _sub(free_org, free, stripe_id="sub_B1_FREE")

    r = _report(jurisdiction="Testland B1")
    assert r["segment_counts"]["paying"] == 1 and r["segment_counts"]["free_plan"] == 1
    assert r["paying_subscription_count"] == 1                       # strictly paying
    assert r["active_subscriptions"] == 2                       # old meaning: paying + free plan
    assert r["mrr_by_currency"][0]["total"] == "200.00" and r["mrr_by_currency"][0]["subscriptions"] == 1
    assert {row["organization_id"]: row["segment"] for row in r["paying_subscriptions"]} == {
        paying_org.id: "paying", free_org.id: "free_plan"}

    kw = dict(status=None, workspace_type=None, billing_classification=None, charge_enabled=None, dunning_stage=None,
              country_limit=None, renewal=None, signup_path=None, include_test=False, db=_db, _admin=_super)
    segs = {}
    for org in (paying_org, free_org):
        [row] = list_all_subscriptions(search=org.organization_code, **kw)["subscriptions"]
        segs[org.id] = row["segment"]
    assert segs == {paying_org.id: "paying", free_org.id: "free_plan"}   # the Subscriptions page agrees


def test_b1_segment_rules():
    from app.modules.billing import status_definitions as sd

    assert sd.segment_for("ACTIVE", monthly_price="0") == sd.SEGMENT_FREE_PLAN
    assert sd.segment_for("ACTIVE", monthly_price=None) == sd.SEGMENT_FREE_PLAN
    assert sd.segment_for("ACTIVE", monthly_price="50") == sd.SEGMENT_PAYING
    assert sd.segment_for("ACTIVE", is_contract=True, monthly_price="0") == sd.SEGMENT_CONTRACT
    assert sd.segment_for("TRIALING") == sd.SEGMENT_IN_TRIAL
    assert sd.segment_for("GRACE") == sd.segment_for("TRIAL_CLOSED") == sd.SEGMENT_TRIAL_ENDED
    assert sd.segment_for("NONE") == sd.SEGMENT_NO_SUBSCRIPTION
    assert sd.resolved_status("TRIALING", "CLOSED") == "TRIAL_CLOSED"
    assert sd.plan_wording(segment=sd.SEGMENT_IN_TRIAL, effective_name="Core", chosen_name="Professional") == "Trial (Core) · chose Professional"
    assert sd.plan_wording(segment=sd.SEGMENT_TRIAL_ENDED, effective_name="Core", chosen_name=None) == "Trial (Core) · plan not chosen"


def test_b6_ended_trials_are_segmented_apart_from_running_ones():
    org = _org("Testland B6", billable=False)
    admin = User(email="rev-b6-admin@example.com", hashed_password=hash_password("strong-password"),
                 role=UserRole.ORG_ADMIN, first_name="T", last_name="A", organization_id=org.id, is_active=True)
    _db.add(admin)
    _db.commit()
    billing_router.start_trial(BillingStartTrialRequest(plan_code="business"), _db, admin)

    running = _report(jurisdiction="Testland B6")
    assert running["segment_counts"]["in_trial"] == 1 and running["segment_counts"]["trial_ended"] == 0
    assert running["trials"][0]["segment"] == "in_trial"
    assert running["trials"][0]["plan_wording"] == "Trial (Core) · chose Business"
    assert running["trial_pipeline"]["trials"] == 1

    sub = _db.query(BillingSubscription).filter(BillingSubscription.organization_id == org.id).first()
    sub.current_period_end = datetime.utcnow() - timedelta(days=2)          # the trial has ended: grace (read-only)
    sub.grace_period_ends_at = datetime.utcnow() + timedelta(days=5)
    _db.commit()
    ended = _report(jurisdiction="Testland B6")
    assert ended["segment_counts"]["in_trial"] == 0 and ended["segment_counts"]["trial_ended"] == 1
    assert ended["trial_pipeline"]["trials"] == 0 and ended["trial_pipeline"]["by_currency"] == []   # not in the pipeline
    assert ended["trials"][0]["segment"] == "trial_ended"


def test_b4_per_org_invoice_counts_and_collected_match_the_invoice_list():
    org = _org("Testland B4")
    sub = _sub(org, _business, stripe_id="sub_B4")
    _invoice(org, sub, "PAID", "200.00", days_ago=2, stripe_id="in_b4_1")
    _invoice(org, sub, "PAID", "200.00", days_ago=3, stripe_id="in_b4_2")
    _invoice(org, sub, "OPEN", "200.00", days_ago=1, stripe_id="in_b4_3")

    for kw in ({}, {"status": "PAID"}, {"currency": "USD"}):
        r = _report(jurisdiction="Testland B4", **kw)
        [row] = r["paying_subscriptions"]
        listed = [i for i in r["invoices"] if i["organization_id"] == org.id]
        assert row["invoices_in_period"] == len(listed), kw
        listed_paid = sum(Decimal(i["total"]) for i in listed if i["status"] in ("PAID", "PARTIALLY_REFUNDED"))
        collected = sum(Decimal(m["total"]) for m in row["collected_in_period"])
        assert collected == listed_paid, kw
    r = _report(jurisdiction="Testland B4")
    assert r["paying_subscriptions"][0]["invoices_in_period"] == 3 and r["paying_subscriptions"][0]["invoices_total"] == 3
    assert r["paying_subscriptions"][0]["collected_in_period"][0]["total"] == "400.00"


def test_b5_one_country_row_and_a_subline_for_orgs_without_billing_currency():
    from app.modules.super_admin.command_center_router import list_all_subscriptions

    paying = _org("Testland B5")
    _sub(paying, _business, stripe_id="sub_B5")
    nothing = _org("Testland B5")                 # no subscription, no invoice: no billing currency

    r = _report(jurisdiction="Testland B5")
    rows = [x for x in r["revenue_by_jurisdiction"] if x["jurisdiction"] == "Testland B5"]
    assert len(rows) == 1 and rows[0]["currency"] == "USD"          # not a second "no currency" row
    assert rows[0]["no_billing_currency_orgs"] == 1

    # One source of truth: Subscriptions & Billing shows the same currency (not the payroll currency).
    kw = dict(status=None, workspace_type=None, billing_classification=None, charge_enabled=None, dunning_stage=None,
              country_limit=None, renewal=None, signup_path=None, include_test=False, db=_db, _admin=_super)
    [row] = list_all_subscriptions(search=paying.organization_code, **kw)["subscriptions"]
    assert row["billing_currency"] == "USD"
    [row] = list_all_subscriptions(search=nothing.organization_code, **kw)["subscriptions"]
    assert row["billing_currency"] is None and row["payroll_currency"]


def test_card_column_reflects_the_real_card_not_just_a_stripe_subscription():
    """2026-12-21: a no-card trial is a neutral 'No card'; a paying org shows its real card, and red only when it has none or it expired."""
    from app.modules.billing import card_status

    trial = _org("Testland Card", billable=False)
    admin = User(email="rev-card-admin@example.com", hashed_password=hash_password("strong-password"),
                 role=UserRole.ORG_ADMIN, first_name="C", last_name="A", organization_id=trial.id, is_active=True)
    _db.add(admin)
    _db.commit()
    billing_router.start_trial(BillingStartTrialRequest(plan_code="business"), _db, admin)
    [row] = _report(jurisdiction="Testland Card")["trials"]
    assert row["card"]["label"] == "No card" and row["card"]["tone"] == "neutral" and row["has_payment_method"] is False

    paid = _org("Testland Card Paid")
    version = _publish("CARDPLAN", "Card Plan", "30.00")
    sub = _sub(paid, version, stripe_id="sub_CARD_PAID")
    _invoice(paid, sub, "PAID", "30.00", stripe_id="in_CARD_PAID")
    [prow] = _report(jurisdiction="Testland Card Paid")["paying_subscriptions"]
    assert prow["card"]["state"] == "unsynced" and prow["card"]["label"] == "Card on file"     # Stripe sub, card not read yet
    card_status.store(_db, paid.id, customer_id="cus_P", payment_method_id="pm_P", brand="visa", last4="4242",
                      exp_month=8, exp_year=2099, source="test")
    _db.commit()
    [prow] = _report(jurisdiction="Testland Card Paid")["paying_subscriptions"]
    assert prow["card"]["label"] == "Visa •••• 4242 · exp 08/99" and prow["card"]["tone"] == "ok"
    card_status.store(_db, paid.id, customer_id="cus_P", payment_method_id="pm_P", brand="visa", last4="4242",
                      exp_month=1, exp_year=2020, source="test")
    _db.commit()
    [prow] = _report(jurisdiction="Testland Card Paid")["paying_subscriptions"]
    assert prow["card"]["state"] == "expired" and prow["card"]["tone"] == "error"
    card_status.clear(_db, paid.id, source="test")
    _db.commit()
    [prow] = _report(jurisdiction="Testland Card Paid")["paying_subscriptions"]
    assert prow["card"]["label"] == "No card" and prow["card"]["tone"] == "error"
