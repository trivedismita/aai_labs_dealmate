"""Identity tables — DB schema §4.3 (`users`, `sessions`)."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.db.types import CITEXT, Timestamptz


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        sa.CheckConstraint(
            "display_name IS NULL OR char_length(display_name) BETWEEN 1 AND 50",
            name="display_name_length",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    # citext so 'Ada@x.com' and 'ada@x.com' collide on the unique index rather
    # than becoming two accounts.
    email: Mapped[str] = mapped_column(CITEXT, nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(
        sa.Text, nullable=False, comment="argon2id — never returned, never logged"
    )
    display_name: Mapped[str | None] = mapped_column(sa.Text)
    onboarding_completed: Mapped[bool] = mapped_column(
        sa.Boolean, nullable=False, server_default=sa.false()
    )
    onboarding_completed_at: Mapped[datetime | None] = mapped_column(Timestamptz)
    created_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )


class Session(Base):
    """API spec §F8: httpOnly + Secure + SameSite=Lax cookie, 7-day expiry.

    Only hashes are stored. A database dump does not hand anyone a live session.
    """

    __tablename__ = "sessions"
    __table_args__ = (
        sa.Index("ix_sessions_user_id", "user_id"),
        sa.Index("ix_sessions_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, primary_key=True, server_default=sa.text("gen_random_uuid()")
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        sa.Uuid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[bytes] = mapped_column(
        sa.LargeBinary, nullable=False, unique=True, comment="SHA-256 of the cookie value"
    )
    csrf_token_hash: Mapped[bytes] = mapped_column(sa.LargeBinary, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(Timestamptz, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        Timestamptz, nullable=False, server_default=sa.func.now()
    )
