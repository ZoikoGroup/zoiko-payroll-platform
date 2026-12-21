"""
modules/billing/enterprise_order_form.py
-------------------------------------------
Part 12 — Enterprise Order Forms (signed contracts). Recording one is the ONE
path that directly sets an org billable by human decision, mirroring how this
whole ledger already treats Enterprise as outside self-service entirely.

The contract lifecycle on top of that (no extra tables - history is the
billing audit log, files and invoices are billing documents / invoices):

  record     first signed order form: org commercially active on its terms
  amend      change limits, price, reference or dates mid-term
  renew      a new term (same organization, same order form row)
  end        terminate now: the subscription is cancelled
  invoice    a Zoiko invoice (ZP-INV) for a contract period, OPEN until a
             Super Admin marks it paid - so Revenue & Collections counts it
  upload     the customer-signed contract PDF, kept with the documents

Price terms. New order forms store
    {"amount": 100000, "currency": "USD", "billing_frequency": "annual"}
(frequency: monthly | quarterly | annual | one_time). Older rows such as
{"annual_usd": 100000} are still read (contract_terms below).
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import AlreadyExistsException, BadRequestException, NotFoundException
from app.modules.billing import entitlements, jurisdiction_entitlement
from app.modules.billing.models import (
    BillingAuthority,
    BillingCommercialAuditEvent,
    BillingSubscription,
    EnterpriseOrderForm,
    SubscriptionStatus,
)

logger = logging.getLogger("zoiko_payroll.billing.order_form")

# ── Price terms ──────────────────────────────────────────────────────────

FREQUENCY_MONTHS = {"monthly": 1, "quarterly": 3, "annual": 12, "one_time": None}
FREQUENCY_LABEL = {"monthly": "Monthly fee", "quarterly": "Quarterly fee", "annual": "Annual fee",
                   "one_time": "One-time fee"}
_LEGACY_KEY = re.compile(r"^(annual|yearly|monthly|quarterly|total|amount|fee|annual_fee|monthly_fee)(?:_([a-z]{3}))?$")
_LEGACY_FREQUENCY = {"annual": "annual", "yearly": "annual", "annual_fee": "annual", "monthly": "monthly",
                     "monthly_fee": "monthly", "quarterly": "quarterly", "total": "one_time"}


def _decimal(value) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _term_months(term_start: Optional[date], term_end: Optional[date]) -> Optional[int]:
    if not term_start or not term_end or term_end <= term_start:
        return None
    # 1 Jan -> 1 Jan next year = 12; 1 Jan -> 31 Dec = 12 (a partial month counts).
    months = (term_end.year - term_start.year) * 12 + (term_end.month - term_start.month)
    if term_end.day > term_start.day:
        months += 1
    return max(1, months)


def contract_terms(price_terms: Optional[dict], term_start: Optional[date] = None,
                   term_end: Optional[date] = None) -> dict:
    """{currency, amount, frequency, monthly, annual} from an order form's
    price terms (structured or legacy). Amounts are Decimal or None; a
    one-time fee is spread over the term when the term has an end."""
    terms = price_terms or {}
    currency = str(terms.get("currency") or "").upper() or None
    amount = _decimal(terms.get("amount"))
    frequency = str(terms.get("billing_frequency") or "").lower() or None
    if amount is None:
        for key, value in terms.items():
            match = _LEGACY_KEY.match(str(key).lower())
            if not match or _decimal(value) is None:
                continue
            amount = _decimal(value)
            currency = currency or (match.group(2) or "").upper() or None
            frequency = frequency or _LEGACY_FREQUENCY.get(match.group(1))
            break
    if frequency not in FREQUENCY_MONTHS:
        frequency = None
    monthly = None
    if amount is not None and frequency:
        months = FREQUENCY_MONTHS[frequency]
        if months:
            monthly = (amount / months).quantize(Decimal("0.01"))
        else:
            span = _term_months(term_start, term_end)
            monthly = (amount / span).quantize(Decimal("0.01")) if span else None
    return {
        "currency": currency or ("USD" if amount is not None else None),
        "amount": amount,
        "frequency": frequency,
        "monthly": monthly,
        "annual": (monthly * 12).quantize(Decimal("0.01")) if monthly is not None else None,
    }


def require_price_or_complimentary(form: EnterpriseOrderForm) -> None:
    """A5: an order form with no price, or a 0 price, cannot be sent, recorded as signed or activated -
    unless the Super Admin ticked "Complimentary" and gave a reason (kept in the price terms)."""
    terms = form.negotiated_price_terms or {}
    amount = contract_terms(terms, form.term_start, form.term_end)["amount"]
    if amount is not None and amount > 0:
        return
    if terms.get("complimentary") is True and str(terms.get("complimentary_reason") or "").strip():
        return
    raise BadRequestException(
        "This order form has no price. Add a price, or tick Complimentary and give a reason.")


def invoice_amount_for_period(form: EnterpriseOrderForm) -> tuple[Optional[str], Optional[Decimal]]:
    """(currency, amount) one contract invoice bills: the fee per billing
    period (the whole fee for one_time)."""
    terms = contract_terms(form.negotiated_price_terms, form.term_start, form.term_end)
    return terms["currency"], terms["amount"]


# ── Contract status ──────────────────────────────────────────────────────

STATUS_ACTIVE = "active"
STATUS_EXPIRING = "expiring"        # ends within EXPIRING_DAYS
STATUS_EXPIRED = "expired"          # term_end passed, never renewed or ended
STATUS_NOT_STARTED = "not_started"
STATUS_ENDED = "ended"              # terminated: subscription cancelled
EXPIRING_DAYS = 60


def contract_status(form: EnterpriseOrderForm, subscription: Optional[BillingSubscription],
                    today: Optional[date] = None) -> tuple[str, Optional[int]]:
    """(status, days until term end or None)."""
    today = today or date.today()
    days_left = (form.term_end - today).days if form.term_end else None
    if subscription is not None and subscription.status == SubscriptionStatus.CANCELLED.value:
        return STATUS_ENDED, days_left
    if form.term_start and form.term_start > today:
        return STATUS_NOT_STARTED, days_left
    if days_left is not None and days_left < 0:
        return STATUS_EXPIRED, days_left
    if days_left is not None and days_left <= EXPIRING_DAYS:
        return STATUS_EXPIRING, days_left
    return STATUS_ACTIVE, days_left


# ── Shared steps ─────────────────────────────────────────────────────────

def _midnight(d: date) -> datetime:
    return datetime.combine(d, datetime.min.time())


def _snapshot(form: EnterpriseOrderForm) -> dict:
    return {
        "contract_reference": form.contract_reference,
        "negotiated_scale_limits": form.negotiated_scale_limits,
        "negotiated_price_terms": form.negotiated_price_terms,
        "term_start": form.term_start.isoformat() if form.term_start else None,
        "term_end": form.term_end.isoformat() if form.term_end else None,
    }


def _sync_subscription(db: Session, form: EnterpriseOrderForm) -> BillingSubscription:
    """The org's ENTERPRISE_ORDER_FORM subscription, ACTIVE over the term
    (an open-ended term runs 100 years)."""
    period_end = (_midnight(form.term_end) if form.term_end
                  else _midnight(form.term_start.replace(year=form.term_start.year + 100)))
    sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == form.organization_id).first()
    if sub is None:
        sub = BillingSubscription(
            organization_id=form.organization_id,
            plan_version_id=None,
            billing_authority=BillingAuthority.ENTERPRISE_ORDER_FORM.value,
            status=SubscriptionStatus.ACTIVE.value,
            current_period_start=_midnight(form.term_start),
            current_period_end=period_end,
        )
    else:
        sub.plan_version_id = None
        sub.scheduled_plan_version_id = None
        sub.status = SubscriptionStatus.ACTIVE.value
        sub.current_period_start = _midnight(form.term_start)
        sub.current_period_end = period_end
        sub.cancel_requested_at = None
    db.add(sub)
    return sub


def _issue_order_form_document(db: Session, form: EnterpriseOrderForm, actor_user_id: Optional[int],
                               note_prefix: str = "", send_email: bool = True):
    """ZP-OF document + BIL-006 email, after the contract change committed:
    a document or email failure is logged and never undoes the change."""
    try:
        from app.modules.billing import documents, notifications

        document = documents.issue_order_form_document(db, form, actor_user_id=actor_user_id, note_prefix=note_prefix)
        if send_email:
            notifications.safe_notify(notifications.notify_order_form_issued, db, document, form,
                                      actor_user_id=actor_user_id)
        return document
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("[order-form] document/email failed for organization_id=%s", form.organization_id)
        return None


def _get_form(db: Session, organization_id: int) -> EnterpriseOrderForm:
    form = db.query(EnterpriseOrderForm).filter(EnterpriseOrderForm.organization_id == organization_id).first()
    if form is None:
        raise NotFoundException("Enterprise Order Form", organization_id)
    return form


def get_order_form(db: Session, organization_id: int) -> EnterpriseOrderForm:
    return _get_form(db, organization_id)


# ── Record ───────────────────────────────────────────────────────────────

def record_order_form(
    db: Session,
    organization_id: int,
    contract_reference: str,
    negotiated_scale_limits: dict,
    negotiated_price_terms: dict,
    term_start: date,
    term_end: Optional[date],
    signed_by_user_id: int,
    send_email: bool = True,
) -> EnterpriseOrderForm:
    """Records a signed Order Form and, in the same transaction:
      - sets Organization.commercial_route = ENTERPRISE_ORDER_FORM,
        billing_classification = COMMERCIAL_ACTIVE, charge_enabled = True
      - creates/updates the matching BillingSubscription with
        billing_authority = ENTERPRISE_ORDER_FORM (no plan_version_id:
        Enterprise limits come from negotiated_scale_limits)
      - sets service_commencement_at = term_start (an Enterprise deal's
        commencement is whatever the contract says, not "now")
    """
    from app.modules.organizations.models import Organization

    existing = db.query(EnterpriseOrderForm).filter(EnterpriseOrderForm.organization_id == organization_id).first()
    if existing is not None:
        raise AlreadyExistsException("Enterprise Order Form", "organization_id")

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise NotFoundException("Organization", organization_id)
    if term_end is not None and term_end <= term_start:
        raise BadRequestException("The term end must be after the term start.")

    # §12 — refuse rather than silently overwrite a BillingSubscription under
    # a DIFFERENT commercial route (e.g. an existing self-service customer).
    entitlements.assert_no_overlapping_billable_ownership(db, organization_id, BillingAuthority.ENTERPRISE_ORDER_FORM.value)

    order_form = EnterpriseOrderForm(
        organization_id=organization_id,
        contract_reference=contract_reference,
        negotiated_scale_limits=negotiated_scale_limits,
        negotiated_price_terms=negotiated_price_terms,
        term_start=term_start,
        term_end=term_end,
        signed_by=signed_by_user_id,
        acceptance_status=ACCEPTED,
        accepted_at=datetime.utcnow(),
    )
    require_price_or_complimentary(order_form)
    db.add(order_form)
    _activate_order_form(db, org, order_form, signed_by_user_id)
    db.commit()
    db.refresh(order_form)

    _issue_order_form_document(db, order_form, signed_by_user_id, send_email=send_email)
    return order_form


def _activate_order_form(db: Session, org, order_form: EnterpriseOrderForm, signed_by_user_id: int) -> None:
    """Everything that makes an accepted order form real (shared by 'record as signed' and 'accept a sent form'):
    the org becomes billable on the Enterprise route and its subscription is active over the term. Does not commit."""
    organization_id = org.id
    contract_reference = order_form.contract_reference
    term_start = order_form.term_start

    org.billing_classification = "COMMERCIAL_ACTIVE"
    org.charge_enabled = True
    org.billing_onboarding_status = "ACTIVE"
    # A paying customer: an org coming from a free trial leaves EVALUATION
    # (same as convert_trial_to_paid and the first real Stripe charge), so
    # production-only actions (authority filings, ...) are no longer refused.
    org.workspace_type = "PRODUCTION"
    from app.modules.billing import plan_resolver

    plan_resolver.record_signup_path(org, plan_resolver.SIGNUP_PATH_ENTERPRISE, "ENTERPRISE")
    org.service_commencement_at = _midnight(term_start)
    db.add(org)

    _sync_subscription(db, order_form)
    # §12 — the single place commercial_route/billing_authority are set together.
    entitlements.resolve_commercial_route(db, org, BillingAuthority.ENTERPRISE_ORDER_FORM.value)

    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id,
        actor_user_id=signed_by_user_id,
        event_type="ENTERPRISE_ORDER_FORM_RECORDED",
        payload={"contract_reference": contract_reference, "term_start": term_start.isoformat(),
                 "after": _snapshot(order_form)},
    ))
    db.flush()
    jurisdiction_entitlement.safe_reconcile(db, organization_id, actor_user_id=signed_by_user_id,
                                            reason="enterprise_order_form")


# ── Draft -> send -> accept ──────────────────────────────────────────────

DRAFT, SENT, ACCEPTED = "DRAFT", "SENT", "ACCEPTED"


def _require_accepted(form: EnterpriseOrderForm) -> None:
    if (form.acceptance_status or ACCEPTED) != ACCEPTED:
        raise BadRequestException("This order form has not been accepted yet. Send it and record it as signed first.")


def create_draft_order_form(db: Session, organization_id: int, contract_reference: str, negotiated_scale_limits: dict,
                            negotiated_price_terms: dict, term_start: date, term_end: Optional[date],
                            actor_user_id: int) -> EnterpriseOrderForm:
    """Prepare an order form without activating anything: no billing change until it is sent and accepted."""
    from app.modules.organizations.models import Organization

    if db.query(EnterpriseOrderForm).filter(EnterpriseOrderForm.organization_id == organization_id).first():
        raise AlreadyExistsException("Enterprise Order Form", "organization_id")
    if db.query(Organization).filter(Organization.id == organization_id).first() is None:
        raise NotFoundException("Organization", organization_id)
    if term_end is not None and term_end <= term_start:
        raise BadRequestException("The term end must be after the term start.")
    entitlements.assert_no_overlapping_billable_ownership(db, organization_id, BillingAuthority.ENTERPRISE_ORDER_FORM.value)
    form = EnterpriseOrderForm(
        organization_id=organization_id, contract_reference=contract_reference,
        negotiated_scale_limits=negotiated_scale_limits, negotiated_price_terms=negotiated_price_terms,
        term_start=term_start, term_end=term_end, signed_by=None, acceptance_status=DRAFT)
    db.add(form)
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=actor_user_id, event_type="ENTERPRISE_ORDER_FORM_DRAFTED",
        payload={"contract_reference": contract_reference, "after": _snapshot(form)}))
    db.commit()
    db.refresh(form)
    return form


def send_order_form(db: Session, organization_id: int, *, actor_user_id: int) -> EnterpriseOrderForm:
    """Email the order form (ZP-OF document) to the organization's billing contacts for signature. May be sent again."""
    form = _get_form(db, organization_id)
    if form.acceptance_status == ACCEPTED:
        raise BadRequestException("This order form is already accepted.")
    require_price_or_complimentary(form)
    form.acceptance_status, form.sent_at = SENT, datetime.utcnow()
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=actor_user_id, event_type="ENTERPRISE_ORDER_FORM_SENT",
        payload={"contract_reference": form.contract_reference}))
    db.commit()
    db.refresh(form)
    _issue_order_form_document(db, form, actor_user_id, note_prefix="For signature: ")
    return form


