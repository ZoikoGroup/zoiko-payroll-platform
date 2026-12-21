"""Billing lifecycle emails: the types that exist, their on/off switches, and the ones added for the lifecycle pass.

Every email goes through the shared communications dispatcher (audit row, duplicate guard, retry, dev/sandbox mail
rules) and also rings the bell for the org admins. The switches (Super Admin > Billing emails) are all ON by default and
every change is audited. Dunning notices are NOT here: they keep their own switch (billing.dunning_policy).

Date-based emails run from one daily job (billing/scheduler.py). They fire only on the exact reminder day, and the
'ended' ones only for events on or after the day this feature first ran (SINCE_KEY), so a deploy never sends catch-up
emails for dates already passed.
"""

from __future__ import annotations

import html as _html
import json
import logging
from datetime import date, datetime, timedelta
from typing import Optional

from app.core.exceptions import BadRequestException

logger = logging.getLogger("zoiko_payroll.billing")

SWITCHES_KEY = "billing.email_switches"
SINCE_KEY = "billing.lifecycle_emails_since"
SUBSCRIPTION_LINK = "/organization-admin/subscription"

# New event types (existing ones are defined in notifications.py).
EVENT_SUBSCRIPTION_STARTED, TPL_SUBSCRIPTION_STARTED = "billing.subscription_started", "BIL-011"
EVENT_TRIAL_ENDED, TPL_TRIAL_ENDED = "billing.trial_ended", "BIL-012"
EVENT_PLAN_CHANGED, TPL_PLAN_CHANGED = "billing.plan_changed", "BIL-013"
EVENT_SUBSCRIPTION_RENEWED, TPL_SUBSCRIPTION_RENEWED = "billing.subscription_renewed", "BIL-014"
EVENT_CANCELLATION_SCHEDULED, TPL_CANCELLATION_SCHEDULED = "billing.cancellation_scheduled", "BIL-015"
EVENT_PLAN_ENDING, TPL_PLAN_ENDING = "billing.plan_ending", "BIL-016"
EVENT_SUBSCRIPTION_ENDED, TPL_SUBSCRIPTION_ENDED = "billing.subscription_ended", "BIL-017"
EVENT_ORDER_FORM_ACCEPTED, TPL_ORDER_FORM_ACCEPTED = "billing.order_form_accepted", "BIL-018"

# switch key -> (label shown in Super Admin, the email event types the switch controls)
SWITCHABLE = {
    "subscription_started": ("Subscription / plan started", (EVENT_SUBSCRIPTION_STARTED,)),
    "trial_started": ("Trial started", ("commercial.evaluation_created",)),
    "trial_ending": ("Trial ending (7 and 1 days before)", ("billing.trial_ending",)),
    "trial_ended": ("Trial ended", (EVENT_TRIAL_ENDED,)),
    "invoice_issued": ("Invoice issued", ("billing.invoice_issued", "billing.contract_invoice_issued")),
    "payment_received": ("Payment received (receipt)", ("billing.payment_succeeded", "billing.payment_receipt_issued")),
    "payment_failed": ("Payment failed", ("billing.payment_failed",)),
    "credit_note_issued": ("Credit note issued", ("billing.credit_note_issued",)),
    "plan_changed": ("Plan changed (upgrade / downgrade)", (EVENT_PLAN_CHANGED,)),
    "renewal_coming": ("Renewal coming (30 and 7 days before)", ("billing.renewal_upcoming", "billing.contract_expiring")),
    "subscription_renewed": ("Renewed", (EVENT_SUBSCRIPTION_RENEWED,)),
    "cancellation_scheduled": ("Cancellation scheduled", (EVENT_CANCELLATION_SCHEDULED,)),
    "plan_ending": ("Plan ending in 7 days", (EVENT_PLAN_ENDING,)),
    "subscription_ended": ("Subscription ended / expired", (EVENT_SUBSCRIPTION_ENDED,)),
    "order_form_sent": ("Order form sent", ("billing.order_form_issued",)),
    "order_form_accepted": ("Order form accepted / activated", (EVENT_ORDER_FORM_ACCEPTED,)),
}
_EVENT_TO_SWITCH = {ev: key for key, (_l, evs) in SWITCHABLE.items() for ev in evs}


# ── Switches ─────────────────────────────────────────────────────────────────

