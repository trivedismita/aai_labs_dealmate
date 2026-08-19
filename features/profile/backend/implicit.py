"""Taste profiles derived from behaviour, for users who skipped onboarding.

Onboarding is skippable by design (§P0-2), and the fallback that makes it
skippable — rank by global popularity — treats every skipper as the same
person. That is the right answer for someone's first request and the wrong one
by their tenth: by then they have told us plenty, just not in words.

This module reads that behaviour and writes it into the same `taste_profiles`
shape onboarding produces. Everything downstream then works unchanged: `_score`
weighs the categories, pgvector recall gets a taste vector, and — the point of
the exercise — `find_similar_users` can finally see the user, because it only
considers people who have a profile row.

What counts, and for how much
-----------------------------
Weighted rather than counted, because the actions differ in how much they
commit the user:

    save   3.0   deliberate, revisitable, the strongest thing short of buying
    vote   2.0   an opinion, but a cheap one
    open   0.5   curiosity; included only because a brand-new user has nothing
                 else, and excluded from the §F5 vector nudge for the same
                 reason it is weak here

A `hide` subtracts, on the reasoning that dismissing a deal says as much about
taste as saving one, and a profile that ignores rejections keeps recommending
the thing the user keeps swatting away.

Why a threshold
---------------
`MIN_SIGNAL` exists so one curious click does not manufacture a confident
profile. Below it the user keeps the popularity feed, which is honest: we do
not know anything yet. Above it, a category has to clear `MIN_SHARE` of the
user's total weight to be included, so a single outlier open does not become a
declared interest sitting next to forty saves.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Session

from features.deals.backend.models import Deal
from features.feed.backend.models import BehavioralEvent

#: Action → how much a single occurrence contributes.
ACTION_WEIGHT: dict[str, float] = {
    "save": 3.0,
    "vote": 2.0,
    "open": 0.5,
    "hide": -2.0,
}

#: Total positive weight before we claim to know anything. Two saves, or one
#: save and two votes, or six opens.
MIN_SIGNAL = 6.0

#: A facet must carry this share of the user's total weight to be included.
#: Keeps a single stray open out of a profile built from dozens of saves.
MIN_SHARE = 0.15

#: Facets are capped so a heavy user's profile stays legible and the Jaccard in
#: collab.py keeps discriminating — a profile listing every category overlaps
#: everybody equally, which is the same as overlapping nobody.
MAX_CATEGORIES = 6
MAX_BRANDS = 8
MAX_MERCHANTS = 6
MAX_ATTRIBUTES = 8

#: How many events to read. Recent behaviour describes current taste; a year of
#: history describes who the user used to be.
MAX_EVENTS = 500


@dataclass
class DerivedTaste:
    """What behaviour says the user likes. Shaped like the onboarding answers."""

    categories: list[str] = field(default_factory=list)
    attributes: list[str] = field(default_factory=list)
    brands: list[str] = field(default_factory=list)
    merchants: list[str] = field(default_factory=list)
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    signal_count: int = 0
    total_weight: float = 0.0

    @property
    def is_usable(self) -> bool:
        """A profile with no categories and no merchants ranks nothing — the
        feed's own `personalized` test says so — so do not store one."""
        return bool(self.categories or self.merchants)


def derive_taste(db: Session, user_id: uuid.UUID) -> DerivedTaste | None:
    """Read `user_id`'s recent engagement and describe it as a taste profile.

    Returns None when there is not enough signal to say anything, which is a
    normal answer and not an error — the caller leaves the user on the
    popularity feed.
    """
    rows = db.execute(
        sa.select(
            BehavioralEvent.action,
            Deal.category_slug,
            Deal.brand_slug,
            Deal.merchant_id,
            Deal.attributes,
            Deal.price_current,
        )
        .join(Deal, Deal.deal_id == BehavioralEvent.deal_id)
        .where(BehavioralEvent.user_id == user_id)
        .order_by(BehavioralEvent.created_at.desc())
        .limit(MAX_EVENTS)
    ).all()

    if not rows:
        return None

    categories: dict[str, float] = defaultdict(float)
    brands: dict[str, float] = defaultdict(float)
    merchants: dict[str, float] = defaultdict(float)
    attributes: dict[str, float] = defaultdict(float)
    prices: list[tuple[Decimal, float]] = []
    positive_weight = 0.0
    signals = 0

    for action, category, brand, merchant, attrs, price in rows:
        weight = ACTION_WEIGHT.get(_action_name(action), 0.0)
        if weight == 0.0:
            continue
        signals += 1
        if weight > 0:
            positive_weight += weight

        if category:
            categories[category] += weight
            # The parent carries a share too: three different `electronics.*`
            # picks are evidence about electronics, which a leaf-only tally
            # cannot express.
            parent = category.split(".", maxsplit=1)[0]
            if parent != category:
                categories[parent] += weight * 0.5
        if brand:
            brands[brand] += weight
        if merchant:
            merchants[merchant] += weight
        for attribute in attrs or []:
            attributes[attribute] += weight
        if weight > 0 and price is not None:
            prices.append((price, weight))

    if positive_weight < MIN_SIGNAL:
        return None

    derived = DerivedTaste(
        categories=_top(categories, positive_weight, MAX_CATEGORIES),
        brands=_top(brands, positive_weight, MAX_BRANDS),
        merchants=_top(merchants, positive_weight, MAX_MERCHANTS),
        attributes=_top(attributes, positive_weight, MAX_ATTRIBUTES),
        signal_count=signals,
        total_weight=round(positive_weight, 2),
    )
    derived.price_min, derived.price_max = _price_band(prices)
    return derived if derived.is_usable else None


def _action_name(action) -> str:
    """`action` arrives as the enum on the ORM path and as a str on others."""
    return getattr(action, "value", str(action))


def _top(weights: dict[str, float], total: float, cap: int) -> list[str]:
    """Facets clearing MIN_SHARE, heaviest first, capped."""
    if total <= 0:
        return []
    ranked = sorted(
        ((slug, w) for slug, w in weights.items() if w > 0 and w / total >= MIN_SHARE),
        key=lambda pair: (-pair[1], pair[0]),
    )
    return [slug for slug, _ in ranked[:cap]]


def _price_band(prices: list[tuple[Decimal, float]]) -> tuple[Decimal | None, Decimal | None]:
    """A band around what the user engages with, not its full extent.

    The weighted interquartile range, then widened. Min-max would let one
    aspirational click on a $9,000 television stretch the band until it stops
    excluding anything — and so would the 10th-90th percentile at these sample
    sizes, because the 90th percentile of seven points *is* the outlier. The
    quartiles are the standard answer to exactly that, and the ±20% widening
    afterwards keeps the band a preference rather than a filter that would
    exclude the very deals it was derived from.

    Advisory either way: `_score` rewards being inside it and penalises being
    over `price_max`; nothing is filtered out on price alone.
    """
    if len(prices) < 3:
        return None, None

    ordered = sorted(prices, key=lambda pair: pair[0])
    total = sum(weight for _, weight in ordered)
    if total <= 0:
        return None, None

    def percentile(target: float) -> Decimal:
        seen = 0.0
        for price, weight in ordered:
            seen += weight
            if seen >= total * target:
                return price
        return ordered[-1][0]

    low, high = percentile(0.25), percentile(0.75)
    # Widened 20% so the band is a preference rather than a filter that excludes
    # the very deals it was derived from.
    low = (low * Decimal("0.8")).quantize(Decimal("0.01"))
    high = (high * Decimal("1.2")).quantize(Decimal("0.01"))
    if high <= low:
        return None, None
    return low, high
