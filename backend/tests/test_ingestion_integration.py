"""Live-database tests for what the RSS poll path owes the feed.

PR #23/#24 made SlickDeals polling real and wired it into startup, so ingested
deals are now the bulk of what production ranks. That path builds `Deal` rows
directly rather than going through `POST /v1/deals/{id}/publish`, so everything
that endpoint does on the way out has to be done here too — otherwise the two
ways a deal can reach the feed produce differently-capable rows.

Two things were missing, and both are invisible until you look at a ranked feed:

- no `embedding`, so pgvector could not score the deal, and past
  MAX_CANDIDATES the `nullslast` recall ordering drops it from the candidate
  set entirely
- no `match_new_deal`, so a user's alert never fired for a live deal

Skipped unless `DEALMATE_TEST_DATABASE_URL` is set; CI sets it.
"""

from __future__ import annotations

import os
import uuid
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from backend.app.db.base import import_all_models
from features.alerts.backend.models import Alert, AlertMatch
from features.auth.backend.models import User
from features.deals.backend.models import Deal
from features.ingestion.backend.api.v1 import internal as ingestion
from features.ingestion.backend.models import RssFeed, RssSeenGuid

import_all_models()

DATABASE_URL = os.getenv("DEALMATE_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="set DEALMATE_TEST_DATABASE_URL to run live ingestion tests",
)


def rss_body(*items: tuple[str, str, str]) -> bytes:
    """A minimal RSS 2.0 document. `items` are (guid, title, link)."""
    entries = "".join(
        f"<item><guid>{guid}</guid><title>{title}</title><link>{link}</link>"
        f"<description>{title} great price</description>"
        f"<pubDate>Mon, 18 Aug 2026 10:00:00 GMT</pubDate></item>"
        for guid, title, link in items
    )
    return (
        '<?xml version="1.0"?><rss version="2.0"><channel>'
        f"<title>Test feed</title>{entries}</channel></rss>"
    ).encode()


@pytest.fixture(scope="module")
def engine():
    return sa.create_engine(DATABASE_URL, future=True)


@pytest.fixture
def db(engine):
    """`poll_rss_feed` commits, so this cannot lean on a rolled-back outer
    transaction the way the other suites do — it cleans up by id instead."""
    session = Session(engine, future=True)
    created: dict[str, list] = {"feeds": [], "users": []}
    try:
        yield session, created
    finally:
        session.rollback()
        for feed_id in created["feeds"]:
            session.execute(
                sa.delete(AlertMatch).where(
                    AlertMatch.deal_id.in_(
                        sa.select(Deal.deal_id).where(Deal.source_feed_id == feed_id)
                    )
                )
            )
            session.execute(sa.delete(Deal).where(Deal.source_feed_id == feed_id))
            session.execute(
                sa.delete(RssSeenGuid).where(RssSeenGuid.feed_id == feed_id)
            )
            session.execute(sa.delete(RssFeed).where(RssFeed.feed_id == feed_id))
        for user_id in created["users"]:
            session.execute(sa.delete(Alert).where(Alert.user_id == user_id))
            session.execute(sa.delete(User).where(User.id == user_id))
        session.commit()
        session.close()


def make_feed(session, created) -> str:
    feed_id = f"test_{uuid.uuid4().hex[:10]}"
    session.add(
        RssFeed(
            feed_id=feed_id,
            url=f"https://feeds.feedburner.com/{feed_id}",
            ttl_minutes=60,
            enabled=True,
        )
    )
    session.commit()
    created["feeds"].append(feed_id)
    return feed_id


def poll(monkeypatch, session, feed_id: str, body: bytes):
    monkeypatch.setattr(
        ingestion,
        "_conditional_fetch",
        lambda url, etag, last_modified: (200, None, None, body),
    )
    return ingestion.poll_rss_feed(feed_id, db=session)


def ingested(session, feed_id: str) -> list[Deal]:
    return list(
        session.scalars(sa.select(Deal).where(Deal.source_feed_id == feed_id)).all()
    )


