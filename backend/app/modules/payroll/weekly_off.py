"""The weekend of each country, used when the Payroll Policy sets no weekly off days.

One table for the payroll attendance check, the attendance grid and the Attendance page (sent to it on the
active policy as weeklyOffDefaults), so the page never marks a different month than payroll expects.
Days are Python weekday numbers: Monday = 0 ... Sunday = 6.
"""
from typing import Dict, List, Optional

DEFAULT_WEEKLY_OFF_DAYS = (5, 6)                    # Saturday, Sunday
COUNTRY_WEEKLY_OFF_DAYS = {"SA": (4, 5)}            # Saudi Arabia: Friday, Saturday


def default_weekly_off_days(country: Optional[str]) -> List[int]:
    """The weekend of a country: its own when listed above, else Saturday and Sunday."""
    return list(COUNTRY_WEEKLY_OFF_DAYS.get((country or "").strip().upper(), DEFAULT_WEEKLY_OFF_DAYS))


def weekly_off_defaults() -> Dict[str, object]:
    """{"default": [5, 6], "byCountry": {"SA": [4, 5]}} for the Attendance page."""
    return {"default": list(DEFAULT_WEEKLY_OFF_DAYS),
            "byCountry": {country: list(days) for country, days in COUNTRY_WEEKLY_OFF_DAYS.items()}}
