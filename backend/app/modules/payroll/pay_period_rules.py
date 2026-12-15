"""Pay period dates: which day it is for an organization, and which runs are off-cycle. Used by service.py's period checks."""
from __future__ import annotations

import calendar
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

# PayrollRun.mx_run_type / nz_payment_kind values of an ordinary pay-period run; anything else is an off-cycle run.
_REGULAR_KINDS = {None, "", "ORDINARY", "REGULAR", "SALARY"}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def organization_timezone(db: Session, organization_id: int) -> ZoneInfo:
    """The organization's own timezone; UTC when it has none or an unknown name."""
    from app.modules.organizations.models import Organization

    row = db.query(Organization.timezone).filter(Organization.id == organization_id).first()
    try:
        return ZoneInfo((row[0] if row else None) or "UTC")
    except (KeyError, ValueError, OSError):
        return ZoneInfo("UTC")


def organization_today(db: Session, organization_id: int) -> date:
    return _utc_now().astimezone(organization_timezone(db, organization_id)).date()


def is_off_cycle_run(run) -> bool:
    return (getattr(run, "mx_run_type", None) not in _REGULAR_KINDS
            or getattr(run, "nz_payment_kind", None) not in _REGULAR_KINDS)
