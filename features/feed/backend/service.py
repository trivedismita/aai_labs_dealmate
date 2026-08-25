"""Feed ranking and projection — API spec §6.4, §F4, §F5.

Two paths, one response shape:

- taste profile present → deterministic re-score over the published candidate
  set, `why_for_you` built from the fields that actually matched
- no taste profile → popularity fallback, highest-engagement deals first

Both are non-empty whenever any published deal exists, which is what makes
"skippable onboarding" and "immediately receive a non-empty feed" compatible.

Placement runs *above* both paths and applies to either, because it is driven
by things the user stated outright rather than by anything inferred:

- **Favourites** open the page. Read from `user_deal_states.saved`, the column
  `POST /v1/events` writes, so a save on one device pins the deal on the next.
- **Alert matches** follow, via `alert_matches` (§F6). An alert is a standing
  request in the user's own words, so it outranks a guess about their taste.

Both are gated on the session, not on onboarding. Someone who skipped
onboarding has no taste profile but can still have saved a deal and written an
alert, and those are precisely the signals worth honouring.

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

import html
import math
import uuid
from datetime import datetime, timezone, timedelta
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Session


def _unescape_html_recursive(s: str | None) -> str | None:
    if not s:
        return s
    prev = None
    cur = s
    for _ in range(3):
        if cur == prev:
            break
        prev = cur
        cur = html.unescape(cur)
    return cur


from backend.app.core.pagination import decode_cursor, encode_cursor
from backend.app.core.security import sanitize_why_for_you
from backend.app.core.wire import utcnow
from features.alerts.backend.models import Alert as AlertModel
from features.alerts.backend.models import AlertMatch as AlertMatchModel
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
#: Global engagement, as a tiebreaker among deals that match the taste equally
#: well. Before this, `_popularity` ranked only the non-onboarded feed, so once
#: a user onboarded two equally-matching deals were separated by publication
#: date alone — the one 500 people saved and the one nobody saved ranked the
#: same. Deliberately small: `_engagement` is log-scaled and tops out near 6 for
#: a runaway hit, so this contributes at most ~1.5, below a category match (4.0)
#: and comparable to a parent-category match. Popularity breaks ties; it does
#: not decide what the feed is about.
W_POPULARITY = 0.25
#: Cosine similarity, already in [-1, 1]. Weighted to sit between a category
#: match and an attribute match: strong enough to surface a semantically close
#: deal the taxonomy missed, not strong enough to outrank an explicit choice.
W_SIMILARITY = 3.0
#: Own submission boost — user's own published deals appear first as "first prefer deal"
#: Requirement: "If submit section if user submit a new deal it should be added to our feed and saved as first prefer deal in feed page"
W_OWN_SUBMISSION = 100.0
#: Saved deal extra (on top of tier) to order within saved tier
W_SAVED_BOOST = 5.0
#: Just-published recency boost for very recent own deals (within 1 hour)
W_RECENT_OWN = 50.0

#: Placement tiers, applied before score. The ordering encodes how *explicit*
#: the user was, which is a stronger signal than anything inferred:
#:
#:   0  saved — they already told us this one matters, so it opens the page
#:   1  alert-matched — they wrote a standing request for exactly this
#:   2  everything else, ordered by the score for the active path
#:
#: Tiers rather than additive weights because the two scoring paths are on
#: different scales — taste scores land around 0-15, popularity is an unbounded
#: engagement count — so no single constant means the same thing in both. A tier
#: does. The cost is that a saved deal outranks a perfect fresh match; that is
#: the intended reading of "favourites at the beginning of the page".
TIER_SAVED = 0
TIER_ALERT = 1
#: Cold start only. With a taste profile the collaborative signal is a boost
#: blended into the score, because taste is the stronger evidence and should
#: decide. Without one it is the *only* personal evidence there is, and blending
#: it into global engagement loses every time: a neighbour's single save scores
#: 2·log1p(1) ≈ 1.4 against a viral deal's log1p(400) ≈ 6.0, so "what people
#: like you saved" would never outrank "what everyone saved" — which is the
#: whole distinction the cold-start path exists to draw.
TIER_COLLAB = 2
TIER_RANKED = 3


#: Images are served from an object store keyed by `deals.image_key` (§3.5).
#: Local seed data stores an absolute https URL in that column instead, so the
#: deals have pictures without an object store to run — hence the passthrough.
IMAGE_CDN_BASE = "https://cdn.dealmate/img"


def _normalize_feed_image_key(raw: str | None) -> str | None:
    """Normalize image_key for feed: upgrade http and //-relative to https, reject data: etc."""
    if not raw or not isinstance(raw, str):
        return None
    url = raw.strip().replace("&amp;", "&")
    if not url:
        return None
    low = url.lower()
    if (
        low.startswith("data:")
        or low.startswith("javascript:")
        or low.startswith("blob:")
    ):
        return None
    if url.startswith("//"):
        url = "https:" + url
    if low.startswith("http://"):
        url = "https://" + url[7:]
    # Basic host check
    try:
        import urllib.parse

        parsed = urllib.parse.urlparse(url)
        if not parsed.hostname or "." not in parsed.hostname:
            return None
    except Exception:
        return None

    # Upgrade low-res thumbnails to high-res to avoid blurry UI
    try:
        if "hip2save.com" in url and "resize=" in url:
            url = url.split("?")[0]
        if "static.slickdealscdn.com" in url:
            url = (
                url.replace("/125x125/", "/600x600/")
                .replace("/200x200/", "/600x600/")
                .replace("/300x300/", "/600x600/")
            )
        if "techbargains.com" in url:
            url = url.replace("size_125x125", "size_400x400").replace(
                "size_200x200", "size_400x400"
            )
        if "images.unsplash.com" in url:
            import re as _re

            if "w=" in url:
                url = _re.sub(r"w=\d+", "w=1200", url)
            else:
                url += "&w=1200" if "?" in url else "?w=1200"
    except Exception:
        pass
    return url


