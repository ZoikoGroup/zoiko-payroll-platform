"""Super Admin entitlement matrix: every plan and every version, any status.

Cell meaning (stored limit_value -> what an admin reads):
    boolean key   NULL or >0 -> yes      0 -> no       no row -> no
    limit key     NULL -> unlimited      N -> N        0 -> no     no row -> no
    "na" is used only where the question does not apply (an Enterprise plan
    with no versions: its limits are negotiated per customer in the order form).
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.modules.billing import feature_keys
from app.modules.billing.models import (
    BillingEntitlementFlag, BillingPlan, BillingPlanVersion, BillingPriceCatalogItem, CatalogItemStatus,
    PlanVersionStatus,
)

LEGACY_ORDER = ["CORE", "PROFESSIONAL", "BUSINESS", "ENTERPRISE"]
ENTERPRISE_NOTE = "Limits are negotiated per customer in the order form."


def _humanize(key: str) -> str:
    return key.replace("_", " ").capitalize()


def cell_for(kind: str, present: bool, value: Optional[int]) -> dict:
    if not present:
        return {"state": "no", "value": None}
    if value is None:
        return {"state": "yes" if kind == "boolean" else "unlimited", "value": None}
    if value == 0:
        return {"state": "no", "value": 0}
    return {"state": "yes", "value": None} if kind == "boolean" else {"state": "limit", "value": value}


def _price_usd(db: Session, plan_code: str) -> Optional[str]:
    rows = (db.query(BillingPriceCatalogItem)
            .filter(BillingPriceCatalogItem.component_type == plan_code,
                    BillingPriceCatalogItem.status == CatalogItemStatus.PUBLISHED.value,
                    BillingPriceCatalogItem.currency == "USD").all())
    return str(sum((r.unit_amount for r in rows))) if rows else None


def build_entitlement_matrix(db: Session) -> dict:
    flags_by_version: dict[int, dict[str, Optional[int]]] = {}
    all_keys: dict[str, Optional[str]] = {}
    for f in db.query(BillingEntitlementFlag).all():
        flags_by_version.setdefault(f.plan_version_id, {})[f.feature_key] = f.limit_value
    # C2/C3: legacy spellings (max_payroll_schedules) are the same entitlement as the canonical key.
    flags_by_version = {vid: feature_keys.canonical_flags(flags) for vid, flags in flags_by_version.items()}

    keys = []
    seen = set()
    from app.modules.billing import plan_limits
    for key, meta in feature_keys.ENTITLEMENT_REGISTRY.items():
        # mode = what happens when an organization goes past this limit today: off | warn | enforce
        keys.append({"key": key, **meta, "mode": plan_limits.plan_limit_mode(db, key)})
        seen.add(key)
    for flags in flags_by_version.values():            # keys seeded but not in the registry
        for key, value in flags.items():
            if key not in seen:
                seen.add(key)
                keys.append({"key": key, "label": _humanize(key), "enforced": None, "help": "",
                             "kind": "limit" if (value or 0) > 1 else "boolean"})
    kind_of = {k["key"]: k["kind"] for k in keys}

    plans = db.query(BillingPlan).all()
    plans.sort(key=lambda p: (LEGACY_ORDER.index(p.code) if p.code in LEGACY_ORDER else len(LEGACY_ORDER), p.code))

    columns = []
    codes_with_versions = set()
    for plan in plans:
        versions = (db.query(BillingPlanVersion).filter(BillingPlanVersion.plan_id == plan.id)
                    .order_by(BillingPlanVersion.version.desc()).all())
        current = next((v for v in versions if v.status == PlanVersionStatus.PUBLISHED.value), None)
        price = _price_usd(db, plan.code)
        pending_prices = [{"id": i.id, "currency": i.currency, "amount": str(i.unit_amount), "status": i.status,
                           "created_by_user_id": i.created_by_user_id}
                          for i in db.query(BillingPriceCatalogItem).filter(
                              BillingPriceCatalogItem.component_type == plan.code,
                              BillingPriceCatalogItem.status.in_([CatalogItemStatus.DRAFT.value,
                                                                  CatalogItemStatus.APPROVED.value])).all()]
        # C4: every LIVE price of this plan, one per currency, exactly as a Super Admin entered it (no conversion).
        published_prices = [{"id": i.id, "currency": i.currency, "amount": str(i.unit_amount)}
                            for i in db.query(BillingPriceCatalogItem).filter(
                                BillingPriceCatalogItem.component_type == plan.code,
                                BillingPriceCatalogItem.status == CatalogItemStatus.PUBLISHED.value)
                            .order_by(BillingPriceCatalogItem.currency).all()]
        for v in versions:
            codes_with_versions.add(plan.code)
            flags = flags_by_version.get(v.id, {})
            columns.append({
                "kind": "plan", "plan_id": plan.id, "plan_code": plan.code, "plan_name": plan.name,
                "plan_version_id": v.id, "version": v.version, "status": v.status,
                "is_current": current is not None and v.id == current.id,
                "published_at": v.published_at.isoformat() + "Z" if v.published_at else None,
                "monthly_price_usd": price,
                "created_by_user_id": v.created_by_user_id, "approved_by_user_id": v.approved_by_user_id,
                "published_by_user_id": v.published_by_user_id,
                "pending_prices": pending_prices,
                "published_prices": published_prices,
                "note": ENTERPRISE_NOTE if plan.code == "ENTERPRISE" else None,
                "cells": {k["key"]: cell_for(k["kind"], k["key"] in flags, flags.get(k["key"])) for k in keys},
            })
    if "ENTERPRISE" not in codes_with_versions:
        enterprise = next((p for p in plans if p.code == "ENTERPRISE"), None)
        columns.append({
            "kind": "order_form", "plan_id": enterprise.id if enterprise else None, "plan_code": "ENTERPRISE",
            "plan_name": enterprise.name if enterprise else "Enterprise", "plan_version_id": None, "version": None,
            "status": "ORDER_FORM", "is_current": False, "published_at": None, "monthly_price_usd": None,
            "note": ENTERPRISE_NOTE,
            "cells": {k["key"]: {"state": "na", "value": None} for k in keys},
        })
    return {"keys": keys, "columns": columns}
