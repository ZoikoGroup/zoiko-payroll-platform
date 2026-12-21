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

from app.modules.billing import dunning_notice_copy as copy
from app.modules.billing.dunning_policy import get_policy, parse_enabled_at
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


# stage -> (policy day key, policy warning-day key, key of what the customer loses in the CONFIRMED wording)
_STAGE_RULES = {
    DunningStage.RESTRICT_EXPANSION.value: (
        "restrict_expansion_day", "restrict_expansion_warning_day",
        "RESTRICT_EXPANSION"),
    DunningStage.RESTRICT_NEW_RUN.value: (
        "restrict_new_runs_day", "restrict_new_runs_warning_day",
        "RESTRICT_NEW_RUN"),
    DunningStage.READ_ONLY.value: (
        "read_only_day", "read_only_warning_day",
        "READ_ONLY"),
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


_UNPAID_INVOICE_STATUSES = ("OPEN", "PAST_DUE", "OVERDUE", "FAILED")


def _due_clock_start(db, org_id) -> Optional[datetime]:
    """Once invoices carry a due date, the dunning clock is the earliest due date of the org's unpaid invoices (not the
    first failed payment). None when no unpaid invoice has a due date (old invoices): the caller falls back to the cycle."""
    from sqlalchemy import func
    from app.modules.billing.models import BillingInvoice

    due = (db.query(func.min(BillingInvoice.due_date))
           .filter(BillingInvoice.organization_id == org_id, BillingInvoice.status.in_(_UNPAID_INVOICE_STATUSES),
                   BillingInvoice.due_date.isnot(None)).scalar())
    return datetime.combine(due, datetime.min.time()) if due else None


def _send_pre_due_reminders(db, policy, enabled_at) -> int:
    """The negative reminder days (e.g. -3): an email BEFORE an unpaid invoice is due. Needs invoice due dates. One notice
    per invoice and offset (ledger row keyed by the due date). A reminder whose moment had already passed when notices were
    switched on is not sent late (no catch-up emails)."""
    from app.modules.billing.models import BillingInvoice

    offsets = sorted(o for o in policy["reminder_offsets_days"] if o < 0)
    if not offsets:
        return 0
    today = _now().date()
    sent = 0
    invoices = (db.query(BillingInvoice)
                .filter(BillingInvoice.status == "OPEN", BillingInvoice.due_date.isnot(None),
                        BillingInvoice.due_date >= today).all())
    for inv in invoices:
        days_left = (inv.due_date - today).days
        cycle = datetime.combine(inv.due_date, datetime.min.time())
        due_offsets = [o for o in offsets if days_left <= -o]
        for offset in due_offsets:
            kind = f"reminder:{offset}"
            existing = _notice(db, inv.organization_id, cycle, kind)
            if existing is not None and existing.status in _TERMINAL_NOTICE:
                continue
            moment = cycle - timedelta(days=-offset)
            if offset != due_offsets[-1] or (enabled_at is not None and moment < enabled_at):
                _record(db, inv.organization_id, cycle, kind, "superseded")     # missed, or before notices were switched on
                continue
            w = copy.live(db)["PRE_DUE_REMINDER"]
            if _send_notice(db, inv.organization_id, cycle, kind, subject=w["subject"],
                            heading=w["heading"], intro=w["intro"],
                            consequence=w["consequence"].format(
                                number=inv.number or f"#{inv.id}", date=inv.due_date.strftime("%d %b %Y"))):
                sent += 1
    db.commit()
    return sent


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


def _send_due_notices(db, org_id, state, days_elapsed, policy, *, legacy_cycle=False) -> None:
    """Warnings first, then reminders. At most one *reminder* goes out when a
    warning is sent in the same sweep (the warning already carries the CTA)."""
    cycle = state.entered_at
    sent_other = False
    wording = copy.live(db)
    for stage, (day_key, warn_key, loss_key) in _STAGE_RULES.items():
        loss = wording["LOSS_BY_STAGE"][loss_key]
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
                subject=wording["WARNING"]["subject"], heading=wording["WARNING"]["heading"],
                intro=wording["WARNING"]["intro"],
                consequence=wording["WARNING"]["consequence"].format(date=_date_text(cycle, day), loss=loss),
            ):
                sent_other = True
    # A cycle that was already running when notices were switched ON gets no
    # catch-up reminder for days that were "missed" while notices were off.
    due = [o for o in policy["reminder_offsets_days"] if (1 if legacy_cycle else 0) <= o <= days_elapsed]
    for offset in due:
        kind = f"reminder:{offset}"
        existing = _notice(db, org_id, cycle, kind)
        if existing is not None and existing.status in _TERMINAL_NOTICE:
            continue
        if offset != due[-1] or sent_other:
            _record(db, org_id, cycle, kind, "superseded")          # missed or covered by another email
            continue
        _send_notice(db, org_id, cycle, kind, subject=wording["REMINDER"]["subject"], heading=wording["REMINDER"]["heading"],
                     intro=wording["REMINDER"]["intro"], consequence=wording["REMINDER"]["consequence"])


