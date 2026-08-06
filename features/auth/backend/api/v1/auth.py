"""Session auth — API spec §6.1 and §F8.

Cookie sessions, not Bearer JWT. The Profile spec said both; they need different
defenses (Bearer needs XSS-safe storage, cookies need CSRF) and picking both
means implementing neither properly. This is §11 Q4 — PROPOSED, needed Day 2.

`INVALID_CREDENTIALS` deliberately does not distinguish an unknown email from a
wrong password: the difference is a user-enumeration oracle.

Status: contract-complete, behaviour pending (Week 2).
"""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from backend.app.core.errors import responses
from features.auth.backend.fixtures import example_user
from features.auth.backend.schemas import (
    SESSION_COOKIE_NAME,
    SESSION_TTL_DAYS,
    LoginRequest,
    UserResponse,
)

router = APIRouter(prefix="/v1/auth", tags=["auth"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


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
    openapi_extra=CONTRACT_ONLY,
)
def login(payload: LoginRequest, response: Response) -> UserResponse:
    return UserResponse(user=example_user())


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="End the session",
    description="Deletes the session row and clears the cookie. Idempotent.",
    responses=responses(403),
    openapi_extra=CONTRACT_ONLY,
)
def logout(response: Response) -> Response:
    response.delete_cookie(SESSION_COOKIE_NAME, httponly=True, secure=True, samesite="lax")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
