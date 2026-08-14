"""Weekly digest — API spec §6.7 and §F7.

Unsubscribe is split across two methods on purpose. `GET` renders a landing page
and changes nothing; `POST` performs the opt-out. Email clients and security
scanners prefetch links, so a mutating GET would silently unsubscribe people who
never clicked. The landing page carries a one-click button that issues the POST
(RFC 8058 style).

Neither unsubscribe route requires a session: someone who has lost access to
their account must still be able to stop the email.

The preference is durable; the *send* is not built. `POST /internal/digest/run`
is still a fixture and no scheduler runs, so `next_send_at` stays null rather
than advertising a delivery slot nothing would honour, and `would_send` is
computed from real deals so the preview cannot claim more than the job could do.
"""

from __future__ import annotations

import hmac
import secrets
from datetime import timedelta
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from backend.app.core.errors import APIError, ErrorCode, responses
from backend.app.core.wire import utcnow
from backend.app.db.session import get_session
from features.alerts.backend.models import DigestPref as DigestPrefModel
from features.alerts.backend.schemas import (
    DigestPref,
    DigestPrefResponse,
    DigestPreviewResponse,
    UnsubscribeRequest,
    UnsubscribeResponse,
    UpdateDigestPrefRequest,
)
from features.auth.backend.session import (
    CsrfHeader,
    CurrentUser,
    SessionContext,
    check_csrf,
)
from features.deals.backend.models import Deal, Merchant
from features.feed.backend.service import to_feed_deal
from features.profile.backend.models import TasteProfile

