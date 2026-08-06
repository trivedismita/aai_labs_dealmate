"""Weekly digest — API spec §6.7 and §F7.

Unsubscribe is split across two methods on purpose. `GET` renders a landing page
and changes nothing; `POST` performs the opt-out. Email clients and security
scanners prefetch links, so a mutating GET would silently unsubscribe people who
never clicked. The landing page carries a one-click button that issues the POST
(RFC 8058 style).

Neither unsubscribe route requires a session: someone who has lost access to
their account must still be able to stop the email.

Status: contract-complete, behaviour pending (Week 3).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse

from backend.app.core.errors import responses
from features.alerts.backend.schemas import (
    DigestPref,
    DigestPrefResponse,
    DigestPreviewResponse,
    UnsubscribeRequest,
    UnsubscribeResponse,
    UpdateDigestPrefRequest,
)

router = APIRouter(tags=["digest"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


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
    openapi_extra=CONTRACT_ONLY,
)
def update_digest_pref(payload: UpdateDigestPrefRequest) -> DigestPrefResponse:
    return DigestPrefResponse(
        digest_pref=DigestPref(
            opted_in=payload.opted_in,
            timezone=payload.timezone,
            last_sent_at=None,
            next_send_at=None,
        )
    )


@router.get(
    "/v1/digest/preview",
    response_model=DigestPreviewResponse,
    summary="What this week's digest would contain",
    description=(
        "`would_send: false` with a reason is a normal answer — a digest with "
        "fewer than 3 deals is skipped entirely rather than sent empty."
    ),
    responses=responses(401),
    openapi_extra=CONTRACT_ONLY,
)
def preview_digest() -> DigestPreviewResponse:
    return DigestPreviewResponse(
        deals=[], would_send=False, reason="Fewer than 3 matching deals this week"
    )


@router.get(
    "/v1/digest/unsubscribe",
    response_class=HTMLResponse,
    summary="Unsubscribe landing page (no auth, no state change)",
    description=(
        "Renders a confirmation page only. Deliberately does not mutate: link "
        "prefetchers would otherwise unsubscribe people who never clicked."
    ),
    openapi_extra=CONTRACT_ONLY,
)
def unsubscribe_landing(token: Annotated[str, Query(description="From the email footer")]) -> HTMLResponse:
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
    openapi_extra=CONTRACT_ONLY,
)
def unsubscribe(payload: UnsubscribeRequest) -> UnsubscribeResponse:
    return UnsubscribeResponse(unsubscribed=True)
