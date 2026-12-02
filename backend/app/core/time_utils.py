"""Shared time helpers.

API timestamps are naive UTC by convention. Outbound API timestamps should be
explicit UTC with a trailing Z so clients never parse them as local time.
"""

from datetime import datetime, timezone
from typing import Optional


def utc_iso_z(ts: Optional[datetime]) -> Optional[str]:
    """UTC timestamp with an explicit Z (naive values are UTC by convention)."""
    if ts is None:
        return None
    if ts.tzinfo is not None:
        ts = ts.astimezone(timezone.utc).replace(tzinfo=None)
    return ts.replace(microsecond=0).isoformat() + "Z"
