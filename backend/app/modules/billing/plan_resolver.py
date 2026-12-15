"""
modules/billing/plan_resolver.py
----------------------------------
The single answer to "what is this organization on, right now, and what is
it going to be charged for?". Every page and API that shows a plan, price,
status or entitlement reads resolve_commercial_state() instead of deriving
its own from the subscription row.

Data model it reads (no hidden state):

    BillingSubscription.plan_version_id            effective plan (now)
    BillingSubscription.scheduled_plan_version_id  plan from the first charge
    BillingSubscription.status                     TRIALING / INCOMPLETE / ACTIVE / ...
    Organization.signup_*                          registration intent
    EnterpriseOrderForm                            negotiated limits (Enterprise)

Plan resolution matrix (the effective plan is what entitlement checks use -
entitlements._resolve_entitlement reads plan_version_id, which this module's
writers keep equal to the effective plan):

    path                   status       effective      scheduled      trial_end  next charge
    trial                  TRIALING     Core           chosen plan    yes        trial end (card) / none
    paid_immediately       ACTIVE       chosen plan    none           none       period end
    paid, payment failed   INCOMPLETE   Core           chosen plan    none       retry (none)
    enterprise_order_form  per contract per contract   none           none       per contract (none)
    trial expired (grace)  GRACE        Core           chosen plan    ended      none

Organizations created before this module keep what they had (a trial that
started on Professional keeps Professional until it ends - decision D1); for
them the scheduled plan and the sign-up path are inferred and flagged
`inferred: True` so the UI never presents a guess as a recorded fact.
"""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.modules.billing import plan_catalog
from app.modules.billing.models import (
    BillingAuthority,
    BillingCommercialAuditEvent,
    BillingEntitlementOverride,
    BillingPlan,
    BillingPlanVersion,
    BillingSubscription,
    EnterpriseOrderForm,
    SubscriptionStatus,
)

# The plan every trial and every not-yet-paid sign-up runs on.
TRIAL_EFFECTIVE_PLAN_CODE = settings.TRIAL_EFFECTIVE_PLAN_CODE

SIGNUP_PATH_TRIAL = "trial"
SIGNUP_PATH_PAID_IMMEDIATELY = "paid_immediately"
SIGNUP_PATH_ENTERPRISE = "enterprise_order_form"
SIGNUP_PATHS = (SIGNUP_PATH_TRIAL, SIGNUP_PATH_PAID_IMMEDIATELY, SIGNUP_PATH_ENTERPRISE)

# Self-service billing today: Stripe prices are monthly, in USD
# (billing/router.py _ensure_stripe_price).
SELF_SERVICE_BILLING_CYCLE = "MONTHLY"
SELF_SERVICE_CURRENCY = "USD"

# Resolved statuses (subscription status, with the trial stage folded in).
STATUS_NONE = "NONE"
STATUS_TRIALING = "TRIALING"
STATUS_GRACE = "GRACE"
STATUS_TRIAL_CLOSED = "TRIAL_CLOSED"

# Statuses whose effective plan is the Core stand-in and whose chosen plan
# is still only scheduled.
_PRE_CHARGE_STATUSES = (STATUS_TRIALING, STATUS_GRACE, STATUS_TRIAL_CLOSED, SubscriptionStatus.INCOMPLETE.value)


# ── Writers' helpers ─────────────────────────────────────────────────────

def trial_effective_version(db: Session, fallback: Optional[BillingPlanVersion]) -> tuple[Optional[BillingPlanVersion], bool]:
    """(version to run a trial / unpaid sign-up on, fell_back).

    Core's PUBLISHED version. When Core has no published version the caller's
    fallback (the chosen plan) is returned with fell_back=True; callers audit
    that, so a misconfigured catalog is visible instead of silently granting
    the bigger plan."""
    core = plan_catalog.get_published_plan_version(db, TRIAL_EFFECTIVE_PLAN_CODE)
    if core is not None:
        return core, False
    return fallback, True


def record_signup_path(org, path: str, plan_code: Optional[str] = None) -> None:
    """Record the commercial path an organization took, the FIRST time only:
    a trial that later pays stays a "trial" sign-up. Does not commit."""
    if org is None or path not in SIGNUP_PATHS:
        return
    if not org.signup_path:
        org.signup_path = path
        if plan_code and not org.signup_plan_code:
            org.signup_plan_code = plan_code
        if not org.signup_billing_cycle and path != SIGNUP_PATH_ENTERPRISE:
            org.signup_billing_cycle = SELF_SERVICE_BILLING_CYCLE
        if not org.signup_currency and path != SIGNUP_PATH_ENTERPRISE:
            org.signup_currency = SELF_SERVICE_CURRENCY
        if not org.signup_at:
            org.signup_at = datetime.utcnow()


