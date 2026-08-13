"""Reference, core and research tables — DB schema §4.1, §4.4, §4.5.

`deals` is the storage form of canonical deal JSON v1 (API spec §3). Nested JSON
paths are flattened into columns; only `field_confidence` and `evidence` stay
jsonb. `merchant.name/.domain/.trust_tier` are joined from `merchants` at read
time rather than denormalised onto every row.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.db.enums import (
    AvailabilityKind,
    DealStatus,
    ImageStatus,
    ShippingKind,
    SourceType,
    TrustTier,
    pg_enum,
)
from backend.app.db.types import (
    JSONB,
    VECTOR_DIM,
    Money,
    SlugArray,
    Timestamptz,
    Vector,
)

# Postgres renders `real >= 0.7` by promoting to numeric; pinning the literal to
# ::real keeps the stored generated column stable across planner versions.
SHOW_EXPIRY_SQL = "expires_at IS NOT NULL AND expiry_confidence >= (0.7)::real"

DISCOUNT_PCT_SQL = """
CASE
    WHEN price_list IS NULL OR price_list = 0 THEN NULL
    ELSE round(((price_list - price_current) / price_list) * 100)::integer
END
"""


# --------------------------------------------------------------------------- #
# §4.1 Reference — taxonomy and merchant allowlist
# --------------------------------------------------------------------------- #


class TaxonomyVersion(Base):
    """Singleton row. Bumped whenever the taxonomy changes so `GET /v1/taxonomy`
    can serve a stable ETag and clients can cache for an hour."""

    __tablename__ = "taxonomy_versions"
    __table_args__ = (sa.CheckConstraint("id = 1", name="singleton"),)

    id: Mapped[int] = mapped_column(
        sa.Integer, primary_key=True, server_default=sa.text("1")
    )
    version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )
    updated_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )


class Category(Base):
    """Two levels only: `electronics` (top) and `electronics.tv` (leaf). Deals may
    only reference a leaf; depth is app-enforced because a self-FK cannot express it."""

    __tablename__ = "categories"
    __table_args__ = (
        sa.CheckConstraint(r"slug ~ '^[a-z0-9]+(\.[a-z0-9-]+)?$'", name="slug_format"),
        sa.Index("ix_categories_parent_slug", "parent_slug"),
    )

    slug: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    label: Mapped[str] = mapped_column(sa.Text, nullable=False)
    parent_slug: Mapped[str | None] = mapped_column(
        sa.Text,
        sa.ForeignKey("categories.slug", ondelete="RESTRICT"),
        comment="NULL means top level",
    )
    sort_order: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )
    enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.true()
    )


class Attribute(Base):
    __tablename__ = "attributes"
    __table_args__ = (sa.Index("ix_attributes_group_name", "group_name"),)

    slug: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    label: Mapped[str] = mapped_column(sa.Text, nullable=False)
    group_name: Mapped[str] = mapped_column(
        sa.Text,
        nullable=False,
        comment="Typeahead grouping: size, panel, resolution, ...",
    )
    enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.true()
    )


class Brand(Base):
    __tablename__ = "brands"

    slug: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    label: Mapped[str] = mapped_column(sa.Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.true()
    )


class Merchant(Base):
    """Madhuri's allowlist, loaded into the database so `GET /v1/merchants` and
    URL validation read the same source. `url_patterns` is withheld from the
    public response — it is our validation logic, not client data."""

    __tablename__ = "merchants"
    __table_args__ = (
        sa.Index(
            "ix_merchants_enabled", "enabled", postgresql_where=sa.text("enabled")
        ),
    )

    id: Mapped[str] = mapped_column(
        sa.Text, primary_key=True, comment="Slug, e.g. 'amazon'"
    )
    name: Mapped[str] = mapped_column(sa.Text, nullable=False)
    domain: Mapped[str] = mapped_column(sa.Text, nullable=False)
    url_patterns: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
    )
    trust_tier: Mapped[TrustTier] = mapped_column(
        pg_enum(TrustTier, "trust_tier", create_type=False), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.true()
    )
    allowlist_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )
    updated_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )


# --------------------------------------------------------------------------- #
# §4.4 Core
# --------------------------------------------------------------------------- #


class Deal(Base):
    __tablename__ = "deals"
    __table_args__ = (
        # Table-level CHECKs, DB schema §4.4.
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
        # Column-level CHECKs.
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
        # 1P hardening: fingerprint unique as defense-in-depth - K3 left only non-unique index, causes DB-vs-model mismatch in test_models_and_migrations_describe_the_same_schema if migration has unique but model doesn't
        # Keep non-unique index for backward compat, but add unique constraint matching migration 0001
        sa.UniqueConstraint("fingerprint", name="uq_deals_fingerprint"),
        sa.Index("ix_deals_fingerprint", "fingerprint"),
        sa.Index("ix_deals_merchant_id_product_key", "merchant_id", "product_key"),
        sa.Index("ix_deals_attributes", "attributes", postgresql_using="gin"),
        sa.Index(
            "ix_deals_published_at",
            sa.text("published_at DESC"),
            postgresql_where=sa.text("status = 'published'"),
        ),
        sa.Index(
            "ix_deals_category_slug",
            "category_slug",
            postgresql_where=sa.text("status = 'published'"),
        ),
        sa.Index(
            "ix_deals_expires_at",
            "expires_at",
            postgresql_where=sa.text("status = 'published'"),
        ),
        sa.Index(
            "ix_deals_submitted_by_user_id_created_at",
            "submitted_by_user_id",
            sa.text("created_at DESC"),
        ),
        sa.Index(
            "ix_deals_status",
            "status",
            postgresql_where=sa.text("status IN ('extracting', 'needs_review')"),
        ),
        sa.Index(
            "ix_deals_image_status",
            "image_status",
            postgresql_where=sa.text("image_status = 'pending'"),
        ),
    )

    # --- Identity and dedupe (§3.6) ---
    deal_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    schema_version: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("1")
    )
    fingerprint: Mapped[str] = mapped_column(
        sa.Text, nullable=False, comment="Dedupe layer 2. Recomputed on every PATCH."
    )
    product_key: Mapped[str] = mapped_column(
        sa.Text,
        nullable=False,
        comment="Internal. Dedupe layer 3, paired with merchant_id.",
    )
    canonical_url: Mapped[str] = mapped_column(
        sa.Text, nullable=False, unique=True, comment="Dedupe layer 1"
    )
    duplicate_of_deal_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("deals.deal_id", ondelete="RESTRICT")
    )
    affiliate_url: Mapped[str | None] = mapped_column(
        sa.Text, comment="Always NULL in MVP"
    )
    status: Mapped[DealStatus] = mapped_column(
        pg_enum(DealStatus, "deal_status", create_type=False),
        nullable=False,
        server_default=sa.text("'extracting'::deal_status"),
    )

    # --- Source ---
    source_type: Mapped[SourceType] = mapped_column(
        pg_enum(SourceType, "source_type", create_type=False), nullable=False
    )
    source_feed_id: Mapped[str | None] = mapped_column(
        sa.Text, sa.ForeignKey("rss_feeds.feed_id", ondelete="RESTRICT")
    )
    source_guid: Mapped[str | None] = mapped_column(sa.Text)
    submitted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid,
        sa.ForeignKey("users.id", ondelete="SET NULL"),
        comment="Required at insert for user_submit; nullable so account deletion anonymises",
    )
    discovered_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
    fetched_at: Mapped[datetime | None] = mapped_column(Timestamptz)

    # --- Merchant and product ---
    merchant_id: Mapped[str] = mapped_column(
        sa.Text, sa.ForeignKey("merchants.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(sa.Text, nullable=False)
    description: Mapped[str | None] = mapped_column(sa.Text)
    brand_slug: Mapped[str | None] = mapped_column(
        sa.Text, sa.ForeignKey("brands.slug", ondelete="RESTRICT")
    )
    model: Mapped[str | None] = mapped_column(
        sa.Text, comment="Free text. The strongest dedupe signal when present."
    )
    image_source_url: Mapped[str | None] = mapped_column(
        sa.Text,
        comment="Provenance only — never rendered. Merchant CDNs block hotlinking.",
    )
    image_key: Mapped[str | None] = mapped_column(
        sa.Text,
        comment="Object-store key written at publish. The wire image_url derives from it.",
    )
    image_status: Mapped[ImageStatus] = mapped_column(
        pg_enum(ImageStatus, "image_status", create_type=False),
        nullable=False,
        server_default=sa.text("'pending'::image_status"),
    )
    image_width: Mapped[int | None] = mapped_column(sa.Integer)
    image_height: Mapped[int | None] = mapped_column(sa.Integer)
    category_slug: Mapped[str] = mapped_column(
        sa.Text,
        sa.ForeignKey("categories.slug", ondelete="RESTRICT"),
        nullable=False,
        comment="Leaf only, app-enforced",
    )
    attributes: Mapped[list[str]] = mapped_column(
        SlugArray, nullable=False, server_default=sa.text("'{}'::text[]")
    )

    # --- Price ---
    price_current: Mapped[Decimal] = mapped_column(
        Money, nullable=False, comment="Critical field"
    )
    price_currency: Mapped[str] = mapped_column(
        sa.Text,
        nullable=False,
        server_default=sa.text("'USD'"),
        comment="Critical field",
    )
    price_list: Mapped[Decimal | None] = mapped_column(Money)
    price_discount_pct: Mapped[int | None] = mapped_column(
        sa.Integer,
        sa.Computed(DISCOUNT_PCT_SQL, persisted=True),
        comment="Derived, never written by the application",
    )
    price_shipping: Mapped[ShippingKind] = mapped_column(
        pg_enum(ShippingKind, "shipping_kind", create_type=False),
        nullable=False,
        server_default=sa.text("'unknown'::shipping_kind"),
    )
    coupon_code: Mapped[str | None] = mapped_column(sa.Text)
    price_historic_low: Mapped[Decimal | None] = mapped_column(
        Money,
        comment="Reserved for v1. CHECK pins it NULL — no price history exists in MVP.",
    )

    # --- Availability ---
    availability: Mapped[AvailabilityKind] = mapped_column(
        pg_enum(AvailabilityKind, "availability_kind", create_type=False),
        nullable=False,
        server_default=sa.text("'unknown'::availability_kind"),
    )
    expires_at: Mapped[datetime | None] = mapped_column(Timestamptz)
    expiry_confidence: Mapped[float] = mapped_column(
        sa.REAL, nullable=False, server_default=sa.text("0")
    )
    show_expiry: Mapped[bool] = mapped_column(
        sa.Boolean,
        sa.Computed(SHOW_EXPIRY_SQL, persisted=True),
        comment="Server-computed so the client never reasons about confidence thresholds",
    )

    # --- Extraction ---
    extraction_run_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid,
        comment="Soft pointer to extraction_runs — a real FK would be circular",
    )
    extraction_model: Mapped[str | None] = mapped_column(sa.Text)
    extraction_model_version: Mapped[str | None] = mapped_column(sa.Text)
    extracted_at: Mapped[datetime | None] = mapped_column(Timestamptz)
    field_confidence: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    evidence: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    overall_confidence: Mapped[float | None] = mapped_column(sa.REAL)
    retry_count: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )
    failure_reason: Mapped[str | None] = mapped_column(sa.Text)

    # --- Review ---
    corrected_fields: Mapped[list[str]] = mapped_column(
        SlugArray, nullable=False, server_default=sa.text("'{}'::text[]")
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(Timestamptz)
    confirmed_critical: Mapped[bool] = mapped_column(
        sa.Boolean,
        nullable=False,
        server_default=sa.false(),
        comment="Publish asserts this is true",
    )

    # --- Stats, vector, timestamps ---
    stats_saves: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )
    stats_votes: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )
    stats_hides: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )
    stats_opens: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )
    # Created by migration 0002, not 0001 — see backend/app/db/types.py.
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(VECTOR_DIM),
        comment="L2-normalised. Written at publish. Compared with <=>.",
    )
    created_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        Timestamptz,
        nullable=False,
        server_default=sa.func.now(),
        comment="Drives If-Unmodified-Since / 409 STALE_WRITE",
    )
    published_at: Mapped[datetime | None] = mapped_column(Timestamptz)


class ExtractionRun(Base):
    """One row per model call. `page_text_ref` must outlive `raw_output`: the
    corrections export references it long after the 90-day blob truncation."""

    __tablename__ = "extraction_runs"
    __table_args__ = (
        sa.CheckConstraint("attempt_no BETWEEN 1 AND 4", name="attempt_bounded"),
        sa.Index(
            "ix_extraction_runs_deal_id_created_at",
            "deal_id",
            sa.text("created_at DESC"),
        ),
        sa.Index(
            "ix_extraction_runs_created_at",
            "created_at",
            postgresql_where=sa.text("raw_output IS NOT NULL"),
        ),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    deal_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("deals.deal_id", ondelete="CASCADE"), nullable=False
    )
    attempt_no: Mapped[int] = mapped_column(
        sa.Integer,
        nullable=False,
        server_default=sa.text("1"),
        comment="Initial + up to 3 retries",
    )
    model: Mapped[str] = mapped_column(sa.Text, nullable=False)
    model_version: Mapped[str] = mapped_column(sa.Text, nullable=False)
    raw_output: Mapped[dict | None] = mapped_column(
        JSONB, comment="Truncated to NULL after 90 days; metadata is kept"
    )
    raw_output_truncated_at: Mapped[datetime | None] = mapped_column(Timestamptz)
    page_text_ref: Mapped[str | None] = mapped_column(sa.Text)
    field_confidence: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    evidence: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    overall_confidence: Mapped[float | None] = mapped_column(sa.REAL)
    latency_ms: Mapped[int | None] = mapped_column(sa.Integer)
    error: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )


# --------------------------------------------------------------------------- #
# §4.5 Research output
# --------------------------------------------------------------------------- #


class CorrectionEvent(Base):
    """Append-only. Never updated, never deleted — this becomes DealExtractionBench.

    `deal_id` is RESTRICT on purpose: deleting a deal must not silently destroy
    the labelled data derived from it. `user_id` is SET NULL so account deletion
    anonymises the row instead of removing it.
    """

    __tablename__ = "correction_events"
    __table_args__ = (
        sa.Index("ix_correction_events_created_at", "created_at"),
        sa.Index("ix_correction_events_deal_id", "deal_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    deal_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("deals.deal_id", ondelete="RESTRICT"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("extraction_runs.run_id", ondelete="SET NULL")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL")
    )
    field_path: Mapped[str] = mapped_column(
        sa.Text, nullable=False, comment="Canonical JSON path, e.g. price.list"
    )
    value_before: Mapped[dict | list | str | int | float | bool | None] = mapped_column(
        JSONB
    )
    value_after: Mapped[dict | list | str | int | float | bool | None] = mapped_column(
        JSONB
    )
    model_confidence: Mapped[float | None] = mapped_column(
        sa.REAL, comment="The model's confidence in value_before"
    )
    source_type: Mapped[SourceType] = mapped_column(
        pg_enum(SourceType, "source_type", create_type=False),
        nullable=False,
        comment="Snapshotted at write — the deal may change source later",
    )
    model: Mapped[str | None] = mapped_column(sa.Text)
    model_version: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(
        Timestamptz,
        nullable=False,
        server_default=sa.func.now(),
        comment="The export's ?since= cursor",
    )