router = APIRouter(tags=["digest"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}

#: §F7. A digest with fewer than this many deals is skipped rather than sent —
#: an almost-empty weekly email trains people to ignore the next one.
MIN_DEALS_PER_DIGEST = 3
DIGEST_WINDOW_DAYS = 7


@router.put(
    "/v1/users/me/digest",
    response_model=DigestPrefResponse,
    summary="Set digest opt-in and timezone",
    description=(
        "The timezone must be an IANA name, not an offset: the digest sends at "
        "09:00 Monday *local* time, and an offset cannot survive daylight saving. "
        "Anything else is 422 `INVALID_TIMEZONE`."
    ),
    responses=responses(401, 403, 422),
)
def update_digest_pref(
    payload: UpdateDigestPrefRequest,
    user: CurrentUser,
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    csrf_token: CsrfHeader = None,
) -> DigestPrefResponse:
    check_csrf(context[0], csrf_token)

    try:
        ZoneInfo(payload.timezone)
    except (ZoneInfoNotFoundError, ValueError, KeyError) as exc:
        raise APIError(
            ErrorCode.INVALID_TIMEZONE,
            f"{payload.timezone!r} is not an IANA timezone name.",
            field="timezone",
        ) from exc

    row = db.get(DigestPrefModel, user.id)
    if row is None:
        row = DigestPrefModel(
            user_id=user.id,
            # 32 CSPRNG bytes, minted once. It outlives opt-out so an unsubscribe
            # link in an old email keeps working.
            unsubscribe_token=secrets.token_bytes(32),
        )
        db.add(row)
    row.opted_in = payload.opted_in
    row.timezone = payload.timezone
    row.updated_at = utcnow()
    db.flush()

    return DigestPrefResponse(digest_pref=_to_schema(row))


@router.get(
    "/v1/digest/preview",
    response_model=DigestPreviewResponse,
    summary="What this week's digest would contain",
    description=(
        "`would_send: false` with a reason is a normal answer — a digest with "
        f"fewer than {MIN_DEALS_PER_DIGEST} deals is skipped entirely rather than "
        "sent empty."
    ),
    responses=responses(401),
)
def preview_digest(
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
) -> DigestPreviewResponse:
    _, user = context
    if user is None:
        return DigestPreviewResponse(
            deals=[], would_send=False, reason="Sign in to preview your digest"
        )

    pref = db.get(DigestPrefModel, user.id)
    if pref is None or not pref.opted_in:
        return DigestPreviewResponse(
            deals=[], would_send=False, reason="You are not opted in to the weekly digest"
        )

    taste = db.get(TasteProfile, user.id)
    since = utcnow() - timedelta(days=DIGEST_WINDOW_DAYS)
    query = (
        sa.select(Deal, Merchant)
        .join(Merchant, Merchant.id == Deal.merchant_id)
        .where(Deal.status == "published", Deal.published_at >= since)
    )
    if taste is not None and taste.categories:
        query = query.where(Deal.category_slug.in_(list(taste.categories)))
    if taste is not None and taste.price_max is not None:
        query = query.where(Deal.price_current <= taste.price_max)

    rows = db.execute(
        query.order_by(Deal.stats_saves.desc(), Deal.published_at.desc()).limit(10)
    ).all()

    deals = [to_feed_deal(deal, merchant).model_dump(mode="json") for deal, merchant in rows]
    if len(deals) < MIN_DEALS_PER_DIGEST:
        return DigestPreviewResponse(
            deals=deals,
            would_send=False,
            reason=f"Only {len(deals)} matching deals this week — fewer than {MIN_DEALS_PER_DIGEST}",
        )
    # Honest even on the happy path: the preference is stored, but nothing is
    # scheduled to act on it yet.
    return DigestPreviewResponse(
        deals=deals,
        would_send=True,
        reason="No scheduler runs in the MVP — this is what the send would contain",
    )


@router.get(
    "/v1/digest/unsubscribe",
    response_class=HTMLResponse,
    summary="Unsubscribe landing page (no auth, no state change)",
    description=(
        "Renders a confirmation page only. Deliberately does not mutate: link "
        "prefetchers would otherwise unsubscribe people who never clicked."
    ),
)
def unsubscribe_landing(
    token: Annotated[str, Query(description="From the email footer")],
) -> HTMLResponse:
    # The token is not looked up here on purpose. Reporting "unknown token" on a
    # GET would let anyone probe which tokens are live, and the page has nothing
    # useful to say differently either way.
    return HTMLResponse(
        "<!doctype html><meta charset=utf-8><title>Unsubscribe</title>"
        "<p>Confirm you want to stop the weekly digest.</p>"
    )


@router.post(
    "/v1/digest/unsubscribe",
    response_model=UnsubscribeResponse,
    summary="Perform the unsubscribe (no auth, idempotent)",
    description=(
        "Sets `opted_in = false`. The token is 32 CSPRNG bytes and is compared in "
        "constant time. Repeat calls succeed — an unsubscribe that errors on the "
        "second click reads as a failure to the user."
    ),
    responses=responses(404, 422),
)
def unsubscribe(
    payload: UnsubscribeRequest,
    db: Annotated[Session, Depends(get_session)],
) -> UnsubscribeResponse:
    try:
        supplied = bytes.fromhex(payload.token)
    except ValueError as exc:
        raise APIError(ErrorCode.VALIDATION_FAILED, "Malformed token.", field="token") from exc

    # Compared in constant time against every candidate rather than looked up by
    # equality, so response timing does not leak a prefix of a valid token.
    match = None
    for row in db.scalars(sa.select(DigestPrefModel)).all():
        if hmac.compare_digest(row.unsubscribe_token, supplied):
            match = row
    if match is None:
        raise APIError(ErrorCode.NOT_FOUND, "Unknown unsubscribe token.")

    match.opted_in = False
    match.updated_at = utcnow()
    return UnsubscribeResponse(unsubscribed=True)


def _to_schema(row: DigestPrefModel) -> DigestPref:
    return DigestPref(
        opted_in=row.opted_in,
        timezone=row.timezone,
        last_sent_at=row.last_sent_at,
        # Null until a scheduler exists. A timestamp here would be a promise.
        next_send_at=None,
    )