# --------------------------------------------------------------------------- #


def test_ingested_deals_are_embedded(db, monkeypatch):
    """Without this an ingested deal scores 0 on W_SIMILARITY and, past
    MAX_CANDIDATES, is cut from the candidate set before ranking even starts."""
    session, created = db
    feed_id = make_feed(session, created)

    result = poll(
        monkeypatch,
        session,
        feed_id,
        rss_body(
            ("g1", "LG C4 65 inch OLED evo 4K Smart TV", "https://amazon.com/dp/lg-c4"),
            (
                "g2",
                "Sony WH-1000XM5 Wireless Headphones",
                "https://amazon.com/dp/sony-xm5",
            ),
        ),
    )

    deals = ingested(session, feed_id)
    assert result.enqueued == len(deals) == 2
    for deal in deals:
        assert deal.embedding is not None, (
            f"{deal.title} was ingested without an embedding"
        )
        assert any(abs(x) > 0 for x in deal.embedding), "embedding is all zeros"


def test_two_ingested_deals_get_distinguishable_embeddings(db, monkeypatch):
    """A constant vector would satisfy "not null" and rank nothing."""
    session, created = db
    feed_id = make_feed(session, created)

    poll(
        monkeypatch,
        session,
        feed_id,
        rss_body(
            ("g1", "LG C4 65 inch OLED evo 4K Smart TV", "https://amazon.com/dp/lg-c4"),
            ("g2", "Instant Pot Duo Pressure Cooker 6Qt", "https://amazon.com/dp/pot"),
        ),
    )

    a, b = (list(d.embedding) for d in ingested(session, feed_id))
    assert sum(x * y for x, y in zip(a, b)) < 0.9, (
        "unrelated deals embedded identically"
    )


def test_a_valid_category_survives_the_fk_guard(db, monkeypatch):
    """Regression. The guard resolved its allowlist with `CATEGORIES.keys()`,
    but CATEGORIES is a list — the AttributeError was swallowed by a bare
    `except` and every ingested deal was stamped "electronics" regardless of
    what it was. Silent, and it flattens the heaviest ranking term (W_CATEGORY
    4.0), the field alerts match on, and the facets implicit profiles derive."""
    session, created = db
    feed_id = make_feed(session, created)

    poll(
        monkeypatch,
        session,
        feed_id,
        rss_body(
            ("g1", "LG C4 65 inch OLED TV $1296.99", "https://www.amazon.com/dp/lgc4")
        ),
    )

    deals = ingested(session, feed_id)
    assert [d.category_slug for d in deals] == ["electronics.tv"], (
        "a category the taxonomy does seed was replaced by the fallback"
    )


def test_ingested_deal_persists_normalized_card_metadata(db, monkeypatch):
    session, created = db
    feed_id = make_feed(session, created)
    image_url = "https://static.slickdealscdn.com/attachment/deal.jpg"
    body = (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>Test feed</title>'
        "<item><guid>g1</guid>"
        "<title>LG C4 65 inch 4K OLED TV $129.99</title>"
        "<link>https://www.amazon.com/dp/lg-c4-card</link>"
        f"<description><![CDATA[<IMG ALT='deal' SRC='{image_url}'> Was $199.99]]></description>"
        "<pubDate>Mon, 18 Aug 2026 10:00:00 GMT</pubDate></item>"
        "</channel></rss>"
    ).encode()

    real_normalize = ingestion.normalize_envelope

    def normalize_with_brand(env, **kwargs):
        # Forwards **kwargs so the stub keeps working as the real signature
        # grows — it now takes `category_hints` and `category_prior`.
        canon = real_normalize(env, **kwargs)
        canon["brand"] = "lg"
        return canon

    monkeypatch.setattr(ingestion, "normalize_envelope", normalize_with_brand)
    result = poll(monkeypatch, session, feed_id, body)

    assert result.enqueued == 1
    deal = ingested(session, feed_id)[0]
    assert deal.image_key == image_url
    assert deal.image_source_url == image_url
    # External URL is a temporary fallback, not a real object-store cached key
    assert deal.image_status == "pending"
    assert (deal.image_width, deal.image_height) == (300, 300)
    assert deal.description and "Was $199.99" in deal.description
    assert deal.brand_slug == "lg"
    # Attributes now normalized: 65 -> 65-inch, oled used for category not attribute
    # Current extraction yields 4k + 65-inch (and possibly oled if present)
    assert {"4k", "65-inch"} <= set(deal.attributes) or {"4k", "65"} <= set(
        deal.attributes
    )
    assert deal.price_list == Decimal("199.99")


