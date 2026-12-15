"""Which timezone is "today" in for an organization?

1. Organization.timezone when the admin actually chose one. "UTC" is the registration/column default, so it is treated as NOT chosen.
2. Otherwise the main timezone of the organization's registered country (a multi-zone country only when the organization's state /
   province is known and mapped).
3. Otherwise None -> the caller falls back to the UTC+14 ceiling (a date after it is the future everywhere).
Pure functions, no statutory content."""
from __future__ import annotations

from typing import Optional

_UTC_DEFAULTS = {"", "UTC", "ETC/UTC", "GMT", "Z"}

MAIN_ZONE = {
    "IN": "Asia/Kolkata", "FR": "Europe/Paris", "DE": "Europe/Berlin", "ES": "Europe/Madrid", "IT": "Europe/Rome",
    "NL": "Europe/Amsterdam", "BE": "Europe/Brussels", "CH": "Europe/Zurich", "AT": "Europe/Vienna", "IE": "Europe/Dublin",
    "PT": "Europe/Lisbon", "SE": "Europe/Stockholm", "PL": "Europe/Warsaw", "UK": "Europe/London", "GB": "Europe/London",
    "AE": "Asia/Dubai", "SA": "Asia/Riyadh", "QA": "Asia/Qatar", "OM": "Asia/Muscat", "JP": "Asia/Tokyo",
    "HK": "Asia/Hong_Kong", "SG": "Asia/Singapore", "MY": "Asia/Kuala_Lumpur", "ZA": "Africa/Johannesburg",
    "NZ": "Pacific/Auckland", "TH": "Asia/Bangkok", "PK": "Asia/Karachi", "NP": "Asia/Kathmandu", "KE": "Africa/Nairobi",
    "NG": "Africa/Lagos", "EG": "Africa/Cairo", "KR": "Asia/Seoul", "CN": "Asia/Shanghai", "PH": "Asia/Manila",
    "VN": "Asia/Ho_Chi_Minh", "BD": "Asia/Dhaka", "LK": "Asia/Colombo", "IL": "Asia/Jerusalem", "TR": "Europe/Istanbul",
    "RW": "Africa/Kigali", "UG": "Africa/Kampala", "TZ": "Africa/Dar_es_Salaam",
}

_US = {"Eastern": "America/New_York", "Central": "America/Chicago", "Mountain": "America/Denver", "Pacific": "America/Los_Angeles"}
STATE_ZONE = {
    "US": {**{s: _US["Eastern"] for s in (
        "Connecticut", "Delaware", "Georgia", "Maine", "Maryland", "Massachusetts", "New Hampshire", "New Jersey", "New York",
        "North Carolina", "Ohio", "Pennsylvania", "Rhode Island", "South Carolina", "Vermont", "Virginia", "West Virginia",
        "Florida", "Michigan", "Indiana", "Kentucky", "District of Columbia")},
           **{s: _US["Central"] for s in (
               "Alabama", "Arkansas", "Illinois", "Iowa", "Louisiana", "Minnesota", "Mississippi", "Missouri", "Oklahoma",
               "Wisconsin", "Texas", "Kansas", "Nebraska", "North Dakota", "South Dakota", "Tennessee")},
           **{s: _US["Mountain"] for s in ("Colorado", "Montana", "New Mexico", "Utah", "Wyoming", "Idaho")},
           "Arizona": "America/Phoenix",
           **{s: _US["Pacific"] for s in ("California", "Nevada", "Oregon", "Washington")},
           "Alaska": "America/Anchorage", "Hawaii": "Pacific/Honolulu"},
    "CA": {"Ontario": "America/Toronto", "Quebec": "America/Toronto", "Nova Scotia": "America/Halifax",
           "New Brunswick": "America/Moncton", "Prince Edward Island": "America/Halifax", "Manitoba": "America/Winnipeg",
           "Saskatchewan": "America/Regina", "Alberta": "America/Edmonton", "British Columbia": "America/Vancouver",
           "Newfoundland and Labrador": "America/St_Johns"},
    "AU": {"New South Wales": "Australia/Sydney", "Victoria": "Australia/Melbourne", "Queensland": "Australia/Brisbane",
           "South Australia": "Australia/Adelaide", "Western Australia": "Australia/Perth", "Tasmania": "Australia/Hobart",
           "Northern Territory": "Australia/Darwin", "Australian Capital Territory": "Australia/Sydney"},
    "MX": {"Quintana Roo": "America/Cancun", "Sonora": "America/Hermosillo", "Baja California": "America/Tijuana",
           "Ciudad de México": "America/Mexico_City", "Mexico City": "America/Mexico_City", "Jalisco": "America/Mexico_City",
           "Nuevo León": "America/Monterrey", "Nuevo Leon": "America/Monterrey"},
}
# Countries that span several zones: never guessed from the country alone.
MULTI_ZONE = frozenset(STATE_ZONE) | {"BR", "RU", "ID", "KZ", "AR", "CL", "CD"}


def _valid(name: str) -> Optional[str]:
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(name)
        return name
    except Exception:
        return None


def chosen_timezone(value) -> Optional[str]:
    """The admin's own choice: a valid IANA name that is not the UTC default."""
    name = (value or "").strip() if isinstance(value, str) else ""
    if name.upper() in _UTC_DEFAULTS:
        return None
    return _valid(name)


def country_timezone(country_code, state=None) -> Optional[str]:
    code = (country_code or "").strip().upper()
    if not code:
        return None
    if code in STATE_ZONE:
        key = (state or "").strip().lower()
        for st, zone in STATE_ZONE[code].items():
            if st.lower() == key and key:
                return _valid(zone)
        return None
    if code in MULTI_ZONE:
        return None
    return _valid(MAIN_ZONE.get(code, "")) if code in MAIN_ZONE else None


def resolve_org_timezone(db, organization_id) -> Optional[str]:
    from app.modules.organizations.models import Organization
    org = db.get(Organization, organization_id) if organization_id else None
    if org is None:
        return None
    zone = chosen_timezone(getattr(org, "timezone", None))
    if zone:
        return zone
    try:
        from app.modules.billing.jurisdiction_entitlement import _effective_org_country
        country = _effective_org_country(db, organization_id)
    except Exception:
        country = None
    return country_timezone(country, getattr(org, "state", None))
