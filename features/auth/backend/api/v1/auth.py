"""Session auth — API spec §6.1 and §F8."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Response, status
from sqlalchemy.orm import Session

from backend.app.db.session import get_session
from backend.app.core.errors import responses
from features.auth.backend.service import login as login_user
from features.auth.backend.service import logout as logout_user
from features.auth.backend.schemas import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_DAYS,
    LoginRequest,
    UserResponse,
)

router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post(
    "/login",
    response_model=UserResponse,
    summary="Start a session",
    description=(
        f"On success, sets `{SESSION_COOKIE_NAME}` — httpOnly, Secure, "
        f"SameSite=Lax, {SESSION_TTL_DAYS}-day expiry — and issues a CSRF token "
        "required on every subsequent mutating request.\n\n"
        "Rate limit: 10 / min / IP, with exponential backoff after 5 failures.\n\n"
        "**Contract-only build:** returns the response shape but issues no cookie "
        "and authenticates nothing. Do not treat a 200 here as a session."
    ),
    responses=responses(401, 422, 429),
)
def login(
    payload: LoginRequest,
    response: Response,
    db: Annotated[Session, Depends(get_session)],
) -> UserResponse:
    return login_user(payload, response, db)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="End the session",
    description="Deletes the session row and clears the cookie. Idempotent.",
    responses=responses(403),
)
def logout(
    response: Response,
    db: Annotated[Session, Depends(get_session)],
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)] = None,
) -> Response:
    logout_user(session_token, response, db)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
