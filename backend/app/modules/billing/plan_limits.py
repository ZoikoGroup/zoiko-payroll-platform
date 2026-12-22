"""
modules/billing/plan_limits.py
-------------------------------
Plan-limit enforcement for the keys that used to be only displayed
(max_schedules, payroll_runs, api_access), plus one place that reports usage
vs limit for every key and the per-key Off / Warn / Enforce rollout switch.

Limits come from the SAME resolver the matrix and the organization
Subscription page use (plan_resolver.resolve_commercial_state): plan version
(trial = Core), live per-org overrides, or the order form's negotiated terms.
    key missing  -> not part of the plan (0 for a limit, off for a feature)
    value 0      -> none / off
    value None   -> Unlimited, never blocks
    value N      -> N

Only NEW creation is ever blocked. Approving, paying or closing a run,
payslips, filings, self-service, viewing and exports never call this module.

Mode per key lives in platform_settings (`billing.limit_mode.<key>`).
Keys that were NOT enforced before default to "warn" (record + banner, never
block). Keys that already followed BILLING_ENFORCEMENT_MODE keep doing so until
a Super Admin sets them explicitly. Countries are always enforced and locked.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.core.exceptions import BadRequestException, ForbiddenException, ZoikoException
from app.modules.billing import feature_keys as fk
from app.modules.billing.models import BillingCommercialAuditEvent

logger = logging.getLogger("zoiko_payroll")

MODES = ("off", "warn", "enforce")
EV_BLOCKED = "ENTITLEMENT_BLOCKED"
EV_EXCEEDED = "ENTITLEMENT_LIMIT_EXCEEDED"
EV_MODE_CHANGED = "PLAN_LIMIT_MODE_CHANGED"
_MODE_PREFIX = "billing.limit_mode."

# Keys this module reports on. `new` = not enforced before this module (default WARN).
# `locked` = always enforced, cannot be switched.
LIMIT_KEYS = {
    fk.MAX_SCHEDULES: {"label": "Pay schedules", "noun": ("pay schedule", "pay schedules"), "kind": "limit", "new": True,
                       "action": "use another pay schedule"},
    fk.PAYROLL_RUNS: {"label": "Payroll runs per month", "noun": ("payroll run", "payroll runs"), "kind": "limit",
                      "new": True, "action": "create another payroll run this month"},
    fk.API_ACCESS: {"label": "API access", "noun": ("API client", "API clients"), "kind": "boolean", "new": True,
                    "action": "use the API"},
    fk.MAX_ENTITIES: {"label": "Legal entities", "noun": ("legal entity", "legal entities"), "kind": "limit", "new": False},
    fk.MAX_JURISDICTIONS: {"label": "Countries", "noun": ("country", "countries"), "kind": "limit", "new": False, "locked": True},
    fk.MAX_BWM: {"label": "Billable workers", "noun": ("worker", "workers"), "kind": "limit", "new": False},
    fk.MULTI_ENTITY: {"label": "Multiple legal entities", "noun": ("", ""), "kind": "boolean", "new": False},
    fk.MULTI_CURRENCY: {"label": "Multi-currency", "noun": ("", ""), "kind": "boolean", "new": False},
    fk.ASSIST: {"label": "Zoiko Assist", "noun": ("", ""), "kind": "boolean", "new": False},
}


ENFORCED_BY_THIS_MODULE = {fk.MAX_SCHEDULES, fk.PAYROLL_RUNS, fk.API_ACCESS}      # the keys whose buttons the org pages disable
# Counting billable workers reads worker-level tables, which a platform (Super Admin) request must never touch (the privacy
# guard refuses it at runtime). So every Super Admin view leaves that one count out; the organization's own page shows it.
PLATFORM_VISIBLE_KEYS = {k for k in LIMIT_KEYS if k != fk.MAX_BWM}
FLEET_SCAN_KEYS = PLATFORM_VISIBLE_KEYS


class PlanLimitReached(ZoikoException):
    """409 for a new pay schedule / payroll run over the plan, with a trace the UI turns into an upgrade prompt."""

    def __init__(self, message: str, trace: dict):
        super().__init__(status_code=409, error_code="PLAN_LIMIT_REACHED", message=message)
        self.trace = trace


# ── mode ────────────────────────────────────────────────────────────────

def _setting_row(db: Session, key: str):
    from app.modules.super_admin.models import PlatformSetting
    return db.query(PlatformSetting).filter(PlatformSetting.key == _MODE_PREFIX + key).first()


def stored_plan_limit_mode(db: Session, key: str) -> Optional[str]:
    row = _setting_row(db, key)
    return row.value if row is not None and row.value in MODES else None


def plan_limit_mode(db: Session, key: str, global_mode: Optional[str] = None) -> str:
    """The effective mode for one key."""
    meta = LIMIT_KEYS.get(key, {})
    if meta.get("locked"):
        return "enforce"
    stored = stored_plan_limit_mode(db, key)
    if stored:
        return stored
    if meta.get("new"):
        return "warn"
    return global_mode or getattr(settings, "BILLING_ENFORCEMENT_MODE", "off")      # followed the global switch before this module


def set_plan_limit_mode(db: Session, key: str, mode: str, reason: str, actor_user_id: int) -> dict:
    meta = LIMIT_KEYS.get(key)
    if meta is None:
        raise BadRequestException("Unknown plan limit.")
    if meta.get("locked"):
        raise BadRequestException("The country limit is always enforced and cannot be switched.")
    if mode not in MODES:
        raise BadRequestException("Mode must be off, warn or enforce.")
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Give a reason of at least 5 characters.")
    from app.modules.super_admin.models import PlatformSetting
    before = plan_limit_mode(db, key)
    row = _setting_row(db, key)
    if row is None:
        db.add(PlatformSetting(key=_MODE_PREFIX + key, value=mode, is_public=False,
                               description=f"Plan limit mode for {key} (off | warn | enforce)"))
    else:
        row.value = mode
    over = plan_limit_orgs_over(db, key) if mode == "enforce" else []
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type=EV_MODE_CHANGED,
        payload={"feature_key": key, "from": before, "to": mode, "reason": reason, "orgs_over_limit_at_change": len(over)}))
    db.commit()
    return {"key": key, "mode": mode, "previous": before}


# ── resolving the limit ────────────────────────────────────────────────

def resolve_plan_limit(db: Session, organization_id: int, key: str) -> dict:
    """{applies, included, limit, contract} for one key; applies=False when the org has no commercial state at all."""
    from app.modules.billing.plan_resolver import resolve_commercial_state
    state = resolve_commercial_state(db, organization_id)
    if not state.get("effective_plan") and not state.get("entitlements"):
        return {"applies": False, "included": True, "limit": None, "contract": False}
    ent = fk.canonical_flags(state.get("entitlements") or {})
    contract = (state.get("effective_plan") or {}).get("code") == "ENTERPRISE" and (state.get("effective_plan") or {}).get("plan_version_id") is None
    meta = LIMIT_KEYS.get(key, {})
    if key not in ent:
        # A contract only lists what was negotiated: a count it never mentions is not capped. A feature it never lists is off.
        if contract and meta.get("kind") == "limit":
            return {"applies": True, "included": True, "limit": None, "contract": True}
        return {"applies": True, "included": False, "limit": 0 if meta.get("kind") == "limit" else None, "contract": contract}
    value = ent[key]
    if value == 0:
        return {"applies": True, "included": False, "limit": 0 if meta.get("kind") == "limit" else None, "contract": contract}
    return {"applies": True, "included": True, "limit": value if meta.get("kind") == "limit" else None, "contract": contract}


# ── usage ──────────────────────────────────────────────────────────────

def plan_limit_month_bounds(db: Session, organization_id: int, today: Optional[datetime] = None) -> tuple[datetime, datetime]:
    """[start, end) of the current calendar month in the org's timezone, as naive-UTC datetimes."""
    from app.modules.payroll.pay_period_rules import organization_timezone
    tz = organization_timezone(db, organization_id)
    now = (today or datetime.now(timezone.utc)).astimezone(tz)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1))
    return start.astimezone(timezone.utc).replace(tzinfo=None), end.astimezone(timezone.utc).replace(tzinfo=None)


