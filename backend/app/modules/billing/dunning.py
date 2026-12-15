"""
modules/billing/dunning.py
----------------------------
Commercial Billing & Subscription Operating Standard Part 9 (blocker #17):
"An automated failed-payment rule must never terminate an already
authorized in-flight pay cycle without the defined governance path."

Builds on BillingDunningState (models.py) and its DunningStage enum —
both pre-existing in this codebase, previously unused (no code ever
created a BillingDunningState row). One row per org, advanced by
run_dunning_sweep() on a timer (billing/scheduler.py), at most one stage
per sweep, based on how long the subscription has been PAST_DUE:

    RETRY -> RESTRICT_EXPANSION -> RESTRICT_NEW_RUN -> READ_ONLY

  RETRY               fully permissive — Stripe's own smart-retry window.
  RESTRICT_EXPANSION  blocks growth actions (new legal entities, new
                       jurisdictions) but payroll keeps running normally.
  RESTRICT_NEW_RUN    also blocks creating a NEW payroll run — existing
                       runs may still be advanced/completed.
  READ_ONLY           full write lockout, same shape as trial GRACE_READONLY.

The day-thresholds below (app/config.py) are PLACEHOLDER defaults, not a
confirmed Finance decision — the prompt this was built from is explicit:
"confirm exact timing with Finance, don't invent silently." Named,
overridable settings (not a magic number buried here) is how that's
honored: approving the real cadence is a config change, not a code change.

Design rules (mirroring trial_lifecycle.py's discipline):
  - Never changes BillingSubscription.status — only billing/router.py's
    webhook handlers do that.
  - invoice.paid resets the org's BillingDunningState back to RETRY
    (there is no "no dunning" stage in the enum — RETRY is Stripe's own
    baseline retry state, functionally "nothing restricted yet") the
    instant it fires, regardless of current stage.
  - Audit-first: every stage transition records a BillingCommercialAuditEvent.
  - The safety guarantee itself is structural, not sweep-dependent: it
    comes from which routes carry entitlements.require_not_dunning_
    restricted() at all (only new-run creation and new-entity/jurisdiction
    creation; never the run-advance/complete endpoint) — see
    entitlements.has_in_flight_authorized_run(). Completing an
    already-authorized run is never blocked, at ANY dunning stage.
  - `in_flight_run_guard` is a second, belt-and-suspenders layer on top of
    that: the sweep itself refuses to advance an org's stage past
    RESTRICT_EXPANSION while has_in_flight_authorized_run() is True, and
    sets this column so a Super Admin can see an org is correctly
    protected rather than mistakenly unrestricted (blocker #17's own
    wording). This means an org with a genuinely in-flight authorized run
    never even reaches RESTRICT_NEW_RUN/READ_ONLY while that run is
    outstanding — re-checked every sweep, so the freeze lifts the moment
    the guard condition clears.
"""

import logging
from datetime import datetime, timedelta
from typing import Optional

from app.modules.billing.dunning_policy import get_policy
from app.modules.billing.entitlements import has_in_flight_authorized_run
from app.modules.billing.models import (
    BillingCommercialAuditEvent, BillingDunningNotice, BillingDunningState, BillingSubscription, DunningStage,
    SubscriptionStatus,
)

logger = logging.getLogger("zoiko_payroll.billing.dunning")

_STAGE_ORDER = [
    DunningStage.RETRY.value,
    DunningStage.RESTRICT_EXPANSION.value,
    DunningStage.RESTRICT_NEW_RUN.value,
    DunningStage.READ_ONLY.value,
]


def _now() -> datetime:
    return datetime.utcnow()


def _target_stage_for_elapsed(days_elapsed: float, policy: dict) -> str:
    """Pure function: which stage a PAST_DUE subscription should be at,
    given days past due and the (Super Admin editable) dunning policy."""
    if days_elapsed >= policy["read_only_day"]:
        return DunningStage.READ_ONLY.value
    if days_elapsed >= policy["restrict_new_runs_day"]:
        return DunningStage.RESTRICT_NEW_RUN.value
    if days_elapsed >= policy["restrict_expansion_day"]:
        return DunningStage.RESTRICT_EXPANSION.value
    return DunningStage.RETRY.value


