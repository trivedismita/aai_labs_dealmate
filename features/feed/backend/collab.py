"""Collaborative filtering — similar user taste + deal recommendation.

Extends the overlap scorer in `service.py` with people-based signals:

- taste Jaccard (categories/brands/merchants/attributes + price range)
- behavioral Jaccard (co-saved deals)
- optional cosine on L2-normalized taste_vector (hash placeholder carries no signal today,
  but we keep it for when Kimi K3 embeddings land — §11 Q3)

Two users with similar taste prefs get their saved/voted deals recommended to each other.
Privacy: we never expose other users' raw taste or email, only aggregated counts and display_name.

Formula
-------
similarity = 0.7 * taste_jaccard + 0.3 * behavioral_jaccard + 0.05 * cosine_boost

taste_jaccard = 0.4*cat + 0.2*brand + 0.2*merchant + 0.1*attr + 0.1*price_iou
(+0.05 bonus if budget_preference matches)

Behavioral: Jaccard of saved deal_ids (from user_deal_states where saved=true)

Cosine boost only if both taste_vector present and dot > 0.5 (hash vectors random → ~0, so ignored today).

Usage
-----
- find_similar_users(db, current_user_id, limit=10) → list[SimilarUser]
- get_collab_deals(db, current_user_id, similar_user_ids, limit=20) → list[CollabDeal]
- collab_boost_map → dict[deal_id, boost_score] for blending into feed ranking

The feed service now does: final_score = explicit_overlap_score + W_COLLAB * log(1+similar_save_count)
"""

from __future__ import annotations

import math
import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

import sqlalchemy as sa
from sqlalchemy.orm import Session

from backend.app.db.base import Base
from features.auth.backend.models import User as UserModel
from features.feed.backend.models import UserDealState
from features.profile.backend.models import TasteProfile

# Tunables
W_COLLAB = 2.0  # boost weight in final feed score
MAX_USERS_SCANNED = 500  # bound for MVP, avoids O(N^2) over whole table
DEFAULT_SIMILAR_LIMIT = 10
DEFAULT_COLLAB_DEALS_LIMIT = 20


@dataclass
class SimilarUser:
    user_id: uuid.UUID
    display_name: str
    similarity: float
    shared_categories: list[str]
    shared_brands: list[str]
    shared_merchants: list[str]
    taste_overlap: float
    behavioral_overlap: float
    saved_count: int  # total saves by that user (social proof)


@dataclass
class CollabDeal:
    deal_id: uuid.UUID
    save_count: int  # how many similar users saved it
    voter_count: int
    similar_user_ids: list[uuid.UUID]


def _jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    set_a = set(x.lower() for x in a or [])
    set_b = set(x.lower() for x in b or [])
    if not set_a and not set_b:
        return 0.0
    inter = len(set_a & set_b)
    union = len(set_a | set_b)
    return inter / union if union else 0.0


def _intersection(a: Iterable[str], b: Iterable[str]) -> list[str]:
    set_a = set(x.lower() for x in a or [])
    set_b = set(x.lower() for x in b or [])
    # preserve original casing from first list where possible? lower for simplicity
    return sorted(list(set_a & set_b))


def _price_iou(
    min_a: Decimal | None,
    max_a: Decimal | None,
    min_b: Decimal | None,
    max_b: Decimal | None,
) -> float:
    # Both have no price pref → considered similar (both "no budget")
    if min_a is None and max_a is None and min_b is None and max_b is None:
        return 1.0
    # One side has no pref → no signal
    if (min_a is None and max_a is None) or (min_b is None and max_b is None):
        return 0.0

    # Normalize None to 0 / inf
    lo_a = float(min_a) if min_a is not None else 0.0
    hi_a = float(max_a) if max_a is not None else 10000.0
    lo_b = float(min_b) if min_b is not None else 0.0
    hi_b = float(max_b) if max_b is not None else 10000.0

    inter_lo = max(lo_a, lo_b)
    inter_hi = min(hi_a, hi_b)
    inter = max(0.0, inter_hi - inter_lo)
    union = max(hi_a, hi_b) - min(lo_a, lo_b)
    if union <= 0:
        return 0.0
    return inter / union


