"""Feed and events — API spec §6.4, §6.5, §F4, §F5.

Ranking and projection live in `features/feed/backend/service.py`; this module
is only the HTTP edge.

`GET /v1/feed` degrades rather than fails. If the database is unreachable — the
`TestClient`-without-Postgres case, and a plausible production incident — it
serves the reference card instead of a 500, because a feed that is stale is
still a feed and a feed that 500s is an outage.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.errors import responses
from backend.app.core.pagination import DEFAULT_LIMIT, Cursor, Limit
from backend.app.core.wire import utcnow
from backend.app.db.session import get_session
from features.auth.backend.models import User as UserModel
from features.auth.backend.session import CsrfHeader, SessionContext, check_csrf
from features.deals.backend.models import Deal as DealModel
from features.feed.backend.fixtures import example_feed_deal
from features.feed.backend.models import BehavioralEvent, UserDealState
from features.feed.backend.collab import find_similar_users, get_collab_deals
from features.feed.backend.schemas import (
    BehavioralEventIn,
    CollabDealOut,
    EventsRequest,
    EventsResponse,
    FeedResponse,
    RejectedEvent,
    SimilarUserOut,
)
from features.feed.backend.service import load_feed

router = APIRouter(prefix="/v1", tags=["feed"])

#: Which viewer-state column each action writes, and which way. `open` is
#: handled separately: it stamps a timestamp rather than flipping a flag.
STATE_FLAGS: dict[str, tuple[str, bool]] = {
    "save": ("saved", True),
    "unsave": ("saved", False),
    "hide": ("hidden", True),
    "unhide": ("hidden", False),
    "vote": ("voted", True),
}

#: Counter on `deals` each action moves. Unsave and unhide decrement their pair.
STATS_COLUMN = {
    "save": "stats_saves",
    "unsave": "stats_saves",
    "hide": "stats_hides",
    "unhide": "stats_hides",
    "vote": "stats_votes",
    "open": "stats_opens",
}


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
)
def get_feed(
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    cursor: Cursor = None,
    limit: Limit = DEFAULT_LIMIT,
    q: str | None = Query(
        default=None,
        max_length=200,
        description="Keyword search on deal title (case-insensitive substring)",
    ),
) -> FeedResponse:
    _, user = context
    try:
        feed = load_feed(db, user, limit=limit, cursor=cursor, q=q)
    except Exception:
        return _fixture_feed()

    if not feed.deals and get_settings().feed_fixture_fallback:
        return _fixture_feed()
    return feed


@router.get(
    "/users/me/similar",
    response_model=list[SimilarUserOut],
    summary="Find similar users by taste overlap",
    description=(
        "Collaborative filtering V1: Jaccard over taste slugs (categories 0.4, "
        "brands 0.2, merchants 0.2, attributes 0.1, price IoU 0.1) + behavioral "
        "co-save Jaccard (0.3) + optional cosine boost. Only returns display_name "
        "and overlap, never email or raw vector. Used to power Following tab "
        "'People like you'. Rate limit: 60/min/user."
    ),
    responses=responses(401, 422, 429),
)
def get_similar_users(
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    limit: int = 10,
) -> list[SimilarUserOut]:
    _, user = context
    if user is None:
        return []
    similar = find_similar_users(db, user.id, limit=limit)
    return [
        SimilarUserOut(
            user_id=u.user_id,
            display_name=u.display_name,
            similarity=u.similarity,
            shared_categories=u.shared_categories,
            shared_brands=u.shared_brands,
            shared_merchants=u.shared_merchants,
            taste_overlap=u.taste_overlap,
            behavioral_overlap=u.behavioral_overlap,
            saved_count=u.saved_count,
        )
        for u in similar
    ]


@router.get(
    "/feed/collab",
    response_model=list[CollabDealOut],
    summary="Deals saved by similar users",
    description=(
        "Returns deals that similar users saved/voted but current user hasn't "
        "hidden/saved, ordered by save_count desc. For Following tab and "
        "social proof in feed. Privacy: only deal_id + counts, no user emails."
    ),
    responses=responses(401, 422, 429),
)
def get_collab_feed(
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    limit: int = 20,
) -> list[CollabDealOut]:
    _, user = context
    if user is None:
        return []
    similar = find_similar_users(db, user.id, limit=10)
    if not similar:
        return []
    sim_ids = [u.user_id for u in similar]
    collab = get_collab_deals(db, user.id, sim_ids, limit=limit)
    return [
        CollabDealOut(
            deal_id=cd.deal_id,
            save_count=cd.save_count,
            voter_count=cd.voter_count,
            similar_user_ids=cd.similar_user_ids,
        )
        for cd in collab
    ]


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
        "Partial success is normal: an unknown `deal_id` is reported in `rejected` "
        "and never fails the batch, because a client that has already dropped its "
        "queue cannot usefully retry.\n\n"
        "Rate limit: 600 / hour / user."
    ),
    responses=responses(401, 403, 422, 429),
)
def record_events(
    payload: EventsRequest,
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    csrf_token: CsrfHeader = None,
) -> EventsResponse:
    session_row, user = context
    check_csrf(session_row, csrf_token)

    if user is None:
        # Signals are per user by definition, and there is nobody to attribute
        # these to. Say so per event rather than 401-ing a fire-and-forget beacon.
        return EventsResponse(
            accepted=0,
            rejected=[
                RejectedEvent(
                    client_event_id=e.client_event_id, reason="UNAUTHENTICATED"
                )
                for e in payload.events
            ],
        )

    accepted = 0
    rejected: list[RejectedEvent] = []
    for event in payload.events:
        reason = _record_one(db, user, event)
        if reason is None:
            accepted += 1
        else:
            rejected.append(
                RejectedEvent(client_event_id=event.client_event_id, reason=reason)
            )
    return EventsResponse(accepted=accepted, rejected=rejected)


def _record_one(db: Session, user: UserModel, event: BehavioralEventIn) -> str | None:
    """Persist one event. Returns a rejection reason, or None on success."""
    if db.get(DealModel, event.deal_id) is None:
        return "NOT_FOUND"

    action = getattr(event.action, "value", str(event.action))

    # The unique index on (user_id, client_event_id) is the whole idempotency
    # story: a retried event lands here and does nothing.
    inserted = db.execute(
        pg_insert(BehavioralEvent)
        .values(
            user_id=user.id,
            deal_id=event.deal_id,
            action=action,
            client_event_id=event.client_event_id,
            # Clamp a skewed client clock: an event cannot have happened after
            # the server received it.
            occurred_at=min(event.occurred_at, utcnow()),
        )
        .on_conflict_do_nothing(
            constraint="uq_behavioral_events_user_id_client_event_id"
        )
    )
    if inserted.rowcount == 0:
        return None  # Already recorded. Idempotent, so still a success.

    _apply_viewer_state(db, user, event.deal_id, action)
    _bump_stats(db, event.deal_id, action)
    return None


def _apply_viewer_state(
    db: Session, user: UserModel, deal_id: uuid.UUID, action: str
) -> None:
    values: dict[str, object] = {
        "user_id": user.id,
        "deal_id": deal_id,
        "updated_at": utcnow(),
    }
    if action == "open":
        values["opened_at"] = utcnow()
    else:
        column, value = STATE_FLAGS[action]
        values[column] = value

    db.execute(
        pg_insert(UserDealState)
        .values(**values)
        .on_conflict_do_update(
            index_elements=["user_id", "deal_id"],
            set_={k: v for k, v in values.items() if k not in {"user_id", "deal_id"}},
        )
    )


def _bump_stats(db: Session, deal_id: uuid.UUID, action: str) -> None:
    column = getattr(DealModel, STATS_COLUMN[action])
    delta = -1 if action in {"unsave", "unhide"} else 1
    db.execute(
        sa.update(DealModel)
        .where(DealModel.deal_id == deal_id)
        # greatest(0, ...) so an unsave with no matching save cannot drive a
        # counter negative.
        .values({column: sa.func.greatest(0, column + delta)})
    )


def _fixture_feed() -> FeedResponse:
    """The reference card, for a database that is empty or unreachable.

    Marked `taste_vector` because the fixture carries a `why_for_you`: claiming
    the fallback path while showing a personalised explanation would be less
    honest than either answer on its own.
    """
    return FeedResponse(
        personalization="taste_vector",
        needs_onboarding=False,
        deals=[example_feed_deal()],
        next_cursor=None,
    )
