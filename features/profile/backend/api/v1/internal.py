"""Internal taste jobs — API spec §6.8."""

from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(prefix="/internal", tags=["internal"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


class RecomputeRequest(BaseModel):
    user_id: uuid.UUID | None = Field(
        default=None, description="Omit to recompute every user with new events"
    )


class RecomputeResult(BaseModel):
    users_processed: int
    vectors_updated: int


@router.post(
    "/taste/recompute",
    response_model=RecomputeResult,
    summary="Force the behavioural nudge job",
    description=(
        "Runs the §F5 nudge immediately instead of waiting for 02:00 UTC. Exists "
        "because a four-week project only gets about three nightly cycles before "
        "demo — without it the behavioural loop is undemonstrable."
    ),
    openapi_extra=CONTRACT_ONLY,
)
def recompute_taste_vectors(payload: RecomputeRequest | None = None) -> RecomputeResult:
    return RecomputeResult(users_processed=0, vectors_updated=0)
