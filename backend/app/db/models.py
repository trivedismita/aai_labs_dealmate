"""Infrastructure tables — DB schema §4.9.

Not owned by any single feature: `idempotency_keys` backs the `Idempotency-Key`
header required on `POST /v1/deals` (API spec §6.0) and is available to any
future endpoint that needs replay protection.
"""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.db.types import JSONB, Timestamptz


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        sa.Index("ix_idempotency_keys_created_at", "created_at"),
        {"comment": "Replay protection for Idempotency-Key. 24h TTL, swept by a job."},
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    endpoint: Mapped[str] = mapped_column(sa.Text, primary_key=True)
    key: Mapped[str] = mapped_column(sa.Text, primary_key=True, comment="The Idempotency-Key header")

    request_hash: Mapped[bytes] = mapped_column(
        sa.LargeBinary,
        nullable=False,
        comment="Same key + different body is a client bug: 422, not a replay",
    )
    response_code: Mapped[int | None] = mapped_column(sa.Integer)
    response_body: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
