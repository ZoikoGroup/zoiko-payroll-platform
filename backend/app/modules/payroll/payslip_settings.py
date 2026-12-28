"""
modules/payroll/payslip_settings.py
-----------------------------------
Payslips phase 8: per-organisation payslip settings, the payslip audit log
and the read-only security & access overview.

Settings (payslip_settings, one row per organisation; defaults = today's
behaviour, so an organisation that never opens the screen sees no change):
  * link_expiry_days        — employee payslip link lifetime (1..90, 30)
  * email_include_link      — put the personal link in payslip emails (on)
  * acknowledgement_enabled — employees may acknowledge receipt (on)
  * requests_enabled        — employees may raise requests (on)
  * max_open_requests       — open requests per employee (1..50, 10)
Automatic email on publish stays the existing "Notify on payslip ready"
(Policy › Email settings) and is shown, not duplicated.

Audit (payslip_audit_events): administrator actions on payslips — view,
download, ZIP, email (single / bulk / retry), cancel / supersede, link sent /
revoked, request answered, settings changed. The Audit Logs list merges it
with the run approval history (payroll_run_status_events) and employee link
activity (payslip_access_events), so nothing is recorded twice. Recording is
best-effort: an audit write never blocks the action it records.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Iterable, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.core.search import search_filter
from app.modules.payroll.models import (
    PayrollRunStatusEvent, PayslipAccessEvent, PayslipAuditEvent, PayslipItem, PayslipSetting,
)

logger = logging.getLogger("zoiko")

DEFAULTS = {"link_expiry_days": 30, "email_include_link": True, "acknowledgement_enabled": True,
            "requests_enabled": True, "max_open_requests": 10, "email_request_updates": True}
LIMITS = {"link_expiry_days": (1, 90), "max_open_requests": (1, 50)}
_API = {"linkExpiryDays": "link_expiry_days", "emailIncludeLink": "email_include_link",
        "acknowledgementEnabled": "acknowledgement_enabled", "requestsEnabled": "requests_enabled",
        "maxOpenRequests": "max_open_requests", "emailRequestUpdates": "email_request_updates"}

AUDIT_ACTIONS = {
    "viewed": "Viewed", "downloaded": "Downloaded PDF", "zip_downloaded": "Downloaded in a ZIP",
    "emailed": "Emailed", "bulk_emailed": "Bulk email queued", "email_retried": "Email retried",
    "cancelled": "Cancelled", "superseded": "Superseded", "link_sent": "Employee link sent",
    "link_revoked": "Employee link revoked", "links_revoked": "All employee links revoked",
    "request_answered": "Employee request answered", "settings_changed": "Payslip settings changed",
    "template_created": "Payslip template created", "template_saved": "Payslip template draft saved",
    "template_published": "Payslip template published", "template_assigned": "Payslip template assigned",
    "template_unassigned": "Payslip template assignment removed", "template_archived": "Payslip template archived",
    "template_duplicated": "Payslip template duplicated", "template_deactivated": "Payslip template deactivated",
    "copy_sent": "Payslip copy emailed for an employee request",
}
PAGE_MAX = 100
MERGE_MAX = 2000


# ── settings ────────────────────────────────────────────────────────────────

def effective(db: Session, organization_id: Optional[int]) -> dict:
    """The organisation's settings (snake_case), defaults when unset."""
    out = dict(DEFAULTS)
    if not organization_id:
        return out
    row = db.query(PayslipSetting).filter(PayslipSetting.organization_id == organization_id).first()
    if row is not None:
        for key in DEFAULTS:
            value = getattr(row, key)
            if value is not None:
                out[key] = value
    return out


def get_settings(db: Session, organization_id: int) -> dict:
    from app.modules.payroll.mail.service import is_notification_enabled
    from app.modules.payroll.policy.service import email_channel_enabled

    row = db.query(PayslipSetting).filter(PayslipSetting.organization_id == organization_id).first()
    eff = effective(db, organization_id)
    return {
        **{api: eff[col] for api, col in _API.items()},
        "autoEmailOnPublish": bool(is_notification_enabled(db, organization_id, "payslip_ready")),
        # Policy -> Integrations -> Email (main switch for payroll emails).
        "emailChannelOn": email_channel_enabled(db, organization_id),
        "limits": {"linkExpiryDays": list(LIMITS["link_expiry_days"]), "maxOpenRequests": list(LIMITS["max_open_requests"])},
        "updatedAt": row.updated_at.isoformat() if row is not None and row.updated_at else None,
        "updatedBy": row.updated_by if row is not None else None,
        "isDefault": row is None,
    }


