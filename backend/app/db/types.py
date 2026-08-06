"""Shared column types — DB schema §1 conventions.

Vector dimension: three columns share N (`deals.embedding`,
`taste_profiles.taste_vector`, `taste_profiles.explicit_vector`). Changing N is a
table rewrite, so all three are created in one isolated migration (0002) and the
value is defined here, once.

N = 384 is interim, pending API spec §11 Q3 (Kimi K3 embedding dimension, owner
Rob, needed Day 3). No real embedding is written until N is confirmed.
"""

from __future__ import annotations

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import ARRAY, CITEXT, JSONB

VECTOR_DIM = 384

#: numeric(12,2) — money in the database, decimal string on the wire. Never float.
Money = sa.Numeric(12, 2)

#: timestamptz everywhere, stored UTC, emitted RFC3339 Z. Never `timestamp`.
Timestamptz = sa.TIMESTAMP(timezone=True)

#: text[] of taxonomy slugs. Postgres cannot foreign-key an array element, so
#: membership is validated in the application (DB schema §5).
SlugArray = ARRAY(sa.Text())

__all__ = [
    "ARRAY",
    "CITEXT",
    "JSONB",
    "VECTOR_DIM",
    "Money",
    "SlugArray",
    "Timestamptz",
    "Vector",
]
