"""Feed and event schemas — API spec §6.4 and §6.5.

`FeedDeal` is a projection of the canonical deal (§3), not a second definition of
it: merchant, price and stats are imported from `features.deals.backend.schemas`
so the two shapes cannot drift.

The projection is deliberately a superset of the §6.4 example, because
`frontend/app/feed/_lib/types.ts` already reads four fields the example
abbreviates away: `stats.hides`, `stats.opens`, `viewer_state.hidden` and
`viewer_state.opened_at`. `viewer_state.hidden` is load-bearing regardless — §F4
filters hidden deals on the very next request, so the client needs to know.

Fields the feed deliberately omits: `fingerprint`, `source`, `extraction`,
`review`, `duplicate_of_deal_id` (internal), and `price.historic_low` (§6.4 — no
price history exists in MVP, so the field is absent rather than null, to keep the
mock's "vs historic low" badge from looking buildable).
"""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from backend.app.core.wire import DecimalStr, Timestamp
from backend.app.db.enums import AvailabilityKind, DealStatus, EventAction, ShippingKind
from features.deals.backend.schemas import DealMerchant, DealStats

#: An enum, not a boolean, so v1 can add "learned_ranker" without a breaking change.
#: `similar_users` is the cold-start path: no taste profile yet, ranked by what
#: people with overlapping saves also saved.
Personalization = Literal[
    "taste_vector", "fallback_popular", "taste_vector_collab", "similar_users"
]

#: Where the taste profile came from. Separate from `personalization` — which
#: describes the ranking that ran — because the same ranking can rest on
#: answers the user gave or on behaviour we inferred, and the UI should be able
#: to say which without decoding an enum that grows combinatorially.
ProfileType = Literal["explicit", "implicit", "none"]


class SimilarUserOut(BaseModel):
    """Returned by GET /v1/users/me/similar and included in feed for social proof.

    Privacy: only display_name + overlap, never email or raw vector.
    """

    user_id: uuid.UUID
    display_name: str = Field(examples=["Alex"])
    similarity: float = Field(ge=0, le=1, examples=[0.82])
    shared_categories: list[str] = Field(default_factory=list)
    shared_brands: list[str] = Field(default_factory=list)
    shared_merchants: list[str] = Field(default_factory=list)
    taste_overlap: float = Field(ge=0, le=1)
    behavioral_overlap: float = Field(ge=0, le=1)
    saved_count: int = Field(ge=0)


class CollabDealOut(BaseModel):
    deal_id: uuid.UUID
    save_count: int
    voter_count: int
    similar_user_ids: list[uuid.UUID] = Field(default_factory=list)


class CollabWhyExtension(BaseModel):
    similar_save_count: int = Field(default=0)
    similar_user_display_names: list[str] = Field(default_factory=list)


class FeedPrice(BaseModel):
    """`historic_low` is absent by design — see the module docstring."""

    current: DecimalStr
    currency: str = "USD"
    list: DecimalStr | None = None
    discount_pct: int | None = Field(default=None, ge=0, le=100)
    shipping: ShippingKind = ShippingKind.UNKNOWN
    coupon_code: str | None = None


class WhyForYou(BaseModel):
    """Per deal, never per page — every card shows its own explanation.

    `display` is rendered server-side and shown verbatim. Building the string
    here is how we guarantee no "cosine top-200" ever reaches the DOM (§8.5).
    """

    matched_categories: list[str] = Field(default_factory=list)
    matched_attributes: list[str] = Field(default_factory=list)
    matched_brand: str | None = None
    budget_match: bool = False
    display: str = Field(examples=["Electronics · TV · OLED · Under $1,500"])
    # Collab extension — optional, only when deal was saved by similar users
    similar_save_count: int | None = Field(
        default=None, description="How many similar users saved this"
    )
    similar_user_names: list[str] = Field(
        default_factory=list, description="Anonymized display names for social proof"
    )
    matched_alerts: list[str] = Field(
        default_factory=list,
        description=(
            "The user's own wording for each active alert this deal satisfies, "
            "sanitized. Empty when the deal matched no alert."
        ),
    )
    saved_pin: bool = Field(
        default=False,
        description="This deal is in the viewer's favourites and is pinned to the top.",
    )


class ViewerState(BaseModel):
    """Included so the UI renders save/vote/hide state without a second request."""

    saved: bool = False
    voted: bool = False
    hidden: bool = False
    opened_at: Timestamp | None = None


class FeedDeal(BaseModel):
    schema_version: Literal[1] = 1
    deal_id: uuid.UUID
    canonical_url: str
    status: DealStatus
    title: str
    description: str | None = None
    brand: str | None = None

    image_url: str | None = None
    image_width: int | None = None
    image_height: int | None = None

    merchant: DealMerchant
    category: str
    attributes: list[str] = Field(default_factory=list)
    price: FeedPrice
    availability: AvailabilityKind = AvailabilityKind.UNKNOWN

    expires_at: Timestamp | None = None
    show_expiry: bool = Field(
        default=False,
        description=(
            "Server-computed: expires_at is set AND expiry_confidence >= 0.7. "
            "When false, never show a guessed date as fact."
        ),
    )

    stats: DealStats = Field(default_factory=DealStats)
    viewer_state: ViewerState = Field(default_factory=ViewerState)
    why_for_you: WhyForYou | None = Field(
        default=None,
        description=(
            "Null only when there is nothing true to say: the fallback_popular "
            "path with no favourite and no alert match. A saved deal or an "
            "alert match is explained even without a taste profile."
        ),
    )
    published_at: Timestamp | None = None


class FeedResponse(BaseModel):
    """Both paths are non-empty whenever any published deal exists. That is the
    resolution of the P0-2 contradiction: skippable onboarding and "immediately
    receive a non-empty feed" are only compatible if the fallback path exists."""

    personalization: Personalization
    profile_type: ProfileType = Field(
        default="none",
        description=(
            "explicit = the user answered onboarding; implicit = derived from "
            "what they engaged with; none = not enough signal yet. Lets the UI "
            "offer onboarding to an implicit user without nagging one who "
            "already answered."
        ),
    )
    signal_count: int = Field(
        default=0,
        description="Engagement events behind an implicit profile; 0 otherwise.",
    )
    needs_onboarding: bool
    deals: list[FeedDeal]
    next_cursor: str | None = None
    # Collab extension — present only when personalized
    similar_users: list[SimilarUserOut] = Field(
        default_factory=list,
        description="Top similar users by taste Jaccard + behavioral overlap",
    )
    collab_deals: list[CollabDealOut] = Field(
        default_factory=list,
        description="Deals saved by similar users not yet seen by current user",
    )


# --------------------------------------------------------------------------- #
# §6.5 Events
# --------------------------------------------------------------------------- #

MAX_EVENTS_PER_BATCH = 20


class BehavioralEventIn(BaseModel):
    client_event_id: str = Field(
        max_length=128,
        description="Client-generated and stable across retries — this is the idempotency key.",
    )
    deal_id: uuid.UUID
    action: EventAction
    occurred_at: Timestamp


class EventsRequest(BaseModel):
    events: list[BehavioralEventIn] = Field(
        min_length=1, max_length=MAX_EVENTS_PER_BATCH
    )


class RejectedEvent(BaseModel):
    client_event_id: str
    reason: str


class EventsResponse(BaseModel):
    """Partial success is normal: one bad event never fails the batch, because a
    client that has already discarded its queue cannot retry usefully."""

    accepted: int
    rejected: list[RejectedEvent] = Field(default_factory=list)
