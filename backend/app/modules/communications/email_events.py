"""Billing-email delivery feedback: signed provider events, forward-only status, address suppression.

The transport is plain SMTP, so the provider's delivery/bounce events arrive on a webhook. This module is
provider-neutral: it verifies an HMAC-SHA256 signature of the raw body (EMAIL_WEBHOOK_SECRET) and reads a normalised
event: {"event_id", "message_id", "event", "reason", "recipient"}, where event is one of
delivered | soft_bounce | hard_bounce | complaint | failed. (A provider whose native format differs needs a relay or
adapter that produces this shape; see docs/billing/EMAIL_WEBHOOK_SETUP.md.)
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.communications.models import CommunicationEvent, EmailSuppression, EmailWebhookEvent

logger = logging.getLogger("zoiko_payroll.communications")

# Provider event -> stored communication_events.delivery_status.
EVENT_TO_STATUS = {
    "delivered": "delivered",
    "soft_bounce": "bounced_soft",
    "hard_bounce": "bounced_hard",
    "complaint": "complaint",
}
# Statuses only move forward. Bounced/complaint outrank delivered, so a later "delivered" never undoes a bounce.
_RANK = {None: 0, "delivered": 1, "bounced_soft": 2, "bounced_hard": 3, "complaint": 4}
SUPPRESSING = ("bounced_hard", "complaint")
BAD_STATUSES = ("bounced_soft", "bounced_hard", "complaint")
OUTCOME_SUPPRESSED_ADDRESS = "suppressed_address"


def _norm_email(email: Optional[str]) -> str:
    return (email or "").strip().lower()


def _norm_message_id(value: Optional[str]) -> str:
    return (value or "").strip().strip("<>").strip()


def verify_signature(raw_body: bytes, header_value: Optional[str], secret: Optional[str]) -> bool:
    """`sha256=<hex>` (or bare hex) of HMAC-SHA256(secret, raw body). No secret configured -> always False."""
    if not secret or not header_value:
        return False
    given = header_value.strip()
    if given.lower().startswith("sha256="):
        given = given[7:]
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, given.lower())


def parse_events(raw_body: bytes) -> list[dict]:
    data = json.loads(raw_body.decode("utf-8"))
    items = data.get("events") if isinstance(data, dict) and "events" in data else data
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        raise ValueError("expected an event or a list of events")
    return [i for i in items if isinstance(i, dict)]


# ── Suppression list ─────────────────────────────────────────────────────────

def active_suppression(db: Session, email: str) -> Optional[EmailSuppression]:
    return (db.query(EmailSuppression)
            .filter(EmailSuppression.email == _norm_email(email), EmailSuppression.cleared_at.is_(None)).first())


def suppress_address(db: Session, email: str, reason: str, *, detail: Optional[str], organization_id: Optional[int],
                     source_event_id: Optional[str]) -> EmailSuppression:
    email = _norm_email(email)
    row = db.query(EmailSuppression).filter(EmailSuppression.email == email).first()
    if row is None:
        row = EmailSuppression(email=email, reason=reason, created_at=datetime.utcnow())
        db.add(row)
    row.reason, row.detail = reason, (detail or "")[:300] or None
    row.organization_id = organization_id if organization_id is not None else row.organization_id
    row.source_event_id = source_event_id
    row.created_at = datetime.utcnow()
    row.cleared_at = row.cleared_by_user_id = row.clear_reason = None        # a new bounce re-activates a cleared entry
    return row


def clear_suppression(db: Session, suppression_id: int, *, actor_user_id: int, reason: str) -> EmailSuppression:
    from app.core.exceptions import BadRequestException, NotFoundException
    from app.modules.billing.models import BillingCommercialAuditEvent

    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Give a reason for clearing the suppression (at least 5 characters).")
    row = db.query(EmailSuppression).filter(EmailSuppression.id == suppression_id).first()
    if row is None:
        raise NotFoundException("Email suppression", suppression_id)
    if row.cleared_at is not None:
        raise BadRequestException("This address is not suppressed.")
    row.cleared_at, row.cleared_by_user_id, row.clear_reason = datetime.utcnow(), actor_user_id, reason[:300]
    db.add(BillingCommercialAuditEvent(
        organization_id=row.organization_id, actor_user_id=actor_user_id, event_type="EMAIL_SUPPRESSION_CLEARED",
        payload={"email": row.email, "was": row.reason, "reason": reason}))
    db.commit()
    return row


# ── Applying one provider event ──────────────────────────────────────────────

def _find_row(db: Session, message_id: str) -> Optional[CommunicationEvent]:
    return (db.query(CommunicationEvent).filter(CommunicationEvent.provider_message_id == message_id)
            .order_by(CommunicationEvent.id.desc()).first())


def process_event(db: Session, ev: dict) -> str:
    """Claim-then-process (same pattern as the Stripe webhook ledger): the unique event_id insert is the claim, so a
    redelivered event does nothing. Returns duplicate | unknown_message | ignored | applied | unchanged."""
    event_id = str(ev.get("event_id") or "").strip()
    kind = str(ev.get("event") or "").strip().lower()
    message_id = _norm_message_id(ev.get("message_id"))
    if not event_id or not kind:
        return "ignored"
    ledger = EmailWebhookEvent(event_id=event_id[:200], message_id=message_id[:255] or None, event_type=kind[:30],
                               result="claimed", received_at=datetime.utcnow())
    db.add(ledger)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return "duplicate"

    def finish(result: str) -> str:
        ledger.result = result
        db.commit()
        return result

    if kind == "failed":
        status = None          # a provider-side drop: recorded below as a failure reason, not a delivery status
    elif kind in EVENT_TO_STATUS:
        status = EVENT_TO_STATUS[kind]
    else:
        return finish("ignored")
    row = _find_row(db, message_id) if message_id else None
    if row is None:
        return finish("unknown_message")        # not ours (or sent before tracking): recorded, never an error
    reason = (str(ev.get("reason") or "")[:300]) or None
    now = datetime.utcnow()
    if status is None:                           # "failed": the provider dropped it after accepting it
        if row.outcome in ("sent", "pending"):
            row.outcome, row.provider_response = "failed", reason or "Dropped by the email provider"
            return finish("applied")
        return finish("unchanged")
    if _RANK[status] <= _RANK.get(row.delivery_status, 0):
        return finish("unchanged")               # never move backwards (Delivered after Bounced stays Bounced)
    row.delivery_status, row.delivery_status_at, row.delivery_reason = status, now, reason
    if status in SUPPRESSING:
        suppress_address(db, row.recipient_email, "hard_bounce" if status == "bounced_hard" else "complaint",
                         detail=reason, organization_id=row.organization_id, source_event_id=event_id)
    return finish("applied")


# ── Reading it back ──────────────────────────────────────────────────────────

def bounced_count(db: Session, days: int = 30, organization_id: Optional[int] = None) -> int:
    from app.modules.billing.notifications import BILLING_LOG_EVENTS

    q = (db.query(CommunicationEvent)
         .filter(CommunicationEvent.event_type.in_(list(BILLING_LOG_EVENTS)),
                 CommunicationEvent.delivery_status.in_(BAD_STATUSES),
                 CommunicationEvent.delivery_status_at >= datetime.utcnow() - timedelta(days=days)))
    if organization_id is not None:
        q = q.filter(CommunicationEvent.organization_id == organization_id)
    return q.count()


def undelivered_notice_in_window(db: Session, organization_id: int, around: datetime, *, hours: int = 24) -> bool:
    """True when the dunning notice(s) the org was sent around `around` all bounced or were suppressed: no recipient
    could have read it, so it must not count as notice given."""
    from app.modules.billing.notifications import EVENT_DUNNING_NOTICE

    rows = (db.query(CommunicationEvent)
            .filter(CommunicationEvent.event_type == EVENT_DUNNING_NOTICE,
                    CommunicationEvent.organization_id == organization_id,
                    CommunicationEvent.created_at >= around - timedelta(hours=hours),
                    CommunicationEvent.created_at <= around + timedelta(hours=hours)).all())
    if not rows:
        return False
    return all(r.delivery_status in BAD_STATUSES or r.outcome == OUTCOME_SUPPRESSED_ADDRESS for r in rows)
