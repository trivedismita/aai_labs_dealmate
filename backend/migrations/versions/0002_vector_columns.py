"""Vector columns, isolated.

DB schema §1: `deals.embedding`, `taste_profiles.taste_vector` and
`taste_profiles.explicit_vector` share dimension N. Changing N is a table
rewrite, so all three live in this one migration — re-dimensioning means editing
`VECTOR_DIM` and replaying 0002, not hunting through the schema.

N = 384 is interim, pending API spec §11 Q3 (Kimi K3 embedding dimension, owner
Rob, needed Day 3). Nothing writes a real embedding until N is confirmed.

No ANN index at MVP: an exact scan over ~200 rows is roughly 0.2 ms, which beats
an index. Revisit HNSW above roughly 50k deals.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op
from backend.app.db.types import VECTOR_DIM

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.add_column(
        "deals",
        sa.Column(
            "embedding",
            Vector(VECTOR_DIM),
            nullable=True,
            comment="L2-normalised. Written at publish. Compared with <=>.",
        ),
    )
    op.add_column(
        "taste_profiles",
        sa.Column(
            "explicit_vector",
            Vector(VECTOR_DIM),
            nullable=True,
            comment="Anchor for the drift clamp in F5",
        ),
    )
    op.add_column(
        "taste_profiles",
        sa.Column(
            "taste_vector",
            Vector(VECTOR_DIM),
            nullable=True,
            comment=(
                "Never returned to a client. NULL means the feed takes the "
                "fallback_popular path."
            ),
        ),
    )


def downgrade() -> None:
    op.drop_column("taste_profiles", "taste_vector")
    op.drop_column("taste_profiles", "explicit_vector")
    op.drop_column("deals", "embedding")
    # The extension is left in place: other schemas in the same database may use it.
