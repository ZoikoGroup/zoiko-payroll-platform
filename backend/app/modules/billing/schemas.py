"""
modules/billing/schemas.py
---------------------------
Pydantic v2 schemas for the billing data model (see models.py). One
Create/Update/Response set per table added in Prompt 1, mirroring the
plain, explicit style used in organizations/schemas.py — snake_case field
names, `from_attributes=True` on every Response schema, no aliasing
gymnastics, and no business logic (validation of things like "a PUBLISHED
plan version is immutable" belongs in the service layer, not here).

This module does not import from or modify payroll, organizations, auth, or
super_admin schemas/models.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.modules.billing.models import (
    BillingAuthority,
    CatalogItemStatus,
    DunningStage,
    PlanVersionStatus,
    SubscriptionStatus,
)


# ── Plan catalog ─────────────────────────────────────────────────────────

class BillingPlanCreate(BaseModel):
    """Any code matching ^[A-Z0-9_]{2,30}$ (the four legacy codes still do).
    Uniqueness is checked by the service; the code never changes once a
    version has been published."""
    code: str
    name: str = Field(..., min_length=1, max_length=100)

    @field_validator("code")
    @classmethod
    def _valid_code(cls, v: str) -> str:
        from app.modules.billing.plan_catalog import PLAN_CODE_MESSAGE, PLAN_CODE_RE
        if not PLAN_CODE_RE.match(v or ""):
            raise ValueError(PLAN_CODE_MESSAGE)
        return v


class BillingPlanUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)


class BillingPlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    created_at: datetime
    updated_at: datetime


class BillingPlanVersionCreate(BaseModel):
    plan_id: int
    version: int
    feature_set: Optional[dict] = None
    scale_limits: Optional[dict] = None


class BillingPlanVersionUpdate(BaseModel):
    """Only meaningful while the version is still DRAFT/APPROVED — the
    service layer (plan_catalog.publish_plan_version) is the only path
    that may move a version to PUBLISHED, and a PUBLISHED version must
    never be updated through this schema again."""

    feature_set: Optional[dict] = None
    scale_limits: Optional[dict] = None
    status: Optional[PlanVersionStatus] = None


class BillingPlanVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plan_id: int
    version: int
    status: str
    published_at: Optional[datetime] = None
    feature_set: Optional[dict] = None
    scale_limits: Optional[dict] = None
    created_at: datetime
    updated_at: datetime


class BillingEntitlementFlagCreate(BaseModel):
    plan_version_id: int
    feature_key: str = Field(..., min_length=1, max_length=100)
    limit_value: Optional[int] = None


class BillingEntitlementFlagUpdate(BaseModel):
    limit_value: Optional[int] = None


class BillingEntitlementFlagResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plan_version_id: int
    feature_key: str
    limit_value: Optional[int] = None
    created_at: datetime


class BillingEntitlementOverrideCreate(BaseModel):
    organization_id: int
    feature_key: str = Field(..., min_length=1, max_length=100)
    limit_value: Optional[int] = None
    granted_by_user_id: int
    reason: str = Field(..., min_length=1)
    expires_at: datetime


class BillingEntitlementOverrideUpdate(BaseModel):
    limit_value: Optional[int] = None
    reason: Optional[str] = Field(None, min_length=1)
    expires_at: Optional[datetime] = None


class BillingEntitlementOverrideResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    feature_key: str
    limit_value: Optional[int] = None
    granted_by_user_id: int
    reason: str
    expires_at: datetime
    created_at: datetime


# ── Subscriptions ────────────────────────────────────────────────────────

class BillingSubscriptionCreate(BaseModel):
    organization_id: int
    plan_version_id: int
    billing_authority: BillingAuthority = BillingAuthority.STANDALONE
    status: SubscriptionStatus = SubscriptionStatus.TRIALING
    current_period_start: datetime
    current_period_end: datetime
    stripe_subscription_id: Optional[str] = None


class BillingSubscriptionUpdate(BaseModel):
    plan_version_id: Optional[int] = None
    billing_authority: Optional[BillingAuthority] = None
    status: Optional[SubscriptionStatus] = None
    current_period_start: Optional[datetime] = None
    current_period_end: Optional[datetime] = None
    stripe_subscription_id: Optional[str] = None


class BillingSubscriptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    # None on the ENTERPRISE_ORDER_FORM route — Enterprise is never plan-versioned.
    plan_version_id: Optional[int] = None
    # The plan that takes over at the first successful charge (trial /
    # incomplete sign-up); plan_version_id is the effective plan.
    scheduled_plan_version_id: Optional[int] = None
    billing_authority: str
    status: str
    current_period_start: datetime
    current_period_end: datetime
    stripe_subscription_id: Optional[str] = None
    cancel_requested_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class BillingSubscriptionItemCreate(BaseModel):
    subscription_id: int
    component_type: str = Field(..., min_length=1, max_length=50)
    unit_price_catalog_ref: Optional[int] = None
    quantity: int = 1


class BillingSubscriptionItemUpdate(BaseModel):
    unit_price_catalog_ref: Optional[int] = None
    quantity: Optional[int] = None


class BillingSubscriptionItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    subscription_id: int
    component_type: str
    unit_price_catalog_ref: Optional[int] = None
    quantity: int
    created_at: datetime
    updated_at: datetime


class BillingPriceCatalogItemCreate(BaseModel):
    catalog_version: str = Field(..., min_length=1, max_length=30)
    component_type: str = Field(..., min_length=1, max_length=50)
    currency: str = Field(..., min_length=3, max_length=3)
    unit_amount: Decimal
    status: CatalogItemStatus = CatalogItemStatus.DRAFT


class BillingPriceCatalogItemUpdate(BaseModel):
    unit_amount: Optional[Decimal] = None
    status: Optional[CatalogItemStatus] = None


class BillingPriceCatalogItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    catalog_version: str
    component_type: str
    currency: str
    unit_amount: Decimal
    status: str
    created_at: datetime
    updated_at: datetime


# ── Billable Worker Month (BWM) ──────────────────────────────────────────

class BillingWorkerMonthRecordCreate(BaseModel):
    organization_id: int
    employer_entity_id: Optional[int] = None
    payroll_employee_id: int
    billing_month: date
    counted: bool = True
    reason_code: Optional[str] = None


class BillingWorkerMonthRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    employer_entity_id: Optional[int] = None
    payroll_employee_id: int
    billing_month: date
    counted: bool
    reason_code: Optional[str] = None
    created_at: datetime


# ── Invoicing ────────────────────────────────────────────────────────────

class BillingInvoiceCreate(BaseModel):
    organization_id: int
    subscription_id: Optional[int] = None
    stripe_invoice_id: Optional[str] = None
    status: str
    total: Decimal
    tax_amount: Decimal = Decimal("0")
    currency: str = Field(..., min_length=3, max_length=3)
    issued_at: Optional[datetime] = None


class BillingInvoiceUpdate(BaseModel):
    status: Optional[str] = None
    stripe_invoice_id: Optional[str] = None
    issued_at: Optional[datetime] = None


class BillingInvoiceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    subscription_id: Optional[int] = None
    stripe_invoice_id: Optional[str] = None
    status: str
    total: Decimal
    tax_amount: Decimal
    currency: str
    issued_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class BillingInvoiceLineCreate(BaseModel):
    invoice_id: int
    description: str = Field(..., min_length=1, max_length=255)
    component_type: str = Field(..., min_length=1, max_length=50)
    quantity: int
    unit_amount: Decimal
    line_total: Decimal


class BillingInvoiceLineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    invoice_id: int
    description: str
    component_type: str
    quantity: int
    unit_amount: Decimal
    line_total: Decimal
    created_at: datetime


class BillingCreditNoteCreate(BaseModel):
    invoice_id: int
    reason: str = Field(..., min_length=1)
    amount: Decimal
    approved_by_user_id: int


class BillingCreditNoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    invoice_id: int
    reason: str
    amount: Decimal
    approved_by_user_id: int
    created_at: datetime


# ── Dunning ──────────────────────────────────────────────────────────────

class BillingDunningStateCreate(BaseModel):
    organization_id: int
    stage: DunningStage = DunningStage.RETRY
    in_flight_run_guard: bool = False


class BillingDunningStateUpdate(BaseModel):
    stage: Optional[DunningStage] = None
    in_flight_run_guard: Optional[bool] = None


class BillingDunningStateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    stage: str
    entered_at: datetime
    in_flight_run_guard: bool
    created_at: datetime
    updated_at: datetime


# ── Audit ────────────────────────────────────────────────────────────────
# Append-only — no BillingCommercialAuditEventUpdate exists, matching how
# EmployeeStatutoryProfile (payroll/models.py) and AssistAuditEvent
# (assist/models.py) offer no update schema for their own append-only rows.

class BillingCommercialAuditEventCreate(BaseModel):
    organization_id: Optional[int] = None
    actor_user_id: Optional[int] = None
    event_type: str = Field(..., min_length=1, max_length=80)
    payload: Optional[dict] = None


class BillingCommercialAuditEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: Optional[int] = None
    actor_user_id: Optional[int] = None
    event_type: str
    payload: Optional[dict] = None
    created_at: datetime


class BillingAuditEventListResponse(BaseModel):
    events: list[BillingCommercialAuditEventResponse]
    total: int


# ── Router request/response shapes (Prompt 3) ─────────────────────────────
# These are thin, path/current_user-aware variants of the Create schemas
# above — e.g. a plan version's create body never repeats {plan_id} once
# it's already in the URL. The table-mirroring Create/Update/Response
# schemas above remain the source of truth for each table's own shape.

class BillingPlanVersionCreateRequest(BaseModel):
    """Body for POST /super-admin/billing/plans/{plan_id}/versions.
    `version` is not accepted here — plan_catalog.create_plan_version
    auto-assigns the next version number for the plan, so a new DRAFT
    version is always a deliberate, server-numbered append, never a
    client-chosen number that could collide."""

    feature_set: Optional[dict] = None
    scale_limits: Optional[dict] = None


class BillingPlanVersionStatusTransition(BaseModel):
    """Body for PUT /super-admin/billing/plan-versions/{id}/status. Only
    DRAFT->APPROVED and APPROVED->PUBLISHED are valid targets; any other
    requested status is rejected by the router with 400."""

    status: PlanVersionStatus


class BillingEntitlementFlagCreateRequest(BaseModel):
    """Body for POST /super-admin/billing/plan-versions/{id}/entitlement-flags."""

    feature_key: str = Field(..., min_length=1, max_length=100)
    limit_value: Optional[int] = None


class BillingEntitlementOverrideCreateRequest(BaseModel):
    """Body for POST /super-admin/billing/organizations/{org_id}/entitlement-overrides.
    `organization_id` comes from the URL and `granted_by_user_id` from the
    authenticated super admin — neither is accepted in the body."""

    feature_key: str = Field(..., min_length=1, max_length=100)
    limit_value: Optional[int] = None
    reason: str = Field(..., min_length=1)
    expires_at: datetime

    # The change would leave the org with more active countries than the new
    # limit allows: refused (409) unless a Super Admin overrides it with a
    # reason, which is written to the billing audit log.
    override_country_limit: bool = False
    override_reason: Optional[str] = Field(None, max_length=500)


class BillingPriceComponentResponse(BaseModel):
    """One line of a plan's price breakdown, resolved from a PUBLISHED
    billing_price_catalog_items row. component_type identifies the component
    (for flat plans it is the plan code itself, e.g. "PROFESSIONAL"; add-ons
    use a suffixed value once they exist, e.g. "BUSINESS:BWM")."""

    component_type: str
    currency: str
    unit_amount: Decimal


class BillingPublishedPlanResponse(BaseModel):
    """GET /billing/plans — one entry per plan that currently has a
    PUBLISHED version, with that version's entitlement flags resolved.
    Price data comes from the PUBLISHED price catalog
    (billing_price_catalog_items) — monthly_price_usd is the sum of the
    plan's published components and price_components carries the per-line
    breakdown for the frontend's multi-component view. Neither is inferred
    from any hardcoded table in the application layer."""

    plan_id: int
    code: str
    name: str
    plan_version_id: int
    version: int
    published_at: Optional[datetime] = None
    feature_set: Optional[dict] = None
    scale_limits: Optional[dict] = None
    entitlement_flags: dict = {}
    monthly_price_usd: float = 0.0
    price_components: List[BillingPriceComponentResponse] = []


class BillingMySubscriptionResponse(BaseModel):
    """GET /billing/my-subscription."""

    subscription: BillingSubscriptionResponse
    entitlement_flags: dict = {}
    # Country entitlement usage: {"used", "limit" (None = unlimited),
    # "countries": [{code, name, status, isPrimary}]} — see
    # billing/jurisdiction_entitlement.py.
    country_usage: Optional[dict] = None
    # Resolved server-side (billing/plan_resolver.py) so the Subscription page
    # never infers the plan itself. These describe the EFFECTIVE plan - what
    # the org gets now (Core during a trial or an unpaid sign-up).
    plan_code: Optional[str] = None
    plan_name: Optional[str] = None
    # Effective plan's catalog list price per month; None for Enterprise.
    monthly_price_usd: Optional[Decimal] = None
    # plan_resolver.resolve_commercial_state(): status, effective_plan,
    # entitlements, scheduled_plan, scheduled_price, currency, trial_end,
    # next_charge_date, signup_path (+ *_inferred flags), ...
    commercial_state: Optional[dict] = None
    # TRIALING — a no-card evaluation, or a paid plan whose first charge is
    # deferred (has_payment_method tells the two apart).
    is_trial: bool = False
    # A Stripe subscription (card on file) exists for this organization.
    has_payment_method: bool = False
    # The plan the admin was looking at when they started the evaluation
    # (recorded on the audit event; superseded by commercial_state.scheduled_plan).
    intended_plan_code: Optional[str] = None


class BillingTrialStatusResponse(BaseModel):
    """GET /billing/trial-status — lightweight banner payload. Null/absent
    when the org has no subscription, so the frontend trial banner simply
    doesn't render instead of erroring."""

    status: str
    current_period_start: datetime
    current_period_end: datetime
    # Effective plan (Core during a trial) and the plan scheduled after it.
    plan_code: Optional[str] = None
    scheduled_plan_code: Optional[str] = None
    # Card on file (Stripe subscription) — the banner must not ask an org
    # that already chose and paid for a plan to "Choose Plan" again.
    has_payment_method: bool = False


