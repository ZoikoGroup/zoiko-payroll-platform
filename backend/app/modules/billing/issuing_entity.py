"""The legal entity that issues Zoiko invoices, credit notes and order forms.

One configurable entity (Super Admin setting, audited) replaces the
hard-coded "Zoiko Payroll" seller block. Nothing is invented: when it is empty
documents fall back to the old generic seller and carry a visible warning.
Countries and currencies are stored now so a later per-entity numbering step
has the data; they do not change numbering yet.
"""

from __future__ import annotations

import json
import re
from typing import Optional

from app.core.exceptions import BadRequestException

SETTING_KEY = "billing.issuing_entity"
FIELDS = ("legal_name", "address_lines", "tax_id", "countries", "currencies")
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
    return {"legal_name": name, "address_lines": address, "tax_id": tax_id,
            "countries": countries, "currencies": sorted(set(currencies))}


def get_entity(db) -> Optional[dict]:
    """The configured entity, or None when never set / unreadable (fail visible)."""
    from app.modules.super_admin.models import PlatformSetting

    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    if row is None or not row.value:
        return None
    try:
        return validate_entity(json.loads(row.value))
    except (ValueError, BadRequestException):
        return None


def seller_lines(entity: Optional[dict]) -> list[str]:
    if not entity:
        return ["Zoiko Payroll", "Subscription billing"]
    lines = [entity["legal_name"], *entity["address_lines"]]
    if entity.get("tax_id"):
        lines.append(f"Tax ID: {entity['tax_id']}")
    return lines


def save_entity(db, raw: dict, *, actor_user_id: Optional[int], reason: str) -> dict:
    from app.modules.billing.models import BillingCommercialAuditEvent
    from app.modules.super_admin.models import PlatformSetting

    if len((reason or "").strip()) < 5:
        raise BadRequestException("Give a reason for the change (at least 5 characters).")
    clean = validate_entity(raw)
    before = get_entity(db)
    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    if row is None:
        row = PlatformSetting(key=SETTING_KEY, description="Legal entity that issues Zoiko billing documents",
                              is_public=False)
        db.add(row)
    row.value = json.dumps(clean)
    db.add(BillingCommercialAuditEvent(
        organization_id=None, actor_user_id=actor_user_id, event_type="ISSUING_ENTITY_UPDATED",
        payload={"before": before, "after": clean, "reason": reason.strip()}))
    db.commit()
    return clean
