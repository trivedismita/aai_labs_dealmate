"""Reference fixtures for the contract-only auth surface.

Returned by handlers whose behaviour lands in Week 2, so the signup and login
UIs can integrate against real response shapes. Nothing here authenticates
anything.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from features.auth.backend.schemas import DigestPrefOut, User

EXAMPLE_USER_ID = uuid.UUID("44e8a1b2-9c3d-4e5f-8a7b-1c2d3e4f5a6b")


def example_user() -> User:
    return User(
        id=EXAMPLE_USER_ID,
        email="ada@example.com",
        display_name="Ada",
        onboarding_completed=False,
        created_at=datetime(2026, 8, 4, 14, 0, 0, tzinfo=timezone.utc),
    )


def example_digest_pref() -> DigestPrefOut:
    return DigestPrefOut(
        opted_in=False, timezone="America/Los_Angeles", last_sent_at=None, next_send_at=None
    )
