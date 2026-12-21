"""
modules/billing/plan_catalog.py
--------------------------------
Read-mostly service functions over the plan catalog (billing_plans /
billing_plan_versions / billing_entitlement_flags) — blueprint §2/§3's
"what does a plan version grant" side, as opposed to entitlements.py's
"does this org's subscription grant it right now" enforcement side.

This module does not import from or modify payroll, organizations, auth, or
super_admin models — it only references their primary keys via ForeignKey
(inherited from models.py; this module itself has no such references).

Alongside the plan/version/flag catalog this module also owns the price-book
read side (billing_price_catalog_items): resolve_plan_price_items and friends
are the only place the app derives a plan's monthly price from the catalog.
"""

import re as _re
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import AlreadyExistsException, BadRequestException, NotFoundException
from app.modules.billing.models import (
    BillingCommercialAuditEvent,
    BillingEntitlementFlag,
    BillingPlan,
    BillingPlanVersion,
    BillingPriceCatalogItem,
    CatalogItemStatus,
    PlanVersionStatus,
)


def get_published_plan_version(db: Session, plan_code: str) -> Optional[BillingPlanVersion]:
    """Latest PUBLISHED version for a plan code (e.g. "PROFESSIONAL").

    "Latest" is by version number, not published_at — a higher version
    number is always the intended successor of a lower one for the same
    plan_id, per the version's own immutable-once-PUBLISHED contract.
    """
    code = plan_code.value if hasattr(plan_code, "value") else plan_code
    return (
        db.query(BillingPlanVersion)
        .join(BillingPlan, BillingPlanVersion.plan_id == BillingPlan.id)
        .filter(
            BillingPlan.code == code,
            BillingPlanVersion.status == PlanVersionStatus.PUBLISHED.value,
        )
        .order_by(BillingPlanVersion.version.desc())
        .first()
    )


def list_entitlement_flags(db: Session, plan_version_id: int) -> dict:
    """dict[feature_key, limit_value] for one plan version. limit_value is
    None for a boolean/unlimited flag (see BillingEntitlementFlag docstring)."""
    rows = (
        db.query(BillingEntitlementFlag)
        .filter(BillingEntitlementFlag.plan_version_id == plan_version_id)
        .all()
    )
    from app.modules.billing.feature_keys import canonical_flags

    return canonical_flags({row.feature_key: row.limit_value for row in rows})


def retire_plan_version(
    db: Session, plan_version_id: int, actor_user_id: int
) -> BillingPlanVersion:
    """Transition PUBLISHED -> RETIRED. Used when a corrected/successor
    version has been published for the same plan and the old version
    should stop being resolvable as "the" published version — get_published_
    plan_version already orders by version desc, so retiring the old row
    isn't required for correctness, only for keeping history honest (a
    RETIRED version is visibly no longer current, not silently superseded).
    Existing BillingSubscription rows are not affected by this call — moving
    them to a new plan_version_id is a separate, explicit migration step.
    """
    version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == plan_version_id).first()
    if version is None:
        raise NotFoundException("Plan version", plan_version_id)

    if version.status != PlanVersionStatus.PUBLISHED.value:
        raise BadRequestException(
            f"Plan version {plan_version_id} must be PUBLISHED before it can be "
            f"retired (current status: {version.status})."
        )

    version.status = PlanVersionStatus.RETIRED.value
    db.add(version)

    db.add(
        BillingCommercialAuditEvent(
            organization_id=None,
            actor_user_id=actor_user_id,
            event_type="PLAN_VERSION_RETIRED",
            payload={
                "plan_version_id": version.id,
                "plan_id": version.plan_id,
                "version": version.version,
            },
        )
    )
    db.commit()
    db.refresh(version)
    return version


