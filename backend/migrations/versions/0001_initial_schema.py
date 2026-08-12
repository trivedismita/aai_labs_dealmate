"""Initial schema — 20 tables, 9 enum types, 25 foreign keys.

Realises the Dealmate Database Schema doc (MVP Month 1), which in turn realises
Backend & API Design Spec §3 (canonical deal JSON v1) and §4 (storage schema).

The three vector columns are deliberately NOT created here — see migration 0002.

Revision ID: 0001
Revises:
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from backend.app.db.enums import PG_ENUM_TYPES
from features.deals.backend.models import DISCOUNT_PCT_SQL, SHOW_EXPIRY_SQL

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enum(name: str) -> postgresql.ENUM:
    """Reference an already-created type. `create_type=False` stops Alembic from
    emitting a second CREATE TYPE when the column is added."""
    return postgresql.ENUM(
        *[member.value for member in PG_ENUM_TYPES[name]], name=name, create_type=False
    )


TIMESTAMPTZ = sa.TIMESTAMP(timezone=True)
MONEY = sa.Numeric(12, 2)
SLUG_ARRAY = postgresql.ARRAY(sa.Text())


def upgrade() -> None:
    bind = op.get_bind()

    # citext gives us case-insensitive unique emails; pgcrypto gives
    # gen_random_uuid(). pgvector is created in 0002 alongside its columns.
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    for type_name, python_enum in PG_ENUM_TYPES.items():
        postgresql.ENUM(
            *[member.value for member in python_enum], name=type_name
        ).create(bind, checkfirst=True)

    # ---------------------------------------------------------------- §4.1 ---
    op.create_table(
        "taxonomy_versions",
        sa.Column("id", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "updated_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("id = 1", name="singleton"),
        sa.PrimaryKeyConstraint("id", name="pk_taxonomy_versions"),
    )

    op.create_table(
        "categories",
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column(
            "parent_slug", sa.Text(), nullable=True, comment="NULL means top level"
        ),
        sa.Column(
            "sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.CheckConstraint(r"slug ~ '^[a-z0-9]+(\.[a-z0-9-]+)?$'", name="slug_format"),
        sa.ForeignKeyConstraint(
            ["parent_slug"],
            ["categories.slug"],
            name="fk_categories_parent_slug",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("slug", name="pk_categories"),
    )
    op.create_index("ix_categories_parent_slug", "categories", ["parent_slug"])

    op.create_table(
        "attributes",
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column(
            "group_name",
            sa.Text(),
            nullable=False,
            comment="Typeahead grouping: size, panel, resolution, ...",
        ),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.PrimaryKeyConstraint("slug", name="pk_attributes"),
    )
    op.create_index("ix_attributes_group_name", "attributes", ["group_name"])

    op.create_table(
        "brands",
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.PrimaryKeyConstraint("slug", name="pk_brands"),
    )

    op.create_table(
        "merchants",
        sa.Column("id", sa.Text(), nullable=False, comment="Slug, e.g. 'amazon'"),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("domain", sa.Text(), nullable=False),
        sa.Column(
            "url_patterns",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("trust_tier", _enum("trust_tier"), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "allowlist_version",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_merchants"),
    )
    op.create_index(
        "ix_merchants_enabled",
        "merchants",
        ["enabled"],
        postgresql_where=sa.text("enabled"),
    )

    # ---------------------------------------------------------------- §4.2 ---
    op.create_table(
        "rss_feeds",
        sa.Column("feed_id", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column(
            "ttl_minutes", sa.Integer(), server_default=sa.text("60"), nullable=False
        ),
        sa.Column("last_polled_at", TIMESTAMPTZ, nullable=True),
        sa.Column("etag", sa.Text(), nullable=True),
        sa.Column(
            "last_modified",
            sa.Text(),
            nullable=True,
            comment="Raw header value, replayed as If-Modified-Since",
        ),
        sa.Column(
            "consecutive_errors",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.CheckConstraint("ttl_minutes > 0", name="ttl_positive"),
        sa.PrimaryKeyConstraint("feed_id", name="pk_rss_feeds"),
        sa.UniqueConstraint("url", name="uq_rss_feeds_url"),
    )

    op.create_table(
        "rss_seen_guids",
        sa.Column("feed_id", sa.Text(), nullable=False),
        sa.Column("guid", sa.Text(), nullable=False),
        sa.Column(
            "first_seen_at",
            TIMESTAMPTZ,
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["feed_id"],
            ["rss_feeds.feed_id"],
            name="fk_rss_seen_guids_feed_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("feed_id", "guid", name="pk_rss_seen_guids"),
    )

    # ---------------------------------------------------------------- §4.3 ---
    op.create_table(
        "users",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("email", postgresql.CITEXT(), nullable=False),
        sa.Column(
            "password_hash",
            sa.Text(),
            nullable=False,
            comment="argon2id — never returned, never logged",
        ),
        sa.Column("display_name", sa.Text(), nullable=True),
        sa.Column(
            "onboarding_completed",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("onboarding_completed_at", TIMESTAMPTZ, nullable=True),
        sa.Column(
            "created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "display_name IS NULL OR char_length(display_name) BETWEEN 1 AND 50",
            name="display_name_length",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "sessions",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "token_hash",
            sa.LargeBinary(),
            nullable=False,
            comment="SHA-256 of the cookie value",
        ),
        sa.Column("csrf_token_hash", sa.LargeBinary(), nullable=False),
        sa.Column("expires_at", TIMESTAMPTZ, nullable=False),
        sa.Column(
            "created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "last_seen_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_sessions_user_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_sessions"),
        sa.UniqueConstraint("token_hash", name="uq_sessions_token_hash"),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])

    op.create_table(
        "taste_profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column(
            "categories",
            SLUG_ARRAY,
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "attributes",
            SLUG_ARRAY,
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column(
            "brands", SLUG_ARRAY, server_default=sa.text("'{}'::text[]"), nullable=False
        ),
        sa.Column(
            "merchants",
            SLUG_ARRAY,
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("price_min", MONEY, nullable=True),
        sa.Column("price_max", MONEY, nullable=True),
        sa.Column("currency", sa.Text(), nullable=True),
        sa.Column("budget_preference", sa.Text(), nullable=True),
        sa.Column(
            "last_nudged_at",
            TIMESTAMPTZ,
            nullable=True,
            comment="Watermark for the nightly nudge job (F5)",
        ),
        sa.Column(
            "updated_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "price_min IS NULL OR price_min >= 0", name="price_min_non_negative"
        ),
        sa.CheckConstraint(
            "price_max IS NULL OR price_max >= 0", name="price_max_non_negative"
        ),
        sa.CheckConstraint(
            "price_min IS NULL OR price_max IS NULL OR price_max >= price_min",
            name="price_range_ordered",
        ),
        sa.CheckConstraint("currency IS NULL OR currency = 'USD'", name="mvp_usd_only"),
        sa.CheckConstraint(
            "(price_min IS NULL AND price_max IS NULL) OR currency IS NOT NULL",
            name="priced_range_has_currency",
        ),
        sa.CheckConstraint(
            "budget_preference IS NULL OR budget_preference IN ('budget', 'mid', 'premium')",
            name="budget_preference_enum",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_taste_profiles_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_taste_profiles"),
    )

    # ---------------------------------------------------------------- §4.4 ---
    op.create_table(
        "deals",
        # Identity and dedupe
        sa.Column(
            "deal_id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column(
            "schema_version", sa.Integer(), server_default=sa.text("1"), nullable=False
        ),
        sa.Column(
            "fingerprint",
            sa.Text(),
            nullable=False,
            comment="Dedupe layer 2. Recomputed on every PATCH.",
        ),
        sa.Column(
            "product_key",
            sa.Text(),
            nullable=False,
            comment="Internal. Dedupe layer 3, paired with merchant_id.",
        ),
        sa.Column("canonical_url", sa.Text(), nullable=False, comment="Dedupe layer 1"),
        sa.Column("duplicate_of_deal_id", sa.Uuid(), nullable=True),
        sa.Column(
            "affiliate_url", sa.Text(), nullable=True, comment="Always NULL in MVP"
        ),
        sa.Column(
            "status",
            _enum("deal_status"),
            server_default=sa.text("'extracting'::deal_status"),
            nullable=False,
        ),
        # Source
        sa.Column("source_type", _enum("source_type"), nullable=False),
        sa.Column("source_feed_id", sa.Text(), nullable=True),
        sa.Column("source_guid", sa.Text(), nullable=True),
        sa.Column(
            "submitted_by_user_id",
            sa.Uuid(),
            nullable=True,
            comment="Required at insert for user_submit; nullable so account deletion anonymises",
        ),
        sa.Column(
            "discovered_at",
            TIMESTAMPTZ,
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("fetched_at", TIMESTAMPTZ, nullable=True),
        # Merchant and product
        sa.Column("merchant_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("brand_slug", sa.Text(), nullable=True),
        sa.Column(
            "model",
            sa.Text(),
            nullable=True,
            comment="Free text. The strongest dedupe signal when present.",
        ),
        sa.Column(
            "image_source_url",
            sa.Text(),
            nullable=True,
            comment="Provenance only — never rendered. Merchant CDNs block hotlinking.",
        ),
        sa.Column(
            "image_key",
            sa.Text(),
            nullable=True,
            comment="Object-store key written at publish. The wire image_url derives from it.",
        ),
        sa.Column(
            "image_status",
            _enum("image_status"),
            server_default=sa.text("'pending'::image_status"),
            nullable=False,
        ),
        sa.Column("image_width", sa.Integer(), nullable=True),
        sa.Column("image_height", sa.Integer(), nullable=True),
        sa.Column(
            "category_slug",
            sa.Text(),
            nullable=False,
            comment="Leaf only, app-enforced",
        ),
        sa.Column(
            "attributes",
            SLUG_ARRAY,
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        # Price
        sa.Column("price_current", MONEY, nullable=False, comment="Critical field"),
        sa.Column(
            "price_currency",
            sa.Text(),
            server_default=sa.text("'USD'"),
            nullable=False,
            comment="Critical field",
        ),
        sa.Column("price_list", MONEY, nullable=True),
        sa.Column(
            "price_discount_pct",
            sa.Integer(),
            sa.Computed(DISCOUNT_PCT_SQL, persisted=True),
            nullable=True,
            comment="Derived, never written by the application",
        ),
        sa.Column(
            "price_shipping",
            _enum("shipping_kind"),
            server_default=sa.text("'unknown'::shipping_kind"),
            nullable=False,
        ),
        sa.Column("coupon_code", sa.Text(), nullable=True),
        sa.Column(
            "price_historic_low",
            MONEY,
            nullable=True,
            comment="Reserved for v1. CHECK pins it NULL — no price history exists in MVP.",
        ),
        # Availability
        sa.Column(
            "availability",
            _enum("availability_kind"),
            server_default=sa.text("'unknown'::availability_kind"),
            nullable=False,
        ),
        sa.Column("expires_at", TIMESTAMPTZ, nullable=True),
        sa.Column(
            "expiry_confidence", sa.REAL(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "show_expiry",
            sa.Boolean(),
            sa.Computed(SHOW_EXPIRY_SQL, persisted=True),
            nullable=False,
            comment="Server-computed so the client never reasons about confidence thresholds",
        ),
        # Extraction
        sa.Column(
            "extraction_run_id",
            sa.Uuid(),
            nullable=True,
            comment="Soft pointer to extraction_runs — a real FK would be circular",
        ),
        sa.Column("extraction_model", sa.Text(), nullable=True),
        sa.Column("extraction_model_version", sa.Text(), nullable=True),
        sa.Column("extracted_at", TIMESTAMPTZ, nullable=True),
        sa.Column(
            "field_confidence",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "evidence",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("overall_confidence", sa.REAL(), nullable=True),
        sa.Column(
            "retry_count", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        # Review
        sa.Column(
            "corrected_fields",
            SLUG_ARRAY,
            server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
        sa.Column("reviewed_by", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", TIMESTAMPTZ, nullable=True),
        sa.Column(
            "confirmed_critical",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
            comment="Publish asserts this is true",
        ),
        # Stats and timestamps
        sa.Column(
            "stats_saves", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "stats_votes", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "stats_hides", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "stats_opens", sa.Integer(), server_default=sa.text("0"), nullable=False
        ),
        sa.Column(
            "created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at",
            TIMESTAMPTZ,
            server_default=sa.text("now()"),
            nullable=False,
            comment="Drives If-Unmodified-Since / 409 STALE_WRITE",
        ),
        sa.Column("published_at", TIMESTAMPTZ, nullable=True),
        # Table-level CHECKs
        sa.CheckConstraint(
            "source_type <> 'rss' OR source_feed_id IS NOT NULL",
            name="source_rss_has_feed",
        ),
        sa.CheckConstraint(
            "status <> 'duplicate' OR duplicate_of_deal_id IS NOT NULL",
            name="duplicate_has_target",
        ),
        sa.CheckConstraint(
            "status <> 'published' OR published_at IS NOT NULL",
            name="published_has_timestamp",
        ),
        sa.CheckConstraint(
            "expires_at IS NOT NULL OR expiry_confidence = 0",
            name="expiry_confidence_zero",
        ),
        sa.CheckConstraint("price_historic_low IS NULL", name="historic_low_reserved"),
        sa.CheckConstraint("price_currency = 'USD'", name="mvp_usd_only"),
        sa.CheckConstraint("cardinality(attributes) <= 20", name="attributes_bounded"),
        sa.CheckConstraint("retry_count BETWEEN 0 AND 3", name="retry_bounded"),
        sa.CheckConstraint(
            "image_status <> 'cached' OR image_key IS NOT NULL",
            name="cached_image_has_key",
        ),
        # Column-level CHECKs
        sa.CheckConstraint(
            r"fingerprint ~ '^[0-9a-f]{64}$'", name="fingerprint_format"
        ),
        sa.CheckConstraint("char_length(title) BETWEEN 1 AND 300", name="title_length"),
        sa.CheckConstraint(
            "description IS NULL OR char_length(description) <= 2000",
            name="description_length",
        ),
        sa.CheckConstraint(
            "image_source_url IS NULL OR image_source_url LIKE 'https://%'",
            name="image_source_url_https",
        ),
        sa.CheckConstraint(
            "image_width IS NULL OR image_width > 0", name="image_width_positive"
        ),
        sa.CheckConstraint(
            "image_height IS NULL OR image_height > 0", name="image_height_positive"
        ),
        sa.CheckConstraint("price_current >= 0", name="price_current_non_negative"),
        sa.CheckConstraint(
            "price_list IS NULL OR price_list >= 0", name="price_list_non_negative"
        ),
        sa.CheckConstraint(
            "expiry_confidence BETWEEN 0 AND 1", name="expiry_confidence_range"
        ),
        sa.CheckConstraint(
            "overall_confidence IS NULL OR overall_confidence BETWEEN 0 AND 1",
            name="overall_confidence_range",
        ),
        # Foreign keys
        sa.ForeignKeyConstraint(
            ["brand_slug"],
            ["brands.slug"],
            name="fk_deals_brand_slug",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["category_slug"],
            ["categories.slug"],
            name="fk_deals_category_slug",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["duplicate_of_deal_id"],
            ["deals.deal_id"],
            name="fk_deals_duplicate_of_deal_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["merchant_id"],
            ["merchants.id"],
            name="fk_deals_merchant_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reviewed_by"],
            ["users.id"],
            name="fk_deals_reviewed_by",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_feed_id"],
            ["rss_feeds.feed_id"],
            name="fk_deals_source_feed_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["submitted_by_user_id"],
            ["users.id"],
            name="fk_deals_submitted_by_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("deal_id", name="pk_deals"),
        sa.UniqueConstraint("canonical_url", name="uq_deals_canonical_url"),
        # 1P hardening: fingerprint is SHA256 of canonical_url, enforce unique as defense-in-depth (K3 version left only non-unique index)
        sa.UniqueConstraint("fingerprint", name="uq_deals_fingerprint"),
    )
    # Keep old non-unique index for backward compat, but unique constraint now enforces dedup at DB level
    op.create_index("ix_deals_fingerprint", "deals", ["fingerprint"])
    op.create_index(
        "ix_deals_merchant_id_product_key", "deals", ["merchant_id", "product_key"]
    )
    op.create_index(
        "ix_deals_attributes", "deals", ["attributes"], postgresql_using="gin"
    )
    op.create_index(
        "ix_deals_published_at",
        "deals",
        [sa.text("published_at DESC")],
        postgresql_where=sa.text("status = 'published'"),
    )
    op.create_index(
        "ix_deals_category_slug",
        "deals",
        ["category_slug"],
        postgresql_where=sa.text("status = 'published'"),
    )
    op.create_index(
        "ix_deals_expires_at",
        "deals",
        ["expires_at"],
        postgresql_where=sa.text("status = 'published'"),
    )
    op.create_index(
        "ix_deals_submitted_by_user_id_created_at",
        "deals",
        ["submitted_by_user_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_deals_status",
        "deals",
        ["status"],
        postgresql_where=sa.text("status IN ('extracting', 'needs_review')"),
    )
    op.create_index(
        "ix_deals_image_status",
        "deals",
        ["image_status"],
        postgresql_where=sa.text("image_status = 'pending'"),
    )

    op.create_table(
        "extraction_runs",
        sa.Column(
            "run_id",
            sa.Uuid(),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("deal_id", sa.Uuid(), nullable=False),
        sa.Column(
            "attempt_no",
            sa.Integer(),
            server_default=sa.text("1"),
            nullable=False,
            comment="Initial + up to 3 retries",
        ),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column(
            "raw_output",
            postgresql.JSONB(),
            nullable=True,
            comment="Truncated to NULL after 90 days; metadata is kept",
        ),
        sa.Column("raw_output_truncated_at", TIMESTAMPTZ, nullable=True),
        sa.Column("page_text_ref", sa.Text(), nullable=True),
        sa.Column(
            "field_confidence",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "evidence",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("overall_confidence", sa.REAL(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("attempt_no BETWEEN 1 AND 4", name="attempt_bounded"),
        sa.ForeignKeyConstraint(
            ["deal_id"],
            ["deals.deal_id"],
            name="fk_extraction_runs_deal_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("run_id", name="pk_extraction_runs"),
    )
    op.create_index(
        "ix_extraction_runs_deal_id_created_at",
        "extraction_runs",
        ["deal_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "ix_extraction_runs_created_at",
        "extraction_runs",
        ["created_at"],
        postgresql_where=sa.text("raw_output IS NOT NULL"),
    )

    # ---------------------------------------------------------------- §4.5 ---
    op.create_table(
        "correction_events",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("deal_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "field_path",
            sa.Text(),
            nullable=False,
            comment="Canonical JSON path, e.g. price.list",
        ),
        sa.Column("value_before", postgresql.JSONB(), nullable=True),
        sa.Column("value_after", postgresql.JSONB(), nullable=True),
        sa.Column(
            "model_confidence",
            sa.REAL(),
            nullable=True,
            comment="The model's confidence in value_before",
        ),
        sa.Column(
            "source_type",
            _enum("source_type"),
            nullable=False,
            comment="Snapshotted at write — the deal may change source later",
        ),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("model_version", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            TIMESTAMPTZ,
            server_default=sa.text("now()"),
            nullable=False,
            comment="The export's ?since= cursor",
        ),
        sa.ForeignKeyConstraint(
            ["deal_id"],
            ["deals.deal_id"],
            name="fk_correction_events_deal_id",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["extraction_runs.run_id"],
            name="fk_correction_events_run_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_correction_events_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_correction_events"),
    )
    op.create_index(
        "ix_correction_events_created_at", "correction_events", ["created_at"]
    )
    op.create_index("ix_correction_events_deal_id", "correction_events", ["deal_id"])

    # ---------------------------------------------------------------- §4.6 ---
    op.create_table(
        "behavioral_events",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("deal_id", sa.Uuid(), nullable=False),
        sa.Column("action", _enum("event_action"), nullable=False),
        sa.Column("client_event_id", sa.Text(), nullable=False),
        sa.Column(
            "occurred_at",
            TIMESTAMPTZ,
            nullable=False,
            comment="Client clock — clamped server-side against skew",
        ),
        sa.Column(
            "created_at",
            TIMESTAMPTZ,
            server_default=sa.text("now()"),
            nullable=False,
            comment="Server clock. Ordering and the nudge-job watermark use this, not occurred_at.",
        ),
        sa.ForeignKeyConstraint(
            ["deal_id"],
            ["deals.deal_id"],
            name="fk_behavioral_events_deal_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_behavioral_events_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_behavioral_events"),
        sa.UniqueConstraint(
            "user_id",
            "client_event_id",
            name="uq_behavioral_events_user_id_client_event_id",
        ),
        comment=(
            "Retained forever. Monthly range partitioning is the v1 plan, "
            "deliberately not built in MVP."
        ),
    )
    op.create_index(
        "ix_behavioral_events_user_id_created_at",
        "behavioral_events",
        ["user_id", "created_at"],
    )

    op.create_table(
        "user_deal_states",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("deal_id", sa.Uuid(), nullable=False),
        sa.Column("saved", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("voted", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "hidden",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
            comment="Filters the candidate set on the next feed request — not batched",
        ),
        sa.Column("opened_at", TIMESTAMPTZ, nullable=True),
        sa.Column(
            "updated_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["deal_id"],
            ["deals.deal_id"],
            name="fk_user_deal_states_deal_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_deal_states_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "deal_id", name="pk_user_deal_states"),
    )
    op.create_index(
        "ix_user_deal_states_hidden",
        "user_deal_states",
        ["user_id"],
        postgresql_where=sa.text("hidden"),
    )
    op.create_index(
        "ix_user_deal_states_saved",
        "user_deal_states",
        ["user_id", sa.text("updated_at DESC")],
        postgresql_where=sa.text("saved"),
    )

    # ---------------------------------------------------------------- §4.7 ---
    op.create_table(
        "alerts",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            nullable=False,
            comment="Max 20 active per user, app-enforced",
        ),
        sa.Column(
            "raw_nl_input",
            sa.Text(),
            nullable=False,
            comment="The user's own words — rendered verbatim as the card title",
        ),
        sa.Column(
            "parsed",
            postgresql.JSONB(),
            nullable=False,
            comment="{category, attributes[], max_price, currency} — re-validated server-side",
        ),
        sa.Column(
            "confidence",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "ambiguities",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status",
            _enum("alert_status"),
            server_default=sa.text("'active'::alert_status"),
            nullable=False,
        ),
        sa.Column(
            "scope",
            sa.Text(),
            server_default=sa.text("'new_deals_only'"),
            nullable=False,
            comment="Month 1 matches newly published deals only — there is no price polling",
        ),
        sa.Column(
            "created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("scope = 'new_deals_only'", name="mvp_scope"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_alerts_user_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_alerts"),
    )
    op.create_index("ix_alerts_user_id", "alerts", ["user_id"])
    op.create_index(
        "ix_alerts_status",
        "alerts",
        ["status"],
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "alert_matches",
        sa.Column("alert_id", sa.Uuid(), nullable=False),
        sa.Column("deal_id", sa.Uuid(), nullable=False),
        sa.Column(
            "matched_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("notified_at", TIMESTAMPTZ, nullable=True),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["alerts.id"],
            name="fk_alert_matches_alert_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["deal_id"],
            ["deals.deal_id"],
            name="fk_alert_matches_deal_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("alert_id", "deal_id", name="pk_alert_matches"),
    )
    op.create_index(
        "ix_alert_matches_alert_id_matched_at",
        "alert_matches",
        ["alert_id", sa.text("matched_at DESC")],
    )
    op.create_index("ix_alert_matches_deal_id", "alert_matches", ["deal_id"])

    # ---------------------------------------------------------------- §4.8 ---
    op.create_table(
        "digest_prefs",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("opted_in", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "timezone",
            sa.Text(),
            nullable=False,
            comment="IANA name, validated against pg_timezone_names",
        ),
        sa.Column("last_sent_at", TIMESTAMPTZ, nullable=True),
        sa.Column(
            "unsubscribe_token",
            sa.LargeBinary(),
            nullable=False,
            comment="32 CSPRNG bytes, compared in constant time",
        ),
        sa.Column(
            "updated_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_digest_prefs_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_digest_prefs"),
        sa.UniqueConstraint(
            "unsubscribe_token", name="uq_digest_prefs_unsubscribe_token"
        ),
    )

    op.create_table(
        "digest_sends",
        sa.Column(
            "id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "week_key",
            sa.Text(),
            nullable=False,
            comment="ISO year-week computed in the user's own timezone",
        ),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column(
            "status",
            _enum("digest_status"),
            server_default=sa.text("'pending'::digest_status"),
            nullable=False,
        ),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("sent_at", TIMESTAMPTZ, nullable=True),
        sa.Column(
            "created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_digest_sends_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_digest_sends"),
        # The duplicate-send guard the Readiness Review demands.
        sa.UniqueConstraint(
            "user_id", "week_key", name="uq_digest_sends_user_id_week_key"
        ),
    )
    op.create_index(
        "ix_digest_sends_status",
        "digest_sends",
        ["status"],
        postgresql_where=sa.text("status = 'pending'"),
    )

    # ---------------------------------------------------------------- §4.9 ---
    op.create_table(
        "idempotency_keys",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("endpoint", sa.Text(), nullable=False),
        sa.Column(
            "key", sa.Text(), nullable=False, comment="The Idempotency-Key header"
        ),
        sa.Column(
            "request_hash",
            sa.LargeBinary(),
            nullable=False,
            comment="Same key + different body is a client bug: 422, not a replay",
        ),
        sa.Column("response_code", sa.Integer(), nullable=True),
        sa.Column("response_body", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at", TIMESTAMPTZ, server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_idempotency_keys_user_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "user_id", "endpoint", "key", name="pk_idempotency_keys"
        ),
        comment="Replay protection for Idempotency-Key. 24h TTL, swept by a job.",
    )
    op.create_index(
        "ix_idempotency_keys_created_at", "idempotency_keys", ["created_at"]
    )


def downgrade() -> None:
    for table in (
        "idempotency_keys",
        "digest_sends",
        "digest_prefs",
        "alert_matches",
        "alerts",
        "user_deal_states",
        "behavioral_events",
        "correction_events",
        "extraction_runs",
        "deals",
        "taste_profiles",
        "sessions",
        "users",
        "rss_seen_guids",
        "rss_feeds",
        "merchants",
        "brands",
        "attributes",
        "categories",
        "taxonomy_versions",
    ):
        op.drop_table(table)

    bind = op.get_bind()
    for type_name, python_enum in PG_ENUM_TYPES.items():
        postgresql.ENUM(*[member.value for member in python_enum], name=type_name).drop(
            bind, checkfirst=True
        )