def _stored_switches(db) -> dict:
    from app.modules.super_admin.models import PlatformSetting

    row = db.query(PlatformSetting).filter(PlatformSetting.key == SWITCHES_KEY).first()
    if row is None or not row.value:
        return {}
    try:
        data = json.loads(row.value)
        return {k: bool(v) for k, v in data.items() if k in SWITCHABLE} if isinstance(data, dict) else {}
    except ValueError:
        return {}


def switches(db) -> dict:
    stored = _stored_switches(db)
    return {key: stored.get(key, True) for key in SWITCHABLE}                # all ON by default


def is_enabled(db, event_type: str) -> bool:
    """True unless this event's type has been switched OFF. Events outside SWITCHABLE (dunning, auth...) are never gated."""
    key = _EVENT_TO_SWITCH.get(event_type)
    if key is None:
        return True
    try:
        return switches(db).get(key, True)
    except Exception:  # noqa: BLE001
        logger.exception("[billing-email] could not read the email switches; treating %s as ON", event_type)
        return True


def save_switch(db, key: str, enabled: bool, *, actor_user_id: int, reason: str) -> dict:
    from app.modules.billing.models import BillingCommercialAuditEvent
    from app.modules.super_admin.models import PlatformSetting

    if key not in SWITCHABLE:
        raise BadRequestException(f"Unknown billing email type '{key}'.")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Give a reason for the change (at least 5 characters).")
    current = switches(db)
    if current[key] == bool(enabled):
        return current
    new = dict(current, **{key: bool(enabled)})
    row = db.query(PlatformSetting).filter(PlatformSetting.key == SWITCHES_KEY).first()
    if row is None:
        row = PlatformSetting(key=SWITCHES_KEY, description="Billing email on/off switches", is_public=False)
        db.add(row)
    row.value = json.dumps(new)
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="BILLING_EMAIL_SWITCH_UPDATED",
        payload={"type": key, "before": current[key], "after": bool(enabled), "reason": reason}))
    db.commit()
    return new


def list_types(db) -> list[dict]:
    on = switches(db)
    return [{"key": key, "label": label, "enabled": on[key], "events": list(evs)}
            for key, (label, evs) in SWITCHABLE.items()]


# ── "Since" marker: no catch-up emails for dates before the feature first ran ─

def since(db) -> date:
    from app.modules.super_admin.models import PlatformSetting

    row = db.query(PlatformSetting).filter(PlatformSetting.key == SINCE_KEY).first()
    if row is not None and row.value:
        try:
            return date.fromisoformat(row.value)
        except ValueError:
            pass
    today = datetime.utcnow().date()
    if row is None:
        row = PlatformSetting(key=SINCE_KEY, description="First day billing lifecycle emails ran", is_public=False)
        db.add(row)
    row.value = today.isoformat()
    db.commit()
    return today


# ── Sending ──────────────────────────────────────────────────────────────────

def _esc(value) -> str:
    return _html.escape(str(value)) if value is not None else ""


def bell(db, organization_id: int, event_type: str, *, title: str, body: str, obj: str) -> int:
    """The in-app notification for the org admins (respects the same switch as the email)."""
    from app.modules.billing import inapp

    if not is_enabled(db, event_type):
        return 0
    return inapp.notify_org_admins(db, organization_id, kind=event_type.replace("billing.", ""), title=title, body=body,
                                   link=SUBSCRIPTION_LINK, dedupe_key=f"{event_type}:{obj}")


def notify(db, organization_id: int, *, event: str, template_id: str, obj: str, subject: str, heading: str,
           intro: str, rows: list, bell_title: str, accent: str = "", cta_label: str = "Open Subscription & Billing",
           recipients: Optional[list] = None, actor_user_id=None, document=None) -> int:
    """One email per billing recipient (key = event + org + recipient + obj, so a re-run is 'Duplicate skipped') and one
    bell per org admin. Returns how many recipients were queued."""
    from app.modules.billing import notifications as n
    from app.services.email_service import send_billing_lifecycle_email

    to = recipients or n.billing_recipients(db, organization_id)
    org_name = n.organization_name(db, organization_id)
    pdf = getattr(document, "pdf_bytes", None) if document is not None else None
    attachments = [(f"{document.number}.pdf", pdf)] if pdf else None
    extra = {"billing_document_id": document.id} if document is not None else {}
    for rcpt in to:
        n.queue_email(
            n.MODULE, event, template_id, rcpt, n._key(organization_id, event, rcpt, template_id, obj),
            send_billing_lifecycle_email,
            send_kwargs=dict(email=rcpt, subject=subject, heading=heading, intro=intro,
                             rows=[("Organization", org_name)] + list(rows), cta_label=cta_label,
                             accent=accent, organization_id=organization_id, attachments=attachments),
            organization_id=organization_id, actor_user_id=actor_user_id, db=db, **extra)
    bell(db, organization_id, event, title=bell_title, body=heading, obj=obj)
    return len(to)