def publish_plan_version(
    db: Session, plan_version_id: int, published_by_user_id: int, *, maker_checker: bool = False
) -> BillingPlanVersion:
    """Transition APPROVED -> PUBLISHED. One-way: there is no "unpublish" or
    edit-after-publish path anywhere in this module — a PUBLISHED version is
    immutable at the application layer for the rest of its life (see
    BillingPlanVersion's own docstring in models.py). Raises BadRequestException
    if the version is not currently APPROVED.
    """
    version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == plan_version_id).first()
    if version is None:
        raise NotFoundException("Plan version", plan_version_id)

    if version.status != PlanVersionStatus.APPROVED.value:
        raise BadRequestException(
            f"Plan version {plan_version_id} must be APPROVED before it can be "
            f"published (current status: {version.status})."
        )

    if maker_checker:
        _require_independent(version.created_by_user_id, published_by_user_id, "publish")
        version.published_by_user_id = published_by_user_id
    version.status = PlanVersionStatus.PUBLISHED.value
    version.published_at = datetime.utcnow()
    db.add(version)

    db.add(
        BillingCommercialAuditEvent(
            organization_id=None,  # plan versions are platform-level, not org-scoped
            actor_user_id=published_by_user_id,
            event_type="PLAN_VERSION_PUBLISHED",
            payload={
                "plan_version_id": version.id,
                "plan_id": version.plan_id,
                "version": version.version,
                "author_user_id": version.created_by_user_id,
                "approved_by_user_id": version.approved_by_user_id,
                "maker_checker": maker_checker,
            },
        )
    )

    db.commit()
    db.refresh(version)
    return version


# ── Super Admin CRUD (Prompt 3 — billing/admin_router.py) ────────────────
# Every write below records its own billing_commercial_audit_events row
# before committing, same audit-first discipline publish_plan_version above
# already follows, and the same modules/assist audit convention this task
# was asked to mirror.

PLAN_CODE_RE = _re.compile(r"^[A-Z0-9_]{2,30}$")
PLAN_CODE_MESSAGE = "Plan code must be 2-30 characters: capital letters A-Z, digits 0-9 and underscore only."


def validate_plan_code(code: str) -> str:
    """Return the code if valid, else raise. Lower-case is rejected, not fixed:
    the code is an identifier that appears in prices and subscriptions."""
    if not isinstance(code, str) or not PLAN_CODE_RE.match(code):
        raise BadRequestException(PLAN_CODE_MESSAGE)
    return code


def create_plan(db: Session, code: str, name: str, actor_user_id: int) -> BillingPlan:
    code_value = validate_plan_code(code.value if hasattr(code, "value") else code)
    if db.query(BillingPlan).filter(BillingPlan.code == code_value).first() is not None:
        raise AlreadyExistsException("Billing plan", "code")

    plan = BillingPlan(code=code_value, name=name)
    db.add(plan)
    db.flush()

    db.add(
        BillingCommercialAuditEvent(
            organization_id=None,
            actor_user_id=actor_user_id,
            event_type="PLAN_CREATED",
            payload={"plan_id": plan.id, "code": code_value, "name": name},
        )
    )
    db.commit()
    db.refresh(plan)
    return plan


def create_plan_version(
    db: Session,
    plan_id: int,
    feature_set: Optional[dict],
    scale_limits: Optional[dict],
    actor_user_id: int,
) -> BillingPlanVersion:
    """Create a new DRAFT version for `plan_id`. The version number is
    always server-assigned (latest existing + 1, or 1 for the first
    version) — see BillingPlanVersionCreateRequest's own docstring for why
    the client never supplies it."""
    plan = db.query(BillingPlan).filter(BillingPlan.id == plan_id).first()
    if plan is None:
        raise NotFoundException("Billing plan", plan_id)

    latest = (
        db.query(BillingPlanVersion)
        .filter(BillingPlanVersion.plan_id == plan_id)
        .order_by(BillingPlanVersion.version.desc())
        .first()
    )
    next_version = (latest.version + 1) if latest else 1

    version = BillingPlanVersion(
        plan_id=plan_id,
        version=next_version,
        status=PlanVersionStatus.DRAFT.value,
        feature_set=feature_set,
        scale_limits=scale_limits,
        created_by_user_id=actor_user_id,
    )
    db.add(version)
    db.flush()

    db.add(
        BillingCommercialAuditEvent(
            organization_id=None,
            actor_user_id=actor_user_id,
            event_type="PLAN_VERSION_CREATED",
            payload={"plan_version_id": version.id, "plan_id": plan_id, "version": next_version},
        )
    )
    db.commit()
    db.refresh(version)
    return version


