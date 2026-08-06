"""Live-database tests for the behaviour the schema is supposed to guarantee.

The point of pushing rules into the database is that they hold even when the
application forgets them, so these assert the database rejects bad data rather
than trusting a code path to prevent it.

Skipped unless `DEALMATE_TEST_DATABASE_URL` points at a migrated database:

    docker run -d --rm --name dealmate-pgtest \\
      -e POSTGRES_USER=dealmate -e POSTGRES_PASSWORD=dealmate -e POSTGRES_DB=dealmate \\
      -p 55432:5432 ankane/pgvector:latest
    DATABASE_URL=postgresql://dealmate:dealmate@localhost:55432/dealmate \\
      alembic -c backend/alembic.ini upgrade head
    DEALMATE_TEST_DATABASE_URL=postgresql://dealmate:dealmate@localhost:55432/dealmate \\
      pytest backend/tests/test_schema_integration.py
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

import pytest
import sqlalchemy as sa

DATABASE_URL = os.getenv("DEALMATE_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set DEALMATE_TEST_DATABASE_URL to run live schema tests"
)


@pytest.fixture(scope="module")
def engine():
    return sa.create_engine(DATABASE_URL, future=True)


@pytest.fixture
def conn(engine):
    """Each test runs inside a transaction that is always rolled back."""
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()


def _make_user(conn, email: str = "test@example.com") -> uuid.UUID:
    return conn.execute(
        sa.text(
            "INSERT INTO users (email, password_hash) VALUES (:email, 'argon2id$fake') "
            "RETURNING id"
        ),
        {"email": email},
    ).scalar_one()


DEAL_INSERT = sa.text(
    """
    INSERT INTO deals (
        fingerprint, product_key, canonical_url, status, source_type,
        submitted_by_user_id, merchant_id, title, category_slug, brand_slug,
        price_current, price_list, price_currency, expires_at, expiry_confidence,
        attributes, published_at, duplicate_of_deal_id, retry_count,
        image_status, image_key, price_historic_low
    ) VALUES (
        :fingerprint, :product_key, :canonical_url, CAST(:status AS deal_status),
        CAST(:source_type AS source_type), :user_id, :merchant_id, :title, :category_slug,
        :brand_slug,
        :price_current, :price_list, :price_currency, :expires_at, :expiry_confidence,
        :attributes, :published_at, :duplicate_of, :retry_count,
        CAST(:image_status AS image_status), :image_key, :historic_low
    ) RETURNING deal_id, price_discount_pct, show_expiry
    """
)


def _deal_params(**overrides):
    params = {
        "fingerprint": "b" * 64,
        "product_key": "lg-oled65c4pua",
        "canonical_url": f"https://amazon.com/dp/{uuid.uuid4().hex}",
        "status": "needs_review",
        "source_type": "user_submit",
        "user_id": None,
        "merchant_id": "amazon",
        "title": 'LG C4 65" OLED evo 4K Smart TV (2024)',
        "category_slug": "electronics.tv",
        "brand_slug": "lg",
        "price_current": "1296.99",
        "price_list": "2699.99",
        "price_currency": "USD",
        "expires_at": None,
        "expiry_confidence": 0.0,
        "attributes": ["oled", "65-inch"],
        "published_at": None,
        "duplicate_of": None,
        "retry_count": 0,
        "image_status": "pending",
        "image_key": None,
        "historic_low": None,
    }
    params.update(overrides)
    return params


def _insert_deal(conn, **overrides):
    return conn.execute(DEAL_INSERT, _deal_params(**overrides)).one()


# --------------------------------------------------------------------------- #
# Generated columns
# --------------------------------------------------------------------------- #


def test_discount_pct_is_derived_from_the_prices(conn):
    _, discount_pct, _ = _insert_deal(conn)
    # (2699.99 - 1296.99) / 2699.99 = 51.96% -> 52
    assert discount_pct == 52


def test_discount_pct_is_null_without_a_list_price(conn):
    _, discount_pct, _ = _insert_deal(conn, price_list=None)
    assert discount_pct is None


def test_discount_pct_is_null_when_list_price_is_zero(conn):
    """Guards the division — a zero was-price must not raise or return infinity."""
    _, discount_pct, _ = _insert_deal(conn, price_list="0.00")
    assert discount_pct is None


@pytest.mark.parametrize(
    ("confidence", "expected"),
    [(0.62, False), (0.70, True), (0.95, True)],
)
def test_show_expiry_gates_on_the_confidence_threshold(conn, confidence, expected):
    """§8.1: never show a guessed date as fact."""
    _, _, show_expiry = _insert_deal(
        conn,
        expires_at=datetime(2026, 8, 11, 6, 59, tzinfo=timezone.utc),
        expiry_confidence=confidence,
    )
    assert show_expiry is expected


def test_show_expiry_is_false_without_a_date(conn):
    _, _, show_expiry = _insert_deal(conn)
    assert show_expiry is False


def test_generated_columns_reject_direct_writes(conn):
    with pytest.raises(sa.exc.ProgrammingError):
        conn.execute(sa.text("UPDATE deals SET price_discount_pct = 99"))


# --------------------------------------------------------------------------- #
# CHECK constraints
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"price_currency": "EUR"}, "ck_deals_mvp_usd_only"),
        ({"historic_low": "999.00"}, "ck_deals_historic_low_reserved"),
        ({"retry_count": 4}, "ck_deals_retry_bounded"),
        ({"attributes": [f"a{i}" for i in range(21)]}, "ck_deals_attributes_bounded"),
        ({"status": "published", "published_at": None}, "ck_deals_published_has_timestamp"),
        ({"status": "duplicate", "duplicate_of": None}, "ck_deals_duplicate_has_target"),
        ({"expiry_confidence": 0.8, "expires_at": None}, "ck_deals_expiry_confidence_zero"),
        ({"expiry_confidence": 1.5}, "ck_deals_expiry_confidence_range"),
        ({"price_current": "-1.00"}, "ck_deals_price_current_non_negative"),
        ({"fingerprint": "not-a-sha"}, "ck_deals_fingerprint_format"),
        ({"title": ""}, "ck_deals_title_length"),
        ({"image_status": "cached", "image_key": None}, "ck_deals_cached_image_has_key"),
        ({"source_type": "rss"}, "ck_deals_source_rss_has_feed"),
    ],
)
def test_database_rejects_invalid_deals(conn, overrides, constraint):
    with pytest.raises(sa.exc.IntegrityError) as excinfo:
        _insert_deal(conn, **overrides)
    assert constraint in str(excinfo.value)


def test_money_keeps_two_decimal_places_exactly(conn):
    """numeric(12,2), not float — 0.1 + 0.2 problems have no place in a price."""
    deal_id, _, _ = _insert_deal(conn, price_current="0.10", price_list="0.30")
    total = conn.execute(
        sa.text("SELECT price_current + price_list FROM deals WHERE deal_id = :id"),
        {"id": deal_id},
    ).scalar_one()
    assert str(total) == "0.40"


# --------------------------------------------------------------------------- #
# Uniqueness — the guarantees the doc says are constraints, not code paths
# --------------------------------------------------------------------------- #


def test_canonical_url_is_unique(conn):
    """Dedupe layer 1."""
    url = f"https://amazon.com/dp/{uuid.uuid4().hex}"
    _insert_deal(conn, canonical_url=url)
    with pytest.raises(sa.exc.IntegrityError):
        _insert_deal(conn, canonical_url=url)


def test_duplicate_digest_send_is_a_database_error(conn):
    """The Readiness Review's duplicate-send protection."""
    user_id = _make_user(conn, f"digest-{uuid.uuid4().hex}@example.com")
    insert = sa.text(
        "INSERT INTO digest_sends (user_id, week_key, payload) "
        "VALUES (:user_id, '2026-W32', '{}'::jsonb)"
    )
    conn.execute(insert, {"user_id": user_id})
    with pytest.raises(sa.exc.IntegrityError) as excinfo:
        conn.execute(insert, {"user_id": user_id})
    assert "uq_digest_sends_user_id_week_key" in str(excinfo.value)


