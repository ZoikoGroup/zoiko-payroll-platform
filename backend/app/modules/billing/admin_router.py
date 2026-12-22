"""
modules/billing/admin_router.py
---------------------------------
Zoiko Commercial admin surface — blueprint §7. Mounted with prefix
"/super-admin/billing" (see main.py), authenticated the same way every
other super-admin endpoint is (app.core.dependencies.get_current_super_admin,
same as super_admin/router.py).

Every write endpoint here goes through a plan_catalog.py/entitlements.py
service function that records its own billing_commercial_audit_events row
before committing — audit-first, the same discipline modules/assist already
applies to its own audit table. No route in this file adds an entitlement
check to any OTHER module's router — that wiring is a separate, later task.
"""

import logging
from typing import List, Optional

from pydantic import BaseModel, Field
from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

import stripe
from decimal import Decimal

from app.config import settings
from app.core.dependencies import get_current_super_admin
from app.core.exceptions import BadRequestException, NotFoundException
from app.database import get_db
from app.modules.billing import entitlements, plan_catalog, trial_lifecycle
from app.modules.billing import notifications as billing_notifications
from app.modules.billing.stripe_idempotency import idem_key
from app.modules.billing.enterprise_order_form import list_order_form_eligibility, record_order_form
from app.modules.billing.models import (
    BillingCommercialAuditEvent,
    BillingCreditNote,
    BillingInvoice,
    BillingPlanVersion,
    PlanVersionStatus,
)
from app.modules.billing.schemas import (
    BillingAuditEventListResponse,
    BillingCreditNoteIssueRequest,
    BillingCreditNoteResponse,
    BillingEntitlementFlagCreateRequest,
    BillingEntitlementFlagResponse,
    BillingEntitlementOverrideCreateRequest,
    BillingEntitlementOverrideResponse,
    BillingPlanCreate,
    BillingPlanResponse,
    BillingPlanVersionCreateRequest,
    BillingPlanVersionResponse,
    BillingPlanVersionStatusTransition,
    BillingRefundRequest,
    BillingSubscriptionResponse,
    ContractInvoiceCreate,
    ConvertTrialRequest,
    EnterpriseOrderFormChange,
    EnterpriseOrderFormCreate,
    EnterpriseOrderFormDetailResponse,
    EnterpriseOrderFormEnd,
    EnterpriseOrderFormResponse,
    InvoiceMarkPaid,
    TrialExpirySweepResult,
)

router = APIRouter(prefix="/super-admin/billing", tags=["Super Admin Billing"])

logger = logging.getLogger("zoiko_payroll.billing.admin")


def require_explicit_send_choice(send_email: Optional[bool]) -> None:
    """A1 for actions that always change something AND may email: the caller must state true (email the
    recipients it confirmed) or false (do it silently); an omitted flag is refused."""
    if send_email is None:
        raise BadRequestException("Say explicitly whether to email the customer: send_email must be true or false.")


def require_send_confirmation(confirm_send: bool) -> None:
    """A1: nothing that emails a customer goes out unless the caller says so explicitly
    (the UI sets it only after the Super Admin confirmed the exact recipients)."""
    if not confirm_send:
        raise BadRequestException(
            "This action emails a customer. Confirm the recipients and send again with confirm_send=true.")


# ── Plan catalog ─────────────────────────────────────────────────────────

