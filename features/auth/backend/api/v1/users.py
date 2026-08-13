"""Users — API spec §6.1.

Account creation, the shell's bootstrap read, and deletion.

Deletion cascades but does **not** delete `correction_events`: those rows are
anonymised (`user_id` set to NULL) so a user exercising deletion rights does not
destroy the research asset built from their corrections (§4, retention).

Status: contract-complete, behaviour pending (Week 2).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from backend.app.db.session import get_session
from backend.app.core.errors import responses
from features.auth.backend.fixtures import example_digest_pref, example_user
from features.auth.backend.service import create_user as create_user_account
from features.auth.backend.schemas import CreateUserRequest, MeResponse, UserResponse

router = APIRouter(prefix="/v1/users", tags=["auth"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}

@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=UserResponse,
    summary="Create an account",
    description=(
        "Password is hashed with argon2id and never returned, logged, or echoed in "
        "an error. A session is established on success.\n\n"
        "Rate limit: 5 / min / IP."
    ),
    responses=responses(409, 422, 429),
)
def create_user(
    payload: CreateUserRequest,
    response: Response,
    db: Annotated[Session, Depends(get_session)],
) -> UserResponse:
    return create_user_account(payload, response, db)


@router.get(
    "/me",
    response_model=MeResponse,
    summary="Everything the app shell needs on first paint",
    responses=responses(401),
    openapi_extra=CONTRACT_ONLY,
)
def get_me() -> MeResponse:
    user = example_user()
    return MeResponse(
        user=user,
        taste_profile=None,
        digest_pref=example_digest_pref(),
        onboarding_completed=user.onboarding_completed,
    )


@router.delete(
    "/me",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete the account",
    description=(
        "Cascades across sessions, taste profile, events, alerts and digest state. "
        "`correction_events` are anonymised rather than deleted."
    ),
    responses=responses(401, 403),
    openapi_extra=CONTRACT_ONLY,
)
def delete_me() -> Response:
    return Response(status_code=status.HTTP_204_NO_CONTENT)