# ── Reading ──────────────────────────────────────────────────────────────

def plan_ref(db: Session, plan_version_id: Optional[int]) -> Optional[dict]:
    """{code, name, plan_version_id, monthly_price, currency} for one plan
    version (any status - a subscription may sit on a since-retired one)."""
    if plan_version_id is None:
        return None
    version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == plan_version_id).first()
    if version is None:
        return None
    plan = db.query(BillingPlan).filter(BillingPlan.id == version.plan_id).first()
    if plan is None:
        return None
    items = plan_catalog.resolve_plan_price_items(db, plan.code)
    price = sum((i.unit_amount for i in items), Decimal("0.00")) if items else None
    currencies = sorted({i.currency for i in items if i.currency})
    return {
        "code": plan.code,
        "name": plan.name,
        "plan_version_id": version.id,
        "monthly_price": price,
        # One currency per plan in practice; None when the plan is unpriced.
        "currency": currencies[0] if currencies else None,
    }


def _published_ref(db: Session, plan_code: Optional[str]) -> Optional[dict]:
    if not plan_code:
        return None
    version = plan_catalog.get_published_plan_version(db, plan_code)
    return plan_ref(db, version.id) if version is not None else None


def _intended_plan_code(db: Session, organization_id: int) -> Optional[str]:
    event = (
        db.query(BillingCommercialAuditEvent)
        .filter(BillingCommercialAuditEvent.organization_id == organization_id,
                BillingCommercialAuditEvent.event_type == "TRIAL_SUBSCRIPTION_CREATED")
        .order_by(BillingCommercialAuditEvent.id.desc())
        .first()
    )
    code = (event.payload or {}).get("intended_plan_code") if event is not None else None
    return code or None


def _resolved_status(sub: Optional[BillingSubscription], order_form) -> str:
    from app.modules.billing.trial_lifecycle import (
        TRIAL_STAGE_CLOSED,
        TRIAL_STAGE_GRACE_READONLY,
        resolve_trial_stage,
    )

    if sub is None:
        return SubscriptionStatus.ACTIVE.value if order_form is not None else STATUS_NONE
    if sub.status == SubscriptionStatus.TRIALING.value:
        stage = resolve_trial_stage(sub)
        if stage == TRIAL_STAGE_GRACE_READONLY:
            return STATUS_GRACE
        if stage == TRIAL_STAGE_CLOSED:
            return STATUS_TRIAL_CLOSED
        return STATUS_TRIALING
    return sub.status


def _inferred_signup_path(sub: Optional[BillingSubscription], order_form) -> Optional[str]:
    if order_form is not None or (sub is not None and sub.billing_authority == BillingAuthority.ENTERPRISE_ORDER_FORM.value):
        return SIGNUP_PATH_ENTERPRISE
    if sub is None:
        return None
    if sub.status == SubscriptionStatus.TRIALING.value:
        return SIGNUP_PATH_TRIAL
    return SIGNUP_PATH_PAID_IMMEDIATELY if sub.stripe_subscription_id else None


def _live_overrides(db: Session, organization_id: int) -> dict:
    rows = (
        db.query(BillingEntitlementOverride)
        .filter(BillingEntitlementOverride.organization_id == organization_id,
                BillingEntitlementOverride.expires_at > datetime.utcnow())
        .order_by(BillingEntitlementOverride.created_at.asc())
        .all()
    )
    # Newest wins, matching entitlements._resolve_entitlement.
    return {row.feature_key: row.limit_value for row in rows}


def _live_overrides_by_org(db: Session, organization_ids: list[int], now: datetime) -> dict[int, dict]:
    if not organization_ids:
        return {}
    rows = (
        db.query(BillingEntitlementOverride)
        .filter(BillingEntitlementOverride.organization_id.in_(organization_ids),
                BillingEntitlementOverride.expires_at > now)
        .order_by(BillingEntitlementOverride.organization_id.asc(),
                  BillingEntitlementOverride.created_at.asc())
        .all()
    )
    out: dict[int, dict] = {oid: {} for oid in organization_ids}
    for row in rows:
        out.setdefault(row.organization_id, {})[row.feature_key] = row.limit_value
    return out


