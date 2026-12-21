"""All customer-facing dunning notice wording lives in this one file.

These are the BUILT-IN defaults. A Super Admin can preview and edit the wording on the Dunning policy screen and must
CONFIRM it before dunning notices can be switched on (G3). Emails always use the last CONFIRMED wording, never a
half-edited draft. Wording lives here and in the confirmed settings, nowhere else.

`{org}` style placeholders are filled by the caller; keep them intact.
"""

DRAFT = False          # the Super Admin confirms the wording (see confirm_wording); no "draft" footer on customer emails
DRAFT_MARKER = ""

REMINDER = {
    "subject": "Payment reminder",
    "heading": "Payment reminder",
    "intro": "A payment is still outstanding for",
    "consequence": "Please pay or update your payment method to avoid restrictions.",
}

PRE_DUE_REMINDER = {
    "subject": "Payment due soon",
    "heading": "Payment due soon",
    "intro": "A payment is due soon for",
    "consequence": "Invoice {number} is due on {date}. Please pay it on or before that day to avoid restrictions.",
}

WARNING = {
    "subject": "Action needed: payment overdue",
    "heading": "Your payment is overdue",
    "intro": "Payment is still outstanding for",
    "consequence": "If it is not paid by {date}, {loss}.",
}

RESTRICTED = {
    "subject": "Restriction applied",
    "heading": "A restriction has been applied",
    "intro": "A payment is still outstanding for",
    "consequence": "As of today, {loss}.",
}

# What the customer loses at each stage (inserted into WARNING / RESTRICTED).
LOSS_BY_STAGE = {
    "RESTRICT_EXPANSION": "adding new legal entities or jurisdictions is paused",
    "RESTRICT_NEW_RUN": "creating new payroll runs is paused (runs that are already approved can still be completed)",
    "READ_ONLY": "your workspace becomes read-only",
}

EMAIL_FOOTER_DRAFT = ""

# ── G3: editable wording, stored as settings (draft + last confirmed) ────────────────────────────────────────────────
import json
import string
from copy import deepcopy

SETTING_KEY = "billing.dunning_wording"
KINDS = {"REMINDER": REMINDER, "PRE_DUE_REMINDER": PRE_DUE_REMINDER, "WARNING": WARNING, "RESTRICTED": RESTRICTED}
FIELDS = ("subject", "heading", "intro", "consequence")
KIND_LABEL = {"REMINDER": "Reminder (after the due date)", "PRE_DUE_REMINDER": "Reminder before the due date",
              "WARNING": "Warning before a restriction", "RESTRICTED": "Restriction applied"}
# placeholders a text MUST keep (the engine fills them in) - nothing else in {braces} is allowed
REQUIRED = {("PRE_DUE_REMINDER", "consequence"): {"number", "date"}, ("WARNING", "consequence"): {"date", "loss"},
            ("RESTRICTED", "consequence"): {"loss"}}
SAMPLE = {"org": "Sample Organization", "number": "ZP-INV-000123", "date": "15 Jan 2027"}


def defaults() -> dict:
    out = {k: dict(v) for k, v in KINDS.items()}
    out["LOSS_BY_STAGE"] = dict(LOSS_BY_STAGE)
    return out


def _merge(overrides) -> dict:
    out = defaults()
    for kind, fields in (overrides or {}).items():
        if kind in out and isinstance(fields, dict):
            out[kind].update({k: v for k, v in fields.items() if k in out[kind] and isinstance(v, str)})
    return out


def _load(db) -> dict:
    from app.modules.super_admin.models import PlatformSetting
    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    try:
        data = json.loads(row.value) if row is not None and row.value else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _save(db, data: dict) -> None:
    from app.modules.super_admin.models import PlatformSetting
    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    if row is None:
        row = PlatformSetting(key=SETTING_KEY, description="Dunning notice wording (draft + confirmed)", is_public=False)
        db.add(row)
    row.value = json.dumps(data)


def live(db) -> dict:
    """The wording customers get: the last CONFIRMED version (the built-in defaults if none was ever confirmed)."""
    return _merge(_load(db).get("confirmed"))


def draft(db) -> dict:
    data = _load(db)
    return _merge(data.get("draft") if data.get("draft") is not None else data.get("confirmed"))


