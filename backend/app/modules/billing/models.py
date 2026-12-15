"""
modules/billing/models.py
--------------------------
SQLAlchemy ORM models for the Zoiko Payroll Commercial Layer (billing).

This module owns the billing data model described in the Commercial Layer
Implementation Blueprint §2.2 "New billing tables":

  - BillingPlan                    → immutable catalog of plan classes (CORE/
                                       PROFESSIONAL/BUSINESS/ENTERPRISE)
  - BillingPlanVersion              → a specific, versioned snapshot of a plan;
                                       immutable at the application layer once
                                       status=PUBLISHED
  - BillingEntitlementFlag          → normalized, queryable feature keys per
                                       plan version (denormalized from
                                       BillingPlanVersion.feature_set for fast
                                       lookups on the entitlement check path)
  - BillingEntitlementOverride      → temporary, time-boxed per-org entitlement
                                       overrides
  - BillingSubscription             → one active commercial relationship per org
  - BillingSubscriptionItem         → variable components on a subscription
                                       (BWM rate, entity packs, jurisdiction
                                       packs, add-ons)
  - BillingPriceCatalogItem         → versioned, approved price book — the only
                                       table a monetary unit_amount may live in
                                       across the whole app
  - BillingWorkerMonthRecord        → one row per employment relationship per
                                       billing month (BWM engine output; this
                                       module only stores the record, it does
                                       not compute it)
  - BillingInvoice                  → one invoice per org per billing cycle
  - BillingInvoiceLine              → individual line items on an invoice
  - BillingCreditNote                → a credit issued against an invoice
  - BillingDunningState              → current dunning stage per org
  - OrganizationJurisdiction         → country entitlement ledger (which
                                       countries an org may employ/run payroll
                                       in, capped by max_jurisdictions)
  - BillingCommercialAuditEvent      → append-only audit trail for commercial
                                       (billing/entitlement/subscription) events

This module does not import from or modify payroll, organizations, auth, or
super_admin models — it only references their primary keys via ForeignKey.
"""

import enum
from datetime import datetime

from sqlalchemy import event
from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)

from app.database import Base


# ── Enums ────────────────────────────────────────────────────────────────

class PlanCode(str, enum.Enum):
    CORE = "CORE"
    PROFESSIONAL = "PROFESSIONAL"
    BUSINESS = "BUSINESS"
    ENTERPRISE = "ENTERPRISE"


class PlanVersionStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    PUBLISHED = "PUBLISHED"
    RETIRED = "RETIRED"


class BillingAuthority(str, enum.Enum):
    STANDALONE = "STANDALONE"
    ZOIKO_ONE_BUNDLE = "ZOIKO_ONE_BUNDLE"
    ENTERPRISE_ORDER_FORM = "ENTERPRISE_ORDER_FORM"


class SubscriptionStatus(str, enum.Enum):
    TRIALING = "TRIALING"
    ACTIVE = "ACTIVE"
    PAST_DUE = "PAST_DUE"
    SUSPENDED = "SUSPENDED"
    CANCELLED = "CANCELLED"
    # A paid sign-up whose first payment has not succeeded yet (Stripe
    # "incomplete", or a Checkout paid by a delayed method). Core access
    # until it succeeds; never turned into a trial.
    INCOMPLETE = "INCOMPLETE"


class CatalogItemStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    PUBLISHED = "PUBLISHED"
    RETIRED = "RETIRED"   # replaced by a newer published price


class DunningStage(str, enum.Enum):
    RETRY = "RETRY"
    RESTRICT_EXPANSION = "RESTRICT_EXPANSION"
    RESTRICT_NEW_RUN = "RESTRICT_NEW_RUN"
    READ_ONLY = "READ_ONLY"


# ── Plan catalog ─────────────────────────────────────────────────────────

