"""One-off: rename the Stripe Products that carry an internal version suffix ("Core v2") to the plan's own name ("Core").

New checkouts already create clean Products; this fixes the ones created before. Stripe Prices are immutable but a
Product's name is not, so renaming does not touch any price, subscription or past invoice's amounts.

    python -m scripts.fix_stripe_product_names            # dry run: prints what would change
    python -m scripts.fix_stripe_product_names --apply    # renames (uses STRIPE_SECRET_KEY: run against TEST mode first)
    python -m scripts.fix_stripe_product_names --by-suffix [--apply]   # no database: strips a trailing " v<N>" from product
                                                                       # names; TEST-mode keys only (refuses a live key)
"""
import re
import sys

import stripe

from app.config import settings
from app.database import SessionLocal
from app.modules.billing.models import BillingPlan, BillingPlanVersion


def by_suffix(apply: bool) -> int:
    stripe.api_key = settings.STRIPE_SECRET_KEY
    if not stripe.api_key.startswith("sk_test"):
        print("--by-suffix only runs against a Stripe TEST key. Use the database-driven mode for anything else.")
        return 1
    changed = 0
    for product in stripe.Product.list(limit=100).auto_paging_iter():
        data = product.to_dict()
        clean = re.sub(r" v\d+$", "", data["name"])
        if clean == data["name"]:
            continue
        match = re.search(r" v(\d+)$", data["name"])
        print(f"  {data['id']}: {data['name']!r} -> {clean!r}")
        changed += 1
        if apply:
            stripe.Product.modify(data["id"], name=clean, metadata={**(data.get("metadata") or {}), "plan_version": match.group(1)})
    print(f"{changed} product(s) {'renamed' if apply else 'would be renamed'} (test mode).")
    return 0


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
    _apply = "--apply" in sys.argv
    sys.exit(by_suffix(_apply) if "--by-suffix" in sys.argv else main(_apply))
