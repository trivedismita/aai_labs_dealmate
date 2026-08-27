"""Seed `electronics.monitor` leaf for Dell monitors etc.

Dell S2725DS and similar monitor deals were being classified as
`electronics` top-level (or `electronics.accessory`) because no monitor leaf
existed. Alerts like "dell monitor under 300" parsed to `electronics.monitor`
(a slug the stub parser emitted) which the FK guard rejected or was created
as custom via sync_taxonomy, but deals never got that category, so strict
matching failed. Lenient matching in code now handles it, but the canonical
taxonomy should include the leaf.

This is a separate revision rather than an edit to 0005/0006 because those
have already run in production: alembic records them as applied and would
never re-execute them, so a slug appended there would exist in the seed list
and never in the database.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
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
    ("electronics.monitor", "Monitor", "electronics", 30),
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