def _plan_ref_from(version: Optional[BillingPlanVersion], plan: Optional[BillingPlan],
                   price_amount, currency: Optional[str]) -> Optional[dict]:
    if version is None or plan is None:
        return None
    return {
        "code": plan.code,
        "name": plan.name,
        "plan_version_id": version.id,
        "monthly_price": price_amount,
        "currency": currency,
    }


def _price_info_for_plan_code(items_by_plan: dict[str, list]) -> tuple[Optional[Decimal], Optional[str]]:
    items = items_by_plan.get("", [])
    if not items:
        return None, None
    price = sum((i.unit_amount for i in items), Decimal("0.00"))
    currencies = sorted({i.currency for i in items if i.currency})
    return price, (currencies[0] if currencies else None)


def _build_plan_lookups(db: Session, version_ids: set[int], plan_codes: set[str]):
    from app.modules.billing.models import BillingPriceCatalogItem, CatalogItemStatus

    version_ids = {vid for vid in version_ids if vid is not None}
    versions = {}
    if version_ids:
        versions = {v.id: v for v in db.query(BillingPlanVersion).filter(BillingPlanVersion.id.in_(version_ids)).all()}
    plan_ids = {v.plan_id for v in versions.values()}
    plans = {p.id: p for p in db.query(BillingPlan).filter(BillingPlan.id.in_(plan_ids)).all()} if plan_ids else {}

    all_plan_codes = {p.code for p in plans.values() if p.code} | {c for c in plan_codes if c}
    items_by_plan: dict[str, list] = defaultdict(list)
    if all_plan_codes:
        for item in (db.query(BillingPriceCatalogItem)
                     .filter(BillingPriceCatalogItem.status == CatalogItemStatus.PUBLISHED.value,
                             BillingPriceCatalogItem.component_type.in_(all_plan_codes))
                     .order_by(BillingPriceCatalogItem.id)):
            items_by_plan[item.component_type].append(item)

    plan_by_code = {p.code: p for p in plans.values() if p.code}
    # Ensure requested plan codes also resolve if they are not in loaded plan set.
    missing_codes = [c for c in all_plan_codes if c not in plan_by_code]
    if missing_codes:
        for p in db.query(BillingPlan).filter(BillingPlan.code.in_(missing_codes)).all():
            plan_by_code[p.code] = p

    published_version_by_code: dict[str, BillingPlanVersion] = {}
    if all_plan_codes:
        published = (
            db.query(BillingPlanVersion)
            .join(BillingPlan, BillingPlan.id == BillingPlanVersion.plan_id)
            .filter(BillingPlan.code.in_(all_plan_codes),
                    BillingPlanVersion.status == "PUBLISHED")
            .all()
        )
        for v in published:
            p = plan_by_code.get(plans.get(v.plan_id).code if v.plan_id in plans else None)
            if p is None:
                p = db.query(BillingPlan).filter(BillingPlan.id == v.plan_id).first()
                if p is not None:
                    plan_by_code[p.code] = p
            if p is not None:
                published_version_by_code[p.code] = v
                versions.setdefault(v.id, v)

    def ref_for_version(vid):
        v = versions.get(vid)
        if v is None:
            return None
        p = plans.get(v.plan_id) or plan_by_code.get(next((code for code, plan in plan_by_code.items() if plan.id == v.plan_id), None))
        if p is None:
            p = db.query(BillingPlan).filter(BillingPlan.id == v.plan_id).first()
            if p is not None:
                plan_by_code[p.code] = p
                plans[p.id] = p
        items = items_by_plan.get(p.code, []) if p is not None else []
        price = sum((i.unit_amount for i in items), Decimal("0.00")) if items else None
        currencies = sorted({i.currency for i in items if i.currency}) if items else []
        return _plan_ref_from(v, p, price, currencies[0] if currencies else None)

    def ref_for_published_code(code):
        if not code:
            return None
        v = published_version_by_code.get(code)
        if v is None:
            v = plan_catalog.get_published_plan_version(db, code)
            if v is None:
                return None
            published_version_by_code[code] = v
            versions.setdefault(v.id, v)
        return ref_for_version(v.id)

    return ref_for_version, ref_for_published_code


