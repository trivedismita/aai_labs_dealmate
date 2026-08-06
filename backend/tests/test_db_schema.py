"""The database schema doc, as assertions.

These check the shape the doc commits to — 20 tables, 9 enum types, 25 foreign
keys with specific ON DELETE behaviour — so a model edit that quietly changes
one of them fails CI instead of surfacing in production. No database required.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from backend.app.db.base import Base, import_all_models
from backend.app.db.enums import PG_ENUM_TYPES
from backend.app.db.types import VECTOR_DIM

import_all_models()
METADATA = Base.metadata


EXPECTED_TABLES = {
    # §4.1 Reference
    "taxonomy_versions",
    "categories",
    "attributes",
    "brands",
    "merchants",
    # §4.2 Ingestion
    "rss_feeds",
    "rss_seen_guids",
    # §4.3 Identity
    "users",
    "sessions",
    "taste_profiles",
    # §4.4 Core
    "deals",
    "extraction_runs",
    # §4.5 Research output
    "correction_events",
    # §4.6 Behaviour
    "behavioral_events",
    "user_deal_states",
    # §4.7 Alerts
    "alerts",
    "alert_matches",
    # §4.8 Digest
    "digest_prefs",
    "digest_sends",
    # §4.9 Infrastructure
    "idempotency_keys",
}

#: (child table, child column) -> (parent table, ON DELETE). DB schema §5.
EXPECTED_FOREIGN_KEYS = {
    ("categories", "parent_slug"): ("categories", "RESTRICT"),
    ("rss_seen_guids", "feed_id"): ("rss_feeds", "CASCADE"),
    ("sessions", "user_id"): ("users", "CASCADE"),
    ("taste_profiles", "user_id"): ("users", "CASCADE"),
    ("digest_prefs", "user_id"): ("users", "CASCADE"),
    ("digest_sends", "user_id"): ("users", "CASCADE"),
    ("idempotency_keys", "user_id"): ("users", "CASCADE"),
    ("alerts", "user_id"): ("users", "CASCADE"),
    ("user_deal_states", "user_id"): ("users", "CASCADE"),
    ("deals", "submitted_by_user_id"): ("users", "SET NULL"),
    ("deals", "reviewed_by"): ("users", "SET NULL"),
    ("correction_events", "user_id"): ("users", "SET NULL"),
    ("behavioral_events", "user_id"): ("users", "SET NULL"),
    ("deals", "merchant_id"): ("merchants", "RESTRICT"),
    ("deals", "category_slug"): ("categories", "RESTRICT"),
    ("deals", "brand_slug"): ("brands", "RESTRICT"),
    ("deals", "source_feed_id"): ("rss_feeds", "RESTRICT"),
    ("deals", "duplicate_of_deal_id"): ("deals", "RESTRICT"),
    ("extraction_runs", "deal_id"): ("deals", "CASCADE"),
    ("correction_events", "deal_id"): ("deals", "RESTRICT"),
    ("correction_events", "run_id"): ("extraction_runs", "SET NULL"),
    ("behavioral_events", "deal_id"): ("deals", "CASCADE"),
    ("user_deal_states", "deal_id"): ("deals", "CASCADE"),
    ("alert_matches", "deal_id"): ("deals", "CASCADE"),
    ("alert_matches", "alert_id"): ("alerts", "CASCADE"),
}


def test_table_set_matches_the_doc():
    assert set(METADATA.tables) == EXPECTED_TABLES
    assert len(METADATA.tables) == 20


def test_nine_enum_types():
    assert len(PG_ENUM_TYPES) == 9
    assert set(PG_ENUM_TYPES) == {
        "deal_status",
        "source_type",
        "trust_tier",
        "shipping_kind",
        "availability_kind",
        "event_action",
        "alert_status",
        "digest_status",
        "image_status",
    }


def test_foreign_keys_and_delete_behaviour():
    actual = {
        (table.name, fk.parent.name): (fk.column.table.name, constraint.ondelete)
        for table in METADATA.tables.values()
        for constraint in table.foreign_key_constraints
        for fk in constraint.elements
    }
    assert actual == EXPECTED_FOREIGN_KEYS
    assert len(actual) == 25


def test_extraction_run_pointer_is_not_a_foreign_key():
    """deals.extraction_run_id -> extraction_runs.run_id would be circular, so it
    is a soft pointer maintained in the same transaction (DB schema §5)."""
    column = METADATA.tables["deals"].c.extraction_run_id
    assert not column.foreign_keys


@pytest.mark.parametrize(
    ("table_name", "column_name"),
    [
        ("deals", "embedding"),
        ("taste_profiles", "taste_vector"),
        ("taste_profiles", "explicit_vector"),
    ],
)
def test_all_three_vector_columns_share_one_dimension(table_name, column_name):
    """Changing N is a table rewrite; all three must move together."""
    column = METADATA.tables[table_name].c[column_name]
    assert column.type.dim == VECTOR_DIM


def test_generated_columns_are_stored_not_written():
    deals = METADATA.tables["deals"]
    for column_name in ("price_discount_pct", "show_expiry"):
        computed = deals.c[column_name].computed
        assert computed is not None, f"{column_name} must be a generated column"
        assert computed.persisted is True


def test_money_is_numeric_never_float():
    money_columns = [
        ("deals", "price_current"),
        ("deals", "price_list"),
        ("deals", "price_historic_low"),
        ("taste_profiles", "price_min"),
        ("taste_profiles", "price_max"),
    ]
    for table_name, column_name in money_columns:
        column_type = METADATA.tables[table_name].c[column_name].type
        assert isinstance(column_type, sa.Numeric)
        assert not isinstance(column_type, sa.Float)
        assert (column_type.precision, column_type.scale) == (12, 2)


def test_every_timestamp_column_is_timezone_aware():
    """`timestamp` without a zone is banned — DB schema §1."""
    naive = [
        f"{table.name}.{column.name}"
        for table in METADATA.tables.values()
        for column in table.columns
        if isinstance(column.type, sa.DateTime) and not column.type.timezone
    ]
    assert naive == []


def test_duplicate_send_protection_exists():
    """The Readiness Review's duplicate-send guard is a constraint, not a code path."""
    constraints = {
        tuple(sorted(c.name for c in constraint.columns))
        for constraint in METADATA.tables["digest_sends"].constraints
        if isinstance(constraint, sa.UniqueConstraint)
    }
    assert ("user_id", "week_key") in constraints


