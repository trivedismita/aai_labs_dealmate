"""Live-database tests for the §F5 behavioural nudge and the popularity term.

Together these are the "likes teach the ranker" half of personalization: the
nudge moves the user's own vector toward what they engaged with, and the
popularity term separates deals the taste score rates identically.

Skipped unless `DEALMATE_TEST_DATABASE_URL` points at a migrated database; CI
sets it. See test_feed_placement.py for the local recipe.
"""

from __future__ import annotations

import math
import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from backend.app.db.base import import_all_models
from features.auth.backend.models import User
from features.deals.backend.models import Deal
from features.feed.backend.models import BehavioralEvent
from features.feed.backend.service import _engagement, load_feed
from features.profile.backend.embedding import (
    compute_explicit_vector,
    compute_taste_vector,
    embed_deal,
)
from features.profile.backend.models import TasteProfile
from features.profile.backend.recompute import recompute_taste_vectors

import_all_models()

DATABASE_URL = os.getenv("DEALMATE_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set DEALMATE_TEST_DATABASE_URL to run live taste tests"
)

NOW = datetime(2026, 8, 18, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def engine():
    return sa.create_engine(DATABASE_URL, future=True)


@pytest.fixture
def db(engine):
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, future=True)
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def make_user(db: Session) -> User:
    user = User(email=f"u{uuid.uuid4().hex[:12]}@example.com", password_hash="x")
    db.add(user)
    db.flush()
    return user


def make_profile(db: Session, user: User, categories: list[str]) -> TasteProfile:
    explicit = compute_explicit_vector(categories, [], [], [])
    profile = TasteProfile(
        user_id=user.id,
        categories=categories,
        attributes=[],
        brands=[],
        merchants=[],
        explicit_vector=explicit,
        # The state onboarding actually leaves behind: anchor only, no blend.
        taste_vector=compute_taste_vector(explicit, None),
        updated_at=NOW,
    )
    db.add(profile)
    db.flush()
    return profile


def make_deal(db: Session, title: str, category: str, *, saves=0, votes=0, hides=0) -> Deal:
    deal = Deal(
        fingerprint=uuid.uuid4().hex * 2,
        product_key=uuid.uuid4().hex[:16],
        canonical_url=f"https://amazon.com/dp/{uuid.uuid4().hex}",
        status="published",
        source_type="user_submit",
        merchant_id="amazon",
        title=title,
        category_slug=category,
        price_current=Decimal("500.00"),
        price_currency="USD",
        attributes=[],
        published_at=NOW,
        stats_saves=saves,
        stats_votes=votes,
        stats_hides=hides,
        embedding=embed_deal(title, category_slug=category),
    )
    db.add(deal)
    db.flush()
    return deal


def engage(db: Session, user: User, deal: Deal, action="save", *, minutes_after=60):
    db.add(
        BehavioralEvent(
            user_id=user.id,
            deal_id=deal.deal_id,
            action=action,
            client_event_id=uuid.uuid4().hex,
            occurred_at=NOW + timedelta(minutes=minutes_after),
            created_at=NOW + timedelta(minutes=minutes_after),
        )
    )
    db.flush()


def cosine(a, b) -> float:
    a, b = list(a), list(b)
    return sum(x * y for x, y in zip(a, b))  # both are L2-normalised


# --------------------------------------------------------------------------- #
# Gap 1 — the nudge
# --------------------------------------------------------------------------- #


def test_engagement_moves_the_taste_vector_toward_what_was_engaged_with(db):
    """The whole point: saving kitchen deals must make a TV person's vector
    measurably more kitchen-shaped than it was."""
    user = make_user(db)
    profile = make_profile(db, user, ["electronics.tv"])
    kettle = make_deal(db, "Fellow Stagg EKG Electric Pour-Over Kettle", "home.kitchen")

    kitchen_direction = list(kettle.embedding)
    before = cosine(profile.taste_vector, kitchen_direction)

    engage(db, user, kettle, "save")
    examined, moved = recompute_taste_vectors(db)
    # Flush before refresh: refresh() reloads from the database and would
    # otherwise discard the pending write rather than read it back.
    db.flush()
    db.refresh(profile)

    after = cosine(profile.taste_vector, kitchen_direction)

    assert (examined, moved) == (1, 1)
    assert after > before, f"vector did not move toward engagement ({before} -> {after})"


def test_the_anchor_still_dominates_after_a_nudge(db):
    """alpha=0.85. Behaviour nudges; it must not replace what the user said."""
    user = make_user(db)
    profile = make_profile(db, user, ["electronics.tv"])
    anchor = list(profile.explicit_vector)
    kettle = make_deal(db, "Fellow Stagg EKG Kettle", "home.kitchen")

    engage(db, user, kettle, "save")
    recompute_taste_vectors(db)
    db.refresh(profile)

    assert cosine(profile.taste_vector, anchor) > cosine(
        profile.taste_vector, list(kettle.embedding)
    ), "one save outweighed the onboarding anchor"


def test_only_profiles_with_new_events_are_recomputed(db):
    """The nightly run over a quiet night must not re-embed the user table."""
    quiet = make_user(db)
    make_profile(db, quiet, ["electronics.tv"])
    active = make_user(db)
    make_profile(db, active, ["electronics.tv"])
    deal = make_deal(db, "Instant Pot Duo", "home.kitchen")
    engage(db, active, deal, "save")

    examined, _ = recompute_taste_vectors(db)

    assert examined == 1, "a profile with no new events was recomputed anyway"


