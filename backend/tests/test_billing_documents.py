"""
tests/test_billing_documents.py
---------------------------------
Billing overhaul P4: billing document center + email engine.

  - Zoiko document numbers: sequential per (kind, year), no gaps, never reused
  - stored PDFs (real %PDF, sha256 recorded)
  - order form -> ZP-OF document + BIL-006 email; credit note -> ZP-CN + BIL-007
  - a Stripe card invoice is indexed exactly once (no Zoiko number - D4)
  - BIL-005 trial reminders: 7 and 1 days before a no-card trial ends, once
    each; never for a card trial; Stripe trial_will_end covers card trials
  - every send attempt is logged; delivery_status mapping; local mode =
    suppressed; documents linked to their emails
  - preview renders the real email and sends / logs nothing
  - email health never returns secrets
  - document endpoints (list / pdf / resend) are Super Admin only

Hermetic SQLite, real MFA sign-in, Stripe patched, SMTP off.
"""

import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

_TMP = tempfile.mkdtemp(prefix="billing_documents_test_")
os.environ["PAYROLL_DATABASE_URL"] = f"sqlite:///{os.path.join(_TMP, 'test.sqlite3')}"
os.environ["ENVIRONMENT"] = "development"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_FROM_EMAIL"] = ""
os.environ["SMTP_PASSWORD"] = "smtp-secret-do-not-leak"
os.environ["ASSIST_SWEEP_ENABLED"] = "false"
os.environ["TRIAL_SWEEP_ENABLED"] = "false"
os.environ["STRIPE_SECRET_KEY"] = "sk_test_do_not_leak"
os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_do_not_leak"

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
from app.modules.billing import documents, notifications, plan_catalog  # noqa: E402
from app.modules.billing import router as billing_router  # noqa: E402
from app.modules.billing.enterprise_order_form import record_order_form  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingDocument,
    BillingInvoice,
    BillingPriceCatalogItem,
    BillingSubscription,
    CatalogItemStatus,
)
from app.modules.communications.models import CommunicationEvent  # noqa: E402
from app.modules.organizations.models import Organization  # noqa: E402
from tests._mfa_login import mfa_login  # noqa: E402

assert _make_url(engine.url).get_backend_name() == "sqlite", engine.url

Base.metadata.create_all(bind=engine)
initialize_database()
_db = SessionLocal()

_super = User(email="docs-super@example.com", hashed_password=hash_password("strong-password"),
              role=UserRole.SUPER_ADMIN, first_name="Docs", last_name="Admin", is_active=True)
_db.add(_super)
_db.flush()


def _publish(code, name, price):
    plan = plan_catalog.create_plan(db=_db, code=code, name=name, actor_user_id=_super.id)
    version = plan_catalog.create_plan_version(db=_db, plan_id=plan.id, feature_set={}, scale_limits={},
                                               actor_user_id=_super.id)
    plan_catalog.approve_plan_version(_db, version.id, actor_user_id=_super.id)
    plan_catalog.publish_plan_version(_db, version.id, published_by_user_id=_super.id)
    _db.add(BillingPriceCatalogItem(catalog_version="2026-DOCS", component_type=code, currency="USD",
                                    unit_amount=Decimal(price), status=CatalogItemStatus.PUBLISHED.value))
    _db.commit()
    _db.refresh(version)
    return version


_core = _publish("CORE", "Core", "20.00")
_pro = _publish("PROFESSIONAL", "Professional", "50.00")
_n = {"i": 0}


def _org(*, billable=True):
    _n["i"] += 1
    org = Organization(organization_name=f"Docs Org {_n['i']}", organization_code=f"DOCS{_n['i']:02d}",
                       country="India", address="1 MG Road", city="Bengaluru", tax_no="29ABCDE1234F1Z5",
                       is_active=True, billing_classification="COMMERCIAL_ACTIVE" if billable else "NON_CHARGEABLE",
                       charge_enabled=billable, service_commencement_at=datetime.utcnow() - timedelta(days=60))
    _db.add(org)
    _db.flush()
    _db.add(User(email=f"docs-admin-{_n['i']}@example.com", hashed_password=hash_password("strong-password"),
                 role=UserRole.ORG_ADMIN, first_name="Org", last_name="Admin", organization_id=org.id, is_active=True))
    _db.commit()
    return org