def _require_independent(author_id: Optional[int], actor_user_id: int, action: str) -> None:
    """Maker-checker: the person acting must not be the version's author. An
    unknown author (legacy draft) cannot be proven independent, so it fails
    closed - recreate the version instead."""
    if author_id is None:
        raise BadRequestException(
            f"Cannot {action}: this version has no recorded author, so independent review cannot be shown. "
            "Create a new version and have a different person review it.")
    if author_id == actor_user_id:
        raise BadRequestException(
            f"You cannot {action} a version you authored. A different Super Admin must do this (maker-checker).")


def approve_plan_version(db: Session, plan_version_id: int, actor_user_id: int, *,
                         maker_checker: bool = False) -> BillingPlanVersion:
    """Transition DRAFT -> APPROVED. The other half of the lifecycle
    publish_plan_version doesn't cover — APPROVED is still editable at the
    application layer (only PUBLISHED is immutable), but no edit path is
    implemented anywhere in this task, so this function only flips status."""
    version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == plan_version_id).first()
    if version is None:
        raise NotFoundException("Plan version", plan_version_id)

    if version.status != PlanVersionStatus.DRAFT.value:
        raise BadRequestException(
            f"Plan version {plan_version_id} must be DRAFT before it can be "
            f"approved (current status: {version.status})."
        )

    if maker_checker:
        _require_independent(version.created_by_user_id, actor_user_id, "approve")
        version.approved_by_user_id = actor_user_id
        version.approved_at = datetime.utcnow()
    version.status = PlanVersionStatus.APPROVED.value
    db.add(version)

    db.add(
        BillingCommercialAuditEvent(
            organization_id=None,
            actor_user_id=actor_user_id,
            event_type="PLAN_VERSION_APPROVED",
            payload={
                "plan_version_id": version.id,
                "plan_id": version.plan_id,
                "version": version.version,
                "author_user_id": version.created_by_user_id,
                "maker_checker": maker_checker,
            },
        )
    )
    db.commit()
    db.refresh(version)
    return version


def add_entitlement_flag(
    db: Session,
    plan_version_id: int,
    feature_key: str,
    limit_value: Optional[int],
    actor_user_id: int,
) -> BillingEntitlementFlag:
    version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == plan_version_id).first()
    if version is None:
        raise NotFoundException("Plan version", plan_version_id)

    from app.modules.billing.feature_keys import canonical_key

    feature_key = canonical_key(feature_key)           # C2: one spelling per entitlement
    if version.status != PlanVersionStatus.DRAFT.value:
        # A4: only a DRAFT can change. PUBLISHED / RETIRED are history customers bought; APPROVED is already
        # checked by a second Super Admin, so editing it would skip the checker.
        raise BadRequestException(
            f"This plan version is {version.status} and cannot be changed — use "
            "Edit (new draft) to create a new version, which a second Super Admin approves."
        )

    exists = (
        db.query(BillingEntitlementFlag)
        .filter(
            BillingEntitlementFlag.plan_version_id == plan_version_id,
            BillingEntitlementFlag.feature_key == feature_key,
        )
        .first()
    )
    if exists is not None:
        raise AlreadyExistsException("Entitlement flag", "feature_key")

    flag = BillingEntitlementFlag(
        plan_version_id=plan_version_id, feature_key=feature_key, limit_value=limit_value
    )
    db.add(flag)
    db.flush()

    db.add(
        BillingCommercialAuditEvent(
            organization_id=None,
            actor_user_id=actor_user_id,
            event_type="ENTITLEMENT_FLAG_ADDED",
            payload={
                "plan_version_id": plan_version_id,
                "feature_key": feature_key,
                "limit_value": limit_value,
            },
        )
    )
    db.commit()
    db.refresh(flag)
    return flag