class BillingDunningStatusResponse(BaseModel):
    """GET /billing/dunning-status — lightweight payment-issue banner
    payload (blocker #17 / Step 4). Null/absent when the org has no
    BillingDunningState row at all, so the frontend banner simply doesn't
    render rather than erroring — the common case, since a row only exists
    once invoice.payment_failed has fired at least once."""

    stage: str
    entered_at: datetime
    in_flight_run_guard: bool


class BillingPortalResponse(BaseModel):
    """POST /billing/my-subscription/billing-portal — a one-time Stripe
    Billing Portal URL so the org admin can update their payment method
    without Zoiko ever touching card details."""

    portal_url: str


# ── Trial lifecycle (Prompt 5) ──────────────────────────────────────────────

class TrialExpirySweepResult(BaseModel):
    """POST /super-admin/billing/trial-expiry-run — per-run summary. All
    counts are organizations moved this run; idempotent re-runs converge to
    zeros rather than double-counting already-transitioned orgs."""

    scanned: int
    grace_started: list[int]
    closed: list[int]


class ConvertTrialRequest(BaseModel):
    """Body for POST /super-admin/billing/organizations/{org_id}/convert-trial.
    `organization_id` comes from the URL; only the target plan version is
    accepted in the body."""

    plan_version_id: int = Field(..., gt=0)

    # The change would leave the org with more active countries than the new
    # limit allows: refused (409) unless a Super Admin overrides it with a
    # reason, which is written to the billing audit log.
    override_country_limit: bool = False
    override_reason: Optional[str] = Field(None, max_length=500)


