"""Taste profile — API spec §6.1.

Onboarding is skippable (P0-2, resolved to Option C): a user with no taste
profile still gets a non-empty feed via the `fallback_popular` path. A null
taste vector is therefore a normal state here, not an error.

Status: contract-complete, behaviour pending (Week 2).
"""

from __future__ import annotations

from fastapi import APIRouter

from backend.app.core.errors import responses
from features.profile.backend.schemas import (
    RecomputeResponse,
    TasteProfileOut,
    TasteProfileResponse,
    UpdateTasteProfileRequest,
    UpdateTasteProfileResponse,
)

router = APIRouter(prefix="/v1/users/me/taste", tags=["profile"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


@router.get(
    "",
    response_model=TasteProfileResponse,
    summary="Read the taste profile",
    description="Empty arrays mean onboarding was skipped, not that the read failed.",
    responses=responses(401),
    openapi_extra=CONTRACT_ONLY,
)
def get_taste() -> TasteProfileResponse:
    return TasteProfileResponse(taste_profile=TasteProfileOut())


@router.put(
    "",
    response_model=UpdateTasteProfileResponse,
    summary="Replace the taste profile and re-embed",
    description=(
        "Full replace, not a merge — the onboarding UI always sends the complete "
        "set, and a merge would make deselecting a chip impossible.\n\n"
        "Unknown slugs and `max < min` are 422. Writing the profile recomputes the "
        "explicit vector, which is also the drift anchor for behavioural nudges (§F5)."
    ),
    responses=responses(401, 403, 422),
    openapi_extra=CONTRACT_ONLY,
)
def put_taste(payload: UpdateTasteProfileRequest) -> UpdateTasteProfileResponse:
    return UpdateTasteProfileResponse(
        taste_profile=TasteProfileOut(
            categories=payload.categories,
            attributes=payload.attributes,
            brands=payload.brands,
            merchants=payload.merchants,
            price_range=payload.price_range,
            budget_preference=payload.budget_preference,
        ),
        vector_updated=True,
    )


@router.post(
    "/recompute",
    response_model=RecomputeResponse,
    summary="Force a taste-vector recompute",
    description=(
        "The nudge job runs nightly, which gives roughly three cycles before demo. "
        "This endpoint makes the behavioural loop demonstrable without waiting for "
        "02:00 UTC."
    ),
    responses=responses(401, 403),
    openapi_extra=CONTRACT_ONLY,
)
def recompute_taste() -> RecomputeResponse:
    return RecomputeResponse(vector_updated=True)