def _day(value) -> str:
    return value.strftime("%d %b %Y") if value else "-"


def _money(amount, currency) -> str:
    from app.modules.billing.notifications import _money_display

    return _money_display(amount, currency)


def _tax_row(currency) -> tuple:
    return ("Tax (not configured)", _money(0, currency))


def _plan_rows(db, plan: Optional[dict]) -> list:
    if not plan:
        return []
    rows = [("Plan", plan.get("name") or "-")]
    if plan.get("monthly_price") is not None:
        rows += [("Price", f"{_money(plan['monthly_price'], plan.get('currency') or 'USD')} per month"),
                 _tax_row(plan.get("currency") or "USD")]
    return rows


# ── The new emails ───────────────────────────────────────────────────────────

def notify_subscription_started(db, sub) -> int:
    """First real payment on a Stripe subscription: plan, start date, price, cycle, next invoice date."""
    from app.modules.billing.plan_resolver import plan_ref

    plan = plan_ref(db, sub.plan_version_id)
    return notify(
        db, sub.organization_id, event=EVENT_SUBSCRIPTION_STARTED, template_id=TPL_SUBSCRIPTION_STARTED,
        obj=f"sub:{sub.id}:started", subject=f"Your {(plan or {}).get('name') or 'Zoiko Payroll'} plan has started | Zoiko Payroll",
        heading="Your plan has started", bell_title="Your plan has started",
        intro="Thank you. Your subscription is now active. These are the details.",
        rows=_plan_rows(db, plan) + [("Started", _day(sub.current_period_start)), ("Billing cycle", "Monthly"),
                                    ("Next invoice", _day(sub.current_period_end))],
        accent="success")


def notify_trial_ended(db, sub, end_day: date) -> int:
    from app.modules.billing.plan_resolver import plan_ref

    chosen = plan_ref(db, sub.scheduled_plan_version_id)
    intro = ("Your free trial has ended and your workspace is now read-only. Choose a plan to restore full access."
             + (f" The plan you picked: {chosen['name']}." if chosen else ""))
    return notify(
        db, sub.organization_id, event=EVENT_TRIAL_ENDED, template_id=TPL_TRIAL_ENDED,
        obj=f"trial:{end_day.isoformat()}:ended", subject="Your Zoiko Payroll trial has ended | Zoiko Payroll",
        heading="Your trial has ended", bell_title="Your trial has ended", intro=intro,
        rows=[("Trial ended", _day(end_day))], accent="warning", cta_label="Choose a plan")


def notify_plan_changed(db, sub, old_version_id, new_version_id, *, effective: Optional[datetime] = None,
                        scheduled_only: bool = False) -> int:
    from app.modules.billing.plan_resolver import plan_ref

    old, new = plan_ref(db, old_version_id), plan_ref(db, new_version_id)
    when = effective or datetime.utcnow()
    old_p, new_p = (old or {}).get("monthly_price"), (new or {}).get("monthly_price")
    kind = "upgraded" if (old_p is not None and new_p is not None and new_p > old_p) else (
        "downgraded" if (old_p is not None and new_p is not None and new_p < old_p) else "changed")
    return notify(
        db, sub.organization_id, event=EVENT_PLAN_CHANGED, template_id=TPL_PLAN_CHANGED,
        obj=f"sub:{sub.id}:{old_version_id}->{new_version_id}:{when.date().isoformat()}",
        subject=f"Your plan was {kind} | Zoiko Payroll", heading=f"Your plan was {kind}",
        bell_title=f"Plan {kind}: {(old or {}).get('name', '?')} to {(new or {}).get('name', '?')}",
        intro=("The new plan is scheduled and starts when your trial ends." if scheduled_only
               else "Your plan has changed. Any price difference was handled by the payment or credit shown in your invoices."),
        rows=[("From", (old or {}).get("name") or "-"), ("To", (new or {}).get("name") or "-"),
              ("Effective", _day(when))] + (_plan_rows(db, new)[1:] if new else []), accent="")


def is_yearly(sub) -> bool:
    """A billing period of about a year (Stripe yearly plans)."""
    start, end = sub.current_period_start, sub.current_period_end
    return bool(start and end and (end - start).days >= 300)