def _fallback_image_for_category(category_slug: str | None) -> str:
    mapping = {
        "electronics": "https://images.unsplash.com/photo-1498049794561-7780e7231666?q=80&w=1200&auto=format&fit=crop",
        "home": "https://images.unsplash.com/photo-1586023492125-27b2c045efd7?q=80&w=1200&auto=format&fit=crop",
        "fashion": "https://images.unsplash.com/photo-1489987707025-afc232f7ea0f?q=80&w=1200&auto=format&fit=crop",
        "beauty": "https://images.unsplash.com/photo-1596462502278-27bfdc403348?q=80&w=1200&auto=format&fit=crop",
        "sports": "https://images.unsplash.com/photo-1461896836934-ffe607ba8211?q=80&w=1200&auto=format&fit=crop",
        "toys": "https://images.unsplash.com/photo-1596461404969-9ae70f2830c1?q=80&w=1200&auto=format&fit=crop",
    }
    default = "https://images.unsplash.com/photo-1607082348824-0a96f2a4b9da?q=80&w=1200&auto=format&fit=crop"
    if not category_slug:
        return default
    top = category_slug.split(".")[0]
    return mapping.get(top, default)


def image_url_for(deal: DealModel) -> str | None:
    """The wire `image_url`, derived from `image_key` (§3.5).

    `image_source_url` is deliberately never used here: it is provenance.
    We normalize http:// and // to https:// and upgrade low-res thumbnails
    (hip2save ?resize, slickdeals 300→600, unsplash w=800→1200) to avoid blurry UI.
    Techbargains images are kept (not blocked) per spec — frontend fallback handles 403.
    If no key, return category fallback so feed never shows initials-only.
    """
    raw_key = getattr(deal, "image_key", None)
    category = getattr(deal, "category_slug", None)
    if not raw_key:
        return _fallback_image_for_category(category)
    key = _normalize_feed_image_key(raw_key)
    if not key:
        return _fallback_image_for_category(category)
    if key.startswith("https://"):
        return key
    return f"{IMAGE_CDN_BASE}/{key.lstrip('/')}"