def _is_correction(label: Optional[str]) -> bool:
    return "correction" in (label or "").lower() or "reversal" in (label or "").lower()


def count_plan_limit_runs_this_month(db: Session, organization_id: int, today: Optional[datetime] = None) -> int:
    """Payroll runs CREATED this calendar month (org timezone): regular and off-cycle. Corrections and reversals do not
    count; neither does extending an existing period's run with more employees (that creates nothing)."""
    from app.modules.payroll.models import PayrollRun
    start, end = plan_limit_month_bounds(db, organization_id, today)
    rows = (db.query(PayrollRun.period_label, PayrollRun.created_at)
            .filter(PayrollRun.organization_id == organization_id).all())
    n = 0
    for label, created in rows:
        if created is None or _is_correction(label):
            continue
        c = created.astimezone(timezone.utc).replace(tzinfo=None) if created.tzinfo else created
        if start <= c < end:
            n += 1
    return n


def plan_limit_schedules_in_use(db: Session, organization_id: int, today: Optional[date] = None) -> set:
    """Distinct pay schedules (Monthly, Weekly, Fortnightly, SemiMonthly) the org has run in the last 12 months."""
    from app.modules.payroll.models import PayrollRun
    since = (today or date.today()) - timedelta(days=366)
    rows = (db.query(PayrollRun.pay_schedule, PayrollRun.period_label)
            .filter(PayrollRun.organization_id == organization_id, PayrollRun.period_start >= since).all())
    return {(s or "Monthly") for s, label in rows if not _is_correction(label)}