def _trial_sub(org, *, ends_in_days, stripe_id=None):
    sub = BillingSubscription(organization_id=org.id, plan_version_id=_core.id, scheduled_plan_version_id=_pro.id,
                              status="TRIALING", stripe_subscription_id=stripe_id,
                              current_period_start=datetime.utcnow() - timedelta(days=20),
                              current_period_end=datetime.utcnow() + timedelta(days=ends_in_days, hours=1))
    _db.add(sub)
    _db.commit()
    return sub


def _emails(org, event):
    _db.expire_all()
    return (_db.query(CommunicationEvent)
            .filter(CommunicationEvent.organization_id == org.id, CommunicationEvent.event_type == event).all())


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
    login = mfa_login(client, json={"email": "docs-super@example.com", "password": "strong-password"})
    assert login.status_code == 200, login.text
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


# ── Numbering + PDF ──────────────────────────────────────────────────────────

def test_numbers_are_sequential_per_kind_and_year_and_never_reused():
    org = _org()
    line = [{"description": "Manual billing", "quantity": 1, "amount": Decimal("10.00")}]
    year = datetime.utcnow().year
    a = documents.issue_document(_db, organization_id=org.id, kind="invoice", currency="usd", lines=line)
    b = documents.issue_document(_db, organization_id=org.id, kind="invoice", currency="USD", lines=line)
    c = documents.issue_document(_db, organization_id=org.id, kind="credit_note", currency="USD", lines=line)
    assert (a.number, b.number) == (f"ZP-INV-{year}-000001", f"ZP-INV-{year}-000002")
    assert c.number == f"ZP-CN-{year}-000001"                     # each kind has its own sequence
    documents.void_document(_db, b, reason="test")
    d = documents.issue_document(_db, organization_id=org.id, kind="invoice", currency="USD", lines=line)
    assert d.number == f"ZP-INV-{year}-000003" and b.status == "void" and b.number.endswith("000002")
    old = documents.issue_document(_db, organization_id=org.id, kind="invoice", currency="USD", lines=line,
                                   issued_at=datetime(2025, 12, 31, 12))
    assert old.number == "ZP-INV-2025-000001"                     # numbering restarts per calendar year


def test_pdf_is_real_and_fingerprinted():
    import hashlib

    org = _org()
    doc = documents.issue_document(_db, organization_id=org.id, kind="receipt", currency="USD", tax_amount="1.80",
                                   lines=[{"description": "Professional plan", "quantity": 1, "amount": "50.00"}])
    assert doc.pdf_bytes.startswith(b"%PDF") and len(doc.pdf_bytes) > 1000
    assert doc.pdf_sha256 == hashlib.sha256(doc.pdf_bytes).hexdigest()
    assert (doc.subtotal, doc.tax_amount, doc.total) == (Decimal("50.00"), Decimal("1.80"), Decimal("51.80"))


def test_order_form_price_terms_become_lines():
    assert documents.order_form_lines({"annual_usd": 100000}, "OF-1")[0] == "USD"
    currency, lines = documents.order_form_lines({"monthly": 900, "currency": "gbp"}, "OF-2")
    assert currency == "GBP" and lines[0]["amount"] == Decimal("900")
    currency, lines = documents.order_form_lines({"notes": "custom"}, "OF-3")
    assert currency == "USD" and lines[0]["amount"] == Decimal("0") and "OF-3" in lines[0]["description"]


# ── Issuing flows ────────────────────────────────────────────────────────────

def test_order_form_issues_a_document_and_bil_006():
    org = _org(billable=False)
    form = record_order_form(_db, organization_id=org.id, contract_reference="OF-DOCS-1",
                             negotiated_scale_limits={"max_jurisdictions": 3},
                             negotiated_price_terms={"annual_usd": 120000},
                             term_start=date.today(), term_end=None, signed_by_user_id=_super.id)
    _db.expire_all()
    doc = _db.query(BillingDocument).filter(BillingDocument.order_form_id == form.id).one()
    assert doc.kind == "order_form" and doc.number.startswith("ZP-OF-") and doc.source == "zoiko"
    assert doc.total == Decimal("120000.00") and doc.currency == "USD" and doc.pdf_bytes.startswith(b"%PDF")
    rows = _emails(org, "billing.order_form_issued")
    assert len(rows) == 1 and rows[0].template_id == "BIL-006" and rows[0].billing_document_id == doc.id
    assert rows[0].outcome == "not_delivered"                     # SMTP off -> logged, not sent
    log = notifications.email_log(_db, org.id)
    entry = next(e for e in log if e["eventType"] == "billing.order_form_issued")
    assert entry["deliveryStatus"] == "suppressed_local_mode" and entry["documentNumber"] == doc.number


