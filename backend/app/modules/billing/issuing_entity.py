"""The legal entity that issues Zoiko invoices, credit notes and order forms.

Super Admin settings (audited): one or MORE issuing entities, one of them the default. A new document uses the entity
that serves the customer's country, else the one that bills the document's currency, else the default. Nothing is
invented: with no entity configured, documents fall back to the generic seller and carry a visible warning. Issued
documents are never rewritten. Numbering is unchanged (one sequence).
"""

from __future__ import annotations

import json
import re
from typing import Optional

from app.core.exceptions import BadRequestException

SETTING_KEY = "billing.issuing_entity"
FIELDS = ("legal_name", "address_lines", "tax_id", "countries", "currencies", "bank_details")
LIST_KEY = "billing.issuing_entities"
MAX_ENTITIES = 20
NOT_CONFIGURED_WARNING = "Issuing entity not configured"


def validate_entity(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise BadRequestException("Issuing entity must be an object.")
    unknown = set(raw) - set(FIELDS)
    if unknown:
        raise BadRequestException(f"Unknown issuing-entity field(s): {', '.join(sorted(unknown))}.")
    name = (raw.get("legal_name") or "").strip()
    if not 2 <= len(name) <= 200:
        raise BadRequestException("Legal name is required (2-200 characters).")
    address = [str(x).strip() for x in (raw.get("address_lines") or []) if str(x).strip()]
    if not address or len(address) > 8 or any(len(x) > 200 for x in address):
        raise BadRequestException("Give the registered address: 1-8 lines of up to 200 characters.")
    tax_id = (raw.get("tax_id") or "").strip()
    if len(tax_id) > 60:
        raise BadRequestException("Tax ID is too long (60 characters at most).")
    currencies = [str(c).strip().upper() for c in (raw.get("currencies") or []) if str(c).strip()]
    if any(not re.fullmatch(r"[A-Z]{3}", c) for c in currencies):
        raise BadRequestException("Currencies must be 3-letter codes such as USD, EUR, INR.")
    countries = [str(c).strip() for c in (raw.get("countries") or []) if str(c).strip()]
    if len(countries) > 60 or any(len(c) > 80 for c in countries):
        raise BadRequestException("Countries: at most 60 entries of up to 80 characters.")
    out = {"legal_name": name, "address_lines": address, "tax_id": tax_id,
           "countries": countries, "currencies": sorted(set(currencies))}
    bank = [str(x).strip() for x in (raw.get("bank_details") or []) if str(x).strip()]
    if len(bank) > 8 or any(len(x) > 200 for x in bank):
        raise BadRequestException("Bank-transfer details: at most 8 lines of up to 200 characters.")
    if bank:
        out["bank_details"] = bank       # printed on manual (bank-transfer) invoices; absent when not given
    return out


def _read(db, key):
    from app.modules.super_admin.models import PlatformSetting

    row = db.query(PlatformSetting).filter(PlatformSetting.key == key).first()
    if row is None or not row.value:
        return None
    try:
        return json.loads(row.value)
    except ValueError:
        return None


def entities(db) -> list[dict]:
    """Every configured entity with its id and is_default flag (G2). Falls back to the old single-entity setting."""
    data = _read(db, LIST_KEY)
    out = []
    if isinstance(data, dict) and isinstance(data.get("entities"), list):
        for item in data["entities"]:
            try:
                out.append({**validate_entity({k: v for k, v in item.items() if k in FIELDS}),
                            "id": int(item["id"]), "is_default": bool(item.get("is_default"))})
            except (ValueError, KeyError, TypeError, BadRequestException):
                continue                                                    # an unreadable entry never blocks billing
        return out
    old = _read(db, SETTING_KEY)
    if isinstance(old, dict):
        try:
            return [{**validate_entity(old), "id": 1, "is_default": True}]
        except BadRequestException:
            return []
    return []


def _public(entity: Optional[dict]) -> Optional[dict]:
    return None if entity is None else {k: v for k, v in entity.items() if k not in ("id", "is_default")}


def pick_entity(ents: list[dict], country: Optional[str] = None, currency: Optional[str] = None) -> Optional[dict]:
    """The entity for this customer: serves their country, else bills this currency, else the default."""
    if not ents:
        return None
    c = (country or "").strip().lower()
    if c:
        for e in ents:
            if c in {x.lower() for x in e["countries"]}:
                return e
    cur = (currency or "").strip().upper()
    if cur:
        for e in ents:
            if cur in e["currencies"]:
                return e
    return next((e for e in ents if e["is_default"]), ents[0])


def get_entity(db, country: Optional[str] = None, currency: Optional[str] = None) -> Optional[dict]:
    """The entity to print on a new document (see pick_entity), or None when none is configured (fail visible)."""
    return _public(pick_entity(entities(db), country, currency))


def bank_lines(entity: Optional[dict]) -> list[str]:
    return list((entity or {}).get("bank_details") or [])


def seller_lines(entity: Optional[dict]) -> list[str]:
    if not entity:
        return ["Zoiko Payroll", "Subscription billing"]
    lines = [entity["legal_name"], *entity["address_lines"]]
    if entity.get("tax_id"):
        lines.append(f"Tax ID: {entity['tax_id']}")
    return lines


def _store(db, ents: list[dict]) -> None:
    from app.modules.super_admin.models import PlatformSetting

    row = db.query(PlatformSetting).filter(PlatformSetting.key == LIST_KEY).first()
    if row is None:
        row = PlatformSetting(key=LIST_KEY, description="Legal entities that issue Zoiko billing documents", is_public=False)
        db.add(row)
    row.value = json.dumps({"entities": ents})


def save_entities(db, raw_list, *, actor_user_id: Optional[int], reason: str) -> list[dict]:
    """Replace the whole list (add / edit / remove). Exactly one default; legal names unique. Audited with before/after."""
    from app.modules.billing.models import BillingCommercialAuditEvent

    if len((reason or "").strip()) < 5:
        raise BadRequestException("Give a reason for the change (at least 5 characters).")
    if not isinstance(raw_list, list) or not raw_list:
        raise BadRequestException("Keep at least one issuing entity.")
    if len(raw_list) > MAX_ENTITIES:
        raise BadRequestException(f"At most {MAX_ENTITIES} issuing entities.")
    before = entities(db)
    used = {e["id"] for e in before}
    clean, seen_names = [], set()
    next_id = max(used | {0}) + 1
    for item in raw_list:
        if not isinstance(item, dict):
            raise BadRequestException("Each issuing entity must be an object.")
        e = validate_entity({k: v for k, v in item.items() if k in FIELDS})
        if e["legal_name"].lower() in seen_names:
            raise BadRequestException(f"Two entities are called {e['legal_name']}.")
        seen_names.add(e["legal_name"].lower())
        eid = item.get("id")
        if not isinstance(eid, int) or eid not in used:
            eid, next_id = next_id, next_id + 1
        clean.append({**e, "id": eid, "is_default": bool(item.get("is_default"))})
    defaults = [e for e in clean if e["is_default"]]
    if len(defaults) == 0 and len(clean) == 1:
        clean[0]["is_default"] = True
    elif len(defaults) != 1:
        raise BadRequestException("Choose exactly one default entity.")
    _store(db, clean)
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="ISSUING_ENTITIES_UPDATED",
        payload={"before": before, "after": clean, "reason": reason.strip()}))
    db.commit()
    return clean


def save_entity(db, raw: dict, *, actor_user_id: Optional[int], reason: str) -> dict:
    """Single-entity edit kept for the old screen/API: replaces the DEFAULT entity's details."""
    from app.modules.billing.models import BillingCommercialAuditEvent

    if len((reason or "").strip()) < 5:
        raise BadRequestException("Give a reason for the change (at least 5 characters).")
    clean = validate_entity(raw)
    ents = entities(db)
    before = _public(pick_entity(ents))
    if not ents:
        ents = [{**clean, "id": 1, "is_default": True}]
    else:
        i = next(i for i, e in enumerate(ents) if e["is_default"])
        ents[i] = {**clean, "id": ents[i]["id"], "is_default": True}
    _store(db, ents)
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="ISSUING_ENTITY_UPDATED",
        payload={"before": before, "after": clean, "reason": reason.strip()}))
    db.commit()
    return clean
