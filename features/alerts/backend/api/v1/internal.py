"""Internal digest job — API spec §6.8 and §F7."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(prefix="/internal", tags=["internal"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


class DigestRunRequest(BaseModel):
    dry_run: bool = Field(default=True, description="Build payloads without sending")


class DigestRunResult(BaseModel):
    considered: int
    sent: int
    skipped_already_sent: int = Field(
        default=0, description="Blocked by UNIQUE (user_id, week_key) — the duplicate-send guard"
    )
    skipped_too_few_deals: int = 0


@router.post(
    "/digest/run",
    response_model=DigestRunResult,
    summary="Force the weekly digest job",
    description=(
        "Duplicate-send protection is the `UNIQUE (user_id, week_key)` constraint, "
        "so running this twice produces exactly one send row per user per week by "
        "construction. Safe to re-run during a demo."
    ),
    openapi_extra=CONTRACT_ONLY,
)
def run_digest(payload: DigestRunRequest | None = None) -> DigestRunResult:
    return DigestRunResult(considered=0, sent=0)