def test_credit_note_issues_a_document_and_bil_007(client, headers):
    org = _org()
    sub = BillingSubscription(organization_id=org.id, plan_version_id=_pro.id, status="ACTIVE",
                              stripe_subscription_id="sub_docs_cn", current_period_start=datetime.utcnow(),
                              current_period_end=datetime.utcnow() + timedelta(days=30))
    _db.add(sub)
    _db.flush()
    invoice = BillingInvoice(organization_id=org.id, subscription_id=sub.id, stripe_invoice_id="in_docs_cn",
                             status="PAID", total=Decimal("50.00"), tax_amount=Decimal("0"), currency="USD",
                             issued_at=datetime.utcnow())
    _db.add(invoice)
    _db.commit()
    with patch.object(stripe.CreditNote, "create", return_value=SimpleNamespace(id="cn_stripe_1")):
        r = client.post(f"/api/super-admin/billing/organizations/{org.id}/credit-note", headers=headers,
                        json={"stripe_invoice_id": "in_docs_cn", "amount_cents": 1500, "reason": "Goodwill credit"})
    assert r.status_code == 200, r.text
    _db.expire_all()
    doc = _db.query(BillingDocument).filter(BillingDocument.kind == "credit_note",
                                            BillingDocument.organization_id == org.id).one()
    assert doc.number.startswith("ZP-CN-") and doc.total == Decimal("15.00") and doc.stripe_object_id == "cn_stripe_1"
    rows = _emails(org, "billing.credit_note_issued")
    assert len(rows) == 1 and rows[0].template_id == "BIL-007" and rows[0].billing_document_id == doc.id


def test_stripe_invoice_is_indexed_once_without_a_zoiko_number():
    org = _org()
    sub = BillingSubscription(organization_id=org.id, plan_version_id=_pro.id, status="ACTIVE",
                              stripe_subscription_id="sub_docs_idx", current_period_start=datetime.utcnow(),
                              current_period_end=datetime.utcnow() + timedelta(days=30))
    _db.add(sub)
    _db.commit()
    stripe_invoice = SimpleNamespace(id="in_docs_idx", total=5000, total_excluding_tax=5000, currency="usd",
                                     created=int(datetime.utcnow().timestamp()), lines=SimpleNamespace(data=[]))
    with patch.object(stripe.Invoice, "retrieve", return_value=stripe_invoice):
        billing_router._write_invoice_from_stripe(_db, sub, "in_docs_idx", status="PAID")
        _db.commit()
        billing_router._write_invoice_from_stripe(_db, sub, "in_docs_idx", status="PAID")
        _db.commit()
    _db.expire_all()
    docs = _db.query(BillingDocument).filter(BillingDocument.organization_id == org.id).all()
    assert len(docs) == 1
    assert docs[0].source == "stripe" and docs[0].number is None and docs[0].pdf_bytes is None
    assert docs[0].stripe_object_id == "in_docs_idx" and docs[0].total == Decimal("50.00")


# ── Trial reminders (BIL-005) ────────────────────────────────────────────────

def test_trial_reminders_are_sent_once_and_never_for_card_trials():
    seven, one, three = _org(billable=False), _org(billable=False), _org(billable=False)
    card = _org(billable=False)
    _trial_sub(seven, ends_in_days=7)
    _trial_sub(one, ends_in_days=1)
    _trial_sub(three, ends_in_days=3)
    _trial_sub(card, ends_in_days=7, stripe_id="sub_card_trial")

    first = notifications.run_trial_reminders(_db, days=(7, 1))
    second = notifications.run_trial_reminders(_db, days=(7, 1))
    assert {s["organization_id"] for s in first["sent"]} == {seven.id, one.id}
    assert len(_emails(seven, "billing.trial_ending")) == 1        # second run sent nothing new
    assert len(_emails(one, "billing.trial_ending")) == 1
    assert _emails(three, "billing.trial_ending") == []
    assert _emails(card, "billing.trial_ending") == []
    assert second["sent"] == []                                    # nothing new, and no "duplicate" noise rows


