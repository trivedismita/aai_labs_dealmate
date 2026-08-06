"""Research data return — API spec §6.8 and §F9.

`GET /internal/export/corrections` is the artifact that becomes
DealExtractionBench. It is the reason `extraction_runs.raw_output` and the
evidence spans are stored rather than discarded.

Each JSONL line is self-contained — value before, value after, the model's
confidence in the value it got wrong, the model and version that produced it,
and a reference to the page text — so benchmark construction needs no joins back
into a live database.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import PlainTextResponse

from backend.app.core.wire import Timestamp
from features.deals.backend.schemas import CorrectionExportRow

router = APIRouter(prefix="/internal", tags=["internal"])

CONTRACT_ONLY = {"x-dealmate-implementation": "contract-only"}


@router.get(
    "/export/corrections",
    response_class=PlainTextResponse,
    summary="Correction event export (research artifact)",
    description=(
        "One JSONL line per human correction, each paired with the model's original "
        "output and confidence. `?since=` cursors on `correction_events.created_at`.\n\n"
        "`correction_events` is append-only and never deleted; account deletion "
        "anonymises `user_id` rather than removing the row, so the benchmark data "
        "survives a user exercising deletion rights."
    ),
    responses={
        200: {
            "content": {"application/x-ndjson": {}},
            "description": "JSONL, one correction per line",
        }
    },
    openapi_extra={
        **CONTRACT_ONLY,
        "x-dealmate-row-schema": CorrectionExportRow.model_json_schema(),
    },
)
def export_corrections(
    since: Annotated[
        Timestamp | None, Query(description="Only corrections created at or after this time")
    ] = None,
    export_format: Annotated[Literal["jsonl"], Query(alias="format")] = "jsonl",
) -> PlainTextResponse:
    return PlainTextResponse(content="", media_type="application/x-ndjson")
