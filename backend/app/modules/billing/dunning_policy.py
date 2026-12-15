"""Dunning policy: editable, validated, audited (Batch A item 3).

Replaces the DUNNING_*_DAYS environment settings. Stored as one JSON
PlatformSetting row. Day numbers are *days past due*, counted from the start of
the dunning cycle (the earliest unpaid invoice due date; the first failed payment when no invoice has one).
Negative reminder offsets (before due) only fire where a due date exists.
"""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import datetime
from typing import Optional

from app.core.exceptions import BadRequestException

SETTING_KEY = "billing.dunning_policy"

DEFAULT_POLICY = {
    "reminder_offsets_days": [-3, 0, 3, 7],
    "restrict_expansion_day": 7,
    "restrict_expansion_warning_day": 3,
    "restrict_new_runs_day": 14,
    "restrict_new_runs_warning_day": 11,
    "read_only_day": 30,
    "read_only_warning_day": 27,
    # Master switch. OFF by default so that deploying this release never emails
    # a customer or moves an org to a stricter stage until a Super Admin has
    # reviewed the notice wording and turned it on.
    "notices_enabled": False,
    # Server-managed (never taken from the client): when notices were last
    # switched ON. Orgs already partway through dunning at that moment have
    # their clock restarted from here; see dunning.run_dunning_sweep.
    "notices_enabled_at": None,
}

_INT_KEYS = [k for k in DEFAULT_POLICY
             if k not in ("reminder_offsets_days", "notices_enabled", "notices_enabled_at")]


def parse_enabled_at(value) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def validate_policy(raw: dict) -> dict:
    """Return a clean policy or raise BadRequestException with a plain message."""
    if not isinstance(raw, dict):
        raise BadRequestException("Dunning policy must be an object.")
    unknown = set(raw) - set(DEFAULT_POLICY)
    if unknown:
        raise BadRequestException(f"Unknown dunning setting(s): {', '.join(sorted(unknown))}.")
    policy = deepcopy(DEFAULT_POLICY)
    policy.update(raw)

    offsets = policy["reminder_offsets_days"]
    if (not isinstance(offsets, list) or not offsets
            or any(isinstance(o, bool) or not isinstance(o, int) for o in offsets)):
        raise BadRequestException("Reminder days must be a non-empty list of whole numbers.")
    if any(o < -30 or o > 120 for o in offsets):
        raise BadRequestException("Reminder days must be between -30 and 120.")
    policy["reminder_offsets_days"] = sorted(set(offsets))

    if not isinstance(policy["notices_enabled"], bool):
        raise BadRequestException("'Send dunning notices' must be on or off.")
    if policy["notices_enabled_at"] is not None and parse_enabled_at(policy["notices_enabled_at"]) is None:
        raise BadRequestException("'notices_enabled_at' is not a valid date.")

    for key in _INT_KEYS:
        v = policy[key]
        if isinstance(v, bool) or not isinstance(v, int) or v < 1 or v > 365:
            raise BadRequestException(f"'{key}' must be a whole number of days between 1 and 365.")

    p = policy
    if not (p["restrict_expansion_day"] < p["restrict_new_runs_day"] < p["read_only_day"]):
        raise BadRequestException("Restrictions must be in order: expansion, then new runs, then read-only.")
    for stage_day, warn_day, label in (
        ("restrict_expansion_day", "restrict_expansion_warning_day", "Expansion restriction"),
        ("restrict_new_runs_day", "restrict_new_runs_warning_day", "New-run restriction"),
        ("read_only_day", "read_only_warning_day", "Read-only"),
    ):
        if p[warn_day] >= p[stage_day]:
            raise BadRequestException(f"{label} warning must come before the restriction itself.")
    return policy


def get_policy(db) -> dict:
    from app.modules.super_admin.models import PlatformSetting

    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    if row is None or not row.value:
        return deepcopy(DEFAULT_POLICY)
    try:
        return validate_policy(json.loads(row.value))
    except (ValueError, BadRequestException):
        # A corrupted stored value must never silently loosen safety: fall
        # back to the documented defaults.
        return deepcopy(DEFAULT_POLICY)


def save_policy(db, new_policy: dict, *, actor_user_id: Optional[int], reason: str) -> dict:
    from app.modules.billing.models import BillingCommercialAuditEvent
    from app.modules.super_admin.models import PlatformSetting

    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Give a reason for the change (at least 5 characters).")
    clean = validate_policy(new_policy)
    before = get_policy(db)
    # notices_enabled_at is server-managed: set on the OFF -> ON transition,
    # cleared when switched OFF, otherwise carried over. Whatever the client
    # sent for it is ignored.
    if clean["notices_enabled"] and not before["notices_enabled"]:
        clean["notices_enabled_at"] = datetime.utcnow().isoformat()
    elif clean["notices_enabled"]:
        clean["notices_enabled_at"] = before["notices_enabled_at"]
    else:
        clean["notices_enabled_at"] = None
    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    if row is None:
        row = PlatformSetting(key=SETTING_KEY, description="Billing dunning policy (reminder, warning and restriction days)",
                              is_public=False)
        db.add(row)
    row.value = json.dumps(clean)
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="DUNNING_POLICY_UPDATED",
        payload={"before": before, "after": clean, "reason": reason},
    ))
    if clean["notices_enabled"] != before["notices_enabled"]:
        db.add(BillingCommercialAuditEvent(
            organization_id=None, actor_user_id=actor_user_id,
            event_type="DUNNING_NOTICES_ENABLED" if clean["notices_enabled"] else "DUNNING_NOTICES_DISABLED",
            payload={"reason": reason, "notices_enabled_at": clean["notices_enabled_at"]},
        ))
    db.commit()
    return clean