class BillingCheckoutRequest(BaseModel):
    """POST /billing/checkout — tenant-facing checkout request."""
    plan_code: str = Field(..., min_length=1, max_length=30)
    # Legacy, ignored: a paid sign-up is charged now; only an organization
    # already in a free trial has its first charge at the trial end (decided
    # server-side). Kept so older clients' requests still validate.
    service_commencement_at: Optional[datetime] = None
    # Legacy, ignored: a plan with fewer countries than the org uses is now
    # refused outright (409 downgrade_exceeds_country_limit) — remove
    # countries first. Kept so older clients' requests still validate.
    acknowledge_country_pause: bool = False


class BillingCheckoutResponse(BaseModel):
    """POST /billing/checkout — either a Stripe Checkout URL to redirect to
    (first subscription / trial conversion), or, for an org that already has
    an active paid Stripe subscription, an in-place plan change
    (plan_changed=True, no redirect — Stripe prorates the difference)."""
    checkout_url: Optional[str] = None
    plan_changed: bool = False
    plan_code: Optional[str] = None
    message: Optional[str] = None
    # Plan-change outcomes that are NOT an immediate change (plan_change.py):
    payment_required: bool = False      # upgrade invoiced; the plan changes only when payment_url is paid
    needs_card: bool = False            # no card on file; payment_url opens Stripe to add one
    payment_url: Optional[str] = None
    scheduled: bool = False             # downgrade scheduled for the period end
    effective_on: Optional[str] = None


