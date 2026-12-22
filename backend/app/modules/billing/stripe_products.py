"""
modules/billing/stripe_products.py
------------------------------------
C7: customers see only the plan's display name ("Core") on Stripe Checkout and invoices; the version lives in the
Product's metadata. New products are created that way (router._ensure_stripe_price). This module is the audited
Super Admin action that renames products created before that fix.

Stripe Prices are immutable but a Product's name is not, so a rename never touches a price, a subscription or a past
invoice's amounts.
"""
from typing import Optional

import stripe
from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import BadRequestException
from app.modules.billing.models import BillingCommercialAuditEvent, BillingPlan, BillingPlanVersion


def stripe_mode() -> str:
    key = settings.STRIPE_SECRET_KEY or ""
    if not key:
        raise BadRequestException("Stripe is not configured (STRIPE_SECRET_KEY is missing).")
    return "live" if key.startswith("sk_live") else "test"


def plan_product_renames(db: Session) -> list[dict]:
    """Every Stripe Product behind a plan version whose name is not the plan's own name (read only)."""
    stripe.api_key = settings.STRIPE_SECRET_KEY
    out, seen = [], set()
    rows = (db.query(BillingPlanVersion, BillingPlan).join(BillingPlan, BillingPlan.id == BillingPlanVersion.plan_id)
            .filter(BillingPlanVersion.stripe_price_id.isnot(None)).order_by(BillingPlanVersion.id).all())
    for version, plan in rows:
        try:
            price = stripe.Price.retrieve(version.stripe_price_id)
            product_id = price["product"] if isinstance(price["product"], str) else price["product"]["id"]
            if product_id in seen:
                continue
            seen.add(product_id)
            product = stripe.Product.retrieve(product_id)
        except stripe.error.StripeError as exc:
            raise BadRequestException(f"Stripe error while reading plan {plan.code}: {exc}")
        if product["name"] != plan.name:
            out.append({"product_id": product_id, "current_name": product["name"], "new_name": plan.name,
                        "plan_code": plan.code, "plan_version_id": version.id, "plan_version": version.version})
    return out


def rename_plan_products(db: Session, *, actor_user_id: int, reason: str) -> dict:
    if not (reason or "").strip():
        raise BadRequestException("A reason is required.")
    mode = stripe_mode()
    changes = plan_product_renames(db)
    renamed = []
    for c in changes:
        try:
            stripe.Product.modify(c["product_id"], name=c["new_name"], metadata={
                "plan_code": c["plan_code"], "plan_version_id": str(c["plan_version_id"]),
                "plan_version": str(c["plan_version"])})
        except stripe.error.StripeError as exc:
            raise BadRequestException(f"Stripe refused renaming {c['product_id']}: {exc}")
        renamed.append(c)
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="STRIPE_PRODUCTS_RENAMED",
        payload={"reason": reason.strip(), "stripe_mode": mode, "renamed": renamed}))
    db.commit()
    return {"stripe_mode": mode, "renamed": renamed}
