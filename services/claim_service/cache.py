"""
FaktCheckr – Claim Cache
In-memory cache with optional Redis backend for claim deduplication.
"""

import hashlib
import logging
import time
from typing import Any, Optional, Dict

logger = logging.getLogger("claim-service.cache")

# Try Redis; fall back to in-memory dict
try:
    import redis
    import os
    _redis_client = redis.Redis(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        password=os.getenv("REDIS_PASSWORD", "") or None,
        decode_responses=True,
        socket_connect_timeout=2,
    )
    _redis_client.ping()
    REDIS_AVAILABLE = True
    logger.info("Redis cache connected")
except Exception:
    REDIS_AVAILABLE = False
    logger.info("Redis unavailable – using in-memory cache")


class ClaimCache:
    """
    Simple TTL cache for extracted claims.
    Uses Redis when available, otherwise an in-memory dict.

    TODO (Tier 2): Add cache invalidation by topic/tag
    """

    DEFAULT_TTL = 3600  # 1 hour
    MAX_IN_MEMORY = 1000  # max entries before eviction

    def __init__(self):
        self._store: Dict[str, Dict] = {}  # in-memory fallback

    def _make_key(self, text: str) -> str:
        return "faktcheckr:claim:" + hashlib.sha256(text.strip().lower().encode()).hexdigest()

    def get(self, text: str) -> Optional[Dict]:
        key = self._make_key(text)
        if REDIS_AVAILABLE:
            import json
            val = _redis_client.get(key)
            if val:
                return json.loads(val)
            return None
        else:
            entry = self._store.get(key)
            if entry and (time.time() - entry["_ts"] < self.DEFAULT_TTL):
                return entry["data"]
            return None

    def set(self, text: str, data: Dict, ttl: int = DEFAULT_TTL) -> None:
        key = self._make_key(text)
        if REDIS_AVAILABLE:
            import json
            _redis_client.setex(key, ttl, json.dumps(data, default=str))
        else:
            # Evict oldest if at capacity
            if len(self._store) >= self.MAX_IN_MEMORY:
                oldest = min(self._store, key=lambda k: self._store[k]["_ts"])
                del self._store[oldest]
            self._store[key] = {"data": data, "_ts": time.time()}

    def delete(self, text: str) -> None:
        key = self._make_key(text)
        if REDIS_AVAILABLE:
            _redis_client.delete(key)
        else:
            self._store.pop(key, None)

    def size(self) -> int:
        if REDIS_AVAILABLE:
            return _redis_client.dbsize()
        return len(self._store)