def plan_limit_api_client_count(db: Session, organization_id: int) -> int:
    from app.modules.security.models import MachineClient
    return (db.query(MachineClient).filter(MachineClient.organization_id == organization_id,
                                           MachineClient.revoked_at.is_(None)).count())


def plan_limit_usage(db: Session, organization_id: int, key: str) -> Optional[int]:
    if key == fk.PAYROLL_RUNS:
        return count_plan_limit_runs_this_month(db, organization_id)
    if key == fk.MAX_SCHEDULES:
        return len(plan_limit_schedules_in_use(db, organization_id))
    if key == fk.API_ACCESS:
        return plan_limit_api_client_count(db, organization_id)
    if key == fk.MAX_ENTITIES:
        from app.modules.organizations.models import LegalEntity
        return (db.query(LegalEntity).filter(LegalEntity.organization_id == organization_id,
                                             LegalEntity.is_active == True).count())  # noqa: E712
    if key == fk.MAX_JURISDICTIONS:
        from app.modules.billing.models import OrganizationJurisdiction
        return (db.query(OrganizationJurisdiction).filter(OrganizationJurisdiction.organization_id == organization_id,
                                                          OrganizationJurisdiction.status == "ACTIVE").count())
    if key == fk.MAX_BWM:
        from app.modules.billing import bwm
        return bwm.count_billable_workers(db, organization_id)
    return None


def plan_limit_status(db: Session, organization_id: int, keys=None) -> list[dict]:
    """Usage vs limit for each count key and each on/off feature, for the org page and the Super Admin drawer."""
    out = []
    for key, meta in LIMIT_KEYS.items():
        if keys is not None and key not in keys:
            continue
        r = resolve_plan_limit(db, organization_id, key)
        used = plan_limit_usage(db, organization_id, key) if meta["kind"] == "limit" or key == fk.API_ACCESS else None
        if meta["kind"] == "limit":
            over = bool(r["applies"] and r["limit"] is not None and used is not None and used > r["limit"])
        else:
            over = bool(r["applies"] and not r["included"] and (used or 0) > 0) if key == fk.API_ACCESS else False
        mode = plan_limit_mode(db, key)
        if meta["kind"] == "limit":
            at_limit = bool(r["applies"] and (not r["included"] or (r["limit"] is not None and used is not None and used >= r["limit"])))
        else:
            at_limit = bool(r["applies"] and not r["included"])
        out.append({"key": key, "label": meta["label"], "kind": meta["kind"], "usage": used, "limit": r["limit"],
                    "noun_singular": meta["noun"][0], "noun_plural": meta["noun"][1], "at_limit": at_limit,
                    "blocked_now": bool(at_limit and mode == "enforce" and key in ENFORCED_BY_THIS_MODULE),
                    "upgrade_text": plan_limit_upgrade_hint(r["contract"]), "action": meta.get("action"),
                    "unlimited": meta["kind"] == "limit" and r["included"] and r["limit"] is None,
                    "included": r["included"], "over_limit": over, "mode": mode, "contract": r["contract"]})
    return out


def plan_limit_orgs_over(db: Session, key: str) -> list[dict]:
    """Every organization currently above `key`'s limit (feeds the 'switch to Enforce' confirmation). The billable-worker
    count is not available to a platform request (see PLATFORM_VISIBLE_KEYS), so that key lists nobody here."""
    from app.modules.organizations.models import Organization
    out = []
    if key not in PLATFORM_VISIBLE_KEYS:
        return out
    for org in db.query(Organization).all():
        for row in plan_limit_status(db, org.id, keys={key}):
            if row["over_limit"]:
                out.append({"organization_id": org.id, "name": org.organization_name, "usage": row["usage"], "limit": row["limit"]})
    return out


# ── the checks ─────────────────────────────────────────────────────────