# stage -> (policy day key, policy warning-day key, what the customer loses)
_STAGE_RULES = {
    DunningStage.RESTRICT_EXPANSION.value: (
        "restrict_expansion_day", "restrict_expansion_warning_day",
        "adding new legal entities or jurisdictions is paused"),
    DunningStage.RESTRICT_NEW_RUN.value: (
        "restrict_new_runs_day", "restrict_new_runs_warning_day",
        "creating new payroll runs is paused (runs that are already approved can still be completed)"),
    DunningStage.READ_ONLY.value: (
        "read_only_day", "read_only_warning_day",
        "your workspace becomes read-only"),
}
_TERMINAL_NOTICE = ("sent", "superseded")


def _notice(db, org_id, cycle, kind):
    return (db.query(BillingDunningNotice)
            .filter(BillingDunningNotice.organization_id == org_id,
                    BillingDunningNotice.cycle_started_at == cycle,
                    BillingDunningNotice.kind == kind).first())


def has_sent_notice(db, org_id, cycle, kind) -> Optional[BillingDunningNotice]:
    n = _notice(db, org_id, cycle, kind)
    return n if n is not None and n.status == "sent" and n.sent_at is not None else None


def _record(db, org_id, cycle, kind, status, *, recipients=0, sent_at=None) -> None:
    n = _notice(db, org_id, cycle, kind)
    if n is None:
        n = BillingDunningNotice(organization_id=org_id, cycle_started_at=cycle, kind=kind)
        db.add(n)
    n.status, n.recipients, n.sent_at = status, recipients, sent_at
    db.flush()


