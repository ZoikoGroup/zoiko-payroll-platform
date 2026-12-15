"""In-app notifications (the bell). Org admins get one when a billing document is issued to their organization."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.billing.models import InAppNotification

logger = logging.getLogger("zoiko_payroll.billing.inapp")


def notify_org_admins(db: Session, organization_id: int, *, kind: str, title: str, body: str = "",
                      link: str = "", dedupe_key: str) -> int:
    """One row per active Org Admin (idempotent on dedupe_key). Never raises: a failed bell must not fail billing.
    Does not commit; the caller's transaction owns it. Returns how many were created."""
    from app.modules.auth.models import User, UserRole

    try:
        admins = (db.query(User.id).filter(User.organization_id == organization_id, User.role == UserRole.ORG_ADMIN,
                                           User.is_active.is_(True)).all())
        created = 0
        for (uid,) in admins:
            if db.query(InAppNotification.id).filter(InAppNotification.user_id == uid,
                                                     InAppNotification.dedupe_key == dedupe_key).first():
                continue
            db.add(InAppNotification(organization_id=organization_id, user_id=uid, kind=kind, title=title[:200],
                                     body=body or None, link=link or None, dedupe_key=dedupe_key[:120]))
            created += 1
        if created:
            db.flush()
        return created
    except Exception:  # noqa: BLE001
        logger.exception("[inapp] could not create notification for organization %s", organization_id)
        return 0


def notify_invoice_issued(db: Session, invoice) -> int:
    label = invoice.number or f"#{invoice.id}"
    due = f" Due {invoice.due_date.strftime('%d %b %Y')}." if invoice.due_date else ""
    return notify_org_admins(
        db, invoice.organization_id, kind="invoice_issued", title=f"New invoice {label}",
        body=f"{invoice.currency} {invoice.total} - see Subscription > Invoices.{due}",
        link="/organization-admin/subscription", dedupe_key=f"invoice:{invoice.id}")


def list_for_user(db: Session, user_id: int, limit: int = 30) -> dict:
    rows = (db.query(InAppNotification).filter(InAppNotification.user_id == user_id)
            .order_by(InAppNotification.created_at.desc(), InAppNotification.id.desc()).limit(limit).all())
    unread = db.query(InAppNotification.id).filter(InAppNotification.user_id == user_id,
                                                   InAppNotification.read_at.is_(None)).count()
    return {"unread": unread, "notifications": [
        {"id": r.id, "kind": r.kind, "title": r.title, "body": r.body, "link": r.link,
         "createdAt": r.created_at.isoformat() + "Z", "read": r.read_at is not None} for r in rows]}


def mark_read(db: Session, user_id: int, notification_id: Optional[int] = None) -> int:
    q = db.query(InAppNotification).filter(InAppNotification.user_id == user_id, InAppNotification.read_at.is_(None))
    if notification_id is not None:
        q = q.filter(InAppNotification.id == notification_id)
    n = 0
    for row in q.all():
        row.read_at = datetime.utcnow()
        n += 1
    db.commit()
    return n
