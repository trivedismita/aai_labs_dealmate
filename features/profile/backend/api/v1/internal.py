"""Internal taste jobs — API spec §6.8."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.db.session import get_session
from features.profile.backend.recompute import recompute_taste_vectors

router = APIRouter(prefix="/internal", tags=["internal"])


class RecomputeRequest(BaseModel):
    user_id: uuid.UUID | None = Field(
        default=None, description="Omit to recompute every user with new events"
    )
    force: bool = Field(
        default=False,
        description=(
            "Recompute every profile, not just those with new events. For an "
            "embedder or VECTOR_DIM change, where every stored vector is stale."
        ),
    )


class RecomputeResult(BaseModel):
    users_processed: int
    vectors_updated: int


@router.post(
    "/taste/recompute",
    response_model=RecomputeResult,
    summary="Force the behavioural nudge job",
    description=(
        "Runs the §F5 nudge immediately instead of waiting for the scheduled "
        "run. Exists because the loop is otherwise only observable on the "
        "schedule's cadence, which is too slow to demo against or debug.\n\n"
        "`users_processed` counts profiles examined; `vectors_updated` counts "
        "those whose taste vector actually moved. The two differ when a user "
        "engaged only with deals that carry no embedding, which is worth seeing "
        "rather than hiding behind a single number."
    ),
)
def recompute_taste(
    db: Annotated[Session, Depends(get_session)],
    payload: RecomputeRequest | None = None,
) -> RecomputeResult:
    request = payload or RecomputeRequest()
    examined, moved = recompute_taste_vectors(
        db, user_id=request.user_id, force=request.force
    )
    return RecomputeResult(users_processed=examined, vectors_updated=moved)
