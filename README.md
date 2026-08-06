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

Top-level folders:

- `frontend/`: Next.js app structure and UI implementation. This scaffold does not overwrite it.
- `backend/`: FastAPI app shell and service bootstrap.
- `features/`: feature-owned backend modules, shared contracts, and reserved frontend ownership folders.
- `openapi/`: public API surface. Feature-local `shared/` docs are drafting/ownership notes; API request/response schemas should be promoted into `openapi/openapi.yaml` as endpoints are implemented.

## Quick start

```bash
cp .env.example .env

# backend
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# ingestion prototype
cd ..
python features/ingestion/backend/fetch_feed.py slickdeals_frontpage
```

The frontend setup is intentionally left to the existing Next.js UI branch so this scaffold does not conflict with Katherine's PR.

## Current MVP scope

Web PWA only. Manual URL submit, AI extraction with human correction, public RSS ingestion, personalized feed, vote/save/hide taste signals, alerts, weekly digest stub, and email/password auth with httpOnly secure session cookies plus CSRF.