def test_event_retry_collides_instead_of_double_counting(conn):
    user_id = _make_user(conn, f"events-{uuid.uuid4().hex}@example.com")
    deal_id, _, _ = _insert_deal(conn, user_id=user_id)
    insert = sa.text(
        "INSERT INTO behavioral_events (user_id, deal_id, action, client_event_id, occurred_at) "
        "VALUES (:user_id, :deal_id, 'save', 'evt-1', now())"
    )
    conn.execute(insert, {"user_id": user_id, "deal_id": deal_id})
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(insert, {"user_id": user_id, "deal_id": deal_id})


def test_alert_match_fanout_is_idempotent(conn):
    user_id = _make_user(conn, f"alerts-{uuid.uuid4().hex}@example.com")
    deal_id, _, _ = _insert_deal(conn, user_id=user_id)
    alert_id = conn.execute(
        sa.text(
            "INSERT INTO alerts (user_id, raw_nl_input, parsed) "
            "VALUES (:user_id, '65-inch OLED under $800', '{}'::jsonb) RETURNING id"
        ),
        {"user_id": user_id},
    ).scalar_one()
    insert = sa.text(
        "INSERT INTO alert_matches (alert_id, deal_id) VALUES (:alert_id, :deal_id)"
    )
    conn.execute(insert, {"alert_id": alert_id, "deal_id": deal_id})
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(insert, {"alert_id": alert_id, "deal_id": deal_id})