class BillingCheckoutConfirmRequest(BaseModel):
    """POST /billing/checkout/confirm — the Stripe Checkout Session id that
    Stripe appends to the success_url as `session_id`."""
    session_id: str = Field(..., min_length=1, max_length=255)


class BillingCheckoutConfirmResponse(BaseModel):
    """POST /billing/checkout/confirm — the subscription state after
    reconciling the Checkout Session with Stripe.

    `deferred` is True when the plan was bought with a future
    service_commencement_at (the 30-day-trial signup): the subscription is
    TRIALING and the org stays an EVALUATION workspace until the first real
    charge, which is expected and still gives full payroll access.
    """

    status: str
    workspace_type: str
    plan_code: Optional[str] = None
    deferred: bool = False
    trial_ends_at: Optional[datetime] = None


class BillingStartTrialRequest(BaseModel):
    """POST /billing/start-trial — optional: the plan the admin chose. It
    becomes the trial's scheduled plan; the trial itself runs on Core."""
    plan_code: Optional[str] = Field(None, max_length=30)


class BillingStartTrialResponse(BaseModel):
    """POST /billing/start-trial — response confirming the org's 30-day free
    trial (Core now, the chosen plan scheduled), no Stripe/card involved."""
    workspace_type: str
    trial_ends_at: datetime
    effective_plan_code: Optional[str] = None
    scheduled_plan_code: Optional[str] = None


