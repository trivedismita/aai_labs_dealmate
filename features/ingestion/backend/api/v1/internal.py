"""RSS ingestion — API spec §6.8 and §F2.

The endpoint Madhuri's scheduler calls. Polling is a no-op inside the feed's TTL
window: honouring each feed's declared `<ttl>` is a locked requirement of the
ingestion policy, and enforcing it server-side means a misconfigured cron cannot
violate it.

Key difference from the user-submit flow: there is no human in the loop.
RSS-sourced deals with `overall_confidence >= 0.85` auto-publish; anything below
sits in `needs_review` as a shared queue.

Status: contract-complete, behaviour pending (Week 3).
"""

from __future__ import annotations

from fastapi import APIRouter

from backend.app.core.errors import responses
from features.ingestion.backend.schemas import RssPollResult

router = APIRouter(prefix="/internal/ingest", tags=["internal"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


@router.post(
    "/rss/{feed_id}/poll",
    response_model=RssPollResult,
    summary="Poll one RSS feed",
    description=(
        "Skips silently when `now < last_polled_at + ttl_minutes`, returning "
        "`polled: false`. Issues a conditional GET with the stored ETag / "
        "Last-Modified. Malformed XML is logged and counted, never fatal — one bad "
        "feed must not stop the others.\n\n"
        "robots.txt is honoured before any page fetch, requests are rate-limited "
        "per domain, and the User-Agent identifies the bot with a contact URL."
    ),
    responses=responses(404),
    openapi_extra=CONTRACT_ONLY,
)
def poll_rss_feed(feed_id: str) -> RssPollResult:
    return RssPollResult(polled=False)
