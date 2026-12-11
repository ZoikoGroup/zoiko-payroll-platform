"""
modules/payroll/pack_expiry_alert.py
------------------------------------
Internal (Zoiko compliance ops, never employee- or tenant-facing) alert: a statutory pack is inside its warning window
(PACK_EXPIRY_ALERT_DAYS, default 60) and no ACTIVE successor is in place, so next year's pack must be published before the
current one ends. The condition is exactly pack_windows' own (same evaluator the Super Admin panel and the tenant
readiness warning use), so the three can never disagree.

This is ALERT ONLY. It changes nothing about payroll: the engine still blocks once a pack's window ends with no successor
(tax_resolver._find_active_tax_pack). Nothing here computes anything on an expired pack.

Delivery: a WARNING log line per country (always) and one digest email to PACK_EXPIRY_ALERT_EMAILS (comma-separated; when
empty the run is logged and visible in last_run_status, no mail is sent). It runs daily (cron 06:00 UTC, so a restart never
skips a day) and repeats every day until the successor is Active: a reminder, not a one-shot.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session

from app.config import settings

logger = logging.getLogger("zoiko_payroll.pack_expiry_alert")

# pack_windows statuses that mean "no Active successor in place yet" (BLOCKED_NOW: the window has already ended).
ALERT_STATUSES = ("BLOCKED_NOW", "CARRIED_FORWARD", "SUCCESSOR_NEEDED", "GAP", "ACTIVATE_SUCCESSOR", "CHECK_SUCCESSOR_DATES")

_scheduler: Optional[BackgroundScheduler] = None
last_run_status: dict = {"last_run_at": None, "last_success_at": None, "last_error": None, "alerts": 0, "emailed": 0}


def recipients() -> list:
    return [e.strip() for e in (getattr(settings, "PACK_EXPIRY_ALERT_EMAILS", "") or "").split(",") if e.strip()]


def due_alerts(db: Session, today: Optional[date] = None, window_days: Optional[int] = None) -> list:
    from app.modules.payroll.pack_windows import pack_windows

    days = int(window_days if window_days is not None else getattr(settings, "PACK_EXPIRY_ALERT_DAYS", 60))
    return [r for r in pack_windows(db, today or date.today(), days) if r["status"] in ALERT_STATUSES]


def run_pack_expiry_alert(db: Session, today: Optional[date] = None, window_days: Optional[int] = None) -> dict:
    alerts = due_alerts(db, today, window_days)
    for a in alerts:
        logger.warning("[pack-expiry] %s %s needed by %s: %s", a["country"], a["label"], a.get("neededBy") or "-", a["message"])
    emailed = 0
    to = recipients()
    if alerts and to:
        from app.services.email_service import send_pack_expiry_alert_email

        for address in to:
            try:
                emailed += 1 if send_pack_expiry_alert_email(address, alerts, db=db) else 0
            except Exception:  # noqa: BLE001
                logger.exception("[pack-expiry] email delivery failed")
    elif alerts:
        logger.warning("[pack-expiry] %d pack(s) need a successor but PACK_EXPIRY_ALERT_EMAILS is empty: no email sent.", len(alerts))
    return {"alerts": alerts, "emailed": emailed, "recipients": len(to)}


def _run_job() -> None:
    from app.database import SessionLocal

    db = SessionLocal()
    last_run_status["last_run_at"] = datetime.utcnow()
    try:
        result = run_pack_expiry_alert(db)
        last_run_status.update(alerts=len(result["alerts"]), emailed=result["emailed"], last_success_at=datetime.utcnow(), last_error=None)
    except Exception as exc:  # noqa: BLE001
        logger.exception("[pack-expiry] run failed")
        last_run_status["last_error"] = str(exc)
    finally:
        db.close()


def start_pack_expiry_alert_scheduler() -> Optional[BackgroundScheduler]:
    global _scheduler
    if not getattr(settings, "PACK_EXPIRY_ALERT_ENABLED", True):
        logger.info("[pack-expiry] Disabled via PACK_EXPIRY_ALERT_ENABLED=false; not starting.")
        return None
    if _scheduler is not None:
        return _scheduler
    _scheduler = BackgroundScheduler(timezone="UTC")
    _scheduler.add_job(_run_job, "cron", hour=6, minute=0, id="pack_expiry_alert", coalesce=True, max_instances=1)
    _scheduler.start()
    logger.info("[pack-expiry] Started, daily at 06:00 UTC, window=%s days.", getattr(settings, "PACK_EXPIRY_ALERT_DAYS", 60))
    return _scheduler


def stop_pack_expiry_alert_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
