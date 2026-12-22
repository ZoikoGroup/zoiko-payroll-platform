"""
modules/billing/router.py
--------------------------
Tenant-facing billing endpoints — blueprint §7's minimal tenant-facing
read API plus Path 2 self-service paid checkout.

Mounted with prefix "/billing" (see main.py):

    GET  /billing/plans               → PUBLISHED plan versions + entitlement flags
    GET  /billing/my-subscription     → current org's subscription + entitlement flags
    GET  /billing/trial-status        → lightweight banner payload (null when none)
    GET  /billing/dunning-status      → lightweight payment-issue banner payload (null when none)
    POST /billing/my-subscription/billing-portal → Stripe Billing Portal URL (update payment method)
    GET  /billing/my-subscription/invoices                    → org's own invoices, newest first
    GET  /billing/my-subscription/invoice-explanation/{id}    → one invoice, per-employee breakdown
    POST /billing/checkout            → create a Stripe Checkout Session (PRODUCTION only)
    POST /billing/webhooks/stripe     → Stripe webhook handler (unauthenticated, signature-verified)

See billing/admin_router.py for the Super Admin CRUD surface.
"""

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import List, Optional

import stripe
from pydantic import BaseModel
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.core.dependencies import get_current_org_admin, get_current_user
from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.database import get_db
from app.modules.billing import card_status, entitlements, jurisdiction_entitlement, plan_catalog, plan_change, plan_resolver
from app.modules.billing import notifications as billing_notifications
from app.modules.billing.stripe_idempotency import idem_key, time_bucket
from app.modules.billing.models import (
    BillingAuthority,
    BillingCommercialAuditEvent,
    BillingPlan,
    BillingPlanVersion,
    BillingStripeEvent,
    BillingSubscription,
    PlanVersionStatus,
    SubscriptionStatus,
)
from app.modules.billing.schemas import (
    BillingCancelRequest,
    BillingCheckoutConfirmRequest,
    BillingCheckoutConfirmResponse,
    BillingCheckoutRequest,
    BillingCheckoutResponse,
    BillingStartTrialRequest,
    BillingStartTrialResponse,
    BillingMySubscriptionResponse,
    BillingPublishedPlanResponse,
    BillingTrialStatusResponse,
    BillingDunningStatusResponse,
    BillingPortalResponse,
)
from app.modules.payroll.engine.tax_resolver import get_jurisdiction_onboarding_block_reason

logger = logging.getLogger("zoiko_payroll.billing.router")

router = APIRouter(prefix="/billing", tags=["Billing"])

# Plan prices live ONLY in billing_price_catalog_items (see plan_catalog.py's
# price helpers + scripts/seed_price_catalog.py). No hardcoded amount may
# exist here — checkout and the plans list both resolve from the catalog.


# ── Read-only tenant endpoints ─────────────────────────────────────────────

@router.get("/plans", response_model=List[BillingPublishedPlanResponse])
def list_published_plans(
    db: Session = Depends(get_db),
):
    """One entry per plan (CORE/PROFESSIONAL/BUSINESS/ENTERPRISE) that
    currently has a PUBLISHED version. A plan with no PUBLISHED version yet
    (e.g. still DRAFT/APPROVED) is simply omitted, not returned as null/empty —
    there is nothing publishable to show a tenant for it yet.

    Deliberately unauthenticated (no get_current_user dependency): this is
    read-only, non-sensitive plan-catalog/pricing data — the same kind of
    thing a public pricing page shows — and RegisterPage.jsx's plan picker
    needs to render it before an account/JWT exists at all. PlanSelectionPage
    (post-login) keeps working unchanged; it just no longer requires the
    token this endpoint never actually used for anything but access control.
    """
    results = []
    for plan in db.query(BillingPlan).order_by(BillingPlan.id).all():
        version = plan_catalog.get_published_plan_version(db, plan.code)
        if version is None:
            continue
        price_items = plan_catalog.resolve_plan_price_items(db, plan.code)
        results.append(
            BillingPublishedPlanResponse(
                plan_id=plan.id,
                code=plan.code,
                name=plan.name,
                plan_version_id=version.id,
                version=version.version,
                published_at=version.published_at,
                feature_set=version.feature_set,
                scale_limits=version.scale_limits,
                entitlement_flags=plan_catalog.list_entitlement_flags(db, version.id),
                # Step 7 — monthly price is derived from the PUBLISHED
                # price catalog, never a hardcoded dict; components feed
                # the plan card's per-line breakdown on the frontend.
                monthly_price_usd=sum(
                    (i.unit_amount for i in price_items), Decimal("0.00")
                ),
                price_components=[
                    {
                        "component_type": item.component_type,
                        "currency": item.currency,
                        "unit_amount": item.unit_amount,
                    }
                    for item in price_items
                ],
            )
        )
    return results


