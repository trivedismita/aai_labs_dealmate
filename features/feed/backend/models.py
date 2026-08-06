"""Behavioural tables — DB schema §4.6.

`behavioral_events` is the append-only signal log; `user_deal_states` is the
materialised view of it that the feed reads. Two tables on purpose (API spec §F4):
hide must filter the very next request, while the taste-vector nudge is batched.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.db.enums import EventAction, pg_enum
from backend.app.db.types import Timestamptz


class BehavioralEvent(Base):
    __tablename__ = "behavioral_events"
    __table_args__ = (
        # This is the whole idempotency story for POST /v1/events: a client retry
        # collides here instead of needing server-side dedupe logic.
        sa.UniqueConstraint("user_id", "client_event_id", name="uq_behavioral_events_user_id_client_event_id"),
        sa.Index("ix_behavioral_events_user_id_created_at", "user_id", "created_at"),
        {
            "comment": "Retained forever. Monthly range partitioning is the v1 plan, "
            "deliberately not built in MVP."
        },
    )

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="SET NULL")
    )
    deal_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("deals.deal_id", ondelete="CASCADE"), nullable=False
    )
    action: Mapped[EventAction] = mapped_column(
        pg_enum(EventAction, "event_action", create_type=False), nullable=False
    )
    client_event_id: Mapped[str] = mapped_column(sa.Text, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, comment="Client clock — clamped server-side against skew"
    )
    created_at: Mapped[datetime] = mapped_column(
        Timestamptz,
        nullable=False,
        server_default=sa.func.now(),
        comment="Server clock. Ordering and the nudge-job watermark use this, not occurred_at.",
    )


class UserDealState(Base):
    """Materialised viewer state, rebuildable by replaying `behavioral_events`."""

    __tablename__ = "user_deal_states"
    __table_args__ = (
        sa.Index("ix_user_deal_states_hidden", "user_id", postgresql_where=sa.text("hidden")),
        sa.Index(
            "ix_user_deal_states_saved",
            "user_id",
            sa.text("updated_at DESC"),
            postgresql_where=sa.text("saved"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    deal_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("deals.deal_id", ondelete="CASCADE"), primary_key=True
    )
    saved: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.false())
    voted: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.false())
    hidden: Mapped[bool] = mapped_column(
        sa.Boolean,
        nullable=False,
        server_default=sa.false(),
        comment="Filters the candidate set on the next feed request — not batched",
    )
    opened_at: Mapped[datetime | None] = mapped_column(Timestamptz)
    updated_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
