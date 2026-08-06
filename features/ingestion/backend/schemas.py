"""RSS poll result — API spec §6.8 and §F2.

The counters are the interface contract with Madhuri's scheduler: every item a
poll saw is accounted for in exactly one bucket, so a feed that silently stops
producing deals is visible as a shift between buckets rather than as silence.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class RssPollResult(BaseModel):
    polled: bool = Field(
        description="False when the TTL window has not elapsed — a compliance no-op, not an error"
    )
    not_modified: bool = Field(
        default=False, description="True when the conditional GET returned 304"
    )
    items_seen: int = 0
    skipped_guid: int = Field(default=0, description="<guid> already processed for this feed")
    skipped_merchant: int = Field(default=0, description="Merchant not in the allowlist")
    skipped_existing_url: int = Field(default=0, description="canonical_url already stored")
    enqueued: int = Field(default=0, description="New deals created and queued for extraction")
    errors: list[str] = Field(default_factory=list)
