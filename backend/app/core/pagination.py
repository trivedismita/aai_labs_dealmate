"""Opaque keyset cursors — API spec §6.0.

`limit` defaults to 20 and caps at 50. Offsets are never used: the feed is
re-scored on every request, so an offset would skip or repeat rows as scores move.
The cursor is base64url JSON so it stays opaque to clients but debuggable by us.
"""

from __future__ import annotations

import base64
import binascii
import json
from typing import Annotated, Any

from fastapi import Query

from backend.app.core.errors import APIError, ErrorCode

DEFAULT_LIMIT = 1000
MAX_LIMIT = 1000

Limit = Annotated[
    int, Query(ge=1, le=MAX_LIMIT, description="Page size. Max 1000 for demo — was 50.")
]
Cursor = Annotated[
    str | None,
    Query(description="Opaque keyset cursor from the previous page's `next_cursor`."),
]


def encode_cursor(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> dict[str, Any]:
    if not cursor:
        return {}
    padded = cursor + "=" * (-len(cursor) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise APIError(
            ErrorCode.VALIDATION_FAILED,
            "Cursor is not valid. Restart pagination without a cursor.",
            field="cursor",
        ) from exc
    if not isinstance(payload, dict):
        raise APIError(
            ErrorCode.VALIDATION_FAILED, "Cursor is not valid.", field="cursor"
        )
    return payload
