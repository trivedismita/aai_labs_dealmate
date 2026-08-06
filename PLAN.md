# Dealmate MVP Implementation Plan

## Structure decision

The repository is organized by feature first:

```text
features/<feature-name>/
├── frontend/  # user-facing UI for the feature
├── backend/   # FastAPI routers/services for the feature
└── shared/    # contracts, schemas, and cross-layer notes
```

Thin top-level shells wire the feature modules into the runtime:

- `frontend/app/**/page.tsx` maps routes to feature frontend modules.
- `backend/app/main.py` includes feature backend routers.
- `openapi/openapi.yaml` lists the cross-feature API surface.

## Feature order

1. `auth` — signup, login, cookie session, CSRF.
2. `profile` — onboarding, taste profile CRUD, taste vector recompute.
3. `deals` — URL validation, deal creation, correction, publish.
4. `feed` — personalized/fallback feed, viewer state, ranking signals.
5. `alerts` — natural-language alerts and digest preferences.
6. `ingestion` — public RSS source configs and raw item envelope.

## Milestones

- Week 1: Freeze contracts and scaffold feature modules.
- Week 2: URL submit through published deal.
- Week 3: Feed, events, alerts, and digest integration.
- Week 4: 200-deal seed, correction export, and demo hardening.
