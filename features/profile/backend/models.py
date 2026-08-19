"""Taste profile — DB schema §4.3 (`taste_profiles`).

The vector columns are added by migration 0002, not 0001: their dimension is
blocked on API spec §11 Q3 and changing it rewrites the table.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.db.types import VECTOR_DIM, Money, SlugArray, Timestamptz, Vector


class TasteProfile(Base):
    __tablename__ = "taste_profiles"
    __table_args__ = (
        sa.CheckConstraint(
            "source IN ('explicit', 'implicit')", name="taste_profile_source_enum"
        ),
        sa.Index(
            "ix_taste_profiles_implicit_nudged",
            "last_nudged_at",
            postgresql_where=sa.text("source = 'implicit'"),
        ),
        sa.CheckConstraint("price_min IS NULL OR price_min >= 0", name="price_min_non_negative"),
        sa.CheckConstraint("price_max IS NULL OR price_max >= 0", name="price_max_non_negative"),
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
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("1"))

    # Slugs referencing categories/attributes/brands/merchants. Validated in the
    # application: Postgres cannot foreign-key an array element (DB schema §5).
    categories: Mapped[list[str]] = mapped_column(
        SlugArray, nullable=False, server_default=sa.text("'{}'::text[]")
    )
    attributes: Mapped[list[str]] = mapped_column(
        SlugArray, nullable=False, server_default=sa.text("'{}'::text[]")
    )
    brands: Mapped[list[str]] = mapped_column(
        SlugArray, nullable=False, server_default=sa.text("'{}'::text[]")
    )
    merchants: Mapped[list[str]] = mapped_column(
        SlugArray, nullable=False, server_default=sa.text("'{}'::text[]")
    )

    price_min: Mapped[Decimal | None] = mapped_column(Money)
    price_max: Mapped[Decimal | None] = mapped_column(Money)
    currency: Mapped[str | None] = mapped_column(sa.Text)
    budget_preference: Mapped[str | None] = mapped_column(sa.Text)

    # Added by migration 0002 — see module docstring.
    explicit_vector: Mapped[list[float] | None] = mapped_column(
        Vector(VECTOR_DIM), comment="Anchor for the drift clamp in F5"
    )
    taste_vector: Mapped[list[float] | None] = mapped_column(
        Vector(VECTOR_DIM),
        comment="Never returned to a client. NULL means the feed takes the fallback_popular path.",
    )

    # Added by migration 0004 — see that file for why provenance is tracked.
    source: Mapped[str] = mapped_column(
        sa.Text,
        nullable=False,
        server_default=sa.text("'explicit'"),
        comment="explicit = the user answered onboarding; implicit = derived from behaviour",
    )
    signal_count: Mapped[int] = mapped_column(
        sa.Integer,
        nullable=False,
        server_default=sa.text("0"),
        comment="Engagement events an implicit profile was derived from; 0 for explicit",
    )

    last_nudged_at: Mapped[datetime | None] = mapped_column(
        Timestamptz, comment="Watermark for the nightly nudge job (F5)"
    )
    updated_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