def _cosine(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b:
        return 0.0
    if len(a) != len(b):
        return 0.0
    # assume L2-normalized (embedding.py does), dot = cosine
    try:
        dot = sum(x * y for x, y in zip(a, b))
        # clamp to [-1,1]
        return max(-1.0, min(1.0, dot))
    except Exception:
        return 0.0


def _taste_jaccard(t_a: TasteProfile, t_b: TasteProfile) -> tuple[float, dict]:
    cat = _jaccard(t_a.categories, t_b.categories)
    brand = _jaccard(t_a.brands, t_b.brands)
    merch = _jaccard(t_a.merchants, t_b.merchants)
    attr = _jaccard(t_a.attributes, t_b.attributes)
    price = _price_iou(t_a.price_min, t_a.price_max, t_b.price_min, t_b.price_max)

    # Weighted sum mirrors feed's W_CATEGORY etc.
    score = 0.4 * cat + 0.2 * brand + 0.2 * merch + 0.1 * attr + 0.1 * price

    # small bonus for same budget tier
    if (
        t_a.budget_preference
        and t_b.budget_preference
        and t_a.budget_preference == t_b.budget_preference
    ):
        score = min(1.0, score + 0.05)

    details = {
        "cat": cat,
        "brand": brand,
        "merch": merch,
        "attr": attr,
        "price": price,
    }
    return score, details


def _saved_deal_ids(db: Session, user_id: uuid.UUID) -> set[uuid.UUID]:
    rows = db.scalars(
        sa.select(UserDealState.deal_id).where(
            UserDealState.user_id == user_id, UserDealState.saved.is_(True)
        )
    ).all()
    return set(rows)


def _saved_deal_ids_bulk(
    db: Session, user_ids: list[uuid.UUID]
) -> dict[uuid.UUID, set[uuid.UUID]]:
    """Saved deals for many users in one round trip.

    This used to be one query per candidate inside the scoring loop — up to
    MAX_USERS_SCANNED of them, plus another per returned user to recount saves,
    on every feed request for every signed-in user. Fine against the seed
    corpus, quadratic against a real one. Covered by ix_user_deal_states_saved.
    """
    if not user_ids:
        return {}
    rows = db.execute(
        sa.select(UserDealState.user_id, UserDealState.deal_id).where(
            UserDealState.user_id.in_(user_ids), UserDealState.saved.is_(True)
        )
    ).all()
    saved: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for user_id, deal_id in rows:
        saved[user_id].add(deal_id)
    return saved


def find_similar_users(
    db: Session,
    current_user_id: uuid.UUID,
    limit: int = DEFAULT_SIMILAR_LIMIT,
    exclude_user_ids: set[uuid.UUID] | None = None,
) -> list[SimilarUser]:
    """Find users with similar taste prefs + co-saves.

    Scans up to MAX_USERS_SCANNED most recent taste_profiles (MVP bound).
    Returns sorted descending similarity.
    """
    current_taste = db.get(TasteProfile, current_user_id)

    # For behavioral overlap, preload current saved set once
    current_saved = _saved_deal_ids(db, current_user_id)

    # No profile is no longer a dead end. A user who skipped onboarding has no
    # taste row until the nightly job derives one, but co-saves are a real
    # signal available immediately — and neighbours are exactly what such a
    # user needs, since there is nothing else to rank them by. Taste Jaccard
    # simply scores 0 and the behavioural term carries the comparison.
    if current_taste is None and not current_saved:
        return []

    # Candidate taste profiles excluding self
    q = (
        sa.select(TasteProfile, UserModel)
        .join(UserModel, UserModel.id == TasteProfile.user_id)
        .where(TasteProfile.user_id != current_user_id)
        .order_by(TasteProfile.updated_at.desc())
        .limit(MAX_USERS_SCANNED)
    )
    rows = db.execute(q).all()

    candidate_ids = [
        taste.user_id
        for taste, _ in rows
        if not (exclude_user_ids and taste.user_id in exclude_user_ids)
    ]
    saved_by_user = _saved_deal_ids_bulk(db, candidate_ids)

    scored: list[tuple[float, TasteProfile, UserModel, dict, float, float]] = []

    for taste, user in rows:
        if exclude_user_ids and taste.user_id in exclude_user_ids:
            continue

        if current_taste is not None:
            taste_score, details = _taste_jaccard(current_taste, taste)
        else:
            taste_score, details = 0.0, {}

        other_saved = saved_by_user.get(taste.user_id, set())
        union_size = len(current_saved | other_saved)
        behav = len(current_saved & other_saved) / union_size if union_size else 0.0

        cos = (
            _cosine(current_taste.taste_vector, taste.taste_vector)
            if current_taste is not None
            else 0.0
        )
        cos_boost = 0.05 * cos if cos > 0.5 else 0.0  # hash vectors ~0, ignored

        final = 0.7 * taste_score + 0.3 * behav + cos_boost

        # Only consider if some signal
        if final > 0.05:
            scored.append((final, taste, user, details, taste_score, behav))

    scored.sort(key=lambda x: x[0], reverse=True)

    result: list[SimilarUser] = []
    for final, taste, user, details, taste_overlap, behav_overlap in scored[:limit]:
        # anonymized display name: prefer display_name from users table? Fallback to email prefix
        display = (
            getattr(user, "display_name", None) or getattr(user, "email", "") or "there"
        )
        if "@" in display:
            display = display.split("@")[0]
        # Read off the bulk map rather than re-querying per result. The previous
        # version did both — a leaked `other_saved` from the scoring loop, then
        # a per-user COUNT to correct for it.
        saved_count = len(saved_by_user.get(taste.user_id, ()))

        result.append(
            SimilarUser(
                user_id=taste.user_id,
                display_name=display,
                similarity=round(final, 3),
                shared_categories=_intersection(
                    current_taste.categories if current_taste else [], taste.categories
                ),
                shared_brands=_intersection(
                    current_taste.brands if current_taste else [], taste.brands
                ),
                shared_merchants=_intersection(
                    current_taste.merchants if current_taste else [], taste.merchants
                ),
                taste_overlap=round(taste_overlap, 3),
                behavioral_overlap=round(behav_overlap, 3),
                saved_count=saved_count,
            )
        )

    return result


def get_collab_deals(
    db: Session,
    current_user_id: uuid.UUID,
    similar_user_ids: list[uuid.UUID],
    limit: int = DEFAULT_COLLAB_DEALS_LIMIT,
) -> list[CollabDeal]:
    """Deals saved/voted by similar users that current user hasn't hidden/saved.

    Ordered by save_count desc, then most recent.
    """
    if not similar_user_ids:
        return []

    # Exclude deals current user already saved/hidden
    excluded = db.scalars(
        sa.select(UserDealState.deal_id).where(
            UserDealState.user_id == current_user_id,
            sa.or_(UserDealState.saved.is_(True), UserDealState.hidden.is_(True)),
        )
    ).all()
    excluded_set = set(excluded)

    # Aggregate saves/votes from similar users
    rows = db.execute(
        sa.select(
            UserDealState.deal_id,
            sa.func.count(sa.case((UserDealState.saved.is_(True), 1))).label(
                "save_cnt"
            ),
            sa.func.count(sa.case((UserDealState.voted.is_(True), 1))).label(
                "vote_cnt"
            ),
            sa.func.array_agg(UserDealState.user_id).label("user_ids"),
        )
        .where(
            UserDealState.user_id.in_(similar_user_ids),
            sa.or_(UserDealState.saved.is_(True), UserDealState.voted.is_(True)),
        )
        .group_by(UserDealState.deal_id)
        .order_by(sa.desc("save_cnt"), sa.desc(sa.func.max(UserDealState.updated_at)))
        .limit(limit * 2)  # fetch extra then filter excluded
    ).all()

    collab: list[CollabDeal] = []
    for deal_id, save_cnt, vote_cnt, user_ids in rows:
        if deal_id in excluded_set:
            continue
        # deduplicate user_ids from array_agg
        uniq = list({uid for uid in (user_ids or []) if uid in set(similar_user_ids)})
        collab.append(
            CollabDeal(
                deal_id=deal_id,
                save_count=int(save_cnt or 0),
                voter_count=int(vote_cnt or 0),
                similar_user_ids=uniq,
            )
        )
        if len(collab) >= limit:
            break

    return collab


def collab_boost_map(
    collab_deals: list[CollabDeal],
) -> dict[uuid.UUID, float]:
    """Map deal_id → boost = W_COLLAB * log(1+save_count)."""
    boost: dict[uuid.UUID, float] = {}
    for cd in collab_deals:
        # log scale so 1 save = mild, 10 saves = strong but not overwhelming
        b = W_COLLAB * math.log1p(cd.save_count + cd.voter_count * 0.5)
        boost[cd.deal_id] = round(b, 3)
    return boost
