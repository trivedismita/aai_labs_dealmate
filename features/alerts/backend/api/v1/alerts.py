"""Alerts — API spec §6.6 and §F6.

Two-step create by design. `POST /v1/alerts/parse` interprets the natural
language and creates nothing; the user edits the parsed chips; `POST /v1/alerts`
then creates and re-validates server-side. A single endpoint that both parsed
and created would give the user no chance to correct a misparse.

Status: contract-complete, behaviour pending (Week 3).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Response, status

from backend.app.core.errors import responses
from backend.app.core.pagination import DEFAULT_LIMIT, Cursor, Limit
from features.alerts.backend.schemas import (
    MAX_ACTIVE_ALERTS_PER_USER,
    Alert,
    AlertListResponse,
    AlertResponse,
    Ambiguity,
    CreateAlertRequest,
    ParseAlertRequest,
    ParseAlertResponse,
    ParsedAlert,
    PatchAlertRequest,
)
from features.feed.backend.schemas import FeedResponse

router = APIRouter(prefix="/v1/alerts", tags=["alerts"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


def _example_alert(raw_nl_input: str, parsed: ParsedAlert) -> Alert:
    now = datetime(2026, 8, 4, 14, 30, 0, tzinfo=timezone.utc)
    return Alert(
        id=uuid.UUID("1c9d5f70-6a2e-4f81-b3d6-0e7a9c4b2f11"),
        raw_nl_input=raw_nl_input,
        parsed=parsed,
        ambiguities=[],
        status="active",
        scope="new_deals_only",
        match_count=0,
        created_at=now,
        updated_at=now,
    )


@router.post(
    "/parse",
    response_model=ParseAlertResponse,
    summary="Interpret a natural-language alert (creates nothing)",
    description=(
        "Every parsed value is validated against the taxonomy. Unrecognised tokens "
        "go to `ambiguities` — the model never invents an enum value, because an "
        "invented slug would silently match nothing forever.\n\n"
        "Rate limit: 30 / hour / user (LLM cost)."
    ),
    responses=responses(401, 403, 422, 429),
    openapi_extra=CONTRACT_ONLY,
)
def parse_alert(payload: ParseAlertRequest) -> ParseAlertResponse:
    return ParseAlertResponse(
        parsed=ParsedAlert(
            category="electronics.tv", attributes=["oled"], max_price=None, currency="USD"
        ),
        confidence={"category": 0.95, "attributes": 0.88, "max_price": 0.0},
        ambiguities=[
            Ambiguity(
                token="cheap", reason="No price given", suggestions=["Set a maximum price"]
            ),
            Ambiguity(
                token="big",
                reason="Ambiguous size",
                suggestions=["55-inch", "65-inch", "75-inch"],
            ),
        ],
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=AlertResponse,
    summary="Create an alert",
    description=(
        "The server re-validates `parsed` rather than trusting the client — the "
        f"chips are editable, so the payload is user input. Max "
        f"{MAX_ACTIVE_ALERTS_PER_USER} active alerts per user."
    ),
    responses=responses(401, 403, 422),
    openapi_extra=CONTRACT_ONLY,
)
def create_alert(payload: CreateAlertRequest) -> AlertResponse:
    return AlertResponse(alert=_example_alert(payload.raw_nl_input, payload.parsed))


@router.get(
    "",
    response_model=AlertListResponse,
    summary="List the caller's alerts",
    description=(
        "Every alert carries `scope: new_deals_only` so the UI can say plainly "
        "that it matches deals posted from now on."
    ),
    responses=responses(401),
    openapi_extra=CONTRACT_ONLY,
)
def list_alerts() -> AlertListResponse:
    return AlertListResponse(
        alerts=[
            _example_alert(
                "65-inch OLED under $800",
                ParsedAlert(
                    category="electronics.tv",
                    attributes=["oled", "65-inch"],
                    max_price="800.00",
                    currency="USD",
                ),
            )
        ]
    )


@router.patch(
    "/{alert_id}",
    response_model=AlertResponse,
    summary="Edit or pause an alert",
    responses=responses(401, 403, 404, 422),
    openapi_extra=CONTRACT_ONLY,
)
def patch_alert(alert_id: uuid.UUID, payload: PatchAlertRequest) -> AlertResponse:
    alert = _example_alert("65-inch OLED under $800", payload.parsed or ParsedAlert())
    if payload.status is not None:
        alert.status = payload.status
    alert.id = alert_id
    return AlertResponse(alert=alert)


@router.delete(
    "/{alert_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an alert",
    responses=responses(401, 403, 404),
    openapi_extra=CONTRACT_ONLY,
)
def delete_alert(alert_id: uuid.UUID) -> Response:
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{alert_id}/matches",
    response_model=FeedResponse,
    summary="Deals that matched, newest first",
    description=(
        "Returns feed-shaped cards so the alert detail view reuses the deal card "
        "component unchanged. `personalization` reflects how the cards were "
        "ranked, not why they matched."
    ),
    responses=responses(401, 403, 404),
    openapi_extra=CONTRACT_ONLY,
)
def list_alert_matches(
    alert_id: uuid.UUID, cursor: Cursor = None, limit: Limit = DEFAULT_LIMIT
) -> FeedResponse:
    return FeedResponse(
        personalization="taste_vector", needs_onboarding=False, deals=[], next_cursor=None
    )