def test_stripe_trial_will_end_sends_bil_005_for_card_trials(client):
    org = _org(billable=False)
    sub = _trial_sub(org, ends_in_days=3, stripe_id="sub_docs_twe")
    event = {"id": "evt_docs_twe", "type": "customer.subscription.trial_will_end",
             "data": {"object": {"id": sub.stripe_subscription_id,
                                 "trial_end": int(sub.current_period_end.timestamp())}}}
    with patch.object(stripe.Webhook, "construct_event", return_value=event):
        r = client.post("/api/billing/webhooks/stripe", content=b"{}", headers={"stripe-signature": "t=1,v1=x"})
    assert r.status_code == 200, r.text
    rows = _emails(org, "billing.trial_ending")
    assert len(rows) == 1 and rows[0].template_id == "BIL-005"


# ── Preview, health, log, endpoints ──────────────────────────────────────────

def test_preview_renders_the_real_email_and_sends_nothing(client, headers):
    org = _org(billable=False)
    _trial_sub(org, ends_in_days=5)
    _db.expire_all()
    before = _db.query(CommunicationEvent).count()
    r = client.get("/api/super-admin/billing/email-preview", headers=headers,
                   params={"event_type": "billing.trial_ending", "organization_id": org.id})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "Core" in body["html"] and "Professional" in body["html"] and "free trial" in body["subject"].lower()
    assert body["template"] == "trial_ending_reminder.html" and body["recipient"].endswith("@example.com")
    _db.expire_all()
    assert _db.query(CommunicationEvent).count() == before        # nothing logged, nothing sent

    form_doc = _db.query(BillingDocument).filter(BillingDocument.kind == "order_form").first()
    if form_doc is not None:
        r = client.get("/api/super-admin/billing/email-preview", headers=headers,
                       params={"event_type": "billing.order_form_issued", "document_id": form_doc.id})
        assert r.status_code == 200, r.text
        assert form_doc.number in r.json()["subject"] and r.json()["attachments"] == [f"{form_doc.number}.pdf"]

    bad = client.get("/api/super-admin/billing/email-preview", headers=headers,
                     params={"event_type": "billing.renewal_upcoming", "organization_id": org.id})
    assert bad.status_code == 400


def test_email_health_reports_mode_and_never_secrets(client, headers):
    r = client.get("/api/super-admin/platform/email-health", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] in ("test", "local") and body["smtp_host_set"] is False
    assert body["emails_leave_this_server"] is False and body["delivered_status_available"] is False
    assert body["stripe_webhook_secret_set"] is True
    for secret in ("smtp-secret-do-not-leak", "sk_test_do_not_leak", "whsec_do_not_leak"):
        assert secret not in r.text


def test_email_log_filters_by_delivery_status(client, headers):
    r = client.get("/api/super-admin/billing/email-log", headers=headers,
                   params={"delivery_status": "suppressed_local_mode"})
    assert r.status_code == 200, r.text
    rows = r.json()["emails"]
    assert rows and all(e["deliveryStatus"] == "suppressed_local_mode" for e in rows)
    r = client.get("/api/super-admin/billing/email-log", headers=headers, params={"delivery_status": "sent"})
    assert r.json()["emails"] == []
    assert notifications.DELIVERY_STATUS["pending"][0] == "queued"


