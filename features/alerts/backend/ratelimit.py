"""In-memory rate limiting for alerts parse — API spec §6.6.

Policy: 30 / hour / user (LLM cost). Enforced in-memory as Week 1 parity.
Week 4 hardening would move to Redis.

Keying: per user_id when authenticated, else per IP (X-Forwarded-For first value
fallback to request.client.host). Sliding window with deque.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Deque, Dict

from fastapi import Request

from backend.app.core.errors import APIError, ErrorCode

MAX_PARSE_PER_HOUR = 30
WINDOW_SECONDS = 3600

_buckets: Dict[str, Deque[float]] = {}
_lock = threading.Lock()


def _reset_parse_buckets_for_tests() -> None:
    with _lock:
        _buckets.clear()


def _key_for(request: Request, user_id: str | None) -> str:
    if user_id:
        return f"user:{user_id}"
    # Try X-Forwarded-For then client host
    xff = request.headers.get("x-forwarded-for") or request.headers.get(
        "X-Forwarded-For"
    )
    if xff:
        # first IP in list
        ip = xff.split(",")[0].strip()
        if ip:
            return f"ip:{ip}"
    client = getattr(request, "client", None)
    if client and getattr(client, "host", None):
        return f"ip:{client.host}"
    return "ip:unknown"


def enforce_parse_rate_limit(request: Request, user_id: str | None = None) -> None:
    now = time.time()
    key = _key_for(request, user_id)
    with _lock:
        dq = _buckets.get(key)
        if dq is None:
            dq = deque()
            _buckets[key] = dq
        # evict old
        while dq and dq[0] <= now - WINDOW_SECONDS:
            dq.popleft()
        if len(dq) >= MAX_PARSE_PER_HOUR:
            # compute retry-after as time until oldest entry expires
            retry_after = int((dq[0] + WINDOW_SECONDS) - now) + 1
            raise APIError(
                ErrorCode.RATE_LIMITED,
                f"Rate limit exceeded: {MAX_PARSE_PER_HOUR} / hour. Try again in {retry_after}s.",
            )
        dq.append(now)
