"""The card an organization pays with, as Stripe reports it (2026-12-21).

"Card" in Revenue & Collections used to be "has a Stripe subscription" - a guess. This module keeps the real default payment
method per organization, synced from Stripe by webhooks (payment_method.attached / detached, customer.updated, setup_intent.succeeded,
plus checkout and subscription events), and turns it into one status the Super Admin pages show:

  contract  -> "Contract (no card needed)"                      neutral grey
  card      -> "Visa •••• 4242 · exp 08/28"                      normal
  expired   -> "Visa •••• 4242 · expired 08/28"                  red for a paying org, grey for a trial
  none      -> "No card"                                         red for a paying org, neutral grey for a trial
               (trial sign-up never asks for a card, so "No card" is expected there)
  unsynced  -> "Card on file" (a Stripe subscription exists, details not received yet)   neutral

Storage is two small platform_settings rows per organization (no migration):
  billing.card.org.<organization_id>   {customer_id, payment_method_id, brand, last4, exp_month, exp_year, has_card, source, updated_at}
  billing.card.cus.<customer_id>       "<organization_id>"        (so a customer-level Stripe event finds its organization)
Only the brand, last 4 digits and expiry are stored - never a card number.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Optional

logger = logging.getLogger(__name__)

ORG_PREFIX = "billing.card.org."
CUS_PREFIX = "billing.card.cus."

BRANDS = {"visa": "Visa", "mastercard": "Mastercard", "amex": "American Express", "discover": "Discover",
          "diners": "Diners Club", "jcb": "JCB", "unionpay": "UnionPay", "cartes_bancaires": "Cartes Bancaires"}


def _setting():
    from app.modules.super_admin.models import PlatformSetting
    return PlatformSetting


def _get(db, key: str):
    P = _setting()
    return db.query(P).filter(P.key == key).first()


def _put(db, key: str, value, description: str) -> None:
    P = _setting()
    text = value if isinstance(value, str) else json.dumps(value)
    row = _get(db, key)
    if row is None:
        db.add(P(key=key, value=text, description=description, is_public=False))
    elif row.value != text:
        row.value = text
    db.flush()        # sessions here run with autoflush off: later reads in the same request must see this write


# ── write side (webhooks) ────────────────────────────────────────────────

def link_customer(db, organization_id: int, customer_id: Optional[str]) -> None:
    """Remember which organization a Stripe customer belongs to."""
    if organization_id and customer_id:
        _put(db, CUS_PREFIX + customer_id, str(organization_id), "Stripe customer -> organization (card sync)")


def organization_for_customer(db, customer_id: Optional[str]) -> Optional[int]:
    if not customer_id:
        return None
    row = _get(db, CUS_PREFIX + customer_id)
    try:
        return int(row.value) if row is not None and row.value else None
    except (TypeError, ValueError):
        return None


def store(db, organization_id: int, *, customer_id: Optional[str], payment_method_id: Optional[str], brand: Optional[str],
          last4: Optional[str], exp_month, exp_year, source: str) -> dict:
    record = {"customer_id": customer_id, "payment_method_id": payment_method_id, "brand": (brand or "").lower() or None,
              "last4": last4, "exp_month": int(exp_month) if exp_month else None, "exp_year": int(exp_year) if exp_year else None,
              "has_card": True, "source": source, "updated_at": datetime.utcnow().isoformat()}
    _put(db, ORG_PREFIX + str(organization_id), record, "Default card summary synced from Stripe (brand, last 4, expiry only)")
    link_customer(db, organization_id, customer_id)
    return record


def clear(db, organization_id: int, *, customer_id: Optional[str] = None, source: str) -> dict:
    record = {"customer_id": customer_id, "payment_method_id": None, "brand": None, "last4": None, "exp_month": None,
              "exp_year": None, "has_card": False, "source": source, "updated_at": datetime.utcnow().isoformat()}
    _put(db, ORG_PREFIX + str(organization_id), record, "Default card summary synced from Stripe (brand, last 4, expiry only)")
    return record


def _card_of(payment_method) -> Optional[dict]:
    pm = payment_method if isinstance(payment_method, dict) else getattr(payment_method, "to_dict", lambda: {})()
    if not isinstance(pm, dict) or pm.get("type", "card") != "card":
        return None
    card = pm.get("card") or {}
    if not card:
        return None
    return {"payment_method_id": pm.get("id"), "brand": card.get("brand"), "last4": card.get("last4"),
            "exp_month": card.get("exp_month"), "exp_year": card.get("exp_year")}


def store_from_payment_method(db, organization_id: int, customer_id: Optional[str], payment_method, source: str) -> bool:
    card = _card_of(payment_method)
    if card is None:
        return False
    store(db, organization_id, customer_id=customer_id, source=source, **card)
    return True


def refresh_from_stripe(db, organization_id: int, customer_id: Optional[str], *, source: str) -> Optional[dict]:
    """Ask Stripe for the customer's default card and store it. Best effort: a Stripe error leaves what is stored untouched."""
    import stripe

    if not customer_id:
        return None
    try:
        customer = stripe.Customer.retrieve(customer_id, expand=["invoice_settings.default_payment_method"])
        customer = customer if isinstance(customer, dict) else customer.to_dict()
        default = (customer.get("invoice_settings") or {}).get("default_payment_method")
        if isinstance(default, dict) and store_from_payment_method(db, organization_id, customer_id, default, source):
            return get(db, organization_id)
        listing = stripe.PaymentMethod.list(customer=customer_id, type="card", limit=1)
        listing = listing if isinstance(listing, dict) else listing.to_dict()
        first = (listing.get("data") or [None])[0]
        if first and store_from_payment_method(db, organization_id, customer_id, first, source):
            return get(db, organization_id)
        clear(db, organization_id, customer_id=customer_id, source=source)
        return get(db, organization_id)
    except Exception as exc:  # noqa: BLE001 - card display must never break a webhook
        logger.warning("[card-status] could not refresh the card of %s: %s", customer_id, exc)
        return None