def test_email_uniqueness_is_case_insensitive(conn):
    """citext — 'Ada@x.com' and 'ada@x.com' are one account, not two."""
    address = f"Ada-{uuid.uuid4().hex}@Example.com"
    _make_user(conn, address)
    with pytest.raises(sa.exc.IntegrityError):
        _make_user(conn, address.lower())


# --------------------------------------------------------------------------- #
# Retention — the research asset must survive deletion
# --------------------------------------------------------------------------- #


def test_deleting_a_user_anonymises_corrections_instead_of_removing_them(conn):
    user_id = _make_user(conn, f"gdpr-{uuid.uuid4().hex}@example.com")
    deal_id, _, _ = _insert_deal(conn, user_id=user_id)
    correction_id = conn.execute(
        sa.text(
            "INSERT INTO correction_events (deal_id, user_id, field_path, source_type) "
            "VALUES (:deal_id, :user_id, 'price.list', 'user_submit') RETURNING id"
        ),
        {"deal_id": deal_id, "user_id": user_id},
    ).scalar_one()

    conn.execute(sa.text("DELETE FROM users WHERE id = :id"), {"id": user_id})

    row = conn.execute(
        sa.text("SELECT user_id, field_path FROM correction_events WHERE id = :id"),
        {"id": correction_id},
    ).one()
    assert row.user_id is None
    assert row.field_path == "price.list"


def test_deal_with_corrections_cannot_be_deleted(conn):
    """RESTRICT guards the benchmark: dropping a deal must not destroy its labels."""
    deal_id, _, _ = _insert_deal(conn)
    conn.execute(
        sa.text(
            "INSERT INTO correction_events (deal_id, field_path, source_type) "
            "VALUES (:deal_id, 'title', 'user_submit')"
        ),
        {"deal_id": deal_id},
    )
    with pytest.raises(sa.exc.IntegrityError):
        conn.execute(sa.text("DELETE FROM deals WHERE deal_id = :id"), {"id": deal_id})


@pytest.mark.parametrize(
    "overrides",
    [
        {"category_slug": "does.not-exist"},
        {"merchant_id": "sketchy-deals"},
        {"brand_slug": "no-such-brand"},
    ],
    ids=["category", "merchant", "brand"],
)
def test_unknown_taxonomy_values_are_rejected_by_foreign_keys(conn, overrides):
    with pytest.raises(sa.exc.IntegrityError):
        _insert_deal(conn, **overrides)


# --------------------------------------------------------------------------- #
# pgvector
# --------------------------------------------------------------------------- #


def test_vector_columns_accept_and_compare_embeddings(conn):
    user_id = _make_user(conn, f"vec-{uuid.uuid4().hex}@example.com")
    vector = "[" + ",".join(["0.1"] * 384) + "]"
    conn.execute(
        sa.text(
            "INSERT INTO taste_profiles (user_id, taste_vector) "
            "VALUES (:user_id, CAST(:vec AS vector))"
        ),
        {"user_id": user_id, "vec": vector},
    )
    distance = conn.execute(
        sa.text(
            "SELECT taste_vector <=> CAST(:vec AS vector) FROM taste_profiles "
            "WHERE user_id = :user_id"
        ),
        {"user_id": user_id, "vec": vector},
    ).scalar_one()
    assert distance == pytest.approx(0.0, abs=1e-6)