def accept_order_form(db: Session, organization_id: int, *, actor_user_id: int, send_email: bool = True) -> EnterpriseOrderForm:
    """The customer signed: record it as accepted. This is the moment the subscription becomes active."""
    from app.modules.organizations.models import Organization

    form = _get_form(db, organization_id)
    if form.acceptance_status == ACCEPTED:
        raise BadRequestException("This order form is already accepted.")
    if form.acceptance_status != SENT:
        raise BadRequestException("Send the order form first, then record it as signed.")
    require_price_or_complimentary(form)
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    entitlements.assert_no_overlapping_billable_ownership(db, organization_id, BillingAuthority.ENTERPRISE_ORDER_FORM.value)
    form.acceptance_status, form.accepted_at, form.signed_by = ACCEPTED, datetime.utcnow(), actor_user_id
    _activate_order_form(db, org, form, actor_user_id)
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=actor_user_id, event_type="ENTERPRISE_ORDER_FORM_ACCEPTED",
        payload={"contract_reference": form.contract_reference, "after": _snapshot(form)}))
    db.commit()
    db.refresh(form)
    # One email: the confirmation, with the accepted order form attached (not the document email as well).
    document = _issue_order_form_document(db, form, actor_user_id, note_prefix="Accepted: ", send_email=False)
    from app.modules.billing import lifecycle_emails, notifications as _n
    if send_email:
        _n.safe_notify(lifecycle_emails.notify_order_form_accepted, db, form, document)
    return form