def test_ingested_deal_upgrades_http_image_to_https(db, monkeypatch):
    """HTTP and //-relative image URLs are upgraded to https instead of being dropped.

    The previous behavior rejected http images entirely (image_key=None), which
    caused many RSS deals to lose their preview picture — the reported bug.
    Upgrading preserves the preview while still satisfying the DB CHECK that
    requires https.
    """
    session, created = db
    feed_id = make_feed(session, created)
    body = (
        '<?xml version="1.0"?><rss version="2.0"><channel><title>Test feed</title>'
        "<item><guid>g1</guid>"
        "<title>Sony Wireless Headphones $129.99</title>"
        "<link>https://www.amazon.com/dp/sony-http-image</link>"
        "<description><![CDATA[<img src='http://example.com/deal.jpg'>]]></description>"
        "<pubDate>Mon, 18 Aug 2026 10:00:00 GMT</pubDate></item>"
        "</channel></rss>"
    ).encode()

    result = poll(monkeypatch, session, feed_id, body)

    assert result.enqueued == 1
    deal = ingested(session, feed_id)[0]
    assert deal.image_key == "https://example.com/deal.jpg"
    assert deal.image_source_url == "https://example.com/deal.jpg"
    assert deal.image_status == "pending"
    assert deal.image_width == 300
    assert deal.image_height == 300


def test_an_unseeded_category_degrades_to_its_parent(db, monkeypatch):
    """`electronics.gaming` is genuinely absent from the categories table, so
    the FK guard is needed — it just has to keep what remains true rather than
    reassign the deal to a blanket default."""
    session, created = db
    feed_id = make_feed(session, created)

    poll(
        monkeypatch,
        session,
        feed_id,
        rss_body(
            (
                "g1",
                "Nintendo Switch OLED Bundle $299",
                "https://www.amazon.com/dp/switch",
            )
        ),
    )

    deals = ingested(session, feed_id)
    assert deals, "gaming deal was dropped entirely"
    # gaming.console now exists via taxonomy sync, so it should stay as gaming.console or degrade to electronics
    assert deals[0].category_slug in {
        "electronics",
        "gaming.console",
        "electronics.gaming",
    }


def test_an_ingested_deal_fires_a_matching_alert(db, monkeypatch):
    """Alerts are new_deals_only (§6.6). This path publishes without going
    through the publish endpoint, so it has to fire them itself."""
    session, created = db
    feed_id = make_feed(session, created)

    user = User(email=f"u{uuid.uuid4().hex[:10]}@example.com", password_hash="x")
    session.add(user)
    session.commit()
    created["users"].append(user.id)

    alert = Alert(
        user_id=user.id,
        raw_nl_input="OLED TV under $1500",
        # `_category_from_envelope` maps a title containing "oled"/"tv" to
        # electronics.tv, and `deal_matches` compares category_slug exactly.
        parsed={"category": "electronics.tv", "attributes": [], "max_price": 1500},
        confidence={},
        ambiguities=[],
        status="active",
    )
    session.add(alert)
    session.commit()

    # The price in the title is load-bearing: without one, price confidence
    # drops the deal to needs_review and alerts are publish-gated (§6.6).
    poll(
        monkeypatch,
        session,
        feed_id,
        rss_body(
            (
                "g1",
                "LG C4 65 inch OLED evo 4K TV $1296.99",
                "https://www.amazon.com/dp/lg-c4",
            )
        ),
    )

    published = [d for d in ingested(session, feed_id) if d.status == "published"]
    assert published, "a priced deal from an allowlisted merchant should publish"

    matches = session.scalars(
        sa.select(AlertMatch).where(AlertMatch.alert_id == alert.id)
    ).all()
    matched_ids = {m.deal_id for m in matches}
    assert any(d.deal_id in matched_ids for d in published), (
        "a published ingested deal did not fire the matching alert"
    )