@router.post("/plans", response_model=BillingPlanResponse)
def create_plan(
    data: BillingPlanCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    return plan_catalog.create_plan(db, data.code, data.name, actor_user_id=current_user.id)


@router.post("/plans/{plan_id}/versions", response_model=BillingPlanVersionResponse)
def create_plan_version(
    plan_id: int,
    data: BillingPlanVersionCreateRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    return plan_catalog.create_plan_version(
        db, plan_id, data.feature_set, data.scale_limits, actor_user_id=current_user.id
    )


class PlanWithDraftCreate(BaseModel):
    code: str
    name: str = Field(..., min_length=2, max_length=100)
    monthly_price: Optional[Decimal] = None
    currency: str = "USD"
    flags: dict = Field(default_factory=dict)      # {feature_key: limit}; empty = unlimited / on, 0 = off


class PlanVersionClone(BaseModel):
    changes: dict = Field(default_factory=dict)


@router.post("/plans/with-draft")
def create_plan_with_draft(data: PlanWithDraftCreate, current_user=Depends(get_current_super_admin),
                           db: Session = Depends(get_db)):
    """'Create plan' form: plan + first DRAFT version (limits/features) + DRAFT price, all awaiting a second admin."""
    out = plan_catalog.create_plan_with_draft(
        db, code=data.code, name=data.name, flags=data.flags, monthly_price=data.monthly_price,
        currency=data.currency, actor_user_id=current_user.id)
    return {"plan": {"id": out["plan"].id, "code": out["plan"].code, "name": out["plan"].name},
            "version": {"id": out["version"].id, "version": out["version"].version, "status": out["version"].status},
            "price": _price_item_view(out["price"]) if out["price"] else None}


@router.post("/plan-versions/{plan_version_id}/clone")
def clone_plan_version(plan_version_id: int, data: PlanVersionClone, current_user=Depends(get_current_super_admin),
                       db: Session = Depends(get_db)):
    """'Edit' = a new DRAFT version copied from this one with the given changes."""
    v = plan_catalog.clone_version(db, plan_version_id, changes=data.changes, actor_user_id=current_user.id)
    return {"id": v.id, "plan_id": v.plan_id, "version": v.version, "status": v.status}


@router.get("/plan-versions/{plan_version_id}/changes")
def plan_version_changes(plan_version_id: int, against: Optional[int] = None,
                         current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """'What changed' against the previous version (or `against`)."""
    return plan_catalog.diff_versions(db, plan_version_id, against)


class PriceItemProposal(BaseModel):
    component_type: str
    currency: str
    unit_amount: Decimal
    reason: str
    replaces_item_id: Optional[int] = None


class PriceItemTransition(BaseModel):
    status: str   # APPROVED | PUBLISHED


def _price_item_view(i) -> dict:
    return {"id": i.id, "component_type": i.component_type, "currency": i.currency,
            "unit_amount": str(i.unit_amount), "status": i.status, "catalog_version": i.catalog_version,
            "created_by_user_id": i.created_by_user_id, "approved_by_user_id": i.approved_by_user_id,
            "published_by_user_id": i.published_by_user_id, "replaces_item_id": i.replaces_item_id}


class IssuingEntityUpdate(BaseModel):
    entity: dict
    reason: str


@router.get("/issuing-entity")
def get_issuing_entity(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.billing import issuing_entity

    entity = issuing_entity.get_entity(db)
    return {"entity": entity, "configured": entity is not None,
            "warning": None if entity else issuing_entity.NOT_CONFIGURED_WARNING,
            "set_by": _last_change(db, "ISSUING_ENTITY_UPDATED")}


class TaxRulesUpdate(BaseModel):
    rules: list
    reason: str


@router.get("/tax-rules")
def get_tax_rules(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """H1: the tax rules a Super Admin entered. Empty = documents show "Tax (not configured)" at 0."""
    from app.modules.billing import issuing_entity, tax_rules

    return {"rules": tax_rules.list_rules(db), "entities": [{"id": e["id"], "legal_name": e["legal_name"], "countries": e["countries"]}
                                                           for e in issuing_entity.entities(db)],
            "set_by": _last_change(db, "TAX_RULES_UPDATED")}


@router.put("/tax-rules")
def update_tax_rules(body: TaxRulesUpdate, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Replace the rule list. Reason required; audited. Applies only to documents issued from now on."""
    from app.modules.billing import tax_rules

    return {"rules": tax_rules.save_rules(db, body.rules, actor_user_id=current_user.id, reason=body.reason)}


class IssuingEntitiesUpdate(BaseModel):
    entities: list
    reason: str


@router.get("/issuing-entities")
def list_issuing_entities(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """G2: every issuing entity (one is the default). The "not configured" warning stays until at least one exists."""
    from app.modules.billing import issuing_entity

    ents = issuing_entity.entities(db)
    return {"entities": ents, "configured": bool(ents), "warning": None if ents else issuing_entity.NOT_CONFIGURED_WARNING,
            "set_by": _last_change(db, "ISSUING_ENTITIES_UPDATED", "ISSUING_ENTITY_UPDATED")}


@router.put("/issuing-entities")
def update_issuing_entities(body: IssuingEntitiesUpdate, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Add / edit / remove entities in one audited save (reason required). Documents already issued never change."""
    from app.modules.billing import issuing_entity

    return {"entities": issuing_entity.save_entities(db, body.entities, actor_user_id=current_user.id, reason=body.reason)}


@router.put("/issuing-entity")
def update_issuing_entity(body: IssuingEntityUpdate, current_user=Depends(get_current_super_admin),
                          db: Session = Depends(get_db)):
    """Validated and audited (ISSUING_ENTITY_UPDATED). Documents already issued are never changed."""
    from app.modules.billing import issuing_entity

    return {"entity": issuing_entity.save_entity(db, body.entity, actor_user_id=current_user.id, reason=body.reason),
            "configured": True, "warning": None}


class StripeProductRenameRequest(BaseModel):
    reason: str = Field(..., min_length=5, max_length=500)


@router.get("/stripe-products/renames")
def preview_stripe_product_renames(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """C7: Stripe Products whose customer-visible name differs from the plan's display name (read only)."""
    from app.modules.billing import stripe_products

    return {"stripe_mode": stripe_products.stripe_mode(), "renames": stripe_products.plan_product_renames(db)}


@router.post("/stripe-products/rename")
def rename_stripe_products(body: StripeProductRenameRequest, current_user=Depends(get_current_super_admin),
                           db: Session = Depends(get_db)):
    """C7: rename those Products to the plan's display name ("Core", never "Core v2"). Audited, needs a reason."""
    from app.modules.billing import stripe_products

    return stripe_products.rename_plan_products(db, actor_user_id=current_user.id, reason=body.reason)


@router.get("/entitlement-matrix")
def get_entitlement_matrix(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Every plan and version (draft, approved, published, retired), plus
    Enterprise as an order-form column when it has no versions."""
    from app.modules.billing.entitlement_matrix import build_entitlement_matrix

    return build_entitlement_matrix(db)


@router.get("/price-catalog")
def list_price_catalog(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    return {"items": [_price_item_view(i) for i in plan_catalog.list_price_items(db)]}


@router.post("/price-catalog/items")
def propose_price_change(body: PriceItemProposal, current_user=Depends(get_current_super_admin),
                         db: Session = Depends(get_db)):
    """Maker step: creates a DRAFT price. It changes nothing until a different Super Admin approves and publishes."""
    return _price_item_view(plan_catalog.propose_price_item(
        db, component_type=body.component_type, currency=body.currency, unit_amount=body.unit_amount,
        actor_user_id=current_user.id, reason=body.reason, replaces_item_id=body.replaces_item_id))


@router.put("/price-catalog/items/{item_id}/status")
def transition_price_item(item_id: int, body: PriceItemTransition, current_user=Depends(get_current_super_admin),
                          db: Session = Depends(get_db)):
    """Checker steps: DRAFT->APPROVED, APPROVED->PUBLISHED; never by the proposer."""
    target = (body.status or "").upper()
    if target == "APPROVED":
        return _price_item_view(plan_catalog.approve_price_item(db, item_id, current_user.id))
    if target == "PUBLISHED":
        return _price_item_view(plan_catalog.publish_price_item(db, item_id, current_user.id))
    raise BadRequestException("Only APPROVED and PUBLISHED transitions are allowed.")


@router.put("/plan-versions/{plan_version_id}/status", response_model=BillingPlanVersionResponse)
def transition_plan_version_status(
    plan_version_id: int,
    data: BillingPlanVersionStatusTransition,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Three transitions exist: DRAFT->APPROVED, APPROVED->PUBLISHED, and
    PUBLISHED->RETIRED. Anything else (including re-requesting the version's
    current status, or editing a PUBLISHED version) is rejected with 400 —
    checked against the version's actual current status up front so the
    error names the real problem instead of falling through to whichever
    service function happens to run first.
    """
    version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == plan_version_id).first()
    if version is None:
        raise NotFoundException("Plan version", plan_version_id)

    target = data.status.value if hasattr(data.status, "value") else data.status

    if target == PlanVersionStatus.APPROVED.value:
        return plan_catalog.approve_plan_version(db, plan_version_id, actor_user_id=current_user.id, maker_checker=True)

    if target == PlanVersionStatus.PUBLISHED.value:
        return plan_catalog.publish_plan_version(db, plan_version_id, published_by_user_id=current_user.id, maker_checker=True)

    if target == PlanVersionStatus.RETIRED.value:
        return plan_catalog.retire_plan_version(db, plan_version_id, actor_user_id=current_user.id)

    raise BadRequestException(
        f"Unsupported status transition to '{target}'. Only DRAFT->APPROVED, "
        f"APPROVED->PUBLISHED, and PUBLISHED->RETIRED are allowed (current status: {version.status})."
    )


@router.post(
    "/plan-versions/{plan_version_id}/entitlement-flags",
    response_model=BillingEntitlementFlagResponse,
)
def add_entitlement_flag(
    plan_version_id: int,
    data: BillingEntitlementFlagCreateRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    return plan_catalog.add_entitlement_flag(
        db, plan_version_id, data.feature_key, data.limit_value, actor_user_id=current_user.id
    )


# ── Entitlement overrides ────────────────────────────────────────────────

@router.get("/organizations/{organization_id}/entitlement-overrides")
def list_entitlement_overrides(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """C6: each override with who granted it, when, why, and live/expired/removed."""
    return entitlements.override_rows(db, organization_id)


@router.get("/organizations/{organization_id}/entitlement-summary")
def entitlement_summary(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """C6: the org's plan and the limits it gets from that plan, shown above the override form."""
    from app.modules.billing.plan_resolver import resolve_commercial_state
    from app.modules.organizations.models import Organization
    org = db.get(Organization, organization_id)
    if org is None:
        raise HTTPException(status_code=404, detail="Organization not found.")
    st = resolve_commercial_state(db, organization_id)
    plan = st.get("effective_plan") or {}
    return {"organization_id": organization_id, "name": org.organization_name, "code": org.organization_code, "country": getattr(org, "country", None),
            "status": st.get("status"), "plan_code": plan.get("code"), "plan_name": plan.get("name"),
            "entitlements": st.get("entitlements") or {}}


@router.post("/organizations/{organization_id}/entitlement-overrides/{override_id}/remove")
def remove_entitlement_override(
    organization_id: int,
    override_id: int,
    data: dict = Body(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """C6: end an override now. Needs a reason; kept in history; audited."""
    entitlements.remove_entitlement_override(db, organization_id, override_id, current_user.id, data.get("reason"))
    return {"removed": True}


@router.post(
    "/organizations/{organization_id}/entitlement-overrides",
    response_model=BillingEntitlementOverrideResponse,
)
def create_entitlement_override(
    organization_id: int,
    data: BillingEntitlementOverrideCreateRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.billing import jurisdiction_entitlement
    from app.modules.billing.feature_keys import MAX_JURISDICTIONS

    if data.feature_key == MAX_JURISDICTIONS:
        new_limit = None if data.limit_value is None else max(int(data.limit_value), 1)
        jurisdiction_entitlement.guard_country_downgrade(
            db, organization_id, new_limit, f"override of {new_limit} countries",
            source="super_admin_entitlement_override", actor_user_id=current_user.id,
            override=data.override_country_limit, override_reason=data.override_reason,
        )
    return entitlements.create_entitlement_override(
        db,
        organization_id=organization_id,
        feature_key=data.feature_key,
        limit_value=data.limit_value,
        granted_by_user_id=current_user.id,
        reason=data.reason,
        expires_at=data.expires_at,
    )


# ── BWM aggregation (Prompt 4 §4) ─────────────────────────────────────────

@router.post("/aggregate-bwm")
def run_bwm_aggregation(
    billing_month: Optional[str] = Query(None, description="YYYY-MM of the month to (re)aggregate; defaults to the current month"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Upsert one billing_worker_month_records row per (org, employee,
    month) for every org that has PayrollEmployee rows — the persistence
    that feeds bwm_invoice_mismatches on the Exceptions & Reconciliation
    page and future metered invoicing. Idempotent: re-running the same
    month updates rows in place via the UniqueConstraint. Same batch the
    background BWM_AGGREGATION scheduler runs on a timer."""
    from datetime import date

    from app.modules.billing import bwm as bwm_service

    parsed = None
    if billing_month:
        try:
            parsed = date.fromisoformat(billing_month)
        except ValueError:
            raise BadRequestException("billing_month must be YYYY-MM-DD or omitted for the current month.")
    result = bwm_service.aggregate_all_billing_months(db, billing_month=parsed)
    return result


# ── Trial lifecycle (Prompt 5) ────────────────────────────────────────────

@router.post("/trial-expiry-run", response_model=TrialExpirySweepResult)
def run_trial_expiry_sweep(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Day-30 expiry sweep: expire trials into GRACE_READONLY, close orgs
    whose grace window has lapsed (TRIAL_CLOSED → Organization.is_active=False).
    Audit-first, idempotent, and never creates a BillingInvoice row — the same
    path the scheduled job runs on a timer (see billing/scheduler.py). None of
    the state changes here mix realm with the _audit event: the events are
    committed in the same transaction as the transition they record."""
    return trial_lifecycle.run_trial_expiry_sweep(db)


@router.post(
    "/organizations/{organization_id}/convert-trial",
    response_model=BillingSubscriptionResponse,
)
def convert_trial_to_paid(
    organization_id: int,
    data: ConvertTrialRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Convert a TRIALING subscription to an ACTIVE paid one — the ONLY path
    that takes a subscription away from TRIALING. Sets workspace_type=PRODUCTION,
    points the subscription at the paid plan version, opens a fresh 30-day
    period, reactivates the org, and audits TRIAL_CONVERTED. No invoice is
    created here (separate, explicit step). A target plan with fewer countries
    than the org has active is refused (409) unless override_country_limit is
    set with a reason (audited)."""
    from app.modules.billing import jurisdiction_entitlement
    from app.modules.billing.models import BillingPlan

    version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == data.plan_version_id).first()
    if version is not None:
        plan = db.query(BillingPlan).filter(BillingPlan.id == version.plan_id).first()
        jurisdiction_entitlement.guard_country_downgrade(
            db, organization_id, jurisdiction_entitlement.limit_for_plan_version(db, version),
            plan.name if plan else "target", source="super_admin_trial_conversion",
            actor_user_id=current_user.id,
            override=data.override_country_limit, override_reason=data.override_reason,
        )
    return trial_lifecycle.convert_trial_to_paid(
        db,
        organization_id=organization_id,
        plan_version_id=data.plan_version_id,
        actor_user_id=current_user.id,
    )


# ── Audit log ────────────────────────────────────────────────────────────

@router.get("/audit-events", response_model=BillingAuditEventListResponse)
def list_audit_events(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    organization_id: Optional[int] = Query(None),
    event_type: Optional[str] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    query = db.query(BillingCommercialAuditEvent)
    if organization_id is not None:
        query = query.filter(BillingCommercialAuditEvent.organization_id == organization_id)
    if event_type:
        query = query.filter(BillingCommercialAuditEvent.event_type == event_type)

    total = query.count()
    events = (
        query.order_by(BillingCommercialAuditEvent.created_at.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return BillingAuditEventListResponse(events=events, total=total)


# ── Invoice explanation & BWM reconciliation (Part 7) ────────────────────

@router.get("/organizations/{organization_id}/invoices/{invoice_id}/explanation")
def get_invoice_explanation(
    organization_id: int,
    invoice_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.billing.invoice_explanation import build_invoice_explanation

    invoice = (
        db.query(BillingInvoice)
        .filter(BillingInvoice.id == invoice_id, BillingInvoice.organization_id == organization_id)
        .first()
    )
    if invoice is None:
        raise NotFoundException("Invoice", invoice_id)
    return build_invoice_explanation(db, invoice)


# ── Billing email log, invoices, resend (Super Admin) ────────────────────

@router.get("/email-log")
def list_billing_email_log(
    organization_id: Optional[int] = Query(None),
    outcome: Optional[str] = Query(None, description="sent | failed | not_delivered | pending | skipped_duplicate"),
    delivery_status: Optional[str] = Query(
        None, description="queued | sent | failed | suppressed_local_mode | duplicate_skipped"),
    event_type: Optional[str] = Query(None, description="e.g. billing.invoice_issued"),
    limit: int = Query(100, ge=1, le=500),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Billing + organization-welcome emails across organizations (every
    send attempt, with its delivery status and document number), plus any
    platform configuration problem that stops email reaching inboxes."""
    from app.modules.organizations.models import Organization
    from app.services.email_service import email_delivery_problems

    emails = billing_notifications.email_log(db, organization_id, limit=limit, outcome=outcome,
                                             delivery_status=delivery_status, event_type=event_type)
    org_ids = {e["organizationId"] for e in emails if e["organizationId"]}
    names = dict(
        db.query(Organization.id, Organization.organization_name).filter(Organization.id.in_(org_ids)).all()
    ) if org_ids else {}
    for e in emails:
        e["organizationName"] = names.get(e["organizationId"])
    return {"emails": emails, "deliveryProblems": email_delivery_problems(db)}


@router.get("/billing-email-settings")
def get_billing_email_settings(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Each billing email type with its on/off switch (all ON by default). Dunning notices are a separate switch."""
    from app.modules.billing import lifecycle_emails

    return {"types": lifecycle_emails.list_types(db)}


class BillingEmailSwitch(BaseModel):
    key: str
    enabled: bool
    reason: str


@router.put("/billing-email-settings")
def update_billing_email_setting(body: BillingEmailSwitch, current_user=Depends(get_current_super_admin),
                                 db: Session = Depends(get_db)):
    """Switch one billing email type on or off. A reason is required; audited (BILLING_EMAIL_SWITCH_UPDATED)."""
    from app.modules.billing import lifecycle_emails

    lifecycle_emails.save_switch(db, body.key, body.enabled, actor_user_id=current_user.id, reason=body.reason)
    return {"types": lifecycle_emails.list_types(db)}


class BillingEmailTest(BaseModel):
    key: str


@router.post("/billing-email-settings/test")
def send_billing_email_test(body: BillingEmailTest, current_user=Depends(get_current_super_admin),
                            db: Session = Depends(get_db)):
    """Send a sample of this email type to the logged-in Super Admin only."""
    from app.modules.billing import lifecycle_emails

    ok = lifecycle_emails.send_test(db, body.key, current_user.email)
    return {"sent_to": current_user.email, "ok": bool(ok)}


# ── QA 2026-12-15 diagnostics (read-only) ───────────────────────────────────

@router.get("/diagnostics/country-mismatch")
def diagnostics_country_mismatch(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Organizations whose registered country disagrees with their entitled (primary) country (Bug 44 exposure)."""
    from app.modules.billing import qa_diagnostics

    return qa_diagnostics.country_mismatch_orgs(db)


@router.get("/diagnostics/plan-changes-before-fix")
def diagnostics_plan_changes_before_fix(cutover: Optional[str] = Query(None, description="ISO time; default = the pay-first fix"),
                                        current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Plan changes applied before the pay-first fix, with the invoices issued since (Bug 46 exposure)."""
    from datetime import datetime as _dt
    from app.modules.billing import qa_diagnostics

    try:
        when = _dt.fromisoformat(cutover) if cutover else None
    except ValueError:
        raise BadRequestException("cutover must be an ISO date/time, e.g. 2026-12-16T05:39:00")
    return qa_diagnostics.plan_changes_before_fix(db, when)


@router.get("/organizations/{organization_id}/invoices")
def list_organization_invoices(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    invoices = (
        db.query(BillingInvoice)
        .filter(BillingInvoice.organization_id == organization_id)
        .order_by(BillingInvoice.issued_at.desc())
        .all()
    )
    from app.modules.billing.models import BillingDocument, BillingDocumentKind
    docs = {d.billing_invoice_id: d.id for d in db.query(BillingDocument).filter(
        BillingDocument.organization_id == organization_id, BillingDocument.kind == BillingDocumentKind.INVOICE.value,
        BillingDocument.pdf_bytes.isnot(None)).order_by(BillingDocument.id.desc()).all() if d.billing_invoice_id}
    return {"invoices": [
        {"id": i.id, "document_id": docs.get(i.id), "stripe_invoice_id": i.stripe_invoice_id, "status": i.status, "total": i.total,
         "tax_amount": i.tax_amount, "currency": i.currency, "issued_at": i.issued_at,
         "number": i.number, "due_date": i.due_date, "paid_at": i.paid_at,
         "subtotal": i.subtotal, "amount_credited": i.amount_credited, "amount_refunded": i.amount_refunded,}
        for i in invoices
    ]}


def _org_invoice(db: Session, organization_id: int, invoice_id: int) -> BillingInvoice:
    invoice = (
        db.query(BillingInvoice)
        .filter(BillingInvoice.id == invoice_id, BillingInvoice.organization_id == organization_id)
        .first()
    )
    if invoice is None:
        raise NotFoundException("Invoice", invoice_id)
    return invoice


@router.get("/organizations/{organization_id}/invoices/{invoice_id}/download")
def get_organization_invoice_download(
    organization_id: int,
    invoice_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    from app.modules.billing import notifications as billing_notifications

    from app.modules.billing.models import BillingDocument, BillingDocumentKind

    invoice = _org_invoice(db, organization_id, invoice_id)
    # A Zoiko-issued invoice (contract / manual) has its own stored PDF: point the UI at the document so
    # View can preview it in the app and Download can save it.
    doc = (db.query(BillingDocument)
           .filter(BillingDocument.billing_invoice_id == invoice.id, BillingDocument.organization_id == organization_id,
                   BillingDocument.kind == BillingDocumentKind.INVOICE.value, BillingDocument.pdf_bytes.isnot(None))
           .order_by(BillingDocument.id.desc()).first())
    links = billing_notifications.invoice_links(invoice)
    if doc is not None:
        return {**links, "documentId": doc.id, "number": doc.number}
    if not links["pdfUrl"] and not links["hostedUrl"]:
        raise NotFoundException("Invoice PDF", invoice_id)
    return links


@router.get("/organizations/{organization_id}/billing-recipients")
def get_billing_recipients(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """The exact addresses a billing email to this organization would go to (for the confirm dialog)."""
    return {"recipients": billing_notifications.billing_recipients(db, organization_id)}


@router.post("/organizations/{organization_id}/invoices/{invoice_id}/resend")
def resend_organization_invoice(
    organization_id: int,
    invoice_id: int,
    kind: str = Query("both", description="both | invoice | receipt"),
    confirm_send: bool = Query(False, description="Must be true: the caller confirmed the recipients"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Resend an organization's invoice / receipt to its billing contacts.
    Sends immediately and reports each recipient's real outcome."""
    from app.modules.billing import notifications as billing_notifications
    from app.modules.billing.router import _resend_kinds

    require_send_confirmation(confirm_send)

    results = billing_notifications.resend_invoice_emails(
        db, _org_invoice(db, organization_id, invoice_id), kinds=_resend_kinds(kind), actor_user_id=current_user.id,
    )
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=current_user.id, event_type="INVOICE_EMAIL_RESENT",
        payload={"invoice_id": invoice_id, "kind": kind, "outcomes": [r["outcome"] for r in results]},
    ))
    db.commit()
    return {"results": results}


# ── Billing document center (P4) ─────────────────────────────────────────

def _document_or_404(db: Session, document_id: int):
    from app.modules.billing.models import BillingDocument

    document = db.query(BillingDocument).filter(BillingDocument.id == document_id).first()
    if document is None:
        raise NotFoundException("Billing document", document_id)
    return document


@router.get("/documents")
def list_billing_documents(
    organization_id: Optional[int] = Query(None),
    kind: Optional[str] = Query(None, description="invoice | receipt | credit_note | order_form"),
    source: Optional[str] = Query(None, description="zoiko | stripe"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Every billing document, newest first (never the PDF bytes). Stripe
    card invoices are listed with Stripe's own number when Stripe can be read."""
    from app.modules.billing import documents
    from app.modules.organizations.models import Organization

    rows, total = documents.list_documents(db, organization_id=organization_id, kind=kind, source=source,
                                           limit=page_size, offset=(page - 1) * page_size)
    names = dict(db.query(Organization.id, Organization.organization_name)
                 .filter(Organization.id.in_({r.organization_id for r in rows})).all()) if rows else {}
    items = []
    for row in rows:
        item = documents.document_summary(row)
        item["organizationName"] = names.get(row.organization_id)
        items.append(item)
    return {"documents": items, "total": total, "page": page, "pageSize": page_size}


@router.get("/documents/{document_id}/pdf")
def download_billing_document(
    document_id: int,
    inline: bool = Query(False, description="true = open in the browser (View); false = download"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """A Zoiko document streams its stored PDF; a Stripe invoice returns
    Stripe's own links ({url, pdfUrl, hostedUrl}) - Stripe's copy is legal."""
    from fastapi.responses import Response

    from app.modules.billing.models import BillingInvoice

    document = _document_or_404(db, document_id)
    if document.pdf_bytes:
        import hashlib

        filename = f"{document.number or f'document-{document.id}'}.pdf"
        # The PDF is rendered once at issue and stored; issued documents are immutable, so it is safely
        # cacheable by the browser (A2: View/Download come back instantly the second time).
        return Response(content=document.pdf_bytes, media_type="application/pdf", headers={
            "Content-Disposition": f'{"inline" if inline else "attachment"}; filename="{filename}"',
            "Cache-Control": "private, max-age=3600",
            "ETag": '"' + hashlib.sha1(document.pdf_bytes).hexdigest() + '"',
        })
    invoice = (db.query(BillingInvoice).filter(BillingInvoice.id == document.billing_invoice_id).first()
               if document.billing_invoice_id else None)
    links = billing_notifications.invoice_links(invoice) if invoice is not None else {}
    url = links.get("pdfUrl") or links.get("hostedUrl")
    if not url:
        raise NotFoundException("Document PDF", document_id)
    return {"url": url, **links}


@router.post("/documents/{document_id}/resend")
def resend_billing_document(
    document_id: int,
    confirm_send: bool = Query(False, description="Must be true: the caller confirmed the recipients"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Send the document's email again now; reports each recipient's outcome."""
    require_send_confirmation(confirm_send)
    document = _document_or_404(db, document_id)
    try:
        results = billing_notifications.resend_document(db, document, actor_user_id=current_user.id)
    except ValueError as exc:
        raise BadRequestException(str(exc))
    db.add(BillingCommercialAuditEvent(
        organization_id=document.organization_id, actor_user_id=current_user.id, event_type="BILLING_DOCUMENT_RESENT",
        payload={"document_id": document.id, "number": document.number, "outcomes": [r["outcome"] for r in results]},
    ))
    db.commit()
    return {"results": results}


@router.get("/email-preview")
def preview_billing_email(
    event_type: str = Query(..., description="billing.trial_ending | billing.order_form_issued | "
                                              "billing.credit_note_issued | billing.invoice_issued | "
                                              "billing.payment_succeeded | billing.payment_failed"),
    organization_id: Optional[int] = Query(None),
    document_id: Optional[int] = Query(None),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Render a billing email exactly as it would be sent ({subject, html,
    recipient, template, attachments}). Sends nothing and writes no email-log
    row."""
    document = _document_or_404(db, document_id) if document_id is not None else None
    try:
        return billing_notifications.preview_email(db, event_type, organization_id=organization_id, document=document)
    except ValueError as exc:
        raise BadRequestException(str(exc))


@router.post("/organizations/{organization_id}/sync-stripe")
def sync_organization_from_stripe(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Re-read a Stripe-backed subscription and apply the same state mapping
    used by customer.subscription.updated. Fixes missed webhooks without
    creating charges or mutating Stripe."""
    from app.modules.billing.models import BillingSubscription
    from app.modules.billing.router import apply_stripe_subscription_state
    from app.modules.super_admin.command_center_router import get_subscription_registry_row

    sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == organization_id).first()
    if sub is None or not sub.stripe_subscription_id:
        raise NotFoundException("Stripe subscription for organization", organization_id)

    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        stripe_sub = stripe.Subscription.retrieve(sub.stripe_subscription_id)
    except stripe.error.StripeError as exc:
        raise BadRequestException(f"Stripe subscription could not be retrieved: {str(exc)}")

    apply_stripe_subscription_state(
        db, sub, stripe_sub, event_id=None, source="super_admin_resync", fetch_current=False,
        actor_user_id=current_user.id,
    )
    db.commit()

    row = get_subscription_registry_row(db, organization_id)
    if row is None:
        raise NotFoundException("Organization", organization_id)
    return row


# Step 3: the Finance-facing BWM/invoice discrepancy check now lives on the
# existing Super Admin Exceptions & Reconciliation page
# (GET /super-admin/compliance/exceptions, super_admin/command_center_router.py)
# instead of here — one home for "two systems that don't otherwise talk to
# each other disagree", not a second, separate reconciliation view.


# ── Enterprise Order Form (Part 12 / Step 6) ──────────────────────────────

@router.get("/order-form-eligible-orgs")
def list_order_form_eligible_orgs(
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Every organization with its ordering eligibility computed up front —
    `eligible` only when whatever the create endpoint would refuse is absent
    (existing Order Form, or a non-Enterprise billing relationship). The
    Order Forms page uses this to disable ineligible orgs with the reason,
    instead of letting the operator find out via a 403/409 on submit."""
    return {"organizations": list_order_form_eligibility(db)}


@router.post(
    "/organizations/{organization_id}/order-form",
    response_model=EnterpriseOrderFormResponse,
)
def create_enterprise_order_form(
    organization_id: int,
    data: EnterpriseOrderFormCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Records a signed Enterprise Order Form — the ONE path that directly
    sets an org billable by human decision. Enterprise is explicitly never
    self-service, so there is no public checkout UI for this.

    Side effects, all in the same transaction (billing/enterprise_order_form.py):
      - Organization.commercial_route = ENTERPRISE_ORDER_FORM,
        billing_classification = COMMERCIAL_ACTIVE, charge_enabled = True
      - a matching BillingSubscription with billing_authority =
        ENTERPRISE_ORDER_FORM and plan_version_id = None (Enterprise scale
        limits come from this row's negotiated_scale_limits, never a
        BillingPlanVersion)
    Refuses an org that already has a subscription/Order Form under a
    DIFFERENT commercial route (no overlapping billable ownership). Negotiated
    max_jurisdictions below the org's active countries is refused (409) unless
    override_country_limit is set with a reason (audited)."""
    from app.modules.billing import jurisdiction_entitlement
    from app.modules.billing.feature_keys import MAX_JURISDICTIONS

    require_explicit_send_choice(data.send_email)
    _guard_contract_countries(db, organization_id, data.negotiated_scale_limits, current_user,
                              data.override_country_limit, data.override_reason)
    return record_order_form(
        db,
        organization_id=organization_id,
        contract_reference=data.contract_reference,
        negotiated_scale_limits=data.negotiated_scale_limits,
        negotiated_price_terms=data.negotiated_price_terms,
        term_start=data.term_start,
        term_end=data.term_end,
        signed_by_user_id=current_user.id,
        send_email=data.send_email,
    )


@router.post("/organizations/{organization_id}/order-form/draft", response_model=EnterpriseOrderFormResponse)
def draft_enterprise_order_form(
    organization_id: int,
    data: EnterpriseOrderFormCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Prepare an order form (org, price terms, limits, term, start date) WITHOUT activating anything."""
    from app.modules.billing.enterprise_order_form import create_draft_order_form

    return create_draft_order_form(
        db, organization_id, data.contract_reference, data.negotiated_scale_limits, data.negotiated_price_terms,
        data.term_start, data.term_end, current_user.id)


@router.post("/organizations/{organization_id}/order-form/send", response_model=EnterpriseOrderFormResponse)
def send_enterprise_order_form(
    organization_id: int,
    confirm_send: bool = Query(False, description="Must be true: the caller confirmed the recipients"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Email the order form to the organization's billing contacts for signature (can be sent again)."""
    from app.modules.billing.enterprise_order_form import send_order_form

    require_send_confirmation(confirm_send)

    return send_order_form(db, organization_id, actor_user_id=current_user.id)


@router.post("/organizations/{organization_id}/order-form/accept", response_model=EnterpriseOrderFormResponse)
def accept_enterprise_order_form(
    organization_id: int,
    send_email: Optional[bool] = Query(None, description="Required: true emails the customer the signed copy"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Record the sent order form as signed/accepted. Accepting activates the Enterprise subscription."""
    from app.modules.billing.enterprise_order_form import accept_order_form, get_order_form

    require_explicit_send_choice(send_email)
    form = get_order_form(db, organization_id)
    _guard_contract_countries(db, organization_id, form.negotiated_scale_limits, current_user, False, None)
    return accept_order_form(db, organization_id, actor_user_id=current_user.id, send_email=send_email)


def _guard_contract_countries(db: Session, organization_id: int, limits: Optional[dict], current_user,
                              override: bool, override_reason: Optional[str]) -> None:
    """Negotiated max_jurisdictions below the org's active countries is
    refused (409) unless overridden with a reason (audited). A contract that
    does not mention countries grants one (the primary country)."""
    from app.modules.billing import jurisdiction_entitlement
    from app.modules.billing.feature_keys import MAX_JURISDICTIONS

    limits = limits or {}
    if MAX_JURISDICTIONS in limits:
        raw = limits[MAX_JURISDICTIONS]
        new_limit = None if raw is None else max(int(raw), 1)
    else:
        new_limit = 1  # not negotiated = not granted; the primary country still counts
    jurisdiction_entitlement.guard_country_downgrade(
        db, organization_id, new_limit, "Enterprise order form", source="super_admin_order_form",
        actor_user_id=current_user.id, override=override, override_reason=override_reason,
    )


@router.get("/order-forms")
def list_enterprise_order_forms(
    include_test: bool = Query(False, description="Include test organizations"),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Every recorded Enterprise Order Form, newest first (one per org),
    with its contract status (active / expiring / expired / ended /
    not started), price per period and per month, invoices outstanding,
    whether the signed contract is on file and who recorded it."""
    from app.modules.billing.enterprise_order_form import order_form_summaries

    items = order_form_summaries(db, include_test=include_test)
    return {"order_forms": items, "total": len(items)}


@router.get("/organizations/{organization_id}/order-form/history")
def get_order_form_history(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """The contract's timeline (recorded / amended / renewed / ended,
    invoices, uploads), its manual invoices and its documents."""
    from app.modules.billing.enterprise_order_form import order_form_history

    return order_form_history(db, organization_id)


@router.post("/organizations/{organization_id}/order-form/change")
def change_enterprise_order_form(
    organization_id: int,
    data: EnterpriseOrderFormChange,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Amend the contract mid-term or renew it for a new term. Issues a new
    ZP-OF document; the before/after terms and the reason are audited."""
    from app.modules.billing.enterprise_order_form import change_order_form

    require_explicit_send_choice(data.send_email)
    if data.negotiated_scale_limits is not None:
        _guard_contract_countries(db, organization_id, data.negotiated_scale_limits, current_user,
                                  data.override_country_limit, data.override_reason)
    form = change_order_form(
        db, organization_id, change=data.change, actor_user_id=current_user.id, reason=data.reason,
        contract_reference=data.contract_reference, negotiated_scale_limits=data.negotiated_scale_limits,
        negotiated_price_terms=data.negotiated_price_terms, term_start=data.term_start, term_end=data.term_end,
        clear_term_end=data.clear_term_end, send_email=data.send_email,
    )
    return {"id": form.id, "organization_id": form.organization_id, "contract_reference": form.contract_reference}


@router.post("/organizations/{organization_id}/order-form/end")
def end_enterprise_order_form(
    organization_id: int,
    data: EnterpriseOrderFormEnd,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Terminate the contract now: the subscription is cancelled and the
    organization loses paid access. Renewing later re-activates it."""
    from app.modules.billing.enterprise_order_form import end_order_form

    form = end_order_form(db, organization_id, actor_user_id=current_user.id, reason=data.reason)
    return {"id": form.id, "organization_id": form.organization_id,
            "term_end": form.term_end.isoformat() if form.term_end else None}


@router.get("/organizations/{organization_id}/order-form/invoice-preview")
def preview_enterprise_contract_invoice(
    organization_id: int,
    amount: Optional[Decimal] = Query(None, gt=0),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """E5: what the invoice would look like - default amount/currency, due date and terms, the tax line from the Super
    Admin's rules, and the issuing entity. Nothing is created or sent."""
    from datetime import date as _date
    from app.modules.billing import enterprise_order_form as eof, payment_terms, tax_rules
    from app.modules.organizations.models import Organization

    form = eof._get_form(db, organization_id)
    currency, default_amount = eof.invoice_amount_for_period(form)
    use = amount if amount is not None else default_amount
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    entity, rule, tax = tax_rules.for_organization(db, org, currency or "USD", use or 0)
    due = payment_terms.due_date_for(db, _date.today(), form)
    return {"currency": currency, "default_amount": str(default_amount) if default_amount is not None else None,
            "amount": str(use) if use is not None else None, "due_date": due.isoformat(), "terms_days": (due - _date.today()).days,
            "tax": {"name": rule["name"] if rule else None, "rate": str(rule["rate"]) if rule else None,
                    "amount": str(tax), "note": rule["note"] if rule else None, "configured": rule is not None},
            "total": str((use or 0) + tax), "issuing_entity": entity["legal_name"] if entity else None}


@router.post("/organizations/{organization_id}/order-form/invoice")
def issue_enterprise_contract_invoice(
    organization_id: int,
    data: ContractInvoiceCreate,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """A Zoiko invoice (ZP-INV) for one contract period, emailed to the
    organization's billing contacts. Outstanding until marked paid."""
    from app.modules.billing import documents
    from app.modules.billing.enterprise_order_form import issue_contract_invoice

    if data.send_email is None:
        raise BadRequestException("Say explicitly whether to email the invoice: send_email must be true or false.")
    invoice, document = issue_contract_invoice(
        db, organization_id, actor_user_id=current_user.id, period_start=data.period_start,
        period_end=data.period_end, amount=data.amount, currency=data.currency, note=data.note or "",
        due_date=data.due_date, send_email=data.send_email, due_date_reason=data.due_date_reason or "",
    )
    return {"invoice_id": invoice.id, "status": invoice.status, "document": documents.document_summary(document)}


@router.post("/organizations/{organization_id}/invoices/{invoice_id}/mark-paid")
def mark_manual_invoice_paid(
    organization_id: int,
    invoice_id: int,
    data: InvoiceMarkPaid,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """A manually billed invoice (contract invoice) was paid: OPEN -> PAID.
    Card invoices are settled by Stripe and refused here."""
    from app.modules.billing.enterprise_order_form import mark_invoice_paid

    invoice, receipt = mark_invoice_paid(
        db, organization_id, invoice_id, actor_user_id=current_user.id, paid_on=data.paid_on, method=data.method,
        payment_reference=data.payment_reference or "", reason=data.reason, send_email=data.send_email)
    return {"invoice_id": invoice.id, "status": invoice.status, "receiptDocumentId": receipt.id, "receiptNumber": receipt.number}


@router.post("/organizations/{organization_id}/order-form/signed-contract")
async def upload_signed_contract(
    organization_id: int,
    file: UploadFile = File(...),
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Keep the customer-signed contract (PDF, max 10 MB) with the
    organization's billing documents."""
    from app.modules.billing import documents
    from app.modules.billing.enterprise_order_form import SIGNED_CONTRACT_MAX_BYTES, store_signed_contract

    data = await file.read(SIGNED_CONTRACT_MAX_BYTES + 1)
    document = store_signed_contract(db, organization_id, data=data, filename=file.filename or "signed-contract.pdf",
                                     actor_user_id=current_user.id)
    return {"document": documents.document_summary(document)}


@router.get(
    "/organizations/{organization_id}/order-form",
    response_model=EnterpriseOrderFormDetailResponse,
)
def get_enterprise_order_form(
    organization_id: int,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """One org's signed Order Form (404 when the org has none on file)."""
    from app.modules.organizations.models import Organization
    from app.modules.billing.models import EnterpriseOrderForm

    row = (
        db.query(EnterpriseOrderForm, Organization)
        .join(Organization, Organization.id == EnterpriseOrderForm.organization_id)
        .filter(EnterpriseOrderForm.organization_id == organization_id)
        .first()
    )
    if row is None:
        raise NotFoundException("Enterprise Order Form", organization_id)
    form, org = row
    return EnterpriseOrderFormDetailResponse(
        id=form.id,
        organization_id=form.organization_id,
        organization_name=org.organization_name,
        contract_reference=form.contract_reference,
        negotiated_scale_limits=form.negotiated_scale_limits,
        negotiated_price_terms=form.negotiated_price_terms,
        term_start=form.term_start,
        term_end=form.term_end,
        signed_by=form.signed_by,
        created_at=form.created_at,
    )


# ── Refunds & credit notes (Part 8) ──────────────────────────────────────

class DunningPolicyUpdate(BaseModel):
    policy: dict
    reason: str


@router.get("/dunning-policy")
def get_dunning_policy(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.billing import dunning_policy

    from app.modules.billing import dunning, dunning_notice_copy

    return {"policy": dunning_policy.get_policy(db), "defaults": dunning_policy.DEFAULT_POLICY,
            "overdue_org_count": dunning.overdue_org_count(db), "wording_confirmed": dunning_notice_copy.is_confirmed(db),
            "set_by": _last_change(db, "DUNNING_POLICY_UPDATED")}


@router.put("/dunning-policy")
def update_dunning_policy(body: DunningPolicyUpdate, current_user=Depends(get_current_super_admin),
                          db: Session = Depends(get_db)):
    """Validated and audited (DUNNING_POLICY_UPDATED with before/after/reason)."""
    from app.modules.billing import dunning_notice_copy, dunning_policy

    # G3: dunning notices cannot be switched ON until a Super Admin has confirmed the wording customers will receive.
    if body.policy.get("notices_enabled") is True and not dunning_policy.get_policy(db).get("notices_enabled") \
            and not dunning_notice_copy.is_confirmed(db):
        raise BadRequestException("Confirm the dunning email wording first (Dunning policy > Email wording), then switch notices on.")
    return {"policy": dunning_policy.save_policy(db, body.policy, actor_user_id=current_user.id, reason=body.reason)}


def _last_change(db, *event_types) -> Optional[dict]:
    """G1: who last changed a Super Admin setting and when, from its audit row (shown as "Set by X on date")."""
    from app.modules.auth.models import User
    from app.modules.billing.models import BillingCommercialAuditEvent as Ev

    ev = (db.query(Ev).filter(Ev.event_type.in_(event_types)).order_by(Ev.id.desc()).first())
    if ev is None:
        return None
    who = db.get(User, ev.actor_user_id) if ev.actor_user_id else None
    return {"by": (f"{who.first_name} {who.last_name}".strip() or who.email) if who else "a Super Admin",
            "at": ev.created_at.isoformat() + "Z" if ev.created_at else None}


class DunningWordingTest(BaseModel):
    kind: str


@router.post("/dunning-wording/test")
def send_dunning_wording_test(body: DunningWordingTest, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """G3: send one notice (the saved draft, sample values) to the logged-in Super Admin only."""
    from app.modules.billing import dunning_notice_copy as c
    from app.services import email_service

    item = next((p for p in c.state(db)["preview"] if p["kind"] == body.kind), None)
    if item is None:
        raise BadRequestException("Unknown notice.")
    subject = item["subject"].split(" — ")[0]
    ok = email_service.send_dunning_notice_email(
        current_user.email, c.SAMPLE["org"], "Sample plan", f"[TEST] {subject}", item["heading"],
        item["intro"].removesuffix(f" {c.SAMPLE['org']}."), item["consequence"], organization_id=None, db=db)
    return {"sent_to": current_user.email, "ok": bool(ok)}


class DunningWordingEdit(BaseModel):
    wording: dict
    reason: str


class DunningWordingConfirm(BaseModel):
    reason: str


@router.get("/dunning-wording")
def get_dunning_wording(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """G3: the editable draft, the confirmed (live) wording, and a preview of every notice with sample values."""
    from app.modules.billing import dunning_notice_copy

    return {**dunning_notice_copy.state(db), "set_by": _last_change(db, "DUNNING_WORDING_CONFIRMED")}


@router.put("/dunning-wording")
def edit_dunning_wording(body: DunningWordingEdit, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Save a DRAFT of the wording. Nothing customers receive changes until it is confirmed. Audited."""
    from app.modules.billing import dunning_notice_copy

    return dunning_notice_copy.save_draft(db, body.wording, actor_user_id=current_user.id, reason=body.reason)


@router.post("/dunning-wording/confirm")
def confirm_dunning_wording(body: DunningWordingConfirm, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Make the draft the wording customers receive. Audited (DUNNING_WORDING_CONFIRMED)."""
    from app.modules.billing import dunning_notice_copy

    return dunning_notice_copy.confirm_wording(db, actor_user_id=current_user.id, reason=body.reason)


class PaymentTermsUpdate(BaseModel):
    days: int
    reason: str


# ── Plan limits: per-key Off / Warn / Enforce, usage and who is over ────────

@router.get("/plan-limits")
def list_plan_limits(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Each limit with its mode (off | warn | enforce), whether it can be switched, and how many orgs are over it today."""
    from app.modules.billing import plan_limits
    from app.modules.billing.feature_keys import ENTITLEMENT_REGISTRY
    out = []
    for key, meta in plan_limits.LIMIT_KEYS.items():
        out.append({"key": key, "label": meta["label"], "help": (ENTITLEMENT_REGISTRY.get(key) or {}).get("help", ""),
                    "mode": plan_limits.plan_limit_mode(db, key), "locked": bool(meta.get("locked")),
                    "was_enforced_before": not meta["new"],
                    "over_limit_orgs": len(plan_limits.plan_limit_orgs_over(db, key)) if key in plan_limits.PLATFORM_VISIBLE_KEYS else None})
    return {"items": out}


@router.get("/plan-limits/{key}/over-limit")
def plan_limit_over_limit(key: str, current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """The organizations currently over one limit (shown in the 'switch to Enforce' confirmation)."""
    from app.modules.billing import plan_limits
    if key not in plan_limits.LIMIT_KEYS:
        raise HTTPException(status_code=404, detail="Unknown plan limit.")
    return {"key": key, "organizations": plan_limits.plan_limit_orgs_over(db, key)}


@router.put("/plan-limits/{key}")
def set_plan_limit_mode(key: str, data: dict = Body(...), current_user=Depends(get_current_super_admin),
                        db: Session = Depends(get_db)):
    """Switch one limit to off / warn / enforce. Needs a reason; audited (PLAN_LIMIT_MODE_CHANGED)."""
    from app.modules.billing import plan_limits
    return plan_limits.set_plan_limit_mode(db, key, data.get("mode"), data.get("reason"), current_user.id)


@router.get("/organizations/{organization_id}/plan-limits")
def organization_plan_limits(organization_id: int, current_user=Depends(get_current_super_admin),
                             db: Session = Depends(get_db)):
    """Usage vs limit per key for the organization drawer ('Pay schedules 3 / 2')."""
    from app.modules.billing import plan_limits
    return {"organization_id": organization_id, "items": plan_limits.plan_limit_status(db, organization_id, keys=plan_limits.PLATFORM_VISIBLE_KEYS)}


@router.get("/plan-limits-over-limit/organizations")
def organizations_over_any_limit(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    """Organization ids that are over at least one limit, with which keys: feeds the 'Over limit' filter and count."""
    from app.modules.billing import plan_limits
    from app.modules.organizations.models import Organization
    result: dict[int, list] = {}
    for org in db.query(Organization).all():
        # the worker count loads every employee, so the fleet-wide scan leaves it out (it is still in each org's drawer)
        over = [r["key"] for r in plan_limits.plan_limit_status(db, org.id, keys=plan_limits.FLEET_SCAN_KEYS) if r["over_limit"]]
        if over:
            result[org.id] = over
    return {"count": len(result), "organizations": result}


@router.get("/payment-terms")
def get_payment_terms(current_user=Depends(get_current_super_admin), db: Session = Depends(get_db)):
    from app.modules.billing import payment_terms

    return {**payment_terms.get_settings(db), "set_by": _last_change(db, "PAYMENT_TERMS_UPDATED")}


@router.put("/payment-terms")
def update_payment_terms(body: PaymentTermsUpdate, current_user=Depends(get_current_super_admin),
                         db: Session = Depends(get_db)):
    """Default payment terms (days) for Zoiko invoices. Audited (PAYMENT_TERMS_UPDATED)."""
    from app.modules.billing import payment_terms

    return payment_terms.save_default_days(db, body.days, actor_user_id=current_user.id, reason=body.reason)


def _prior_event_count(db: Session, organization_id: int, event_type: str, stripe_invoice_id: str) -> int:
    """How many audit events of this type already exist for this invoice."""
    rows = (
        db.query(BillingCommercialAuditEvent)
        .filter(BillingCommercialAuditEvent.organization_id == organization_id,
                BillingCommercialAuditEvent.event_type == event_type)
        .all()
    )
    return sum(1 for r in rows if (r.payload or {}).get("stripe_invoice_id") == stripe_invoice_id)


@router.post("/organizations/{organization_id}/refund")
def issue_refund(
    organization_id: int,
    data: BillingRefundRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Calls the real Stripe refund API — never just edits a local total.
    Writes a BillingCommercialAuditEvent for every refund issued, append-
    only, same discipline as every other commercial audit trail here."""
    invoice = (
        db.query(BillingInvoice)
        .filter(BillingInvoice.organization_id == organization_id, BillingInvoice.stripe_invoice_id == data.stripe_invoice_id)
        .with_for_update()
        .first()
    )
    if invoice is None:
        raise NotFoundException("Invoice", data.stripe_invoice_id)
    if (invoice.status or "").upper() in {"VOID", "REFUNDED", "CREDITED"}:
        raise BadRequestException(f"A refund cannot be issued against an invoice that is {invoice.status}.")

    # The cap is checked BEFORE Stripe is called: total - credited - refunded
    # (the same rule as credit notes). An omitted amount means "refund what is
    # left", not "refund the whole payment".
    remaining = credit_note_remaining_cents(db, invoice)
    if remaining <= 0:
        raise BadRequestException("Nothing is left to refund on this invoice (credits and refunds already cover it).")
    amount_cents = data.amount_cents if data.amount_cents is not None else remaining
    if amount_cents > remaining:
        raise BadRequestException(
            f"The refund ({amount_cents / 100:.2f}) is more than what is left on this invoice "
            f"({remaining / 100:.2f} {invoice.currency}) after credit notes and earlier refunds.")

    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        stripe_invoice = stripe.Invoice.retrieve(data.stripe_invoice_id)
        payment_intent = stripe_invoice.payment_intent
        if not payment_intent:
            raise BadRequestException("This invoice has no associated payment to refund.")
        refund = stripe.Refund.create(
            payment_intent=payment_intent,
            amount=amount_cents,
            reason="requested_by_customer",
            # prior-refund count makes a LATER legitimate refund a new request
            # while a double-click before commit collapses into one.
            idempotency_key=idem_key(
                "refund", invoice.id, amount_cents, _prior_event_count(
                    db, organization_id, "REFUND_ISSUED", data.stripe_invoice_id),
                request_id=data.request_id),
        )
    except stripe.error.StripeError as e:
        raise BadRequestException(f"Stripe refund error: {str(e)}")

    try:
        invoice.amount_refunded = Decimal(_cents(invoice.amount_refunded) + amount_cents) / 100
        invoice.status = "REFUNDED" if _cents(invoice.amount_refunded) >= _cents(invoice.total) else "PARTIALLY_REFUNDED"
        db.add(BillingCommercialAuditEvent(
            organization_id=organization_id,
            actor_user_id=current_user.id,
            event_type="REFUND_ISSUED",
            payload={
                "stripe_invoice_id": data.stripe_invoice_id,
                "stripe_refund_id": refund.id,
                "amount_cents": amount_cents,
                "reason": data.reason,
            },
        ))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("[refund] local write failed for organization_id=%s (Stripe refund %s)", organization_id, refund.id)
        raise BadRequestException("The refund was made in Stripe but could not be saved here. "
                                  "Submit the same request again to finish it.")
    return {"success": True, "stripe_refund_id": refund.id}


def _cents(amount) -> int:
    return int((Decimal(str(amount or 0)) * 100).to_integral_value())


def credit_note_remaining_cents(db: Session, invoice: BillingInvoice) -> int:
    """What can still be credited OR refunded: total - credited - refunded.
    One rule for both, so credits and refunds can never add up past the total."""
    return max(_cents(invoice.total), 0) - _cents(invoice.amount_credited) - _cents(invoice.amount_refunded)


_UNPAID_STATUSES = {"OPEN", "PAST_DUE", "OVERDUE", "FAILED"}


@router.post("/organizations/{organization_id}/credit-note", response_model=BillingCreditNoteResponse)
def issue_credit_note(
    organization_id: int,
    data: BillingCreditNoteIssueRequest,
    current_user=Depends(get_current_super_admin),
    db: Session = Depends(get_db),
):
    """Atomic credit note (Batch A item 4).

    1. Lock the invoice and validate the amount against what is still
       creditable (total - credited - refunded).
    2. Create the Stripe credit note with an idempotency key (a retry after a
       failure later in this function returns the SAME Stripe note).
    3. In ONE transaction: local note + ZP-CN number + stored PDF + invoice
       credited amount/status + audit. Any failure rolls the lot back, so no
       number is consumed and no note exists without its document.
    The customer email is sent after commit (best effort, logged)."""
    q = db.query(BillingInvoice).filter(BillingInvoice.organization_id == organization_id)
    q = (q.filter(BillingInvoice.id == data.invoice_id) if data.invoice_id is not None
         else q.filter(BillingInvoice.stripe_invoice_id == data.stripe_invoice_id))
    invoice = q.with_for_update().first()
    if invoice is None:
        raise NotFoundException("Invoice", data.invoice_id if data.invoice_id is not None else data.stripe_invoice_id)
    if (invoice.status or "").upper() in {"VOID", "REFUNDED", "CREDITED"}:
        raise BadRequestException(f"A credit note cannot be issued against an invoice that is {invoice.status}.")
    remaining = credit_note_remaining_cents(db, invoice)
    if data.amount_cents > remaining:
        raise BadRequestException(
            f"The credit ({data.amount_cents / 100:.2f}) is more than what is left to credit on this invoice "
            f"({max(remaining, 0) / 100:.2f} {invoice.currency}).")

    stripe_note_id = None
    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        # A manually billed invoice has no Stripe invoice: the credit note is Zoiko's own (ZP-CN) document only.
        credit_note = None if not invoice.stripe_invoice_id else stripe.CreditNote.create(
            invoice=invoice.stripe_invoice_id,
            lines=[{"type": "custom_line_item", "description": data.reason, "unit_amount": data.amount_cents, "quantity": 1}],
            idempotency_key=idem_key(
                "creditnote", invoice.id, data.amount_cents, _prior_event_count(
                    db, organization_id, "CREDIT_NOTE_ISSUED", invoice.stripe_invoice_id),
                request_id=data.request_id),
        )
    except stripe.error.StripeError as e:
        raise BadRequestException(f"Stripe credit note error: {str(e)}")

    from app.modules.billing import documents

    stripe_note_id = credit_note.id if credit_note is not None else None
    try:
        note = BillingCreditNote(
            invoice_id=invoice.id, reason=data.reason, amount=Decimal(data.amount_cents) / 100,
            approved_by_user_id=current_user.id, stripe_credit_note_id=stripe_note_id,
        )
        db.add(note)
        db.flush()
        document = documents.issue_credit_note_document(
            db, note, invoice, actor_user_id=current_user.id, stripe_object_id=stripe_note_id, commit=False)
        invoice.amount_credited = Decimal(_cents(invoice.amount_credited) + data.amount_cents) / 100
        if _cents(invoice.amount_credited) >= _cents(invoice.total) and (invoice.status or "").upper() in _UNPAID_STATUSES:
            invoice.status = "CREDITED"
        db.add(BillingCommercialAuditEvent(
            organization_id=organization_id, actor_user_id=current_user.id, event_type="CREDIT_NOTE_ISSUED",
            payload={"stripe_invoice_id": invoice.stripe_invoice_id, "invoice_id": invoice.id,
                     "stripe_credit_note_id": stripe_note_id,
                     "amount_cents": data.amount_cents, "document_number": document.number},
        ))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("[credit-note] local write failed for organization_id=%s (Stripe note %s); "
                         "retrying the same request reuses it", organization_id, stripe_note_id)
        raise BadRequestException(
            "The credit note was created in Stripe but could not be saved here. Nothing was numbered. "
            "Submit the same request again to finish it.")
    db.refresh(note)
    db.refresh(document)
    billing_notifications.safe_notify(billing_notifications.notify_credit_note_issued, db, document, note,
                                      actor_user_id=current_user.id)
    return note
