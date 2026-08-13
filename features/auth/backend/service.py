"""Auth behaviour for the §6.1 account/session endpoints."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

import sqlalchemy as sa
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.core.errors import APIError, ErrorCode
from backend.app.core.wire import utcnow
from features.auth.backend.models import Session as SessionModel
from features.auth.backend.models import User as UserModel
from features.auth.backend.schemas import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    SESSION_TTL_DAYS,
    CreateUserRequest,
    LoginRequest,
    User,
    UserResponse,
)

password_hasher = PasswordHasher()


def create_user(payload: CreateUserRequest, response: Response, db: Session) -> UserResponse:
    email = _normalize_email(str(payload.email))
    if _find_user_by_email(db, email):
        raise APIError(ErrorCode.EMAIL_EXISTS, "An account already exists for this email.", field="email")

    user = UserModel(
        email=email,
        password_hash=password_hasher.hash(payload.password),
        display_name=_display_name(payload.display_name, email),
    )
    db.add(user)

    try:
        db.flush()
    except IntegrityError as exc:
        raise APIError(
            ErrorCode.EMAIL_EXISTS,
            "An account already exists for this email.",
            field="email",
        ) from exc

    _start_session(response, db, user)
    return UserResponse(user=_to_user_schema(user))


def login(payload: LoginRequest, response: Response, db: Session) -> UserResponse:
    email = _normalize_email(str(payload.email))
    user = _find_user_by_email(db, email)

    if user is None or not _password_matches(user.password_hash, payload.password):
        raise APIError(ErrorCode.INVALID_CREDENTIALS, "Email or password is incorrect.")

    if password_hasher.check_needs_rehash(user.password_hash):
        user.password_hash = password_hasher.hash(payload.password)

    _start_session(response, db, user)
    return UserResponse(user=_to_user_schema(user))


def logout(session_token: str | None, response: Response, db: Session) -> None:
    if session_token:
        db.execute(
            sa.delete(SessionModel).where(
                SessionModel.token_hash == _hash_token(session_token),
            )
        )

    _clear_auth_cookies(response)


def _find_user_by_email(db: Session, email: str) -> UserModel | None:
    return db.scalar(sa.select(UserModel).where(UserModel.email == email))


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _display_name(display_name: str | None, email: str) -> str:
    if display_name and display_name.strip():
        return display_name.strip()
    return email.split("@", maxsplit=1)[0] or "there"


def _password_matches(password_hash: str, password: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def _start_session(response: Response, db: Session, user: UserModel) -> None:
    session_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    expires_at = utcnow() + timedelta(days=SESSION_TTL_DAYS)

    db.add(
        SessionModel(
            user_id=user.id,
            token_hash=_hash_token(session_token),
            csrf_token_hash=_hash_token(csrf_token),
            expires_at=expires_at,
        )
    )
    db.flush()

    settings = get_settings()
    response.set_cookie(
        SESSION_COOKIE_NAME,
        session_token,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        expires=expires_at,
        path="/",
    )
    response.set_cookie(
        CSRF_COOKIE_NAME,
        csrf_token,
        httponly=False,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        expires=expires_at,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        SESSION_COOKIE_NAME,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )
    response.delete_cookie(
        CSRF_COOKIE_NAME,
        httponly=False,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )


def _hash_token(token: str) -> bytes:
    return hashlib.sha256(token.encode("utf-8")).digest()


def _to_user_schema(user: UserModel) -> User:
    return User(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        onboarding_completed=user.onboarding_completed,
        created_at=user.created_at,
    )