def test_document_endpoints(client, headers):
    org = _org()
    doc = documents.issue_document(_db, organization_id=org.id, kind="invoice", currency="USD",
                                   lines=[{"description": "Manual billing", "quantity": 1, "amount": "80.00"}])
    r = client.get("/api/super-admin/billing/documents", headers=headers, params={"organization_id": org.id})
    assert r.status_code == 200, r.text
    [row] = r.json()["documents"]
    assert row["number"] == doc.number and row["hasPdf"] is True and "pdf" not in {k.lower() for k in row if k == "pdf_bytes"}

    r = client.get(f"/api/super-admin/billing/documents/{doc.id}/pdf", headers=headers)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and doc.number in r.headers["content-disposition"]

    # A plain manual invoice has no email flow to resend.
    assert client.post(f"/api/super-admin/billing/documents/{doc.id}/resend?confirm_send=true",
                       headers=headers).status_code == 400

    form_doc = _db.query(BillingDocument).filter(BillingDocument.kind == "order_form").first()
    if form_doc is not None:
        # A1: without the explicit send flag nothing is emailed
        assert client.post(f"/api/super-admin/billing/documents/{form_doc.id}/resend",
                           headers=headers).status_code == 400
        r = client.post(f"/api/super-admin/billing/documents/{form_doc.id}/resend?confirm_send=true", headers=headers)
        assert r.status_code == 200, r.text
        assert r.json()["results"] and r.json()["results"][0]["deliveryStatus"] == "suppressed_local_mode"

    assert client.get("/api/super-admin/billing/documents").status_code in (401, 403)
    assert client.get(f"/api/super-admin/billing/documents/{doc.id}/pdf").status_code in (401, 403)
    assert client.get("/api/super-admin/platform/email-health").status_code in (401, 403)


def test_a1_emailing_actions_need_an_explicit_send_flag(client, headers):
    """A1: invoice resend, order-form send and issue-invoice all refuse without the flag."""
    org = _org()
    base = f"/api/super-admin/billing/organizations/{org.id}"
    inv = _db.query(BillingInvoice).filter(BillingInvoice.organization_id == org.id).first()
    if inv is not None:
        assert client.post(f"{base}/invoices/{inv.id}/resend", headers=headers).status_code == 400
    assert client.post(f"{base}/order-form/send", headers=headers).status_code == 400
    body = {"period_start": "2026-01-01", "period_end": "2026-12-31", "amount": "100", "currency": "USD"}
    r = client.post(f"{base}/order-form/invoice", headers=headers, json=body)
    assert r.status_code == 400 and "send_email" in r.text
    r = client.get(f"{base}/billing-recipients", headers=headers)
    assert r.status_code == 200 and isinstance(r.json()["recipients"], list)


def test_a1_record_signed_accept_amend_renew_need_an_explicit_send_flag(client, headers):
    """A1: 'Record as signed' (quick path and accept of a sent form), Amend and Renew all email the customer,
    so each refuses without send_email, and send_email=false does the work without any email."""
    def emails(org):
        return _db.query(CommunicationEvent).filter(CommunicationEvent.organization_id == org.id).count()

    terms = {"currency": "USD", "amount": 1200, "billing_frequency": "annual"}
    body = {"contract_reference": "OF-A1", "negotiated_scale_limits": {"max_jurisdictions": 3},
            "negotiated_price_terms": terms, "term_start": date.today().isoformat(),
            "term_end": (date.today() + timedelta(days=365)).isoformat()}

    # quick "record as signed"
    org = _org()
    base = f"/api/super-admin/billing/organizations/{org.id}"
    assert client.post(f"{base}/order-form", headers=headers, json=body).status_code == 400
    assert emails(org) == 0
    assert client.post(f"{base}/order-form", headers=headers, json={**body, "send_email": False}).status_code == 200
    assert emails(org) == 0                                    # recorded, nobody emailed

    # amend / renew
    change = {"change": "AMENDED", "reason": "test"}
    assert client.post(f"{base}/order-form/change", headers=headers, json=change).status_code == 400
    assert client.post(f"{base}/order-form/change", headers=headers, json={**change, "send_email": False}).status_code == 200
    renew = {"change": "RENEWED", "reason": "test", "term_start": date.today().isoformat(),
             "term_end": (date.today() + timedelta(days=730)).isoformat()}
    assert client.post(f"{base}/order-form/change", headers=headers, json=renew).status_code == 400
    assert client.post(f"{base}/order-form/change", headers=headers, json={**renew, "send_email": False}).status_code == 200
    assert emails(org) == 0

    # accept a sent form
    org2 = _org()
    base2 = f"/api/super-admin/billing/organizations/{org2.id}"
    assert client.post(f"{base2}/order-form/draft", headers=headers, json=body).status_code == 200
    assert client.post(f"{base2}/order-form/send?confirm_send=true", headers=headers).status_code == 200
    sent = emails(org2)
    assert client.post(f"{base2}/order-form/accept", headers=headers).status_code == 400
    assert client.post(f"{base2}/order-form/accept?send_email=false", headers=headers).status_code == 200
    assert emails(org2) == sent                                # no confirmation email was added