def _audit_paused_once_a_day(db, org_ids) -> None:
    since = _now() - timedelta(days=1)
    recent = (db.query(BillingCommercialAuditEvent.id)
              .filter(BillingCommercialAuditEvent.event_type == "DUNNING_PAUSED_NOTICES_DISABLED",
                      BillingCommercialAuditEvent.created_at >= since).first())
    if recent is None:
        _audit(db, None, "DUNNING_PAUSED_NOTICES_DISABLED",
               {"organization_ids": org_ids, "note": "Send dunning notices is OFF; no emails sent, no stage moved."})
        db.commit()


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

    if not policy.get("notices_enabled"):
        # Master switch OFF: no emails, and no stage moves forward (a
        # restriction without a notice is never allowed). Existing stages are
        # left exactly as they are - nothing is lifted or tightened.
        if subs:
            logger.warning("DUNNING_PAUSED_NOTICES_DISABLED: %d past-due subscription(s) left untouched "
                           "(Send dunning notices is OFF)", len(subs))
            _audit_paused_once_a_day(db, [s_.organization_id for s_ in subs])
        return {"scanned": [s_.organization_id for s_ in subs], "advanced": [], "paused": True}

    enabled_at = parse_enabled_at(policy.get("notices_enabled_at"))
    try:
        pre_due_sent = _send_pre_due_reminders(db, policy, enabled_at)
    except Exception:  # noqa: BLE001
        logger.exception("[dunning-sweep] pre-due reminders failed")
        db.rollback()
        pre_due_sent = 0

    for sub in subs:
        scanned.append(sub.organization_id)
        try:
            state = get_or_create_dunning_state(db, sub.organization_id)
            in_flight = has_in_flight_authorized_run(db, sub.organization_id)
            state.in_flight_run_guard = in_flight

            # A cycle that started before notices were switched ON restarts its
            # clock at the switch-ON moment (stage kept, never lifted).
            legacy_cycle = enabled_at is not None and state.entered_at < enabled_at
            base_start = _due_clock_start(db, sub.organization_id) or state.entered_at   # invoice due date, else first failure
            clock_start = max(base_start, enabled_at) if legacy_cycle else base_start
            days_elapsed = (now - clock_start).total_seconds() / 86400
            _send_due_notices(db, sub.organization_id, state, days_elapsed, policy, legacy_cycle=legacy_cycle)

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
                day_key, warn_key, loss_key = _STAGE_RULES[next_stage]
                restricted_wording = copy.live(db)
                loss = restricted_wording["LOSS_BY_STAGE"][loss_key]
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
                             subject=restricted_wording["RESTRICTED"]["subject"], heading=restricted_wording["RESTRICTED"]["heading"],
                             intro=restricted_wording["RESTRICTED"]["intro"],
                             consequence=restricted_wording["RESTRICTED"]["consequence"].format(loss=loss))
                db.commit()
            else:
                db.add(state)
                db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("[dunning-sweep] Failed for organization_id=%s", sub.organization_id)
            db.rollback()

    return {"scanned": scanned, "advanced": advanced, "pre_due_reminders": pre_due_sent}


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


def overdue_org_count(db) -> int:
    """G3: how many organizations are overdue right now (an unpaid invoice past its due date, or a past-due subscription),
    i.e. who could receive a dunning notice if notices were switched on."""
    from datetime import date
    from app.modules.billing.models import BillingInvoice, BillingSubscription, SubscriptionStatus
    ids = {r[0] for r in db.query(BillingInvoice.organization_id).filter(
        BillingInvoice.status.in_(_UNPAID_INVOICE_STATUSES), BillingInvoice.due_date.isnot(None),
        BillingInvoice.due_date < date.today()).all()}
    ids |= {r[0] for r in db.query(BillingSubscription.organization_id).filter(
        BillingSubscription.status == SubscriptionStatus.PAST_DUE.value).all()}
    return len(ids)