def test_wrong_dimension_vector_is_rejected(conn):
    user_id = _make_user(conn, f"dim-{uuid.uuid4().hex}@example.com")
    with pytest.raises(sa.exc.DataError):
        conn.execute(
            sa.text(
                "INSERT INTO taste_profiles (user_id, taste_vector) "
                "VALUES (:user_id, CAST('[1,2,3]' AS vector))"
            ),
            {"user_id": user_id},
        )


# --------------------------------------------------------------------------- #
# Seed data
# --------------------------------------------------------------------------- #


def test_seeded_merchant_patterns_survived_the_round_trip(conn):
    """A pattern mangled by SQL escaping would compile but silently match nothing,
    so assert each one still matches a URL on its own domain."""
    import re

    rows = conn.execute(sa.text("SELECT id, domain, url_patterns FROM merchants")).all()
    assert rows
    for merchant_id, domain, patterns in rows:
        assert patterns, f"{merchant_id} has no url_patterns"
        for pattern in patterns:
            assert "\\\\" not in pattern, f"{merchant_id}: double-escaped pattern {pattern!r}"
            compiled = re.compile(pattern)
            assert compiled.match(f"https://www.{domain}/dp/123"), (merchant_id, pattern)
            assert compiled.match(f"https://{domain}/dp/123"), (merchant_id, pattern)


def test_amazon_pattern_matches_and_rejects_correctly(conn):
    import re

    pattern = conn.execute(
        sa.text("SELECT url_patterns->>0 FROM merchants WHERE id = 'amazon'")
    ).scalar_one()
    compiled = re.compile(pattern)
    assert compiled.match("https://www.amazon.com/dp/B0CXYZ1234")
    assert compiled.match("https://amazon.com/dp/B0CXYZ1234")
    assert not compiled.match("http://www.amazon.com/dp/B0")  # http, not https
    assert not compiled.match("https://notamazon.com/dp/B0")


def test_taxonomy_is_two_levels_and_parents_exist(conn):
    orphans = conn.execute(
        sa.text(
            "SELECT c.slug FROM categories c LEFT JOIN categories p ON c.parent_slug = p.slug "
            "WHERE c.parent_slug IS NOT NULL AND p.slug IS NULL"
        )
    ).all()
    assert orphans == []

    too_deep = conn.execute(
        sa.text("SELECT slug FROM categories WHERE length(slug) - length(replace(slug,'.','')) > 1")
    ).all()
    assert too_deep == []


def test_rss_feeds_seeded_with_ttls_from_the_source_registry(conn):
    feeds = dict(
        conn.execute(sa.text("SELECT feed_id, ttl_minutes FROM rss_feeds")).all()
    )
    assert feeds["slickdeals_frontpage"] == 5
    assert feeds["hip2save"] == 30
    assert all(ttl > 0 for ttl in feeds.values())


# --------------------------------------------------------------------------- #
# Migration / model agreement
# --------------------------------------------------------------------------- #


def test_models_and_migrations_describe_the_same_schema(engine):
    """The migrations are hand-written, so nothing stops them drifting from the
    models except this check. An empty autogenerate diff is that proof."""
    from alembic.autogenerate import produce_migrations, render_python_code
    from alembic.migration import MigrationContext

    from backend.app.db.base import Base, import_all_models

    import_all_models()
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        rendered = render_python_code(produce_migrations(context, Base.metadata).upgrade_ops)

    operations = [
        line.strip()
        for line in rendered.splitlines()
        if line.strip() and not line.strip().startswith("#") and line.strip() != "pass"
    ]
    assert operations == [], "models and migrations disagree:\n" + "\n".join(operations)


def test_every_table_from_the_doc_exists(conn):
    from backend.tests.test_db_schema import EXPECTED_TABLES

    live = {
        row[0]
        for row in conn.execute(
            sa.text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name <> 'alembic_version'"
            )
        )
    }
    assert live == EXPECTED_TABLES