# ── read side ────────────────────────────────────────────────────────────

def get(db, organization_id: int) -> Optional[dict]:
    row = _get(db, ORG_PREFIX + str(organization_id))
    try:
        return json.loads(row.value) if row is not None and row.value else None
    except ValueError:
        return None


def load_all(db) -> dict[int, dict]:
    P = _setting()
    out: dict[int, dict] = {}
    for row in db.query(P).filter(P.key.like(ORG_PREFIX + "%")).all():
        try:
            out[int(row.key[len(ORG_PREFIX):])] = json.loads(row.value)
        except (TypeError, ValueError):
            continue
    return out


def _is_expired(card: dict, today: date) -> bool:
    year, month = card.get("exp_year"), card.get("exp_month")
    return bool(year and month and (int(year), int(month)) < (today.year, today.month))


def describe(card: Optional[dict], *, kind: str, has_stripe_subscription: bool = False, today: Optional[date] = None) -> dict:
    """The single card status shown on Super Admin pages.

    kind: 'contract' (order-form organization), 'trial' (no charge yet), 'paying' (a card pays the subscription).
    Returns {state, tone, label, brand, last4, exp, expired}; tone is 'neutral' | 'ok' | 'error'."""
    today = today or date.today()
    base = {"brand": None, "last4": None, "exp": None, "expired": False}
    if kind == "contract":
        return {**base, "state": "contract", "tone": "neutral", "label": "Contract (no card needed)"}
    if card and card.get("has_card") and card.get("last4"):
        brand = BRANDS.get((card.get("brand") or "").lower(), (card.get("brand") or "Card").title())
        month, year = card.get("exp_month"), card.get("exp_year")
        exp = f"{int(month):02d}/{int(year) % 100:02d}" if month and year else None
        expired = _is_expired(card, today)
        tail = f" · {'expired' if expired else 'exp'} {exp}" if exp else ""
        return {"state": "expired" if expired else "card", "tone": ("error" if kind == "paying" else "neutral") if expired else "ok",
                "label": f"{brand} •••• {card['last4']}{tail}", "brand": brand, "last4": card["last4"], "exp": exp, "expired": expired}
    if card is None and has_stripe_subscription:
        return {**base, "state": "unsynced", "tone": "neutral", "label": "Card on file"}
    if kind == "trial":
        return {**base, "state": "none", "tone": "neutral", "label": "No card"}
    return {**base, "state": "none", "tone": "error", "label": "No card"}
