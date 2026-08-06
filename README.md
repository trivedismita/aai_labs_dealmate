# aai_labs_dealmate — Dealmate MVP

AI-native personal deal feed for the AAI Labs Dealmate MVP.

## Project structure

The repository uses feature-first ownership for backend code and shared contracts, while preserving the concrete Next.js UI layout from Katherine's frontend PR.

```text
features/
├── auth/
│   ├── frontend/   # reserved for auth-specific UI modules; concrete routes remain in frontend/app
│   ├── backend/
│   └── shared/
├── profile/
│   ├── frontend/   # reserved for profile/onboarding UI modules
│   ├── backend/
│   └── shared/
├── deals/
│   ├── frontend/   # reserved for submit/correction UI modules
│   ├── backend/
│   └── shared/
├── feed/
│   ├── frontend/   # Katherine's current implementation remains in frontend/app/feed
│   ├── backend/
│   └── shared/
├── alerts/
│   ├── frontend/   # reserved for alerts/digest UI modules
│   ├── backend/
│   └── shared/
└── ingestion/
    ├── frontend/   # no user-facing ingestion UI in MVP
    ├── backend/
    └── shared/
```

Each feature owns its own `models.py` (its tables), `schemas.py` (its wire types) and
`api/v1/*.py` (its routers).

Top-level folders:

- `frontend/`: Next.js app structure and UI implementation. This scaffold does not overwrite it.
- `backend/`: FastAPI app shell, cross-cutting platform code, and the database layer.
  - `app/core/`: §6.0 conventions — error envelope and codes, cursor pagination, wire formats, rate-limit policy.
  - `app/db/`: declarative base, the nine native Postgres enum types, shared column types, session.
  - `migrations/`: Alembic. One schema, because 25 foreign keys cross feature boundaries.
  - `scripts/`: `export_openapi.py`.
  - `tests/`: contract and schema tests.
- `features/`: feature-owned backend modules, shared contracts, and reserved frontend ownership folders.
- `openapi/`: the published API surface. **Generated** — see below.

## Quick start

```bash
cp .env.example .env

# Postgres 16 + pgvector
docker compose up -d db

# backend — run from the repo root, not from backend/, because the app imports
# both `backend.app.*` and `features.*`
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r backend/requirements.txt

alembic -c backend/alembic.ini upgrade head     # 20 tables, 9 enums, seeded taxonomy
uvicorn backend.app.main:app --reload --port 8000

# ingestion prototype
python features/ingestion/backend/fetch_feed.py slickdeals_frontpage
```

Interactive API docs at `http://localhost:8000/docs`.

The frontend setup is intentionally left to the existing Next.js UI branch so this scaffold does not conflict with Katherine's PR.

## API contract

`openapi/openapi.yaml` is the published contract, and it is **generated from the app** —
do not hand-edit it. Maintaining a spec file next to the code it describes guarantees the
two drift; generating it makes drift a CI failure instead.

```bash
python backend/scripts/export_openapi.py            # regenerate after changing a route
python backend/scripts/export_openapi.py --check    # what CI runs
```

Endpoints marked `x-dealmate-implementation: contract-only` have final request and response
shapes but return reference fixtures — the behaviour behind them lands in Weeks 2–3. Frontend
work can build against them today. `GET /v1/taxonomy` and `GET /v1/merchants` are real.

## Database

Postgres 16 + pgvector. Schema conventions: money is `numeric(12,2)` (decimal string on the
wire, never a float), timestamps are `timestamptz` stored UTC and emitted RFC3339 `Z`, closed
sets are native enums, and taxonomy lives in lookup tables so adding a value stays
non-breaking.

Migrations are hand-written and split deliberately:

| Revision | Contents |
| --- | --- |
| `0001` | 20 tables, 9 enum types, 25 foreign keys, checks and indexes |
| `0002` | The three `vector(N)` columns, isolated — changing N is a table rewrite |
| `0003` | Reference seed: taxonomy, brands, merchant allowlist, RSS feeds |

```bash
pytest backend/tests -q                             # contract + schema tests, no database needed

# schema tests against a real database
docker compose up -d db
DEALMATE_TEST_DATABASE_URL=postgresql://dealmate:dealmate@localhost:5432/dealmate \
  pytest backend/tests -q
```

The live suite asserts what the schema is supposed to guarantee — generated columns, every
CHECK, the duplicate-send and event-idempotency constraints, correction-event retention
through account deletion — and that the models and the hand-written migrations still describe
the same schema.

## Current MVP scope

Web PWA only. Manual URL submit, AI extraction with human correction, public RSS ingestion, personalized feed, vote/save/hide taste signals, alerts, weekly digest stub, and email/password auth with httpOnly secure session cookies plus CSRF.