# ── Amend / renew / end ──────────────────────────────────────────────────

CHANGE_AMENDED = "AMENDED"
CHANGE_RENEWED = "RENEWED"


def change_order_form(
    db: Session,
    organization_id: int,
    *,
    change: str,
    actor_user_id: int,
    reason: str,
    contract_reference: Optional[str] = None,
    negotiated_scale_limits: Optional[dict] = None,
    negotiated_price_terms: Optional[dict] = None,
    term_start: Optional[date] = None,
    term_end: Optional[date] = None,
    clear_term_end: bool = False,
    send_email: bool = True,
) -> EnterpriseOrderForm:
    """Amend (mid-term change) or renew (a new term) the org's order form.
    Fields left None keep their value. A renewal re-activates an ended or
    expired contract. Audited with the before/after terms; a new ZP-OF
    document is issued. The caller runs the country-limit guard first."""
    if change not in (CHANGE_AMENDED, CHANGE_RENEWED):
        raise BadRequestException("change must be AMENDED or RENEWED")
    if not (reason or "").strip():
        raise BadRequestException("A reason is required.")
    form = _get_form(db, organization_id)
    _require_accepted(form)
    sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == organization_id).first()
    status, _ = contract_status(form, sub)
    if change == CHANGE_AMENDED and status == STATUS_ENDED:
        raise BadRequestException("This contract has ended. Renew it to start a new term.")

    before = _snapshot(form)
    if contract_reference is not None:
        form.contract_reference = contract_reference
    if negotiated_scale_limits is not None:
        form.negotiated_scale_limits = negotiated_scale_limits
    if negotiated_price_terms is not None:
        form.negotiated_price_terms = negotiated_price_terms
    if term_start is not None:
        form.term_start = term_start
    if clear_term_end:
        form.term_end = None
    elif term_end is not None:
        form.term_end = term_end
    if form.term_end is not None and form.term_end <= form.term_start:
        raise BadRequestException("The term end must be after the term start.")
    if change == CHANGE_RENEWED and form.term_end is not None and form.term_end <= date.today():
        raise BadRequestException("A renewed term must end in the future.")
    db.add(form)

    _sync_subscription(db, form)
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is not None:
        org.charge_enabled = True
        org.billing_classification = "COMMERCIAL_ACTIVE"
        org.workspace_type = "PRODUCTION"
        db.add(org)
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=actor_user_id,
        event_type=f"ENTERPRISE_ORDER_FORM_{change}",
        payload={"reason": reason.strip(), "before": before, "after": _snapshot(form)},
    ))
    db.flush()
    jurisdiction_entitlement.safe_reconcile(db, organization_id, actor_user_id=actor_user_id,
                                            reason=f"enterprise_order_form_{change.lower()}")
    db.commit()
    db.refresh(form)
    document = _issue_order_form_document(db, form, actor_user_id,
                                          note_prefix="Amended" if change == CHANGE_AMENDED else "Renewed",
                                          send_email=(send_email and change != CHANGE_RENEWED))
    if change == CHANGE_RENEWED and send_email:   # one email: "Renewed" with the renewed order form attached
        from app.modules.billing import lifecycle_emails, notifications as _n
        renewed_sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == organization_id).first()
        if renewed_sub is not None:
            _n.safe_notify(lifecycle_emails.notify_renewed, db, renewed_sub, obj_suffix=f":form{form.id}",
                       document=document, contract=True)
    return form


