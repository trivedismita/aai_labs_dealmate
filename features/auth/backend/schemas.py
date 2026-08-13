"""Auth and user schemas — API spec §6.1 and §F8."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, EmailStr, Field

from backend.app.core.wire import Timestamp

#: §F8 / §9. The cookie is httpOnly + Secure + SameSite=Lax with a 7-day expiry,
#: and every mutating request additionally carries a CSRF token.
SESSION_COOKIE_NAME = "dealmate_session"
CSRF_COOKIE_NAME = "dealmate_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
SESSION_TTL_DAYS = 7

#: Long enough to matter, short enough that nobody pastes a password into a field
#: that silently truncates. argon2id handles the rest.
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256


class CreateUserRequest(BaseModel):
    email: EmailStr
    password: str = Field(
        min_length=MIN_PASSWORD_LENGTH,
        max_length=MAX_PASSWORD_LENGTH,
        description="Hashed with argon2id. Never returned, never logged, never echoed in an error.",
    )
    display_name: str | None = Field(default=None, min_length=1, max_length=50)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(max_length=MAX_PASSWORD_LENGTH)


class User(BaseModel):
    id: uuid.UUID
    email: EmailStr
    display_name: str | None = None
    onboarding_completed: bool = False
    created_at: Timestamp


class UserResponse(BaseModel):
    user: User


class DigestPrefOut(BaseModel):
    opted_in: bool
    timezone: str = Field(description="IANA name", examples=["America/Los_Angeles"])
    last_sent_at: Timestamp | None = None
    next_send_at: Timestamp | None = None


class MeResponse(BaseModel):
    """`GET /v1/users/me` returns everything the shell needs on first paint, so
    the app does not fan out three requests before it can render."""

    user: User
    taste_profile: object | None = Field(
        default=None, description="TasteProfile, or null before onboarding"
    )
    digest_pref: DigestPrefOut | None = None
    onboarding_completed: bool = False


class CsrfTokenResponse(BaseModel):
    csrf_token: str = Field(
        description="Send as X-CSRF-Token on every mutating request"
    )
