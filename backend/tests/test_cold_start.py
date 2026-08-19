"""Live-database tests for the onboarding-skip path.

Skipping onboarding is supported (§P0-2), and the fallback that made it
supportable — global popularity — treats every skipper as the same person.
These assert the ladder that replaces it:

    no signal        → popularity, honestly labelled fallback_popular
    some saves       → neighbours from co-saves, ranked by what they saved
    enough signal    → a derived taste profile, ranked like an onboarded user
    answered later   → the derived profile is promoted, never overwritten

Skipped unless `DEALMATE_TEST_DATABASE_URL` is set; CI sets it.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from backend.app.core.wire import utcnow
from backend.app.db.base import import_all_models
from features.auth.backend.models import User
from features.deals.backend.models import Deal
from features.feed.backend.models import BehavioralEvent, UserDealState
from features.feed.backend.service import load_feed
from features.profile.backend.embedding import (
    compute_explicit_vector,
    compute_taste_vector,
    embed_deal,
)
from features.profile.backend.implicit import MIN_SIGNAL, derive_taste
from features.profile.backend.models import TasteProfile
from features.profile.backend.recompute import (
    recompute_taste_vectors,
    refresh_implicit_profile,
)

import_all_models()

DATABASE_URL = os.getenv("DEALMATE_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set DEALMATE_TEST_DATABASE_URL to run live cold-start tests"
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


def make_user(db) -> User:
    user = User(email=f"u{uuid.uuid4().hex[:12]}@example.com", password_hash="x")
    db.add(user)
    db.flush()
    return user


def make_deal(db, title, category, *, price="500.00", saves=0, brand=None, merchant="amazon") -> Deal:
    deal = Deal(
        fingerprint=uuid.uuid4().hex * 2,
        product_key=uuid.uuid4().hex[:16],
        canonical_url=f"https://amazon.com/dp/{uuid.uuid4().hex}",
        status="published",
        source_type="user_submit",
        merchant_id=merchant,
        title=title,
        category_slug=category,
        brand_slug=brand,
        price_current=Decimal(price),
        price_currency="USD",
        attributes=[],
        published_at=NOW,
        stats_saves=saves,
        embedding=embed_deal(title, category_slug=category, brand_slug=brand),
    )
    db.add(deal)
    db.flush()
    return deal


def engage(db, user, deal, action="save", *, minutes=1):
    # Relative to the real clock, because `last_nudged_at` is stamped with
    # utcnow() — and in the *past*, because that is when real events happen.
    # Future-dating them would make every event trivially newer than the
    # watermark and quietly stop these tests exercising it at all.
    when = utcnow() - timedelta(minutes=minutes)
    db.add(
        BehavioralEvent(
            user_id=user.id,
            deal_id=deal.deal_id,
            action=action,
            client_event_id=uuid.uuid4().hex,
            occurred_at=when,
            created_at=when,
        )
    )
    if action == "save":
        db.add(
            UserDealState(
                user_id=user.id, deal_id=deal.deal_id, saved=True, updated_at=NOW
            )
        )
    db.flush()


def onboard(db, user, categories):
    explicit = compute_explicit_vector(categories, [], [], [])
    db.add(
        TasteProfile(
            user_id=user.id,
            categories=categories,
            attributes=[],
            brands=[],
            merchants=[],
            explicit_vector=explicit,
            taste_vector=compute_taste_vector(explicit, None),
            source="explicit",
            updated_at=NOW,
        )
    )
    db.flush()


# --------------------------------------------------------------------------- #
# Deriving a profile from behaviour
# --------------------------------------------------------------------------- #


def test_a_brand_new_user_gets_no_derived_profile(db):
    """One click is not a taste. Below the threshold we say we do not know."""
    user = make_user(db)
    engage(db, user, make_deal(db, "Some TV", "electronics.tv"), "open")

    assert derive_taste(db, user.id) is None


def test_enough_saves_produce_a_profile_matching_what_was_saved(db):
    user = make_user(db)
    for i in range(3):
        engage(db, user, make_deal(db, f"OLED TV {i}", "electronics.tv", brand="lg"), "save")

    derived = derive_taste(db, user.id)

    assert derived is not None
    assert "electronics.tv" in derived.categories
    assert "lg" in derived.brands
    assert derived.total_weight >= MIN_SIGNAL


def test_a_stray_click_does_not_become_a_declared_interest(db):
    """MIN_SHARE: one open among many saves must not sit in the profile beside
    the categories the user actually engages with."""
    user = make_user(db)
    for i in range(6):
        engage(db, user, make_deal(db, f"OLED TV {i}", "electronics.tv"), "save")
    engage(db, user, make_deal(db, "Cordless Drill", "tools.power"), "open")

    derived = derive_taste(db, user.id)

    assert "electronics.tv" in derived.categories
    assert "tools.power" not in derived.categories


def test_hiding_deals_pulls_a_category_out_of_the_profile(db):
    """A rejection says as much about taste as a save, so a category the user
    dismisses more than they keep must not survive as a stated interest.

    Equal saves and hides is deliberately *not* the case asserted — that is
    genuine ambiguity, and resolving it either way would be a coin flip
    dressed up as a signal."""
    user = make_user(db)
    for i in range(3):
        engage(db, user, make_deal(db, f"OLED TV {i}", "electronics.tv"), "save")
    for i in range(3):
        engage(db, user, make_deal(db, f"Kettle {i}", "home.kitchen"), "save")
    for i in range(6):
        engage(db, user, make_deal(db, f"Kettle hide {i}", "home.kitchen"), "hide")

    derived = derive_taste(db, user.id)

    assert "electronics.tv" in derived.categories
    assert "home.kitchen" not in derived.categories, "net-rejected category survived"


def test_the_price_band_ignores_one_aspirational_click(db):
    """Percentile, not min-max: a single $9,000 save must not widen the band
    until it stops excluding anything."""
    user = make_user(db)
    for i in range(6):
        engage(db, user, make_deal(db, f"TV {i}", "electronics.tv", price="400.00"), "save")
    engage(db, user, make_deal(db, "Flagship TV", "electronics.tv", price="9000.00"), "save")

    derived = derive_taste(db, user.id)

    assert derived.price_max is not None
    assert derived.price_max < Decimal(2000), f"band blown out to {derived.price_max}"


# --------------------------------------------------------------------------- #
# The job builds and maintains them
# --------------------------------------------------------------------------- #


def test_the_job_creates_a_profile_for_a_user_who_never_onboarded(db):
    """Without this pass the user has no taste_profiles row, and
    find_similar_users only scans that table — so they stay invisible to
    collaborative filtering both as a subject and as a neighbour."""
    user = make_user(db)
    for i in range(3):
        engage(db, user, make_deal(db, f"OLED TV {i}", "electronics.tv"), "save")

    examined, moved = recompute_taste_vectors(db)
    db.flush()

    profile = db.get(TasteProfile, user.id)
    assert (examined, moved) == (1, 1)
    assert profile is not None
    assert profile.source == "implicit"
    assert profile.signal_count == 3
    assert profile.taste_vector is not None


def test_the_job_never_overwrites_answers_the_user_gave(db):
    """The one failure mode this mechanism must not have."""
    user = make_user(db)
    onboard(db, user, ["electronics.tv"])
    for i in range(4):
        engage(db, user, make_deal(db, f"Kettle {i}", "home.kitchen"), "save")

    recompute_taste_vectors(db)
    db.flush()
    profile = db.get(TasteProfile, user.id)

    assert profile.source == "explicit"
    assert profile.categories == ["electronics.tv"], "stated answers were overwritten"


def test_refresh_declines_to_touch_an_explicit_profile(db):
    user = make_user(db)
    onboard(db, user, ["electronics.tv"])
    for i in range(4):
        engage(db, user, make_deal(db, f"Kettle {i}", "home.kitchen"), "save")

    assert refresh_implicit_profile(db, user.id) is None


def test_answering_onboarding_promotes_a_derived_profile(db):
    """Otherwise the nightly job would re-derive facets over the user's own
    answers on its next run."""
    user = make_user(db)
    for i in range(3):
        engage(db, user, make_deal(db, f"Kettle {i}", "home.kitchen"), "save")
    recompute_taste_vectors(db)
    db.flush()
    assert db.get(TasteProfile, user.id).source == "implicit"

    # Simulate PUT /v1/users/me/taste on the existing row.
    profile = db.get(TasteProfile, user.id)
    profile.categories = ["electronics.tv"]
    profile.source = "explicit"
    profile.signal_count = 0
    db.flush()

    recompute_taste_vectors(db, force=True)
    db.flush()

    profile = db.get(TasteProfile, user.id)
    assert profile.source == "explicit"
    assert profile.categories == ["electronics.tv"]


def test_a_derived_profile_is_re_derived_as_taste_moves(db):
    """A stale inference is worse than a stale answer — the user never said it,
    so nothing entitles it to persist."""
    user = make_user(db)
    for i in range(3):
        engage(db, user, make_deal(db, f"OLED TV {i}", "electronics.tv"), "save", minutes=200 + i)
    recompute_taste_vectors(db)
    db.flush()
    assert "electronics.tv" in db.get(TasteProfile, user.id).categories

    # The job ran, then the user carried on. Backdating the watermark is what
    # makes that ordering real: without it the second batch of saves is older
    # than the stamp the first run just wrote, and the job would be right to
    # ignore them. This is the sequence the watermark exists to handle.
    db.execute(
        sa.update(TasteProfile)
        .where(TasteProfile.user_id == user.id)
        .values(last_nudged_at=utcnow() - timedelta(days=1))
    )
    db.flush()

    for i in range(10):
        engage(db, user, make_deal(db, f"Kettle {i}", "home.kitchen"), "save", minutes=i)
    recompute_taste_vectors(db)
    db.flush()

    assert "home.kitchen" in db.get(TasteProfile, user.id).categories


def test_the_watermark_suppresses_a_rerun_with_no_new_engagement(db):
    """The other half of the same mechanism, and the one the future-dated
    timestamps in an earlier draft of this file quietly stopped testing: a
    nightly run over a quiet night must not re-embed the user table."""
    user = make_user(db)
    for i in range(3):
        engage(db, user, make_deal(db, f"OLED TV {i}", "electronics.tv"), "save", minutes=i)

    assert recompute_taste_vectors(db)[0] == 1
    db.flush()
    assert recompute_taste_vectors(db)[0] == 0, "job reselected a profile with no new events"


# --------------------------------------------------------------------------- #
# What the feed actually returns
# --------------------------------------------------------------------------- #


def test_a_signalless_user_still_gets_the_popularity_feed(db):
    user = make_user(db)
    make_deal(db, "Popular", "electronics.tv", saves=50)

    feed = load_feed(db, user, limit=3, cursor=None)

    assert feed.personalization == "fallback_popular"
    assert feed.profile_type == "none"
    assert feed.needs_onboarding is True
    assert feed.deals


def test_co_saves_alone_produce_a_neighbour_ranked_feed(db):
    """The cold-start requirement: before any profile exists, a user who has
    saved anything should see what people who saved the same thing also saved."""
    neighbour = make_user(db)
    onboard(db, neighbour, ["home.kitchen"])
    shared = make_deal(db, "Shared Kettle", "home.kitchen")
    neighbour_pick = make_deal(db, "Neighbour Pick Grinder", "home.kitchen", saves=1)
    engage(db, neighbour, shared, "save")
    engage(db, neighbour, neighbour_pick, "save")

    # A far more popular deal the neighbour has nothing to do with.
    make_deal(db, "Unrelated Blockbuster", "electronics.tv", saves=400)

    newcomer = make_user(db)
    engage(db, newcomer, shared, "save")

    feed = load_feed(db, newcomer, limit=5, cursor=None)
    titles = [d.title for d in feed.deals]

    assert feed.personalization == "similar_users"
    assert feed.profile_type == "none", "no profile derived yet — this is co-save only"
    assert feed.similar_users, "no neighbour found from a shared save"
    # Favourite pins first; the neighbour's pick must beat the popular unrelated one.
    assert titles.index("Neighbour Pick Grinder") < titles.index("Unrelated Blockbuster")


def test_an_explicit_profile_that_ranks_nothing_still_prompts(db):
    """Regression. Deciding the prompt from `source` alone let an explicit row
    with no usable facets through: the user got the popularity feed *and* no
    offer to fix it, which is the one state onboarding-skip must never become
    permanent in."""
    user = make_user(db)
    db.add(
        TasteProfile(
            user_id=user.id,
            categories=[],
            attributes=[],
            brands=[],
            merchants=[],
            source="explicit",
            updated_at=NOW,
        )
    )
    db.flush()
    make_deal(db, "Anything", "electronics.tv", saves=5)

    feed = load_feed(db, user, limit=2, cursor=None)

    assert feed.personalization == "fallback_popular"
    assert feed.needs_onboarding is True, "user left with no profile and no way out"


def test_two_profileless_users_only_match_once_the_job_has_run(db):
    """A known limit of collaborative filtering here, pinned so it is a decision
    rather than a surprise.

    `find_similar_users` scans `taste_profiles` for candidates, so a neighbour
    is only findable once they *have* a profile. Two people who both skipped
    onboarding and saved the same deal therefore cannot see each other until
    the job derives one for at least one of them. Widening the scan to every
    user with a save would fix the window at the cost of an unbounded scan on
    every cold-start feed request — the exact shape that was just removed from
    this path — so the job closes it instead.
    """
    shared = make_deal(db, "LG C4 OLED TV", "electronics.tv")
    neighbour = make_user(db)
    for extra in range(2):
        engage(db, neighbour, make_deal(db, f"Other TV {extra}", "electronics.tv"), "save")
    engage(db, neighbour, shared, "save")

    newcomer = make_user(db)
    engage(db, newcomer, shared, "save")

    assert load_feed(db, newcomer, limit=3, cursor=None).similar_users == [], (
        "neighbour was found before either had a profile"
    )

    recompute_taste_vectors(db)
    db.flush()

    feed = load_feed(db, newcomer, limit=3, cursor=None)
    assert feed.similar_users, "job derived a profile but the neighbour is still invisible"
    assert feed.personalization == "similar_users"


def test_a_derived_profile_switches_the_feed_to_the_taste_path(db):
    user = make_user(db)
    for i in range(3):
        engage(db, user, make_deal(db, f"OLED TV {i}", "electronics.tv"), "save")
    recompute_taste_vectors(db)
    db.flush()

    feed = load_feed(db, user, limit=3, cursor=None)

    assert feed.personalization in {"taste_vector", "taste_vector_collab"}
    assert feed.profile_type == "implicit"
    assert feed.signal_count == 3
    # Still offered onboarding: a guess is beatable in thirty seconds.
    assert feed.needs_onboarding is True


def test_an_onboarded_user_is_not_nagged(db):
    user = make_user(db)
    onboard(db, user, ["electronics.tv"])
    make_deal(db, "OLED TV", "electronics.tv")

    feed = load_feed(db, user, limit=3, cursor=None)

    assert feed.profile_type == "explicit"
    assert feed.needs_onboarding is False


def test_an_anonymous_visitor_gets_no_neighbours(db):
    """Collab reads other users' saves; there is nobody to compare a visitor to,
    and running it would leak the shape of other people's behaviour for free."""
    make_deal(db, "Popular", "electronics.tv", saves=10)

    feed = load_feed(db, None, limit=3, cursor=None)

    assert feed.personalization == "fallback_popular"
    assert feed.similar_users == []
    assert feed.needs_onboarding is False


def test_events_from_deleted_users_are_not_cold_start_candidates(db):
    """§4 retention keeps a deleted user's events as anonymous rows
    (behavioral_events.user_id is ON DELETE SET NULL). Those rows belong to
    nobody, so they must not consume a slot against MAX_COLD_START_PER_RUN —
    and the NULL identity made SQLAlchemy warn on every production run."""
    ghost = make_user(db)
    for i in range(3):
        engage(db, ghost, make_deal(db, f"Orphan TV {i}", "electronics.tv"), "save")
    # Deleting the user anonymises the events rather than removing them.
    db.execute(sa.text("DELETE FROM users WHERE id = :u"), {"u": ghost.id})
    db.flush()

    orphaned = db.scalar(
        sa.text("SELECT count(*) FROM behavioral_events WHERE user_id IS NULL")
    )
    assert orphaned == 3, "precondition: events should survive deletion, anonymised"

    examined, _ = recompute_taste_vectors(db)

    assert examined == 0, "anonymous events produced a candidate"