def _audit(db: Session, organization_id: int, user_id: Optional[int], event: str, key: str, limit, used, extra=None) -> None:
    db.add(BillingCommercialAuditEvent(
        organization_id=organization_id, actor_user_id=user_id, event_type=event,
        payload={"feature_key": key, "limit": limit, "usage": used, **(extra or {})}))


def _commit_audit(db: Session) -> None:
    try:
        db.commit()
    except Exception:  # noqa: BLE001 - an audit row must never break the request
        db.rollback()
        logger.warning("[plan-limits] could not save an audit row", exc_info=True)


def plan_limit_upgrade_hint(contract: bool) -> str:
    return "Contact us to change your contract." if contract else "Upgrade your plan to raise this."


def check_new_plan_limit(db: Session, organization_id: Optional[int], key: str, *, adding: int = 1, user_id: Optional[int] = None,
              projected_usage: Optional[int] = None, context: Optional[dict] = None) -> dict:
    """Call right before creating a new run / schedule. Raises PlanLimitReached (409) in Enforce mode when
    usage + adding would pass the limit; in Warn mode records ENTITLEMENT_LIMIT_EXCEEDED and lets it through.
    Returns {"mode", "exceeded"} so a caller can surface a banner."""
    result = {"mode": "off", "exceeded": False}
    if organization_id is None:
        return result
    mode = plan_limit_mode(db, key)
    result["mode"] = mode
    if mode == "off":
        return result
    r = resolve_plan_limit(db, organization_id, key)
    if not r["applies"] or (r["limit"] is None and r["included"]):
        return result                                           # no commercial state, or Unlimited: never blocks
    used = plan_limit_usage(db, organization_id, key) if projected_usage is None else projected_usage - adding
    would_be = (used or 0) + adding
    if r["included"] and would_be <= r["limit"]:
        return result
    result["exceeded"] = True
    meta = LIMIT_KEYS[key]
    plural = meta["noun"][1]
    detail = {"mode": mode, "adding": adding, **(context or {})}
    if mode == "warn":
        _audit(db, organization_id, user_id, EV_EXCEEDED, key, r["limit"], used, detail)
        _commit_audit(db)
        return result
    _audit(db, organization_id, user_id, EV_BLOCKED, key, r["limit"], used, detail)
    _commit_audit(db)
    if key == fk.PAYROLL_RUNS:
        msg = f"Your plan allows {r['limit']} payroll {'run' if r['limit'] == 1 else 'runs'} per month and {used} " \
              f"{'has' if used == 1 else 'have'} already been created this month. {plan_limit_upgrade_hint(r['contract'])}"
    else:
        msg = f"Your plan allows {r['limit']} {plural}. {plan_limit_upgrade_hint(r['contract'])}"
    raise PlanLimitReached(msg, {"reason": "plan_limit", "feature_key": key, "limit": r["limit"], "usage": used,
                                 "contract": r["contract"]})


def check_api_access(db: Session, organization_id: Optional[int], user_id: Optional[int] = None, *, creating: bool = False) -> None:
    """403 'API access isn't included in your plan' when api_access is off and the mode is Enforce. Applies only to API
    clients (creating one, or a request authenticated with one); ordinary logged-in use never calls this."""
    if organization_id is None:
        return
    mode = plan_limit_mode(db, fk.API_ACCESS)
    if mode == "off":
        return
    r = resolve_plan_limit(db, organization_id, fk.API_ACCESS)
    if not r["applies"] or r["included"]:
        return
    used = plan_limit_api_client_count(db, organization_id)
    if mode == "warn":
        since = datetime.utcnow() - timedelta(hours=24)       # an API client calls often: one row a day is enough
        seen = (db.query(BillingCommercialAuditEvent.payload)
                .filter(BillingCommercialAuditEvent.organization_id == organization_id,
                        BillingCommercialAuditEvent.event_type == EV_EXCEEDED,
                        BillingCommercialAuditEvent.created_at >= since).all())
        if any((p or {}).get("feature_key") == fk.API_ACCESS for (p,) in seen) and not creating:
            return
        _audit(db, organization_id, user_id, EV_EXCEEDED, fk.API_ACCESS, 0, used, {"mode": mode, "creating": creating})
        _commit_audit(db)
        return
    _audit(db, organization_id, user_id, EV_BLOCKED, fk.API_ACCESS, 0, used, {"mode": mode, "creating": creating})
    _commit_audit(db)
    raise ForbiddenException("API access isn't included in your plan. " + plan_limit_upgrade_hint(r["contract"]),
                             trace={"reason": "plan_limit", "feature_key": fk.API_ACCESS, "contract": r["contract"]})
