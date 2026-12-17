"""One-off: rename the Stripe Products that carry an internal version suffix ("Core v2") to the plan's own name ("Core").

New checkouts already create clean Products; this fixes the ones created before. Stripe Prices are immutable but a
Product's name is not, so renaming does not touch any price, subscription or past invoice's amounts.

    python -m scripts.fix_stripe_product_names            # dry run: prints what would change
    python -m scripts.fix_stripe_product_names --apply    # renames (uses STRIPE_SECRET_KEY: run against TEST mode first)
"""
import sys

import stripe

from app.config import settings
from app.database import SessionLocal
from app.modules.billing.models import BillingPlan, BillingPlanVersion


def main(apply: bool) -> int:
    stripe.api_key = settings.STRIPE_SECRET_KEY
    if not stripe.api_key:
        print("STRIPE_SECRET_KEY is not set.")
        return 1
    mode = "LIVE" if stripe.api_key.startswith("sk_live") else "test"
    print(f"Stripe mode: {mode}; {'APPLY' if apply else 'dry run'}")
    changed = 0
    with SessionLocal() as db:
        rows = (db.query(BillingPlanVersion, BillingPlan).join(BillingPlan, BillingPlan.id == BillingPlanVersion.plan_id)
                .filter(BillingPlanVersion.stripe_price_id.isnot(None)).all())
        for version, plan in rows:
            price = stripe.Price.retrieve(version.stripe_price_id)
            product_id = price["product"] if isinstance(price["product"], str) else price["product"]["id"]
            product = stripe.Product.retrieve(product_id)
            if product["name"] == plan.name:
                continue
            print(f"  {product_id}: {product['name']!r} -> {plan.name!r}")
            changed += 1
            if apply:
                stripe.Product.modify(product_id, name=plan.name, metadata={
                    "plan_code": plan.code, "plan_version_id": str(version.id), "plan_version": str(version.version)})
    print(f"{changed} product(s) {'renamed' if apply else 'would be renamed'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv))
