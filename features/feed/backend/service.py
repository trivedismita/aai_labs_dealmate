"""Feed ranking and projection — API spec §6.4, §F4, §F5.

Two paths, one response shape:

- taste profile present → deterministic re-score over the published candidate
  set, `why_for_you` built from the fields that actually matched
- no taste profile → popularity fallback, `why_for_you: null` on every card

Both are non-empty whenever any published deal exists, which is what makes
"skippable onboarding" and "immediately receive a non-empty feed" compatible.

Retrieval and ranking are separate jobs, done by different mechanisms:

- **Recall** is pgvector. `ORDER BY embedding <=> taste_vector LIMIT 200` pulls
  the candidate set, because a vector generalises past exact taxonomy matches.
  That matters with real data: most ingested deals land in the catch-all
  `electronics` category, so slug equality cannot separate them.
- **Ranking** is deterministic arithmetic over taxonomy overlap plus optional
  vector similarity and collaborative boosting. It is explainable, testable,
  and produces the `why_for_you` string as a by-product rather than as a
  separate after-the-fact rationalisation — §8.5 forbids model jargon reaching
  the DOM, and a cosine score cannot explain itself to a user.
- **Collaborative** (PR19): when similar users exist, deals they saved/voted
  get a `log1p(save+0.5*vote) * W_COLLAB` boost, and `why_for_you` is enriched
  with "Saved by N people like you" social proof.

A profile with no taste vector, or a database with no embeddings yet, falls back
to recency for recall and popularity for ranking. Both paths return the same
shape.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Session

from backend.app.core.pagination import decode_cursor, encode_cursor
from features.auth.backend.models import User as UserModel
from features.deals.backend.models import Attribute as AttributeModel
from features.deals.backend.models import Brand as BrandModel
from features.deals.backend.models import Category as CategoryModel
from features.deals.backend.models import Deal as DealModel
from features.deals.backend.models import Merchant as MerchantModel
from features.deals.backend.schemas import DealMerchant, DealStats
from features.feed.backend.collab import (
    collab_boost_map,
    find_similar_users,
    get_collab_deals,
)
from features.feed.backend.models import UserDealState
from features.feed.backend.schemas import (
    CollabDealOut,
    FeedDeal,
    FeedPrice,
    FeedResponse,
    SimilarUserOut,
    ViewerState,
    WhyForYou,
)
from features.profile.backend.models import TasteProfile

#: Deals are re-scored on every request, so the candidate set is bounded rather
#: than paged through: 200 rows is well past what any session scrolls, and it
#: keeps the whole ranking in one process where it can be reasoned about.
MAX_CANDIDATES = 200

# Score weights. Ordered by how strong a signal each is about intent: picking a
# category is a deliberate statement, a merchant is a mild preference.
W_CATEGORY = 4.0
W_PARENT_CATEGORY = 1.5
W_ATTRIBUTE = 1.0
W_BRAND = 2.0
W_MERCHANT = 1.0
W_IN_BUDGET = 2.5
W_OVER_BUDGET = -2.0
W_DISCOUNT = 1.5
#: Cosine similarity, already in [-1, 1]. Weighted to sit between a category
#: match and an attribute match: strong enough to surface a semantically close
#: deal the taxonomy missed, not strong enough to outrank an explicit choice.
W_SIMILARITY = 3.0


#: Images are served from an object store keyed by `deals.image_key` (§3.5).
#: Local seed data stores an absolute https URL in that column instead, so the
#: deals have pictures without an object store to run — hence the passthrough.
IMAGE_CDN_BASE = "https://cdn.dealmate/img"


def image_url_for(deal: DealModel) -> str | None:
    """The wire `image_url`, derived from `image_key` (§3.5).

    `image_source_url` is deliberately never used here: it is provenance, and
    merchant CDNs block hotlinking, so rendering it would give broken images.
    """
    key = deal.image_key
    if not key:
        return None
    if key.startswith("https://"):
        return key
    return f"{IMAGE_CDN_BASE}/{key}"


def load_feed(
    db: Session,
    user: UserModel | None,
    limit: int,
    cursor: str | None,
) -> FeedResponse:
    """Rank and page the published feed for `user` (or anonymously).

    Retrieval via pgvector (when taste_vector present), ranking via taxonomy
    overlap + vector similarity + collab boost. Gracefully degrades to
    taste-only if collab fails.
    """
    taste = _taste_for(db, user)
    hidden = _hidden_deal_ids(db, user)

    personalized = taste is not None and bool(taste.categories or taste.merchants)

    # pgvector recall (a81e208)
    use_vector = (
        personalized and taste is not None and taste.taste_vector is not None
    )

    if use_vector:
        assert taste is not None
        # Selected, not just ordered on. Below MAX_CANDIDATES every deal is a
        # candidate anyway, so ordering by distance alone would leave the vector
        # with no effect on what anyone actually sees — the whole corpus goes
        # into the re-score either way. Carrying the similarity through as a
        # score term is what makes it matter at any corpus size, and it is what
        # lets a behavioural nudge (§F5) change the ranking rather than just
        # the candidate set.
        similarity = (
            1 - DealModel.embedding.cosine_distance(taste.taste_vector)
        ).label("similarity")
        query = (
            sa.select(DealModel, MerchantModel, similarity)
            .join(MerchantModel, MerchantModel.id == DealModel.merchant_id)
            .where(DealModel.status == "published")
            # nullslast: a deal published before embeddings existed has none. It
            # still belongs in the candidate set, just behind everything scored.
            .order_by(sa.desc(similarity).nullslast())
        )
    else:
        query = (
            sa.select(DealModel, MerchantModel, sa.literal(0.0).label("similarity"))
            .join(MerchantModel, MerchantModel.id == DealModel.merchant_id)
            .where(DealModel.status == "published")
            .order_by(DealModel.published_at.desc().nullslast())
        )

    rows = db.execute(query.limit(MAX_CANDIDATES)).all()
    candidates = [
        (deal, merchant, float(sim or 0.0))
        for deal, merchant, sim in rows
        if deal.deal_id not in hidden
    ]

    # People-based collab — only for signed-in personalized users (privacy + perf)
    similar_users_raw = []
    collab_deals_raw = []
    boost_map: dict[uuid.UUID, float] = {}
    if personalized and user is not None:
        try:
            similar_users_raw = find_similar_users(db, user.id, limit=10)
            if similar_users_raw:
                sim_ids = [u.user_id for u in similar_users_raw]
                collab_deals_raw = get_collab_deals(db, user.id, sim_ids, limit=20)
                boost_map = collab_boost_map(collab_deals_raw)
        except Exception:
            # never break feed on collab failure — graceful degrade to taste-only
            similar_users_raw = []
            collab_deals_raw = []
            boost_map = {}

    if personalized:
        assert taste is not None

        def _final_score(row) -> float:
            deal, _merchant, sim = row
            base = _score(deal, taste, sim)
            collab = boost_map.get(deal.deal_id, 0.0)
            return base + collab

        ranked = sorted(
            candidates,
            key=lambda row: (-_final_score(row), _published_key(row[0])),
        )
    else:
        # Popularity, not recency: a brand-new deal nobody has engaged with is a
        # worse first impression than a week-old one everybody saved.
        ranked = sorted(
            candidates,
            key=lambda row: (-_popularity(row[0]), _published_key(row[0])),
        )

    start = _cursor_index(cursor)
    page = ranked[start : start + limit]
    next_cursor = (
        encode_cursor({"i": start + limit}) if start + limit < len(ranked) else None
    )

    states = _viewer_states(db, user, [deal.deal_id for deal, _, _ in page])
    labels = _display_labels(db) if personalized else {}

    # Map deal_id → collab deal for why_for_you enrichment
    collab_by_id = {cd.deal_id: cd for cd in collab_deals_raw}

    deals = [
        to_feed_deal(
            deal,
            merchant,
            state=states.get(deal.deal_id),
            why=_why_for_you(
                deal,
                taste,
                labels,
                collab=collab_by_id.get(deal.deal_id),
                similar_users=similar_users_raw,
            )
            if personalized
            else None,
        )
        for deal, merchant, _similarity in page
    ]

    similar_out = [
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
        for u in similar_users_raw
    ]

    collab_out = [
        CollabDealOut(
            deal_id=cd.deal_id,
            save_count=cd.save_count,
            voter_count=cd.voter_count,
            similar_user_ids=cd.similar_user_ids,
        )
        for cd in collab_deals_raw
    ]

    return FeedResponse(
        personalization="taste_vector_collab"
        if (personalized and similar_users_raw)
        else ("taste_vector" if personalized else "fallback_popular"),
        # Only a signed-in user can be mid-onboarding. A visitor has nothing to
        # complete yet, so nagging them would be noise.
        needs_onboarding=user is not None and not personalized,
        deals=deals,
        next_cursor=next_cursor,
        similar_users=similar_out,
        collab_deals=collab_out,
    )


def to_feed_deal(
    deal: DealModel,
    merchant: MerchantModel,
    *,
    state: UserDealState | None = None,
    why: WhyForYou | None = None,
) -> FeedDeal:
    """`deals` row + joined merchant → the §6.4 card."""
    return FeedDeal(
        deal_id=deal.deal_id,
        canonical_url=deal.canonical_url,
        status=deal.status,
        title=deal.title,
        description=deal.description,
        brand=deal.brand_slug,
        image_url=image_url_for(deal),
        image_width=deal.image_width,
        image_height=deal.image_height,
        merchant=DealMerchant(
            id=merchant.id,
            name=merchant.name,
            domain=merchant.domain,
            trust_tier=merchant.trust_tier,
        ),
        category=deal.category_slug,
        attributes=list(deal.attributes or []),
        price=FeedPrice(
            current=_money(deal.price_current),
            currency=deal.price_currency,
            list=_money(deal.price_list),
            discount_pct=deal.price_discount_pct,
            shipping=deal.price_shipping,
            coupon_code=deal.coupon_code,
        ),
        availability=deal.availability,
        expires_at=deal.expires_at,
        # Server-computed generated column: the client never reasons about the
        # confidence threshold behind a guessed expiry date.
        show_expiry=deal.show_expiry,
        stats=DealStats(
            saves=deal.stats_saves,
            votes=deal.stats_votes,
            hides=deal.stats_hides,
            opens=deal.stats_opens,
        ),
        viewer_state=ViewerState(
            saved=bool(state and state.saved),
            voted=bool(state and state.voted),
            hidden=bool(state and state.hidden),
            opened_at=state.opened_at if state else None,
        ),
        why_for_you=why,
        published_at=deal.published_at,
    )


# --------------------------------------------------------------------------- #
# Ranking
# --------------------------------------------------------------------------- #


def _score(deal: DealModel, taste: TasteProfile, similarity: float = 0.0) -> float:
    # Vector similarity and taxonomy overlap answer different questions —
    # "does this resemble what they engage with" and "is this what they asked
    # for" — so both contribute and neither alone decides.
    score = W_SIMILARITY * similarity
    categories = set(taste.categories or [])
    if deal.category_slug in categories:
        score += W_CATEGORY
    elif _parent_of(deal.category_slug) in {_parent_of(c) for c in categories}:
        # A TV pick is weak evidence for a laptop, but better than nothing.
        score += W_PARENT_CATEGORY

    score += W_ATTRIBUTE * len(set(deal.attributes or []) & set(taste.attributes or []))
    if deal.brand_slug and deal.brand_slug in set(taste.brands or []):
        score += W_BRAND
    if deal.merchant_id in set(taste.merchants or []):
        score += W_MERCHANT

    score += _budget_score(deal.price_current, taste)
    score += W_DISCOUNT * ((deal.price_discount_pct or 0) / 100)
    return score


def _budget_score(price: Decimal, taste: TasteProfile) -> float:
    if taste.price_max is None and taste.price_min is None:
        return 0.0
    if taste.price_max is not None and price > taste.price_max:
        return W_OVER_BUDGET
    if taste.price_min is not None and price < taste.price_min:
        return 0.0
    return W_IN_BUDGET


def _popularity(deal: DealModel) -> float:
    """Saves are the strongest intent signal, opens the weakest; hides subtract."""
    return (
        3.0 * deal.stats_saves
        + 2.0 * deal.stats_votes
        + 0.5 * deal.stats_opens
        - 2.0 * deal.stats_hides
    )


def _why_for_you(
    deal: DealModel,
    taste: TasteProfile | None,
    labels: dict[str, str],
    collab=None,
    similar_users=None,
) -> WhyForYou:
    """§8.5: this string is rendered verbatim, so it is built from the taxonomy
    labels the user chose — never from how the ranking works.

    Extended with collab social proof: when deal was saved by similar users,
    we append 'Saved by N people who love X' without exposing emails.
    """
    assert taste is not None
    matched_categories = [
        c for c in (taste.categories or []) if c == deal.category_slug
    ]
    matched_attributes = [
        a for a in (deal.attributes or []) if a in set(taste.attributes or [])
    ]
    matched_brand = (
        deal.brand_slug if deal.brand_slug in set(taste.brands or []) else None
    )
    in_budget = taste.price_max is not None and deal.price_current <= taste.price_max

    parts = [_category_path(deal.category_slug, labels)]
    parts += [_label(a, labels) for a in matched_attributes[:2]]
    if matched_brand:
        parts.append(_label(matched_brand, labels))
    if in_budget:
        parts.append(f"Under ${int(taste.price_max):,}")
    elif deal.price_discount_pct:
        parts.append(f"{deal.price_discount_pct}% off")

    # Collab social proof
    similar_save_count = None
    similar_names: list[str] = []
    if collab is not None:
        similar_save_count = collab.save_count + collab.voter_count
        if similar_users:
            # map user_id → display_name for the similar users who saved this deal
            id_to_name = {u.user_id: u.display_name for u in similar_users}
            similar_names = [
                id_to_name[uid] for uid in collab.similar_user_ids if uid in id_to_name
            ][:2]
            if similar_names and similar_save_count and similar_save_count >= 2:
                parts.append(f"Saved by {similar_save_count} people like you")
            elif similar_save_count and similar_save_count >= 1:
                parts.append(
                    f"Saved by {similar_names[0]} + {similar_save_count - 1} others"
                    if similar_save_count > 1 and similar_names
                    else "Popular with similar taste"
                )

    return WhyForYou(
        matched_categories=matched_categories,
        matched_attributes=matched_attributes,
        matched_brand=matched_brand,
        budget_match=in_budget,
        display=" · ".join(part for part in parts if part),
        similar_save_count=similar_save_count,
        similar_user_names=similar_names,
    )


def _category_path(slug: str, labels: dict[str, str]) -> str:
    """`electronics.tv` → "Electronics · TV", using the seeded labels."""
    parent = _parent_of(slug)
    if parent == slug:
        return _label(slug, labels)
    return f"{_label(parent, labels)} · {_label(slug, labels)}"


def _label(slug: str, labels: dict[str, str]) -> str:
    """The taxonomy's own label, so the card says "OLED" and "LG" rather than
    the title-cased slug. Falls back for anything not in a lookup table."""
    return labels.get(slug) or _titlecase(slug.split(".")[-1])


def _parent_of(slug: str) -> str:
    return slug.split(".", maxsplit=1)[0]


def _titlecase(slug: str) -> str:
    return slug.replace("-", " ").replace(".", " ").title()


# --------------------------------------------------------------------------- #
# Lookups
# --------------------------------------------------------------------------- #


def _taste_for(db: Session, user: UserModel | None) -> TasteProfile | None:
    if user is None:
        return None
    return db.get(TasteProfile, user.id)


def _hidden_deal_ids(db: Session, user: UserModel | None) -> set[uuid.UUID]:
    """§F4: hide takes effect on the very next request, not on the nightly job."""
    if user is None:
        return set()
    rows = db.scalars(
        sa.select(UserDealState.deal_id).where(
            UserDealState.user_id == user.id, UserDealState.hidden.is_(True)
        )
    ).all()
    return set(rows)


def _viewer_states(
    db: Session, user: UserModel | None, deal_ids: list[uuid.UUID]
) -> dict[uuid.UUID, UserDealState]:
    if user is None or not deal_ids:
        return {}
    rows = db.scalars(
        sa.select(UserDealState).where(
            UserDealState.user_id == user.id, UserDealState.deal_id.in_(deal_ids)
        )
    ).all()
    return {row.deal_id: row for row in rows}


def _display_labels(db: Session) -> dict[str, str]:
    """slug → human label, across all three lookup tables.

    The slugs do not collide by construction — categories are dotted, attributes
    and brands are single tokens from disjoint vocabularies.
    """
    labels: dict[str, str] = {}
    for model in (CategoryModel, AttributeModel, BrandModel):
        labels.update(db.execute(sa.select(model.slug, model.label)).all())
    return labels


def _cursor_index(cursor: str | None) -> int:
    """The cursor is a position in one deterministic ranking, not a row offset.

    An offset into the *table* would skip or repeat rows as scores move between
    requests (§6.0). The ranking is a pure function of the taste profile and the
    candidate set, so a position within it is stable for the length of a scroll.
    """
    payload = decode_cursor(cursor)
    index = payload.get("i", 0)
    return index if isinstance(index, int) and index >= 0 else 0


def _money(value: Decimal | None) -> str | None:
    return None if value is None else f"{value:.2f}"


def _published_key(deal: DealModel) -> tuple[int, str]:
    """Newest first, with `deal_id` breaking ties so the order never wobbles."""
    published = deal.published_at
    return (0 if published is None else -int(published.timestamp()), str(deal.deal_id))