@router.get("/my-subscription", response_model=BillingMySubscriptionResponse)
def get_my_subscription(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """The caller's own organization's subscription + resolved entitlement
    flags. 404 when the org has no subscription row at all — e.g. before
    any commercial relationship has been set up for it."""
    subscription = entitlements.get_active_subscription(db, current_user.organization_id)
    if subscription is None:
        raise NotFoundException("Subscription")

    rows = jurisdiction_entitlement.ensure_ledger(db, current_user.organization_id)
    db.commit()  # the read may have seeded or reconciled the country ledger

    # One resolver for plan / price / status / entitlements (plan_resolver.py).
    # plan_code / plan_name / monthly_price_usd describe the EFFECTIVE plan
    # (Core during a trial); the chosen plan is commercial_state.scheduled_plan.
    state = plan_resolver.resolve_commercial_state(db, current_user.organization_id)
    effective = state["effective_plan"] or {}
    flags = dict(state["entitlements"])
    if subscription.billing_authority == BillingAuthority.ENTERPRISE_ORDER_FORM.value:
        flags["plan_code"] = "ENTERPRISE"
    state["plan_change"] = plan_change.capability(db, current_user.organization_id, subscription)
    from app.modules.billing import plan_limits
    state["plan_limits"] = plan_limits.plan_limit_status(db, current_user.organization_id)
    return BillingMySubscriptionResponse(
        subscription=subscription,
        entitlement_flags=flags,
        plan_code=effective.get("code"),
        plan_name=effective.get("name"),
        monthly_price_usd=effective.get("monthly_price"),
        is_trial=state["is_trial"],
        has_payment_method=state["has_payment_method"],
        intended_plan_code=_intended_plan_code(db, current_user.organization_id),
        commercial_state=state,
        country_usage={
            "used": sum(1 for r in rows if r.status == jurisdiction_entitlement.ACTIVE),
            "limit": jurisdiction_entitlement.resolve_country_limit(db, current_user.organization_id),
            "countries": [
                {"code": r.country_code, "name": jurisdiction_entitlement.country_name(r.country_code),
                 "status": r.status, "isPrimary": bool(r.is_primary)}
                for r in rows
            ],
        },
    )


@router.get("/plan-change-impact", summary="What switching to a plan would do to this organization's countries")
def get_plan_change_impact(
    plan_code: str = Query(..., min_length=1, max_length=30),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """{planCode, newLimit, currentLimit, countries, keep, pause, restore,
    overLimitBy, blocked, removeCount, message}. blocked=true: the org has
    more active countries than that plan allows, so POST /billing/checkout
    refuses the change (409) until removeCount countries are removed; message
    says so. Nothing is ever paused (pause/restore are always empty).
    Read-only apart from seeding the org's ledger."""
    plan = db.query(BillingPlan).filter(BillingPlan.code == plan_code.upper()).first()
    if plan is None:
        raise NotFoundException("Billing Plan", plan_code)
    impact = jurisdiction_entitlement.plan_change_impact(db, current_user.organization_id, plan.code)
    db.commit()
    return impact


@router.get(
    "/trial-status",
    response_model=Optional[BillingTrialStatusResponse],
    summary="Lightweight subscription status for the trial banner",
)
def get_trial_status(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """The org's subscription fields the frontend trial banner needs (status
    + period bounds + plan code). Returns null rather than 404 when there is
    no subscription row — the banner should silently not render, not fail."""
    subscription = entitlements.get_active_subscription(db, current_user.organization_id)
    if subscription is None:
        return None

    state = plan_resolver.resolve_commercial_state(db, current_user.organization_id)
    return BillingTrialStatusResponse(
        status=subscription.status,
        current_period_start=subscription.current_period_start,
        current_period_end=subscription.current_period_end,
        plan_code=(state["effective_plan"] or {}).get("code"),
        scheduled_plan_code=(state["scheduled_plan"] or {}).get("code"),
        has_payment_method=state["has_payment_method"],
    )


def _intended_plan_code(db: Session, organization_id: int) -> Optional[str]:
    """The plan the admin chose before starting the no-card evaluation, as
    recorded on the TRIAL_SUBSCRIPTION_CREATED audit event (None if not
    recorded, e.g. the direct Professional-trial sign-up)."""
    event = (
        db.query(BillingCommercialAuditEvent)
        .filter(BillingCommercialAuditEvent.organization_id == organization_id,
                BillingCommercialAuditEvent.event_type == "TRIAL_SUBSCRIPTION_CREATED")
        .order_by(BillingCommercialAuditEvent.id.desc())
        .first()
    )
    code = (event.payload or {}).get("intended_plan_code") if event is not None else None
    return code or None


def _billing_environment() -> str:
    """Which deployment created a Stripe object. A Stripe account is often
    shared by several environments, and org ids collide across databases."""
    return (os.getenv("ENVIRONMENT") or os.getenv("APP_ENV") or "unspecified").strip().lower()


def _version_for_stripe_price(db: Session, price_id: Optional[str]) -> Optional[BillingPlanVersion]:
    """Plan version a Stripe price belongs to, resolved to that plan's
    CURRENT published version. Stripe subscriptions created before a plan's
    v2 migration still carry the v1 price; mapping straight to the price's
    own (now RETIRED) version silently moved customers back to v1 on every
    subscription update."""
    if not price_id:
        return None
    versions = db.query(BillingPlanVersion).filter(BillingPlanVersion.stripe_price_id == price_id).all()
    if not versions:
        return None
    published = [v for v in versions if v.status == PlanVersionStatus.PUBLISHED.value]
    if published:
        return max(published, key=lambda v: v.version)
    version = max(versions, key=lambda v: v.version)
    plan = db.query(BillingPlan).filter(BillingPlan.id == version.plan_id).first()
    if plan is not None:
        current = plan_catalog.get_published_plan_version(db, plan.code)
        if current is not None:
            return current
    return version


@router.get(
    "/dunning-status",
    response_model=Optional[BillingDunningStatusResponse],
    summary="Lightweight dunning status for the payment-issue banner",
)
def get_dunning_status(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Step 4 / blocker #17 — the org's own BillingDunningState, so the
    tenant-facing banner can state plainly what's restricted right now.
    Returns null (no row, or SUPER_ADMIN with no organization_id at all)
    rather than 404 — the banner should silently not render, not error."""
    from app.modules.billing.models import BillingDunningState

    if current_user.organization_id is None:
        return None

    state = (
        db.query(BillingDunningState)
        .filter(BillingDunningState.organization_id == current_user.organization_id)
        .first()
    )
    if state is None:
        return None

    return BillingDunningStatusResponse(
        stage=state.stage,
        entered_at=state.entered_at,
        in_flight_run_guard=state.in_flight_run_guard,
    )


@router.post(
    "/my-subscription/billing-portal",
    response_model=BillingPortalResponse,
    summary="Create a Stripe Billing Portal session to update payment method",
)
def create_billing_portal_session(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_org_admin),
):
    """Step 4 — the dunning banner's "update payment method" CTA. No
    stripe_customer_id is persisted anywhere in this codebase today
    (checkout creates an implicit Stripe Customer per session); the
    subscription's own stripe_subscription_id is the only durable link
    back to it, so it's looked up live rather than adding a new column
    just for this."""
    subscription = entitlements.get_active_subscription(db, current_user.organization_id)
    if subscription is None or not subscription.stripe_subscription_id:
        raise BadRequestException("No Stripe subscription on file for this organization.")

    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        stripe_sub = stripe.Subscription.retrieve(subscription.stripe_subscription_id)
        portal_session = stripe.billing_portal.Session.create(
            customer=stripe_sub.customer,
            return_url=f"{settings.FRONTEND_URL}/organization-admin/subscription",
            idempotency_key=idem_key("portal", subscription.stripe_subscription_id, time_bucket(2)),
        )
    except stripe.error.StripeError as e:
        raise BadRequestException(f"Stripe billing portal error: {str(e)}")

    return BillingPortalResponse(portal_url=portal_session.url)


def _ensure_stripe_price(db: Session, version: BillingPlanVersion, plan: BillingPlan) -> str:
    """Ensure version has a stripe_price_id; create product and price on-the-fly if missing."""
    if version.stripe_price_id:
        return version.stripe_price_id

    if not settings.STRIPE_SECRET_KEY:
        raise BadRequestException("Stripe is not configured. STRIPE_SECRET_KEY is missing.")

    # Step 7 — the amount comes from the PUBLISHED price catalog. No
    # hardcoded fallback exists: a plan without a published price has no
    # defensible amount to charge, so checkout fails closed instead of
    # inventing one.
    amount = plan_catalog.resolve_plan_monthly_price_cents(db, plan.code)
    if amount is None:
        raise BadRequestException(
            f"No published price exists in the catalog for plan {plan.code}. "
            "Run scripts/seed_price_catalog.py (or publish a price) before offering checkout."
        )
    # What the customer sees on Stripe Checkout and on the invoice line is the Product name: the plan's own name
    # ("Core"), never the internal plan-version suffix ("Core v2"). The version stays in the Product's metadata.
    product_name = plan.name

    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        # Deterministic per (version, amount): a retry or concurrent checkout
        # gets the SAME Product/Price back instead of minting duplicates.
        product = stripe.Product.create(
            name=product_name,
            metadata={"plan_code": plan.code, "plan_version_id": str(version.id), "plan_version": str(version.version)},
            idempotency_key=idem_key("product", version.id, product_name),
        )
        price = stripe.Price.create(
            product=product.id,
            unit_amount=amount,
            currency="usd",
            recurring={"interval": "month"},
            idempotency_key=idem_key("price", version.id, amount, "usd", "month"),
        )
        version.stripe_price_id = price.id
        db.commit()
        db.refresh(version)
        return price.id
    except stripe.error.StripeError as e:
        raise BadRequestException(f"Failed to create Stripe price for plan: {str(e)}")


# ── Self-service checkout (Path 2) ─────────────────────────────────────────

def _missing_checkout_config() -> list[str]:
    return [
        name for name, value in [
            ("STRIPE_SECRET_KEY", settings.STRIPE_SECRET_KEY),
            ("STRIPE_CHECKOUT_SUCCESS_URL", settings.STRIPE_CHECKOUT_SUCCESS_URL),
            ("STRIPE_CHECKOUT_CANCEL_URL", settings.STRIPE_CHECKOUT_CANCEL_URL),
        ] if not value
    ]


def _require_checkout_config() -> None:
    """Fail closed with a clear, actionable message before any Stripe call,
    instead of letting an empty STRIPE_SECRET_KEY surface as an opaque
    Stripe SDK auth error, or an empty success_url/cancel_url get sent to
    Stripe as-is — which can leave a customer stranded after paying with no
    way back into the app. Shared by both callers of this endpoint: a fresh
    NON_CHARGEABLE org's first checkout, and an EVALUATION org converting
    via TrialBanner -> /billing/plans -> here."""
    missing = _missing_checkout_config()
    if missing:
        raise BadRequestException(
            f"Checkout is not configured: missing {', '.join(missing)}. "
            "Set these environment variables before offering checkout."
        )


def _checkout_success_url() -> str:
    """STRIPE_CHECKOUT_SUCCESS_URL with Stripe's {CHECKOUT_SESSION_ID}
    template appended, so the success page can confirm the session itself
    (POST /billing/checkout/confirm) instead of depending solely on the
    webhook. Left alone when the configured URL already carries it."""
    url = settings.STRIPE_CHECKOUT_SUCCESS_URL
    if "{CHECKOUT_SESSION_ID}" in url:
        return url
    return f"{url}{'&' if '?' in url else '?'}session_id={{CHECKOUT_SESSION_ID}}"


@router.post("/checkout", response_model=BillingCheckoutResponse)
def create_checkout_session(
    body: BillingCheckoutRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_org_admin),
):
    """Create a Stripe Checkout Session for the caller's organization.

    Allows both EVALUATION (trial) workspaces upgrading to paid PRODUCTION
    and active PRODUCTION workspaces subscribing or renewing.
    """
    from app.modules.organizations.models import Organization

    _require_checkout_config()

    organization_id = current_user.organization_id
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", organization_id)

    # §12 — an Enterprise-governed org (or any org whose commercial route
    # already disagrees with STANDALONE) must never be allowed into
    # self-service checkout at all; that would silently overlap two
    # commercial routes. Checked unconditionally, before the auto-promotion
    # below, since an already-COMMERCIAL_ACTIVE Enterprise org would
    # otherwise sail straight through the is_billable() check further down.
    plan_change.refuse_contract_org(db, organization_id, entitlements.get_active_subscription(db, organization_id),
                                    actor_user_id=current_user.id)
    entitlements.assert_no_overlapping_billable_ownership(db, organization_id, BillingAuthority.STANDALONE.value)

    # Part 1 (§A1) — a NON_CHARGEABLE org attempting its first self-service
    # checkout is exactly how a STANDALONE org is supposed to become
    # billable, so auto-promote here rather than gating on a state nothing
    # has set yet (checkout.session.completed re-affirms this idempotently
    # below; this is the actual first flip).
    if org.billing_classification == "NON_CHARGEABLE":
        org.billing_classification = "COMMERCIAL_ACTIVE"
        org.charge_enabled = True
        entitlements.resolve_commercial_route(db, org, BillingAuthority.STANDALONE.value)
        db.commit()

    if not entitlements.is_billable(org):
        raise ForbiddenException(
            "This organization is not eligible for billing "
            f"(billing_classification={org.billing_classification})."
        )

    # Check 1: Plan must exist and have a published version
    plan = db.query(BillingPlan).filter(BillingPlan.code == body.plan_code).first()
    if plan is None:
        raise NotFoundException("Billing Plan", body.plan_code)

    version = plan_catalog.get_published_plan_version(db, body.plan_code)
    if version is None:
        raise NotFoundException("Published Plan Version for code", body.plan_code)

    # Country limit: a plan with fewer countries than the org has ACTIVE is
    # refused (409) — the org removes countries first. Org Admins cannot
    # override it. Checked before any Stripe call, for an in-place plan
    # change and a new checkout alike.
    impact = jurisdiction_entitlement.plan_change_impact(db, organization_id, plan.code)
    jurisdiction_entitlement.guard_country_downgrade(
        db, organization_id, impact["newLimit"], plan.name, source="org_admin_plan_change",
        actor_user_id=current_user.id,
    )

    # Ensure Stripe price exists (creates on-the-fly if missing)
    stripe_price_id = _ensure_stripe_price(db, version, plan)

    # Check 2: Jurisdiction onboarding block check
    block_reason = get_jurisdiction_onboarding_block_reason(db, org.country)
    if block_reason:
        raise BadRequestException(
            f"Paid plans aren't available yet for organizations registered in {org.country or 'your country'} — "
            f"Zoiko is still completing that country's statutory set-up. Contact support to be notified when "
            f"it's ready. ({block_reason})"
        )

    # Check 3: an org already on an ACTIVE paid subscription changes plan
    # in place (no second subscription, no second checkout); choosing the
    # plan it is already on is refused rather than opening a duplicate.
    # A TRIALING subscription that already has a Stripe subscription (a paid
    # plan whose first charge is deferred) is the same case: opening a second
    # Checkout would create a second Stripe subscription, and the webhook
    # would overwrite the first one's id locally while Stripe still bills it.
    active_sub = entitlements.get_active_subscription(db, organization_id)
    has_stripe_sub = bool(active_sub and active_sub.stripe_subscription_id)
    if active_sub is not None and has_stripe_sub and active_sub.status == SubscriptionStatus.PAST_DUE.value:
        # An overdue subscription must not open a second Stripe subscription or change plan: the open invoice is paid first.
        plan_change.record(db, organization_id, current_user.id, plan_change.EV_REFUSED, {"reason": "PAYMENT_OVERDUE"})
        db.commit()
        raise plan_change.PlanChangeRefused(
            "PAYMENT_OVERDUE", "Pay your overdue invoice (Manage Payment Method) before changing plan.")
    if active_sub and active_sub.plan_version_id and (
        active_sub.status == SubscriptionStatus.ACTIVE.value
        or (active_sub.status == SubscriptionStatus.TRIALING.value and has_stripe_sub)
    ):
        # During a card-on-file trial the plan the org "is on" for this
        # purpose is the one it will be charged for (the scheduled plan).
        compare_version_id = active_sub.plan_version_id
        if active_sub.status == SubscriptionStatus.TRIALING.value and active_sub.scheduled_plan_version_id:
            compare_version_id = active_sub.scheduled_plan_version_id
        sub_plan_version = (
            db.query(BillingPlanVersion)
            .filter(BillingPlanVersion.id == compare_version_id)
            .first()
        )
        if sub_plan_version and sub_plan_version.plan_id == plan.id:
            raise BadRequestException(f"Your organization is already on the {plan.name} plan.")
        if sub_plan_version:
            if not active_sub.stripe_subscription_id:
                raise ForbiddenException(
                    "This organization's subscription isn't managed through Stripe self-service. "
                    "Contact support to change plans."
                )
            return _change_subscription_plan(db, org, active_sub, plan, version, stripe_price_id,
                                             actor_user_id=current_user.id, impact=impact)

    # Nonce prevents duplicate Checkout Sessions from double-clicks
    # Deterministic (was uuid4 per call, which made the key useless): a
    # double-click within the window returns the same Checkout Session.
    idempotency_key = idem_key("checkout", organization_id, version.id, stripe_price_id,
                               time_bucket(5))

    # Part 2 — Service Commencement Date is the ONLY trigger for recurring
    # charges, never "checkout completed". Carried through Stripe metadata so
    # the checkout.session.completed webhook (which is where
    # Organization.service_commencement_at is actually SET — see
    # stripe_webhook below) can read it back.
    #
    # A paid sign-up is charged NOW and is never a trial. The only deferred
    # first charge is an organization already in a free (no-card) trial that
    # chooses its plan: it keeps the remaining trial days and is first
    # charged when the trial ends. body.service_commencement_at is ignored
    # (older clients sent now + 30 days for every paid plan, which is what
    # turned paid sign-ups into trials).
    if body.service_commencement_at is not None:
        logger.info("[checkout] org %s: ignoring client service_commencement_at=%s",
                    organization_id, body.service_commencement_at)
    commencement = None
    if (active_sub is not None and not has_stripe_sub
            and active_sub.status == SubscriptionStatus.TRIALING.value and active_sub.current_period_end):
        commencement = active_sub.current_period_end
    commencement = commencement or datetime.utcnow()
    # Normalize to naive-UTC, this codebase's datetime.utcnow()-based
    # convention throughout — a browser-originated request always sends a
    # timezone-AWARE ISO string (JS Date.toISOString() always appends "Z"),
    # which Pydantic parses as tz-aware, while the comparison below is
    # naive; mixing the two raises TypeError. Without this normalization,
    # PlanReviewPage's checkout call fails outright.
    if commencement.tzinfo is not None:
        commencement = commencement.astimezone(timezone.utc).replace(tzinfo=None)

    session_kwargs = dict(
        mode="subscription",
        client_reference_id=str(organization_id),
        # Prefill Stripe's email field with the admin who is subscribing.
        customer_email=getattr(current_user, "email", None) or None,
        line_items=[{
            "price": stripe_price_id,
            "quantity": 1,
        }],
        metadata={
            "organization_id": str(organization_id),
            "organization_code": org.organization_code or "",
            "zp_environment": _billing_environment(),
            "plan_version_id": str(version.id),
            "service_commencement_at": commencement.isoformat(),
        },
        success_url=_checkout_success_url(),
        cancel_url=settings.STRIPE_CHECKOUT_CANCEL_URL,
        idempotency_key=idempotency_key,
        # Part 5 — jurisdiction-aware SaaS indirect tax (sales tax/VAT on
        # the Zoiko invoice itself), delegated entirely to Stripe Tax
        # rather than hand-rolling a rate table. This is Zoiko-subscription
        # tax only — see BillingInvoice.tax_amount's own docstring for why
        # this must never be conflated with payroll tax.
        tax_id_collection={"enabled": True},
        billing_address_collection="required",
    )
    if settings.STRIPE_AUTOMATIC_TAX_ENABLED:
        session_kwargs["automatic_tax"] = {"enabled": True}

    # Stripe rejects a trial_end that isn't strictly in the future — only
    # set one for a genuinely negotiated delayed start, and let an
    # immediate/near-immediate commencement use Stripe's own default (bill
    # now) rather than risk a rejected value a few seconds in the past.
    if commencement > datetime.utcnow() + timedelta(minutes=5):
        # commencement is naive-UTC at this point (normalized above) — a
        # bare .timestamp() on a naive datetime is interpreted as LOCAL
        # time by Python, silently shifting this by the server's own UTC
        # offset (confirmed: off by 5.5h on a server in IST). Attaching UTC
        # tzinfo explicitly before converting is what actually makes this
        # the UTC epoch Stripe expects.
        #
        # trial_end, NOT billing_cycle_anchor — confirmed live that
        # billing_cycle_anchor alone does NOT defer the charge: Stripe
        # still generates and pays a prorated invoice immediately
        # (invoice.paid fired the same second as checkout.session.completed
        # in testing, not commencement days later). trial_end is Stripe's
        # actual "genuinely charge nothing until this date" mechanism —
        # the subscription is real, but stays status=trialing on Stripe's
        # own side until trial_end, matching exactly what "you won't be
        # charged until X" and this app's own EVALUATION-until-paid webhook
        # logic both need to be true, not just displayed.
        trial_end_epoch = int(commencement.replace(tzinfo=timezone.utc).timestamp())
        session_kwargs["subscription_data"] = {"trial_end": trial_end_epoch}

    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        session = stripe.checkout.Session.create(**session_kwargs)
    except stripe.error.StripeError as e:
        raise BadRequestException(f"Stripe Checkout error: {str(e)}")

    return BillingCheckoutResponse(checkout_url=session.url)


@router.post("/checkout/confirm", response_model=BillingCheckoutConfirmResponse)
def confirm_checkout_session(
    body: BillingCheckoutConfirmRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_org_admin),
):
    """Reconcile a just-paid Checkout Session from the success page.

    Stripe's redirect and its checkout.session.completed webhook race, and
    the webhook may never reach this environment at all (missing/incorrect
    endpoint or signing secret, a shared Stripe account forwarding to another
    environment). Before this endpoint, either case left the customer on
    "Payment successful" while the platform said "No active subscription".

    The session is read back from Stripe with the server's own secret key —
    the browser's session_id is only a lookup handle, never trusted for
    status — and must belong to the caller's organization, be complete and
    paid (or need no payment, for a deferred-commencement checkout). Then the
    same idempotent handler the webhook uses applies it.
    """
    from sqlalchemy.exc import IntegrityError
    from app.modules.organizations.models import Organization

    if not settings.STRIPE_SECRET_KEY:
        raise BadRequestException("Checkout is not configured: missing STRIPE_SECRET_KEY.")
    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        session = stripe.checkout.Session.retrieve(body.session_id)
    except stripe.error.InvalidRequestError:
        raise NotFoundException("Checkout session", body.session_id)
    except stripe.error.StripeError as e:
        raise BadRequestException(f"Could not verify the checkout with Stripe: {str(e)}")

    data = session.to_dict() if hasattr(session, "to_dict") else dict(session)
    metadata = data.get("metadata") or {}
    org_id_str = metadata.get("organization_id")
    version_id_str = metadata.get("plan_version_id")

    if not org_id_str or str(current_user.organization_id) != str(org_id_str):
        raise ForbiddenException("This checkout belongs to a different organization.")
    if data.get("mode") != "subscription" or not data.get("subscription"):
        raise BadRequestException("This checkout did not create a subscription.")
    if data.get("status") != "complete" or data.get("payment_status") not in ("paid", "no_payment_required"):
        raise BadRequestException(
            "Stripe has not completed this payment yet "
            f"(status={data.get('status')}, payment_status={data.get('payment_status')}). "
            "Your subscription activates as soon as Stripe confirms it."
        )
    if not version_id_str or not _webhook_target_exists(db, org_id_str, version_id_str):
        raise NotFoundException("Plan version for checkout", version_id_str)

    try:
        sub = _apply_checkout_session_completed(
            db, int(org_id_str), int(version_id_str), data, stripe_event_id=None, source="success_page",
        )
    except IntegrityError:
        # The webhook created the row concurrently — its result stands.
        db.rollback()
        sub = entitlements.get_active_subscription(db, current_user.organization_id)
        if sub is None:
            raise

    # The invoice ledger and the payment emails used to come ONLY from the
    # invoice.paid webhook — an environment the webhook never reaches got
    # neither. Reconcile the subscription's first invoice here too
    # (idempotent with the webhook: same invoice row guard, same email keys).
    _reconcile_latest_paid_invoice(db, sub)

    org = db.query(Organization).filter(Organization.id == current_user.organization_id).first()
    # The plan just paid for: the scheduled plan while the first charge is
    # still deferred (trial), otherwise the effective plan.
    chosen = plan_resolver.plan_ref(db, sub.scheduled_plan_version_id or sub.plan_version_id)
    deferred = sub.status == SubscriptionStatus.TRIALING.value
    return BillingCheckoutConfirmResponse(
        status=sub.status,
        workspace_type=(org.workspace_type if org else None) or "PRODUCTION",
        plan_code=chosen["code"] if chosen else None,
        deferred=deferred,
        trial_ends_at=(sub.current_period_end if deferred else None),
    )


@router.post("/start-trial", response_model=BillingStartTrialResponse)
def start_trial(
    body: Optional[BillingStartTrialRequest] = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_org_admin),
):
    """Start the caller's already-registered org on a 30-day free trial — no
    Stripe, no card. Reached from PlanReviewPage.jsx's "Start free trial"
    button (Core and Professional review pages; Business buyers pay
    directly).

    The trial runs on CORE (the effective plan, its entitlements and limits)
    and the plan the admin chose is the SCHEDULED plan — it takes over when
    they add a card and the first charge succeeds (plan_resolver.py). If
    Core has no published version the chosen plan (or Professional) is used
    instead and TRIAL_CORE_PLAN_UNAVAILABLE is audited.

    Idempotent: an org already in EVALUATION is a no-op success (a second
    click/page reload must not error). An org that already has ANY
    BillingSubscription (trialing, active, or otherwise) is refused — this
    must never overwrite an existing commercial relationship.
    """
    from app.modules.organizations.models import Organization

    organization_id = current_user.organization_id
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", organization_id)

    existing_sub = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.organization_id == organization_id)
        .first()
    )

    if org.workspace_type == "EVALUATION" and existing_sub is not None:
        return BillingStartTrialResponse(
            workspace_type=org.workspace_type,
            trial_ends_at=existing_sub.current_period_end,
        )

    if existing_sub is not None:
        raise ForbiddenException(
            "This organization already has a commercial relationship — trial conversion is not available."
        )

    intended_plan_code = None
    if body is not None and body.plan_code:
        candidate = body.plan_code.strip().upper()
        if db.query(BillingPlan.id).filter(BillingPlan.code == candidate).first() is not None:
            intended_plan_code = candidate

    # Scheduled plan: the one chosen (published), else Professional (the
    # trial's historical product).
    professional_version = plan_catalog.get_published_plan_version(db, settings.TRIAL_TARGET_PLAN_CODE)
    scheduled_version = (
        plan_catalog.get_published_plan_version(db, intended_plan_code) if intended_plan_code else None
    ) or professional_version
    # Without a published Core the trial falls back to Professional (the
    # historical trial product) - never to a bigger chosen plan.
    plan_version, core_missing = plan_resolver.trial_effective_version(db, professional_version or scheduled_version)
    if plan_version is None:
        raise BadRequestException(
            "Free trials are not available yet — please try again later."
        )
    effective_ref = plan_resolver.plan_ref(db, plan_version.id) or {}
    scheduled_ref = plan_resolver.plan_ref(db, scheduled_version.id) if scheduled_version else None

    org.workspace_type = "EVALUATION"
    org.billing_onboarding_status = "TRIALING"
    plan_resolver.record_signup_path(org, plan_resolver.SIGNUP_PATH_TRIAL,
                                     (scheduled_ref or {}).get("code") or intended_plan_code)

    trial_start = datetime.utcnow()
    trial_end = trial_start + timedelta(days=30)
    subscription = BillingSubscription(
        organization_id=org.id,
        plan_version_id=plan_version.id,
        scheduled_plan_version_id=(
            scheduled_version.id if scheduled_version is not None and scheduled_version.id != plan_version.id else None
        ),
        billing_authority=BillingAuthority.STANDALONE.value,
        status=SubscriptionStatus.TRIALING.value,
        current_period_start=trial_start,
        current_period_end=trial_end,
    )
    db.add(subscription)
    db.add(
        BillingCommercialAuditEvent(
            organization_id=org.id,
            actor_user_id=current_user.id,
            event_type="TRIAL_SUBSCRIPTION_CREATED",
            payload={
                "plan_code": effective_ref.get("code"),
                "plan_version_id": plan_version.id,
                "scheduled_plan_code": (scheduled_ref or {}).get("code"),
                "scheduled_plan_version_id": scheduled_version.id if scheduled_version else None,
                "trial_days": 30,
                "current_period_end": trial_end.isoformat(),
                "source": "plan_review_page",
                "intended_plan_code": intended_plan_code,
            },
        )
    )
    if core_missing:
        db.add(BillingCommercialAuditEvent(
            organization_id=org.id, actor_user_id=current_user.id,
            event_type="TRIAL_CORE_PLAN_UNAVAILABLE",
            payload={"used_plan_version_id": plan_version.id, "source": "plan_review_page"},
        ))
        logger.warning("[start-trial] org %s: no published CORE version; trial runs on plan version %s",
                       org.organization_code, plan_version.id)
    db.commit()

    logger.info("Org %s started a trial via PlanReviewPage by %s", org.organization_code, current_user.email)

    return BillingStartTrialResponse(
        workspace_type="EVALUATION", trial_ends_at=trial_end,
        effective_plan_code=effective_ref.get("code"),
        scheduled_plan_code=(scheduled_ref or {}).get("code"),
    )


def _infer_component_type(price) -> str:
    """Maps a Stripe Price to a BillingSubscriptionItem-style
    component_type. No fixed vocabulary exists for this column anywhere in
    the codebase (a free-text String(50)) — this establishes the two real
    values in use: RECURRING_BASE (the flat monthly plan price
    _ensure_stripe_price creates) and BWM (a metered/usage-based billable-
    worker-month line). Every checkout price today is flat-rate — no
    metered BWM Stripe Price is ever created yet — so in practice every
    line currently resolves to RECURRING_BASE; the metered branch is real,
    checked logic for the day a BWM-priced Stripe Price exists, not dead
    code guarding against nothing.

    Takes the Price object itself (not the invoice line) — current Stripe
    API versions no longer nest an expandable `price` object directly on
    the invoice line; the line only carries a price *id* under
    `pricing.price_details.price`, so the caller retrieves the Price
    separately and passes it in here.
    """
    recurring = getattr(price, "recurring", None) if price else None
    usage_type = getattr(recurring, "usage_type", None) if recurring else None
    if usage_type == "metered":
        return "BWM"
    return "RECURRING_BASE"


def _as_dict(obj) -> dict:
    """A Stripe object (or a test double) as a plain dict."""
    if isinstance(obj, dict):
        return obj
    to_dict = getattr(obj, "to_dict", None)
    out = to_dict() if callable(to_dict) else None
    return out if isinstance(out, dict) else {}


def _item_price_id(stripe_sub: dict) -> Optional[str]:
    items = (stripe_sub.get("items") or {}).get("data") or []
    price = (items[0].get("price") if items else None) or {}
    return price.get("id") if isinstance(price, dict) else price


def _stripe_customer_has_card(stripe_sub: dict) -> bool:
    """True when Stripe can charge this subscription's customer automatically: a default payment method on the subscription,
    on the customer, or any card attached. Unknown (a Stripe error) counts as 'has a card' so Stripe itself decides:
    with payment_behavior=pending_if_incomplete a missing card can never apply the new plan anyway."""
    if stripe_sub.get("default_payment_method"):
        return True
    customer_id = stripe_sub.get("customer")
    customer_id = customer_id.get("id") if isinstance(customer_id, dict) else customer_id
    if not customer_id:
        return True
    try:
        customer = _as_dict(stripe.Customer.retrieve(customer_id))
        settings_ = customer.get("invoice_settings") or {}
        if settings_.get("default_payment_method") or customer.get("default_source"):
            return True
        listing = _as_dict(stripe.PaymentMethod.list(customer=customer_id, type="card", limit=1))
        return bool(listing.get("data"))
    except stripe.error.StripeError as exc:
        logger.warning("[plan-change] could not read the card of %s: %s", customer_id, exc)
        return True


def _release_stripe_schedule(stripe_sub: dict, stripe_subscription_id: str) -> Optional[str]:
    """Release a subscription schedule (a pending downgrade) so the subscription can be modified directly. Returns its id."""
    schedule = stripe_sub.get("schedule")
    schedule_id = schedule.get("id") if isinstance(schedule, dict) else schedule
    if schedule_id:
        stripe.SubscriptionSchedule.release(schedule_id, idempotency_key=idem_key("sched-release", stripe_subscription_id, schedule_id))
    return schedule_id


def _change_subscription_plan(db: Session, org, sub: BillingSubscription, plan: BillingPlan,
                              version: BillingPlanVersion, stripe_price_id: str, actor_user_id: int,
                              impact: dict) -> BillingCheckoutResponse:
    """The ONLY way an Org Admin moves a Stripe-managed subscription to another plan (see plan_change.py for the rules).

    * trial with a card (first charge deferred): only the SCHEDULED plan changes; it starts at the first successful charge.
    * paying org, dearer plan: Stripe invoices the difference NOW and applies the new price only when that payment succeeds
      (payment_behavior=pending_if_incomplete). The local plan changes here only if Stripe already shows the new price with no
      pending update; otherwise the org stays on its old plan, the page shows 'Payment needed to complete upgrade', and the
      customer.subscription.updated / invoice.paid webhook applies the plan once the money arrives.
    * paying org, cheaper or equal plan: a Stripe schedule at the end of the period. No entitlement change now.
    * no card on file: nothing changes; the customer gets a Stripe billing-portal link to add one."""
    pre_charge = sub.status == SubscriptionStatus.TRIALING.value
    new_cents = plan_catalog.resolve_plan_monthly_price_cents(db, plan.code)
    old_version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == sub.plan_version_id).first()
    old_plan = db.query(BillingPlan).filter(BillingPlan.id == old_version.plan_id).first() if old_version else None
    old_cents = plan_catalog.resolve_plan_monthly_price_cents(db, old_plan.code) if old_plan else None
    change = "upgrade" if pre_charge else plan_change.direction(new_cents, old_cents)
    meta = {"organization_id": str(org.id), "organization_code": org.organization_code or "",
            "zp_environment": _billing_environment(), "plan_version_id": str(version.id)}
    stripe.api_key = settings.STRIPE_SECRET_KEY

    try:
        # StripeObjects aren't dicts in stripe-python 15+; work on a plain dict.
        stripe_sub = _as_dict(stripe.Subscription.retrieve(sub.stripe_subscription_id))
        items = (stripe_sub.get("items") or {}).get("data") or []
        if not items:
            raise BadRequestException("The Stripe subscription has no price item to change.")

        if pre_charge:
            stripe.Subscription.modify(
                sub.stripe_subscription_id,
                items=[{"id": items[0]["id"], "price": stripe_price_id}],
                proration_behavior="none", metadata=meta,
                idempotency_key=idem_key("subchange", sub.stripe_subscription_id, items[0]["id"],
                                         stripe_price_id, True, False, time_bucket(2)),
            )
        elif change == "upgrade":
            if not _stripe_customer_has_card(stripe_sub):
                customer = stripe_sub.get("customer")
                customer = customer.get("id") if isinstance(customer, dict) else customer
                portal = stripe.billing_portal.Session.create(
                    customer=customer, return_url=f"{settings.FRONTEND_URL}/organization-admin/subscription",
                    idempotency_key=idem_key("portal-addcard", sub.stripe_subscription_id, time_bucket(2)))
                plan_change.record(db, org.id, actor_user_id, plan_change.EV_REFUSED,
                                   {"reason": "NO_CARD_ON_FILE", "to_plan_version_id": version.id})
                db.commit()
                return BillingCheckoutResponse(
                    needs_card=True, payment_url=portal.url, plan_code=plan.code,
                    message="Add a card first. Your plan has not changed; the upgrade can be completed once a card is on file.")
            # A subscription managed by a schedule (a waiting downgrade) cannot be modified: drop the schedule, then upgrade.
            if _release_stripe_schedule(stripe_sub, sub.stripe_subscription_id):
                sub.scheduled_plan_version_id = None
            result = _as_dict(stripe.Subscription.modify(
                sub.stripe_subscription_id,
                items=[{"id": items[0]["id"], "price": stripe_price_id}],
                proration_behavior="always_invoice",
                payment_behavior="pending_if_incomplete",
                # Only price/quantity changes may ride a pending update, so no metadata here: the plan is derived from the price.
                expand=["latest_invoice"],
                idempotency_key=idem_key("subchange", sub.stripe_subscription_id, items[0]["id"],
                                         stripe_price_id, False, True, time_bucket(2)),
            ))
            invoice = _as_dict(result.get("latest_invoice"))
            paid_now = (not result.get("pending_update")) and _item_price_id(result) == stripe_price_id
            if not paid_now:
                url = invoice.get("hosted_invoice_url")
                plan_change.record(db, org.id, actor_user_id, plan_change.EV_PENDING, {
                    "from_plan_version_id": sub.plan_version_id, "to_plan_version_id": version.id,
                    "stripe_subscription_id": sub.stripe_subscription_id, "payment_reference": invoice.get("id"),
                    "payment_url": url})
                db.commit()
                return BillingCheckoutResponse(
                    payment_required=True, payment_url=url, plan_code=plan.code,
                    message="Payment needed to complete the upgrade. Your plan has not changed yet; "
                            "it changes as soon as the payment succeeds.")
            payment_reference = invoice.get("id")
        else:
            # Downgrade / same price: wait for the end of the period (Stripe schedule), nothing changes now.
            period_end = sub.current_period_end
            _scheduled = _as_dict(stripe_sub.get("schedule")) if isinstance(stripe_sub.get("schedule"), dict) else {}
            schedule_id = _scheduled.get("id") or stripe_sub.get("schedule")
            if not schedule_id:
                created = _as_dict(stripe.SubscriptionSchedule.create(
                    from_subscription=sub.stripe_subscription_id,
                    idempotency_key=idem_key("sched-create", sub.stripe_subscription_id, time_bucket(2))))
                schedule_id = created.get("id")
                phases = created.get("phases") or []
            else:
                phases = _as_dict(stripe.SubscriptionSchedule.retrieve(schedule_id)).get("phases") or []
            start = (phases[0] or {}).get("start_date") if phases else None
            end_ts = int(period_end.replace(tzinfo=timezone.utc).timestamp()) if period_end else (phases[0] or {}).get("end_date")
            quantity = items[0].get("quantity") or 1
            current_price = _item_price_id(stripe_sub)
            stripe.SubscriptionSchedule.modify(
                schedule_id, end_behavior="release", proration_behavior="none", metadata=meta,
                phases=[{"items": [{"price": current_price, "quantity": quantity}], "start_date": start, "end_date": end_ts},
                        {"items": [{"price": stripe_price_id, "quantity": quantity}],
                         "duration": {"interval": "month", "interval_count": 1}}],
                idempotency_key=idem_key("sched-modify", sub.stripe_subscription_id, stripe_price_id, time_bucket(2)))
    except stripe.error.CardError as e:
        raise BadRequestException(
            f"The payment for the upgrade was not completed, so your plan has not changed. {str(e)}")
    except stripe.error.StripeError as e:
        raise BadRequestException(f"Stripe could not change the plan, so your plan has not changed: {str(e)}")

    if pre_charge:
        old_version_id = sub.scheduled_plan_version_id or sub.plan_version_id
        sub.scheduled_plan_version_id = version.id
        plan_change.record(db, org.id, actor_user_id, plan_change.EV_APPLIED, {
            "from_plan_version_id": old_version_id, "to_plan_version_id": version.id, "scheduled_only": True,
            "stripe_subscription_id": sub.stripe_subscription_id,
            "countries": impact.get("countries") or [], "country_limit": impact.get("newLimit")})
    elif change == "upgrade":
        old_version_id = sub.plan_version_id
        sub.plan_version_id = version.id
        sub.scheduled_plan_version_id = None
        db.flush()
        _sync_subscription_price_item(db, sub, plan.code)
        plan_change.record(db, org.id, actor_user_id, plan_change.EV_APPLIED, {
            "from_plan_version_id": old_version_id, "to_plan_version_id": version.id, "scheduled_only": False,
            "direction": "upgrade", "payment_reference": payment_reference,
            "stripe_subscription_id": sub.stripe_subscription_id,
            "countries": impact.get("countries") or [], "country_limit": impact.get("newLimit")})
        # The payment is already confirmed here, so the "upgrade paid" row is written now (the webhook path writes it for delayed payments).
        plan_change.record(db, org.id, actor_user_id, plan_change.EV_UPGRADED, {
            "from_plan_version_id": old_version_id, "to_plan_version_id": version.id,
            "payment_reference": payment_reference, "stripe_subscription_id": sub.stripe_subscription_id})
        jurisdiction_entitlement.safe_reconcile(db, org.id, actor_user_id=actor_user_id, reason="plan_changed")
    else:
        old_version_id = sub.plan_version_id
        sub.scheduled_plan_version_id = version.id          # entitlements stay as they are until the period ends
        plan_change.record(db, org.id, actor_user_id, plan_change.EV_DOWNGRADE_SCHEDULED, {
            "from_plan_version_id": old_version_id, "to_plan_version_id": version.id,
            "effective_on": sub.current_period_end.isoformat() if sub.current_period_end else None,
            "stripe_subscription_id": sub.stripe_subscription_id,
            "countries": impact.get("countries") or [], "country_limit": impact.get("newLimit")})
    db.commit()
    from app.modules.billing import lifecycle_emails
    scheduled_only = pre_charge or change != "upgrade"
    billing_notifications.safe_notify(lifecycle_emails.notify_plan_changed, db, sub, old_version_id, version.id,
                                      effective=sub.current_period_end if scheduled_only else None, scheduled_only=scheduled_only)
    if pre_charge:
        starts = sub.current_period_end.strftime("%d %b %Y") if sub.current_period_end else "the end of your trial"
        message = (f"The {plan.name} plan is now scheduled. It starts on {starts}, "
                   "when your first charge is taken; your trial continues until then.")
        return BillingCheckoutResponse(plan_changed=True, plan_code=plan.code, message=message)
    if change == "upgrade":
        return BillingCheckoutResponse(
            plan_changed=True, plan_code=plan.code,
            message=f"Your organization is now on the {plan.name} plan. The price difference was charged to your card.")
    effective_on = sub.current_period_end.strftime("%d %b %Y") if sub.current_period_end else "the end of the period"
    return BillingCheckoutResponse(
        scheduled=True, plan_code=plan.code,
        effective_on=sub.current_period_end.isoformat() if sub.current_period_end else None,
        message=f"Changes to {plan.name} on {effective_on}. Your current plan stays until then.")


def _webhook_target_exists(db: Session, org_id_str: str, version_id_str: str) -> bool:
    """True when a checkout's metadata names an organization and plan
    version that exist in THIS database."""
    from app.modules.organizations.models import Organization

    try:
        org_id, version_id = int(org_id_str), int(version_id_str)
    except (TypeError, ValueError):
        return False
    return (
        db.query(Organization.id).filter(Organization.id == org_id).first() is not None
        and db.query(BillingPlanVersion.id).filter(BillingPlanVersion.id == version_id).first() is not None
    )


def _foreign_checkout_reason(db: Session, metadata: dict) -> Optional[str]:
    """Why a checkout belongs to another deployment sharing this Stripe
    account, or None. Checkouts created before these tags existed carry
    neither and fall through to the org/version existence check."""
    from app.modules.organizations.models import Organization

    env = (metadata.get("zp_environment") or "").strip().lower()
    if env and env != _billing_environment():
        return f"created by environment '{env}', this is '{_billing_environment()}'"
    code = (metadata.get("organization_code") or "").strip()
    if code:
        try:
            org_id = int(metadata.get("organization_id"))
        except (TypeError, ValueError):
            return "missing organization id"
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if org is None or (org.organization_code or "") != code:
            return f"organization {org_id} is not '{code}' in this database"
    return None


def _sync_subscription_price_item(db: Session, sub: BillingSubscription, plan_code: str) -> None:
    """Step 7 — pin a subscription's flat base price to the PUBLISHED price
    catalog by (re)writing its RECURRING_BASE component item.

    checkout.session.completed is the only place a STANDALONE sub is created
    or re-pointed at a plan, so keeping exactly one RECURRING_BASE item per
    sub (delete-then-insert) stays correct across initial subscribe and any
    future replan/renew flows. A plan with no published catalog price leaves
    the sub without an item rather than breaking the webhook — the catalog-
    reference invariant only holds when the referenced row actually exists.
    """
    from app.modules.billing.models import BillingSubscriptionItem

    base_item = plan_catalog.get_published_base_catalog_item(db, plan_code)
    if base_item is None:
        return

    existing = (
        db.query(BillingSubscriptionItem)
        .filter(
            BillingSubscriptionItem.subscription_id == sub.id,
            BillingSubscriptionItem.component_type == "RECURRING_BASE",
        )
        .all()
    )
    for row in existing:
        db.delete(row)
    db.add(
        BillingSubscriptionItem(
            subscription_id=sub.id,
            component_type="RECURRING_BASE",
            unit_price_catalog_ref=base_item.id,
            quantity=1,
        )
    )


def _write_invoice_from_stripe(db: Session, sub: BillingSubscription, stripe_invoice_id: Optional[str], status: str) -> None:
    """Part 6 — populate BillingInvoice/BillingInvoiceLine, previously
    fully modeled and never populated by anything. Idempotent on
    stripe_invoice_id (a replayed webhook must never create a duplicate
    invoice row) and fails closed per Part 1/2: an org that isn't
    is_billable() or hasn't is_service_commenced() gets no invoice row at
    all, even if Stripe itself somehow generated one.

    tax_amount here is Zoiko SUBSCRIPTION tax only (sales tax/VAT Stripe
    Tax calculated on the Zoiko invoice, from Part 5's automatic_tax) — see
    BillingInvoice.tax_amount's own column comment. This must never be
    confused with, summed with, or displayed alongside any payroll-tax
    figure computed elsewhere in this codebase (the country tax engines).
    """
    if not stripe_invoice_id:
        return

    from app.modules.organizations.models import Organization
    from app.modules.billing.models import BillingInvoice, BillingInvoiceLine
    from app.modules.billing.entitlements import is_billable, is_service_commenced

    org = db.query(Organization).filter(Organization.id == sub.organization_id).first()
    if org is None or not is_billable(org) or not is_service_commenced(org):
        logger.info(
            "[invoice] Skipping invoice write for organization_id=%s (not billable or not yet commenced).",
            sub.organization_id,
        )
        return

    existing = db.query(BillingInvoice).filter(BillingInvoice.stripe_invoice_id == stripe_invoice_id).first()
    if existing is not None:
        # A replayed event never duplicates the row, but a payment that
        # failed and was later collected must stop reading FAILED (it was
        # counted as outstanding forever). Only FAILED -> PAID moves here;
        # refund/dispute statuses are owned by their own events.
        if status == "PAID" and existing.status == "FAILED":
            existing.status = "PAID"
            existing.paid_at = existing.paid_at or datetime.utcnow()
        return

    try:
        stripe_invoice = stripe.Invoice.retrieve(stripe_invoice_id)
    except stripe.error.StripeError:
        logger.exception("[invoice] Failed to retrieve Stripe invoice %s", stripe_invoice_id)
        return

    # Stripe removed the flat `invoice.tax` field in current API versions —
    # tax now only shows up as the gap between total and total_excluding_tax
    # (or, equivalently, summing total_taxes[].amount). Deriving it from the
    # totals is robust to either shape and to tax being entirely absent.
    total_excluding_tax = getattr(stripe_invoice, "total_excluding_tax", None)
    tax_cents = (stripe_invoice.total - total_excluding_tax) if total_excluding_tax is not None else 0

    issued_at = datetime.utcfromtimestamp(stripe_invoice.created)      # naive UTC; fromtimestamp() used the server's zone
    stripe_due = getattr(stripe_invoice, "due_date", None)
    transitions = getattr(stripe_invoice, "status_transitions", None)
    stripe_paid_at = getattr(transitions, "paid_at", None) if transitions is not None else None
    invoice = BillingInvoice(
        organization_id=sub.organization_id,
        subscription_id=sub.id,
        stripe_invoice_id=stripe_invoice.id,
        number=(getattr(stripe_invoice, "number", None) or None),
        status=status,
        total=Decimal(stripe_invoice.total) / 100,
        tax_amount=Decimal(tax_cents) / 100,
        subtotal=(Decimal(stripe_invoice.total) - Decimal(tax_cents)) / 100,
        currency=stripe_invoice.currency.upper(),
        issued_at=issued_at,
        # Card invoices are charged automatically, so Stripe sets no due date: they are due on the day they are issued.
        due_date=(datetime.utcfromtimestamp(stripe_due).date() if stripe_due else issued_at.date()),
        paid_at=((datetime.utcfromtimestamp(stripe_paid_at) if stripe_paid_at else datetime.utcnow())
                 if status == "PAID" else None),
    )
    db.add(invoice)
    db.flush()

    for line in stripe_invoice.lines.data:
        # Current API versions nest only a price *id* on the line
        # (pricing.price_details.price) rather than an expandable Price
        # object — retrieve it separately to inspect recurring.usage_type.
        pricing = getattr(line, "pricing", None)
        price_details = getattr(pricing, "price_details", None) if pricing else None
        price_id = getattr(price_details, "price", None) if price_details else None
        price = None
        if price_id:
            try:
                price = stripe.Price.retrieve(price_id)
            except stripe.error.StripeError:
                logger.exception("[invoice] Failed to retrieve Stripe price %s", price_id)

        quantity = line.quantity or 1
        db.add(BillingInvoiceLine(
            invoice_id=invoice.id,
            description=line.description or "Subscription charge",
            component_type=_infer_component_type(price),
            quantity=quantity,
            unit_amount=Decimal(line.amount) / quantity / 100,
            line_total=Decimal(line.amount) / 100,
        ))

    # Index it in the billing document center. Stripe's own number and PDF
    # stay the legal document (decision D4) - no Zoiko number here.
    from app.modules.billing.documents import register_stripe_invoice

    register_stripe_invoice(db, invoice)

    from app.modules.billing import inapp
    inapp.notify_invoice_issued(db, invoice)                # the bell, for the org admins


def apply_stripe_subscription_state(
    db: Session, sub: BillingSubscription, stripe_subscription: dict, *,
    event_id: Optional[str] = None, source: str, fetch_current: bool = False,
    actor_user_id: Optional[int] = None,
) -> dict:
    """Apply Stripe subscription state to a local BillingSubscription.

    Used by the customer.subscription.updated webhook and by the Super Admin
    re-sync action so the same mapping is never copy-pasted. When
    fetch_current is True, the current subscription is re-read from Stripe so a
    late/stale webhook cannot roll back a newer plan change."""
    state = billing_notifications.to_dict(stripe_subscription)
    stripe_sub_id = state.get("id") or sub.stripe_subscription_id
    if fetch_current and stripe_sub_id:
        try:
            fresh = stripe.Subscription.retrieve(stripe_sub_id)
            fresh_dict = billing_notifications.to_dict(fresh)
            if isinstance(fresh_dict, dict) and fresh_dict.get("id") == stripe_sub_id:
                state = fresh_dict
        except Exception as exc:  # noqa: BLE001
            logger.warning("[stripe-sync] could not re-read %s, using provided payload: %s", stripe_sub_id, exc)

    before = {
        "status": sub.status,
        "plan_version_id": sub.plan_version_id,
        "scheduled_plan_version_id": sub.scheduled_plan_version_id,
        "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
    }
    _sync_card_from_subscription(db, sub.organization_id, None, state)
    status_map = {
        "active": SubscriptionStatus.ACTIVE.value,
        "trialing": SubscriptionStatus.TRIALING.value,
        "past_due": SubscriptionStatus.PAST_DUE.value,
        "unpaid": SubscriptionStatus.PAST_DUE.value,
        "canceled": SubscriptionStatus.CANCELLED.value,
        "incomplete_expired": SubscriptionStatus.CANCELLED.value,
        "incomplete": SubscriptionStatus.INCOMPLETE.value,
    }
    sub.status = status_map.get(state.get("status"), sub.status)
    period_start, period_end = _subscription_period(state)
    if period_start:
        sub.current_period_start = period_start
    if period_end:
        sub.current_period_end = period_end
    price_id = (((state.get("items") or {}).get("data") or [{}])[0].get("price") or {})
    price_id = price_id.get("id") if isinstance(price_id, dict) else price_id
    version = _version_for_stripe_price(db, price_id)
    effective_changed = False
    # An upgrade whose payment is still pending shows the OLD price plus a pending_update on Stripe: nothing is applied then.
    if version and not state.get("pending_update"):
        if sub.status in (SubscriptionStatus.TRIALING.value, SubscriptionStatus.INCOMPLETE.value):
            sub.scheduled_plan_version_id = (
                version.id if version.id != sub.plan_version_id else None
            )
        else:
            effective_changed = sub.plan_version_id != version.id
            sub.plan_version_id = version.id
            # A downgrade waiting on a Stripe schedule stays scheduled until Stripe actually moves the price.
            if sub.scheduled_plan_version_id == version.id or not state.get("schedule"):
                sub.scheduled_plan_version_id = None
        plan = db.query(BillingPlan).filter(BillingPlan.id == version.plan_id).first()
        if plan:
            _sync_subscription_price_item(db, sub, plan.code)

    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == sub.organization_id).first()
    if org:
        org.billing_onboarding_status = {
            SubscriptionStatus.ACTIVE.value: "ACTIVE",
            SubscriptionStatus.TRIALING.value: "TRIALING",
            SubscriptionStatus.PAST_DUE.value: "PAST_DUE",
            SubscriptionStatus.CANCELLED.value: "CANCELLED",
            SubscriptionStatus.INCOMPLETE.value: "PENDING_PAYMENT",
        }.get(sub.status, org.billing_onboarding_status)
        if sub.status == SubscriptionStatus.ACTIVE.value:
            org.workspace_type = "PRODUCTION"

    after = {
        "status": sub.status,
        "plan_version_id": sub.plan_version_id,
        "scheduled_plan_version_id": sub.scheduled_plan_version_id,
        "current_period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
    }
    event_type = "SUBSCRIPTION_RESYNCED_FROM_STRIPE" if source == "super_admin_resync" else "SUBSCRIPTION_UPDATED"
    payload = {"stripe_status": state.get("status"), **after, "source": source}
    if source == "super_admin_resync":
        payload["before"] = before
    db.add(BillingCommercialAuditEvent(
        organization_id=sub.organization_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        payload=payload,
        stripe_event_id=event_id,
    ))
    if effective_changed:
        latest_invoice = state.get("latest_invoice")
        latest_invoice = latest_invoice.get("id") if isinstance(latest_invoice, dict) else latest_invoice
        plan_change.record(db, sub.organization_id, actor_user_id, plan_change.EV_UPGRADED, {
            "from_plan_version_id": before["plan_version_id"], "to_plan_version_id": sub.plan_version_id,
            "payment_reference": latest_invoice, "source": source, "stripe_subscription_id": sub.stripe_subscription_id})
        jurisdiction_entitlement.safe_reconcile(db, sub.organization_id, reason="subscription_updated")
    return {"before": before, "after": after, "effective_changed": effective_changed, "stripe_status": state.get("status")}


def _lifecycle_email_for_paid_invoice(db: Session, sub: BillingSubscription, billing_reason: Optional[str]) -> None:
    """First payment of a subscription -> 'plan started'; a later cycle payment -> 'renewed'. Keyed per subscription,
    so the webhook and the success page together still send one."""
    from app.modules.billing import lifecycle_emails

    if billing_reason == "subscription_create":
        billing_notifications.safe_notify(lifecycle_emails.notify_subscription_started, db, sub)
    elif billing_reason == "subscription_cycle":
        billing_notifications.safe_notify(lifecycle_emails.notify_renewed, db, sub)


def _reconcile_latest_paid_invoice(db: Session, sub: BillingSubscription) -> None:
    """Record the subscription's latest invoice and send its receipt/invoice
    emails when Stripe says it is paid with money collected. Never raises:
    the customer's subscription is already active either way."""
    if not sub or not sub.stripe_subscription_id:
        return
    try:
        stripe_sub = billing_notifications.to_dict(stripe.Subscription.retrieve(sub.stripe_subscription_id))
        latest = stripe_sub.get("latest_invoice")
        invoice = billing_notifications.to_dict(stripe.Invoice.retrieve(latest)) if isinstance(latest, str) else (latest or {})
        if invoice.get("status") != "paid" or int(invoice.get("amount_paid") or 0) <= 0:
            return
        _write_invoice_from_stripe(db, sub, invoice.get("id"), status="PAID")
        db.commit()
        billing_notifications.notify_invoice_paid(db, sub.organization_id, invoice)
        _lifecycle_email_for_paid_invoice(db, sub, invoice.get("billing_reason"))
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("[checkout-confirm] could not reconcile the latest invoice for organization %s", sub.organization_id)


def _invoice_id_for_charge(charge: dict) -> Optional[str]:
    """Stripe invoice behind a charge: the charge's own `invoice` (older API versions), else via its payment intent."""
    inv = charge.get("invoice")
    inv = inv.get("id") if isinstance(inv, dict) else inv
    if inv:
        return inv
    pi = charge.get("payment_intent")
    pi = pi.get("id") if isinstance(pi, dict) else pi
    if not pi:
        return None
    try:
        rows = _as_dict(stripe.InvoicePayment.list(payment={"type": "payment_intent", "payment_intent": pi}, limit=1))
        for row in rows.get("data") or []:
            value = _as_dict(row).get("invoice")
            return value.get("id") if isinstance(value, dict) else value
    except Exception as exc:  # noqa: BLE001
        logger.warning("[refund-webhook] no invoice found for payment intent %s: %s", pi, exc)
    return None


def _apply_charge_refund(db: Session, charge: dict, event_id: Optional[str]) -> bool:
    """Set the invoice's refunded total from the charge's CUMULATIVE amount_refunded. Because the figure is cumulative and
    the ledger only ever moves up to it, a replayed or duplicate event changes nothing and writes no second audit row;
    a refund already recorded by the Super Admin refund action is not counted twice. Returns True when the ledger moved."""
    from decimal import Decimal
    from app.modules.billing.models import BillingInvoice

    stripe_invoice_id = _invoice_id_for_charge(charge)
    if not stripe_invoice_id:
        return False
    invoice = (db.query(BillingInvoice).filter(BillingInvoice.stripe_invoice_id == stripe_invoice_id)
               .with_for_update().first())
    if invoice is None:
        return False
    cumulative = Decimal(int(charge.get("amount_refunded") or 0)) / 100
    ceiling = max(Decimal(invoice.total or 0) - Decimal(invoice.amount_credited or 0), Decimal("0"))
    target = min(cumulative, ceiling)                       # credits + refunds can never pass the total (DB check)
    if target <= Decimal(invoice.amount_refunded or 0):
        return False
    before = Decimal(invoice.amount_refunded or 0)
    invoice.amount_refunded = target
    invoice.status = "REFUNDED" if target >= Decimal(invoice.total or 0) else "PARTIALLY_REFUNDED"
    db.add(BillingCommercialAuditEvent(
        organization_id=invoice.organization_id, actor_user_id=None, event_type="REFUND_RECONCILED",
        payload={"stripe_invoice_id": stripe_invoice_id, "stripe_charge_id": charge.get("id"), "source": "stripe_dashboard",
                 "refunded_before": str(before), "refunded_total": str(target), "status": invoice.status,
                 "capped": cumulative > ceiling},
        stripe_event_id=event_id))
    return True


def _update_invoice_status_from_stripe_event(db: Session, stripe_invoice_id: Optional[str], status: str) -> None:
    """Keep the local invoice ledger aligned with non-payment Stripe events."""
    if not stripe_invoice_id:
        return
    from app.modules.billing.models import BillingInvoice

    invoice = db.query(BillingInvoice).filter(BillingInvoice.stripe_invoice_id == stripe_invoice_id).first()
    if invoice is not None:
        invoice.status = status
        if status == "PAID" and invoice.paid_at is None:
            invoice.paid_at = datetime.utcnow()


def _stripe_period_timestamp(subscription, item, field):
    # `item` here is a live stripe.SubscriptionItem (from a fresh
    # stripe.Subscription.retrieve() call), NOT a plain dict — StripeObject
    # raises AttributeError on .get(...) (it collides with the dict-method
    # name check in its own __getattr__), so this must use getattr(), which
    # StripeObject supports correctly for real field names. Confirmed via
    # a live traceback: item.get(field) 500'd every checkout.session.completed.
    value = getattr(item, field, None)
    if value is None:
        value = getattr(subscription, field, None)
    if value is None:
        raise BadRequestException(
            f"Stripe subscription is missing required field: {field}"
        )
    return value


def _invoice_subscription_id(data_object: dict) -> Optional[str]:
    """The subscription an Invoice belongs to. Current Stripe API versions
    (confirmed live against this account's pinned version) removed the flat
    Invoice.subscription field entirely — it now only exists nested at
    Invoice.parent.subscription_details.subscription. Checked first since
    that's what a real event payload has today; the flat field is kept as
    a fallback for older API versions rather than assumed gone everywhere."""
    flat = data_object.get("subscription")
    if flat:
        return flat
    parent = data_object.get("parent") or {}
    subscription_details = parent.get("subscription_details") or {}
    return subscription_details.get("subscription")


def _subscription_period(subscription_object: dict) -> tuple[Optional[datetime], Optional[datetime]]:
    item = ((subscription_object.get("items") or {}).get("data") or [{}])[0]
    start = item.get("current_period_start") or subscription_object.get("current_period_start")
    end = item.get("current_period_end") or subscription_object.get("current_period_end")
    # utcfromtimestamp: periods are stored naive-UTC. fromtimestamp() used the
    # server's local zone and shifted them on any non-UTC server.
    return (
        datetime.utcfromtimestamp(start) if start else None,
        datetime.utcfromtimestamp(end) if end else None,
    )


def _sync_card_from_subscription(db: Session, organization_id: int, customer_id, stripe_sub) -> None:
    """Remember the Stripe customer of this organization and, when Stripe returned the subscription's default card, its summary.
    Best effort: the card display must never break a payment webhook."""
    try:
        data = _as_dict(stripe_sub)
        customer = customer_id if isinstance(customer_id, str) else data.get("customer")
        customer = customer.get("id") if isinstance(customer, dict) else customer
        if not isinstance(customer, str):
            return
        card_status.link_customer(db, organization_id, customer)
        default = data.get("default_payment_method")
        if isinstance(default, dict):
            card_status.store_from_payment_method(db, organization_id, customer, default, "subscription")
    except Exception as exc:  # noqa: BLE001
        logger.warning("[card-status] could not note the card for org %s: %s", organization_id, exc)


def _apply_checkout_session_completed(
    db: Session,
    org_id: int,
    version_id: int,
    data_object: dict,
    stripe_event_id: Optional[str] = None,
    source: str = "webhook",
) -> BillingSubscription:
    """Create/update the org's subscription from a completed Stripe Checkout
    Session — the single implementation behind both the
    checkout.session.completed webhook and POST /billing/checkout/confirm
    (the success page's reconciliation, so a paid checkout never depends on
    the webhook reaching this environment). Idempotent: re-applying the same
    session is a no-op. Commits."""
    commencement_str = (data_object.get("metadata") or {}).get("service_commencement_at")
    stripe_sub_id = data_object.get("subscription")
    if isinstance(stripe_sub_id, dict):
        stripe_sub_id = stripe_sub_id.get("id")

    stripe_sub =stripe.Subscription.retrieve(stripe_sub_id, expand=["default_payment_method"])
    _sync_card_from_subscription(db, org_id, data_object.get("customer"), stripe_sub)
    sub_item = stripe_sub["items"]["data"][0]
    period_start_ts = _stripe_period_timestamp(
        stripe_sub, sub_item, "current_period_start"
    )
    period_end_ts = _stripe_period_timestamp(
        stripe_sub, sub_item, "current_period_end"
    )
    period_start = datetime.utcfromtimestamp(period_start_ts)
    period_end = datetime.utcfromtimestamp(period_end_ts)

    # A deferred service_commencement_at (PlanReviewPage's "delayed
    # billing" checkout) means checkout completing here is NOT the
    # same moment as actually being charged — Stripe won't bill
    # until the commencement date. Until then this org must read as
    # evaluation (workspace_type=EVALUATION, status=TRIALING), the
    # same shape the real trial already uses — not "normal" — and
    # only the invoice.paid handler below (the real charge
    # succeeding) is allowed to flip it to PRODUCTION/ACTIVE. An
    # immediate checkout (no deferral, e.g. Core's $0 signup) keeps
    # the original behavior: normal access right away.
    commencement_dt = None
    if commencement_str:
        try:
            commencement_dt = datetime.fromisoformat(commencement_str)
        except ValueError:
            commencement_dt = None
    is_deferred = commencement_dt is not None and commencement_dt > datetime.utcnow() + timedelta(minutes=5)
    # A Checkout paid by a delayed method completes with payment_status
    # "unpaid": the sign-up is INCOMPLETE (Core access) until
    # checkout.session.async_payment_succeeded / invoice.paid — never ACTIVE
    # on the strength of a payment that hasn't happened, never a trial.
    unpaid = (data_object.get("payment_status") == "unpaid") and not is_deferred
    if is_deferred:
        pending_status = SubscriptionStatus.TRIALING.value
    elif unpaid:
        pending_status = SubscriptionStatus.INCOMPLETE.value
    else:
        pending_status = SubscriptionStatus.ACTIVE.value

    sub = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.organization_id == org_id)
        .first()
    )
    # Idempotency across the two callers (webhook + success-page confirm):
    # once this Stripe subscription is linked to the org's row on this plan
    # (as its effective or scheduled plan), applying the same checkout again
    # must never rewrite it — in particular a deferred checkout's TRIALING
    # must not overwrite the ACTIVE that a later invoice.paid already set.
    if (
        sub is not None
        and stripe_sub_id
        and sub.stripe_subscription_id == stripe_sub_id
        and version_id in (sub.plan_version_id, sub.scheduled_plan_version_id)
        and sub.status in (SubscriptionStatus.ACTIVE.value, SubscriptionStatus.TRIALING.value)
    ):
        if stripe_event_id:
            db.add(BillingCommercialAuditEvent(
                organization_id=org_id,
                event_type="SELF_SERVICE_CHECKOUT_COMPLETED",
                payload={"stripe_subscription_id": stripe_sub_id, "plan_version_id": version_id,
                         "already_applied": True, "source": source},
                stripe_event_id=stripe_event_id,
            ))
            db.commit()
        return sub

    # Effective vs scheduled plan (plan_resolver.py):
    #   ACTIVE      paid now          -> effective = chosen, nothing scheduled
    #   TRIALING    card added during a free trial -> the trial keeps its
    #               effective plan (Core; Professional for trials started
    #               before this change), chosen plan scheduled
    #   INCOMPLETE  payment pending   -> effective = Core, chosen scheduled
    was_trialing = sub is not None and sub.status == SubscriptionStatus.TRIALING.value
    if pending_status == SubscriptionStatus.ACTIVE.value:
        effective_version_id, scheduled_version_id = version_id, None
    elif pending_status == SubscriptionStatus.TRIALING.value and was_trialing and sub.plan_version_id:
        effective_version_id, scheduled_version_id = sub.plan_version_id, version_id
    else:
        chosen = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == version_id).first()
        core, _ = plan_resolver.trial_effective_version(db, chosen)
        effective_version_id = core.id if core is not None else version_id
        scheduled_version_id = version_id
    if scheduled_version_id == effective_version_id:
        scheduled_version_id = None

    if not sub:
        sub = BillingSubscription(
            organization_id=org_id,
            plan_version_id=effective_version_id,
            scheduled_plan_version_id=scheduled_version_id,
            status=pending_status,
            current_period_start=period_start,
            current_period_end=period_end,
            stripe_subscription_id=stripe_sub_id,
        )
        db.add(sub)
    else:
        # This is the ONLY place status is written outside of
        # convert_trial_to_paid (which is the Super Admin path) and
        # invoice.paid (the real-charge conversion, below).
        sub.plan_version_id = effective_version_id
        sub.scheduled_plan_version_id = scheduled_version_id
        sub.status = pending_status
        sub.current_period_start = period_start
        sub.current_period_end = period_end
        sub.stripe_subscription_id = stripe_sub_id

    # Materialize sub.id now — billing_subscription_items has no
    # ORM relationship() for SQLAlchemy to auto-order inserts by
    # dependency, so the item's subscription_id FK below would
    # otherwise flush as NULL (NOT NULL violation).
    db.flush()

    # Step 7 — pin the sub's flat base price to the PUBLISHED price
    # catalog (Enterprise Order Form orgs have no plan_version, so
    # plan_code resolves to None and no item is written for them).
    version_row = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == version_id).first()
    plan_code = None
    if version_row is not None:
        plan_row = db.query(BillingPlan).filter(BillingPlan.id == version_row.plan_id).first()
        if plan_row is not None:
            plan_code = plan_row.code
    if plan_code is not None:
        _sync_subscription_price_item(db, sub, plan_code)

    # Deferred commencement -> stay/become EVALUATION until
    # invoice.paid confirms the real charge; immediate checkout ->
    # PRODUCTION right away, same as before this change. period_end
    # was already computed correctly above (via
    # _stripe_period_timestamp, which uses getattr — a StripeObject
    # raises AttributeError on .get(), it isn't a dict); no need to
    # recompute it here.
    from app.modules.organizations.models import Organization
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org:
        org.workspace_type = "EVALUATION" if is_deferred else "PRODUCTION"
        org.billing_onboarding_status = (
            "TRIALING" if is_deferred else ("PENDING_PAYMENT" if unpaid else "ACTIVE")
        )
        # The path is recorded once: a free trial that adds a card stays a
        # "trial" sign-up; anything else reaching checkout is a paid sign-up.
        plan_resolver.record_signup_path(
            org,
            plan_resolver.SIGNUP_PATH_TRIAL if (is_deferred and was_trialing) else plan_resolver.SIGNUP_PATH_PAID_IMMEDIATELY,
            plan_code,
        )
        # service_commencement_at is set once only — a later
        # renewal's checkout.session.completed (there isn't one
        # today, but future replan/upgrade flows may reuse this
        # handler) must never push a negotiated commencement date
        # forward.
        if org.service_commencement_at is None and commencement_str:
            try:
                org.service_commencement_at = datetime.fromisoformat(commencement_str)
            except ValueError:
                org.service_commencement_at = datetime.utcnow()

        # Part 1 (§A1) — this webhook is the actual authority for a
        # STANDALONE org becoming billable on the self-service path
        # (create_checkout_session's own auto-promotion, above,
        # already does this idempotently for the common case; this
        # re-affirms it here too so it holds even if a subscription
        # somehow reaches ACTIVE via a path that skipped that step).
        if org.commercial_route != BillingAuthority.ENTERPRISE_ORDER_FORM.value:
            org.billing_classification = "COMMERCIAL_ACTIVE"
            org.charge_enabled = True
            # §12 — resolve_commercial_route also stamps sub.billing_authority
            # to match explicitly (previously it only ever got STANDALONE by
            # column default, never an explicit assignment).
            entitlements.resolve_commercial_route(db, org, org.commercial_route or BillingAuthority.STANDALONE.value)

    db.add(BillingCommercialAuditEvent(
        organization_id=org_id,
        event_type="SELF_SERVICE_CHECKOUT_COMPLETED",
        payload={"stripe_subscription_id": stripe_sub_id, "plan_version_id": version_id, "source": source,
                 "status": pending_status, "effective_plan_version_id": effective_version_id,
                 "scheduled_plan_version_id": scheduled_version_id},
        stripe_event_id=stripe_event_id,
    ))
    # The plan may have changed max_jurisdictions — pause or restore
    # entitled countries to match (never deletes anything).
    jurisdiction_entitlement.safe_reconcile(db, org_id, reason="checkout_completed")
    db.commit()
    return sub


# ── Stripe webhook handler ─────────────────────────────────────────────────

@router.post("/webhooks/stripe", include_in_schema=False)
async def stripe_webhook(request: Request, db: Session = Depends(get_db)):
    """Unauthenticated endpoint — authentication is the Stripe signature.

    Handles:
      checkout.session.completed / checkout.session.async_payment_succeeded
                                  → create/update sub (ACTIVE when paid, INCOMPLETE
                                    when payment is pending, TRIALING when a free
                                    trial added a card)
      checkout.session.async_payment_failed → sub stays INCOMPLETE
      invoice.paid / invoice.payment_succeeded → renew current_period_end; the
                                  first real charge makes the scheduled plan effective
      invoice.payment_failed      → set sub to PAST_DUE
      customer.subscription.deleted → set sub to CANCELLED

    Every processed event records a BillingCommercialAuditEvent with
    stripe_event_id set; duplicate delivery is detected by querying that
    column before doing any work.
    """
    payload = await request.body()
    sig_header = request.headers.get("stripe-signature")

    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        event = stripe.Webhook.construct_event(
            payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
        )
    except (ValueError, stripe.error.SignatureVerificationError):
        raise BadRequestException("Invalid webhook signature")

    event_dict = event.to_dict() if hasattr(event, "to_dict") else (event if isinstance(event, dict) else {})
    event_id = event_dict.get("id")
    event_type = event_dict.get("type")

    if not event_id or not event_type:
        raise BadRequestException("Malformed Stripe event")

    # Legacy dedupe (events processed before the ledger existed).
    if (
        db.query(BillingCommercialAuditEvent)
        .filter(BillingCommercialAuditEvent.stripe_event_id == event_id)
        .first()
    ):
        return {"status": "already processed"}

    livemode = event_dict.get("livemode")

    # Insert-first claim: the UNIQUE event_id makes exactly one delivery win.
    claim = _claim_stripe_event(db, event_id, event_type, livemode)
    if claim is not None:
        return claim

    # Key-mode vs event-mode: a live event reaching a test-keyed deployment
    # (or the reverse) is a mis-wired endpoint. Acknowledge (200 — a 4xx makes
    # Stripe retry for days) but do nothing except record the rejection.
    mismatch = _livemode_mismatch(livemode)
    if mismatch:
        logger.error("[stripe-webhook] event %s rejected: %s", event_id, mismatch)
        _finish_stripe_event(db, event_id, "rejected", error=mismatch)
        db.add(BillingCommercialAuditEvent(
            event_type="STRIPE_EVENT_REJECTED_LIVEMODE",
            payload={"event_type": event_type, "livemode": livemode, "reason": mismatch},
            stripe_event_id=event_id,
        ))
        db.commit()
        return {"status": "rejected", "reason": "livemode_mismatch"}

    try:
        result = _process_stripe_event(db, event_dict, event_id, event_type)
    except Exception as exc:  # noqa: BLE001 — recorded, then re-raised so Stripe retries
        db.rollback()
        _finish_stripe_event(db, event_id, "failed", error=f"{type(exc).__name__}: {exc}"[:1000])
        raise

    # Every branch leaves an audit row: if the branch wrote none (e.g. an
    # unknown subscription, a foreign checkout) record that it was seen.
    if not db.query(BillingCommercialAuditEvent).filter(
            BillingCommercialAuditEvent.stripe_event_id == event_id).first():
        db.add(BillingCommercialAuditEvent(
            event_type="STRIPE_EVENT_NO_ACTION",
            payload={"event_type": event_type, "reason": "no matching local record"},
            stripe_event_id=event_id,
        ))
    _finish_stripe_event(db, event_id, "processed")
    return result


_STALE_CLAIM = timedelta(minutes=5)


def _claim_stripe_event(db: Session, event_id: str, event_type: str, livemode) -> Optional[dict]:
    """Insert the ledger row. Returns a response dict if this delivery must NOT
    be processed (duplicate / in flight), or None if the caller now owns it."""
    from sqlalchemy.exc import IntegrityError
    try:
        db.add(BillingStripeEvent(event_id=event_id, event_type=event_type, livemode=livemode,
                                  status="processing", received_at=datetime.utcnow()))
        db.commit()
        return None
    except IntegrityError:
        db.rollback()
    row = db.query(BillingStripeEvent).filter(BillingStripeEvent.event_id == event_id).first()
    if row is None:
        return {"status": "already processed"}
    if row.status in ("processed", "rejected"):
        return {"status": "already processed"}
    stale = row.status == "processing" and (datetime.utcnow() - row.received_at) > _STALE_CLAIM
    if row.status == "failed" or stale:
        # Reclaim atomically: only one retry flips the row back to processing.
        updated = (
            db.query(BillingStripeEvent)
            .filter(BillingStripeEvent.id == row.id, BillingStripeEvent.status == row.status)
            .update({"status": "processing", "received_at": datetime.utcnow(), "error": None})
        )
        db.commit()
        return None if updated else {"status": "in progress"}
    return {"status": "in progress"}


def _finish_stripe_event(db: Session, event_id: str, status: str, *, error: Optional[str] = None) -> None:
    db.query(BillingStripeEvent).filter(BillingStripeEvent.event_id == event_id).update(
        {"status": status, "error": error, "completed_at": datetime.utcnow()})
    db.commit()


def _livemode_mismatch(livemode) -> Optional[str]:
    key = settings.STRIPE_SECRET_KEY or ""
    if not key:
        return None  # nothing configured to compare against
    key_is_live = key.startswith(("sk_live_", "rk_live_"))
    if key_is_live and livemode is not True:
        return "test-mode (or unmarked) event received by a live-keyed deployment"
    if not key_is_live and livemode is True:
        return "live-mode event received by a test-keyed deployment"
    return None


def _sync_card_event(db: Session, event_type: str, data_object: dict) -> None:
    """Keep the stored default card in step with Stripe (see card_status.py). Events for a customer we have not linked to an
    organization yet are ignored: the link is made at checkout / subscription events, which also read the card."""
    customer_id = data_object.get("id") if event_type == "customer.updated" else data_object.get("customer")
    customer_id = customer_id.get("id") if isinstance(customer_id, dict) else customer_id
    org_id = card_status.organization_for_customer(db, customer_id)
    if org_id is None:
        logger.info("[card-status] %s for an unlinked customer %s ignored", event_type, customer_id)
        return
    if event_type == "payment_method.detached":
        stored = card_status.get(db, org_id) or {}
        if stored.get("payment_method_id") in (None, data_object.get("id")):
            card_status.clear(db, org_id, customer_id=customer_id, source=event_type)
        card_status.refresh_from_stripe(db, org_id, customer_id, source=event_type)   # another card may remain
        return
    if card_status.refresh_from_stripe(db, org_id, customer_id, source=event_type) is None and event_type.startswith("payment_method."):
        # Stripe could not be read: a newly attached card is still better than showing none.
        if not (card_status.get(db, org_id) or {}).get("has_card"):
            card_status.store_from_payment_method(db, org_id, customer_id, data_object, event_type)


def _process_stripe_event(db: Session, event_dict: dict, event_id: str, event_type: str) -> dict:
    data_object = (event_dict.get("data") or {}).get("object") or {}

    # Stripe emits async_payment_succeeded for delayed payment methods (e.g.
    # bank debits) with the same Checkout Session shape as completed; both
    # mean the checkout finished and must take the same activation path.
    if event_type in {"checkout.session.completed", "checkout.session.async_payment_succeeded"}:
        org_id_str = (data_object.get("metadata") or {}).get("organization_id")
        version_id_str = (data_object.get("metadata") or {}).get("plan_version_id")
        commencement_str = (data_object.get("metadata") or {}).get("service_commencement_at")

        metadata = data_object.get("metadata") or {}
        foreign_reason = _foreign_checkout_reason(db, metadata)
        if foreign_reason:
            logger.warning("[stripe-webhook] %s ignored (%s, event %s)", event_type, foreign_reason, event_id)
        elif org_id_str and version_id_str and not _webhook_target_exists(db, org_id_str, version_id_str):
            # A Stripe account is often shared by several environments (and
            # `stripe listen` forwards every event on it): a checkout created
            # by another environment names an organization/plan version this
            # database doesn't have. Acknowledge it (200) instead of failing
            # on a foreign key — a 500 makes Stripe retry it for days.
            logger.warning(
                "[stripe-webhook] %s for unknown organization %s / plan version %s ignored (event %s)",
                event_type, org_id_str, version_id_str, event_id,
            )
        elif org_id_str and version_id_str:
            _apply_checkout_session_completed(
                db, int(org_id_str), int(version_id_str), data_object,
                stripe_event_id=event_id, source="webhook",
            )

    elif event_type == "checkout.session.async_payment_failed":
        # A paid sign-up whose delayed payment failed: it stays INCOMPLETE
        # (Core access, payment banner). It is never turned into a trial.
        metadata = data_object.get("metadata") or {}
        stripe_sub_id = data_object.get("subscription")
        if isinstance(stripe_sub_id, dict):
            stripe_sub_id = stripe_sub_id.get("id")
        sub = (
            db.query(BillingSubscription)
            .filter(BillingSubscription.stripe_subscription_id == stripe_sub_id)
            .first()
        ) if stripe_sub_id and not _foreign_checkout_reason(db, metadata) else None
        if sub is not None and sub.status != SubscriptionStatus.ACTIVE.value:
            sub.status = SubscriptionStatus.INCOMPLETE.value
            from app.modules.organizations.models import Organization
            org = db.query(Organization).filter(Organization.id == sub.organization_id).first()
            if org:
                org.billing_onboarding_status = "PENDING_PAYMENT"
        db.add(BillingCommercialAuditEvent(
            organization_id=sub.organization_id if sub is not None else None,
            event_type="CHECKOUT_ASYNC_PAYMENT_FAILED",
            payload={"stripe_subscription_id": stripe_sub_id, "checkout_session_id": data_object.get("id")},
            stripe_event_id=event_id,
        ))
        db.commit()

    elif event_type == "customer.subscription.trial_will_end":
        # BIL-005 for a trial with a card on file (Stripe sends this ~3 days
        # before trial_end). No-card trials get the same email from the daily
        # reminder job (billing/scheduler.py).
        stripe_sub_id = data_object.get("id")
        sub = (
            db.query(BillingSubscription)
            .filter(BillingSubscription.stripe_subscription_id == stripe_sub_id)
            .first()
        ) if stripe_sub_id else None
        db.add(BillingCommercialAuditEvent(
            organization_id=sub.organization_id if sub is not None else None,
            event_type="TRIAL_WILL_END",
            payload={"stripe_subscription_id": stripe_sub_id, "trial_end": data_object.get("trial_end")},
            stripe_event_id=event_id,
        ))
        db.commit()
        if sub is not None:
            trial_end = data_object.get("trial_end")
            end_day = datetime.utcfromtimestamp(trial_end).date() if trial_end else (
                sub.current_period_end.date() if sub.current_period_end else None)
            if end_day is not None:
                billing_notifications.safe_notify(
                    billing_notifications.notify_trial_ending, db, sub.organization_id,
                    days_left=max(0, (end_day - datetime.utcnow().date()).days),
                )

    elif event_type == "customer.subscription.updated":
        stripe_sub_id = data_object.get("id")
        sub = db.query(BillingSubscription).filter(
            BillingSubscription.stripe_subscription_id == stripe_sub_id
        ).first()
        if sub:
            apply_stripe_subscription_state(
                db, sub, data_object, event_id=event_id, source="webhook", fetch_current=True,
            )
            newly_cancelling = bool(data_object.get("cancel_at_period_end")) and sub.cancel_requested_at is None
            if newly_cancelling:
                sub.cancel_requested_at = datetime.utcnow()
            db.commit()
            if newly_cancelling:
                from app.modules.billing import lifecycle_emails
                billing_notifications.safe_notify(lifecycle_emails.notify_cancellation_scheduled, db, sub)

    # payment_succeeded is the older alias of invoice.paid (same payload).
    # Both carry the real-charge amount used below; routing both here keeps
    # subscriptions current regardless of the account's API event version.
    elif event_type in {"invoice.paid", "invoice.payment_succeeded"}:
        stripe_sub_id = _invoice_subscription_id(data_object)
        sub = (
            db.query(BillingSubscription)
            .filter(BillingSubscription.stripe_subscription_id == stripe_sub_id)
            .first()
        )
        if sub:
            stripe_sub = stripe.Subscription.retrieve(stripe_sub_id)
            # Stripe moved current_period_end off the Subscription object
            # itself and onto each subscription item (API versions
            # 2025-06-30+/current SDK) — reading stripe_sub.current_period_end
            # directly raises AttributeError against a real Stripe response.
            period_end_ts = stripe_sub["items"]["data"][0]["current_period_end"]
            # utcfromtimestamp, not fromtimestamp — see checkout.session.completed
            # above for why a naive fromtimestamp() silently shifts this by
            # the server's own local UTC offset.
            sub.current_period_end = datetime.utcfromtimestamp(period_end_ts)

            # A subscription created with trial_end (PlanReviewPage's
            # deferred-billing checkout) generates a genuine $0 invoice
            # immediately, as Stripe's own bookkeeping record for the trial
            # starting — confirmed live (amount_paid=0,
            # billing_reason=subscription_create). invoice.paid fires for
            # that $0 invoice too. Treating ANY invoice.paid as "the real
            # charge succeeded" would flip the org to PRODUCTION today,
            # defeating the entire point of deferring it — only an invoice
            # with money actually collected is a real payment.
            amount_paid = data_object.get("amount_paid", 0) or 0
            real_payment = amount_paid > 0

            from app.modules.organizations.models import Organization
            org = db.query(Organization).filter(Organization.id == sub.organization_id).first()
            promoted = False
            was_active = sub.status == SubscriptionStatus.ACTIVE.value
            if real_payment:
                sub.status = SubscriptionStatus.ACTIVE.value  # recover from PAST_DUE on payment
                # First real charge: the scheduled plan becomes the effective
                # plan (trial / incomplete sign-up -> paying).
                # Only the first charge (sign-up / trial end) or a renewal moves the scheduled plan in: a mid-period invoice
                # (for example an upgrade's proration) must not trigger a waiting downgrade early.
                # An already-ACTIVE subscription only moves on a renewal invoice: a re-delivered sign-up invoice must not trigger it.
                if sub.scheduled_plan_version_id and (
                        was_active is False or data_object.get("billing_reason") == "subscription_cycle"):
                    sub.plan_version_id = sub.scheduled_plan_version_id
                    sub.scheduled_plan_version_id = None
                    promoted = True
                if org:
                    # The real charge succeeding is what "only after payment
                    # do you get the normal account" actually means — a
                    # deferred checkout parked the org in EVALUATION at
                    # checkout.session.completed; this is the one event
                    # allowed to move it to PRODUCTION. A no-op for an org
                    # that was already PRODUCTION (immediate checkout, or a
                    # later renewal's invoice.paid).
                    org.workspace_type = "PRODUCTION"
                    org.billing_onboarding_status = "ACTIVE"
            db.add(BillingCommercialAuditEvent(
                organization_id=sub.organization_id,
                event_type="SUBSCRIPTION_RENEWED",
                payload={"stripe_invoice_id": data_object.get("id"),
                         "scheduled_plan_promoted": promoted, "plan_version_id": sub.plan_version_id},
                stripe_event_id=event_id,
            ))
            if promoted:
                db.flush()
                jurisdiction_entitlement.safe_reconcile(db, sub.organization_id, reason="scheduled_plan_started")

            # Part 9 — recovery must reset dunning state immediately,
            # regardless of current stage.
            from app.modules.billing.dunning import reset_dunning
            reset_dunning(db, sub.organization_id)

            # Part 6 — populate BillingInvoice/BillingInvoiceLine, gated by
            # is_billable()/is_service_commenced() (Parts 1/2) so a non-
            # chargeable or not-yet-commenced org never gets a real
            # invoice row even if Stripe somehow invoiced it.
            _write_invoice_from_stripe(db, sub, data_object.get("id"), status="PAID")

            db.commit()

            # BIL-001 receipt + BIL-002 invoice. Keyed on the Stripe invoice
            # id, so the success page's reconciliation never doubles them.
            if real_payment:
                billing_notifications.safe_notify(
                    billing_notifications.notify_invoice_paid, db, sub.organization_id, data_object,
                )
                _lifecycle_email_for_paid_invoice(db, sub, data_object.get("billing_reason"))
        else:
            logger.warning(
                "[stripe-webhook] invoice.paid %s names subscription %s that no organization has yet; "
                "the success-page confirmation reconciles it (event %s)",
                data_object.get("id"), stripe_sub_id, event_id,
            )

    elif event_type == "invoice.payment_failed":
        stripe_sub_id = _invoice_subscription_id(data_object)
        sub = (
            db.query(BillingSubscription)
            .filter(BillingSubscription.stripe_subscription_id == stripe_sub_id)
            .first()
        )
        if sub:
            sub.status = SubscriptionStatus.PAST_DUE.value
            from app.modules.organizations.models import Organization
            org = db.query(Organization).filter(Organization.id == sub.organization_id).first()
            if org:
                org.billing_onboarding_status = "PAST_DUE"
            db.add(BillingCommercialAuditEvent(
                organization_id=sub.organization_id,
                event_type="PAYMENT_FAILED",
                payload={"stripe_invoice_id": data_object.get("id")},
                stripe_event_id=event_id,
            ))

            # Part 9 — start the dunning clock the moment PAST_DUE is first
            # observed, rather than waiting for the next scheduled sweep.
            from app.modules.billing.dunning import get_or_create_dunning_state
            get_or_create_dunning_state(db, sub.organization_id)

            # Part 6 — Finance gets a record of failed attempts too, not
            # just successes (still gated by is_billable/is_service_commenced).
            _write_invoice_from_stripe(db, sub, data_object.get("id"), status="FAILED")

            db.commit()

            # BIL-003 with a retry link (Stripe's hosted invoice page).
            billing_notifications.safe_notify(
                billing_notifications.notify_payment_failed, db, sub.organization_id, data_object,
            )

    elif event_type == "invoice.upcoming":
        # BIL-004 renewal reminder. Stripe sends this ahead of each renewal
        # when "Upcoming renewal events" is enabled in its billing settings.
        stripe_sub_id = _invoice_subscription_id(data_object)
        sub = (
            db.query(BillingSubscription)
            .filter(BillingSubscription.stripe_subscription_id == stripe_sub_id)
            .first()
        ) if stripe_sub_id else None
        if sub:
            db.add(BillingCommercialAuditEvent(
                organization_id=sub.organization_id,
                event_type="RENEWAL_UPCOMING",
                payload={"stripe_subscription_id": stripe_sub_id, "amount_due": data_object.get("amount_due")},
                stripe_event_id=event_id,
            ))
            db.commit()
            billing_notifications.safe_notify(
                billing_notifications.notify_upcoming_renewal, db, sub.organization_id, data_object,
            )

    elif event_type in {"charge.refunded", "refund.created"}:
        # A refund made directly in the Stripe dashboard. Policy is "no refunds", so this only keeps the books honest:
        # the invoice ledger (amount_refunded + status) follows Stripe, Revenue subtracts it, one audit row. No email.
        try:
            charge = data_object
            if event_type == "refund.created" and data_object.get("charge"):
                charge = _as_dict(stripe.Charge.retrieve(data_object["charge"]))
            _apply_charge_refund(db, _as_dict(charge), event_id)
        except stripe.error.StripeError as exc:
            logger.warning("[refund-webhook] could not read the charge for %s: %s", event_id, exc)
        db.commit()

    elif event_type in {"charge.dispute.created", "charge.dispute.closed"}:
        stripe_invoice_id = data_object.get("invoice")
        dispute_status = "DISPUTED" if event_type.endswith("created") else (
            "DISPUTE_WON" if data_object.get("status") == "won" else "DISPUTE_LOST"
        )
        _update_invoice_status_from_stripe_event(db, stripe_invoice_id, dispute_status)
        db.add(BillingCommercialAuditEvent(
            event_type="PAYMENT_DISPUTE_UPDATED",
            payload={"stripe_invoice_id": stripe_invoice_id, "dispute_status": data_object.get("status")},
            stripe_event_id=event_id,
        ))
        db.commit()

    elif event_type == "customer.subscription.deleted":
        stripe_sub_id = data_object.get("id")
        sub = (
            db.query(BillingSubscription)
            .filter(BillingSubscription.stripe_subscription_id == stripe_sub_id)
            .first()
        )
        if sub:
            sub.status = SubscriptionStatus.CANCELLED.value
            from app.modules.organizations.models import Organization
            org = db.query(Organization).filter(Organization.id == sub.organization_id).first()
            if org:
                org.billing_onboarding_status = "CANCELLED"
            db.add(BillingCommercialAuditEvent(
                organization_id=sub.organization_id,
                event_type="SUBSCRIPTION_CANCELLED",
                payload={},
                stripe_event_id=event_id,
            ))
            db.commit()
            from app.modules.billing import lifecycle_emails
            billing_notifications.safe_notify(lifecycle_emails.notify_subscription_ended, db, sub.organization_id,
                                              datetime.utcnow().date(), obj=f"sub:{sub.id}:ended")

    elif event_type in {"payment_method.attached", "payment_method.updated", "payment_method.detached",
                        "customer.updated", "setup_intent.succeeded"}:
        _sync_card_event(db, event_type, data_object)
        db.commit()

    else:
        # Record unhandled event types so we can audit them but don't crash
        db.add(BillingCommercialAuditEvent(
            event_type=f"UNHANDLED_STRIPE_{event_type.upper().replace('.', '_')}",
            payload={"event_type": event_type},
            stripe_event_id=event_id,
        ))
        db.commit()
        logger.info("Stripe webhook: unhandled event type=%s id=%s", event_type, event_id)

    return {"status": "success"}


# ── Cancellation (Part 8) ────────────────────────────────────────────────

@router.post("/my-subscription/scheduled-change/cancel", summary="Cancel a downgrade that is scheduled for the period end")
def cancel_scheduled_plan_change(db: Session = Depends(get_db), current_user=Depends(get_current_org_admin)):
    org_id = current_user.organization_id
    sub = entitlements.get_active_subscription(db, org_id)
    plan_change.refuse_contract_org(db, org_id, sub, actor_user_id=current_user.id)
    if sub is None or sub.status != SubscriptionStatus.ACTIVE.value or not sub.scheduled_plan_version_id:
        raise BadRequestException("There is no scheduled plan change to cancel.")
    if sub.stripe_subscription_id:
        stripe.api_key = settings.STRIPE_SECRET_KEY
        try:
            stripe_sub = _as_dict(stripe.Subscription.retrieve(sub.stripe_subscription_id))
            _release_stripe_schedule(stripe_sub, sub.stripe_subscription_id)
        except stripe.error.StripeError as e:
            raise BadRequestException(f"Stripe could not cancel the scheduled change, so it is still scheduled: {str(e)}")
    cancelled = sub.scheduled_plan_version_id
    sub.scheduled_plan_version_id = None
    plan_change.record(db, org_id, current_user.id, plan_change.EV_SCHEDULE_CANCELLED, {
        "cancelled_to_plan_version_id": cancelled, "stripe_subscription_id": sub.stripe_subscription_id})
    db.commit()
    return {"message": "The scheduled plan change was cancelled. Your current plan continues."}


@router.post("/cancel")
def cancel_my_subscription(
    body: BillingCancelRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_org_admin),
):
    """Tenant-facing, org admin only. Cancels at period end
    (cancel_at_period_end=True) — the customer keeps access through what
    they already paid for. The actual status flip to CANCELLED still only
    happens via the customer.subscription.deleted webhook, preserving
    "webhook is the only path to a status change" — this endpoint only
    records the request and tells Stripe not to renew.
    """
    sub = entitlements.get_active_subscription(db, current_user.organization_id)
    if sub is None or not sub.stripe_subscription_id:
        raise NotFoundException("Subscription")

    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        stripe.Subscription.modify(
            sub.stripe_subscription_id, cancel_at_period_end=True,
            idempotency_key=idem_key("cancel", sub.stripe_subscription_id, time_bucket(2)),
        )
    except stripe.error.StripeError as e:
        raise BadRequestException(f"Stripe cancellation error: {str(e)}")

    sub.cancel_requested_at = datetime.utcnow()
    db.add(sub)
    db.add(BillingCommercialAuditEvent(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        event_type="CANCELLATION_REQUESTED",
        payload={"stripe_subscription_id": sub.stripe_subscription_id, "effective_at_period_end": sub.current_period_end.isoformat()},
    ))
    db.commit()
    from app.modules.billing import lifecycle_emails
    billing_notifications.safe_notify(lifecycle_emails.notify_cancellation_scheduled, db, sub)
    return {
        "success": True,
        "message": "Cancellation scheduled. You'll retain access until the end of your current billing period.",
        "access_until": sub.current_period_end,
    }


