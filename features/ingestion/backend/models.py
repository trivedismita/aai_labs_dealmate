"""RSS ingestion tables — DB schema §4.2.

Madhuri owns the source registry and poll scheduling; these tables are the
backend side of the interface (`POST /internal/ingest/rss/{feed_id}/poll`).
`ttl_minutes` is the compliance control: honouring each feed's declared TTL is a
locked requirement of the ingestion policy (API spec Appendix C).
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.db.types import Timestamptz


class RssFeed(Base):
    __tablename__ = "rss_feeds"
    __table_args__ = (sa.CheckConstraint("ttl_minutes > 0", name="ttl_positive"),)

    feed_id: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    url: Mapped[str] = mapped_column(sa.Text, nullable=False, unique=True)
    ttl_minutes: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("60")
    )
    last_polled_at: Mapped[datetime | None] = mapped_column(Timestamptz)
    etag: Mapped[str | None] = mapped_column(sa.Text)
    last_modified: Mapped[str | None] = mapped_column(
        sa.Text, comment="Raw header value, replayed as If-Modified-Since"
    )
    consecutive_errors: Mapped[int] = mapped_column(
        sa.Integer, nullable=False, server_default=sa.text("0")
    )
    last_error: Mapped[str | None] = mapped_column(sa.Text)
    enabled: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.true())


class RssSeenGuid(Base):
    """One row per `<guid>` we have already processed. The composite PK is the
    skip check in F2 — re-polling a feed cannot create duplicate deals."""

    __tablename__ = "rss_seen_guids"

    feed_id: Mapped[str] = mapped_column(
        sa.Text, sa.ForeignKey("rss_feeds.feed_id", ondelete="CASCADE"), primary_key=True
    )
    guid: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