class BillingCancelRequest(BaseModel):
    """POST /billing/cancel — tenant-facing, org admin only. No body fields
    today (cancellation is always "at period end") — kept as its own empty
    model so a future reason/feedback field doesn't need a breaking change."""
    pass


class EnterpriseOrderFormCreate(BaseModel):
    """Body for POST /super-admin/billing/organizations/{organization_id}/order-form."""
    # E3: the customer's OWN reference, optional. The contract's ID is the auto ZP-OF number. Blank is stored as "-".
    contract_reference: str = Field("-", max_length=100)
    negotiated_scale_limits: dict
    negotiated_price_terms: dict
    term_start: date
    term_end: Optional[date] = None

    # The change would leave the org with more active countries than the new
    # limit allows: refused (409) unless a Super Admin overrides it with a
    # reason, which is written to the billing audit log.
    override_country_limit: bool = False
    override_reason: Optional[str] = Field(None, max_length=500)
    # A1: required when the form is recorded as signed (that path emails the customer); true / false.
    send_email: Optional[bool] = None


class EnterpriseOrderFormResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    contract_reference: str
    negotiated_scale_limits: dict
    negotiated_price_terms: dict
    term_start: date
    term_end: Optional[date] = None
    signed_by: Optional[int] = None
    acceptance_status: str = "ACCEPTED"
    sent_at: Optional[datetime] = None
    accepted_at: Optional[datetime] = None
    created_at: datetime


