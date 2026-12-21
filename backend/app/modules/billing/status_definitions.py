"""
modules/billing/status_definitions.py
---------------------------------------
B1: ONE definition of "what kind of customer is this" for Super Admin > Zoiko Commercial.
Subscriptions & Billing, Revenue & Collections and both CSV exports call this module, so the same
organization can never be "paying" on one page and "free" on the other.

Segments (an organization is in exactly one):

  contract         An accepted Enterprise order form (billed by contract, not by card / plan price).
  paying           Active subscription whose monthly price is above 0 (it contributes MRR).
  free_plan        Active subscription on a $0 plan (e.g. Core). Not paying, not a trial.
  in_trial         Free trial still running.
  trial_ended      Trial over: grace (read-only) or closed.
  no_subscription  Never subscribed (often created before billing existed).
  other            Payment pending, past due, suspended, cancelled - shown by their own status.

`renewal_overdue` is a flag on top of the segment, not a segment: an active, self-billed subscription
whose period ended without a renewal being recorded.
"""

from datetime import datetime
from decimal import Decimal
from typing import Optional

SEGMENT_CONTRACT = "contract"
SEGMENT_PAYING = "paying"
SEGMENT_FREE_PLAN = "free_plan"
SEGMENT_IN_TRIAL = "in_trial"
SEGMENT_TRIAL_ENDED = "trial_ended"
SEGMENT_NO_SUBSCRIPTION = "no_subscription"
SEGMENT_OTHER = "other"

ALL_SEGMENTS = (SEGMENT_PAYING, SEGMENT_FREE_PLAN, SEGMENT_IN_TRIAL, SEGMENT_TRIAL_ENDED,
                SEGMENT_CONTRACT, SEGMENT_NO_SUBSCRIPTION, SEGMENT_OTHER)

SEGMENT_LABEL = {
    SEGMENT_CONTRACT: "Contract (order form)",
    SEGMENT_PAYING: "Paying",
    SEGMENT_FREE_PLAN: "Free plan",
    SEGMENT_IN_TRIAL: "In trial",
    SEGMENT_TRIAL_ENDED: "Trial ended",
    SEGMENT_NO_SUBSCRIPTION: "No subscription",
    SEGMENT_OTHER: "Other",
}


def resolved_status(sub_status: Optional[str], trial_stage: Optional[str]) -> str:
    """The status the UI shows. A trial stays TRIALING in the database after it ends; fold the stage in so a
    finished trial never reads as running."""
    if sub_status is None:
        return "NONE"
    if sub_status == "TRIALING":
        if trial_stage == "CLOSED":
            return "TRIAL_CLOSED"
        if trial_stage == "GRACE_READONLY":
            return "GRACE"
    return sub_status


def segment_for(status: str, *, is_contract: bool = False, monthly_price=None) -> str:
    """`status` is the resolved status (ACTIVE / TRIALING / GRACE / TRIAL_CLOSED / NONE / ...);
    `monthly_price` the plan's monthly price (None or 0 = a free plan)."""
    if is_contract and status in ("ACTIVE", "NONE", "PAST_DUE"):
        return SEGMENT_CONTRACT
    if status == "ACTIVE":
        return SEGMENT_PAYING if Decimal(str(monthly_price or 0)) > 0 else SEGMENT_FREE_PLAN
    if status == "TRIALING":
        return SEGMENT_IN_TRIAL
    if status in ("GRACE", "TRIAL_CLOSED", "EXPIRED"):
        return SEGMENT_TRIAL_ENDED
    if status == "NONE":
        return SEGMENT_NO_SUBSCRIPTION
    return SEGMENT_OTHER


def renewal_overdue(status: str, *, period_end: Optional[datetime], cancel_requested: bool, is_contract: bool,
                    now: Optional[datetime] = None) -> bool:
    now = now or datetime.utcnow()
    return bool(status == "ACTIVE" and period_end is not None and period_end < now
                and not cancel_requested and not is_contract)


def plan_wording(*, segment: str, effective_name: Optional[str], chosen_name: Optional[str]) -> str:
    """B6 wording, identical on both pages: "Trial (Core) · chose Professional" / "plan not chosen"."""
    if segment in (SEGMENT_IN_TRIAL, SEGMENT_TRIAL_ENDED):
        base = f"Trial ({effective_name})" if effective_name else "Trial"
        return f"{base} · chose {chosen_name}" if chosen_name else f"{base} · plan not chosen"
    return effective_name or "—"


def pick_billing_currency(*candidates) -> Optional[str]:
    """B5: ONE rule for "what currency is this organization billed in", used by Subscriptions & Billing and Revenue &
    Collections. In order: the currency of the price it pays / will pay, the currency of the plan it chose, the currency
    of its latest invoice. Never the payroll currency. None when nothing says (shown as "no billing currency")."""
    for c in candidates:
        c = (str(c).strip().upper() if c else "")
        if c:
            return c
    return None