def _intended_plan_codes_by_org(db: Session, organization_ids: list[int]) -> dict[int, Optional[str]]:
    if not organization_ids:
        return {}
    rows = (
        db.query(BillingCommercialAuditEvent)
        .filter(BillingCommercialAuditEvent.organization_id.in_(organization_ids),
                BillingCommercialAuditEvent.event_type == "TRIAL_SUBSCRIPTION_CREATED")
        .order_by(BillingCommercialAuditEvent.organization_id.asc(),
                  BillingCommercialAuditEvent.id.desc())
        .all()
    )
    out: dict[int, Optional[str]] = {}
    for event in rows:
        if event.organization_id in out:
            continue
        code = (event.payload or {}).get("intended_plan_code") if event is not None else None
        out[event.organization_id] = code or None
    return out


def _entitlements_for_versions(db: Session, version_ids: set[int]) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for vid in version_ids:
        if vid is None:
            continue
        out[vid] = plan_catalog.list_entitlement_flags(db, vid)
    return out


def _commercial_state_from_parts(*, organization_id: int, org, sub, order_form, status: str,
                                 ref_for_version, ref_for_published_code, intended_code,
                                 live_overrides: dict, entitlements_map: dict[int, dict],
                                 include_entitlements: bool) -> dict:
    is_enterprise = order_form is not None or (
        sub is not None and sub.billing_authority == BillingAuthority.ENTERPRISE_ORDER_FORM.value
    )
    has_card = bool(sub and sub.stripe_subscription_id)

    if is_enterprise:
        effective = {"code": "ENTERPRISE", "name": "Enterprise", "plan_version_id": None,
                     "monthly_price": None, "currency": None}
        entitlements = dict((order_form.negotiated_scale_limits or {}) if order_form else {})
    elif sub is not None:
        effective = ref_for_version(sub.plan_version_id)
        if include_entitlements:
            entitlements = dict(entitlements_map.get(sub.plan_version_id, {}) if sub.plan_version_id else {})
        else:
            entitlements = {}
    else:
        effective, entitlements = None, {}

    if include_entitlements and (sub is not None or order_form is not None):
        entitlements.update(live_overrides)
    elif not include_entitlements:
        entitlements = {}

    scheduled, scheduled_inferred = None, False
    if sub is not None and not is_enterprise and status in _PRE_CHARGE_STATUSES:
        if sub.scheduled_plan_version_id:
            scheduled = ref_for_version(sub.scheduled_plan_version_id)
        elif has_card:
            scheduled, scheduled_inferred = effective, True
        else:
            scheduled = ref_for_published_code(intended_code)
            scheduled_inferred = scheduled is not None

    is_trial = status in (STATUS_TRIALING, STATUS_GRACE, STATUS_TRIAL_CLOSED)
    trial_end = sub.current_period_end if (sub is not None and is_trial) else None
    cancel_scheduled = bool(sub and sub.cancel_requested_at)
    next_charge = None
    if sub is not None and has_card and not cancel_scheduled and status in (
        STATUS_TRIALING, SubscriptionStatus.ACTIVE.value, SubscriptionStatus.PAST_DUE.value
    ):
        next_charge = sub.current_period_end

    price_source = scheduled or effective
    stored_path = org.signup_path if org is not None else None
    inferred_path = None if stored_path else _inferred_signup_path(sub, order_form)

    out = {
        "organization_id": organization_id,
        "status": status,
        "subscription_status": sub.status if sub is not None else None,
        "is_trial": is_trial,
        "billing_authority": (sub.billing_authority if sub is not None
                              else (BillingAuthority.ENTERPRISE_ORDER_FORM.value if order_form else None)),
        "effective_plan": effective,
        "entitlements": entitlements,
        "scheduled_plan": scheduled,
        "scheduled_plan_inferred": scheduled_inferred,
        "scheduled_price": scheduled.get("monthly_price") if scheduled else None,
        "currency": (price_source or {}).get("currency") if price_source else None,
        "trial_end": trial_end,
        "next_charge_date": next_charge,
        "has_payment_method": has_card,
        "cancel_scheduled": cancel_scheduled,
        "signup_path": stored_path or inferred_path,
        "signup_path_inferred": not stored_path and inferred_path is not None,
        "signup_plan_code": org.signup_plan_code if org is not None else None,
        "signup_at": org.signup_at if org is not None else None,
    }
    if not include_entitlements:
        out["entitlements_included"] = False
    return out