class EnterpriseOrderFormDetailResponse(BaseModel):
    """One org's signed Order Form with the display-friendly org name
    attached — shared by GET /super-admin/billing/order-forms (list) and
    GET /super-admin/billing/organizations/{organization_id}/order-form
    (detail), both Super Admin only."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    organization_name: str
    contract_reference: str
    negotiated_scale_limits: dict
    negotiated_price_terms: dict
    term_start: date
    term_end: Optional[date] = None
    signed_by: Optional[int] = None
    created_at: datetime


class EnterpriseOrderFormListResponse(BaseModel):
    """GET /super-admin/billing/order-forms — every recorded Order Form,
    newest first (no pagination: one row per org, unique by design)."""
    order_forms: List[EnterpriseOrderFormDetailResponse]
    total: int


class EnterpriseOrderFormChange(BaseModel):
    """POST .../order-form/change - amend (mid-term) or renew (new term).
    Omitted fields keep their current value."""
    change: str = Field(..., pattern="^(AMENDED|RENEWED)$")
    reason: str = Field(..., min_length=1, max_length=500)
    contract_reference: Optional[str] = Field(None, min_length=1, max_length=100)
    negotiated_scale_limits: Optional[dict] = None
    negotiated_price_terms: Optional[dict] = None
    term_start: Optional[date] = None
    term_end: Optional[date] = None
    clear_term_end: bool = False
    override_country_limit: bool = False
    override_reason: Optional[str] = Field(None, max_length=500)
    send_email: Optional[bool] = None    # A1: required - amend / renew email the customer


class EnterpriseOrderFormEnd(BaseModel):
    """POST .../order-form/end - terminate the contract now."""
    reason: str = Field(..., min_length=1, max_length=500)


class ContractInvoiceCreate(BaseModel):
    """POST .../order-form/invoice - a Zoiko invoice for one contract period.
    amount/currency default to the contract's fee per billing period."""
    period_start: date
    period_end: date
    amount: Optional[Decimal] = Field(None, gt=0)
    currency: Optional[str] = Field(None, min_length=3, max_length=3)
    note: Optional[str] = Field(None, max_length=300)
    due_date: Optional[date] = None      # default: issue date + the contract's / default payment terms
    due_date_reason: Optional[str] = Field(None, max_length=300)   # required when due_date differs from the terms
    send_email: Optional[bool] = None    # A1: required - true emails the billing contacts, false issues silently


class InvoiceMarkPaid(BaseModel):
    """POST .../invoices/{invoice_id}/mark-paid - a manual invoice was paid."""
    paid_on: date
    method: str = Field(..., description="bank_transfer | card | other")
    payment_reference: Optional[str] = Field(None, max_length=200)
    reason: str = Field(..., min_length=5, max_length=500)
    send_email: Optional[bool] = None


class BillingRefundRequest(BaseModel):
    """POST /super-admin/billing/organizations/{organization_id}/refund."""
    stripe_invoice_id: str = Field(..., min_length=1)
    amount_cents: Optional[int] = Field(None, gt=0, description="Omit for a full refund")
    reason: str = Field(..., min_length=1)
    # One per dialog open (UI generates it). Same id => Stripe returns the
    # first result instead of creating a second refund.
    request_id: Optional[str] = Field(None, min_length=8, max_length=64)


class BillingCreditNoteIssueRequest(BaseModel):
    """POST /super-admin/billing/organizations/{organization_id}/credit-note.
    Named distinctly from the pre-existing BillingCreditNoteCreate (which
    takes our own internal invoice_id) — this one takes the Stripe invoice
    id, since that's what a human operator looking at the Stripe dashboard
    actually has in hand; the endpoint resolves it to our own BillingInvoice
    row internally."""
    stripe_invoice_id: Optional[str] = Field(None, min_length=1)
    invoice_id: Optional[int] = None          # our own invoice id: the way to credit a manually billed (non-Stripe) invoice
    amount_cents: int = Field(..., gt=0)
    reason: str = Field(..., min_length=1)
    request_id: Optional[str] = Field(None, min_length=8, max_length=64)

    @model_validator(mode="after")
    def _one_invoice_reference(self):
        if not self.stripe_invoice_id and self.invoice_id is None:
            raise ValueError("Give the invoice to credit (stripe_invoice_id or invoice_id).")
        return self
