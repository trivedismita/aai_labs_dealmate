"""Seed `home.office` for stationery and school supplies.

Notebooks, pens, markers and binders are regulars in these feeds — Mead,
Sharpie and back-to-school bundles all appear on the Slickdeals frontpage — and
they had no leaf that fit, so they fell to `uncategorized`.

This is a separate revision rather than an edit to 0005 because 0005 has
already run in production: alembic records it as applied and would never
re-execute it, so a slug appended there would exist in the seed list and never
in the database.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


categories = sa.table(
    "categories",
    sa.column("slug", sa.Text),
    sa.column("label", sa.Text),
    sa.column("parent_slug", sa.Text),
    sa.column("sort_order", sa.Integer),
)

NEW_CATEGORIES = [
    ("home.office", "Office & School", "home", 29),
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
    for slug, _label, _parent, _order in reversed(NEW_CATEGORIES):
        op.execute(sa.delete(categories).where(categories.c.slug == slug))
