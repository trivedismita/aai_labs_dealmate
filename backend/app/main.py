"""Dealmate API — FastAPI application.

Routers are feature-owned (`features/<feature>/backend/api/v1/`); this module
only assembles them and installs the cross-cutting concerns from §6.0:
request tracing and the single error envelope.

`openapi/openapi.yaml` is generated from this app —
`python backend/scripts/export_openapi.py` — so the published contract cannot
drift from the implementation.
"""

from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel


from backend.app.core.config import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Quick demo fix: auto-poll SlickDeals on startup so prod /feed shows live deals within 5 min of deploy.

    Uses same poll logic as POST /internal/ingest/rss/{feed_id}/poll.
    Guarded by SLICKDEALS_ENABLED env (default on). Errors are logged, never crash startup.
    """
    try:
        settings = get_settings()
        if settings.slickdeals_enabled:
            from backend.app.db.session import get_sessionmaker
            from features.ingestion.backend.api.v1.internal import poll_rss_feed

            maker = get_sessionmaker()
            db = maker()
            try:
                # Poll once at boot — TTL in DB prevents hammering on restarts
                poll_rss_feed("slickdeals_frontpage", db=db)
            except Exception as exc:
                print(f"[startup] SlickDeals poll failed: {exc}")
            finally:
                db.close()
    except Exception as exc:
        print(f"[startup] lifespan setup failed: {exc}")

    yield


from backend.app.core.errors import REQUEST_ID_HEADER, register_exception_handlers
from features.alerts.backend.api.v1.alerts import router as alerts_router
from features.alerts.backend.api.v1.digest import router as digest_router
from features.alerts.backend.api.v1.internal import router as alerts_internal_router
from features.auth.backend.api.v1.auth import router as auth_router
from features.auth.backend.api.v1.users import router as users_router
from features.deals.backend.api.v1.deals import router as deals_router
from features.deals.backend.api.v1.internal import router as deals_internal_router
from features.deals.backend.api.v1.taxonomy import router as taxonomy_router
from features.feed.backend.api.v1.feed import router as feed_router
from features.ingestion.backend.api.v1.internal import (
    router as ingestion_internal_router,
)
from features.profile.backend.api.v1.internal import router as profile_internal_router
from features.profile.backend.api.v1.taste import router as taste_router

DESCRIPTION = """
Dealmate MVP (Month 1) — the API behind the personal deal feed.

Implements the **Backend & API Design Spec** and the **Database Schema** doc;
section references in endpoint descriptions point at those documents.

Conventions (§6.0):

- money is a decimal string, never a float
- timestamps are RFC3339 UTC with a `Z` suffix
- pagination is an opaque keyset cursor, never an offset; `limit` maxes at 50
- an empty result is `200` with an empty array — `404` means the entity does not exist
- every error shares one envelope: `{"error": {...}, "request_id": ...}`
- `X-Request-Id` is echoed on every response and appears in every log line

Endpoints marked `x-dealmate-implementation: contract-only` have final, stable
request and response shapes but return reference fixtures — the behaviour behind
them lands in Weeks 2-3.
"""

TAGS_METADATA = [
    {"name": "auth", "description": "Accounts and sessions (§6.1)"},
    {"name": "profile", "description": "Taste profile (§6.1)"},
    {
        "name": "taxonomy",
        "description": "Shared vocabulary and merchant allowlist (§6.2)",
    },
    {"name": "deals", "description": "Submit, correct, publish (§6.3)"},
    {
        "name": "feed",
        "description": "Personalized feed and behavioural events (§6.4, §6.5)",
    },
    {"name": "alerts", "description": "Natural-language alerts (§6.6)"},
    {
        "name": "digest",
        "description": "Weekly digest preferences and unsubscribe (§6.7)",
    },
    {"name": "internal", "description": "Jobs and research export — not public (§6.8)"},
    {"name": "system", "description": "Health and liveness"},
]

app = FastAPI(
    title="Dealmate API",
    version="1.0.0-mvp",
    description=DESCRIPTION,
    openapi_tags=TAGS_METADATA,
    lifespan=lifespan,
)

register_exception_handlers(app)

# 1P hardening: CORS explicit origins, not "*". K3 version left broad "*" which violates spec §6.0 and allows credential leak.
# Merge of two hardening branches: main at f4c8165 had frontend_origin, our docs branch at a81e23e had ALLOWED_ORIGINS env.
# Union: allow both frontend_origin (from settings) and extra origins from ALLOWED_ORIGINS env var, no wildcard.
settings = get_settings()
_env_origins = [
    o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()
]
# Combine frontend_origin + env list, dedup, no "*"
_all_allowed = []
for origin in [settings.frontend_origin] + _env_origins:
    if origin not in _all_allowed and origin != "*":
        _all_allowed.append(origin)
if not _all_allowed:
    _all_allowed = [settings.frontend_origin]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_all_allowed,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Idempotency-Key",
        "X-CSRF-Token",
        "x-csrf-token",
        REQUEST_ID_HEADER,
        "X-Request-Id",
        "Authorization",
    ],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    """§6.0: `X-Request-Id` echoed on every response and present in every log line.

    An inbound value is honoured so one id traces a request across the frontend
    and the backend.
    """
    request_id = request.headers.get(REQUEST_ID_HEADER) or f"req_{uuid.uuid4().hex}"
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers[REQUEST_ID_HEADER] = request_id
    return response


for router in (
    users_router,
    auth_router,
    taste_router,
    taxonomy_router,
    deals_router,
    feed_router,
    alerts_router,
    digest_router,
    # Internal surface — jobs and the research export.
    deals_internal_router,
    profile_internal_router,
    alerts_internal_router,
    ingestion_internal_router,
):
    app.include_router(router)


class HealthResponse(BaseModel):
    status: str


class InternalHealthResponse(BaseModel):
    db: str
    extraction_client: str
    embedding_client: str


@app.get("/health", tags=["system"], response_model=HealthResponse, summary="Liveness")
def health_check() -> HealthResponse:
    return HealthResponse(status="ok")


@app.get(
    "/internal/health",
    tags=["internal"],
    response_model=InternalHealthResponse,
    summary="Dependency health (§6.8)",
)
def internal_health() -> InternalHealthResponse:
    """Reports what each dependency actually is, not what it should be.

    A health endpoint that answers `db: "unknown"` because nobody wired the
    check is worse than no health endpoint — it looks answered.
    """
    from sqlalchemy import text

    from backend.app.db.session import get_engine

    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception:
        db_status = "unreachable"

    current = get_settings()
    return InternalHealthResponse(
        db=db_status,
        extraction_client="stub" if current.extraction_stub else "kimi",
        embedding_client="stub" if current.embedding_stub else "kimi",
    )
