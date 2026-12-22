"""Org Admin plan changes: the rules in one place (2026-12-21, "no plan upgrade without payment").

A plan change is never an assignment. The server only ever does one of these, and the plan an organization is ON changes
only when Stripe says the money arrived:

  * first paid plan of a trial / no-card org  -> Stripe Checkout (card required); entitlements stay on the trial until the first payment
  * upgrade of a paying card org              -> Stripe subscription update, invoiced now (``pending_if_incomplete``): Stripe itself
                                                  keeps the OLD price until the payment succeeds; we apply the new plan only after
  * downgrade (or same-price move)            -> a Stripe subscription schedule at the end of the current period; no entitlement change now
  * no card on file                           -> a Stripe billing-portal link to add one; nothing changes
  * contract (order form) organization        -> refused: the plan is set by the contract
  * overdue subscription                      -> refused until the open invoice is paid

Everything here is pure (no Stripe calls) so it can be tested without Stripe.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from app.core.exceptions import ZoikoException
from app.modules.billing.models import BillingCommercialAuditEvent, BillingPlanVersion, BillingSubscription

CONTRACT_MESSAGE = "Your plan is set by your contract - contact us."

# Audit event types written by the plan-change flow (all in billing_commercial_audit_events).
EV_REFUSED = "PLAN_CHANGE_REFUSED"
EV_PENDING = "UPGRADE_PENDING_PAYMENT"
EV_APPLIED = "SELF_SERVICE_PLAN_CHANGED"       # existing name: an in-place change that is already paid
EV_UPGRADED = "PLAN_UPGRADED"                   # the payment arrived (webhook) and the new plan is now effective
EV_DOWNGRADE_SCHEDULED = "DOWNGRADE_SCHEDULED"
EV_SCHEDULE_CANCELLED = "SCHEDULED_CHANGE_CANCELLED"


class PlanChangeRefused(ZoikoException):
    """409 with a stable error_code the frontend can switch on."""

    def __init__(self, error_code: str, message: str):
        super().__init__(status_code=409, error_code=error_code, message=message)


def direction(new_cents: Optional[int], old_cents: Optional[int]) -> str:
    """'upgrade' only when the new plan is strictly dearer (or either price is unknown: the safe side is to charge);
    everything else waits for the period end, so an org can never receive more for the same or less money."""
    if new_cents is None or old_cents is None or new_cents > old_cents:
        return "upgrade"
    return "downgrade"


def is_contract_org(order_form, sub: Optional[BillingSubscription]) -> bool:
    from app.modules.billing.models import BillingAuthority
    return order_form is not None or (
        sub is not None and sub.billing_authority == BillingAuthority.ENTERPRISE_ORDER_FORM.value)


def refuse_contract_org(db, organization_id: int, sub: Optional[BillingSubscription], actor_user_id: Optional[int] = None) -> None:
    from app.modules.billing.models import EnterpriseOrderForm
    order_form = db.query(EnterpriseOrderForm).filter(EnterpriseOrderForm.organization_id == organization_id).first()
    if is_contract_org(order_form, sub):
        record(db, organization_id, actor_user_id, EV_REFUSED, {"reason": "PLAN_SET_BY_CONTRACT"})
        db.commit()
        raise PlanChangeRefused("PLAN_SET_BY_CONTRACT", CONTRACT_MESSAGE)


def record(db, organization_id: int, actor_user_id: Optional[int], event_type: str, payload: dict,
           stripe_event_id: Optional[str] = None) -> None:
    db.add(BillingCommercialAuditEvent(organization_id=organization_id, actor_user_id=actor_user_id,
                                       event_type=event_type, payload=payload, stripe_event_id=stripe_event_id))


def _plan_ref(db, version_id: Optional[int]) -> Optional[dict]:
    if not version_id:
        return None
    from app.modules.billing import plan_resolver
    return plan_resolver.plan_ref(db, version_id)


def scheduled_change(db, sub: Optional[BillingSubscription]) -> Optional[dict]:
    """A downgrade waiting for the end of the period (ACTIVE subscriptions only; a trial's scheduled plan is the plan it chose)."""
    if sub is None or sub.status != "ACTIVE" or not sub.scheduled_plan_version_id:
        return None
    ref = _plan_ref(db, sub.scheduled_plan_version_id)
    if ref is None:
        return None
    return {"plan_code": ref.get("code"), "plan_name": ref.get("name"),
            "effective_on": sub.current_period_end.isoformat() if sub.current_period_end else None}


def pending_upgrade(db, organization_id: int, sub: Optional[BillingSubscription]) -> Optional[dict]:
    """An upgrade that was requested but not paid yet: the newest UPGRADE_PENDING_PAYMENT event that no later event settled
    and whose target is not already the effective plan."""
    if sub is None:
        return None
    events = (db.query(BillingCommercialAuditEvent)
              .filter(BillingCommercialAuditEvent.organization_id == organization_id,
                      BillingCommercialAuditEvent.event_type.in_([EV_PENDING, EV_APPLIED, EV_UPGRADED, EV_SCHEDULE_CANCELLED]))
              .order_by(BillingCommercialAuditEvent.id.desc()).limit(5).all())
    if not events or events[0].event_type != EV_PENDING:
        return None
    payload = events[0].payload or {}
    target = payload.get("to_plan_version_id")
    if not target or target == sub.plan_version_id:
        return None
    ref = _plan_ref(db, target)
    return {"plan_code": (ref or {}).get("code"), "plan_name": (ref or {}).get("name"),
            "payment_url": payload.get("payment_url"), "requested_at": events[0].created_at.isoformat()}


def capability(db, organization_id: int, sub: Optional[BillingSubscription], order_form=None) -> dict:
    """What the Subscription page may offer. Enforced again by the server on every call; this only drives the UI."""
    if is_contract_org(order_form, sub):
        return {"allowed": False, "code": "PLAN_SET_BY_CONTRACT", "reason": CONTRACT_MESSAGE,
                "scheduled_change": None, "pending_upgrade": None}
    reason = code = None
    if sub is not None and sub.status == "PAST_DUE":
        code, reason = "PAYMENT_OVERDUE", "Pay your overdue invoice before changing plan."
    return {"allowed": reason is None, "code": code, "reason": reason,
            "scheduled_change": scheduled_change(db, sub), "pending_upgrade": pending_upgrade(db, organization_id, sub)}


def utcnow() -> datetime:
    return datetime.utcnow()
