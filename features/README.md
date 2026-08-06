# Feature modules

Each feature is structured the same way:

- `frontend/`: reserved for feature-specific UI modules. The concrete Next.js app tree currently remains under top-level `frontend/app` to match Katherine's PR.
- `backend/`: FastAPI routers and service code owned by the feature.
- `shared/`: request/response contracts, schemas, and notes used across layers.

Do not duplicate or replace active UI files from `frontend/app/**` in this scaffold.
