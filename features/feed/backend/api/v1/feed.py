"""Feed and events — API spec §6.4, §6.5, §F4, §F5.

Two ranking paths, one response shape:

- taste vector present → cosine retrieval to 200 candidates, deterministic
  re-score, top 20, per-deal `why_for_you`
- taste vector null → popularity fallback, `why_for_you: null`,
  `needs_onboarding: true`

Both are non-empty whenever any published deal exists, which is what makes
"skippable onboarding" and "immediately receive a non-empty feed" compatible.

Status: contract-complete, behaviour pending (Week 3).
"""

from __future__ import annotations

from fastapi import APIRouter, status

from backend.app.core.errors import responses
from backend.app.core.pagination import DEFAULT_LIMIT, Cursor, Limit
from features.feed.backend.fixtures import example_feed_deal
from features.feed.backend.schemas import EventsRequest, EventsResponse, FeedResponse

router = APIRouter(prefix="/v1", tags=["feed"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


@router.get(
    "/feed",
    response_model=FeedResponse,
    summary="Personalized or fallback feed",
    description=(
        "Distinguishes four client states without ambiguity: loading is the "
        "client's own concern; `deals: []` with `needs_onboarding: false` means "
        "nothing exists yet; a populated list with `needs_onboarding: true` means "
        "the fallback path ran; anything else is a 4xx/5xx with an error code.\n\n"
        "`personalization` is an enum rather than a boolean so v1 can add "
        "`learned_ranker` without breaking clients.\n\n"
        "Rate limit: 120 / min / user."
    ),
    responses=responses(401, 422, 429),
    openapi_extra=CONTRACT_ONLY,
)
def get_feed(cursor: Cursor = None, limit: Limit = DEFAULT_LIMIT) -> FeedResponse:
    return FeedResponse(
        personalization="taste_vector",
        needs_onboarding=False,
        deals=[example_feed_deal()],
        next_cursor=None,
    )


@router.post(
    "/events",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=EventsResponse,
    summary="Record behavioural signals",
    description=(
        "Batch up to 20. `client_event_id` is unique per user, so a client retry "
        "collides in the database instead of double-counting — no server-side "
        "dedupe logic to get wrong.\n\n"
        "`hide` takes effect on the next feed request; the taste-vector nudge from "
        "the same event is batched into the nightly job. Two mechanisms, deliberately.\n\n"
        "Rate limit: 600 / hour / user."
    ),
    responses=responses(401, 403, 422, 429),
    openapi_extra=CONTRACT_ONLY,
)
def record_events(payload: EventsRequest) -> EventsResponse:
    return EventsResponse(accepted=len(payload.events), rejected=[])
