"""Alerts and digest tables — DB schema §4.7 and §4.8."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.db.enums import AlertStatus, DigestStatus, pg_enum
from backend.app.db.types import JSONB, Timestamptz


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        sa.Index("ix_alerts_user_id", "user_id"),
        sa.Index("ix_alerts_status", "status", postgresql_where=sa.text("status = 'active'")),
        sa.CheckConstraint("scope = 'new_deals_only'", name="mvp_scope"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid,
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="Max 20 active per user, app-enforced",
    )
    raw_nl_input: Mapped[str] = mapped_column(
        sa.Text, nullable=False, comment="The user's own words — rendered verbatim as the card title"
    )
    parsed: Mapped[dict] = mapped_column(
        JSONB,
        nullable=False,
        comment="{category, attributes[], max_price, currency} — re-validated server-side",
    )
    confidence: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
    )
    ambiguities: Mapped[list] = mapped_column(
        JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
    )
    status: Mapped[AlertStatus] = mapped_column(
        pg_enum(AlertStatus, "alert_status", create_type=False),
        nullable=False,
        server_default=sa.text("'active'::alert_status"),
    )
    scope: Mapped[str] = mapped_column(
        sa.Text,
        nullable=False,
        server_default=sa.text("'new_deals_only'"),
        comment="Month 1 matches newly published deals only — there is no price polling",
    )
    created_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )


class AlertMatch(Base):
    """The composite PK is the fan-out dedupe — re-running the matcher is safe
    by construction rather than by remembering to check first."""

    __tablename__ = "alert_matches"
    __table_args__ = (
        sa.Index("ix_alert_matches_alert_id_matched_at", "alert_id", sa.text("matched_at DESC")),
        sa.Index("ix_alert_matches_deal_id", "deal_id"),
    )

    alert_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("alerts.id", ondelete="CASCADE"), primary_key=True
    )
    deal_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("deals.deal_id", ondelete="CASCADE"), primary_key=True
    )
    matched_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
    notified_at: Mapped[datetime | None] = mapped_column(Timestamptz)


class DigestPref(Base):
    __tablename__ = "digest_prefs"

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    opted_in: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.false())
    timezone: Mapped[str] = mapped_column(
        sa.Text, nullable=False, comment="IANA name, validated against pg_timezone_names"
    )
    last_sent_at: Mapped[datetime | None] = mapped_column(Timestamptz)
    unsubscribe_token: Mapped[bytes] = mapped_column(
        sa.LargeBinary,
        nullable=False,
        unique=True,
        comment="32 CSPRNG bytes, compared in constant time",
    )
    updated_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )


class DigestSend(Base):
    """`UNIQUE (user_id, week_key)` is the duplicate-send protection the Readiness
    Review demands: a double send becomes a database error, not a code path
    someone has to remember. Rows are never deleted."""

    __tablename__ = "digest_sends"
    __table_args__ = (
        sa.UniqueConstraint("user_id", "week_key", name="uq_digest_sends_user_id_week_key"),
        sa.Index("ix_digest_sends_status", "status", postgresql_where=sa.text("status = 'pending'")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    week_key: Mapped[str] = mapped_column(
        sa.Text, nullable=False, comment="ISO year-week computed in the user's own timezone"
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[DigestStatus] = mapped_column(
        pg_enum(DigestStatus, "digest_status", create_type=False),
        nullable=False,
        server_default=sa.text("'pending'::digest_status"),
    )
    error: Mapped[str | None] = mapped_column(sa.Text)
    sent_at: Mapped[datetime | None] = mapped_column(Timestamptz)
    created_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