# ── Price catalog (BillingPriceCatalogItem) ────────────────────────────────
# billing_price_catalog_items has no plan_id column — the only stable
# discriminator is component_type, which must therefore equal the owning
# plan code for the flat monthly base price (e.g. "PROFESSIONAL").  The
# same vocabulary is shared by BillingSubscriptionItem.component_type for
# invoice-line rendering, but invoice lines live in a different table
# (BillingInvoiceLine) with their own _infer_component_type mapping.
#
# Future add-on components for the same plan use a suffixed value
# (e.g. "BUSINESS:BWM"), so resolve_plan_price_items always filters on
# the EXACT plan code first and callers that want a component breakdown
# can inspect the full list.


def resolve_plan_price_items(db: Session, plan_code: str):
    """PUBLISHED catalog items for one plan's monthly price.

    Returns a list ordered by id so the sum is deterministic.  Empty list
    when the plan has no PUBLISHED catalog item yet (a new plan before the
    seed script has run, or an intentionally unpriced plan).
    """
    code = plan_code.value if hasattr(plan_code, "value") else plan_code
    return (
        db.query(BillingPriceCatalogItem)
        .filter(
            BillingPriceCatalogItem.component_type == code,
            BillingPriceCatalogItem.status == CatalogItemStatus.PUBLISHED.value,
        )
        .order_by(BillingPriceCatalogItem.id)
        .all()
    )


def get_published_base_catalog_item(db: Session, plan_code: str) -> Optional[BillingPriceCatalogItem]:
    """The single base-price catalog item for a plan.

    Returns the lowest-id PUBLISHED row whose component_type matches the
    plan code exactly, None when the plan has no published price.  Used
    when wiring a BillingSubscriptionItem.unit_price_catalog_ref at
    checkout — only the base-price row is referenced; add-on rows
    (e.g. "BUSINESS:BWM") are not picked here.
    """
    code = plan_code.value if hasattr(plan_code, "value") else plan_code
    return (
        db.query(BillingPriceCatalogItem)
        .filter(
            BillingPriceCatalogItem.component_type == code,
            BillingPriceCatalogItem.status == CatalogItemStatus.PUBLISHED.value,
        )
        .order_by(BillingPriceCatalogItem.id)
        .first()
    )


def resolve_plan_monthly_price_usd(db: Session, plan_code: str) -> Decimal:
    """Sum of unit_amount (in dollars) across all PUBLISHED components of a
    plan.  Returns Decimal('0') when no catalog items exist."""
    items = resolve_plan_price_items(db, plan_code)
    return sum((item.unit_amount for item in items), Decimal("0.00"))


def resolve_plan_monthly_price_cents(db: Session, plan_code: str) -> Optional[int]:
    """Total monthly price in cents for a plan's published components, or
    None when the plan has NO published catalog item (a fail-closed
    signal — callers that must not invent a price raise instead of
    defaulting)."""
    items = resolve_plan_price_items(db, plan_code)
    if not items:
        return None
    total = sum((item.unit_amount for item in items), Decimal("0.00"))
    return int(round(total * Decimal("100")))


# ── Price changes (maker-checker, Batch A item 5) ────────────────────────
# Seeded prices (scripts/seed_price_catalog.py) predate this flow. Every
# change made through the API goes propose -> approve -> publish, each by a
# different person than the proposer. Published rows of one component are
# SUMMED by resolve_plan_price_items, so publishing a replacement retires the
# row it replaces in the same transaction. Existing plan versions keep the
# Stripe Price they already have (Stripe prices are immutable); a new price
# reaches customers through a new plan version.

