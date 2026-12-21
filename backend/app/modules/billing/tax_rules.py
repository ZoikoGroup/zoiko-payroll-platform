"""Tax rules for Zoiko-issued documents (H1). The Super Admin enters every rule; the app never invents a rate.

A rule is per issuing entity + customer country (or "*" = any country): tax name (GST, VAT...), rate %, whether it
applies to same-country customers only or to everyone, an optional reverse-charge note for cross-border business
customers, and an effective-from date. Rules only affect documents issued on/after that date: issued documents are never
recalculated. With no matching rule a document keeps the "Tax (not configured)" line at 0.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Optional

from app.core.exceptions import BadRequestException

SETTING_KEY = "billing.tax_rules"
APPLIES_TO = ("same_country", "all")
MAX_RULES = 200


def _read(db) -> list[dict]:
    from app.modules.super_admin.models import PlatformSetting

    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    try:
        data = json.loads(row.value) if row is not None and row.value else {}
    except ValueError:
        return []
    return [r for r in (data.get("rules") or []) if isinstance(r, dict)]


def validate_rule(raw: dict, entity_ids: set[int]) -> dict:
    if not isinstance(raw, dict):
        raise BadRequestException("A tax rule must be an object.")
    entity_id = raw.get("entity_id")
    if not isinstance(entity_id, int) or entity_id not in entity_ids:
        raise BadRequestException("Choose the issuing entity this tax rule belongs to.")
    country = (raw.get("customer_country") or "").strip()
    if not country or len(country) > 80:
        raise BadRequestException('Give the customer country, or "*" for every country.')
    name = (raw.get("tax_name") or "").strip()
    if not 1 <= len(name) <= 40:
        raise BadRequestException("Tax name is required (for example GST or VAT, up to 40 characters).")
    try:
        rate = Decimal(str(raw.get("rate_percent")))
    except (InvalidOperation, TypeError):
        raise BadRequestException("The tax rate must be a number.")
    if not rate.is_finite() or rate < 0 or rate > 100 or rate != rate.quantize(Decimal("0.001")):
        raise BadRequestException("The tax rate must be between 0 and 100 with at most 3 decimals.")
    applies = raw.get("applies_to")
    if applies not in APPLIES_TO:
        raise BadRequestException("Applies to must be 'same country only' or 'all customers'.")
    note = (raw.get("reverse_charge_note") or "").strip()
    if len(note) > 300:
        raise BadRequestException("The reverse-charge note can be at most 300 characters.")
    try:
        eff = date.fromisoformat(str(raw.get("effective_from")))
    except ValueError:
        raise BadRequestException("Give the effective-from date (YYYY-MM-DD).")
    return {"entity_id": entity_id, "customer_country": country, "tax_name": name, "rate_percent": str(rate.normalize() if rate else Decimal("0")),
            "applies_to": applies, "reverse_charge_note": note, "effective_from": eff.isoformat()}


def list_rules(db) -> list[dict]:
    return _read(db)


def save_rules(db, raw_rules, *, actor_user_id: Optional[int], reason: str) -> list[dict]:
    from app.modules.billing import issuing_entity
    from app.modules.billing.models import BillingCommercialAuditEvent
    from app.modules.super_admin.models import PlatformSetting

    if len((reason or "").strip()) < 5:
        raise BadRequestException("Give a reason for the change (at least 5 characters).")
    if not isinstance(raw_rules, list) or len(raw_rules) > MAX_RULES:
        raise BadRequestException("Tax rules must be a list (at most 200).")
    entity_ids = {e["id"] for e in issuing_entity.entities(db)}
    clean, seen = [], set()
    for item in raw_rules:
        r = validate_rule(item, entity_ids)
        key = (r["entity_id"], r["customer_country"].lower(), r["effective_from"])
        if key in seen:
            raise BadRequestException(f"Two rules for {r['customer_country']} start on {r['effective_from']}.")
        seen.add(key)
        clean.append(r)
    before = _read(db)
    clean = [{**r, "id": i + 1} for i, r in enumerate(clean)]
    row = db.query(PlatformSetting).filter(PlatformSetting.key == SETTING_KEY).first()
    if row is None:
        row = PlatformSetting(key=SETTING_KEY, description="Tax rules for Zoiko billing documents", is_public=False)
        db.add(row)
    row.value = json.dumps({"rules": clean})
    db.add(BillingCommercialAuditEvent(organization_id=None, actor_user_id=actor_user_id, event_type="TAX_RULES_UPDATED",
                                       payload={"before": before, "after": clean, "reason": reason.strip()}))
    db.commit()
    return clean


def resolve(db, entity: Optional[dict], customer_country: Optional[str], on: date, *, customer_has_tax_id: bool = False) -> Optional[dict]:
    """The tax to apply to a NEW document: {"name", "rate", "note"} (rate is a Decimal percent; 0 when a cross-border
    rule says "same country only"), or None when no rule matches ("Tax (not configured)")."""
    if not entity or entity.get("id") is None:
        return None
    c = (customer_country or "").strip().lower()
    best = None
    for r in _read(db):
        if r.get("entity_id") != entity["id"] or r.get("effective_from", "9999") > on.isoformat():
            continue
        rc = r.get("customer_country", "").strip().lower()
        if rc not in ("*", c):
            continue
        rank = (rc == c, r["effective_from"])
        if best is None or rank > best[0]:
            best = (rank, r)
    if best is None:
        return None
    r = best[1]
    domestic = c in {x.lower() for x in entity.get("countries", [])}
    if r["applies_to"] == "same_country" and not domestic:
        return {"name": r["tax_name"], "rate": Decimal("0"), "note": r["reverse_charge_note"] if customer_has_tax_id and r["reverse_charge_note"] else None}
    return {"name": r["tax_name"], "rate": Decimal(r["rate_percent"]), "note": None}


def tax_on(subtotal, rule: Optional[dict]) -> Decimal:
    if not rule:
        return Decimal("0")
    return (Decimal(str(subtotal)) * rule["rate"] / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def for_organization(db, organization, currency: str, subtotal, on: Optional[date] = None):
    """(entity, rule, tax_amount) for a new document to this organization."""
    from app.modules.billing import issuing_entity

    country = getattr(organization, "country", None)
    entity = issuing_entity.pick_entity(issuing_entity.entities(db), country, currency)
    rule = resolve(db, entity, country, on or date.today(), customer_has_tax_id=bool(getattr(organization, "tax_no", None)))
    return entity, rule, tax_on(subtotal, rule)


def credit_split(invoice_total, invoice_tax, credit_gross) -> tuple[Decimal, Decimal]:
    """Reverse tax proportionally: a credit of `credit_gross` against an invoice of `invoice_total` (incl. tax) returns
    (net, tax). Net + tax always equals the credit."""
    total, tax, credit = Decimal(str(invoice_total or 0)), Decimal(str(invoice_tax or 0)), Decimal(str(credit_gross or 0))
    if total <= 0 or tax <= 0:
        return credit, Decimal("0")
    part = (credit * tax / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return credit - part, part