# ── Invoices & invoice explanation (Step 3 / Part 7) ────────────────────

@router.get("/my-subscription/invoices")
def list_my_invoices(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """The caller's own invoices, newest first — feeds the Subscription
    page's Invoices tab. total/tax_amount/currency/status only; the full
    per-employee breakdown is a separate call
    (GET .../invoice-explanation/{invoice_id}) so this list stays cheap."""
    from app.modules.billing.models import BillingInvoice

    invoices = (
        db.query(BillingInvoice)
        .filter(BillingInvoice.organization_id == current_user.organization_id)
        .order_by(BillingInvoice.issued_at.desc())
        .all()
    )
    from app.modules.billing.models import BillingDocument, BillingDocumentKind
    docs = {d.billing_invoice_id: d.id for d in db.query(BillingDocument).filter(
        BillingDocument.organization_id == current_user.organization_id,
        BillingDocument.kind == BillingDocumentKind.INVOICE.value,
        BillingDocument.pdf_bytes.isnot(None)).order_by(BillingDocument.id.desc()).all() if d.billing_invoice_id}
    return {
        "invoices": [
            {
                "id": inv.id,
                "stripe_invoice_id": inv.stripe_invoice_id,
                "status": inv.status,
                "total": inv.total,
                "tax_amount": inv.tax_amount,
                "currency": inv.currency,
                "issued_at": inv.issued_at,
                "document_id": docs.get(inv.id),
                "payable": inv.status in ("OPEN", "PAST_DUE", "OVERDUE", "FAILED"),
                "number": inv.number, "due_date": inv.due_date, "paid_at": inv.paid_at,
                "subtotal": inv.subtotal, "amount_credited": inv.amount_credited, "amount_refunded": inv.amount_refunded,
            }
            for inv in invoices
        ],
    }


class InvoiceResendRequest(BaseModel):
    # "both" (receipt + invoice), "invoice" or "receipt"; a failed invoice
    # always resends its payment-failed notice with the retry link.
    kind: str = "both"


def _resend_kinds(kind: str):
    kind = (kind or "both").lower()
    if kind not in ("both", "invoice", "receipt"):
        raise BadRequestException("kind must be one of: both, invoice, receipt.")
    return ("receipt", "invoice") if kind == "both" else (kind,)


def _own_invoice(db: Session, organization_id: int, invoice_id: int):
    from app.modules.billing.models import BillingInvoice

    invoice = db.query(BillingInvoice).filter(
        BillingInvoice.id == invoice_id, BillingInvoice.organization_id == organization_id,
    ).first()
    if invoice is None:
        raise NotFoundException("Invoice", invoice_id)
    return invoice


@router.get("/my-notifications")
def my_notifications(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    """The bell: the caller's own in-app notifications, newest first, plus the unread count."""
    from app.modules.billing import inapp
    return inapp.list_for_user(db, current_user.id)


@router.post("/my-notifications/read-all")
def my_notifications_read_all(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.billing import inapp
    return {"marked": inapp.mark_read(db, current_user.id)}


@router.post("/my-notifications/{notification_id}/read")
def my_notification_read(notification_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    from app.modules.billing import inapp
    return {"marked": inapp.mark_read(db, current_user.id, notification_id)}


@router.get("/my-subscription/documents")
def list_my_documents(db: Session = Depends(get_db), current_user=Depends(get_current_org_admin)):
    """Every billing document the caller's organization received: invoices, receipts, credit notes, order forms."""
    from app.modules.billing import documents

    rows, _ = documents.list_documents(db, organization_id=current_user.organization_id, limit=200)
    return {"documents": [documents.document_summary(r) for r in rows]}


@router.get("/my-subscription/documents/{document_id}/pdf")
def download_my_document(document_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_org_admin)):
    """A Zoiko document streams its stored PDF (own organization only); a Stripe invoice returns Stripe's links."""
    from fastapi.responses import Response
    from app.modules.billing.models import BillingDocument, BillingInvoice

    document = (db.query(BillingDocument).filter(BillingDocument.id == document_id,
                                                 BillingDocument.organization_id == current_user.organization_id).first())
    if document is None:
        raise NotFoundException("Document", document_id)
    if document.pdf_bytes:
        filename = f"{document.number or f'document-{document.id}'}.pdf"
        return Response(content=document.pdf_bytes, media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    invoice = (db.query(BillingInvoice).filter(BillingInvoice.id == document.billing_invoice_id).first()
               if document.billing_invoice_id else None)
    links = billing_notifications.invoice_links(invoice) if invoice is not None else {}
    url = links.get("pdfUrl") or links.get("hostedUrl")
    if not url:
        raise NotFoundException("Document PDF", document_id)
    return {"url": url, **links}


@router.get("/my-subscription/invoices/{invoice_id}/download")
def get_my_invoice_download(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_org_admin),
):
    """Stripe's PDF + hosted-page links for one of the caller's invoices
    (read live from Stripe; never stored)."""
    invoice = _own_invoice(db, current_user.organization_id, invoice_id)
    links = billing_notifications.invoice_links(invoice)
    if not links["pdfUrl"] and not links["hostedUrl"]:
        raise NotFoundException("Invoice PDF", invoice_id)
    return links


@router.post("/my-subscription/invoices/{invoice_id}/resend")
def resend_my_invoice(
    invoice_id: int,
    body: Optional[InvoiceResendRequest] = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_org_admin),
):
    """Resend the invoice and/or payment receipt to the organization's
    billing contacts. Sends immediately and reports each recipient's real
    outcome (sent / failed / not_delivered)."""
    invoice = _own_invoice(db, current_user.organization_id, invoice_id)
    results = billing_notifications.resend_invoice_emails(
        db, invoice, kinds=_resend_kinds((body or InvoiceResendRequest()).kind), actor_user_id=current_user.id,
    )
    return {"results": results}


@router.get("/my-subscription/email-log")
def get_my_billing_email_log(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_org_admin),
):
    """Every billing / welcome email sent for the caller's organization:
    type, recipient, status, attempts, error, timestamp."""
    return {"emails": billing_notifications.email_log(db, current_user.organization_id, limit=limit)}


@router.get("/my-subscription/invoice-explanation/{invoice_id}")
def get_my_invoice_explanation(
    invoice_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """A specific invoice of the caller's own org, explained: which
    employees it billed for, and who was excluded (and why), per Part 7."""
    from app.modules.billing.models import BillingInvoice
    from app.modules.billing.invoice_explanation import build_invoice_explanation

    invoice = (
        db.query(BillingInvoice)
        .filter(BillingInvoice.id == invoice_id, BillingInvoice.organization_id == current_user.organization_id)
        .first()
    )
    if invoice is None:
        raise NotFoundException("Invoice", invoice_id)
    return build_invoice_explanation(db, invoice)


@router.get("/my-subscription/invoice-explanation")
def get_my_latest_invoice_explanation(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Convenience alias for the caller's most recent invoice — kept
    alongside the explicit {invoice_id} route above rather than replaced,
    since it's a real, already-used shortcut (no invoice id needed for the
    common "what did my last bill cover" question)."""
    from app.modules.billing.models import BillingInvoice
    from app.modules.billing.invoice_explanation import build_invoice_explanation

    invoice = (
        db.query(BillingInvoice)
        .filter(BillingInvoice.organization_id == current_user.organization_id)
        .order_by(BillingInvoice.issued_at.desc())
        .first()
    )
    if invoice is None:
        raise NotFoundException("Invoice")
    return build_invoice_explanation(db, invoice)
