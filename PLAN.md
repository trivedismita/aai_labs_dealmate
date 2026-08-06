# Dealmate MVP Implementation Plan

## Structure decision

The repository is organized by feature ownership without replacing the active frontend implementation branch.

```text
features/<feature-name>/
├── frontend/  # reserved for feature-owned UI modules; top-level frontend/app remains the Next.js route tree
├── backend/   # FastAPI routers/services for the feature
└── shared/    # contracts, schemas, and cross-layer notes
```

Runtime shells:

- `frontend/app/**` remains the concrete Next.js route structure from Katherine's feed UI work.
- `backend/app/main.py` includes feature backend routers.
- `openapi/openapi.yaml` lists the cross-feature API surface.

## Feature order

1. `auth` — signup, login, cookie session, CSRF.
2. `profile` — onboarding, taste profile CRUD, taste vector recompute.
3. `deals` — URL validation, deal creation, correction, publish.
4. `feed` — personalized/fallback feed, viewer state, ranking signals.
5. `alerts` — natural-language alerts and digest preferences.
6. `ingestion` — public RSS source configs and raw item envelope.

## Coordination with feed UI PR

This scaffold intentionally does not add or modify `frontend/app/**`, `frontend/package.json`, or other Next.js shell files. Katherine's PR owns the current UI structure, including `frontend/app/feed/_components` and `frontend/app/feed/_lib`.

## Milestones

- Week 1: Freeze contracts and scaffold feature modules.
- Week 2: URL submit through published deal.
- Week 3: Feed, events, alerts, and digest integration.
- Week 4: 200-deal seed, correction export, and demo hardening.
