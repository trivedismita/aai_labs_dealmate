"""Declared rate-limit policy — API spec §6.0.

The limits are declared here and documented on each route's 429 response so the
contract is public from day one. Enforcement is Week 4 hardening; nothing in this
module rejects a request yet.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RateLimit:
    limit: int
    per: str
    scope: str
    note: str = ""

    def describe(self) -> str:
        base = f"{self.limit} / {self.per} / {self.scope}"
        return f"{base} — {self.note}" if self.note else base


POLICY: dict[str, RateLimit] = {
    "POST /v1/users": RateLimit(5, "min", "IP"),
    "POST /v1/auth/login": RateLimit(10, "min", "IP", "exponential backoff after 5 failures"),
    "POST /v1/deals": RateLimit(20, "hour", "user"),
    "POST /v1/alerts/parse": RateLimit(30, "hour", "user", "LLM cost"),
    "POST /v1/events": RateLimit(600, "hour", "user"),
    "GET /v1/feed": RateLimit(120, "min", "user"),
    "outbound page fetch": RateLimit(1, "2s", "merchant domain"),
}