_COMPONENT_RE = _re.compile(r"^[A-Z0-9_:]{2,50}$")


def _price_item(db: Session, item_id: int) -> BillingPriceCatalogItem:
    item = db.query(BillingPriceCatalogItem).filter(BillingPriceCatalogItem.id == item_id).first()
    if item is None:
        raise NotFoundException("Price item", item_id)
    return item


def propose_price_item(db: Session, *, component_type: str, currency: str, unit_amount, actor_user_id: int,
                       reason: str, replaces_item_id: Optional[int] = None,
                       catalog_version: Optional[str] = None) -> BillingPriceCatalogItem:
    component_type = (component_type or "").strip().upper()
    currency = (currency or "").strip().upper()
    if not _COMPONENT_RE.match(component_type):
        raise BadRequestException("Component must be 2-50 characters: A-Z, 0-9, _ or :.")
    if len(currency) != 3 or not currency.isalpha():
        raise BadRequestException("Currency must be a 3-letter code.")
    try:
        amount = Decimal(str(unit_amount))
    except Exception:  # noqa: BLE001
        raise BadRequestException("Price must be a number.")
    if amount <= 0 or amount != amount.quantize(Decimal("0.01")):
        raise BadRequestException("Price must be greater than zero with at most 2 decimals.")
    if len((reason or "").strip()) < 5:
        raise BadRequestException("Give a reason for the price change (at least 5 characters).")

    current = (
        db.query(BillingPriceCatalogItem)
        .filter(BillingPriceCatalogItem.component_type == component_type,
                BillingPriceCatalogItem.currency == currency,
                BillingPriceCatalogItem.status == CatalogItemStatus.PUBLISHED.value)
        .all()
    )
    if replaces_item_id is not None:
        old = _price_item(db, replaces_item_id)
        if old.status != CatalogItemStatus.PUBLISHED.value or old.component_type != component_type \
                or old.currency != currency:
            raise BadRequestException("The price being replaced must be a published price of the same component and currency.")
    elif current:
        raise BadRequestException(
            "A published price already exists for this component and currency. Choose it as the price to replace, "
            "otherwise both would be added together.")

    item = BillingPriceCatalogItem(
        catalog_version=catalog_version or datetime.utcnow().strftime("%Y-%m-%d"),
        component_type=component_type, currency=currency, unit_amount=amount,
        status=CatalogItemStatus.DRAFT.value, created_by_user_id=actor_user_id, replaces_item_id=replaces_item_id,
    )
    db.add(item)
    db.flush()
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="PRICE_ITEM_PROPOSED",
        payload={"price_item_id": item.id, "component_type": component_type, "currency": currency,
                 "unit_amount": str(amount), "replaces_item_id": replaces_item_id,
                 "previous_amount": str(old.unit_amount) if replaces_item_id is not None else None,
                 "reason": reason.strip()},
    ))
    db.commit()
    db.refresh(item)
    return item


def approve_price_item(db: Session, item_id: int, actor_user_id: int) -> BillingPriceCatalogItem:
    item = _price_item(db, item_id)
    if item.status != CatalogItemStatus.DRAFT.value:
        raise BadRequestException(f"Price item must be DRAFT to approve (current: {item.status}).")
    _require_independent(item.created_by_user_id, actor_user_id, "approve")
    item.status = CatalogItemStatus.APPROVED.value
    item.approved_by_user_id = actor_user_id
    item.approved_at = datetime.utcnow()
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="PRICE_ITEM_APPROVED",
        payload={"price_item_id": item.id, "author_user_id": item.created_by_user_id}))
    db.commit()
    db.refresh(item)
    return item