def test_event_idempotency_is_a_unique_constraint():
    constraints = {
        tuple(sorted(c.name for c in constraint.columns))
        for constraint in METADATA.tables["behavioral_events"].constraints
        if isinstance(constraint, sa.UniqueConstraint)
    }
    assert ("client_event_id", "user_id") in constraints


def test_alert_fanout_dedupe_is_the_primary_key():
    pk = METADATA.tables["alert_matches"].primary_key
    assert tuple(sorted(c.name for c in pk.columns)) == ("alert_id", "deal_id")


def test_canonical_url_is_unique():
    """Dedupe layer 1 is an index, not application logic."""
    assert METADATA.tables["deals"].c.canonical_url.unique is True


@pytest.mark.parametrize(
    "constraint_name",
    [
        "ck_deals_source_rss_has_feed",
        "ck_deals_duplicate_has_target",
        "ck_deals_published_has_timestamp",
        "ck_deals_expiry_confidence_zero",
        "ck_deals_historic_low_reserved",
        "ck_deals_mvp_usd_only",
        "ck_deals_attributes_bounded",
        "ck_deals_retry_bounded",
        "ck_deals_cached_image_has_key",
    ],
)
def test_deals_table_level_checks_present(constraint_name):
    names = {c.name for c in METADATA.tables["deals"].constraints}
    assert constraint_name in names


def test_hot_feed_indexes_are_partial():
    """The feed only reads published rows; the indexes behind it must stay small
    as rejected and expired rows accumulate."""
    indexes = {index.name: index for index in METADATA.tables["deals"].indexes}
    for name in ("ix_deals_published_at", "ix_deals_category_slug", "ix_deals_expires_at"):
        assert indexes[name].dialect_options["postgresql"]["where"] is not None


def test_no_vector_index_at_mvp_scale():
    """Exact scan over ~200 rows beats an ANN index. Revisit above ~50k deals."""
    for index in METADATA.tables["deals"].indexes:
        assert index.dialect_options["postgresql"].get("using") != "hnsw"
