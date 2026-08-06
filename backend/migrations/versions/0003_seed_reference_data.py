"""Seed reference data — taxonomy, brands, merchant allowlist, RSS feeds.

Reference rows are part of the schema contract, not user data: `GET /v1/taxonomy`
and `GET /v1/merchants` must serve the same vocabulary the extraction prompt is
constrained to and the RESTRICT foreign keys on `deals` enforce. Seeding them in
a migration keeps a fresh database usable and CI deterministic.

Statements are built as SQLAlchemy constructs and passed to `op.execute` rather
than as parameterised raw text, so `alembic upgrade head --sql` renders real
literals instead of NULLs. Every insert is ON CONFLICT DO NOTHING, so replaying
is safe and a later allowlist load does not fight this one.

Two seeds are placeholders, flagged in `features/deals/backend/taxonomy.py`:
brands (pending the Day-3 taxonomy review) and merchants (pending Madhuri's
allowlist JSON, §10). Replacing them is a data load, not a migration.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from sqlalchemy.dialects.postgresql import insert as pg_insert

from alembic import op
from features.deals.backend.taxonomy import (
    ATTRIBUTES,
    BRANDS,
    CATEGORIES,
    MERCHANT_ALLOWLIST_VERSION,
    MERCHANTS,
    TAXONOMY_VERSION,
)

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Derived from Madhuri's source registry in
# features/ingestion/backend/sources/*.yaml — ttl_minutes is poll_interval_seconds / 60.
RSS_FEEDS = [
    (
        "slickdeals_frontpage",
        "https://slickdeals.net/newsearch.php?mode=frontpage&searcharea=deals&searchin=first&rss=1",
        5,
    ),
    ("buildapcsales", "https://www.reddit.com/r/buildapcsales/.rss", 10),
    ("isthereanydeal", "https://isthereanydeal.com/feeds/US/USD/deals.rss", 15),
    ("hip2save", "https://hip2save.com/feed/", 30),
    ("techbargains", "https://feeds.feedburner.com/techbargains", 30),
]

# Lightweight table stubs — the real definitions live in the feature models; these
# exist only so the inserts compile.
taxonomy_versions = sa.table(
    "taxonomy_versions",
    sa.column("id", sa.Integer),
    sa.column("version", sa.Integer),
    sa.column("updated_at", sa.TIMESTAMP(timezone=True)),
)
categories = sa.table(
    "categories",
    sa.column("slug", sa.Text),
    sa.column("label", sa.Text),
    sa.column("parent_slug", sa.Text),
    sa.column("sort_order", sa.Integer),
)
attributes = sa.table(
    "attributes",
    sa.column("slug", sa.Text),
    sa.column("label", sa.Text),
    sa.column("group_name", sa.Text),
)
brands = sa.table("brands", sa.column("slug", sa.Text), sa.column("label", sa.Text))
merchants = sa.table(
    "merchants",
    sa.column("id", sa.Text),
    sa.column("name", sa.Text),
    sa.column("domain", sa.Text),
    sa.column("url_patterns", postgresql.JSONB),
    sa.column("trust_tier", sa.Text),
    sa.column("allowlist_version", sa.Integer),
)
rss_feeds = sa.table(
    "rss_feeds",
    sa.column("feed_id", sa.Text),
    sa.column("url", sa.Text),
    sa.column("ttl_minutes", sa.Integer),
)

TRUST_TIER = postgresql.ENUM(name="trust_tier", create_type=False)


def upgrade() -> None:
    op.execute(
        pg_insert(taxonomy_versions)
        .values(id=1, version=TAXONOMY_VERSION)
        .on_conflict_do_update(
            index_elements=["id"], set_={"version": TAXONOMY_VERSION, "updated_at": sa.func.now()}
        )
    )

    # Parents before children: categories.parent_slug is a self-referencing FK.
    for category in sorted(CATEGORIES, key=lambda c: (c.parent_slug is not None, c.sort_order)):
        op.execute(
            pg_insert(categories)
            .values(
                slug=category.slug,
                label=category.label,
                parent_slug=category.parent_slug,
                sort_order=category.sort_order,
            )
            .on_conflict_do_nothing(index_elements=["slug"])
        )

    for attribute in ATTRIBUTES:
        op.execute(
            pg_insert(attributes)
            .values(slug=attribute.slug, label=attribute.label, group_name=attribute.group_name)
            .on_conflict_do_nothing(index_elements=["slug"])
        )

    for brand in BRANDS:
        op.execute(
            pg_insert(brands)
            .values(slug=brand.slug, label=brand.label)
            .on_conflict_do_nothing(index_elements=["slug"])
        )

    for merchant in MERCHANTS:
        op.execute(
            pg_insert(merchants)
            .values(
                id=merchant.id,
                name=merchant.name,
                domain=merchant.domain,
                # Cast an explicitly-Text literal: JSONB and enum types have no
                # literal renderer, but `CAST('...' AS jsonb)` compiles in both modes.
                url_patterns=sa.cast(
                    sa.literal(json.dumps(merchant.url_patterns), sa.Text), postgresql.JSONB
                ),
                trust_tier=sa.cast(sa.literal(merchant.trust_tier, sa.Text), TRUST_TIER),
                allowlist_version=MERCHANT_ALLOWLIST_VERSION,
            )
            .on_conflict_do_nothing(index_elements=["id"])
        )

    for feed_id, url, ttl_minutes in RSS_FEEDS:
        op.execute(
            pg_insert(rss_feeds)
            .values(feed_id=feed_id, url=url, ttl_minutes=ttl_minutes)
            .on_conflict_do_nothing(index_elements=["feed_id"])
        )


def downgrade() -> None:
    # RESTRICT foreign keys from `deals` will (correctly) block this if any deal
    # references a seeded row. That is the point: reference data outlives the seed.
    op.execute(rss_feeds.delete().where(rss_feeds.c.feed_id.in_([f for f, _, _ in RSS_FEEDS])))
    op.execute(merchants.delete().where(merchants.c.id.in_([m.id for m in MERCHANTS])))
    op.execute(brands.delete().where(brands.c.slug.in_([b.slug for b in BRANDS])))
    op.execute(attributes.delete().where(attributes.c.slug.in_([a.slug for a in ATTRIBUTES])))
    # Children before parents.
    for category in sorted(CATEGORIES, key=lambda c: c.parent_slug is None):
        op.execute(categories.delete().where(categories.c.slug == category.slug))
    op.execute(taxonomy_versions.delete().where(taxonomy_versions.c.id == 1))