def publish_price_item(db: Session, item_id: int, actor_user_id: int) -> BillingPriceCatalogItem:
    item = _price_item(db, item_id)
    if item.status != CatalogItemStatus.APPROVED.value:
        raise BadRequestException(f"Price item must be APPROVED to publish (current: {item.status}).")
    _require_independent(item.created_by_user_id, actor_user_id, "publish")
    retired = None
    if item.replaces_item_id is not None:
        old = _price_item(db, item.replaces_item_id)
        if old.status != CatalogItemStatus.PUBLISHED.value:
            raise BadRequestException("The price this one replaces is no longer published; propose the change again.")
        old.status = CatalogItemStatus.RETIRED.value
        retired = old.id
    elif (db.query(BillingPriceCatalogItem)
            .filter(BillingPriceCatalogItem.component_type == item.component_type,
                    BillingPriceCatalogItem.currency == item.currency,
                    BillingPriceCatalogItem.status == CatalogItemStatus.PUBLISHED.value).count()):
        raise BadRequestException("Another price for this component was published meanwhile; propose the change again.")
    item.status = CatalogItemStatus.PUBLISHED.value
    item.published_by_user_id = actor_user_id
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="PRICE_ITEM_PUBLISHED",
        payload={"price_item_id": item.id, "component_type": item.component_type, "currency": item.currency,
                 "unit_amount": str(item.unit_amount), "retired_item_id": retired}))
    db.commit()
    db.refresh(item)
    return item


def list_price_items(db: Session):
    return db.query(BillingPriceCatalogItem).order_by(BillingPriceCatalogItem.id.desc()).all()


# ── Create plan (with price + limits), edit = new draft version, what changed ──

def _clean_flags(flags: Optional[dict], *, strict: bool = False) -> dict:
    """{feature_key: limit_value} where None = on / unlimited and 0 = off. Unknown keys are refused.

    strict (the Create-plan form and Edit-draft): NULL in the table means UNLIMITED, so an empty field must never
    save as unlimited by accident. Strict input says what it means: a limit is a whole number or "unlimited"; a
    feature is "on"/"off" (or true/false). null / "" / missing is refused."""
    from app.modules.billing.feature_keys import ENTITLEMENT_REGISTRY, canonical_key

    out = {}
    for key, value in (flags or {}).items():
        key = canonical_key(key)
        if key not in ENTITLEMENT_REGISTRY:
            raise BadRequestException(f"Unknown feature or limit: {key}.")
        if strict:
            kind = ENTITLEMENT_REGISTRY[key]["kind"]
            label = ENTITLEMENT_REGISTRY[key]["label"]
            if value is None or (isinstance(value, str) and not value.strip()):
                raise BadRequestException(
                    f"{label} is empty. Enter a number or choose Unlimited" if kind == "limit"
                    else f"{label} is empty. Choose On or Off.")
            if kind == "boolean":
                if value in (True, "on", "On", "ON"):
                    out[key] = None
                elif value in (False, "off", "Off", "OFF"):
                    out[key] = 0
                else:
                    raise BadRequestException(f"{label} must be On or Off.")
                continue
            if isinstance(value, str) and value.strip().lower() == "unlimited":
                out[key] = None
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise BadRequestException(f"{label} must be a whole number (0 or more) or Unlimited.")
            out[key] = value
            continue
        if value is None:
            out[key] = None
        elif isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise BadRequestException(f"'{key}' must be empty (unlimited / on), 0 (off) or a whole number.")
        else:
            out[key] = value
    return out