def end_order_form(db: Session, organization_id: int, *, actor_user_id: int, reason: str) -> EnterpriseOrderForm:
    """Terminate the contract now: the subscription is cancelled (the org
    loses paid access, exactly like a cancelled card subscription) and the
    term ends today. Renewing later re-activates it."""
    if not (reason or "").strip():
        raise BadRequestException("A reason is required.")
    form = _get_form(db, organization_id)
    _require_accepted(form)
    sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == organization_id).first()
    status, _ = contract_status(form, sub)
    if status == STATUS_ENDED:
        raise BadRequestException("This contract has already ended.")
    before = _snapshot(form)
    today = date.today()
    # The term ends today (a not-yet-started contract: the day after it starts).
    form.term_end = max(today, form.term_start + timedelta(days=1))
    db.add(form)
    now = datetime.utcnow()
    if sub is not None:
        sub.status = SubscriptionStatus.CANCELLED.value
        sub.current_period_end = now
        db.add(sub)
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is not None:
        org.charge_enabled = False
        db.add(org)
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=actor_user_id, event_type="ENTERPRISE_ORDER_FORM_ENDED",
        payload={"reason": reason.strip(), "before": before, "after": _snapshot(form)},
    ))
    # Churn in Revenue & Collections counts SUBSCRIPTION_CANCELLED events.
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=actor_user_id, event_type="SUBSCRIPTION_CANCELLED",
        payload={"source": "enterprise_order_form", "reason": reason.strip()},
    ))
    db.commit()
    db.refresh(form)
    from app.modules.billing import lifecycle_emails, notifications as _n
    _n.safe_notify(lifecycle_emails.notify_subscription_ended, db, organization_id, date.today(),
                   obj=f"form:{form.id}:ended:{date.today().isoformat()}")
    return form


# ── Contract invoices ────────────────────────────────────────────────────

