"""Session resolution and the auth dependencies — API spec §6.1, §F8.

`feed.py`, `taste.py` and `service.py` had each grown their own copy of "hash
the cookie, look up the row, load the user". Three copies means a change to the
session rules lands in two of the three. One copy lives here and the routes
depend on it.

CSRF is double-submit (§F8): the readable `dealmate_csrf` cookie is echoed in
`X-CSRF-Token`, and the hash of the header must match the session row. It is
only enforced when a session cookie is present — with no session there is no
authority to forge, and requiring it would break anonymous reads.
"""

from __future__ import annotations

import hashlib
from typing import Annotated

import sqlalchemy as sa
from fastapi import Cookie, Depends, Header
from sqlalchemy.orm import Session as DbSession

from backend.app.core.errors import APIError, ErrorCode
from backend.app.core.wire import utcnow
from backend.app.db.session import get_session
from features.auth.backend.models import Session as SessionModel
from features.auth.backend.models import User as UserModel
from features.auth.backend.schemas import CSRF_HEADER_NAME, SESSION_COOKIE_NAME


def hash_token(token: str) -> bytes:
    """Only hashes are stored, so a database dump hands nobody a live session."""
    return hashlib.sha256(token.encode("utf-8")).digest()


def resolve_session(
    db: DbSession, session_token: str | None
) -> tuple[SessionModel | None, UserModel | None]:
    """Look up a live session and its user. Returns `(None, None)` for anything
    that is not a currently valid session — including an unreachable database,
    because a read path must not 500 when the session store is down."""
    if not session_token:
        return None, None
    try:
        row = db.scalar(
            sa.select(SessionModel).where(
                SessionModel.token_hash == hash_token(session_token),
                SessionModel.expires_at > utcnow(),
            )
        )
        if row is None:
            return None, None
        user = db.get(UserModel, row.user_id)
        if user is None:
            return None, None
        return row, user
    except Exception:
        return None, None


def check_csrf(session_row: SessionModel | None, csrf_header: str | None) -> None:
    """No session → nothing to protect. A session with a missing or mismatched
    header → 403."""
    if session_row is None:
        return
    if not csrf_header or hash_token(csrf_header) != session_row.csrf_token_hash:
        raise APIError(ErrorCode.CSRF_FAILED, "CSRF token missing or invalid.")


# --------------------------------------------------------------------------- #
# FastAPI dependencies
# --------------------------------------------------------------------------- #

SessionCookie = Annotated[str | None, Cookie(alias=SESSION_COOKIE_NAME)]
CsrfHeader = Annotated[str | None, Header(alias=CSRF_HEADER_NAME)]


def session_context(
    db: Annotated[DbSession, Depends(get_session)],
    session_token: SessionCookie = None,
) -> tuple[SessionModel | None, UserModel | None]:
    return resolve_session(db, session_token)


SessionContext = Annotated[
    tuple[SessionModel | None, UserModel | None], Depends(session_context)
]


def optional_user(context: SessionContext) -> UserModel | None:
    """For read paths that are meaningful signed out — the feed, chiefly."""
    return context[1]


def require_user(context: SessionContext) -> UserModel:
    _, user = context
    if user is None:
        raise APIError(ErrorCode.UNAUTHENTICATED, "Sign in to continue.")
    return user


OptionalUser = Annotated[UserModel | None, Depends(optional_user)]
CurrentUser = Annotated[UserModel, Depends(require_user)]