def notify_renewed(db, sub, *, obj_suffix: str = "", document=None, contract: bool = False) -> int:
    """'Renewed' (BIL-014): yearly Stripe plans and manual/contract renewals only. A monthly Stripe renewal gets the
    payment receipt (BIL-001) and nothing more."""
    from app.modules.billing.plan_resolver import plan_ref

    if not contract and not is_yearly(sub):
        return 0

    plan = plan_ref(db, sub.plan_version_id)
    return notify(
        db, sub.organization_id, event=EVENT_SUBSCRIPTION_RENEWED, template_id=TPL_SUBSCRIPTION_RENEWED,
        obj=f"sub:{sub.id}:renewed:{sub.current_period_end.date().isoformat()}{obj_suffix}",
        subject="Your subscription has renewed | Zoiko Payroll", heading="Your subscription has renewed",
        bell_title="Your subscription has renewed", intro=("Your contract was renewed. The renewed order form is attached." if contract
               else "Your subscription renewed. Your receipt is sent separately."),
        rows=([("Plan", plan["name"])] if plan else []) + [("Renewed until", _day(sub.current_period_end))],
        accent="success", document=document)


def notify_renewal_coming(db, sub, days_left: int) -> int:
    """30 days before a Stripe renewal (the 7-day reminder is Stripe's own invoice.upcoming email, BIL-004)."""
    from app.modules.billing.plan_resolver import plan_ref

    plan = plan_ref(db, sub.plan_version_id)
    from app.modules.billing.notifications import EVENT_RENEWAL_UPCOMING, TPL_RENEWAL_UPCOMING

    return notify(
        db, sub.organization_id, event=EVENT_RENEWAL_UPCOMING, template_id=TPL_RENEWAL_UPCOMING,
        obj=f"sub:{sub.id}:renewal:{sub.current_period_end.date().isoformat()}:d{days_left}",
        subject=f"Your plan renews in {days_left} days | Zoiko Payroll", heading=f"Your plan renews in {days_left} days",
        bell_title=f"Your plan renews in {days_left} days",
        intro="No action is needed. Your card on file will be charged on the renewal date.",
        rows=_plan_rows(db, plan) + [("Renewal date", _day(sub.current_period_end))], accent="")


def notify_cancellation_scheduled(db, sub) -> int:
    return notify(
        db, sub.organization_id, event=EVENT_CANCELLATION_SCHEDULED, template_id=TPL_CANCELLATION_SCHEDULED,
        obj=f"sub:{sub.id}:cancel:{sub.current_period_end.date().isoformat()}",
        subject="Your cancellation is scheduled | Zoiko Payroll", heading="Your cancellation is scheduled",
        bell_title=f"Cancellation scheduled for {_day(sub.current_period_end)}",
        intro="Your subscription will not renew. You keep full access until the end date below.",
        rows=[("Access until", _day(sub.current_period_end))], accent="warning")


def notify_plan_ending(db, sub, days_left: int) -> int:
    return notify(
        db, sub.organization_id, event=EVENT_PLAN_ENDING, template_id=TPL_PLAN_ENDING,
        obj=f"sub:{sub.id}:ending:{sub.current_period_end.date().isoformat()}:d{days_left}",
        subject=f"Your plan ends in {days_left} days | Zoiko Payroll", heading=f"Your plan ends in {days_left} days",
        bell_title=f"Your plan ends in {days_left} days",
        intro="Your subscription is set to end and will not renew. To keep using Zoiko Payroll, choose a plan before the end date.",
        rows=[("Ends", _day(sub.current_period_end))], accent="warning", cta_label="Choose a plan")


def notify_subscription_ended(db, organization_id: int, end_day: date, *, obj: str) -> int:
    return notify(
        db, organization_id, event=EVENT_SUBSCRIPTION_ENDED, template_id=TPL_SUBSCRIPTION_ENDED, obj=obj,
        subject="Your subscription has ended | Zoiko Payroll", heading="Your subscription has ended",
        bell_title="Your subscription has ended",
        intro="Your subscription has ended. Your data is kept. Choose a plan, or contact us, to restore access.",
        rows=[("Ended", _day(end_day))], accent="warning", cta_label="Choose a plan")