def create_plan_with_draft(db: Session, *, code: str, name: str, flags: Optional[dict], monthly_price,
                           currency: str, actor_user_id: int) -> dict:
    """The 'Create plan' form: the plan, its first DRAFT version with the chosen limits/features, and (when a
    price is given) a DRAFT price for a second admin to approve. Nothing is live until a different Super Admin
    approves and publishes the version and the price."""
    clean = _clean_flags(flags, strict=True)
    from app.modules.billing.feature_keys import ENTITLEMENT_REGISTRY
    missing = [m["label"] for k, m in ENTITLEMENT_REGISTRY.items() if k not in clean]
    if missing:                                         # C1: every limit and feature is required
        raise BadRequestException("Every limit and feature must be set. Missing: " + ", ".join(missing) + ".")
    # ONE transaction: the helpers below each commit, so for this call a commit only flushes; the single real commit
    # is at the end, and any failure rolls the plan, version, limits and price back together.
    real_commit = db.commit
    db.commit = db.flush
    try:
        plan = create_plan(db=db, code=code, name=name, actor_user_id=actor_user_id)
        version = create_plan_version(db, plan.id, {}, {}, actor_user_id)
        for key, value in clean.items():
            add_entitlement_flag(db, version.id, key, value, actor_user_id)
        price = None
        if monthly_price not in (None, ""):
            price = propose_price_item(db, component_type=plan.code, currency=currency or "USD", unit_amount=monthly_price,
                                       actor_user_id=actor_user_id, reason=f"Initial price for new plan {plan.code}")
    except BaseException:
        db.commit = real_commit
        db.rollback()
        raise
    db.commit = real_commit
    db.commit()
    db.refresh(version)
    return {"plan": plan, "version": version, "price": price}


def _flags_of(db: Session, version_id: int) -> dict:
    return {f.feature_key: f.limit_value for f in
            db.query(BillingEntitlementFlag).filter(BillingEntitlementFlag.plan_version_id == version_id).all()}


from app.modules.billing.feature_keys import canonical_flags  # noqa: E402


def clone_version(db: Session, plan_version_id: int, *, changes: Optional[dict], actor_user_id: int) -> BillingPlanVersion:
    """'Edit' a plan: a NEW draft version that starts as a copy of this one with `changes` applied (a PUBLISHED
    version is never edited). The author of the new version is the caller, so a different admin must approve it."""
    source = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == plan_version_id).first()
    if source is None:
        raise NotFoundException("Plan version", plan_version_id)
    clean = _clean_flags(changes, strict=True)           # an empty field is refused, never saved as unlimited
    flags = {**canonical_flags(_flags_of(db, source.id)), **clean}
    version = create_plan_version(db, source.plan_id, dict(source.feature_set or {}), dict(source.scale_limits or {}),
                                  actor_user_id)
    for key, value in flags.items():
        add_entitlement_flag(db, version.id, key, value, actor_user_id)
    return version


def diff_versions(db: Session, plan_version_id: int, against_id: Optional[int] = None) -> dict:
    """What changed in a version compared with another (default: the plan's previous version)."""
    from app.modules.billing.feature_keys import ENTITLEMENT_REGISTRY

    version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == plan_version_id).first()
    if version is None:
        raise NotFoundException("Plan version", plan_version_id)
    if against_id is None:
        previous = (db.query(BillingPlanVersion).filter(BillingPlanVersion.plan_id == version.plan_id,
                                                        BillingPlanVersion.version < version.version)
                    .order_by(BillingPlanVersion.version.desc()).first())
    else:
        previous = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == against_id).first()
        if previous is None:
            raise NotFoundException("Plan version", against_id)
    new_flags = _flags_of(db, version.id)
    old_flags = _flags_of(db, previous.id) if previous else {}
    changes = []
    for key in sorted(set(new_flags) | set(old_flags)):
        before = ("absent" if key not in old_flags else old_flags[key])
        after = ("absent" if key not in new_flags else new_flags[key])
        if before != after:
            meta = ENTITLEMENT_REGISTRY.get(key, {})
            changes.append({"key": key, "label": meta.get("label", key), "from": before, "to": after})
    return {"version": version.version, "plan_version_id": version.id,
            "compared_with": previous.version if previous else None, "changes": changes}
