"""The standard working day: how many hours "1 day" is for attendance, overtime and leave conversion.

One organisation-wide value on the Payroll Policy (payroll_policies.standard_day_minutes). When the policy has none, the active country
pack's own day is used where the pack defines one (derived only from the pack's own keys, never typed in here), else 8 hours.
"""
from decimal import Decimal, InvalidOperation
from typing import Optional

DEFAULT_STANDARD_DAY_MINUTES = 480


def _num(value) -> Optional[Decimal]:
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError, AttributeError):
        return None


def pack_standard_day_minutes(country: Optional[str], rate_map: dict) -> tuple:
    """(minutes, pack key) from the country pack, or (None, None) when the pack carries no working-day definition.

    rate_map is {component_key: value string}. FR has no per-day key, only the full-time monthly hours (35 h x 52 / 12), so its day is
    that figure x 12 / 52 / 5 working days (= 7 h)."""
    rm = rate_map or {}
    c = (country or "").upper()
    for key in ("standard_day_hours", "jp_statutory_hours_per_day", "ae_ot_hours_per_day"):
        hours = _num(rm.get(key))
        if hours and hours > 0:
            return int((hours * 60).to_integral_value()), key
    monthly = _num(rm.get("fr_fulltime_monthly_hours")) if c in ("FR", "") else None
    if monthly and monthly > 0:
        return int((monthly * 12 / 52 / 5 * 60).to_integral_value()), "fr_fulltime_monthly_hours"
    return None, None


def resolve_standard_day(policy_minutes: Optional[int], country: Optional[str], rate_map: dict) -> dict:
    pack_minutes, pack_key = pack_standard_day_minutes(country, rate_map)
    if policy_minutes:
        return {"minutes": int(policy_minutes), "source": "policy", "packDefaultMinutes": pack_minutes, "packKey": pack_key}
    if pack_minutes:
        return {"minutes": pack_minutes, "source": "pack", "packDefaultMinutes": pack_minutes, "packKey": pack_key}
    return {"minutes": DEFAULT_STANDARD_DAY_MINUTES, "source": "default", "packDefaultMinutes": None, "packKey": None}


def country_pack_rate_map(db, country: Optional[str], on_date=None) -> dict:
    """{component_key: value} of the country's canonical pack on `on_date` (today). {} when there is none."""
    if not country:
        return {}
    from datetime import date
    from app.modules.payroll.engine.tax_resolver import resolve_tax_configuration
    try:
        rates, _slabs, _pack = resolve_tax_configuration(db, country, payroll_date=on_date or date.today())
    except Exception:
        return {}
    return {r.component_key: (r.flat_amount if getattr(r, "flat_amount", None) is not None else r.total) for r in rates}
