"""Deals — API spec §6.3.

The submit → extract → correct → publish state machine. Every transition is an
explicit endpoint; the only implicit ones are `published → expired` (expiry job)
and `extracting → failed` (timeout).

Status: contract-complete, behaviour pending. Request and response shapes,
status codes and error codes are final and safe to build against. Handlers
return the §3.3 reference fixture rather than reading the database — the
orchestration behind them is Week 2 (§12). Every such handler is marked
`x-dealmate-implementation: contract-only` in the generated OpenAPI.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Query, status

from backend.app.core.errors import responses
from backend.app.core.pagination import DEFAULT_LIMIT, Cursor, Limit
from features.deals.backend.fixtures import example_deal
from features.deals.backend.schemas import (
    DealDetailResponse,
    DealListResponse,
    PatchDealRequest,
    PatchDealResponse,
    PublishDealRequest,
    PublishDealResponse,
    RejectDealRequest,
    SubmitDealAccepted,
    SubmitDealRequest,
    ValidateUrlRequest,
    ValidateUrlResponse,
)
from features.deals.backend.taxonomy import CRITICAL_FIELDS, EDITABLE_FIELDS

router = APIRouter(prefix="/v1/deals", tags=["deals"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


@router.post(
    "/validate-url",
    response_model=ValidateUrlResponse,
    summary="Check a URL against the merchant allowlist",
    description=(
        "Pure allowlist regex — **no network fetch**, so this is safe to call on "
        "every (debounced) keystroke. A `valid: true` result is not a promise that "
        "the page exists; it only means the URL is one we are willing to fetch."
    ),
    openapi_extra=CONTRACT_ONLY,
)
def validate_url(payload: ValidateUrlRequest) -> ValidateUrlResponse:
    return ValidateUrlResponse(
        valid=True,
        merchant_id="amazon",
        canonical_url="https://amazon.com/dp/B0CXYZ1234",
        reason=None,
    )


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=SubmitDealAccepted,
    summary="Submit a URL for extraction",
    description=(
        "Accepts and returns immediately; extraction is async. Poll `poll_url` "
        "every `poll_after_ms` until the status leaves `extracting`.\n\n"
        "`Idempotency-Key` is required: a retried submit must not create a second "
        "deal. Reusing a key with a different body is a client bug and returns 422.\n\n"
        "Rate limit: 20 / hour / user."
    ),
    responses=responses(401, 403, 409, 422, 429),
    openapi_extra=CONTRACT_ONLY,
)
def submit_deal(
    payload: SubmitDealRequest,
    idempotency_key: Annotated[
        str,
        Header(
            alias="Idempotency-Key",
            description="Client-generated UUID. Required — a retry must not double-create.",
        ),
    ],
) -> SubmitDealAccepted:
    deal_id = uuid.uuid4()
    return SubmitDealAccepted(deal_id=deal_id, poll_url=f"/v1/deals/{deal_id}", poll_after_ms=1500)


@router.get(
    "",
    response_model=DealListResponse,
    summary="The caller's own submissions",
    responses=responses(401),
    openapi_extra=CONTRACT_ONLY,
)
def list_my_deals(
    status_filter: Annotated[
        str | None, Query(alias="status", description="Filter by deal status")
    ] = None,
    cursor: Cursor = None,
    limit: Limit = DEFAULT_LIMIT,
) -> DealListResponse:
    return DealListResponse(deals=[example_deal()], next_cursor=None)


@router.get(
    "/saved",
    response_model=DealListResponse,
    summary="Deals the caller saved",
    responses=responses(401),
    openapi_extra=CONTRACT_ONLY,
)
def list_saved_deals(cursor: Cursor = None, limit: Limit = DEFAULT_LIMIT) -> DealListResponse:
    return DealListResponse(deals=[example_deal()], next_cursor=None)


@router.get(
    "/{deal_id}",
    response_model=DealDetailResponse,
    summary="Full canonical deal, with confidence and evidence",
    description=(
        "Returns per-field confidence and the evidence spans behind them, plus "
        "`editable_fields` and `critical_fields` so the correction UI does not "
        "hardcode either list."
    ),
    responses=responses(401, 404),
    openapi_extra=CONTRACT_ONLY,
)
def get_deal(deal_id: uuid.UUID) -> DealDetailResponse:
    return DealDetailResponse(
        deal=example_deal(),
        editable_fields=list(EDITABLE_FIELDS),
        critical_fields=list(CRITICAL_FIELDS),
    )


@router.patch(
    "/{deal_id}",
    response_model=PatchDealResponse,
    summary="Correct extracted fields",
    description=(
        "Allowed only from `needs_review` or `failed`. Every changed field writes a "
        "`correction_event` — that log is the research output, so corrections are "
        "never silently discarded.\n\n"
        "Recomputes the fingerprint and re-runs dedupe. Send "
        "`If-Unmodified-Since: <deal.updated_at>`; a concurrent edit returns 409 "
        "`STALE_WRITE` rather than silently winning."
    ),
    responses=responses(401, 403, 404, 409, 422),
    openapi_extra=CONTRACT_ONLY,
)
def patch_deal(
    deal_id: uuid.UUID,
    payload: PatchDealRequest,
    if_unmodified_since: Annotated[
        str | None,
        Header(
            alias="If-Unmodified-Since",
            description="The `updated_at` you last read. Guards against lost updates.",
        ),
    ] = None,
) -> PatchDealResponse:
    changed = len(payload.model_dump(exclude_unset=True))
    return PatchDealResponse(deal=example_deal(), corrections_logged=changed)


@router.post(
    "/{deal_id}/publish",
    response_model=PublishDealResponse,
    summary="Publish after confirming the critical fields",
    description=(
        "Merchant, price and currency must be echoed back and must match what is "
        "stored. A mismatch is 422 `CRITICAL_NOT_CONFIRMED` listing which of the "
        "three disagreed — a user cannot publish a price they did not actually see."
    ),
    responses=responses(401, 403, 404, 409, 422),
    openapi_extra=CONTRACT_ONLY,
)
def publish_deal(deal_id: uuid.UUID, payload: PublishDealRequest) -> PublishDealResponse:
    return PublishDealResponse(deal=example_deal())


@router.post(
    "/{deal_id}/retry",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=SubmitDealAccepted,
    summary="Re-run extraction",
    description="Maximum 3 retries per deal; the 4th returns 429 `RETRY_LIMIT_EXCEEDED`.",
    responses=responses(401, 403, 404, 409, 429),
    openapi_extra=CONTRACT_ONLY,
)
def retry_deal(deal_id: uuid.UUID) -> SubmitDealAccepted:
    return SubmitDealAccepted(deal_id=deal_id, poll_url=f"/v1/deals/{deal_id}", poll_after_ms=1500)


@router.post(
    "/{deal_id}/reject",
    response_model=PublishDealResponse,
    summary="Reject a deal (terminal)",
    responses=responses(401, 403, 404, 409),
    openapi_extra=CONTRACT_ONLY,
)
def reject_deal(deal_id: uuid.UUID, payload: RejectDealRequest) -> PublishDealResponse:
    return PublishDealResponse(deal=example_deal())