def update_settings(db: Session, organization_id: int, payload: dict, actor_id: Optional[int]) -> dict:
    payload = payload or {}
    unknown = [k for k in payload if k not in _API]
    if unknown:
        raise BadRequestException(f"Unknown setting(s): {unknown}. Allowed: {sorted(_API)}.")
    changes = {}
    for api, col in _API.items():
        if api not in payload:
            continue
        value = payload[api]
        if col in LIMITS:
            lo, hi = LIMITS[col]
            if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
                raise BadRequestException(f"{api} must be a whole number from {lo} to {hi}.")
        elif not isinstance(value, bool):
            raise BadRequestException(f"{api} must be true or false.")
        changes[col] = value
    row = db.query(PayslipSetting).filter(PayslipSetting.organization_id == organization_id).first()
    before = effective(db, organization_id)
    if row is None:
        row = PayslipSetting(organization_id=organization_id, **DEFAULTS)
        db.add(row)
    for col, value in changes.items():
        setattr(row, col, value)
    row.updated_by = actor_id
    row.updated_at = datetime.now(timezone.utc)
    diff = {col: {"from": before[col], "to": value} for col, value in changes.items() if before[col] != value}
    if diff:
        record(db, organization_id, "settings_changed", actor_id, detail={"changes": diff}, commit=False)
    db.commit()
    return get_settings(db, organization_id)


# ── audit ───────────────────────────────────────────────────────────────────

def record(db: Session, organization_id: int, action: str, actor_id: Optional[int], *,
           payslip_ids: Iterable[int] = (), run_id: Optional[int] = None, detail: Optional[dict] = None,
           commit: bool = True) -> None:
    """Best-effort audit write: one row per payslip (or one without)."""
    if action not in AUDIT_ACTIONS:
        raise ValueError(f"unknown payslip audit action {action!r}")
    try:
        with db.begin_nested():
            ids = list(dict.fromkeys(int(i) for i in payslip_ids)) or [None]
            for pid in ids[:500]:
                db.add(PayslipAuditEvent(organization_id=organization_id, payslip_id=pid, run_id=run_id,
                                         action=action, actor_id=actor_id, detail=detail))
        if commit:
            db.commit()
    except Exception as exc:  # noqa: BLE001 — an audit write never blocks the action
        logger.warning("[payslip-audit] could not record %s: %s", action, type(exc).__name__)


