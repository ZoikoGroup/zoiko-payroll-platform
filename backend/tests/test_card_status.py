"""Card status (2026-12-21): the Super Admin "Card" column reflects the real default payment method, synced from Stripe by webhooks.
Lazy app.* imports (tests/conftest.py)."""
from datetime import date

import pytest

TODAY = date(2026, 12, 21)
VISA = {"has_card": True, "brand": "visa", "last4": "4242", "exp_month": 8, "exp_year": 2028}


def _d(card, **kw):
    from app.modules.billing import card_status
    return card_status.describe(card, today=TODAY, **kw)


def test_a_known_card_shows_brand_last4_and_expiry():
    d = _d(VISA, kind="paying")
    assert d["label"] == "Visa •••• 4242 · exp 08/28" and d["state"] == "card" and d["tone"] == "ok"


def test_no_card_is_red_for_a_paying_org_and_neutral_for_a_trial():
    paying = _d({"has_card": False}, kind="paying")
    trial = _d(None, kind="trial")
    assert paying["label"] == "No card" and paying["tone"] == "error"
    assert trial["label"] == "No card" and trial["tone"] == "neutral"       # a trial sign-up never asks for a card


def test_a_contract_org_needs_no_card():
    d = _d(None, kind="contract")
    assert d["label"] == "Contract (no card needed)" and d["tone"] == "neutral" and d["state"] == "contract"
    assert _d(VISA, kind="contract")["state"] == "contract"


@pytest.mark.parametrize("kind, tone", [("paying", "error"), ("trial", "neutral")])
def test_an_expired_card_is_red_only_for_a_paying_org(kind, tone):
    expired = {**VISA, "exp_month": 11, "exp_year": 2026}
    d = _d(expired, kind=kind)
    assert d["state"] == "expired" and d["tone"] == tone and d["label"] == "Visa •••• 4242 · expired 11/26"
    assert _d({**VISA, "exp_month": 12, "exp_year": 2026}, kind="paying")["state"] == "card"   # valid through the end of its month


def test_a_stripe_subscription_with_no_card_details_yet_is_card_on_file_not_no_card():
    d = _d(None, kind="paying", has_stripe_subscription=True)
    assert d["state"] == "unsynced" and d["label"] == "Card on file" and d["tone"] == "neutral"
    assert _d(None, kind="paying", has_stripe_subscription=False)["tone"] == "error"


def test_stripe_events_keep_the_stored_card_in_step(db, organization):
    from unittest.mock import patch
    import stripe
    from app.modules.billing import card_status
    from app.modules.billing.router import _sync_card_event

    card_status.link_customer(db, organization.id, "cus_CARD1")
    pm = {"id": "pm_1", "type": "card", "customer": "cus_CARD1", "card": {"brand": "visa", "last4": "4242", "exp_month": 8, "exp_year": 2028}}
    customer = {"id": "cus_CARD1", "invoice_settings": {"default_payment_method": pm}}
    with patch.object(stripe.Customer, "retrieve", return_value=customer):
        _sync_card_event(db, "payment_method.attached", pm)
        assert card_status.get(db, organization.id)["last4"] == "4242"
        # the customer switches default card
        pm2 = {**pm, "id": "pm_2", "card": {"brand": "mastercard", "last4": "4444", "exp_month": 1, "exp_year": 2030}}
        customer["invoice_settings"]["default_payment_method"] = pm2
        _sync_card_event(db, "customer.updated", {"id": "cus_CARD1"})
        assert card_status.get(db, organization.id)["last4"] == "4444"
        _sync_card_event(db, "setup_intent.succeeded", {"customer": "cus_CARD1", "payment_method": "pm_2"})
        assert card_status.get(db, organization.id)["brand"] == "mastercard"
    # the last card is removed
    with patch.object(stripe.Customer, "retrieve", return_value={"id": "cus_CARD1", "invoice_settings": {}}), \
         patch.object(stripe.PaymentMethod, "list", return_value={"data": []}):
        _sync_card_event(db, "payment_method.detached", {"id": "pm_2", "customer": "cus_CARD1"})
    assert card_status.get(db, organization.id)["has_card"] is False


def test_an_event_for_an_unlinked_customer_is_ignored(db, organization):
    from app.modules.billing import card_status
    from app.modules.billing.router import _sync_card_event

    _sync_card_event(db, "payment_method.attached", {"id": "pm_x", "customer": "cus_UNKNOWN",
                                                      "card": {"brand": "visa", "last4": "1111", "exp_month": 1, "exp_year": 2030}})
    assert card_status.get(db, organization.id) is None


def test_when_stripe_cannot_be_read_a_newly_attached_card_is_still_recorded(db, organization):
    from unittest.mock import patch
    import stripe
    from app.modules.billing import card_status
    from app.modules.billing.router import _sync_card_event

    card_status.link_customer(db, organization.id, "cus_CARD2")
    pm = {"id": "pm_9", "type": "card", "customer": "cus_CARD2", "card": {"brand": "amex", "last4": "0005", "exp_month": 3, "exp_year": 2031}}
    with patch.object(stripe.Customer, "retrieve", side_effect=stripe.error.APIConnectionError("down")):
        _sync_card_event(db, "payment_method.attached", pm)
    assert card_status.get(db, organization.id)["last4"] == "0005"
