"""Users — API spec §6.1.

Account creation, the shell's bootstrap read, and deletion.

Deletion cascades but does **not** delete `correction_events`: those rows are
anonymised (`user_id` set to NULL) so a user exercising deletion rights does not
destroy the research asset built from their corrections (§4, retention).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from backend.app.core.errors import responses
from backend.app.db.session import get_session
from features.auth.backend.models import User as UserModel
from features.auth.backend.schemas import (
    CreateUserRequest,
    DigestPrefOut,
    MeResponse,
    User,
    UserResponse,
)
from features.auth.backend.service import clear_auth_cookies
from features.auth.backend.service import create_user as create_user_account
from features.auth.backend.session import (
    CsrfHeader,
    CurrentUser,
    SessionContext,
    check_csrf,
)

router = APIRouter(prefix="/v1/users", tags=["auth"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}

#: §6.7 default until the user opts in and the digest job picks a real slot.
DEFAULT_TIMEZONE = "America/Los_Angeles"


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
    description=(
        "One request, not three: the shell needs the user, the taste profile and "
        "the digest preference before it can render, and fanning out would make "
        "first paint wait on the slowest of the three.\n\n"
        "`taste_profile` is null before onboarding — a normal state, not an error."
    ),
    responses=responses(401),
)
def get_me(
    user: CurrentUser,
    db: Annotated[Session, Depends(get_session)],
) -> MeResponse:
    return MeResponse(
        user=to_user_schema(user),
        taste_profile=_taste_profile_out(db, user),
        digest_pref=_digest_pref_out(db, user),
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
)
def delete_me(
    user: CurrentUser,
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    csrf_token: CsrfHeader = None,
) -> Response:
    check_csrf(context[0], csrf_token)

    # §4 retention. `correction_events.user_id` is ON DELETE SET NULL and
    # `deal_id` is RESTRICT, so the cascade below anonymises the corrections
    # instead of destroying them — a user exercising deletion rights gives up
    # their identity in the dataset, not the dataset. Deals they submitted stay
    # published for the same reason (`submitted_by_user_id` is SET NULL).
    db.delete(user)
    db.flush()

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_auth_cookies(response)
    return response


def to_user_schema(user: UserModel) -> User:
    return User(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        onboarding_completed=user.onboarding_completed,
        created_at=user.created_at,
    )


def _taste_profile_out(db: Session, user: UserModel) -> object | None:
    # Imported inside the function, not at module scope: the profile feature
    # imports auth's schemas, so a top-level import would close the cycle.
    from features.profile.backend.api.v1.taste import taste_profile_for_user

    return taste_profile_for_user(db, user)


def _digest_pref_out(db: Session, user: UserModel) -> DigestPrefOut:
    from features.alerts.backend.models import DigestPref

    row = db.get(DigestPref, user.id)
    if row is None:
        return DigestPrefOut(opted_in=False, timezone=DEFAULT_TIMEZONE)
    # `next_send_at` is derived by the digest job (§6.7), which does not run in
    # the MVP — reporting a slot we would not honour would be a lie.
    return DigestPrefOut(
        opted_in=row.opted_in,
        timezone=row.timezone,
        last_sent_at=row.last_sent_at,
        next_send_at=None,
    )