def issue_contract_invoice(
    db: Session, organization_id: int, *, actor_user_id: int, period_start: date, period_end: date,
    amount: Optional[Decimal] = None, currency: Optional[str] = None, note: str = "",
    due_date: Optional[date] = None, send_email: bool = True, due_date_reason: str = "",
):
    """A Zoiko invoice (ZP-INV) for one contract period: a BillingInvoice row
    (OPEN - outstanding until marked paid) plus its numbered PDF, emailed to
    the org's billing contacts. Amount/currency default to the contract's
    fee per billing period."""
    from app.modules.billing import documents, notifications, payment_terms
    from app.modules.billing.models import BillingDocumentKind, BillingInvoice, BillingInvoiceLine

    form = _get_form(db, organization_id)
    _require_accepted(form)
    if period_end < period_start:
        raise BadRequestException("The period end must not be before the period start.")
    default_currency, default_amount = invoice_amount_for_period(form)
    amount = _decimal(amount) if amount is not None else default_amount
    # E5: an amount that is not the contract's price for the period needs a note saying why; a due date that is not the
    # normal terms needs a reason. Both are kept in the audit row.
    if amount is not None and default_amount is not None and amount != default_amount and not (note or "").strip():
        raise BadRequestException(f"The amount differs from the contract price ({default_amount}). Add a note saying why.")
    default_due = payment_terms.due_date_for(db, date.today(), form)
    if due_date is not None and due_date != default_due and len((due_date_reason or "").strip()) < 5:
        raise BadRequestException(f"The due date differs from the normal terms ({default_due.isoformat()}). Give a reason.")
    currency = (currency or default_currency or "").upper() or None
    if amount is None or amount <= 0:
        raise BadRequestException("Enter the invoice amount: the contract has no readable price.")
    if not currency:
        raise BadRequestException("Choose the invoice currency.")
    sub = db.query(BillingSubscription).filter(BillingSubscription.organization_id == organization_id).first()
    from app.modules.billing import tax_rules
    from app.modules.organizations.models import Organization
    _org = db.query(Organization).filter(Organization.id == organization_id).first()
    _entity, _rule, tax = tax_rules.for_organization(db, _org, currency, amount)   # H2: the Super Admin's rule, never invented
    _ref = form.contract_reference if (form.contract_reference or "-").strip() not in ("", "-") else "order form"
    description = (f"Enterprise contract {_ref} - "
                   f"{period_start.strftime('%d %b %Y')} to {period_end.strftime('%d %b %Y')}")
    invoice = BillingInvoice(
        organization_id=organization_id, subscription_id=sub.id if sub else None, stripe_invoice_id=None,
        status="OPEN", total=amount + tax, tax_amount=tax, subtotal=amount, currency=currency,
        issued_at=datetime.utcnow(),
        # Issue date + the order form's terms (else the Super Admin default, 30 days); the admin can set an explicit date.
        due_date=due_date or default_due,
    )
    db.add(invoice)
    db.flush()
    db.add(BillingInvoiceLine(invoice_id=invoice.id, description=description[:255], component_type="CONTRACT",
                              quantity=1, unit_amount=amount, line_total=amount))
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=actor_user_id, event_type="CONTRACT_INVOICE_ISSUED",
        payload={"invoice_id": invoice.id, "contract_reference": form.contract_reference,
                 "period_start": period_start.isoformat(), "period_end": period_end.isoformat(),
                 "amount": str(amount), "tax_amount": str(tax), "currency": currency,
                 "differs_from_contract_price": bool(default_amount is not None and amount != default_amount),
                 "due_date": (due_date or default_due).isoformat(), "due_date_reason": (due_date_reason or "").strip() or None},
    ))
    db.commit()
    document = documents.issue_document(
        db, organization_id=organization_id, kind=BillingDocumentKind.INVOICE.value, currency=currency,
        lines=[{"description": description, "quantity": 1, "amount": amount}], reference=form.contract_reference,
        tax_amount=tax, tax_name=_rule["name"] if _rule else None, tax_rate=_rule["rate"] if _rule else None,
        tax_note=_rule["note"] if _rule else None,
        note=(note or "").strip() or "Payable per the terms of the signed order form.",
        billing_invoice_id=invoice.id, order_form_id=form.id, actor_user_id=actor_user_id,
    )
    invoice.number = document.number                       # the Zoiko ZP-INV number (empty field, so allowed)
    from app.modules.billing import inapp
    inapp.notify_invoice_issued(db, invoice)                # the bell, for the org admins
    db.commit()
    if send_email:
        notifications.safe_notify(notifications.notify_contract_invoice_issued, db, document,
                                  actor_user_id=actor_user_id)
    return invoice, document


PAYMENT_METHODS = {"bank_transfer": "Bank transfer", "card": "Card", "other": "Other"}


def mark_invoice_paid(db: Session, organization_id: int, invoice_id: int, *, actor_user_id: int,
                      paid_on: Optional[date] = None, payment_reference: str = "", method: Optional[str] = None,
                      reason: str = "", send_email: Optional[bool] = None):
    """A manually billed invoice (no Stripe id) was paid: OPEN -> PAID (E7).

    Needs the payment date, method and a reason (reference is required for a bank transfer). It sets the paid date,
    issues a ZP-RCT receipt (kept in Documents), rings the bell for the org admins and - only when `send_email` is True -
    emails the receipt. Returns (invoice, receipt_document)."""
    from app.modules.billing import documents, inapp, notifications
    from app.modules.billing.models import BillingDocumentKind, BillingInvoice

    invoice = (db.query(BillingInvoice)
               .filter(BillingInvoice.id == invoice_id, BillingInvoice.organization_id == organization_id).first())
    if invoice is None:
        raise NotFoundException("Invoice", invoice_id)
    if invoice.stripe_invoice_id:
        raise BadRequestException("Card invoices are settled by Stripe; they cannot be marked paid here.")
    if invoice.status == "PAID":
        raise BadRequestException("This invoice is already paid.")
    if invoice.status not in ("OPEN", "PAST_DUE", "OVERDUE"):
        raise BadRequestException(f"An invoice in status {invoice.status} cannot be marked paid.")
    if paid_on is None:
        raise BadRequestException("Enter the date the payment was received.")
    if paid_on > date.today():
        raise BadRequestException("The payment date cannot be in the future.")
    if invoice.issued_at and paid_on < invoice.issued_at.date():
        raise BadRequestException("The payment date cannot be before the invoice was issued.")
    if method not in PAYMENT_METHODS:
        raise BadRequestException("Choose how it was paid: bank transfer, card or other.")
    reference = (payment_reference or "").strip()[:200]
    if method == "bank_transfer" and not reference:
        raise BadRequestException("Enter the bank transfer reference.")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Give a reason (for example how the payment was confirmed), at least 5 characters.")
    if send_email is None:
        raise BadRequestException("Say explicitly whether to email the receipt: send_email must be true or false.")

    invoice.status = "PAID"
    invoice.paid_at = datetime.combine(paid_on, datetime.min.time())
    db.add(invoice)
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=actor_user_id, event_type="CONTRACT_INVOICE_PAID",
        payload={"invoice_id": invoice.id, "paid_on": paid_on.isoformat(), "method": method,
                 "payment_reference": reference, "reason": reason, "receipt_emailed": bool(send_email)},
    ))
    db.commit()
    net = Decimal(str(invoice.total or 0)) - Decimal(str(invoice.tax_amount or 0))
    receipt = documents.issue_document(
        db, organization_id=organization_id, kind=BillingDocumentKind.RECEIPT.value, currency=invoice.currency,
        lines=[{"description": f"Payment received for invoice {invoice.number or '#' + str(invoice.id)}", "quantity": 1, "amount": net}],
        tax_amount=Decimal(str(invoice.tax_amount or 0)), issued_at=datetime.utcnow(),
        reference=invoice.number, note=f"Paid on {paid_on.strftime('%d %b %Y')} by {PAYMENT_METHODS[method]}"
        + (f". Reference: {reference}" if reference else "") + ".",
        billing_invoice_id=invoice.id, actor_user_id=actor_user_id,
    )
    inapp.notify_org_admins(db, organization_id, kind="payment_received", title=f"Payment received: {invoice.currency} {invoice.total}",
                            body=f"Invoice {invoice.number or '#' + str(invoice.id)} is paid. Receipt {receipt.number}.",
                            link="/organization-admin/subscription", dedupe_key=f"receipt:{invoice.id}")
    db.commit()
    if send_email:
        notifications.safe_notify(notifications.notify_payment_receipt, db, receipt, invoice, actor_user_id=actor_user_id)
    db.refresh(invoice)
    return invoice, receipt


