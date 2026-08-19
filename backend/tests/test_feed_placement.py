"""Live-database tests for feed placement — favourites, alerts, and the
skipped-onboarding path.

These are the guarantees the product is built on ("personalized deal
recommendation"), and none of them can be asserted against a mock: they are all
statements about what a join over `user_deal_states`, `alerts` and
`alert_matches` returns, so they need a real database with the real schema.

Skipped unless `DEALMATE_TEST_DATABASE_URL` points at a migrated database. CI
sets it (.github/workflows/backend.yml), so these run on every push. Locally:

    docker exec <pg> psql -U dealmate -d dealmate -c 'CREATE DATABASE dealmate_test'
    DATABASE_URL=postgresql://dealmate:dealmate@localhost:5432/dealmate_test \\
      alembic -c backend/alembic.ini upgrade head
    DEALMATE_TEST_DATABASE_URL=postgresql://dealmate:dealmate@localhost:5432/dealmate_test \\
      pytest backend/tests/test_feed_placement.py
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from backend.app.db.base import import_all_models
from features.alerts.backend.models import Alert, AlertMatch
from features.auth.backend.models import User
from features.deals.backend.models import Deal
from features.feed.backend.models import UserDealState
from features.feed.backend.service import load_feed
from features.profile.backend.models import TasteProfile

# `deals` foreign-keys `rss_feeds`, which none of the imports above pull in.
# Without the full registry SQLAlchemy cannot resolve the mapper.
import_all_models()

DATABASE_URL = os.getenv("DEALMATE_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set DEALMATE_TEST_DATABASE_URL to run live feed tests"
)

NOW = datetime(2026, 8, 18, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def engine():
    return sa.create_engine(DATABASE_URL, future=True)


@pytest.fixture
def db(engine):
    """A session on a transaction that is always rolled back, so the tests can
    run against a shared database without leaving anything behind."""
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, future=True)
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


# --------------------------------------------------------------------------- #
# Builders
# --------------------------------------------------------------------------- #


def make_user(db: Session, email: str | None = None) -> User:
    user = User(
        email=email or f"u{uuid.uuid4().hex[:12]}@example.com",
        password_hash="argon2id$fake",
    )
    db.add(user)
    db.flush()
    return user


def make_deal(
    db: Session,
    *,
    title: str,
    category: str = "electronics.tv",
    price: Decimal = Decimal("999.00"),
    saves: int = 0,
    published_offset_days: int = 0,
    attributes: list[str] | None = None,
) -> Deal:
    deal = Deal(
        fingerprint=uuid.uuid4().hex * 2,
        product_key=uuid.uuid4().hex[:16],
        canonical_url=f"https://amazon.com/dp/{uuid.uuid4().hex}",
        status="published",
        source_type="user_submit",
        merchant_id="amazon",
        title=title,
        category_slug=category,
        brand_slug="lg",
        price_current=price,
        price_currency="USD",
        attributes=attributes or [],
        published_at=NOW - timedelta(days=published_offset_days),
        stats_saves=saves,
    )
    db.add(deal)
    db.flush()
    return deal


def save_deal(db: Session, user: User, deal: Deal) -> None:
    db.add(
        UserDealState(user_id=user.id, deal_id=deal.deal_id, saved=True, updated_at=NOW)
    )
    db.flush()


def hide_deal(db: Session, user: User, deal: Deal) -> None:
    db.add(
        UserDealState(user_id=user.id, deal_id=deal.deal_id, hidden=True, updated_at=NOW)
    )
    db.flush()


def make_alert(
    db: Session, user: User, deal: Deal, *, text: str = "oled tv under 1500", status: str = "active"
) -> Alert:
    alert = Alert(
        user_id=user.id,
        raw_nl_input=text,
        parsed={"category": deal.category_slug, "attributes": [], "max_price": None},
        confidence={},
        ambiguities=[],
        status=status,
    )
    db.add(alert)
    db.flush()
    db.add(AlertMatch(alert_id=alert.id, deal_id=deal.deal_id, matched_at=NOW))
    db.flush()
    return alert


def make_taste(db: Session, user: User) -> TasteProfile:
    profile = TasteProfile(
        user_id=user.id,
        categories=["electronics.tv"],
        attributes=[],
        brands=[],
        merchants=["amazon"],
    )
    db.add(profile)
    db.flush()
    return profile


def titles(feed) -> list[str]:
    return [d.title for d in feed.deals]


# --------------------------------------------------------------------------- #
# Skipped onboarding — the default feed is a ranking, not a dump
# --------------------------------------------------------------------------- #


def test_skipped_onboarding_gets_highest_ranked_deals_first(db):
    """No taste profile is a supported state, not a degraded one. The user still
    gets the best deals available, ordered by engagement."""
    user = make_user(db)
    make_deal(db, title="Unloved", saves=0)
    make_deal(db, title="Most saved", saves=50)
    make_deal(db, title="Somewhat saved", saves=10)

    feed = load_feed(db, user, limit=10, cursor=None)

    assert feed.personalization == "fallback_popular"
    assert feed.needs_onboarding is True, "a signed-in user with no taste profile"
    assert titles(feed)[:3] == ["Most saved", "Somewhat saved", "Unloved"]


def test_anonymous_visitor_is_not_nagged_about_onboarding(db):
    make_deal(db, title="Anything", saves=1)
    feed = load_feed(db, None, limit=10, cursor=None)
    assert feed.needs_onboarding is False


# --------------------------------------------------------------------------- #
# Favourites open the page
# --------------------------------------------------------------------------- #


def test_favourites_are_pinned_to_the_top(db):
    """The explicit requirement: whatever the user kept in favourites opens the
    deals page, regardless of how the rest of the feed ranks."""
    user = make_user(db)
    make_deal(db, title="Wildly popular", saves=500)
    favourite = make_deal(db, title="My favourite", saves=0)
    save_deal(db, user, favourite)

    feed = load_feed(db, user, limit=10, cursor=None)

    assert titles(feed)[0] == "My favourite"
    assert feed.deals[0].viewer_state.saved is True


def test_favourites_are_pinned_on_the_personalized_path_too(db):
    user = make_user(db)
    make_taste(db, user)
    make_deal(db, title="Perfect taste match", saves=100)
    favourite = make_deal(db, title="My favourite", category="home", saves=0)
    save_deal(db, user, favourite)

    feed = load_feed(db, user, limit=10, cursor=None)

    assert titles(feed)[0] == "My favourite"


def test_favourite_beyond_the_candidate_cap_is_still_pinned(db, monkeypatch):
    """Recall is capped at MAX_CANDIDATES. A favourite past the cut must still be
    topped up by id, or the pin silently stops working once the corpus grows."""
    from features.feed.backend import service

    monkeypatch.setattr(service, "MAX_CANDIDATES", 2)

    user = make_user(db)
    for i in range(5):
        make_deal(db, title=f"Popular {i}", saves=100 + i)
    # Zero engagement and oldest, so it sorts last on every axis recall uses.
    favourite = make_deal(db, title="Forgotten favourite", saves=0, published_offset_days=900)
    save_deal(db, user, favourite)

    feed = service.load_feed(db, user, limit=10, cursor=None)

    assert titles(feed)[0] == "Forgotten favourite"


def test_hiding_a_deal_beats_having_saved_it(db):
    """Hide is the stronger, more recent statement — §F4 says it applies on the
    very next request, and a stale save must not resurrect it."""
    user = make_user(db)
    make_deal(db, title="Visible", saves=1)
    deal = make_deal(db, title="Saved then hidden", saves=0)
    db.add(
        UserDealState(
            user_id=user.id, deal_id=deal.deal_id, saved=True, hidden=True, updated_at=NOW
        )
    )
    db.flush()

    feed = load_feed(db, user, limit=10, cursor=None)

    assert "Saved then hidden" not in titles(feed)


# --------------------------------------------------------------------------- #
# Alerts shape the feed
# --------------------------------------------------------------------------- #


def test_alert_matches_outrank_more_popular_unrelated_deals(db):
    user = make_user(db)
    make_deal(db, title="Popular but unasked for", saves=400)
    wanted = make_deal(db, title="What I asked for", category="home", saves=0)
    make_alert(db, user, wanted, text="cheap sofa")

    feed = load_feed(db, user, limit=10, cursor=None)

    assert titles(feed)[0] == "What I asked for"


def test_favourites_outrank_alert_matches(db):
    """Tier order, stated as a test so it cannot drift silently."""
    user = make_user(db)
    alerted = make_deal(db, title="Alert match", saves=10)
    make_alert(db, user, alerted)
    favourite = make_deal(db, title="Favourite", saves=0)
    save_deal(db, user, favourite)

    feed = load_feed(db, user, limit=10, cursor=None)

    assert titles(feed)[:2] == ["Favourite", "Alert match"]


def test_a_paused_alert_stops_shaping_the_feed(db):
    user = make_user(db)
    make_deal(db, title="Popular", saves=400)
    quiet = make_deal(db, title="Paused alert match", category="home", saves=0)
    make_alert(db, user, quiet, status="paused")

    feed = load_feed(db, user, limit=10, cursor=None)

    assert titles(feed)[0] == "Popular"


def test_one_users_alert_does_not_shape_another_users_feed(db):
    owner = make_user(db)
    stranger = make_user(db)
    make_deal(db, title="Popular", saves=400)
    wanted = make_deal(db, title="Owner's alert match", category="home", saves=0)
    make_alert(db, owner, wanted)

    feed = load_feed(db, stranger, limit=10, cursor=None)

    assert titles(feed)[0] == "Popular"


# --------------------------------------------------------------------------- #
# Explanations survive the non-onboarded path
# --------------------------------------------------------------------------- #


def test_saved_and_alerted_deals_are_explained_without_a_taste_profile(db):
    """§8.5 wants every surfaced card to say why it is there. Before, a user who
    skipped onboarding got no explanation on any card; a favourite and an alert
    match can both be explained from what the user stated outright."""
    user = make_user(db)
    favourite = make_deal(db, title="Favourite", saves=0)
    save_deal(db, user, favourite)
    alerted = make_deal(db, title="Alerted", category="home", saves=0)
    make_alert(db, user, alerted, text="cheap sofa")
    make_deal(db, title="Just popular", saves=99)

    feed = load_feed(db, user, limit=10, cursor=None)
    by_title = {d.title: d for d in feed.deals}

    assert by_title["Favourite"].why_for_you is not None
    assert by_title["Favourite"].why_for_you.saved_pin is True
    assert "favourites" in by_title["Favourite"].why_for_you.display.lower()

    assert by_title["Alerted"].why_for_you is not None
    assert by_title["Alerted"].why_for_you.matched_alerts == ["cheap sofa"]
    assert "cheap sofa" in by_title["Alerted"].why_for_you.display

    # Unchanged: a deal with nothing explicit behind it still says nothing.
    assert by_title["Just popular"].why_for_you is None


def test_alert_text_is_sanitized_before_it_reaches_the_display_string(db):
    """`display` is rendered verbatim by the client and alert text is the only
    part of it a user controls, so it is the one XSS vector in this path."""
    user = make_user(db)
    deal = make_deal(db, title="Target", saves=0)
    make_alert(db, user, deal, text="<script>alert(1)</script>OLED TV")

    feed = load_feed(db, user, limit=10, cursor=None)
    why = feed.deals[0].why_for_you

    assert why is not None
    assert "<script>" not in why.display
    assert "OLED TV" in why.display


def test_why_for_you_never_leaks_ranking_jargon(db):
    """§8.5, extended to the new strings."""
    user = make_user(db)
    deal = make_deal(db, title="Target", saves=0)
    save_deal(db, user, deal)
    make_alert(db, user, deal, text="oled tv")

    feed = load_feed(db, user, limit=10, cursor=None)
    display = feed.deals[0].why_for_you.display.lower()

    for banned in ("cosine", "vector", "embedding", "score", "tier", "rank"):
        assert banned not in display
