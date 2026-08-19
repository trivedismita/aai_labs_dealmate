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

One command brings up the database, applies migrations, seeds demo data, and runs
both servers. It is safe to re-run — every step is idempotent.

```bash
./scripts/dev.sh
```

| | |
| --- | --- |
| UI | <http://localhost:3000> |
| API | <http://localhost:8000> |
| API docs | <http://localhost:8000/docs> |
| Demo login | `demo@example.com` / `dealmate-demo` |

Ctrl-C stops both servers; logs stream to `.dev-logs/`. Other subcommands:

```bash
./scripts/dev.sh setup      # install and migrate, start nothing
./scripts/dev.sh backend    # just the API, in the foreground
./scripts/dev.sh frontend   # just the UI, in the foreground
./scripts/dev.sh seed       # re-seed demo deals and the demo account
./scripts/dev.sh reset      # drop the database volume and rebuild from zero
```

Requires Docker, Python 3.12+ and Node 20+. Prefer to drive it by hand:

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
python backend/scripts/seed_dev_data.py         # demo account + 24 published deals
uvicorn backend.app.main:app --reload --port 8000

# frontend, in a second shell
echo 'NEXT_PUBLIC_API_BASE=http://localhost:8000' > frontend/.env.local
cd frontend && npm install && npm run dev

# ingestion prototype
python features/ingestion/backend/fetch_feed.py slickdeals_frontpage
```

### Demo data

Migration `0003` seeds reference data only — taxonomy, brands, the merchant
allowlist — because reference data is part of the schema and sample content is
not. `backend/scripts/seed_dev_data.py` adds the rest: 24 published deals across
nine categories, a demo account whose taste profile is already filled in, and
two alerts with real matches, so every path is visible without first clicking
through onboarding.

The seeded alerts are backdated ahead of the seeded deals and then run through
the same matcher the publish path uses — the matches are real rows, not
fixtures. Alerts are `new_deals_only` (§6.6), so one you create now correctly
matches nothing until the next publish.

Sign up with a new account instead and you get the cold-start path, which is a
ladder rather than a single state:

| What the user has done | `personalization` | `profile_type` |
| --- | --- | --- |
| Nothing yet | `fallback_popular` | `none` |
| Saved a deal someone else also saved | `similar_users` | `none` |
| Enough engagement for the nightly job | `taste_vector` | `implicit` |
| Answered onboarding | `taste_vector` | `explicit` |

`needs_onboarding` stays true until the profile is `explicit`, because a derived
profile is a guess the user can beat in thirty seconds. `why_for_you` is no
longer null on every pre-onboarding card either — a favourite, an alert match,
or a neighbour's pick can each explain itself without a taste profile.

Advancing past the first rung needs the nightly job. Locally that is
`python backend/scripts/recompute_taste.py`; in AWS it is
`infra/aws/04-schedule-taste-nudge.sh`.

Note that `AUTH_COOKIE_SECURE=0` in `.env.example`. The session cookie is
`Secure` by default and browsers drop those over plain http, so local dev turns
it off — nothing else should.

`INTERNAL_API_TOKEN` is not in `.env.example` and is deliberately unset by
default: the §6.8 `/internal/*` job endpoints fail closed, so leaving it blank
disables that surface rather than exposing it. Set it — and send it as
`X-Internal-Token` — only if you need to call those endpoints locally.

### What is wired

All 31 public operations in §6.1–6.7 are implemented against the database, and
29 of them are reachable from the UI. The two that are not are
`GET`/`POST /v1/digest/unsubscribe`, which are email-footer link targets — the
in-app toggle opts out through `PUT /v1/users/me/digest` instead.

Three §6.8 internal operations are still fixtures, and the `x-dealmate-implementation`
marker in `openapi/openapi.yaml` is the authoritative list (a test pins it):

| Operation | Why |
| --- | --- |
| `POST /internal/digest/run` | No scheduler exists. `GET /v1/digest/preview` reports honestly on what a send *would* contain. |
| `POST /internal/taste/recompute` | The nightly nudge job. The per-user `POST /v1/users/me/taste/recompute` is real and does the same work on demand. |
| `GET /internal/export/corrections` | The research export. `correction_events` is being written for real; only the export shape is unbuilt. |

Two behaviours worth knowing about because they look like bugs and are not:

- **Extraction is a stub.** `EXTRACTION_STUB=1` means no model is called, so
  every submitted URL extracts to the same reference TV with confidence scores
  derived from the deal id. The submit → correct → publish flow around it is
  real, and corrections are written to `correction_events` as labelled pairs.
- **`If-Unmodified-Since` is second-resolution.** Two writes to the same deal
  inside one second both succeed. Human review is seconds apart and is caught;
  closing the sub-second window needs a real ETag, which is a contract change.

## API contract

`openapi/openapi.yaml` is the published contract, and it is **generated from the app** —
do not hand-edit it. Maintaining a spec file next to the code it describes guarantees the
two drift; generating it makes drift a CI failure instead.

```bash
python backend/scripts/export_openapi.py            # regenerate after changing a route
python backend/scripts/export_openapi.py --check    # what CI runs
```

Endpoints marked `x-dealmate-implementation: contract-only` have final request and response
shapes but return reference fixtures. The marker is the authoritative list of what is still a
fixture and `test_only_the_unbuilt_jobs_remain_contract_only` pins it, so grep the spec rather
than guessing from behaviour — and a handler cannot quietly stay a fixture after its feature
ships. Three §6.8 jobs remain; see [What is wired](#what-is-wired).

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
