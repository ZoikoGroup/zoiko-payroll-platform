"""Deterministic Stripe idempotency keys.

Every mutating Stripe call in the billing module passes one of these so a
double-click, a client retry or a replayed request cannot create a second
product/price/session/refund/credit note. Keys are a hash of the *intent*
(what is being done to which object), never random: a random key defeats the
purpose because every retry would look like a new request.

Operations that can legitimately repeat later (change plan A->B->A, a second
refund on the same invoice) fold in either a ``request_id`` supplied by the
caller (one per dialog open) or a state counter / short time bucket, so the
repeat is a new request but a burst of duplicates collapses into one.
"""

from __future__ import annotations

import hashlib
import time
from typing import Optional


def time_bucket(minutes: int = 2, *, now: Optional[float] = None) -> int:
    """Integer id of the current ``minutes``-wide window."""
    return int((now if now is not None else time.time()) // (minutes * 60))


def idem_key(scope: str, *parts: object, request_id: Optional[str] = None) -> str:
    """``zp:<scope>:<sha256-prefix>`` — stable for identical intent.

    A caller-supplied ``request_id`` replaces nothing: it is added to the hash,
    so the same dialog submitted twice collapses while a new dialog differs.
    """
    material = "|".join(str(p) for p in parts)
    if request_id:
        material += f"|rid={request_id}"
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:40]
    return f"zp:{scope}:{digest}"