# ── Signed contract file ─────────────────────────────────────────────────

SIGNED_CONTRACT_KIND = "signed_contract"
SIGNED_CONTRACT_SOURCE = "upload"
SIGNED_CONTRACT_MAX_BYTES = 10 * 1024 * 1024


def store_signed_contract(db: Session, organization_id: int, *, data: bytes, filename: str,
                          actor_user_id: int):
    """Keep the customer-signed contract PDF with the org's billing
    documents (no Zoiko number: it is the customer's document)."""
    import hashlib

    from app.modules.billing.models import BillingDocument

    form = _get_form(db, organization_id)
    if not data or not data.startswith(b"%PDF"):
        raise BadRequestException("The signed contract must be a PDF file.")
    if len(data) > SIGNED_CONTRACT_MAX_BYTES:
        raise BadRequestException("The signed contract must be smaller than 10 MB.")
    currency = contract_terms(form.negotiated_price_terms)["currency"] or "USD"
    document = BillingDocument(
        organization_id=organization_id, kind=SIGNED_CONTRACT_KIND, number=None, source=SIGNED_CONTRACT_SOURCE,
        order_form_id=form.id, currency=currency, issued_at=datetime.utcnow(), pdf_bytes=data,
        pdf_sha256=hashlib.sha256(data).hexdigest(), status="issued", created_by_user_id=actor_user_id,
        stripe_object_id=(filename or "signed-contract.pdf")[:100],
    )
    db.add(document)
    db.flush()
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=actor_user_id, event_type="SIGNED_CONTRACT_UPLOADED",
        payload={"document_id": document.id, "filename": filename, "sha256": document.pdf_sha256,
                 "contract_reference": form.contract_reference},
    ))
    db.commit()
    db.refresh(document)
    return document


# ── Read models for the Order Forms page ─────────────────────────────────

HISTORY_EVENTS = (
    "ENTERPRISE_ORDER_FORM_RECORDED", "ENTERPRISE_ORDER_FORM_AMENDED", "ENTERPRISE_ORDER_FORM_RENEWED",
    "ENTERPRISE_ORDER_FORM_ENDED", "CONTRACT_INVOICE_ISSUED", "CONTRACT_INVOICE_PAID", "SIGNED_CONTRACT_UPLOADED",
    "COUNTRY_LIMIT_DOWNGRADE_OVERRIDE",
)


def _user_names(db: Session, ids) -> dict:
    from app.modules.auth.models import User

    ids = {i for i in ids if i}
    if not ids:
        return {}
    out = {}
    for u in db.query(User).filter(User.id.in_(ids)).all():
        name = " ".join(x for x in (u.first_name, u.last_name) if x).strip()
        out[u.id] = name or u.email
    return out


def _money(value) -> Optional[str]:
    return str(value) if value is not None else None


def _ended_org_status(sub) -> dict:
    """E9: what the organization became when its contract ended. A cancelled subscription blocks adding employees and running
    payroll (require_active_subscription) until the customer chooses a plan or starts the free evaluation."""
    st = (sub.status if sub is not None else "NONE")
    return {"subscription_status": st, "restricted": st not in ("ACTIVE", "PAST_DUE", "INCOMPLETE", "TRIALING"),
            "text": ("Subscription cancelled. The workspace is restricted: the customer must choose a plan (or start the free evaluation) "
                     "to add employees and run payroll again." if st not in ("ACTIVE", "PAST_DUE", "INCOMPLETE", "TRIALING")
                     else f"Subscription is {st.lower().replace('_', ' ')}.")}


_FREQUENCY_MONTHS = {"monthly": 1, "quarterly": 3, "annual": 12, "yearly": 12}


