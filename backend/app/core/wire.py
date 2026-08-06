"""Shared wire-format primitives.

API spec §6.0 conventions, enforced once here so no feature re-implements them:

- money is a decimal string, never a float — `"1296.99"`, not `1296.99`
- timestamps are RFC3339 UTC with a `Z` suffix, never an offset
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from pydantic import Field, PlainSerializer

# Money on the wire. Non-negative, at most 2 decimal places (§3.1).
DecimalStr = Annotated[
    str,
    Field(pattern=r"^\d+(\.\d{1,2})?$", examples=["1296.99"]),
]

# SHA-256 hex, the dedupe fingerprint (§3.6).
Sha256Hex = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]

Confidence = Annotated[float, Field(ge=0.0, le=1.0)]


def rfc3339(value: datetime) -> str:
    """Render a datetime as RFC3339 UTC with a Z suffix.

    Naive datetimes are treated as UTC — every timestamp we store is timestamptz
    in UTC (DB schema §1), so a naive value can only come from a test fixture.
    """
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


Timestamp = Annotated[
    datetime,
    PlainSerializer(rfc3339, return_type=str, when_used="json"),
    Field(examples=["2026-08-04T14:22:11Z"]),
]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
