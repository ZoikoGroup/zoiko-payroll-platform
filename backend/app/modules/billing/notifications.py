"""
modules/billing/notifications.py
--------------------------------
Subscription billing emails, all routed through the shared communications
dispatcher (audit row in communication_events, idempotency, retry with
backoff on transient SMTP failures):

    BIL-001  billing.payment_succeeded   receipt: amount, currency, plan, transaction ID, date
    BIL-002  billing.invoice_issued      the invoice (PDF attached when Stripe's copy downloads)
    BIL-003  billing.payment_failed      failure notice with a retry link
    BIL-004  billing.renewal_upcoming    Stripe invoice.upcoming reminder
    BIL-005  billing.trial_ending        free trial ends soon (Core now, scheduled plan next)
    BIL-006  billing.order_form_issued   Enterprise order form document (ZP-OF PDF)
    BIL-007  billing.credit_note_issued  credit note document (ZP-CN PDF)

Keys are derived from the Stripe invoice id, so the webhook and the
success-page reconciliation (POST /billing/checkout/confirm) can both call
notify_invoice_paid for the same invoice and the customer still gets one
email of each kind. A deliberate resend passes a nonce, which makes a new key.

Amounts are always in the currency Stripe charged, never the organization's
payroll currency.
"""

import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Iterable, List, Optional

from sqlalchemy.orm import Session

from app.modules.communications.service import idempotency_key, queue_email

logger = logging.getLogger("zoiko_payroll.billing")

MODULE = "billing"
EVENT_PAYMENT_SUCCEEDED, TPL_PAYMENT_SUCCEEDED = "billing.payment_succeeded", "BIL-001"
EVENT_INVOICE_ISSUED, TPL_INVOICE_ISSUED = "billing.invoice_issued", "BIL-002"
EVENT_PAYMENT_FAILED, TPL_PAYMENT_FAILED = "billing.payment_failed", "BIL-003"
EVENT_RENEWAL_UPCOMING, TPL_RENEWAL_UPCOMING = "billing.renewal_upcoming", "BIL-004"
EVENT_TRIAL_ENDING, TPL_TRIAL_ENDING = "billing.trial_ending", "BIL-005"
EVENT_ORDER_FORM_ISSUED, TPL_ORDER_FORM_ISSUED = "billing.order_form_issued", "BIL-006"
EVENT_CREDIT_NOTE_ISSUED, TPL_CREDIT_NOTE_ISSUED = "billing.credit_note_issued", "BIL-007"
EVENT_CONTRACT_INVOICE, TPL_CONTRACT_INVOICE = "billing.contract_invoice_issued", "BIL-008"
EVENT_CONTRACT_EXPIRING, TPL_CONTRACT_EXPIRING = "billing.contract_expiring", "BIL-009"
EVENT_DUNNING_NOTICE, TPL_DUNNING_NOTICE = "billing.dunning_notice", "BIL-010"

# Events shown in the billing email log (org admin + Super Admin), with the
# organization-created welcome emails the same customer expects to see.
BILLING_LOG_EVENTS = (
    EVENT_PAYMENT_SUCCEEDED, EVENT_INVOICE_ISSUED, EVENT_PAYMENT_FAILED, EVENT_RENEWAL_UPCOMING,
    EVENT_TRIAL_ENDING, EVENT_ORDER_FORM_ISSUED, EVENT_CREDIT_NOTE_ISSUED,
    EVENT_CONTRACT_INVOICE, EVENT_CONTRACT_EXPIRING, EVENT_DUNNING_NOTICE,
    "billing.subscription_started", "billing.trial_ended", "billing.plan_changed", "billing.subscription_renewed",
    "billing.cancellation_scheduled", "billing.cancellation_feedback", "billing.plan_ending", "billing.subscription_ended", "billing.order_form_accepted",
    "commercial.organization_created", "commercial.evaluation_created",
)

# How a stored communication_events.outcome reads in the log. Stored values
# are never renamed (used across the platform); this is display only.
# D7: a "delivered" status needs the production mail provider's delivery
# webhooks - when that provider is chosen, its webhook sets it on the row and
# this map gains "delivered". Until then nothing claims delivery.
DELIVERY_STATUS = {
    "pending": ("queued", "Queued"),
    "sent": ("sent", "Sent"),
    "failed": ("failed", "Failed"),
    "not_delivered": ("suppressed_local_mode", "Suppressed (not sent)"),
    "skipped_duplicate": ("duplicate_skipped", "Duplicate skipped"),
}
DELIVERY_STATUS_FILTER = {value[0]: outcome for outcome, value in DELIVERY_STATUS.items()}

