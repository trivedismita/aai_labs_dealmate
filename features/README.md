# Feature modules

Each feature is structured the same way:

- `frontend/`: reserved for feature-specific UI modules. The concrete Next.js app tree currently remains under top-level `frontend/app` to match Katherine's PR.
- `backend/`: FastAPI routers and service code owned by the feature.
- `shared/`: feature-owned contract notes and schema drafts used while frontend/backend work is being designed.

Within `backend/`:

- `models.py`: the tables this feature owns. All register against the one
  `Base.metadata` in `backend/app/db/base.py` — 25 foreign keys cross feature
  boundaries, so there is one schema and one migration history.
- `schemas.py`: Pydantic request and response types.
- `api/v1/*.py`: routers, assembled by `backend/app/main.py`.

API source-of-truth rule:

- `openapi/openapi.yaml` is the published contract, and it is **generated** from the
  FastAPI app (`python backend/scripts/export_openapi.py`). Do not hand-edit it; change
  the router or the Pydantic model and regenerate. CI fails if the two disagree.
- `features/<feature>/shared/` is for ownership notes and cross-layer decisions —
  the *why*, and pointers to where the contract actually lives. Not a second copy
  of the schema.

Cross-feature imports are expected in one direction: canonical deal JSON v1 lives in
`features/deals/backend/schemas.py` and other features import from it. Redefining the
deal shape per feature is exactly what API spec §3 exists to prevent.

Do not duplicate or replace active UI files from `frontend/app/**` in this scaffold.
