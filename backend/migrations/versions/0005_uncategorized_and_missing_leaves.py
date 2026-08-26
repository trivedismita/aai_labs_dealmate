"""Seed `uncategorized`, the `toys` parent, and the five missing leaves.

0003 seeds `categories` from `features.deals.backend.taxonomy.CATEGORIES` with
ON CONFLICT DO NOTHING, so an existing database never picks up rows added to
that list afterwards. This migration inserts the additions.

Why they were added:

- `uncategorized` gives the classifier somewhere to put "no signal matched".
  Without it the no-signal path had to name a real category, and the one it
  named — `electronics.tv` — silently absorbed every unclassifiable deal.
- `books.general`, `toys.general` and `electronics.tablet` are slugs the
  classifier already emitted as `custom.*`. `custom` is not a seeded parent, so
  ingestion's FK guard discarded those deals instead of filing them.
- `health.supplement` and `pets.pet-food` were likewise emitted but unseeded, so
  they were flattened to their parents on every ingest.
- `electronics.accessory` and `home.cleaning` are new. Printers, dash cams,
  chargers, dish soap and paper towels are staples of a deals feed and had no
  leaf that fit, which is part of why they fell through to the default.

Backfill: rows already stamped `electronics.tv` by the old fallback are NOT
rewritten here. That data is unrecoverable from the category column alone — a
genuine TV deal and a defaulted one are indistinguishable — so re-classifying
them is a separate data job against `deals.title`, not a schema migration.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


categories = sa.table(
    "categories",
    sa.column("slug", sa.Text),
    sa.column("label", sa.Text),
    sa.column("parent_slug", sa.Text),
    sa.column("sort_order", sa.Integer),
)

# (slug, label, parent_slug, sort_order). Parents first — parent_slug is a
# self-referencing FK.
#
# `pets`, `health` and `books` are listed even though they are already in
# `_TOP_LEVEL`: 0003 only inserts what the seed contained when it first ran, so
# a database created before those were added is missing them, and the leaves
# below would fail their FK. Every insert is ON CONFLICT DO NOTHING, so listing
# them costs nothing on a database that already has them.
NEW_CATEGORIES = [
    ("pets", "Pets", None, 11),
    ("health", "Health", None, 12),
    ("books", "Books & Magazines", None, 13),
    ("toys", "Toys", None, 14),
    ("uncategorized", "Uncategorized", None, 15),
    ("electronics.tablet", "Tablet", "electronics", 22),
    ("electronics.accessory", "Accessory", "electronics", 23),
    ("home.cleaning", "Cleaning", "home", 24),
    ("health.supplement", "Supplement", "health", 25),
    ("pets.pet-food", "Pet Food", "pets", 26),
    ("books.general", "Books", "books", 27),
    ("toys.general", "Toys", "toys", 28),
]


def upgrade() -> None:
    for slug, label, parent_slug, sort_order in NEW_CATEGORIES:
        op.execute(
            pg_insert(categories)
            .values(
                slug=slug,
                label=label,
                parent_slug=parent_slug,
                sort_order=sort_order,
            )
            .on_conflict_do_nothing(index_elements=["slug"])
        )


def downgrade() -> None:
    # Children before parents. Deals referencing these slugs would block the
    # delete via the RESTRICT foreign key, which is the correct outcome: the
    # rows cannot be removed while anything is filed under them.
    for slug, _label, _parent, _order in reversed(NEW_CATEGORIES):
        op.execute(sa.delete(categories).where(categories.c.slug == slug))
