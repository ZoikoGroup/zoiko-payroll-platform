"""Default payment terms (days) for Zoiko-issued invoices: editable and audited.

Due date = issue date + terms. An order form may override the terms with
negotiated_price_terms["payment_terms_days"]. Card invoices keep Stripe's due
date. The default is 30 days; a Super Admin can change it (0 to 120 days). Existing invoices
are never recalculated.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Optional

from app.core.exceptions import BadRequestException

SETTING_KEY = "billing.payment_terms"
DEFAULT_DAYS = 30
MAX_DAYS = 120
STATUS_NOTE = "set by the Super Admin"


def _valid_days(value) -> int:
    if isinstance(value, bool):
        raise BadRequestException("Payment terms must be a whole number of days.")
    try:
        days = int(value)
    except (TypeError, ValueError):
        raise BadRequestException("Payment terms must be a whole number of days.")
    if str(value).strip() != str(days) or days < 0 or days > MAX_DAYS:
        raise BadRequestException(f"Payment terms must be a whole number of days between 0 and {MAX_DAYS}.")
    return days


def get_default_days(db) -> int:
    from app.modules.super_admin.models import PlatformSetting

    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    if row is None or not row.value:
        return DEFAULT_DAYS
    try:
        return _valid_days(json.loads(row.value)["days"])
    except (ValueError, KeyError, TypeError, BadRequestException):
        return DEFAULT_DAYS


def get_settings(db) -> dict:
    return {"days": get_default_days(db), "default_days": DEFAULT_DAYS, "status_note": STATUS_NOTE}


def save_default_days(db, days, *, actor_user_id: Optional[int], reason: str) -> dict:
    from app.modules.billing.models import BillingCommercialAuditEvent
    from app.modules.super_admin.models import PlatformSetting

    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Give a reason for the change (at least 5 characters).")
    new = _valid_days(days)
    before = get_default_days(db)
    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    if row is None:
        row = PlatformSetting(key=SETTING_KEY, description="Default payment terms (days) for Zoiko invoices",
                              is_public=False)
        db.add(row)
    row.value = json.dumps({"days": new})
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="PAYMENT_TERMS_UPDATED",
        payload={"before": before, "after": new, "reason": reason, "status_note": STATUS_NOTE}))
    db.commit()
    return get_settings(db)


def due_date_for(db, issue_date: date, order_form=None) -> date:
    """issue date + the order form's own terms if it has them, else the default."""
    days = None
    terms = getattr(order_form, "negotiated_price_terms", None) or {}
    if isinstance(terms, dict) and terms.get("payment_terms_days") not in (None, ""):
        try:
            days = _valid_days(terms["payment_terms_days"])
        except BadRequestException:
            days = None
    if days is None:
        days = get_default_days(db)
    return issue_date + timedelta(days=days)
