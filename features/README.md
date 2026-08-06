# Feature modules

Each feature is structured the same way:

- `frontend/`: React/Next components owned by the feature.
- `backend/`: FastAPI routers and service code owned by the feature.
- `shared/`: request/response contracts, schemas, and notes used across layers.

Route wrappers and app bootstraps stay thin. Business functionality belongs here.