def _invoice_due_reason(form, status, terms, org_invoices, today: date) -> Optional[str]:
    """E4: an accepted, running contract with a price that needs its next invoice. "never_invoiced" = nothing issued since the
    term started; "period_elapsed" = the last invoice's billing period (per the billing frequency) is over."""
    if form.acceptance_status not in (None, ACCEPTED) or status in (STATUS_ENDED, STATUS_NOT_STARTED):
        return None
    if not terms.get("amount") or Decimal(str(terms["amount"])) <= 0 or not form.term_start or form.term_start > today:
        return None
    real = [i for i in org_invoices if i.status not in ("VOID",)]
    if not real:
        return "never_invoiced"
    months = _FREQUENCY_MONTHS.get(terms.get("frequency") or "")
    if not months:
        return None
    last = max((i.issued_at for i in real if i.issued_at), default=None)
    if last is None:
        return None
    m = last.month - 1 + months
    covered_until = date(last.year + m // 12, m % 12 + 1, min(last.day, 28))
    return "period_elapsed" if covered_until <= today and (form.term_end is None or covered_until < form.term_end) else None


def order_form_summaries(db: Session, today: Optional[date] = None, include_test: bool = False) -> list[dict]:
    """Every order form with its contract status, value, invoices and the
    name of whoever recorded it - newest first."""
    from app.modules.billing.models import BillingDocument, BillingInvoice
    from app.modules.organizations.models import Organization

    today = today or date.today()
    query = (db.query(EnterpriseOrderForm, Organization)
             .join(Organization, Organization.id == EnterpriseOrderForm.organization_id))
    if not include_test:                                   # A3: test organizations are hidden unless asked for
        query = query.filter(Organization.is_test_org.is_(False))
    rows = query.order_by(EnterpriseOrderForm.created_at.desc()).all()
    org_ids = [form.organization_id for form, _ in rows]
    subs = {s.organization_id: s for s in db.query(BillingSubscription)
            .filter(BillingSubscription.organization_id.in_(org_ids)).all()} if org_ids else {}
    invoices: dict[int, list] = {}
    for inv in (db.query(BillingInvoice).filter(BillingInvoice.organization_id.in_(org_ids),
                                                BillingInvoice.stripe_invoice_id.is_(None)).all() if org_ids else []):
        invoices.setdefault(inv.organization_id, []).append(inv)
    signed = {d.organization_id for d in (db.query(BillingDocument.organization_id)
                                          .filter(BillingDocument.kind == SIGNED_CONTRACT_KIND,
                                                  BillingDocument.organization_id.in_(org_ids)).all()
                                          if org_ids else [])}
    names = _user_names(db, [form.signed_by for form, _ in rows])
    of_numbers: dict[int, str] = {}                                    # E3: newest ZP-OF number per order form
    for d in (db.query(BillingDocument).filter(BillingDocument.kind == "order_form", BillingDocument.number.isnot(None),
                                               BillingDocument.order_form_id.in_([f.id for f, _ in rows]))
              .order_by(BillingDocument.id.asc()).all() if rows else []):
        of_numbers[d.order_form_id] = d.number
    out = []
    for form, org in rows:
        status, days_left = contract_status(form, subs.get(form.organization_id), today)
        if form.acceptance_status in (DRAFT, SENT):
            status = form.acceptance_status.lower()               # "draft" / "sent": nothing is active yet
        terms = contract_terms(form.negotiated_price_terms, form.term_start, form.term_end)
        org_invoices = invoices.get(form.organization_id, [])
        outstanding: dict[str, Decimal] = {}
        for inv in org_invoices:
            if inv.status in ("OPEN", "PAST_DUE", "OVERDUE"):
                cur = (inv.currency or "").upper()
                outstanding[cur] = outstanding.get(cur, Decimal("0")) + Decimal(inv.total or 0)
        due_reason = _invoice_due_reason(form, status, terms, org_invoices, today or date.today())
        out.append({
            "id": form.id,
            "organization_id": form.organization_id,
            "organization_name": org.organization_name,
            "organization_code": org.organization_code,
            "is_test_org": bool(org.is_test_org),
            "contract_reference": form.contract_reference,             # the customer's own reference (optional text)
            "order_form_number": of_numbers.get(form.id),              # E3: the ZP-OF-YYYY-NNNNNN number = the contract ID
            "invoice_due": due_reason is not None,                 # E4
            "invoice_due_reason": due_reason,
            "uninvoiced": due_reason == "never_invoiced",
            "org_status_after": (_ended_org_status(subs.get(form.organization_id)) if status == STATUS_ENDED else None),   # E9
            "signed_pdf_missing": form.acceptance_status in (None, ACCEPTED) and form.organization_id not in signed,   # E8
            "negotiated_scale_limits": form.negotiated_scale_limits or {},
            "negotiated_price_terms": form.negotiated_price_terms or {},
            "term_start": form.term_start.isoformat() if form.term_start else None,
            "term_end": form.term_end.isoformat() if form.term_end else None,
            "status": status,
            "acceptance_status": form.acceptance_status or ACCEPTED,
            "sent_at": form.sent_at.isoformat() + "Z" if form.sent_at else None,
            "accepted_at": form.accepted_at.isoformat() + "Z" if form.accepted_at else None,
            "days_left": days_left,
            "price": {"currency": terms["currency"], "amount": _money(terms["amount"]),
                      "frequency": terms["frequency"], "monthly": _money(terms["monthly"]),
                      "annual": _money(terms["annual"])},
            "invoice_count": len(org_invoices),
            "outstanding": [{"currency": c, "total": str(v)} for c, v in sorted(outstanding.items())],
            "has_signed_contract": form.organization_id in signed,
            "signed_by": form.signed_by,
            "signed_by_name": names.get(form.signed_by),
            "created_at": form.created_at.isoformat() + "Z" if form.created_at else None,
        })
    return out


def order_form_history(db: Session, organization_id: int) -> dict:
    """The contract's timeline (audit events), its invoices and documents."""
    from app.modules.billing import documents
    from app.modules.billing.models import BillingDocument, BillingInvoice

    _get_form(db, organization_id)
    events = (db.query(BillingCommercialAuditEvent)
              .filter(BillingCommercialAuditEvent.organization_id == organization_id,
                      BillingCommercialAuditEvent.event_type.in_(HISTORY_EVENTS))
              .order_by(BillingCommercialAuditEvent.created_at.desc(), BillingCommercialAuditEvent.id.desc()).all())
    names = _user_names(db, [e.actor_user_id for e in events])
    invoices = (db.query(BillingInvoice)
                .filter(BillingInvoice.organization_id == organization_id, BillingInvoice.stripe_invoice_id.is_(None))
                .order_by(BillingInvoice.issued_at.desc()).all())
    inv_docs = {d.billing_invoice_id: d for d in db.query(BillingDocument)
                .filter(BillingDocument.organization_id == organization_id, BillingDocument.kind == "invoice",
                        BillingDocument.billing_invoice_id.isnot(None)).all()}
    docs = (db.query(BillingDocument)
            .filter(BillingDocument.organization_id == organization_id,
                    BillingDocument.kind.in_(("order_form", SIGNED_CONTRACT_KIND, "invoice", "receipt", "credit_note")),
                    BillingDocument.source != "stripe")
            .order_by(BillingDocument.issued_at.desc(), BillingDocument.id.desc()).all())
    return {
        "events": [{
            "id": e.id, "event_type": e.event_type, "actor_user_id": e.actor_user_id,
            "actor_name": names.get(e.actor_user_id), "payload": e.payload or {},
            "created_at": e.created_at.isoformat() + "Z" if e.created_at else None,
        } for e in events],
        "invoices": [{
            "id": i.id, "status": i.status, "total": str(i.total), "currency": i.currency,
            "subtotal": str(i.subtotal if i.subtotal is not None else i.total), "tax_amount": str(i.tax_amount or 0),
            "amount_credited": str(i.amount_credited or 0),
            "due_date": i.due_date.isoformat() if i.due_date else None,
            "paid_at": i.paid_at.isoformat() + "Z" if i.paid_at else None,
            "issued_at": i.issued_at.isoformat() + "Z" if i.issued_at else None,
            "document_id": inv_docs[i.id].id if i.id in inv_docs else None,
            "document_number": inv_docs[i.id].number if i.id in inv_docs else None,
        } for i in invoices],
        "documents": [{
            **documents.document_summary(d),
            "filename": d.stripe_object_id if d.kind == SIGNED_CONTRACT_KIND else None,
        } for d in docs],
    }


# ── Expiry reminders ─────────────────────────────────────────────────────

def run_contract_expiry_reminders(db: Session, *, days=(60, 30, 7), today: Optional[date] = None) -> dict:
    """Once per (contract end date, days-before): the customer's billing
    contacts and Zoiko's Super Admins get a contract-ending email. Idempotent
    through the email key, so it is safe on every reminder-job run."""
    from app.modules.billing import notifications

    today = today or date.today()
    wanted = {int(d) for d in days}
    sent, scanned = [], 0
    subs = {s.organization_id: s for s in db.query(BillingSubscription).filter(
        BillingSubscription.billing_authority == BillingAuthority.ENTERPRISE_ORDER_FORM.value).all()}
    for form in db.query(EnterpriseOrderForm).filter(EnterpriseOrderForm.term_end.isnot(None)).all():
        scanned += 1
        status, days_left = contract_status(form, subs.get(form.organization_id), today)
        if status == STATUS_ENDED or days_left not in wanted:
            continue
        try:
            if notifications.notify_contract_expiring(db, form, days_left=days_left):
                sent.append({"organization_id": form.organization_id, "days_left": days_left})
        except Exception:  # noqa: BLE001
            logger.exception("[contract-expiry] failed for organization_id=%s", form.organization_id)
    return {"scanned": scanned, "sent": sent}


# ── Eligibility ──────────────────────────────────────────────────────────

def list_order_form_eligibility(db: Session) -> list[dict]:
    """For every organization: can a signed Enterprise Order Form be
    recorded for it today, and if not, why? Plus what the form needs to
    know up front (countries in use, default country).

    Mirrors exactly the two refusal paths in record_order_form / §12's
    assert_no_overlapping_billable_ownership so the picker can never offer
    an org that the create endpoint would reject:
      - an EnterpriseOrderForm row already exists for the org (409)
      - a BillingSubscription exists under a NON-Enterprise commercial
        route (403 — overlapping billable ownership)
    An org with a subscription already on the ENTERPRISE_ORDER_FORM route
    but no Order Form row is eligible (record_order_form would update it).
    """
    from app.modules.billing.models import EnterpriseOrderForm as Eof
    from app.modules.billing.models import OrganizationJurisdiction, OrganizationJurisdictionStatus
    from app.modules.organizations.models import Organization

    subs = {s.organization_id: s for s in db.query(BillingSubscription).all()}
    forms = {f.organization_id: f for f in db.query(Eof).all()}
    countries_in_use: dict[int, int] = {}
    for (org_id,) in db.query(OrganizationJurisdiction.organization_id).filter(
            OrganizationJurisdiction.status == OrganizationJurisdictionStatus.ACTIVE.value).all():
        countries_in_use[org_id] = countries_in_use.get(org_id, 0) + 1

    items = []
    for org in db.query(Organization).order_by(Organization.organization_name).all():
        reason = None
        if org.id in forms:
            f = forms[org.id]
            if f.acceptance_status in (DRAFT, SENT):
                reason = f"Already has a {f.acceptance_status.lower()} order form ({f.contract_reference}). Open it from the list."
            else:
                st, _days = contract_status(f, subs.get(org.id), date.today())
                reason = (f"Active contract until {f.term_end.strftime('%d %b %Y')} ({f.contract_reference})." if st != STATUS_ENDED and f.term_end
                          else f"Has an order form on file ({f.contract_reference}); open it from the list to amend or renew."
                          if st != STATUS_ENDED else f"Contract {f.contract_reference} has ended; renew it from the list.")
        else:
            sub = subs.get(org.id)
            if sub is not None and sub.billing_authority != BillingAuthority.ENTERPRISE_ORDER_FORM.value:
                reason = (
                    f"Already has a {sub.billing_authority} billing relationship — "
                    "migrate it before recording an Order Form."
                )
        items.append(
            {
                "organization_id": org.id,
                "organization_name": org.organization_name,
                "organization_code": org.organization_code,
                "is_test_org": bool(org.is_test_org),
                "country": org.country,
                "currency": org.currency,
                "countries_in_use": max(1, countries_in_use.get(org.id, 0)),
                "eligible": reason is None,
                "block_reason": reason,
            }
        )
    return items
