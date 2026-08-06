# Feature modules

Each feature is structured the same way:

- `frontend/`: reserved for feature-specific UI modules. The concrete Next.js app tree currently remains under top-level `frontend/app` to match Katherine's PR.
- `backend/`: FastAPI routers and service code owned by the feature.
- `shared/`: feature-owned contract notes and schema drafts used while frontend/backend work is being designed.

API source-of-truth rule:

- Public request/response schemas and endpoint contracts belong in `openapi/openapi.yaml` once they are implementation-ready.
- `features/<feature>/shared/` is for local ownership notes, early schema drafts, and cross-layer decisions before promotion into OpenAPI.
- Do not duplicate stable API contracts indefinitely in both places; promote to OpenAPI and link back from the feature docs.

Do not duplicate or replace active UI files from `frontend/app/**` in this scaffold.