# Stripe amounts are in the currency's minor unit; these have none.
_ZERO_DECIMAL = {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"}


def _get(obj, key, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    try:
        return obj[key]
    except (KeyError, TypeError, IndexError):
        return getattr(obj, key, default)


def to_dict(stripe_obj) -> dict:
    if stripe_obj is None:
        return {}
    if isinstance(stripe_obj, dict) and not hasattr(stripe_obj, "to_dict"):
        return stripe_obj
    return stripe_obj.to_dict() if hasattr(stripe_obj, "to_dict") else dict(stripe_obj)


def format_amount(minor_units, currency: str) -> str:
    """'USD 499.00' / 'INR 41,500.00' / 'JPY 5,000' from Stripe minor units."""
    code = (currency or "").upper()
    value = Decimal(int(minor_units or 0))
    if code in _ZERO_DECIMAL:
        return f"{code} {value:,.0f}"
    return f"{code} {value / 100:,.2f}"


def _fmt_ts(ts, with_time: bool = True) -> str:
    if not ts:
        return ""
    dt = datetime.fromtimestamp(int(ts), tz=timezone.utc)
    return dt.strftime("%d %b %Y %H:%M") if with_time else dt.strftime("%d %b %Y")


def _transaction_id(invoice: dict) -> str:
    """Charge / payment-intent id across Stripe API versions (the flat
    fields were removed in 2025 versions in favour of invoice.payments)."""
    for key in ("charge", "payment_intent"):
        val = invoice.get(key)
        if isinstance(val, dict):
            val = val.get("id")
        if val:
            return str(val)
    payments = (invoice.get("payments") or {}).get("data") or []
    for p in payments:
        payment = (p or {}).get("payment") or {}
        val = payment.get("payment_intent") or payment.get("charge")
        if isinstance(val, dict):
            val = val.get("id")
        if val:
            return str(val)
    return ""


def _period_label(invoice: dict) -> str:
    lines = ((invoice.get("lines") or {}).get("data")) or []
    period = (lines[0] or {}).get("period") if lines else None
    start = (period or {}).get("start") or invoice.get("period_start")
    end = (period or {}).get("end") or invoice.get("period_end")
    if start and end and start != end:
        return f"{_fmt_ts(start, False)} - {_fmt_ts(end, False)}"
    return ""


def invoice_facts(invoice) -> dict:
    """Plain values from a Stripe Invoice (object or dict) — safe to hand to
    a send that runs after the request session is closed."""
    inv = to_dict(invoice)
    paid_at = ((inv.get("status_transitions") or {}).get("paid_at")) or inv.get("created")
    return {
        "stripe_invoice_id": inv.get("id") or "",
        "number": inv.get("number") or inv.get("id") or "",
        "currency": (inv.get("currency") or "").upper(),
        "amount_paid": int(inv.get("amount_paid") or 0),
        "amount_due": int(inv.get("amount_due") or 0),
        "total": int(inv.get("total") or 0),
        "status": inv.get("status") or "",
        "hosted_invoice_url": inv.get("hosted_invoice_url") or "",
        "invoice_pdf": inv.get("invoice_pdf") or "",
        "created": inv.get("created"),
        "paid_at": paid_at,
        "attempt_count": int(inv.get("attempt_count") or 0),
        "next_payment_attempt": inv.get("next_payment_attempt"),
        "customer_email": inv.get("customer_email") or "",
        "transaction_id": _transaction_id(inv),
        "period_label": _period_label(inv),
        "failure_reason": ((inv.get("last_finalization_error") or {}).get("message") or ""),
        "subscription_id": _subscription_id(inv),
    }


def _subscription_id(inv: dict) -> Optional[str]:
    flat = inv.get("subscription")
    if isinstance(flat, dict):
        flat = flat.get("id")
    if flat:
        return flat
    return (((inv.get("parent") or {}).get("subscription_details") or {}).get("subscription"))


def organization_name(db: Session, organization_id: int) -> str:
    from app.modules.organizations.models import Organization

    org = db.query(Organization).filter(Organization.id == organization_id).first()
    return (org.organization_name if org else None) or "your organization"


def plan_name_for_org(db: Session, organization_id: int) -> str:
    from app.modules.billing.entitlements import get_active_subscription
    from app.modules.billing.models import BillingPlan, BillingPlanVersion, BillingSubscription

    sub = get_active_subscription(db, organization_id) or (
        db.query(BillingSubscription).filter(BillingSubscription.organization_id == organization_id).first()
    )
    if sub is not None and sub.plan_version_id:
        version = db.query(BillingPlanVersion).filter(BillingPlanVersion.id == sub.plan_version_id).first()
        plan = db.query(BillingPlan).filter(BillingPlan.id == version.plan_id).first() if version else None
        if plan is not None:
            return plan.name
    return "subscription"


def billing_recipients(db: Session, organization_id: int, fallback_email: str = "") -> List[str]:
    """Active Org Admins first, then the organization's own contact address,
    then the email Stripe has for the customer — de-duplicated."""
    from app.modules.auth.models import User, UserRole
    from app.modules.organizations.models import Organization

    seen, out = set(), []

    def _add(addr):
        addr = (addr or "").strip()
        if addr and addr.lower() not in seen:
            seen.add(addr.lower())
            out.append(addr)

    admins = (
        db.query(User)
        .filter(User.organization_id == organization_id, User.role == UserRole.ORG_ADMIN, User.is_active.is_(True))
        .order_by(User.id.asc())
        .all()
    )
    for u in admins:
        _add(u.email)
    if not out:
        org = db.query(Organization).filter(Organization.id == organization_id).first()
        _add(org.email if org else None)
    if not out:
        _add(fallback_email)
    return out


def _key(organization_id, event, recipient, template_id, obj, nonce=None):
    return idempotency_key(organization_id, event, recipient, template_id, obj + (f":resend:{nonce}" if nonce else ""))


def notify_invoice_paid(
    db: Session, organization_id: int, invoice, *, plan_name: Optional[str] = None,
    kinds: Iterable[str] = ("receipt", "invoice"), recipients: Optional[List[str]] = None,
    resend_nonce: Optional[str] = None, actor_user_id=None,
) -> int:
    """Queue the receipt (BIL-001) and the invoice (BIL-002) for a paid
    invoice. A $0 invoice (a deferred-start subscription's trial record) is
    not a payment: no email. Returns the number of sends queued/attempted."""
    from app.services.email_service import send_invoice_email, send_payment_succeeded_email

    f = invoice if isinstance(invoice, dict) and "stripe_invoice_id" in invoice else invoice_facts(invoice)
    if not f["stripe_invoice_id"] or f["amount_paid"] <= 0:
        return 0
    org_name = organization_name(db, organization_id)
    plan = plan_name or plan_name_for_org(db, organization_id)
    amount = format_amount(f["amount_paid"], f["currency"])
    to = recipients or billing_recipients(db, organization_id, f["customer_email"])
    obj = f"inv:{f['stripe_invoice_id']}"
    count = 0
    for rcpt in to:
        if "receipt" in kinds:
            queue_email(
                MODULE, EVENT_PAYMENT_SUCCEEDED, TPL_PAYMENT_SUCCEEDED, rcpt,
                _key(organization_id, EVENT_PAYMENT_SUCCEEDED, rcpt, TPL_PAYMENT_SUCCEEDED, obj, resend_nonce),
                send_payment_succeeded_email,
                send_kwargs=dict(
                    email=rcpt, organization_name=org_name, plan_name=plan, amount_display=amount,
                    transaction_id=f["transaction_id"], paid_at=f"{_fmt_ts(f['paid_at'])} UTC",
                    invoice_number=f["number"], receipt_url=f["hosted_invoice_url"], organization_id=organization_id,
                    invoice_pdf_url=f["invoice_pdf"],
                ),
                organization_id=organization_id, actor_user_id=actor_user_id, db=db,
            )
            count += 1
        if "invoice" in kinds:
            queue_email(
                MODULE, EVENT_INVOICE_ISSUED, TPL_INVOICE_ISSUED, rcpt,
                _key(organization_id, EVENT_INVOICE_ISSUED, rcpt, TPL_INVOICE_ISSUED, obj, resend_nonce),
                send_invoice_email,
                send_kwargs=dict(
                    email=rcpt, organization_name=org_name, plan_name=plan, invoice_number=f["number"],
                    amount_display=amount, issued_at=f"{_fmt_ts(f['created'])} UTC", status_label="paid",
                    period_label=f["period_label"], invoice_pdf_url=f["invoice_pdf"],
                    hosted_invoice_url=f["hosted_invoice_url"], organization_id=organization_id,
                ),
                organization_id=organization_id, actor_user_id=actor_user_id, db=db,
            )
            count += 1
    if "receipt" in kinds:
        _bell(db, organization_id, EVENT_PAYMENT_SUCCEEDED, f"Payment received: {amount}", plan, obj)
    return count


def _bell(db, organization_id, event, title, body, obj):
    """The in-app bell that goes with a billing email (never fails the email)."""
    try:
        from app.modules.billing import lifecycle_emails

        lifecycle_emails.bell(db, organization_id, event, title=title, body=body or "", obj=obj)
        db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("[billing-email] bell failed for %s", event)
        db.rollback()


def notify_payment_failed(
    db: Session, organization_id: int, invoice, *, plan_name: Optional[str] = None,
    recipients: Optional[List[str]] = None, resend_nonce: Optional[str] = None, actor_user_id=None,
) -> int:
    """BIL-003. One email per failed attempt (Stripe retries on a schedule;
    each failure is news), keyed on the invoice + attempt number."""
    from app.services.email_service import send_payment_failed_email

    f = invoice if isinstance(invoice, dict) and "stripe_invoice_id" in invoice else invoice_facts(invoice)
    if not f["stripe_invoice_id"]:
        return 0
    org_name = organization_name(db, organization_id)
    plan = plan_name or plan_name_for_org(db, organization_id)
    amount = format_amount(f["amount_due"] or f["total"], f["currency"])
    to = recipients or billing_recipients(db, organization_id, f["customer_email"])
    obj = f"inv:{f['stripe_invoice_id']}:attempt:{f['attempt_count']}"
    for rcpt in to:
        queue_email(
            MODULE, EVENT_PAYMENT_FAILED, TPL_PAYMENT_FAILED, rcpt,
            _key(organization_id, EVENT_PAYMENT_FAILED, rcpt, TPL_PAYMENT_FAILED, obj, resend_nonce),
            send_payment_failed_email,
            send_kwargs=dict(
                email=rcpt, organization_name=org_name, plan_name=plan, amount_display=amount,
                invoice_number=f["number"], failure_reason=f["failure_reason"],
                retry_url=f["hosted_invoice_url"],
                next_attempt=_fmt_ts(f["next_payment_attempt"], False),
                organization_id=organization_id,
            ),
            organization_id=organization_id, actor_user_id=actor_user_id, db=db,
        )
    _bell(db, organization_id, EVENT_PAYMENT_FAILED, f"Payment failed: {amount}", "Update your card in Subscription.", obj)
    return len(to)


def notify_upcoming_renewal(db: Session, organization_id: int, invoice, *, plan_name: Optional[str] = None) -> int:
    """BIL-004 from Stripe's invoice.upcoming (sent ahead of each renewal
    when 'Upcoming renewal events' is enabled in Stripe's billing settings).
    The upcoming invoice has no id yet: keyed on subscription + renewal date."""
    from app.services.email_service import send_subscription_renewal_reminder_email

    f = invoice_facts(invoice)
    inv = to_dict(invoice)
    renewal_ts = f["next_payment_attempt"] or inv.get("period_end") or inv.get("due_date")
    if not renewal_ts:
        return 0
    org_name = organization_name(db, organization_id)
    plan = plan_name or plan_name_for_org(db, organization_id)
    amount = format_amount(f["amount_due"] or f["total"], f["currency"])
    renewal_date = _fmt_ts(renewal_ts, False)
    to = billing_recipients(db, organization_id, f["customer_email"])
    obj = f"sub:{f['subscription_id'] or 'unknown'}:renewal:{renewal_date}"
    for rcpt in to:
        queue_email(
            MODULE, EVENT_RENEWAL_UPCOMING, TPL_RENEWAL_UPCOMING, rcpt,
            _key(organization_id, EVENT_RENEWAL_UPCOMING, rcpt, TPL_RENEWAL_UPCOMING, obj),
            send_subscription_renewal_reminder_email,
            send_kwargs=dict(
                email=rcpt, organization_name=org_name, plan_name=plan, amount_display=amount,
                renewal_date=renewal_date, organization_id=organization_id,
            ),
            organization_id=organization_id, db=db,
        )
    _bell(db, organization_id, EVENT_RENEWAL_UPCOMING, f"Your plan renews on {renewal_date}", f"Expected charge {amount}", obj)
    return len(to)


def notify_dunning(db: Session, organization_id: int, *, notice_key: str, subject: str, heading: str,
                   intro: str, consequence: str = "") -> Optional[bool]:
    """BIL-010. Returns True only when at least one recipient's email was
    actually sent (the sweep runs outside a request, so dispatch is inline and
    its bool is real); False when nothing was sent (no recipient / failure);
    None when it was only queued (never counted as proof of notice)."""
    from app.services.email_service import send_dunning_notice_email

    to = billing_recipients(db, organization_id)
    if not to:
        return False
    org_name = organization_name(db, organization_id)
    plan = plan_name_for_org(db, organization_id)
    results = []
    for rcpt in to:
        results.append(queue_email(
            MODULE, EVENT_DUNNING_NOTICE, TPL_DUNNING_NOTICE, rcpt,
            _key(organization_id, EVENT_DUNNING_NOTICE, rcpt, TPL_DUNNING_NOTICE, notice_key),
            send_dunning_notice_email,
            send_kwargs=dict(email=rcpt, organization_name=org_name, plan_name=plan, subject=subject,
                             heading=heading, intro=intro, consequence=consequence,
                             organization_id=organization_id),
            organization_id=organization_id, db=db,
        ))
    if any(r is True for r in results):
        return True
    return None if any(r is None for r in results) else False


def safe_notify(fn, *args, **kwargs) -> int:
    """Billing state changes must never fail (or make Stripe retry a webhook)
    because an email could not be queued — log and carry on."""
    try:
        return fn(*args, **kwargs) or 0
    except Exception:  # noqa: BLE001
        logger.exception("[billing-email] %s failed", getattr(fn, "__name__", "notify"))
        return 0


def email_log(db: Session, organization_id: Optional[int] = None, *, limit: int = 100,
              events: Optional[Iterable[str]] = None, outcome: Optional[str] = None,
              delivery_status: Optional[str] = None, event_type: Optional[str] = None) -> List[dict]:
    """communication_events rows for the billing email log UI. Every send
    attempt has a row (written BEFORE the send); delivery_status is the
    display reading of its stored outcome (DELIVERY_STATUS)."""
    from app.modules.billing.models import BillingDocument
    from app.modules.communications.models import CommunicationEvent

    q = db.query(CommunicationEvent).filter(CommunicationEvent.event_type.in_(list(events or BILLING_LOG_EVENTS)))
    if organization_id is not None:
        q = q.filter(CommunicationEvent.organization_id == organization_id)
    if outcome:
        q = q.filter(CommunicationEvent.outcome == outcome)
    if delivery_status:
        q = q.filter(CommunicationEvent.outcome == DELIVERY_STATUS_FILTER.get(delivery_status, delivery_status))
    if event_type:
        q = q.filter(CommunicationEvent.event_type == event_type)
    rows = q.order_by(CommunicationEvent.created_at.desc(), CommunicationEvent.id.desc()).limit(max(1, min(limit, 500))).all()
    doc_ids = {r.billing_document_id for r in rows if r.billing_document_id}
    numbers = {
        d.id: d.number for d in db.query(BillingDocument).filter(BillingDocument.id.in_(doc_ids))
    } if doc_ids else {}
    out = []
    for r in rows:
        status, label = DELIVERY_STATUS.get(r.outcome, (r.outcome, (r.outcome or "").replace("_", " ").capitalize()))
        out.append({
            "id": r.id,
            "organizationId": r.organization_id,
            "eventType": r.event_type,
            "templateId": r.template_id,
            "recipient": r.recipient_email,
            "outcome": r.outcome,
            "deliveryStatus": status,
            "deliveryStatusLabel": label,
            "attempts": r.attempt_count,
            "error": r.provider_response,
            "documentId": r.billing_document_id,
            "documentNumber": numbers.get(r.billing_document_id),
            "createdAt": r.created_at.isoformat() + "Z" if r.created_at else None,
        })
    return out


# ── Resend / download (Subscription & Billing + Super Admin) ────────────────

def _stripe_invoice_for(row) -> dict:
    """The live Stripe invoice behind a BillingInvoice row ({} when there is
    none or Stripe is unreachable)."""
    if not getattr(row, "stripe_invoice_id", None):
        return {}
    import stripe

    from app.config import settings

    if not settings.STRIPE_SECRET_KEY:
        return {}
    stripe.api_key = settings.STRIPE_SECRET_KEY
    try:
        return to_dict(stripe.Invoice.retrieve(row.stripe_invoice_id))
    except Exception:  # noqa: BLE001
        logger.warning("[billing-email] could not read Stripe invoice %s", row.stripe_invoice_id, exc_info=True)
        return {}


def facts_for_invoice_row(row) -> dict:
    """invoice_facts from Stripe when reachable, else from the local ledger
    row (no PDF link then — the email says so by linking the billing page)."""
    live = _stripe_invoice_for(row)
    if live:
        return invoice_facts(live)
    minor = int(Decimal(str(row.total or 0)) * (1 if (row.currency or "").upper() in _ZERO_DECIMAL else 100))
    ts = int(row.issued_at.replace(tzinfo=timezone.utc).timestamp()) if row.issued_at else None
    return {
        "stripe_invoice_id": row.stripe_invoice_id or f"local-{row.id}", "number": f"INV-{row.id:06d}",
        "currency": (row.currency or "").upper(), "amount_paid": minor if row.status == "PAID" else 0,
        "amount_due": minor, "total": minor, "status": (row.status or "").lower(), "hosted_invoice_url": "",
        "invoice_pdf": "", "created": ts, "paid_at": ts, "attempt_count": 0, "next_payment_attempt": None,
        "customer_email": "", "transaction_id": "", "period_label": "", "failure_reason": "", "subscription_id": None,
    }


def invoice_links(row) -> dict:
    live = _stripe_invoice_for(row)
    return {"pdfUrl": live.get("invoice_pdf") or None, "hostedUrl": live.get("hosted_invoice_url") or None,
            "number": live.get("number") or None}


def resend_invoice_emails(db: Session, row, *, kinds=("receipt", "invoice"), actor_user_id=None,
                          recipients: Optional[List[str]] = None) -> List[dict]:
    """Deliberate resend from the UI: sends NOW (inline, so the caller gets
    the real outcome) under fresh idempotency keys, and returns the email
    log rows it produced."""
    import uuid

    from app.modules.communications.models import CommunicationEvent
    from app.modules.communications.service import dispatch_inline

    facts = facts_for_invoice_row(row)
    nonce = uuid.uuid4().hex[:12]
    started = datetime.utcnow()
    with dispatch_inline():
        if row.status == "PAID":
            facts["amount_paid"] = facts["amount_paid"] or facts["total"]
            notify_invoice_paid(db, row.organization_id, facts, kinds=kinds, recipients=recipients,
                                resend_nonce=nonce, actor_user_id=actor_user_id)
        else:
            notify_payment_failed(db, row.organization_id, facts, recipients=recipients,
                                  resend_nonce=nonce, actor_user_id=actor_user_id)
    rows = (
        db.query(CommunicationEvent)
        .filter(CommunicationEvent.organization_id == row.organization_id,
                CommunicationEvent.idempotency_key.like(f"%resend:{nonce}%"),
                CommunicationEvent.created_at >= started.replace(microsecond=0))
        .all()
    )
    return [{"recipient": r.recipient_email, "eventType": r.event_type, "outcome": r.outcome,
             "error": r.provider_response} for r in rows]


# ── P4: trial ending, order form, credit note (BIL-005/006/007) ─────────────

def _money_display(amount, currency: Optional[str]) -> str:
    try:
        value = Decimal(str(amount if amount is not None else 0))
    except Exception:  # noqa: BLE001
        value = Decimal("0")
    return f"{(currency or '').upper()} {value:,.2f}".strip()


def _billing_day(value) -> str:
    return value.strftime("%d %b %Y") if value else "—"


def trial_ending_kwargs(db: Session, organization_id: int, *, days_left: int, email: str) -> Optional[dict]:
    """BIL-005 facts from the plan resolver (never derived here): None when
    the org is not in a running trial."""
    from app.modules.billing.plan_resolver import resolve_commercial_state

    state = resolve_commercial_state(db, organization_id)
    if state["status"] != "TRIALING" or not state["trial_end"]:
        return None
    effective = state["effective_plan"] or {}
    scheduled = state["scheduled_plan"] or {}
    return dict(
        email=email, organization_name=organization_name(db, organization_id),
        effective_plan_name=effective.get("name") or "Core", trial_end_date=_billing_day(state["trial_end"]),
        days_left=days_left, scheduled_plan_name=scheduled.get("name") or "",
        scheduled_price_display=(_money_display(scheduled.get("monthly_price"), scheduled.get("currency"))
                                 if scheduled.get("monthly_price") is not None else ""),
        organization_id=organization_id,
    )


def notify_trial_ending(db: Session, organization_id: int, *, days_left: int,
                        recipients: Optional[List[str]] = None, resend_nonce: Optional[str] = None,
                        actor_user_id=None) -> int:
    """BIL-005, once per (trial end date, days-before) - safe to run daily."""
    from app.modules.billing.plan_resolver import resolve_commercial_state
    from app.services.email_service import send_trial_ending_email

    state = resolve_commercial_state(db, organization_id)
    if state["status"] != "TRIALING" or not state["trial_end"]:
        return 0
    from app.modules.communications.models import CommunicationEvent

    obj = f"trial:{state['trial_end'].date().isoformat()}:d{days_left}"
    count = 0
    for rcpt in recipients or billing_recipients(db, organization_id):
        kwargs = trial_ending_kwargs(db, organization_id, days_left=days_left, email=rcpt)
        if kwargs is None:
            return count
        key = _key(organization_id, EVENT_TRIAL_ENDING, rcpt, TPL_TRIAL_ENDING, obj, resend_nonce)
        # The reminder job runs several times a day: once this reminder is
        # in the log, skip quietly instead of logging a "duplicate" each run.
        if resend_nonce is None and db.query(CommunicationEvent.id).filter(
                CommunicationEvent.idempotency_key == key).first() is not None:
            continue
        queue_email(
            MODULE, EVENT_TRIAL_ENDING, TPL_TRIAL_ENDING, rcpt,
            key,
            send_trial_ending_email, send_kwargs=kwargs,
            organization_id=organization_id, actor_user_id=actor_user_id, db=db,
        )
        count += 1
    if count:
        _bell(db, organization_id, EVENT_TRIAL_ENDING, f"Your trial ends in {days_left} day(s)",
              "Choose a plan to keep full access.", obj)
    return count


def run_trial_reminders(db: Session, *, days: Iterable[int] = (7, 1), now: Optional[datetime] = None) -> dict:
    """Daily job: BIL-005 for NO-CARD trials whose end is exactly N calendar
    days away (UTC). A trial with a card is covered by the Stripe
    customer.subscription.trial_will_end event. Idempotent through the
    email idempotency key, so running it twice sends nothing new."""
    from app.modules.billing.models import BillingSubscription, SubscriptionStatus

    today = (now or datetime.utcnow()).date()
    wanted = {int(d) for d in days}
    sent, scanned = [], 0
    subs = (
        db.query(BillingSubscription)
        .filter(BillingSubscription.status == SubscriptionStatus.TRIALING.value,
                BillingSubscription.stripe_subscription_id.is_(None))
        .all()
    )
    for sub in subs:
        scanned += 1
        if not sub.current_period_end:
            continue
        days_left = (sub.current_period_end.date() - today).days
        if days_left in wanted:
            try:
                if notify_trial_ending(db, sub.organization_id, days_left=days_left):
                    sent.append({"organization_id": sub.organization_id, "days_left": days_left})
            except Exception:  # noqa: BLE001
                logger.exception("[trial-reminder] failed for organization_id=%s", sub.organization_id)
    return {"scanned": scanned, "sent": sent}


def order_form_kwargs(db: Session, document, order_form, *, email: str) -> dict:
    term = order_form.term_start.isoformat() + (
        f" to {order_form.term_end.isoformat()}" if order_form.term_end else " (open-ended)")
    return dict(
        email=email, organization_name=organization_name(db, document.organization_id),
        document_number=document.number, contract_reference=order_form.contract_reference, term_label=term,
        amount_display=_money_display(document.total, document.currency) if document.total else "Per contract",
        pdf_bytes=document.pdf_bytes, organization_id=document.organization_id,
    )


def notify_order_form_issued(db: Session, document, order_form, *, recipients: Optional[List[str]] = None,
                             resend_nonce: Optional[str] = None, actor_user_id=None) -> int:
    from app.services.email_service import send_order_form_issued_email

    to = recipients or billing_recipients(db, document.organization_id)
    for rcpt in to:
        queue_email(
            MODULE, EVENT_ORDER_FORM_ISSUED, TPL_ORDER_FORM_ISSUED, rcpt,
            _key(document.organization_id, EVENT_ORDER_FORM_ISSUED, rcpt, TPL_ORDER_FORM_ISSUED,
                 f"doc:{document.number}", resend_nonce),
            send_order_form_issued_email, send_kwargs=order_form_kwargs(db, document, order_form, email=rcpt),
            organization_id=document.organization_id, actor_user_id=actor_user_id, db=db,
            billing_document_id=document.id,
        )
    _bell(db, document.organization_id, EVENT_ORDER_FORM_ISSUED, f"Order form {document.number}", "Open Subscription > Documents.",
          f"doc:{document.number}")
    return len(to)


def credit_note_kwargs(db: Session, document, credit_note, *, email: str) -> dict:
    from app.modules.billing.models import BillingDocument

    reference = ""
    if document.billing_invoice_id:
        ref_doc = (db.query(BillingDocument)
                   .filter(BillingDocument.billing_invoice_id == document.billing_invoice_id,
                           BillingDocument.id != document.id).first())
        if ref_doc is not None:
            reference = ref_doc.number or (f"Stripe invoice {ref_doc.stripe_object_id}" if ref_doc.stripe_object_id else "")
    return dict(
        email=email, organization_name=organization_name(db, document.organization_id),
        document_number=document.number, amount_display=_money_display(document.total, document.currency),
        reason=getattr(credit_note, "reason", "") or "", reference=reference, pdf_bytes=document.pdf_bytes,
        organization_id=document.organization_id,
    )


def notify_credit_note_issued(db: Session, document, credit_note, *, recipients: Optional[List[str]] = None,
                              resend_nonce: Optional[str] = None, actor_user_id=None) -> int:
    from app.services.email_service import send_credit_note_issued_email

    to = recipients or billing_recipients(db, document.organization_id)
    for rcpt in to:
        queue_email(
            MODULE, EVENT_CREDIT_NOTE_ISSUED, TPL_CREDIT_NOTE_ISSUED, rcpt,
            _key(document.organization_id, EVENT_CREDIT_NOTE_ISSUED, rcpt, TPL_CREDIT_NOTE_ISSUED,
                 f"doc:{document.number}", resend_nonce),
            send_credit_note_issued_email, send_kwargs=credit_note_kwargs(db, document, credit_note, email=rcpt),
            organization_id=document.organization_id, actor_user_id=actor_user_id, db=db,
            billing_document_id=document.id,
        )
    _bell(db, document.organization_id, EVENT_CREDIT_NOTE_ISSUED, f"Credit note {document.number}",
          f"{_money_display(document.total, document.currency)} credited.", f"doc:{document.number}")
    return len(to)


# ── Enterprise contracts: invoice (BIL-008) and contract ending (BIL-009) ──

def contract_invoice_kwargs(db: Session, document, *, email: str) -> dict:
    from app.modules.billing.models import BillingInvoice, EnterpriseOrderForm

    form = (db.query(EnterpriseOrderForm).filter(EnterpriseOrderForm.id == document.order_form_id).first()
            if document.order_form_id else None)
    invoice = (db.query(BillingInvoice).filter(BillingInvoice.id == document.billing_invoice_id).first()
               if document.billing_invoice_id else None)
    return dict(
        email=email, organization_name=organization_name(db, document.organization_id),
        document_number=document.number, contract_reference=form.contract_reference if form else "",
        amount_display=_money_display(document.total, document.currency),
        status_label=((invoice.status if invoice else "OPEN") or "OPEN").replace("_", " ").lower(),
        pdf_bytes=document.pdf_bytes, organization_id=document.organization_id,
    )


def notify_contract_invoice_issued(db: Session, document, *, recipients: Optional[List[str]] = None,
                                   resend_nonce: Optional[str] = None, actor_user_id=None) -> int:
    """BIL-008: a Zoiko invoice for an Enterprise contract period (ZP-INV PDF attached)."""
    from app.services.email_service import send_contract_invoice_email

    to = recipients or billing_recipients(db, document.organization_id)
    for rcpt in to:
        queue_email(
            MODULE, EVENT_CONTRACT_INVOICE, TPL_CONTRACT_INVOICE, rcpt,
            _key(document.organization_id, EVENT_CONTRACT_INVOICE, rcpt, TPL_CONTRACT_INVOICE,
                 f"doc:{document.number}", resend_nonce),
            send_contract_invoice_email, send_kwargs=contract_invoice_kwargs(db, document, email=rcpt),
            organization_id=document.organization_id, actor_user_id=actor_user_id, db=db,
            billing_document_id=document.id,
        )
    return len(to)


def notify_contract_expiring(db: Session, form, *, days_left: int) -> int:
    """BIL-009, once per (term end, days-before): the customer's billing
    contacts and Zoiko's Super Admins (so someone owns the renewal)."""
    from app.modules.communications.models import CommunicationEvent
    from app.services.email_service import resolve_super_admin_alert_recipients, send_contract_expiring_email

    org_name = organization_name(db, form.organization_id)
    end_label = _billing_day(form.term_end)
    customer = billing_recipients(db, form.organization_id)
    internal = [r for r in resolve_super_admin_alert_recipients(db) if r.lower() not in {c.lower() for c in customer}]
    obj = f"contract:{form.id}:{form.term_end.isoformat()}:d{days_left}"
    count = 0
    for rcpt, audience in [(r, "customer") for r in customer] + [(r, "zoiko") for r in internal]:
        key = _key(form.organization_id, EVENT_CONTRACT_EXPIRING, rcpt, TPL_CONTRACT_EXPIRING, obj)
        if db.query(CommunicationEvent.id).filter(CommunicationEvent.idempotency_key == key).first() is not None:
            continue  # the reminder job runs several times a day
        queue_email(
            MODULE, EVENT_CONTRACT_EXPIRING, TPL_CONTRACT_EXPIRING, rcpt, key,
            send_contract_expiring_email,
            send_kwargs=dict(email=rcpt, organization_name=org_name, contract_reference=form.contract_reference,
                             term_end_label=end_label, days_left=days_left, audience=audience,
                             organization_id=form.organization_id),
            # Zoiko staff copies are not logged against the customer, so the
            # customer's billing email log never lists Zoiko addresses.
            organization_id=form.organization_id if audience == "customer" else None, db=db,
        )
        count += 1
    if count:
        _bell(db, form.organization_id, EVENT_CONTRACT_EXPIRING, f"Your contract ends in {days_left} days ({end_label})",
              "Contact your Zoiko account manager about renewal.", obj)
    return count


# ── Document resend + email preview (Super Admin document center) ──────────

def _document_sources(db: Session, document):
    from app.modules.billing.models import BillingCreditNote, BillingInvoice, EnterpriseOrderForm

    order_form = (db.query(EnterpriseOrderForm).filter(EnterpriseOrderForm.id == document.order_form_id).first()
                  if document.order_form_id else None)
    credit_note = (db.query(BillingCreditNote).filter(BillingCreditNote.id == document.credit_note_id).first()
                   if document.credit_note_id else None)
    invoice = (db.query(BillingInvoice).filter(BillingInvoice.id == document.billing_invoice_id).first()
               if document.billing_invoice_id else None)
    return order_form, credit_note, invoice


def resend_document(db: Session, document, *, actor_user_id=None) -> List[dict]:
    """Send this document's email again NOW (inline) under a fresh key and
    return the log rows produced."""
    import uuid

    from app.modules.communications.models import CommunicationEvent
    from app.modules.communications.service import dispatch_inline

    order_form, credit_note, invoice = _document_sources(db, document)
    if document.kind == "order_form" and order_form is not None:
        fn, args = notify_order_form_issued, (db, document, order_form)
    elif document.kind == "credit_note" and credit_note is not None:
        fn, args = notify_credit_note_issued, (db, document, credit_note)
    elif document.kind == "invoice" and document.source == "zoiko" and order_form is not None:
        fn, args = notify_contract_invoice_issued, (db, document)
    elif document.source == "stripe" and invoice is not None:
        return resend_invoice_emails(db, invoice, kinds=("invoice",), actor_user_id=actor_user_id)
    else:
        raise ValueError("This document has no email to resend.")
    nonce = uuid.uuid4().hex[:12]
    with dispatch_inline():
        fn(*args, resend_nonce=nonce, actor_user_id=actor_user_id)
    rows = (db.query(CommunicationEvent)
            .filter(CommunicationEvent.organization_id == document.organization_id,
                    CommunicationEvent.idempotency_key.like(f"%resend:{nonce}%")).all())
    return [{"recipient": r.recipient_email, "eventType": r.event_type, "outcome": r.outcome,
             "deliveryStatus": DELIVERY_STATUS.get(r.outcome, (r.outcome,))[0], "error": r.provider_response}
            for r in rows]


PREVIEWABLE_EVENTS = (EVENT_TRIAL_ENDING, EVENT_ORDER_FORM_ISSUED, EVENT_CREDIT_NOTE_ISSUED,
                      EVENT_INVOICE_ISSUED, EVENT_PAYMENT_SUCCEEDED, EVENT_PAYMENT_FAILED)


def preview_email(db: Session, event_type: str, *, organization_id: Optional[int] = None, document=None) -> dict:
    """Render a billing email exactly as it would be sent, without sending
    it and without writing a communication_events row: the sender is called
    directly inside email_service.capture_email_preview(). Raises ValueError
    when the event cannot be previewed with what was given."""
    from app.services import email_service

    if document is not None:
        organization_id = document.organization_id
    if organization_id is None:
        raise ValueError("organization_id or document_id is required.")
    recipients = billing_recipients(db, organization_id)
    email = recipients[0] if recipients else "no-billing-contact@invalid"
    order_form, credit_note, invoice = (_document_sources(db, document) if document is not None
                                        else (None, None, None))

    if event_type == EVENT_TRIAL_ENDING:
        from app.modules.billing.plan_resolver import resolve_commercial_state

        state = resolve_commercial_state(db, organization_id)
        if state["status"] != "TRIALING" or not state["trial_end"]:
            raise ValueError("This organization is not in a free trial.")
        days_left = max(0, (state["trial_end"].date() - datetime.utcnow().date()).days)
        call = (email_service.send_trial_ending_email,
                trial_ending_kwargs(db, organization_id, days_left=days_left, email=email))
    elif event_type == EVENT_ORDER_FORM_ISSUED and order_form is not None:
        call = (email_service.send_order_form_issued_email, order_form_kwargs(db, document, order_form, email=email))
    elif event_type == EVENT_CREDIT_NOTE_ISSUED and credit_note is not None:
        call = (email_service.send_credit_note_issued_email,
                credit_note_kwargs(db, document, credit_note, email=email))
    elif event_type in (EVENT_INVOICE_ISSUED, EVENT_PAYMENT_SUCCEEDED, EVENT_PAYMENT_FAILED) and invoice is not None:
        f = facts_for_invoice_row(invoice)
        org_name, plan = organization_name(db, organization_id), plan_name_for_org(db, organization_id)
        if event_type == EVENT_INVOICE_ISSUED:
            call = (email_service.send_invoice_email, dict(
                email=email, organization_name=org_name, plan_name=plan, invoice_number=f["number"],
                amount_display=format_amount(f["total"], f["currency"]), issued_at=f"{_fmt_ts(f['created'])} UTC",
                status_label=(invoice.status or "").lower() or "issued", period_label=f["period_label"],
                invoice_pdf_url=f["invoice_pdf"], hosted_invoice_url=f["hosted_invoice_url"], attach_pdf=False,
                organization_id=organization_id))
        elif event_type == EVENT_PAYMENT_SUCCEEDED:
            call = (email_service.send_payment_succeeded_email, dict(
                email=email, organization_name=org_name, plan_name=plan,
                amount_display=format_amount(f["amount_paid"] or f["total"], f["currency"]),
                transaction_id=f["transaction_id"], paid_at=f"{_fmt_ts(f['paid_at'])} UTC",
                invoice_number=f["number"], receipt_url=f["hosted_invoice_url"], organization_id=organization_id))
        else:
            call = (email_service.send_payment_failed_email, dict(
                email=email, organization_name=org_name, plan_name=plan,
                amount_display=format_amount(f["amount_due"] or f["total"], f["currency"]),
                invoice_number=f["number"], failure_reason=f["failure_reason"], retry_url=f["hosted_invoice_url"],
                next_attempt=_fmt_ts(f["next_payment_attempt"], False), organization_id=organization_id))
    else:
        raise ValueError(f"No preview for {event_type!r} with the given organization/document.")

    sender, kwargs = call
    if kwargs is None:
        raise ValueError("Nothing to preview for this organization.")
    with email_service.capture_email_preview() as box:
        sender(**kwargs, db=db)
    if not box:
        raise ValueError("The email template could not be rendered.")
    return {"eventType": event_type, **box}


# ── Cancellation feedback -> Super Admins (BIL-019) ──────────────────────────

EVENT_CANCELLATION_FEEDBACK = "billing.cancellation_feedback"
TPL_CANCELLATION_FEEDBACK = "BIL-019"


def notify_cancellation_feedback(db: Session, sub, user, *, reason=None, comment=None) -> int:
    """Tell the Super Admins that an organization scheduled its cancellation, with the reason and comment it gave.
    One audited communication per Super Admin (a failed send is recorded and retried by the communications layer)."""
    from app.modules.communications.service import queue_email
    from app.services.email_service import resolve_super_admin_alert_recipients, send_billing_lifecycle_email

    org_id = sub.organization_id
    org_name = organization_name(db, org_id)
    ends = sub.current_period_end.strftime("%d %b %Y") if sub.current_period_end else "-"
    rows = [("Organization", org_name), ("Requested by", getattr(user, "email", "") or "-"),
            ("Reason", (reason or "").strip() or "No reason given"), ("Comment", (comment or "").strip() or "-"),
            ("Access until", ends)]
    recipients = resolve_super_admin_alert_recipients(db)
    for rcpt in recipients:
        queue_email(
            MODULE, EVENT_CANCELLATION_FEEDBACK, TPL_CANCELLATION_FEEDBACK, rcpt,
            _key(org_id, EVENT_CANCELLATION_FEEDBACK, rcpt, TPL_CANCELLATION_FEEDBACK,
                 f"sub:{sub.id}:cancel:{sub.current_period_end.date().isoformat() if sub.current_period_end else ''}"),
            send_billing_lifecycle_email,
            send_kwargs=dict(email=rcpt, subject=f"Cancellation scheduled: {org_name} | Zoiko Payroll",
                             heading="An organization scheduled its cancellation",
                             intro=f"{org_name} will not renew. Its feedback is below.", rows=rows,
                             cta_label="Open Subscriptions & Billing", accent="warning", organization_id=org_id,
                             cta_path="/super-admin/subscriptions-billing"),
            organization_id=org_id, actor_user_id=getattr(user, "id", None), db=db)
    return len(recipients)
