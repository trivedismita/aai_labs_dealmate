# aai_labs_dealmate — Dealmate MVP

AI-native personal deal feed for the AAI Labs Dealmate MVP.

## Project structure

Functionality is organized by feature first. Each feature owns its UI, API surface, and shared contract/types in one place:

```text
features/
├── auth/
│   ├── frontend/
│   ├── backend/
│   └── shared/
├── profile/
│   ├── frontend/
│   ├── backend/
│   └── shared/
├── deals/
│   ├── frontend/
│   ├── backend/
│   └── shared/
├── feed/
│   ├── frontend/
│   ├── backend/
│   └── shared/
├── alerts/
│   ├── frontend/
│   ├── backend/
│   └── shared/
└── ingestion/
    ├── frontend/
    ├── backend/
    └── shared/
```

Top-level folders are intentionally thin:

- `frontend/`: Next.js app shell and route wrappers.
- `backend/`: FastAPI app shell and service bootstrap.
- `features/`: source of truth for feature-owned frontend, backend, and shared contracts.
- `openapi/`: API contract generated/maintained from shared feature contracts.

## Quick start

```bash
cp .env.example .env

# backend
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# frontend
cd ../frontend
npm install
npm run dev

# or run both shells with docker
cd ..
docker compose up --build
```

## Current MVP scope

Web PWA only. Manual URL submit, AI extraction with human correction, public RSS ingestion, personalized feed, vote/save/hide taste signals, alerts, weekly digest stub, and email/password auth with httpOnly secure session cookies plus CSRF.
