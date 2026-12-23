"""
core/rate_limiter.py
--------------------
Shared rate limiter instance for the entire application.
Avoids circular imports by centralizing the limiter.

Counts live in Redis when REDIS_URL is set, so every uvicorn worker process
shares one count per client (in memory, N workers would each allow the full
limit). If Redis is unreachable the limiter falls back to in-memory counts
instead of failing the request.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings

_storage = {"storage_uri": settings.REDIS_URL, "in_memory_fallback_enabled": True} if settings.REDIS_URL else {}

limiter = Limiter(key_func=get_remote_address, default_limits=["200/hour", "60/minute"], **_storage)