def load_feed(
    db: Session,
    user: UserModel | None,
    limit: int,
    cursor: str | None,
    q: str | None = None,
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
    use_vector = personalized and taste is not None and taste.taste_vector is not None

    # Exclude expired deals — a deal whose expires_at is in the past is no
    # longer actionable, and showing it as "expired" for days was the reported
    # bug. Live SlickDeals have expires_at=NULL (no expiry), seeded demo data
    # has short TTLs (6-60h) from seed time and is expired by now in prod.
    now = utcnow()

    def _not_expired():
        return sa.or_(DealModel.expires_at.is_(None), DealModel.expires_at > now)

    # --- Search by deal name keywords (§ search feature) ---
    search_term = q.strip() if q and q.strip() else None
    search_keywords = search_term.split() if search_term else []

    def _apply_search_filter(base_query):
        if search_keywords:
            # Support multiple keywords: each word must appear in title (AND logic)
            # e.g. "Sony TV" => title ilike %Sony% AND title ilike %TV%
            for kw in search_keywords:
                # Basic escaping of % and _ wildcards to prevent unintended patterns
                safe_kw = kw.replace("%", r"\%").replace("_", r"\_")
                pattern = f"%{safe_kw}%"
                base_query = base_query.where(DealModel.title.ilike(pattern))
        return base_query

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
            .where(DealModel.status == "published", _not_expired())
            # nullslast: a deal published before embeddings existed has none. It
            # still belongs in the candidate set, just behind everything scored.
            .order_by(sa.desc(similarity).nullslast())
        )
    else:
        query = (
            sa.select(DealModel, MerchantModel, sa.literal(0.0).label("similarity"))
            .join(MerchantModel, MerchantModel.id == DealModel.merchant_id)
            .where(DealModel.status == "published", _not_expired())
            .order_by(DealModel.published_at.desc().nullslast())
        )

    query = _apply_search_filter(query)

    # The candidate set has to be at least as large as the page being asked
    # for, or the cap silently truncates the answer. PR #25 raised the API's
    # DEFAULT_LIMIT to 1000 to "fetch all deals" for the demo, which a fixed
    # 200-row candidate query would have quietly capped at 200 — the request
    # would succeed, return a fifth of the corpus, and report no next_cursor,
    # which reads as "that is all the deals there are".
    candidate_cap = max(MAX_CANDIDATES, limit)
    rows = db.execute(query.limit(candidate_cap)).all()
    candidates = [
        (deal, merchant, float(sim or 0.0))
        for deal, merchant, sim in rows
        if deal.deal_id not in hidden
    ]

    # Favourites and alert matches, resolved before ranking rather than as a
    # separate tab. Both are read off the session, not off the taste profile: a
    # user who skipped onboarding can still have saved a deal and written an
    # alert, and those are the only explicit signals they have given us.
    pinned_ids = _saved_deal_ids(db, user) - hidden
    alert_labels = _alert_labels_by_deal(db, user)
    alert_ids = set(alert_labels) - hidden

    # People-based collab. Gated on being signed in (privacy: it reads other
    # users' saves) but no longer on being personalized — that gate is what
    # made onboarding-skip a dead end. Someone with no taste profile is exactly
    # who benefits most from "people who saved what you saved also saved this",
    # and co-saves are available from their first save, without waiting for the
    # nightly job to derive them a profile.
    #
    # Resolved before the top-up below, so a neighbour's pick can be rescued
    # from beyond the candidate cap the same way a favourite is.
    similar_users_raw = []
    collab_deals_raw = []
    boost_map: dict[uuid.UUID, float] = {}
    if user is not None:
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

    # When searching, only title-matching deals matter — we don't rescue
    # favourites/alerts/collab beyond the cap because they'd bypass the search
    # filter and pollute keyword results.
    if search_term:
        # Clear placement sets so tier logic also falls through to ranked only
        pinned_ids = set()
        alert_ids = set()
        collab_ids: set[uuid.UUID] = set()
        missing: set[uuid.UUID] = set()
    else:
        # The candidate set is capped at MAX_CANDIDATES, so a favourite, an alert
        # match, or a neighbour's pick sitting past that cut would never be ranked
        # at all. Topping up by id is what makes placement a guarantee rather than a
        # tendency — without it the promise holds only while the corpus is smaller
        # than the cap.
        collab_ids = set(boost_map) - hidden
        missing = (pinned_ids | alert_ids | collab_ids) - {
            deal.deal_id for deal, _, _ in candidates
        }
        if missing:
            candidates.extend(
                _load_by_ids(
                    db, missing, taste.taste_vector if use_vector and taste else None
                )
            )

    if personalized:
        assert taste is not None

        def _rank_score(row) -> float:
            deal, _merchant, sim = row
            base = _score(deal, taste, sim)
            collab = boost_map.get(deal.deal_id, 0.0)
            own_boost = 0.0
            if (
                user is not None
                and deal.submitted_by_user_id is not None
                and deal.submitted_by_user_id == user.id
            ):
                own_boost = W_OWN_SUBMISSION
                if deal.published_at is not None:
                    try:
                        pub = deal.published_at
                        if pub.tzinfo is None:
                            pub = pub.replace(tzinfo=timezone.utc)
                        if datetime.now(timezone.utc) - pub < timedelta(hours=1):
                            own_boost += W_RECENT_OWN
                    except Exception:
                        pass
                # Saved own deal gets extra within same tier (saved)
                if deal.deal_id in pinned_ids:
                    own_boost += W_SAVED_BOOST
            return base + collab + own_boost
    else:
        # The skipped-onboarding path. Engagement, not recency: a brand-new deal
        # nobody has touched is a worse first impression than a week-old one
        # everybody saved.
        #
        # Plus the collaborative boost, which with no taste profile is the only
        # *personal* term available — it is what turns "the popular deals" into
        # "the deals people who save what you save also saved". Both terms are
        # log-scaled so they are commensurate; the old unbounded popularity
        # count would have drowned the boost the moment a deal passed a few
        # dozen saves.
        def _rank_score(row) -> float:
            deal = row[0]
            base = _engagement(deal) + boost_map.get(deal.deal_id, 0.0)
            own_boost = 0.0
            if (
                user is not None
                and deal.submitted_by_user_id is not None
                and deal.submitted_by_user_id == user.id
            ):
                own_boost = W_OWN_SUBMISSION * 2
                if deal.published_at is not None:
                    try:
                        pub = deal.published_at
                        if pub.tzinfo is None:
                            pub = pub.replace(tzinfo=timezone.utc)
                        if datetime.now(timezone.utc) - pub < timedelta(hours=1):
                            own_boost += W_RECENT_OWN * 2
                    except Exception:
                        pass
                if deal.deal_id in pinned_ids:
                    own_boost += W_SAVED_BOOST
            return base + own_boost

    def _tier(deal_id: uuid.UUID) -> int:
        if search_term:
            # Search overrides placement — keyword relevance is the ranking
            return TIER_RANKED
        if deal_id in pinned_ids:
            return TIER_SAVED
        if deal_id in alert_ids:
            return TIER_ALERT
        if not personalized and deal_id in boost_map:
            return TIER_COLLAB
        return TIER_RANKED

    # One sort for both paths. Tier decides placement, score decides order
    # within a tier, publication date breaks the remaining ties so the sequence
    # never wobbles between two requests that saw the same data.
    ranked = sorted(
        candidates,
        key=lambda row: (
            _tier(row[0].deal_id),
            -_rank_score(row),
            _published_key(row[0]),
        ),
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
            # A card gets an explanation whenever there is something true to say.
            # Before, that meant "only on the personalised path"; a saved deal or
            # an alert match is an explicit user signal that can be explained
            # without any taste profile at all, which is what keeps the skipped-
            # onboarding feed from being a wall of unexplained cards.
            why=_why_for_you(
                deal,
                taste if personalized else None,
                labels,
                collab=collab_by_id.get(deal.deal_id),
                similar_users=similar_users_raw,
                alerts=alert_labels.get(deal.deal_id, []),
                saved=deal.deal_id in pinned_ids,
            )
            if (
                personalized
                or deal.deal_id in pinned_ids
                or deal.deal_id in alert_ids
                # A neighbour-driven card can explain itself without a taste
                # profile — "saved by people like you" is exactly the reason it
                # is on a cold-start feed, and it is the only reason available.
                or deal.deal_id in collab_by_id
            )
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

    if personalized and similar_users_raw:
        personalization = "taste_vector_collab"
    elif personalized:
        personalization = "taste_vector"
    elif similar_users_raw:
        # No taste profile, but neighbours were found from co-saves. Named
        # distinctly so the client can say "based on people like you" rather
        # than the flatly untrue "most popular".
        personalization = "similar_users"
    else:
        personalization = "fallback_popular"

    return FeedResponse(
        personalization=personalization,
        profile_type=(taste.source if taste is not None else "none"),
        signal_count=(taste.signal_count if taste is not None else 0),
        # Only a signed-in user can be mid-onboarding; a visitor has nothing to
        # complete, so nagging them would be noise.
        #
        # Two reasons to prompt, and both are needed. `not personalized` covers
        # having no usable profile — including the case of an explicit row that
        # selected nothing, which testing `source` alone silently let through:
        # such a user got the popularity feed *and* no way out of it. The
        # `implicit` clause adds the case a usable-profile test misses, where we
        # rank fine off a guess the user can still beat in thirty seconds.
        needs_onboarding=user is not None
        and (not personalized or taste.source == "implicit"),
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
        title=_unescape_html_recursive(deal.title) or deal.title,
        description=_unescape_html_recursive(deal.description)
        if deal.description
        else deal.description,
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
    score += W_POPULARITY * _engagement(deal)
    return score


def _engagement(deal: DealModel) -> float:
    """Log-scaled global engagement. The one definition, used by both paths.

    Log rather than linear because the difference between 1 save and 10 is real
    information about a deal and the difference between 400 and 500 is noise —
    a linear term would let one viral deal dominate every feed it matches. It
    also keeps this commensurate with the collaborative boost, which is
    likewise logarithmic; the previous unbounded popularity count shared a sum
    with that boost and silently drowned it.

    Weights mirror how much each action commits the user: a save is the
    strongest signal short of buying, an open the weakest. Hides subtract on
    the same scale, because a deal people actively dismiss is a worse
    recommendation however well it matches.
    """
    positive = deal.stats_saves + 0.5 * deal.stats_votes + 0.2 * deal.stats_opens
    return math.log1p(max(0.0, positive)) - math.log1p(max(0, deal.stats_hides))


def _budget_score(price: Decimal, taste: TasteProfile) -> float:
    if taste.price_max is None and taste.price_min is None:
        return 0.0
    if taste.price_max is not None and price > taste.price_max:
        return W_OVER_BUDGET
    if taste.price_min is not None and price < taste.price_min:
        return 0.0
    return W_IN_BUDGET


def _why_for_you(
    deal: DealModel,
    taste: TasteProfile | None,
    labels: dict[str, str],
    collab=None,
    similar_users=None,
    alerts: list[str] | None = None,
    saved: bool = False,
) -> WhyForYou:
    """§8.5: this string is rendered verbatim, so it is built from the taxonomy
    labels the user chose — never from how the ranking works.

    Extended with collab social proof: when deal was saved by similar users,
    we append 'Saved by N people who love X' without exposing emails.

    `taste` is None on the skipped-onboarding path. There the only honest things
    to say are the two the user stated outright — that they saved it, and that
    it answers an alert they wrote — so the explanation degrades to those rather
    than disappearing.
    """
    matched_categories: list[str] = []
    matched_attributes: list[str] = []
    matched_brand: str | None = None
    in_budget = False
    parts: list[str] = []

    # Ordered to mirror the placement tiers: whatever put the card here is the
    # first thing the card says about itself.
    if saved:
        parts.append("In your favourites")

    matched_alerts = [
        cleaned
        for cleaned in (sanitize_why_for_you(a) for a in (alerts or []))
        if cleaned
    ]
    if matched_alerts:
        # The user's own words, from alerts.raw_nl_input, so the card reads back
        # the request they actually wrote. Sanitised on the way in: `display` is
        # rendered verbatim by the client and this is the only component of it
        # that a user controls.
        parts.append(f'Matches your alert "{matched_alerts[0]}"')

    if taste is not None:
        matched_categories = [
            c for c in (taste.categories or []) if c == deal.category_slug
        ]
        matched_attributes = [
            a for a in (deal.attributes or []) if a in set(taste.attributes or [])
        ]
        matched_brand = (
            deal.brand_slug if deal.brand_slug in set(taste.brands or []) else None
        )
        in_budget = (
            taste.price_max is not None and deal.price_current <= taste.price_max
        )

        parts.append(_category_path(deal.category_slug, labels))
        parts += [_label(a, labels) for a in matched_attributes[:2]]
        if matched_brand:
            parts.append(_label(matched_brand, labels))
        if in_budget:
            parts.append(f"Under ${int(taste.price_max):,}")
        elif deal.price_discount_pct:
            parts.append(f"{deal.price_discount_pct}% off")
    elif deal.price_discount_pct:
        # No profile to match against, but the discount is a fact about the deal
        # rather than a claim about the user, so it is still safe to state.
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
        matched_alerts=matched_alerts,
        saved_pin=saved,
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


def _saved_deal_ids(db: Session, user: UserModel | None) -> set[uuid.UUID]:
    """The favourites, which open the page.

    Read from `user_deal_states.saved` — the same column `POST /v1/events`
    writes — so a save made on one device pins the deal on every other one.
    """
    if user is None:
        return set()
    rows = db.scalars(
        sa.select(UserDealState.deal_id).where(
            UserDealState.user_id == user.id, UserDealState.saved.is_(True)
        )
    ).all()
    return set(rows)


def _alert_labels_by_deal(
    db: Session, user: UserModel | None
) -> dict[uuid.UUID, list[str]]:
    """deal_id → the user's own wording for each active alert it satisfies.

    Joined through `alert_matches`, which the publish path populates (§F6), so
    this is a lookup rather than a re-run of the matcher. Only active alerts
    count: pausing an alert should stop it shaping the feed immediately, which
    is the same promise `hide` makes in §F4.
    """
    if user is None:
        return {}
    rows = db.execute(
        sa.select(AlertMatchModel.deal_id, AlertModel.raw_nl_input)
        .join(AlertModel, AlertModel.id == AlertMatchModel.alert_id)
        .where(AlertModel.user_id == user.id, AlertModel.status == "active")
        .order_by(AlertMatchModel.matched_at.desc().nullslast())
    ).all()

    labels: dict[uuid.UUID, list[str]] = {}
    for deal_id, raw in rows:
        labels.setdefault(deal_id, []).append(raw)
    return labels


def _load_by_ids(
    db: Session, deal_ids: set[uuid.UUID], taste_vector=None
) -> list[tuple[DealModel, MerchantModel, float]]:
    """Fetch specific published deals that the capped recall query missed.

    Carries the same similarity expression as the main query when a taste vector
    is in play, so a topped-up row is scored on the same basis as one that
    arrived through recall rather than being handed a silent zero.

    Also excludes expired so a favourite / alert / collab pin that has expired
    does not get rescued past the cap — it was explicitly reported as a bug.
    """
    now = utcnow()
    similarity = (
        (1 - DealModel.embedding.cosine_distance(taste_vector)).label("similarity")
        if taste_vector is not None
        else sa.literal(0.0).label("similarity")
    )
    rows = db.execute(
        sa.select(DealModel, MerchantModel, similarity)
        .join(MerchantModel, MerchantModel.id == DealModel.merchant_id)
        .where(
            DealModel.status == "published",
            DealModel.deal_id.in_(deal_ids),
            sa.or_(DealModel.expires_at.is_(None), DealModel.expires_at > now),
        )
    ).all()
    return [(deal, merchant, float(sim or 0.0)) for deal, merchant, sim in rows]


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