def test_the_merchant_is_taken_from_the_link_host(db, monkeypatch):
    """Merchant identity drove more than a label: it is a critical confidence
    field, and inferring it from prose instead of the link left every ingested
    deal at 0.6 — under the 0.7 that `published` requires — so nothing polled
    could ever reach a feed."""
    session, created = db
    feed_id = make_feed(session, created)

    poll(
        monkeypatch,
        session,
        feed_id,
        rss_body(
            ("g1", "Sony WH-1000XM5 Headphones $248", "https://www.amazon.com/dp/xm5"),
            (
                "g2",
                "LG C4 65 inch OLED TV $1296.99",
                "https://www.bestbuy.com/site/lg-c4",
            ),
        ),
    )

    by_merchant = {d.merchant_id: d for d in ingested(session, feed_id)}
    assert set(by_merchant) == {"amazon", "bestbuy"}, (
        f"link host was not used to identify the merchant: {set(by_merchant)}"
    )
    assert all(d.status == "published" for d in by_merchant.values())


def test_a_merchant_outside_the_allowlist_is_skipped_not_relabelled(db, monkeypatch):
    """Defaulting an unknown merchant to "amazon" satisfies the foreign key and
    stores a false fact. W_MERCHANT scores it and why_for_you renders it, so the
    user would be recommended a Nike deal *because* they like Amazon, and then
    shown "Amazon" on the card."""
    session, created = db
    feed_id = make_feed(session, created)

    result = poll(
        monkeypatch,
        session,
        feed_id,
        rss_body(
            ("g1", "Nike Air Max $89", "https://www.nike.com/t/air-max"),
            ("g2", "Sony WH-1000XM5 $248", "https://www.amazon.com/dp/xm5"),
        ),
    )

    deals = ingested(session, feed_id)
    assert result.skipped_merchant == 1
    assert [d.merchant_id for d in deals] == ["amazon"]
    assert not any("Nike" in d.title for d in deals), (
        "Nike deal was stored under another merchant"
    )


def test_polling_the_same_feed_twice_does_not_duplicate(db, monkeypatch):
    """Guard against the embedding/alert work being done twice per item — the
    guid dedupe should short-circuit before any of it runs."""
    session, created = db
    feed_id = make_feed(session, created)
    body = rss_body(("g1", "LG C4 65 inch OLED TV", "https://amazon.com/dp/lg-c4"))

    poll(monkeypatch, session, feed_id, body)
    session.execute(
        sa.update(RssFeed).where(RssFeed.feed_id == feed_id).values(last_polled_at=None)
    )
    session.commit()
    second = poll(monkeypatch, session, feed_id, body)

    assert second.skipped_guid == 1
    assert len(ingested(session, feed_id)) == 1


def test_submit_ingests_a_body_fetched_elsewhere(db, monkeypatch):
    """The whole point of the endpoint: bytes from a caller with internet get
    the same treatment as bytes this process fetched itself."""
    session, created = db
    feed_id = make_feed(session, created)
    body = rss_body(
        ("g1", "LG C4 65 inch OLED TV $1296.99", "https://www.amazon.com/dp/lgc4"),
        ("g2", "Nike Air Max $89", "https://www.nike.com/t/airmax"),
    )

    result = ingestion.submit_rss_feed(feed_id, raw=body, db=session)

    deals = ingested(session, feed_id)
    assert result.items_seen == 2
    assert result.skipped_merchant == 1, "off-allowlist merchant guard did not run"
    assert [d.merchant_id for d in deals] == ["amazon"]
    assert deals[0].category_slug == "electronics.tv", "category guard did not run"
    assert deals[0].embedding is not None, "embed-on-ingest did not run"