def _send_notice(db, org_id, cycle, kind, *, subject, heading, intro, consequence="") -> bool:
    """Send + record one notice. True only if an email really went out."""
    from app.modules.billing import notifications as billing_notifications

    day_bucket = int(_now().timestamp() // 86400)        # at most one attempt per day
    try:
        outcome = billing_notifications.notify_dunning(
            db, org_id, notice_key=f"{cycle.isoformat()}:{kind}:{day_bucket}",
            subject=subject, heading=heading, intro=intro, consequence=consequence)
    except Exception:  # noqa: BLE001
        logger.exception("[dunning] notice %s failed for org %s", kind, org_id)
        outcome = False
    if outcome is True:
        _record(db, org_id, cycle, kind, "sent", recipients=1, sent_at=_now())
        return True
    _record(db, org_id, cycle, kind, "queued" if outcome is None else "failed")
    return False


def _date_text(cycle: datetime, day: int) -> str:
    return (cycle + timedelta(days=day)).strftime("%d %b %Y")


def _audit(db, organization_id, event_type: str, payload: dict) -> None:
    db.add(
        BillingCommercialAuditEvent(
            organization_id=organization_id,
            actor_user_id=None,
            event_type=event_type,
            payload=payload,
        )
    )


def get_or_create_dunning_state(db, organization_id: int) -> BillingDunningState:
    state = db.query(BillingDunningState).filter(BillingDunningState.organization_id == organization_id).first()
    if state is None:
        state = BillingDunningState(organization_id=organization_id, stage=DunningStage.RETRY.value, entered_at=_now())
        db.add(state)
        db.flush()
    return state


def _send_due_notices(db, org_id, state, days_elapsed, policy) -> None:
    """Warnings first, then reminders. At most one *reminder* goes out when a
    warning is sent in the same sweep (the warning already carries the CTA)."""
    cycle = state.entered_at
    sent_other = False
    for stage, (day_key, warn_key, loss) in _STAGE_RULES.items():
        warn_day, day = policy[warn_key], policy[day_key]
        kind = f"warning:{stage}"
        # Not upper-bounded by the restriction day: a warning missed (sweep
        # down) is sent late, and the notice-period wait then delays the
        # restriction - an org is never restricted without one.
        stage_index = _STAGE_ORDER.index(stage)
        if (stage_index > _STAGE_ORDER.index(state.stage if state.stage in _STAGE_ORDER else _STAGE_ORDER[0])
                and days_elapsed >= warn_day and not has_sent_notice(db, org_id, cycle, kind)):
            if _send_notice(
                db, org_id, cycle, kind,
                subject="Action needed: payment overdue", heading="Your payment is overdue",
                intro=f"Payment is still outstanding for",
                consequence=f"If it is not paid by {_date_text(cycle, day)}, {loss}.",
            ):
                sent_other = True
    due = [o for o in policy["reminder_offsets_days"] if 0 <= o <= days_elapsed]
    for offset in due:
        kind = f"reminder:{offset}"
        existing = _notice(db, org_id, cycle, kind)
        if existing is not None and existing.status in _TERMINAL_NOTICE:
            continue
        if offset != due[-1] or sent_other:
            _record(db, org_id, cycle, kind, "superseded")          # missed or covered by another email
            continue
        _send_notice(db, org_id, cycle, kind, subject="Payment reminder", heading="Payment reminder",
                     intro="A payment is still outstanding for",
                     consequence=f"Please pay or update your payment method to avoid restrictions.")


def run_dunning_sweep(db) -> dict:
    """Advance every PAST_DUE subscription's dunning state by at most one
    step per run (per-org transaction, log-and-continue). Never changes
    BillingSubscription.status.

    Notice rule: a restriction is applied only if the warning email for that
    stage is on record as SENT, and was sent at least (restriction day -
    warning day) days ago. No sent notice => the org is NOT restricted and a
    DUNNING_ADVANCE_BLOCKED_NO_NOTICE audit row says why."""
    now = _now()
    policy = get_policy(db)
    scanned = []
    advanced = []

    subs = db.query(BillingSubscription).filter(BillingSubscription.status == SubscriptionStatus.PAST_DUE.value).all()

    for sub in subs:
        scanned.append(sub.organization_id)
        try:
            state = get_or_create_dunning_state(db, sub.organization_id)
            in_flight = has_in_flight_authorized_run(db, sub.organization_id)
            state.in_flight_run_guard = in_flight

            days_elapsed = (now - state.entered_at).total_seconds() / 86400
            _send_due_notices(db, sub.organization_id, state, days_elapsed, policy)

            target_stage = _target_stage_for_elapsed(days_elapsed, policy)
            current_index = _STAGE_ORDER.index(state.stage) if state.stage in _STAGE_ORDER else 0
            target_index = _STAGE_ORDER.index(target_stage)

            next_stage_index = current_index + 1
            would_pass_restrict_expansion = next_stage_index >= _STAGE_ORDER.index(DunningStage.RESTRICT_NEW_RUN.value)

            if target_index > current_index and in_flight and would_pass_restrict_expansion:
                _audit(
                    db, sub.organization_id, "DUNNING_STAGE_ADVANCE_PAUSED_IN_FLIGHT_RUN",
                    {"subscription_id": sub.id, "stage": state.stage, "days_past_due": round(days_elapsed, 2)},
                )
                db.add(state)
                db.commit()
            elif target_index > current_index:
                next_stage = _STAGE_ORDER[current_index + 1]
                day_key, warn_key, loss = _STAGE_RULES[next_stage]
                warning = has_sent_notice(db, sub.organization_id, state.entered_at, f"warning:{next_stage}")
                notice_days = policy[day_key] - policy[warn_key]
                if warning is None or (now - warning.sent_at) < timedelta(days=notice_days):
                    _audit(
                        db, sub.organization_id, "DUNNING_ADVANCE_BLOCKED_NO_NOTICE",
                        {"subscription_id": sub.id, "stage": state.stage, "would_advance_to": next_stage,
                         "required_notice_days": notice_days,
                         "warning_sent_at": warning.sent_at.isoformat() if warning else None},
                    )
                    db.add(state)
                    db.commit()
                    continue
                previous_stage = state.stage
                state.stage = next_stage
                db.add(state)
                _audit(
                    db, sub.organization_id, "DUNNING_STAGE_ADVANCED",
                    {"subscription_id": sub.id, "from_stage": previous_stage, "to_stage": next_stage,
                     "days_past_due": round(days_elapsed, 2), "warning_sent_at": warning.sent_at.isoformat()},
                )
                db.commit()
                advanced.append({"organization_id": sub.organization_id, "stage": next_stage})
                # Courtesy confirmation that the restriction is now active.
                _send_notice(db, sub.organization_id, state.entered_at, f"restricted:{next_stage}",
                             subject="Restriction applied", heading="A restriction has been applied",
                             intro="A payment is still outstanding for",
                             consequence=f"As of today, {loss}.")
                db.commit()
            else:
                db.add(state)
                db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("[dunning-sweep] Failed for organization_id=%s", sub.organization_id)
            db.rollback()

    return {"scanned": scanned, "advanced": advanced}


def reset_dunning(db, organization_id: int, event_type: str = "DUNNING_RESET") -> None:
    """Called from the invoice.paid webhook handler — recovery must reset
    dunning state back to RETRY immediately, regardless of current stage."""
    state = db.query(BillingDunningState).filter(BillingDunningState.organization_id == organization_id).first()
    if state is None:
        return
    if state.stage != DunningStage.RETRY.value:
        _audit(db, organization_id, event_type, {"previous_stage": state.stage})
    state.stage = DunningStage.RETRY.value
    state.entered_at = _now()
    state.in_flight_run_guard = False
    db.add(state)