def resolve_commercial_state(db: Session, organization_id: int, org=None) -> dict:
    """Everything a page needs about the org's commercial state:

        status, effective_plan, entitlements, scheduled_plan, scheduled_price,
        currency, trial_end, next_charge_date, signup_path (+ inferred flags),
        has_payment_method, billing_authority, is_trial, cancel_scheduled.

    Plans are dicts from plan_ref(). Read-only."""
    states = resolve_commercial_states(db, [organization_id], include_entitlements=True)
    state = states.get(organization_id)
    if state is not None:
        state.pop("entitlements_included", None)
        return state
    # Defensive fallback; should not happen for a real org id.
    from app.modules.organizations.models import Organization

    if org is None:
        org = db.query(Organization).filter(Organization.id == organization_id).first()
    return _commercial_state_from_parts(
        organization_id=organization_id, org=org, sub=None, order_form=None, status=STATUS_NONE,
        ref_for_version=lambda _vid: None, ref_for_published_code=lambda _code: None,
        intended_code=None, live_overrides={}, entitlements_map={}, include_entitlements=True,
    )


def resolve_commercial_states(db: Session, organization_ids: Optional[Iterable[int]] = None,
                              include_entitlements: bool = False) -> dict[int, dict]:
    """Same output as resolve_commercial_state for many orgs, in a fixed
    number of queries (organizations, subscriptions, order forms, plan
    versions+plans, published price items, live overrides, latest
    TRIAL_SUBSCRIPTION_CREATED event per org). None = every org."""
    from app.modules.organizations.models import Organization

    ids = None if organization_ids is None else [int(i) for i in organization_ids]
    if ids is not None and not ids:
        return {}

    org_q = db.query(Organization)
    sub_q = db.query(BillingSubscription)
    form_q = db.query(EnterpriseOrderForm)
    if ids is not None:
        org_q = org_q.filter(Organization.id.in_(ids))
        sub_q = sub_q.filter(BillingSubscription.organization_id.in_(ids))
        form_q = form_q.filter(EnterpriseOrderForm.organization_id.in_(ids))

    orgs = org_q.all()
    org_ids = [o.id for o in orgs]
    if not org_ids:
        return {}
    subs = {s.organization_id: s for s in sub_q.all()}
    order_forms = {f.organization_id: f for f in form_q.all()}

    needed_version_ids: set[int] = set()
    plan_codes: set[str] = set()
    intended_needed: list[int] = []
    for oid in org_ids:
        sub = subs.get(oid)
        if sub is not None:
            if sub.plan_version_id:
                needed_version_ids.add(sub.plan_version_id)
            if sub.scheduled_plan_version_id:
                needed_version_ids.add(sub.scheduled_plan_version_id)
            if not sub.stripe_subscription_id and sub.status in _PRE_CHARGE_STATUSES:
                intended_needed.append(oid)

    ref_for_version, ref_for_published_code = _build_plan_lookups(db, needed_version_ids, plan_codes)
    intended_codes = _intended_plan_codes_by_org(db, intended_needed)
    now = datetime.utcnow()
    overrides_by_org = _live_overrides_by_org(db, org_ids, now)

    entitlements_map: dict[int, dict] = {}
    if include_entitlements:
        ent_version_ids = set()
        for oid in org_ids:
            sub = subs.get(oid)
            form = order_forms.get(oid)
            is_enterprise = form is not None or (
                sub is not None and sub.billing_authority == BillingAuthority.ENTERPRISE_ORDER_FORM.value
            )
            if sub is not None and not is_enterprise and sub.plan_version_id:
                ent_version_ids.add(sub.plan_version_id)
        entitlements_map = _entitlements_for_versions(db, ent_version_ids)

    out: dict[int, dict] = {}
    for org in orgs:
        sub = subs.get(org.id)
        order_form = order_forms.get(org.id)
        status = _resolved_status(sub, order_form)
        out[org.id] = _commercial_state_from_parts(
            organization_id=org.id, org=org, sub=sub, order_form=order_form, status=status,
            ref_for_version=ref_for_version, ref_for_published_code=ref_for_published_code,
            intended_code=intended_codes.get(org.id), live_overrides=overrides_by_org.get(org.id, {}),
            entitlements_map=entitlements_map, include_entitlements=include_entitlements,
        )
    return out