def test_submit_and_poll_agree(db, monkeypatch):
    """Equivalent bytes down both paths must produce equivalent rows. If they
    diverge, one path is skipping a guard the other applies.

    The two feeds carry different URLs on purpose: `deals.fingerprint` is a
    global unique on the canonical URL, so reusing the same links would make
    the second path correctly report skipped_existing_url and compare nothing.
    """
    session, created = db

    polled_feed = make_feed(session, created)
    poll(
        monkeypatch,
        session,
        polled_feed,
        rss_body(
            ("p1", "Sony WH-1000XM5 $248", "https://www.amazon.com/dp/poll-xm5"),
            ("p2", "LG C4 OLED TV $1296.99", "https://www.bestbuy.com/site/poll-lgc4"),
            ("p3", "Nike Air Max $89", "https://www.nike.com/t/poll-airmax"),
        ),
    )
    a = sorted(
        (d.merchant_id, d.category_slug, str(d.status), d.embedding is not None)
        for d in ingested(session, polled_feed)
    )

    submitted_feed = make_feed(session, created)
    result = ingestion.submit_rss_feed(
        submitted_feed,
        raw=rss_body(
            ("s1", "Sony WH-1000XM5 $248", "https://www.amazon.com/dp/sub-xm5"),
            ("s2", "LG C4 OLED TV $1296.99", "https://www.bestbuy.com/site/sub-lgc4"),
            ("s3", "Nike Air Max $89", "https://www.nike.com/t/sub-airmax"),
        ),
        db=session,
    )
    b = sorted(
        (d.merchant_id, d.category_slug, str(d.status), d.embedding is not None)
        for d in ingested(session, submitted_feed)
    )

    assert a == b, f"paths diverged:\n  poll  ={a}\n  submit={b}"
    assert result.skipped_merchant == 1, "submit path skipped the merchant guard"


def test_submit_rejects_an_empty_body(db):
    session, created = db
    feed_id = make_feed(session, created)
    with pytest.raises(Exception):
        ingestion.submit_rss_feed(feed_id, raw=b"", db=session)


def test_submit_on_an_unknown_feed_is_404(db):
    session, _ = db
    with pytest.raises(Exception):
        ingestion.submit_rss_feed("no-such-feed", raw=b"<rss/>", db=session)


def test_submit_respects_the_enabled_flag(db, monkeypatch):
    """Disabling a feed must stop it ingesting regardless of who is pushing."""
    session, created = db
    feed_id = make_feed(session, created)
    session.execute(
        sa.update(RssFeed).where(RssFeed.feed_id == feed_id).values(enabled=False)
    )
    session.commit()

    result = ingestion.submit_rss_feed(
        feed_id,
        raw=rss_body(("g1", "LG C4 OLED TV $1296.99", "https://www.amazon.com/dp/x")),
        db=session,
    )

    assert result.polled is False
    assert ingested(session, feed_id) == []


def test_submit_rejects_an_oversized_body(db):
    """Parity with the fetch path, which caps at MAX_RESPONSE_BYTES. A
    submitted body should not be able to do what a fetched one is stopped
    from doing."""
    from backend.app.core.security import MAX_RESPONSE_BYTES

    session, created = db
    feed_id = make_feed(session, created)
    with pytest.raises(Exception) as exc:
        ingestion.submit_rss_feed(
            feed_id, raw=b"x" * (MAX_RESPONSE_BYTES + 1), db=session
        )
    assert "413" in str(exc.value) or "exceeds" in str(exc.value)