def list_audit(db: Session, organization_id: int, *, page: int = 1, page_size: int = 25,
               source: Optional[str] = None, action: Optional[str] = None, payslip_id: Optional[int] = None,
               search: Optional[str] = None) -> dict:
    """Newest first, merged from three sources: admin actions, run approval
    history and employee link activity."""
    from app.modules.auth.models import User

    page = max(1, int(page or 1))
    page_size = max(1, min(PAGE_MAX, int(page_size or 25)))
    if source not in (None, "", "admin", "approval", "employee"):
        raise BadRequestException("source must be admin, approval or employee.")
    if action and action not in AUDIT_ACTIONS and action not in ("advance", "return", "opened", "viewed_by_employee",
                                                                 "downloaded_by_employee", "acknowledged"):
        raise BadRequestException("Unknown action.")
    search = (search or "").strip()
    need = min(MERGE_MAX, page * page_size)
    rows: List[dict] = []

    if source in (None, "", "admin") and (not action or action in AUDIT_ACTIONS):
        q = (db.query(PayslipAuditEvent, PayslipItem)
             .outerjoin(PayslipItem, PayslipItem.id == PayslipAuditEvent.payslip_id)
             .filter(PayslipAuditEvent.organization_id == organization_id))
        if action:
            q = q.filter(PayslipAuditEvent.action == action)
        if payslip_id:
            q = q.filter(PayslipAuditEvent.payslip_id == payslip_id)
        if search:
            q = q.filter(search_filter(search, PayslipItem.employee_name, PayslipItem.payslip_number))
        for ev, item in q.order_by(PayslipAuditEvent.created_at.desc(), PayslipAuditEvent.id.desc()).limit(need):
            rows.append({"source": "admin", "action": ev.action, "label": AUDIT_ACTIONS.get(ev.action, ev.action),
                         "at": ev.created_at, "actorId": ev.actor_id, "payslipId": ev.payslip_id, "runId": ev.run_id,
                         "employee": item.employee_name if item else None,
                         "payslipNumber": item.payslip_number if item else None, "detail": ev.detail})

    if source in (None, "", "approval") and not payslip_id and not search and action in (None, "", "advance", "return"):
        q = db.query(PayrollRunStatusEvent).filter(PayrollRunStatusEvent.organization_id == organization_id)
        if action:
            q = q.filter(PayrollRunStatusEvent.action == action)
        for ev in q.order_by(PayrollRunStatusEvent.created_at.desc(), PayrollRunStatusEvent.id.desc()).limit(need):
            rows.append({"source": "approval", "action": ev.action,
                         "label": f"Run {ev.from_status} → {ev.to_status}" + (" (returned)" if ev.action == "return" else ""),
                         "at": ev.created_at, "actorId": ev.actor_id, "payslipId": None, "runId": ev.payroll_run_id,
                         "employee": None, "payslipNumber": None, "detail": {"reason": ev.reason} if ev.reason else None})

    emp_actions = {"opened": "opened", "viewed_by_employee": "viewed", "downloaded_by_employee": "downloaded",
                   "acknowledged": "acknowledged"}
    if source in (None, "", "employee") and (not action or action in emp_actions):
        q = (db.query(PayslipAccessEvent, PayslipItem)
             .outerjoin(PayslipItem, PayslipItem.id == PayslipAccessEvent.payslip_id)
             .filter(PayslipAccessEvent.organization_id == organization_id))
        if action:
            q = q.filter(PayslipAccessEvent.action == emp_actions[action])
        if payslip_id:
            q = q.filter(PayslipAccessEvent.payslip_id == payslip_id)
        if search:
            q = q.filter(search_filter(search, PayslipItem.employee_name, PayslipItem.payslip_number))
        labels = {"opened": "Employee opened their link", "viewed": "Employee viewed",
                  "downloaded": "Employee downloaded", "acknowledged": "Employee acknowledged"}
        for ev, item in q.order_by(PayslipAccessEvent.created_at.desc(), PayslipAccessEvent.id.desc()).limit(need):
            rows.append({"source": "employee", "action": ev.action, "label": labels.get(ev.action, ev.action),
                         "at": ev.created_at, "actorId": None, "payslipId": ev.payslip_id, "runId": None,
                         "employee": item.employee_name if item else None,
                         "payslipNumber": item.payslip_number if item else None, "detail": None})

    def _key(r):
        at = r["at"]
        if at is not None and at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        return at or datetime.min.replace(tzinfo=timezone.utc)

    rows.sort(key=_key, reverse=True)
    window = rows[(page - 1) * page_size: page * page_size]
    actor_ids = {r["actorId"] for r in window if r["actorId"]}
    names = {u.id: (f"{u.first_name or ''} {u.last_name or ''}".strip() or u.email)
             for u in db.query(User).filter(User.id.in_(actor_ids or [-1]),
                                            User.organization_id == organization_id).all()}
    for r in window:
        r["actor"] = names.get(r["actorId"]) if r["actorId"] else ("Employee (link)" if r["source"] == "employee" else None)
        r["at"] = _key(r).isoformat() if r["at"] else None
    return {"items": window, "hasMore": len(rows) > page * page_size, "page": page, "pageSize": page_size,
            "capped": len(rows) >= MERGE_MAX}


# ── security & access overview ──────────────────────────────────────────────

_PAYSLIP_PATHS = ("/api/payroll/payslip", "/api/payroll/public/payslips", "/api/payroll/runs/{run_id}/return",
                  "/api/payroll/runs/{run_id}/status-history", "/api/payroll/runs/{run_id}/approve")


def security_overview(db: Session, organization_id: int) -> dict:
    """Who may call each payslip endpoint — read from the live route
    registry the server enforces — plus the link and retention policy."""
    import json
    from pathlib import Path

    registry = json.loads((Path(__file__).resolve().parents[2] / "core" / "authz" / "route_registry.json")
                          .read_text(encoding="utf-8"))
    routes = [{"method": e["method"], "path": e["path"].replace("/api/payroll", ""), "dataClass": e["data_class"],
               "action": e["action"], "principals": e["principals"]}
              for e in registry["entries"]
              if e["path"].startswith(_PAYSLIP_PATHS) and not e.get("retired_reason")]
    routes.sort(key=lambda r: (r["path"], r["method"]))
    eff = effective(db, organization_id)
    return {
        "routes": routes,
        "policies": [
            {"label": "Tenant isolation", "value": "Every request is limited to your organisation (from your sign-in) and "
                                                   "enforced again by the database (row-level security)."},
            {"label": "Employee links", "value": f"Personal, time-limited ({eff['link_expiry_days']} days), only a "
                                                 "fingerprint of the token is stored; one employee's published payslips only; "
                                                 "revocable; rate-limited."},
            {"label": "Published payslips", "value": "Never edited or deleted; withdrawn or replaced only by cancel / "
                                                     "supersede, which keeps the original."},
            {"label": "Audit", "value": "Administrator actions, run approvals and employee link activity are recorded "
                                        "and shown under Audit Logs."},
            {"label": "Document retention", "value": "Per-country retention policies where the country requires them "
                                                     "(Policy › Retention); nothing is purged without an approved policy."},
        ],
    }