def test_a_second_run_with_no_new_events_is_a_no_op(db):
    """updated_at is the watermark, so the job has to converge."""
    user = make_user(db)
    make_profile(db, user, ["electronics.tv"])
    deal = make_deal(db, "Instant Pot Duo", "home.kitchen")
    engage(db, user, deal, "save")

    assert recompute_taste_vectors(db)[0] == 1
    assert recompute_taste_vectors(db)[0] == 0, "job did not converge"


def test_opening_a_deal_is_not_a_preference_statement(db):
    """`open` is curiosity. Treating a misclick as endorsement drags the profile
    somewhere the user never asked to go."""
    user = make_user(db)
    make_profile(db, user, ["electronics.tv"])
    deal = make_deal(db, "Instant Pot Duo", "home.kitchen")
    engage(db, user, deal, "open")

    assert recompute_taste_vectors(db)[0] == 0


def test_targeting_one_user_ignores_the_watermark(db):
    """The demo path: recompute me now, whether or not I look stale."""
    user = make_user(db)
    profile = make_profile(db, user, ["electronics.tv"])

    examined, _ = recompute_taste_vectors(db, user_id=profile.user_id)

    assert examined == 1


def test_a_nudged_profile_reorders_deals_the_taxonomy_cannot_separate(db):
    """End to end: the vector moving has to change what the user sees.

    The comparison is deliberately between two deals in the *same* off-taste
    category. A category match is worth 4.0 and one nudge shifts the anchor by
    15%, so the vector cannot and should not overturn taxonomy — what it can do
    is order deals the taxonomy scores identically, which is exactly the job it
    exists for once real ingestion dumps everything into one catch-all category.
    """
    user = make_user(db)
    make_profile(db, user, ["electronics.tv"])
    kettle = make_deal(db, "Fellow Stagg EKG Pour-Over Kettle Matte", "home.kitchen")
    make_deal(db, "Instant Pot Duo 7-in-1 Pressure Cooker", "home.kitchen")

    # Engage with a *different* kettle, so the win is semantic similarity rather
    # than the favourites pin.
    engaged = make_deal(db, "Fellow Stagg EKG Pour-Over Kettle Copper", "home.kitchen")
    engage(db, user, engaged, "save")
    recompute_taste_vectors(db)
    db.flush()
    # The saved deal would pin to tier 0 on its own; drop it so what remains is
    # ordered purely by score.
    db.execute(sa.text("DELETE FROM user_deal_states WHERE user_id = :u"), {"u": user.id})
    db.execute(sa.text("DELETE FROM deals WHERE deal_id = :d"), {"d": engaged.deal_id})

    titles = [d.title for d in load_feed(db, user, limit=5, cursor=None).deals]
    kitchen = [t for t in titles if "Kettle" in t or "Instant Pot" in t]

    assert kitchen[0] == kettle.title, (
        f"the nudged vector did not favour the semantically closer deal: {kitchen}"
    )


# --------------------------------------------------------------------------- #
# Gap 2 — popularity as a tiebreaker
# --------------------------------------------------------------------------- #


def test_popularity_breaks_ties_between_equally_matching_deals(db):
    user = make_user(db)
    make_profile(db, user, ["electronics.tv"])
    # Same category, same price, same day, same title shape — the taste score
    # cannot separate these, so only engagement can.
    make_deal(db, 'Alpha 65" OLED 4K Smart TV', "electronics.tv", saves=0)
    make_deal(db, 'Beta 65" OLED 4K Smart TV', "electronics.tv", saves=300)

    titles = [d.title for d in load_feed(db, user, limit=2, cursor=None).deals]

    assert titles[0].startswith("Beta"), f"popularity did not break the tie: {titles}"


def test_popularity_cannot_outrank_a_category_match(db):
    """W_POPULARITY is a tiebreaker. A wildly popular off-taste deal must not
    displace an on-taste one, or the feed stops being personalized."""
    user = make_user(db)
    make_profile(db, user, ["electronics.tv"])
    make_deal(db, "Niche OLED TV", "electronics.tv", saves=0)
    make_deal(db, "Viral Kitchen Kettle", "home.kitchen", saves=100_000)

    titles = [d.title for d in load_feed(db, user, limit=2, cursor=None).deals]

    assert titles[0] == "Niche OLED TV"


def test_hides_subtract_from_engagement(db):
    """The personalised path never runs `_popularity`, so this term is its only
    exposure to the signal that people actively dismiss a deal."""
    clean = make_deal(db, "Clean TV", "electronics.tv", saves=100)
    dismissed = make_deal(db, "Dismissed TV", "electronics.tv", saves=100, hides=100)

    assert _engagement(dismissed) < _engagement(clean)


def test_engagement_is_log_scaled_not_linear(db):
    """A viral deal must not dominate every feed it matches."""
    small = make_deal(db, "Ten saves", "electronics.tv", saves=10)
    huge = make_deal(db, "Thousand saves", "electronics.tv", saves=1000)

    ratio = _engagement(huge) / _engagement(small)

    assert ratio < 4, f"100x the saves produced {ratio:.1f}x the score — not log-scaled"
    assert _engagement(huge) > _engagement(small)


def test_the_popularity_term_stays_within_its_intended_ceiling(db):
    """Documented as contributing at most ~1.5, below a category match (4.0).
    A weight that quietly outgrew its comment would be invisible otherwise."""
    from features.feed.backend.service import W_CATEGORY, W_POPULARITY

    runaway = make_deal(db, "Runaway hit", "electronics.tv", saves=1_000, votes=1_000)
    contribution = W_POPULARITY * _engagement(runaway)

    assert contribution < W_CATEGORY
    assert contribution == pytest.approx(0.25 * math.log1p(1500), abs=0.01)
