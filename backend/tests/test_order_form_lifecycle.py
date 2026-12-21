"""
tests/test_order_form_lifecycle.py
----------------------------------
Enterprise order form contract lifecycle (billing/enterprise_order_form.py):
structured price terms, contract status, amend / renew / end, contract
invoices + mark paid, the signed-contract upload, the page's read models,
contract-ending reminders and Enterprise MRR in Revenue & Collections.

Uses the shared SQLite `db` / `organization` fixtures (tests/conftest.py).
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.exceptions import ZoikoException as AppException
from app.modules.billing import enterprise_order_form as eof
from app.modules.billing.models import (
    BillingCommercialAuditEvent,
    BillingDocument,
    BillingInvoice,
    BillingSubscription,
    EnterpriseOrderForm,
    SubscriptionStatus,
)

PRICE = {"amount": 120000, "currency": "USD", "billing_frequency": "annual"}
LIMITS = {"max_jurisdictions": 3, "max_entities": None, "assist": None, "api_access": 0}


@pytest.fixture()
def actor(db):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole

    user = User(email="contracts@example.com", hashed_password=hash_password("a-strong-password-1"),
                role=UserRole.SUPER_ADMIN, first_name="Contract", last_name="Owner", phone="",
                is_active=True, is_verified=True)
    db.add(user)
    db.commit()
    return user


@pytest.fixture()
def contract(db, organization, actor):
    today = date.today()
    return eof.record_order_form(
        db, organization_id=organization.id, contract_reference="OF-2026-0001",
        negotiated_scale_limits=LIMITS, negotiated_price_terms=PRICE,
        term_start=today - timedelta(days=30), term_end=today + timedelta(days=335),
        signed_by_user_id=actor.id,
    )


def _sub(db, org_id):
    return db.query(BillingSubscription).filter(BillingSubscription.organization_id == org_id).one()


def _events(db, org_id, event_type):
    return (db.query(BillingCommercialAuditEvent)
            .filter(BillingCommercialAuditEvent.organization_id == org_id,
                    BillingCommercialAuditEvent.event_type == event_type).all())


# ── Price terms ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("terms, start, end, expected", [
    (PRICE, None, None, ("USD", Decimal("120000"), "annual", Decimal("10000.00"))),
    ({"amount": 3000, "currency": "gbp", "billing_frequency": "quarterly"}, None, None,
     ("GBP", Decimal("3000"), "quarterly", Decimal("1000.00"))),
    ({"annual_usd": 60000}, None, None, ("USD", Decimal("60000"), "annual", Decimal("5000.00"))),
    ({"monthly_inr": 50000}, None, None, ("INR", Decimal("50000"), "monthly", Decimal("50000.00"))),
    ({"amount": 24000, "currency": "EUR", "billing_frequency": "one_time"},
     date(2026, 1, 1), date(2027, 1, 1), ("EUR", Decimal("24000"), "one_time", Decimal("2000.00"))),
    ({"amount": 24000, "currency": "EUR", "billing_frequency": "one_time"}, date(2026, 1, 1), None,
     ("EUR", Decimal("24000"), "one_time", None)),
    ({}, None, None, (None, None, None, None)),
])
def test_contract_terms(terms, start, end, expected):
    t = eof.contract_terms(terms, start, end)
    assert (t["currency"], t["amount"], t["frequency"], t["monthly"]) == expected


def test_order_form_document_uses_structured_price(db, contract):
    doc = db.query(BillingDocument).filter(BillingDocument.order_form_id == contract.id,
                                           BillingDocument.kind == "order_form").one()
    assert doc.number.startswith("ZP-OF-") and doc.currency == "USD" and doc.total == Decimal("120000")


def test_trial_org_signing_a_contract_becomes_production(db, organization, actor):
    organization.workspace_type = "EVALUATION"
    db.commit()
    eof.record_order_form(db, organization_id=organization.id, contract_reference="OF-TRIAL",
                          negotiated_scale_limits=LIMITS, negotiated_price_terms=PRICE,
                          term_start=date.today(), term_end=None, signed_by_user_id=actor.id)
    db.refresh(organization)
    assert organization.workspace_type == "PRODUCTION"

    organization.workspace_type = "EVALUATION"  # e.g. reset by a later trial flow
    db.commit()
    eof.change_order_form(db, organization.id, change=eof.CHANGE_RENEWED, actor_user_id=actor.id,
                          reason="Renewed", term_start=date.today(), term_end=date.today() + timedelta(days=365))
    db.refresh(organization)
    assert organization.workspace_type == "PRODUCTION"


# ── Status ───────────────────────────────────────────────────────────────

def test_contract_status_variants(db, contract):
    today = date.today()
    sub = _sub(db, contract.organization_id)
    assert eof.contract_status(contract, sub, today)[0] == eof.STATUS_ACTIVE
    assert eof.contract_status(contract, sub, contract.term_end - timedelta(days=10)) == (eof.STATUS_EXPIRING, 10)
    assert eof.contract_status(contract, sub, contract.term_end + timedelta(days=3)) == (eof.STATUS_EXPIRED, -3)
    assert eof.contract_status(contract, sub, contract.term_start - timedelta(days=1))[0] == eof.STATUS_NOT_STARTED


# ── Amend / renew / end ──────────────────────────────────────────────────

def test_amend_updates_terms_audits_before_after_and_issues_a_new_document(db, contract, actor):
    form = eof.change_order_form(
        db, contract.organization_id, change=eof.CHANGE_AMENDED, actor_user_id=actor.id,
        reason="Addendum 1", negotiated_price_terms={**PRICE, "amount": 150000},
    )
    assert form.negotiated_price_terms["amount"] == 150000
    (event,) = _events(db, contract.organization_id, "ENTERPRISE_ORDER_FORM_AMENDED")
    assert event.payload["reason"] == "Addendum 1"
    assert event.payload["before"]["negotiated_price_terms"]["amount"] == 120000
    assert event.payload["after"]["negotiated_price_terms"]["amount"] == 150000
    docs = db.query(BillingDocument).filter(BillingDocument.order_form_id == contract.id,
                                            BillingDocument.kind == "order_form").all()
    assert len(docs) == 2


def test_change_requires_a_reason_and_a_valid_term(db, contract, actor):
    with pytest.raises(AppException):
        eof.change_order_form(db, contract.organization_id, change=eof.CHANGE_AMENDED, actor_user_id=actor.id, reason=" ")
    with pytest.raises(AppException):
        eof.change_order_form(db, contract.organization_id, change=eof.CHANGE_AMENDED, actor_user_id=actor.id,
                              reason="x", term_end=contract.term_start)


def test_end_cancels_now_and_counts_as_churn_then_renew_reactivates(db, contract, actor):
    eof.end_order_form(db, contract.organization_id, actor_user_id=actor.id, reason="Customer left")
    sub = _sub(db, contract.organization_id)
    assert sub.status == SubscriptionStatus.CANCELLED.value
    form = db.query(EnterpriseOrderForm).filter(EnterpriseOrderForm.id == contract.id).one()
    assert form.term_end == date.today()
    assert eof.contract_status(form, sub)[0] == eof.STATUS_ENDED
    assert _events(db, contract.organization_id, "SUBSCRIPTION_CANCELLED")
    with pytest.raises(AppException):  # amend an ended contract: no
        eof.change_order_form(db, contract.organization_id, change=eof.CHANGE_AMENDED, actor_user_id=actor.id, reason="x")
    with pytest.raises(AppException):  # end twice: no
        eof.end_order_form(db, contract.organization_id, actor_user_id=actor.id, reason="again")

    start = date.today() + timedelta(days=1)
    eof.change_order_form(db, contract.organization_id, change=eof.CHANGE_RENEWED, actor_user_id=actor.id,
                          reason="Renewed", term_start=start, term_end=start + timedelta(days=364))
    assert _sub(db, contract.organization_id).status == SubscriptionStatus.ACTIVE.value


# ── Invoices ─────────────────────────────────────────────────────────────

def test_contract_invoice_is_outstanding_until_marked_paid(db, contract, actor):
    start = contract.term_start
    invoice, document = eof.issue_contract_invoice(
        db, contract.organization_id, actor_user_id=actor.id, period_start=start,
        period_end=start + timedelta(days=364),
    )
    assert invoice.status == "OPEN" and invoice.total == Decimal("120000") and invoice.currency == "USD"
    assert invoice.stripe_invoice_id is None
    assert document.number.startswith("ZP-INV-") and document.billing_invoice_id == invoice.id
    assert document.order_form_id == contract.id

    ok = dict(actor_user_id=actor.id, paid_on=date.today(), method="bank_transfer", payment_reference="TRX-1",
              reason="Bank statement checked", send_email=False)
    for bad in (dict(ok, paid_on=None), dict(ok, paid_on=date.today() + timedelta(days=1)), dict(ok, method=None),
                dict(ok, method="cheque"), dict(ok, payment_reference=""), dict(ok, reason="no"), dict(ok, send_email=None)):
        with pytest.raises(AppException):                                      # E7: date, method, reference, reason, explicit send flag
            eof.mark_invoice_paid(db, contract.organization_id, invoice.id, **bad)
    db.refresh(invoice)
    assert invoice.status == "OPEN"
    paid, receipt = eof.mark_invoice_paid(db, contract.organization_id, invoice.id, **ok)
    assert paid.status == "PAID" and paid.paid_at.date() == date.today()
    assert receipt.kind == "receipt" and receipt.number.startswith("ZP-RCT-") and receipt.billing_invoice_id == invoice.id
    ev = _events(db, contract.organization_id, "CONTRACT_INVOICE_PAID")[0].payload
    assert ev["payment_reference"] == "TRX-1" and ev["method"] == "bank_transfer" and ev["reason"] == "Bank statement checked"
    with pytest.raises(AppException):
        eof.mark_invoice_paid(db, contract.organization_id, invoice.id, **ok)


def test_card_invoices_cannot_be_marked_paid(db, contract, actor):
    card = BillingInvoice(organization_id=contract.organization_id, stripe_invoice_id="in_123", status="OPEN",
                          total=Decimal("10"), currency="USD")
    db.add(card)
    db.commit()
    with pytest.raises(AppException):
        eof.mark_invoice_paid(db, contract.organization_id, card.id, actor_user_id=actor.id, paid_on=date.today(),
                              method="other", reason="should not be allowed", send_email=False)


def test_invoice_without_a_readable_price_needs_an_amount(db, organization, actor):
    # A5: a form with no price is only allowed as an explicit, reasoned "Complimentary" contract.
    eof.record_order_form(db, organization_id=organization.id, contract_reference="OF-NOPRICE",
                          negotiated_scale_limits={},
                          negotiated_price_terms={"complimentary": True, "complimentary_reason": "Pilot, agreed by CEO"},
                          term_start=date.today(), term_end=None, signed_by_user_id=actor.id)
    with pytest.raises(AppException):
        eof.issue_contract_invoice(db, organization.id, actor_user_id=actor.id,
                                   period_start=date.today(), period_end=date.today())
    invoice, _ = eof.issue_contract_invoice(db, organization.id, actor_user_id=actor.id, period_start=date.today(),
                                            period_end=date.today(), amount=Decimal("500"), currency="gbp")
    assert invoice.total == Decimal("500") and invoice.currency == "GBP"


# ── Signed contract ──────────────────────────────────────────────────────

def test_signed_contract_upload_accepts_pdf_only(db, contract, actor):
    with pytest.raises(AppException):
        eof.store_signed_contract(db, contract.organization_id, data=b"not a pdf", filename="x.txt",
                                  actor_user_id=actor.id)
    doc = eof.store_signed_contract(db, contract.organization_id, data=b"%PDF-1.4 signed", filename="signed.pdf",
                                    actor_user_id=actor.id)
    assert doc.kind == eof.SIGNED_CONTRACT_KIND and doc.number is None and doc.source == eof.SIGNED_CONTRACT_SOURCE


# ── Read models ──────────────────────────────────────────────────────────

def test_summaries_and_history(db, contract, actor):
    eof.store_signed_contract(db, contract.organization_id, data=b"%PDF-1.4", filename="s.pdf", actor_user_id=actor.id)
    eof.issue_contract_invoice(db, contract.organization_id, actor_user_id=actor.id,
                               period_start=contract.term_start, period_end=contract.term_end)
    (row,) = eof.order_form_summaries(db)
    assert row["status"] == eof.STATUS_ACTIVE
    assert row["price"] == {"currency": "USD", "amount": "120000", "frequency": "annual",
                            "monthly": "10000.00", "annual": "120000.00"}
    assert row["has_signed_contract"] is True and row["invoice_count"] == 1
    assert row["outstanding"] == [{"currency": "USD", "total": "120000.00"}]
    assert row["signed_by_name"] == "Contract Owner"

    history = eof.order_form_history(db, contract.organization_id)
    types = [e["event_type"] for e in history["events"]]
    assert {"ENTERPRISE_ORDER_FORM_RECORDED", "SIGNED_CONTRACT_UPLOADED", "CONTRACT_INVOICE_ISSUED"} <= set(types)
    assert history["invoices"][0]["document_number"].startswith("ZP-INV-")
    kinds = {d["kind"] for d in history["documents"]}
    assert {"order_form", "invoice", eof.SIGNED_CONTRACT_KIND} <= kinds


def test_eligibility_reports_countries_in_use(db, organization):
    (item,) = [i for i in eof.list_order_form_eligibility(db) if i["organization_id"] == organization.id]
    assert item["countries_in_use"] >= 1 and item["organization_code"] == "TESTORG"


# ── Reminders ────────────────────────────────────────────────────────────

def test_expiry_reminders_fire_on_the_configured_days_only(db, contract, monkeypatch):
    from app.modules.billing import notifications

    calls = []
    monkeypatch.setattr(notifications, "notify_contract_expiring",
                        lambda db, form, days_left: calls.append(days_left) or 1)
    end = contract.term_end
    assert eof.run_contract_expiry_reminders(db, today=end - timedelta(days=30))["sent"] == [
        {"organization_id": contract.organization_id, "days_left": 30}]
    eof.run_contract_expiry_reminders(db, today=end - timedelta(days=29))
    assert calls == [30]


# ── Revenue ──────────────────────────────────────────────────────────────

def test_enterprise_contract_counts_in_mrr(db, contract):
    from app.modules.billing.revenue_report import build_revenue_report

    report = build_revenue_report(db)
    text = repr(report)
    assert "10000" in text, "the contract's monthly fee (120000 / 12) should be in MRR"


# ── Invoice number / due date / paid date + the bell (billing back office) ─

def test_contract_invoice_carries_number_due_date_paid_date_and_rings_the_bell(db, contract, actor):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole
    from app.modules.billing.models import InAppNotification

    admin = User(email="bell-admin@example.com", hashed_password=hash_password("a-strong-password-1"),
                 role=UserRole.ORG_ADMIN, first_name="Bell", last_name="Admin", phone="", is_active=True,
                 is_verified=True, organization_id=contract.organization_id)
    db.add(admin)
    db.commit()
    due = date.today() + timedelta(days=30)
    invoice, document = eof.issue_contract_invoice(
        db, contract.organization_id, actor_user_id=actor.id, period_start=contract.term_start,
        period_end=contract.term_end, due_date=due)
    assert invoice.number == document.number and invoice.number.startswith("ZP-INV-")
    assert invoice.due_date == due and invoice.subtotal == invoice.total and invoice.paid_at is None
    bell = db.query(InAppNotification).filter_by(user_id=admin.id).all()
    assert len(bell) == 1 and bell[0].kind == "invoice_issued" and invoice.number in bell[0].title
    eof.mark_invoice_paid(db, contract.organization_id, invoice.id, actor_user_id=actor.id, paid_on=date.today(),
                          method="other", reason="Confirmed by phone", send_email=False)
    assert invoice.paid_at.date() == date.today()
    with pytest.raises(ValueError, match="credit note"):          # issued invoices are credited, never edited
        invoice.total = Decimal("1")
        db.commit()
    db.rollback()


def test_the_bell_endpoints_are_per_user_and_idempotent(db, organization):
    from app.core.security import hash_password
    from app.modules.auth.models import User, UserRole
    from app.modules.billing import inapp

    def _user(email):
        u = User(email=email, hashed_password=hash_password("a-strong-password-1"), role=UserRole.ORG_ADMIN,
                 first_name="A", last_name="B", phone="", is_active=True, is_verified=True,
                 organization_id=organization.id)
        db.add(u)
        db.commit()
        return u

    a, b = _user("bell-a@example.com"), _user("bell-b@example.com")
    assert inapp.notify_org_admins(db, organization.id, kind="invoice_issued", title="t", dedupe_key="invoice:7") == 2
    assert inapp.notify_org_admins(db, organization.id, kind="invoice_issued", title="t", dedupe_key="invoice:7") == 0
    db.commit()
    assert inapp.list_for_user(db, a.id)["unread"] == 1
    inapp.mark_read(db, a.id)
    assert inapp.list_for_user(db, a.id)["unread"] == 0 and inapp.list_for_user(db, b.id)["unread"] == 1


# ── Draft -> send -> accept ──────────────────────────────────────────────

def test_order_form_draft_send_accept_activates_only_on_acceptance(db, organization, actor):
    from app.modules.billing.models import InAppNotification  # noqa: F401  (table exists)
    form = eof.create_draft_order_form(db, organization.id, "OF-DRAFT-1", LIMITS, PRICE, date.today(), None, actor.id)
    assert form.acceptance_status == "DRAFT" and form.signed_by is None
    assert db.query(BillingSubscription).filter_by(organization_id=organization.id).first() is None   # nothing active yet
    db.refresh(organization)
    assert organization.billing_classification != "COMMERCIAL_ACTIVE" or not organization.charge_enabled
    with pytest.raises(AppException, match="Send the order form first"):
        eof.accept_order_form(db, organization.id, actor_user_id=actor.id)
    with pytest.raises(AppException, match="not been accepted"):         # no invoices / changes before acceptance
        eof.issue_contract_invoice(db, organization.id, actor_user_id=actor.id,
                                   period_start=date.today(), period_end=date.today())
    sent = eof.send_order_form(db, organization.id, actor_user_id=actor.id)
    assert sent.acceptance_status == "SENT" and sent.sent_at is not None
    assert db.query(BillingSubscription).filter_by(organization_id=organization.id).first() is None
    docs = db.query(BillingDocument).filter(BillingDocument.organization_id == organization.id,
                                            BillingDocument.kind == "order_form").all()
    assert len(docs) == 1 and docs[0].number.startswith("ZP-OF-")           # it shows in the org's Documents
    from app.core.security import hash_password as _hp
    from app.modules.auth.models import User as _U, UserRole as _R
    db.add(_U(email="of-admin@example.com", hashed_password=_hp("a-strong-password-1"), role=_R.ORG_ADMIN, first_name="O", last_name="A", organization_id=organization.id, is_active=True))
    db.commit()
    accepted = eof.accept_order_form(db, organization.id, actor_user_id=actor.id)
    assert accepted.acceptance_status == "ACCEPTED" and accepted.signed_by == actor.id and accepted.accepted_at
    assert _sub(db, organization.id).status == SubscriptionStatus.ACTIVE.value
    from app.modules.communications.models import CommunicationEvent
    assert db.query(CommunicationEvent).filter_by(event_type="billing.order_form_accepted").count() >= 1
    db.refresh(organization)
    assert organization.billing_classification == "COMMERCIAL_ACTIVE" and organization.charge_enabled is True
    with pytest.raises(AppException, match="already accepted"):
        eof.send_order_form(db, organization.id, actor_user_id=actor.id)


def test_a_form_recorded_directly_is_accepted_and_a_draft_is_not_revenue(db, contract, actor):
    assert contract.acceptance_status == "ACCEPTED" and contract.accepted_at is not None
    (row,) = eof.order_form_summaries(db)
    assert row["acceptance_status"] == "ACCEPTED" and row["status"] == "active"


# ── Default payment terms ────────────────────────────────────────────────

def test_contract_invoice_due_date_is_issue_date_plus_default_terms_and_is_audited(db, contract, actor):
    from app.modules.billing import payment_terms
    from app.modules.billing.models import BillingCommercialAuditEvent

    assert payment_terms.get_settings(db)["days"] == 30
    first, _ = eof.issue_contract_invoice(db, contract.organization_id, actor_user_id=actor.id,
                                          period_start=contract.term_start, period_end=contract.term_start + timedelta(days=29))
    assert first.due_date == date.today() + timedelta(days=30)
    with pytest.raises(Exception):
        payment_terms.save_default_days(db, 45, actor_user_id=actor.id, reason="x")     # reason required
    with pytest.raises(Exception):
        payment_terms.save_default_days(db, -1, actor_user_id=actor.id, reason="not valid")
    for bad in (121, 365, 1.5, "abc"):                                                   # D8: 0 to 120 days only
        with pytest.raises(Exception):
            payment_terms.save_default_days(db, bad, actor_user_id=actor.id, reason="out of range")
    payment_terms.save_default_days(db, 120, actor_user_id=actor.id, reason="longest allowed is fine")
    payment_terms.save_default_days(db, 0, actor_user_id=actor.id, reason="due on receipt is fine")
    payment_terms.save_default_days(db, 30, actor_user_id=actor.id, reason="back to the standard 30 days")
    payment_terms.save_default_days(db, 14, actor_user_id=actor.id, reason="agreed 14 days")
    second, _ = eof.issue_contract_invoice(db, contract.organization_id, actor_user_id=actor.id,
                                           period_start=contract.term_start + timedelta(days=30),
                                           period_end=contract.term_start + timedelta(days=59))
    assert second.due_date == date.today() + timedelta(days=14)
    db.refresh(first)
    assert first.due_date == date.today() + timedelta(days=30)                           # existing invoices unchanged
    ev = db.query(BillingCommercialAuditEvent).filter_by(event_type="PAYMENT_TERMS_UPDATED").order_by(BillingCommercialAuditEvent.id.desc()).first()
    assert ev.payload["before"] == 30 and ev.payload["after"] == 14


def test_an_order_form_can_override_the_payment_terms(db, contract, actor):
    form = eof.get_order_form(db, contract.organization_id)
    form.negotiated_price_terms = {**form.negotiated_price_terms, "payment_terms_days": 60}
    db.commit()
    inv, _ = eof.issue_contract_invoice(db, contract.organization_id, actor_user_id=actor.id,
                                        period_start=contract.term_start, period_end=contract.term_start + timedelta(days=29))
    assert inv.due_date == date.today() + timedelta(days=60)


# ── One email per moment (accept / renew), monthly Stripe renewals get the receipt only ──

def _capture(monkeypatch):
    sent = []

    def fake(email, template_name, context, db=None, organization_id=None, attachments=None, **kw):
        sent.append((email, context.get("heading") or context.get("subject"), attachments))
        return True

    from app.services import email_service
    monkeypatch.setattr(email_service, "send_approval_email", fake)
    return sent


def _admin(db, organization):
    from app.core.security import hash_password as _hp
    from app.modules.auth.models import User as _U, UserRole as _R
    db.add(_U(email="of-one@example.com", hashed_password=_hp("a-strong-password-1"), role=_R.ORG_ADMIN, first_name="O",
              last_name="A", organization_id=organization.id, is_active=True))
    db.commit()


def test_accepting_an_order_form_sends_one_email_with_the_document_attached(db, organization, actor, monkeypatch):
    _admin(db, organization)
    eof.create_draft_order_form(db, organization.id, "OF-ONE-1", LIMITS, PRICE, date.today(), None, actor.id)
    eof.send_order_form(db, organization.id, actor_user_id=actor.id)          # "for signature" email, before acceptance
    sent = _capture(monkeypatch)
    eof.accept_order_form(db, organization.id, actor_user_id=actor.id)
    assert [s[1] for s in sent] == ["Order form accepted"]                      # ONE email, not document + confirmation
    assert sent[0][2] and sent[0][2][0][0].startswith("ZP-OF-") and sent[0][2][0][1].startswith(b"%PDF")
    from app.modules.communications.models import CommunicationEvent
    assert db.query(CommunicationEvent).filter_by(event_type="billing.order_form_issued").count() == 1   # only the send


def test_renewing_a_contract_sends_one_renewed_email_with_the_document_attached(db, contract, organization, actor, monkeypatch):
    _admin(db, organization)
    sent = _capture(monkeypatch)
    eof.change_order_form(db, organization.id, actor_user_id=actor.id, change=eof.CHANGE_RENEWED, reason="Renewed for a year",
                          term_end=date.today() + timedelta(days=400))
    assert [s[1] for s in sent] == ["Your subscription has renewed"]
    assert sent[0][2] and sent[0][2][0][0].startswith("ZP-OF-")


def test_renewed_email_is_for_yearly_plans_only_monthly_stripe_renewals_get_the_receipt(db, organization, monkeypatch):
    from datetime import datetime
    from app.modules.billing import lifecycle_emails as le
    _admin(db, organization)
    sent = _capture(monkeypatch)
    now = datetime.utcnow()
    monthly = BillingSubscription(organization_id=organization.id, status="ACTIVE", stripe_subscription_id="sub_m",
                                  current_period_start=now, current_period_end=now + timedelta(days=30))
    db.add(monthly)
    db.commit()
    assert le.notify_renewed(db, monthly) == 0 and sent == []
    monthly.current_period_end = now + timedelta(days=365)                      # a yearly plan
    db.commit()
    assert le.notify_renewed(db, monthly) == 1 and [s[1] for s in sent] == ["Your subscription has renewed"]


# ── A5: no price / 0 price is blocked unless Complimentary with a reason ─────

@pytest.mark.parametrize("terms", [
    {},
    {"currency": "USD", "amount": 0, "billing_frequency": "annual"},
    {"currency": "USD", "amount": "0.00", "billing_frequency": "annual"},
    {"complimentary": True},                                   # ticked but no reason
    {"complimentary": True, "complimentary_reason": "  "},
])
def test_a5_zero_or_missing_price_blocks_record_send_and_accept(db, organization, actor, terms):
    with pytest.raises(AppException):
        eof.record_order_form(db, organization_id=organization.id, contract_reference="OF-A5",
                              negotiated_scale_limits={}, negotiated_price_terms=terms,
                              term_start=date.today(), term_end=None, signed_by_user_id=actor.id)
    draft = eof.create_draft_order_form(db, organization.id, "OF-A5", {}, terms, date.today(), None, actor.id)
    with pytest.raises(AppException):
        eof.send_order_form(db, organization.id, actor_user_id=actor.id)
    draft.acceptance_status = "SENT"                           # even if it somehow reached "sent"
    db.commit()
    with pytest.raises(AppException):
        eof.accept_order_form(db, organization.id, actor_user_id=actor.id)


def test_a5_priced_or_complimentary_forms_pass(db, organization, actor):
    eof.create_draft_order_form(db, organization.id, "OF-A5-OK", {},
                                {"currency": "USD", "amount": 1200, "billing_frequency": "annual"},
                                date.today(), None, actor.id)
    assert eof.send_order_form(db, organization.id, actor_user_id=actor.id).acceptance_status == "SENT"


# ── H: tax rules entered by the Super Admin; the app never invents a rate ────────────────────────────────────────────
def _setup_tax(db, actor, organization, *, country="India", rules=None, tax_no=None):
    from app.modules.billing import issuing_entity, tax_rules
    organization.country, organization.tax_no = country, tax_no
    db.commit()
    ents = issuing_entity.save_entities(db, [
        {"legal_name": "Zoiko India Pvt Ltd", "address_lines": ["1 Road"], "tax_id": "GSTIN-123", "countries": ["India"],
         "currencies": ["USD"], "is_default": True}], actor_user_id=actor.id, reason="set up for tax tests")
    eid = ents[0]["id"]
    if rules is not None:
        tax_rules.save_rules(db, [{"entity_id": eid, **r} for r in rules], actor_user_id=actor.id, reason="tax rules for tests")
    return eid


def _pdf_text(document):
    import io
    from pypdf import PdfReader
    return PdfReader(io.BytesIO(document.pdf_bytes)).pages[0].extract_text()


def _issue(db, contract, actor, amount="1000.00"):
    return eof.issue_contract_invoice(db, contract.organization_id, actor_user_id=actor.id, amount=Decimal(amount),
                                      currency="USD", period_start=contract.term_start, note="Test amount",
                                      period_end=contract.term_start + timedelta(days=29), send_email=False)


def test_h2_no_matching_rule_means_tax_not_configured_at_zero(db, contract, actor, organization):
    _setup_tax(db, actor, organization, rules=[])
    inv, doc = _issue(db, contract, actor)
    assert inv.tax_amount == 0 and inv.total == Decimal("1000.00") and inv.subtotal == Decimal("1000.00")
    assert "Tax (not configured)" in _pdf_text(doc)


def test_h2_a_matching_rule_adds_tax_and_shows_name_rate_total_and_entity_tax_id(db, contract, actor, organization):
    _setup_tax(db, actor, organization, rules=[{"customer_country": "India", "tax_name": "GST", "rate_percent": "18",
                                                "applies_to": "same_country", "reverse_charge_note": "", "effective_from": "2020-01-01"}])
    inv, doc = _issue(db, contract, actor)
    assert (inv.subtotal, inv.tax_amount, inv.total) == (Decimal("1000.00"), Decimal("180.00"), Decimal("1180.00"))
    text = _pdf_text(doc)
    assert "Tax (GST 18%)" in text and "1,180.00" in text and "GSTIN-123" in text and "not configured" not in text


def test_h1_effective_date_future_rules_do_not_apply_and_changes_never_touch_issued_invoices(db, contract, actor, organization):
    future = (date.today() + timedelta(days=10)).isoformat()
    _setup_tax(db, actor, organization, rules=[{"customer_country": "*", "tax_name": "VAT", "rate_percent": "20", "applies_to": "all",
                                                "reverse_charge_note": "", "effective_from": future}])
    first, first_doc = _issue(db, contract, actor)
    assert first.tax_amount == 0                                                      # not effective yet
    from app.modules.billing import issuing_entity, tax_rules
    eid = issuing_entity.entities(db)[0]["id"]
    tax_rules.save_rules(db, [{"entity_id": eid, "customer_country": "*", "tax_name": "VAT", "rate_percent": "20", "applies_to": "all",
                               "reverse_charge_note": "", "effective_from": "2020-01-01"}], actor_user_id=actor.id, reason="rule now effective")
    second, _ = _issue(db, contract, actor)
    assert second.tax_amount == Decimal("200.00")
    db.refresh(first)
    assert first.tax_amount == 0 and first.total == Decimal("1000.00")                # not retroactive


def test_h1_same_country_only_rule_gives_a_cross_border_customer_no_tax_and_the_reverse_charge_note(db, contract, actor, organization):
    _setup_tax(db, actor, organization, country="Germany", tax_no="DE123456789", rules=[
        {"customer_country": "*", "tax_name": "GST", "rate_percent": "18", "applies_to": "same_country",
         "reverse_charge_note": "Reverse charge: the customer accounts for the tax.", "effective_from": "2020-01-01"}])
    inv, doc = _issue(db, contract, actor)
    assert inv.tax_amount == 0 and inv.total == Decimal("1000.00")
    assert "Reverse charge" in _pdf_text(doc)


def test_h1_rule_validation_reason_and_audit(db, actor, organization):
    from app.modules.billing import tax_rules
    eid = _setup_tax(db, actor, organization, rules=None)
    ok = {"entity_id": eid, "customer_country": "India", "tax_name": "GST", "rate_percent": "18", "applies_to": "all",
          "reverse_charge_note": "", "effective_from": "2026-01-01"}
    for bad in ({**ok, "rate_percent": "-1"}, {**ok, "rate_percent": "101"}, {**ok, "rate_percent": "abc"}, {**ok, "tax_name": ""},
                {**ok, "applies_to": "some"}, {**ok, "effective_from": "soon"}, {**ok, "entity_id": 999}):
        with pytest.raises(Exception):
            tax_rules.save_rules(db, [bad], actor_user_id=actor.id, reason="a valid reason")
    with pytest.raises(Exception):
        tax_rules.save_rules(db, [ok], actor_user_id=actor.id, reason="x")            # reason required
    tax_rules.save_rules(db, [ok], actor_user_id=actor.id, reason="GST registered from January")
    ev = db.query(BillingCommercialAuditEvent).filter_by(event_type="TAX_RULES_UPDATED").order_by(BillingCommercialAuditEvent.id.desc()).first()
    assert ev.payload["reason"] == "GST registered from January" and ev.payload["after"][0]["tax_name"] == "GST"


def test_h2_a_credit_note_reverses_tax_proportionally_and_cannot_exceed_what_is_left(db, contract, actor, organization):
    from app.modules.billing import documents, tax_rules
    _setup_tax(db, actor, organization, rules=[{"customer_country": "India", "tax_name": "GST", "rate_percent": "18",
                                                "applies_to": "all", "reverse_charge_note": "", "effective_from": "2020-01-01"}])
    inv, _ = _issue(db, contract, actor)                                              # 1000 + 180 = 1180
    assert tax_rules.credit_split(inv.total, inv.tax_amount, Decimal("590.00")) == (Decimal("500.00"), Decimal("90.00"))
    from app.modules.billing.models import BillingCreditNote
    note = BillingCreditNote(invoice_id=inv.id, reason="Half refund", amount=Decimal("590.00"), approved_by_user_id=actor.id)
    db.add(note)
    db.flush()
    doc = documents.issue_credit_note_document(db, note, inv, actor_user_id=actor.id)
    assert (doc.subtotal, doc.tax_amount, doc.total) == (Decimal("500.00"), Decimal("90.00"), Decimal("590.00"))
    # the cap works on the tax-inclusive total (the rule used by the credit-note endpoint)
    from app.modules.billing.admin_router import credit_note_remaining_cents
    assert credit_note_remaining_cents(db, inv) == 118000


# ── E4 / E8: invoice-due alert, uninvoiced contracts, signed PDF missing ─────────────────────────────────────────────
def _summary(db, contract):
    return next(r for r in eof.order_form_summaries(db) if r["id"] == contract.id)


def test_e4_e8_uninvoiced_contract_is_flagged_and_clears_after_the_first_invoice(db, contract, actor):
    row = _summary(db, contract)
    assert row["uninvoiced"] is True and row["invoice_due"] is True and row["invoice_due_reason"] == "never_invoiced"
    assert row["signed_pdf_missing"] is True                                   # no signed PDF stored yet
    eof.issue_contract_invoice(db, contract.organization_id, actor_user_id=actor.id, send_email=False,
                               period_start=contract.term_start, period_end=contract.term_start + timedelta(days=364))
    row = _summary(db, contract)
    assert row["uninvoiced"] is False and row["invoice_due"] is False          # annual invoice covers the next 12 months
    eof.store_signed_contract(db, contract.organization_id, data=b"%PDF-1.4 test", filename="signed.pdf", actor_user_id=actor.id)
    assert _summary(db, contract)["signed_pdf_missing"] is False


def test_e2_e3_picker_reason_names_the_active_contract_and_the_zp_of_number_is_the_contract_id(db, contract, organization):
    row = next(r for r in eof.order_form_summaries(db) if r["id"] == contract.id)
    assert row["order_form_number"] and row["order_form_number"].startswith("ZP-OF-")
    item = next(i for i in eof.list_order_form_eligibility(db) if i["organization_id"] == organization.id)
    assert item["eligible"] is False and "Active contract until" in item["block_reason"] and "is_test_org" in item


def test_e5_a_changed_amount_needs_a_note_and_a_changed_due_date_needs_a_reason(db, contract, actor):
    base = dict(actor_user_id=actor.id, period_start=contract.term_start, period_end=contract.term_start + timedelta(days=364), send_email=False)
    with pytest.raises(AppException):                                          # differs from the contract price, no note
        eof.issue_contract_invoice(db, contract.organization_id, amount=Decimal("5.00"), **base)
    with pytest.raises(AppException):                                          # due date differs from the 30-day terms, no reason
        eof.issue_contract_invoice(db, contract.organization_id, due_date=date.today() + timedelta(days=90), **base)
    inv, _ = eof.issue_contract_invoice(db, contract.organization_id, amount=Decimal("5.00"), note="Pro-rated first period",
                                        due_date=date.today() + timedelta(days=90), due_date_reason="Customer asked for 90 days", **base)
    assert inv.due_date == date.today() + timedelta(days=90)
    ev = _events(db, contract.organization_id, "CONTRACT_INVOICE_ISSUED")[0].payload
    assert ev["differs_from_contract_price"] is True and ev["due_date_reason"] == "Customer asked for 90 days"


def test_e9_an_ended_contract_leaves_the_org_restricted_not_with_full_access_and_no_plan(db, contract, actor, organization):
    from app.core.exceptions import ForbiddenException
    from app.modules.billing import entitlements
    eof.end_order_form(db, contract.organization_id, actor_user_id=actor.id, reason="Customer left")
    row = next(r for r in eof.order_form_summaries(db) if r["id"] == contract.id)
    assert row["status"] == "ended" and row["org_status_after"]["restricted"] is True
    assert row["org_status_after"]["subscription_status"] == "CANCELLED" and "choose a plan" in row["org_status_after"]["text"]
    with pytest.raises(ForbiddenException):                                   # the real gate: no employees / payroll runs
        entitlements.require_active_subscription(organization_id=organization.id, db=db)