def notify_order_form_accepted(db, form, document=None) -> int:
    from app.modules.billing.enterprise_order_form import contract_terms

    t = contract_terms(form.negotiated_price_terms, form.term_start, form.term_end)
    rows = [("Contract", form.contract_reference), ("Plan", "Enterprise"), ("Starts", _day(form.term_start)),
            ("Ends", _day(form.term_end) if form.term_end else "Open-ended")]
    if t["amount"] is not None:
        rows += [("Price", f"{_money(t['amount'], t['currency'])} ({(t['frequency'] or 'per contract').replace('_', ' ')})"),
                 _tax_row(t["currency"])]
    return notify(
        db, form.organization_id, event=EVENT_ORDER_FORM_ACCEPTED, template_id=TPL_ORDER_FORM_ACCEPTED,
        obj=f"form:{form.id}:accepted", subject="Your order form is accepted and active | Zoiko Payroll",
        heading="Order form accepted", bell_title="Your order form is accepted and active",
        intro="Your order form was accepted and your subscription is active. The accepted order form is attached. "
              "Your invoices will follow the terms below.",
        rows=rows, accent="success", document=document)


# ── The daily job ────────────────────────────────────────────────────────────

def run_daily(db, *, today: Optional[date] = None) -> dict:
    """Date-based emails. Exact-day matches only, and 'ended' events only from the feature's first day onward. Re-running
    sends nothing new (the per-event keys make a repeat 'Duplicate skipped')."""
    from app.modules.billing.models import BillingSubscription, EnterpriseOrderForm, SubscriptionStatus
    from app.modules.billing.trial_lifecycle import TRIAL_STAGE_ACTIVE, resolve_trial_stage

    today = today or datetime.utcnow().date()
    first_day = since(db)
    sent = {"trial_ended": 0, "renewal_coming": 0, "plan_ending": 0, "subscription_ended": 0}

    def guarded(name, fn, *args, **kw):
        try:
            sent[name] += 1 if fn(*args, **kw) else 0
        except Exception:  # noqa: BLE001
            logger.exception("[lifecycle-emails] %s failed", name)
            db.rollback()

    for sub in db.query(BillingSubscription).all():
        end_day = sub.current_period_end.date() if sub.current_period_end else None
        if end_day is None:
            continue
        # Trial ended (no-card trials; a card trial converts or fails through Stripe emails).
        if sub.status == SubscriptionStatus.TRIALING.value and not sub.stripe_subscription_id:
            stage = resolve_trial_stage(sub)
            if stage and stage != TRIAL_STAGE_ACTIVE and end_day >= first_day and (today - end_day).days in (0, 1):
                guarded("trial_ended", notify_trial_ended, db, sub, end_day)
            continue
        if not sub.stripe_subscription_id or sub.status != SubscriptionStatus.ACTIVE.value:
            continue
        days_left = (end_day - today).days
        if sub.cancel_requested_at is None:
            if days_left == 30:
                guarded("renewal_coming", notify_renewal_coming, db, sub, 30)
        elif days_left == 7:
            guarded("plan_ending", notify_plan_ending, db, sub, 7)
    # Manual / contract orgs: the contract reminders (60/30/7) are the existing BIL-009 job; here only "expired".
    for form in db.query(EnterpriseOrderForm).filter(EnterpriseOrderForm.term_end.isnot(None)).all():
        if form.acceptance_status != "ACCEPTED" or (today - form.term_end).days != 1 or form.term_end < first_day:
            continue
        guarded("subscription_ended", notify_subscription_ended, db, form.organization_id, form.term_end,
                obj=f"form:{form.id}:expired:{form.term_end.isoformat()}")
    return {"today": today.isoformat(), "since": first_day.isoformat(), "sent": sent}


# ── "Send test to me" ────────────────────────────────────────────────────────

def send_test(db, key: str, to_email: str) -> bool:
    """A clearly-marked sample of one email type, sent only to the given (logged-in Super Admin) address. Uses the real
    template and the dev/sandbox mail rules; nothing is logged against an organization and no bell is created."""
    from app.services.email_service import send_billing_lifecycle_email

    if key not in SWITCHABLE:
        raise BadRequestException(f"Unknown billing email type '{key}'.")
    label = SWITCHABLE[key][0]
    return send_billing_lifecycle_email(
        email=to_email, subject=f"[TEST] {label} | Zoiko Payroll", heading=f"{label} (sample)",
        intro="This is a test of the billing email template with sample figures. It was sent only to you.",
        rows=[("Organization", "Sample Organization"), ("Plan", "Sample plan"), ("Price", "USD 100.00 per month"),
              ("Tax (not configured)", "USD 0.00"), ("Date", _day(datetime.utcnow()))],
        cta_label="Open Subscription & Billing", accent="", organization_id=None, db=db)