class BillingPlan(Base):
    """Immutable catalog of plan classes (CORE/PROFESSIONAL/BUSINESS/ENTERPRISE)."""
    __tablename__ = "billing_plans"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(30), unique=True, nullable=False)
    name = Column(String(100), nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<BillingPlan id={self.id} code={self.code}>"


class BillingPlanVersion(Base):
    """A specific, versioned snapshot of a plan.

    Once status == PlanVersionStatus.PUBLISHED, this row is immutable at the
    application layer — the service layer must reject any update to a
    published version and require a new version instead. Not enforced via a
    DB trigger.
    """
    __tablename__ = "billing_plan_versions"

    id = Column(Integer, primary_key=True, index=True)
    plan_id = Column(Integer, ForeignKey("billing_plans.id", ondelete="CASCADE"), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    status = Column(String(20), default=PlanVersionStatus.DRAFT.value, nullable=False)
    published_at = Column(DateTime, nullable=True)
    feature_set = Column(JSON, nullable=True)
    scale_limits = Column(JSON, nullable=True)
    stripe_price_id = Column(String(100), nullable=True, index=True)
    # Maker-checker (Batch A item 5). created_by is always recorded; approver /
    # publisher are recorded when the human (HTTP) path ran with enforcement.
    # NULL = legacy or system-seeded, never a person who authored the version.
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    published_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("plan_id", "version", name="uq_billing_plan_version_plan_version"),
        CheckConstraint(
            "(approved_by_user_id IS NULL OR created_by_user_id IS NULL OR approved_by_user_id <> created_by_user_id)"
            " AND (published_by_user_id IS NULL OR created_by_user_id IS NULL OR published_by_user_id <> created_by_user_id)",
            name="ck_plan_version_maker_checker"),
    )

    def __repr__(self):
        return f"<BillingPlanVersion id={self.id} plan_id={self.plan_id} version={self.version} status={self.status}>"


class BillingEntitlementFlag(Base):
    """Normalized, queryable feature keys per plan version.

    Denormalized from BillingPlanVersion.feature_set so the entitlement
    check path can query by feature_key without deserializing JSON.
    """
    __tablename__ = "billing_entitlement_flags"

    id = Column(Integer, primary_key=True, index=True)
    plan_version_id = Column(
        Integer, ForeignKey("billing_plan_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    feature_key = Column(String(100), nullable=False, index=True)
    # NULL means a boolean/unlimited flag (feature is simply on); a value
    # means a numeric limit (e.g. max_entities=1).
    limit_value = Column(Integer, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("plan_version_id", "feature_key", name="uq_billing_entitlement_flag_version_key"),
    )

    def __repr__(self):
        return f"<BillingEntitlementFlag id={self.id} plan_version_id={self.plan_version_id} key={self.feature_key}>"


class BillingEntitlementOverride(Base):
    """Temporary, time-boxed per-org entitlement override.

    expires_at is indexed so a future sweep job can cheaply find all
    overrides expiring before now (e.g. `WHERE expires_at < :now`).
    """
    __tablename__ = "billing_entitlement_overrides"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    feature_key = Column(String(100), nullable=False, index=True)
    limit_value = Column(Integer, nullable=True)
    granted_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    reason = Column(Text, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<BillingEntitlementOverride id={self.id} org_id={self.organization_id} key={self.feature_key} expires_at={self.expires_at}>"


# ── Subscriptions ────────────────────────────────────────────────────────

class BillingSubscription(Base):
    """One active commercial relationship for an org.

    v1 assumes exactly one active subscription per org — enforced via the
    unique constraint on organization_id.
    """
    __tablename__ = "billing_subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True, unique=True
    )
    # Nullable specifically for Part 12's ENTERPRISE_ORDER_FORM route — an
    # Enterprise org has no plan version at all, by design (its limits
    # come from EnterpriseOrderForm.negotiated_scale_limits instead — see
    # entitlements._resolve_entitlement). Every STANDALONE/ZOIKO_ONE_BUNDLE
    # subscription still always has a real plan_version_id in practice.
    plan_version_id = Column(Integer, ForeignKey("billing_plan_versions.id"), nullable=True, index=True)
    # plan_version_id above is the EFFECTIVE plan: what the org gets right
    # now (entitlements, limits, the "Current plan" card). While a
    # subscription is TRIALING or INCOMPLETE the effective plan is Core and
    # this column holds the plan that takes over at the first successful
    # charge (the "Scheduled plan"). Promoted into plan_version_id and
    # cleared by the first real payment (invoice.paid) or a Super Admin
    # trial conversion. NULL when nothing is scheduled.
    scheduled_plan_version_id = Column(Integer, ForeignKey("billing_plan_versions.id"), nullable=True)
    billing_authority = Column(String(30), default=BillingAuthority.STANDALONE.value, nullable=False)
    status = Column(String(20), default=SubscriptionStatus.TRIALING.value, nullable=False, index=True)
    current_period_start = Column(DateTime, nullable=False)
    current_period_end = Column(DateTime, nullable=False)
    # Set the first time the trial-expiry sweep observes an expired trial
    # (`current_period_end` in the past while status is still TRIALING),
    # marking the start of the GRACE_READONLY window. NULL until then.
    # Derived, not a parallel flag to Organization.is_active: a CLOSED trial
    # reuses Organization.is_active=False (see trial_lifecycle.py).
    grace_period_ends_at = Column(DateTime, nullable=True, index=True)
    stripe_subscription_id = Column(String(100), nullable=True, index=True)

    # Part 8 — set when the org admin requests cancellation; the actual
    # status flip to CANCELLED still only happens via the
    # customer.subscription.deleted webhook (preserving "webhook is the
    # only path to a status change"). This just records the request itself
    # and lets the customer keep access through what they already paid for
    # (cancel_at_period_end=True on the Stripe side).
    cancel_requested_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<BillingSubscription id={self.id} org_id={self.organization_id} status={self.status}>"


class BillingSubscriptionItem(Base):
    """A variable component on a subscription (BWM rate, entity packs,
    jurisdiction packs, add-ons)."""
    __tablename__ = "billing_subscription_items"

    id = Column(Integer, primary_key=True, index=True)
    subscription_id = Column(
        Integer, ForeignKey("billing_subscriptions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    component_type = Column(String(50), nullable=False)
    unit_price_catalog_ref = Column(Integer, ForeignKey("billing_price_catalog_items.id"), nullable=True, index=True)
    quantity = Column(Integer, default=1, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<BillingSubscriptionItem id={self.id} subscription_id={self.subscription_id} component_type={self.component_type}>"


class BillingPriceCatalogItem(Base):
    """Versioned, approved price book.

    The ONLY table a monetary unit_amount may live in across the whole app —
    every other billing table references a price via unit_price_catalog_ref
    rather than storing its own amount.
    """
    __tablename__ = "billing_price_catalog_items"

    id = Column(Integer, primary_key=True, index=True)
    catalog_version = Column(String(30), nullable=False, index=True)
    component_type = Column(String(50), nullable=False)
    currency = Column(String(3), nullable=False)
    unit_amount = Column(Numeric(12, 2), nullable=False)
    status = Column(String(20), default=CatalogItemStatus.DRAFT.value, nullable=False)
    # Maker-checker for price changes (Batch A item 5). NULL = seeded/legacy.
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    published_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    # Published rows of one component are SUMMED by the resolver, so a price
    # change must retire the row it replaces in the same step.
    replaces_item_id = Column(Integer, ForeignKey("billing_price_catalog_items.id"), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "(approved_by_user_id IS NULL OR created_by_user_id IS NULL OR approved_by_user_id <> created_by_user_id)"
            " AND (published_by_user_id IS NULL OR created_by_user_id IS NULL OR published_by_user_id <> created_by_user_id)",
            name="ck_price_item_maker_checker"),
    )

    def __repr__(self):
        return f"<BillingPriceCatalogItem id={self.id} catalog_version={self.catalog_version} component_type={self.component_type}>"


# ── Billable Worker Month (BWM) ──────────────────────────────────────────

class BillingWorkerMonthRecord(Base):
    """One row per employment relationship per billing month (BWM engine
    output). Write-only from this module's perspective — no BWM counting
    logic lives here.
    """
    __tablename__ = "billing_worker_month_records"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    # No employer-entity table exists yet in this repo. Store as a plain
    # nullable Integer for now; add a real ForeignKey once that table exists.
    employer_entity_id = Column(Integer, nullable=True)
    payroll_employee_id = Column(Integer, ForeignKey("payroll_employees.id"), nullable=False, index=True)
    billing_month = Column(Date, nullable=False)
    counted = Column(Boolean, default=True, nullable=False)
    reason_code = Column(String(50), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "organization_id", "payroll_employee_id", "billing_month",
            name="uq_billing_bwm_org_employee_month",
        ),
    )

    def __repr__(self):
        return f"<BillingWorkerMonthRecord id={self.id} org_id={self.organization_id} employee_id={self.payroll_employee_id} month={self.billing_month}>"


# ── Invoicing ────────────────────────────────────────────────────────────

class BillingInvoice(Base):
    __tablename__ = "billing_invoices"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    subscription_id = Column(Integer, ForeignKey("billing_subscriptions.id"), nullable=True, index=True)
    stripe_invoice_id = Column(String(100), nullable=True, index=True)
    status = Column(String(30), nullable=False)
    total = Column(Numeric(12, 2), nullable=False)
    # Part 5/§9 / Step 5 (blockers #8, #9) — Zoiko SUBSCRIPTION tax ONLY
    # (sales tax/VAT Stripe Tax calculates on THIS Zoiko invoice, via
    # automatic_tax in billing/router.py's create_checkout_session).
    # Zoiko subscription tax only — never aggregate with customer payroll
    # tax, employee deductions, or employer liabilities computed elsewhere
    # in this codebase (the Germany/US/etc. statutory tax engines under
    # modules/payroll/engine/, PayrollRun.total_taxes, or any payslip
    # figure) — those belong to a completely different legal entity's
    # obligations. No report, export, or UI label may sum this column
    # together with any payroll-tax total.
    tax_amount = Column(Numeric(12, 2), default=0, nullable=False)
    currency = Column(String(3), nullable=False)
    issued_at = Column(DateTime, nullable=True)
    # Invoice number (Zoiko ZP-INV for manually billed invoices, Stripe's own for card
    # invoices), the date payment is due, and when it was actually paid. An issued
    # invoice's number/amounts/dates are frozen (see _issued_invoice_is_immutable):
    # corrections are credit notes.
    number = Column(String(40), nullable=True, unique=True)
    due_date = Column(Date, nullable=True)
    paid_at = Column(DateTime, nullable=True)
    subtotal = Column(Numeric(12, 2), nullable=True)
    # Sum of credit notes / refunds issued against this invoice (Batch A item 4
    # and follow-up). The check constraint is the DB-level guarantee that
    # credits + refunds never exceed the invoice total.
    amount_credited = Column(Numeric(12, 2), default=0, server_default="0", nullable=False)
    amount_refunded = Column(Numeric(12, 2), default=0, server_default="0", nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "amount_credited >= 0 AND amount_refunded >= 0 AND "
            "amount_credited + amount_refunded <= CASE WHEN total > 0 THEN total ELSE 0 END",
            name="ck_billing_invoice_credited_range"),
    )

    def __repr__(self):
        return f"<BillingInvoice id={self.id} org_id={self.organization_id} status={self.status} total={self.total}>"


class BillingInvoiceLine(Base):
    __tablename__ = "billing_invoice_lines"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("billing_invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    description = Column(String(255), nullable=False)
    component_type = Column(String(50), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_amount = Column(Numeric(12, 2), nullable=False)
    line_total = Column(Numeric(12, 2), nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<BillingInvoiceLine id={self.id} invoice_id={self.invoice_id} component_type={self.component_type}>"


class BillingCreditNote(Base):
    __tablename__ = "billing_credit_notes"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("billing_invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    reason = Column(Text, nullable=False)
    amount = Column(Numeric(12, 2), nullable=False)
    approved_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    # Stripe's credit note id: one local note per Stripe note, never two.
    stripe_credit_note_id = Column(String(100), nullable=True, unique=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<BillingCreditNote id={self.id} invoice_id={self.invoice_id} amount={self.amount}>"


# ── Dunning ──────────────────────────────────────────────────────────────

class BillingDunningState(Base):
    """Current dunning state for an org — one row per org."""
    __tablename__ = "billing_dunning_state"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(
        Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True, unique=True
    )
    stage = Column(String(30), default=DunningStage.RETRY.value, nullable=False)
    entered_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    # True means an approved payroll run is currently in flight for this org
    # and must not be interrupted by a dunning restriction taking effect.
    in_flight_run_guard = Column(Boolean, default=False, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<BillingDunningState id={self.id} org_id={self.organization_id} stage={self.stage}>"


class BillingDunningNotice(Base):
    """One row per dunning email decision, per dunning cycle (Batch A item 3).

    The sweep refuses to advance a restriction unless a ``sent`` warning for
    that stage is on record here. ``cycle_started_at`` is the dunning state's
    ``entered_at`` so a recovered-then-relapsed org starts a fresh set.
    ``sent``/``superseded`` are terminal; ``failed``/``no_recipient``/``queued``
    are retried by the next sweep.
    """
    __tablename__ = "billing_dunning_notices"
    __table_args__ = (
        UniqueConstraint("organization_id", "cycle_started_at", "kind", name="uq_dunning_notice_cycle_kind"),
    )

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    cycle_started_at = Column(DateTime, nullable=False)
    # reminder:<day> | warning:<STAGE> | restricted:<STAGE>
    kind = Column(String(60), nullable=False)
    status = Column(String(20), nullable=False)
    recipients = Column(Integer, nullable=False, default=0)
    sent_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


# ── Audit ────────────────────────────────────────────────────────────────

class JurisdictionAvailability(str, enum.Enum):
    AVAILABLE = "AVAILABLE"
    LIMITED_AVAILABILITY = "LIMITED_AVAILABILITY"
    PARTNER_SUPPORTED = "PARTNER_SUPPORTED"
    PLANNED = "PLANNED"
    NOT_AVAILABLE = "NOT_AVAILABLE"


class ServiceResponsibility(str, enum.Enum):
    ZOIKO = "ZOIKO"
    PARTNER = "PARTNER"
    CUSTOMER = "CUSTOMER"
    NOT_OFFERED = "NOT_OFFERED"


class JurisdictionServiceRegistry(Base):
    """Commercial Billing & Subscription Operating Standard §5/§11 — single
    source of truth for two DIFFERENT questions that must never be
    conflated: what can be sold and billed (`availability`), and what
    Zoiko is contractually on the hook for once sold
    (`*_responsibility` — "never sell technology-only scope as a managed
    service"). Deliberately separate from payroll's own jurisdiction-pack/
    canonical-configuration machinery (JurisdictionPack,
    resolve_tax_configuration): this table is commercial/sales metadata,
    not calculation configuration — a country can be technically
    calculation-capable while still `PLANNED` here because Sales/Legal
    haven't cleared it for sale yet, and vice versa.
    """
    __tablename__ = "jurisdiction_service_registry"

    id = Column(Integer, primary_key=True, index=True)
    country = Column(String(100), nullable=False, unique=True)
    availability = Column(String(30), nullable=False)
    payment_execution_responsibility = Column(String(30), nullable=True)
    filing_responsibility = Column(String(30), nullable=True)
    remittance_responsibility = Column(String(30), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<JurisdictionServiceRegistry country={self.country} availability={self.availability}>"


class EnterpriseOrderForm(Base):
    """Part 12 — the ENTERPRISE_ORDER_FORM third of the commercial ledger
    (Organization.commercial_route). Enterprise is explicitly never
    self-service, so this has no public checkout UI — a Super Admin
    records an executed Order Form via a dedicated endpoint, which is the
    ONE path that ever directly sets an org billable by human decision
    (mirrors how this whole ledger already treats Enterprise as outside
    self-service entirely). require_scope_limit reads
    negotiated_scale_limits from here instead of a BillingPlanVersion's
    entitlement flags for any org on this route — Enterprise orgs have no
    plan version at all, by design.
    """
    __tablename__ = "enterprise_order_forms"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    contract_reference = Column(String(100), nullable=False)
    # Same feature_key vocabulary as billing/feature_keys.py
    # (MAX_ENTITIES, MULTI_ENTITY, ASSIST, ...) so _resolve_entitlement can
    # treat this as a drop-in replacement for BillingEntitlementFlag rows —
    # {feature_key: limit_value}, same 0-means-off semantics.
    negotiated_scale_limits = Column(JSON, nullable=False)
    negotiated_price_terms = Column(JSON, nullable=False)
    term_start = Column(Date, nullable=False)
    term_end = Column(Date, nullable=True)
    signed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    # DRAFT (prepared) -> SENT (emailed for signature) -> ACCEPTED (signed: the subscription is active). A form
    # recorded directly as already signed is ACCEPTED at once. Only an ACCEPTED form affects billing.
    acceptance_status = Column(String(12), nullable=False, default="ACCEPTED", server_default="ACCEPTED")
    sent_at = Column(DateTime, nullable=True)
    accepted_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<EnterpriseOrderForm organization_id={self.organization_id} contract_reference={self.contract_reference!r}>"


class OrganizationJurisdictionStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    # Entitled before a downgrade lowered max_jurisdictions — kept (never
    # deleted) so existing employees stay readable, but no new employee
    # writes or payroll calculation until an upgrade restores it.
    OVER_LIMIT = "OVER_LIMIT"
    REMOVED = "REMOVED"


class OrganizationJurisdiction(Base):
    """The country entitlement ledger: which countries an org may add
    employees in and run payroll for, capped by max_jurisdictions (see
    billing/jurisdiction_entitlement.py). The registration country is the
    primary row.

    Deliberately separate from payroll.enterprise's EnterpriseJurisdiction,
    which stays the per-country DRAFT -> CONFIGURED -> VERIFIED
    configuration workflow — a Core org never goes through that, but still
    has exactly one entitled country here.
    """
    __tablename__ = "organization_jurisdictions"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    # Same normalized 2-letter form as PayrollEmployee.country_code.
    country_code = Column(String(2), nullable=False)
    is_primary = Column(Boolean, nullable=False, default=False)
    status = Column(String(20), nullable=False, default=OrganizationJurisdictionStatus.ACTIVE.value)
    activated_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    activated_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)

    __table_args__ = (
        UniqueConstraint("organization_id", "country_code", name="uq_org_jurisdiction"),
        # At most one primary row per org (partial unique index).
        Index(
            "uq_org_jurisdiction_primary", "organization_id", unique=True,
            postgresql_where=text("is_primary"), sqlite_where=text("is_primary"),
        ),
    )

    def __repr__(self):
        return (f"<OrganizationJurisdiction org_id={self.organization_id} country={self.country_code} "
                f"primary={self.is_primary} status={self.status}>")


class BillingCommercialAuditEvent(Base):
    """Append-only audit trail for commercial (billing/entitlement/
    subscription) events. No update/delete path should ever be written
    against this table.
    """
    __tablename__ = "billing_commercial_audit_events"

    id = Column(Integer, primary_key=True, index=True)
    # Nullable because some events are platform-level, not org-scoped.
    organization_id = Column(Integer, ForeignKey("organizations.id"), nullable=True, index=True)
    actor_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    event_type = Column(String(80), nullable=False, index=True)
    payload = Column(JSON, nullable=True)
    stripe_event_id = Column(String(100), nullable=True, unique=True, index=True)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    def __repr__(self):
        return f"<BillingCommercialAuditEvent id={self.id} event_type={self.event_type} org_id={self.organization_id}>"


class BillingStripeEvent(Base):
    """Insert-first ledger of every Stripe webhook delivery (Batch A item 2).

    ``event_id`` is UNIQUE: the first delivery claims the row *before* any
    work, so concurrent/duplicate deliveries cannot both process. A delivery
    that failed mid-way is marked ``failed`` and may be reclaimed by Stripe's
    retry; ``processed``/``rejected`` are terminal.
    """
    __tablename__ = "billing_stripe_events"

    id = Column(Integer, primary_key=True, index=True)
    event_id = Column(String(100), nullable=False, unique=True, index=True)
    event_type = Column(String(100), nullable=False, index=True)
    livemode = Column(Boolean, nullable=True)
    status = Column(String(20), nullable=False, default="processing", index=True)
    error = Column(Text, nullable=True)
    received_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime, nullable=True)


_INVOICE_FROZEN_FIELDS = ("organization_id", "subscription_id", "stripe_invoice_id", "total", "tax_amount", "subtotal",
                          "currency", "issued_at", "number", "due_date")


@event.listens_for(BillingInvoice, "before_update")
def _issued_invoice_is_immutable(mapper, connection, target):
    """An issued invoice is never edited, only credited: its amounts, number, dates and owner are frozen once set.
    Only status, paid_at and the credited/refunded totals move. Filling in a field that was still empty (for example the
    number right after issuing) is allowed."""
    from sqlalchemy import select

    table = BillingInvoice.__table__
    stored = connection.execute(select(*[table.c[n] for n in _INVOICE_FROZEN_FIELDS]).where(table.c.id == target.id)).first()
    if stored is None:
        return
    for name, old in zip(_INVOICE_FROZEN_FIELDS, stored):
        if old is not None and old != getattr(target, name):
            raise ValueError(f"An issued invoice cannot be edited ({name}). Issue a credit note instead.")


@event.listens_for(BillingPlan, "before_update")
def _plan_code_is_immutable_once_published(mapper, connection, target):
    """A plan's code appears in prices, subscriptions and invoices; once any of
    its versions has been published (or retired) it can never change."""
    from sqlalchemy import inspect as _inspect, select, func

    if not _inspect(target).attrs.code.history.has_changes():
        return
    published = connection.execute(
        select(func.count()).select_from(BillingPlanVersion.__table__).where(
            BillingPlanVersion.__table__.c.plan_id == target.id,
            BillingPlanVersion.__table__.c.status.in_(
                [PlanVersionStatus.PUBLISHED.value, PlanVersionStatus.RETIRED.value]))
    ).scalar()
    if published:
        raise ValueError("A plan code cannot be changed once a version has been published.")


# ── Billing documents (billing overhaul P4) ──────────────────────────────

class BillingDocumentKind(str, enum.Enum):
    INVOICE = "invoice"
    RECEIPT = "receipt"
    CREDIT_NOTE = "credit_note"
    ORDER_FORM = "order_form"


class BillingDocumentSequence(Base):
    """Per kind and calendar year, the last Zoiko document number issued
    (ZP-INV-2026-000001 ...). Allocated under a row lock; never reused."""
    __tablename__ = "billing_document_sequences"
    __table_args__ = (UniqueConstraint("kind", "year", name="uq_billing_document_sequence_kind_year"),)

    id = Column(Integer, primary_key=True, index=True)
    kind = Column(String(20), nullable=False)
    year = Column(Integer, nullable=False)
    last_number = Column(Integer, nullable=False, default=0)


class BillingDocument(Base):
    """One billing document an organization received.

    source="zoiko": a document Zoiko issues itself (order form, credit note,
    manually billed invoice) - it carries a Zoiko number and its PDF is
    stored here (decision D4). source="stripe": a card invoice; Stripe's own
    number and PDF are the legal document, so this row only indexes it
    (number and pdf_bytes NULL). organization_id is a plain integer, like
    communication_events: a document outlives the organization row."""
    __tablename__ = "billing_documents"

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, nullable=False, index=True)
    kind = Column(String(20), nullable=False, index=True)
    number = Column(String(40), nullable=True, unique=True)
    source = Column(String(20), nullable=False, default="zoiko")
    billing_invoice_id = Column(Integer, ForeignKey("billing_invoices.id"), nullable=True, index=True)
    credit_note_id = Column(Integer, ForeignKey("billing_credit_notes.id"), nullable=True)
    order_form_id = Column(Integer, ForeignKey("enterprise_order_forms.id"), nullable=True)
    stripe_object_id = Column(String(100), nullable=True)
    currency = Column(String(3), nullable=False)
    subtotal = Column(Numeric(12, 2), nullable=True)
    tax_amount = Column(Numeric(12, 2), nullable=True)
    total = Column(Numeric(12, 2), nullable=True)
    issued_at = Column(DateTime, nullable=False)
    pdf_bytes = Column(LargeBinary, nullable=True)
    pdf_sha256 = Column(String(64), nullable=True)
    status = Column(String(20), nullable=False, default="issued")
    created_by_user_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    def __repr__(self):
        return f"<BillingDocument id={self.id} kind={self.kind} number={self.number} org_id={self.organization_id}>"


class InAppNotification(Base):
    """The bell: one row per user per event. dedupe_key makes a replayed webhook or a retried send a no-op."""
    __tablename__ = "inapp_notifications"
    __table_args__ = (UniqueConstraint("user_id", "dedupe_key", name="uq_inapp_notification_user_key"),)

    id = Column(Integer, primary_key=True, index=True)
    organization_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(40), nullable=False)
    title = Column(String(200), nullable=False)
    body = Column(Text, nullable=True)
    link = Column(String(300), nullable=True)
    dedupe_key = Column(String(120), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    read_at = Column(DateTime, nullable=True)