def is_confirmed(db) -> bool:
    return bool(_load(db).get("confirmed_at"))


def _validate(wording: dict) -> None:
    from app.core.exceptions import BadRequestException
    for kind, fields in wording.items():
        for name, text in fields.items():
            where = f"{KIND_LABEL.get(kind, kind)} / {name}"
            if not isinstance(text, str) or not text.strip():
                raise BadRequestException(f"{where}: the text cannot be empty.")
            if len(text) > 400:
                raise BadRequestException(f"{where}: keep it under 400 characters.")
            if kind == "LOSS_BY_STAGE":
                continue
            found = {f for _, f, _, _ in string.Formatter().parse(text) if f}
            need = REQUIRED.get((kind, name), set())
            if found - need:
                raise BadRequestException(f"{where}: unknown placeholder {{{sorted(found - need)[0]}}}.")
            if need - found:
                raise BadRequestException(f"{where}: must keep {', '.join('{' + n + '}' for n in sorted(need - found))}.")


def save_draft(db, edits: dict, *, actor_user_id, reason: str) -> dict:
    from app.core.exceptions import BadRequestException
    from app.modules.billing.models import BillingCommercialAuditEvent
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Give a reason for the change (at least 5 characters).")
    if not isinstance(edits, dict):
        raise BadRequestException("Wording must be an object.")
    base = defaults()
    for kind, fields in edits.items():
        if kind not in base or not isinstance(fields, dict) or set(fields) - set(base[kind]):
            raise BadRequestException(f"Unknown notice or field: {kind}.")
    data = _load(db)
    before = draft(db)
    merged = _merge({**(data.get("draft") or data.get("confirmed") or {}), **{k: {**(data.get("draft") or data.get("confirmed") or {}).get(k, {}), **v} for k, v in edits.items()}})
    _validate(merged)
    data["draft"] = {k: {f: t for f, t in v.items() if t != base[k][f]} for k, v in merged.items()}
    _save(db, data)
    db.add(BillingCommercialAuditEvent(organization_id=None, actor_user_id=actor_user_id, event_type="DUNNING_WORDING_EDITED",
                                       payload={"before": before, "after": merged, "reason": reason}))
    db.commit()
    return state(db)


def confirm_wording(db, *, actor_user_id, reason: str) -> dict:
    from datetime import datetime
    from app.core.exceptions import BadRequestException
    from app.modules.billing.models import BillingCommercialAuditEvent
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise BadRequestException("Give a reason for confirming the wording (at least 5 characters).")
    data = _load(db)
    wording = draft(db)
    _validate(wording)
    base = defaults()
    data["confirmed"] = {k: {f: t for f, t in v.items() if t != base[k][f]} for k, v in wording.items()}
    data["draft"] = deepcopy(data["confirmed"])
    data["confirmed_at"] = datetime.utcnow().isoformat()
    data["confirmed_by"] = actor_user_id
    _save(db, data)
    db.add(BillingCommercialAuditEvent(organization_id=None, actor_user_id=actor_user_id, event_type="DUNNING_WORDING_CONFIRMED",
                                       payload={"wording": wording, "reason": reason}))
    db.commit()
    return state(db)


def render_preview(wording: dict) -> list:
    """Every notice exactly as a customer would see it, with sample values (nothing is sent)."""
    loss = wording["LOSS_BY_STAGE"]["RESTRICT_NEW_RUN"]
    out = []
    for kind in KINDS:
        w = wording[kind]
        out.append({"kind": kind, "label": KIND_LABEL[kind], "subject": f"{w['subject']} — {SAMPLE['org']} | Zoiko Payroll",
                    "heading": w["heading"], "intro": f"{w['intro']} {SAMPLE['org']}.",
                    "consequence": w["consequence"].format(**{k: v for k, v in {**SAMPLE, "loss": loss}.items()
                                                              if k in {f for _, f, _, _ in string.Formatter().parse(w['consequence']) if f}})})
    return out


def state(db) -> dict:
    data = _load(db)
    d, l = draft(db), live(db)
    return {"draft": d, "live": l, "defaults": defaults(), "confirmed": bool(data.get("confirmed_at")),
            "confirmed_at": data.get("confirmed_at"), "unconfirmed_changes": d != l,
            "preview": render_preview(d), "labels": KIND_LABEL}
