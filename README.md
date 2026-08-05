# aai_labs_dealmate — Dealmate MVP (Month 1)

**Status:** Target Aug 31, 2026 | **Oncall:** `aai_labs_dealmate` | **GSD:** `https://www.internalfb.com/intern/gsd/3196893067184614/` | **Progress Log:** `https://docs.google.com/document/d/1jd85r9C5AJ0I1taYqKVp5eg6dSM-KL5A_9XkNMspfgc/edit`

**Scope (LOCKED):** Web PWA only · Manual URL submit → Kimi K3 extraction → side-by-side correction · Public RSS (TTL respected) · Cosine-similarity ranking (no learned ranker) · vote/save/hide (behavioral events) · Weekly digest stub (opt-in, 1-click unsubscribe) · Auth `httpOnly+Secure+SameSite=Lax 7d + CSRF` (CONFIRMED 08/05, no Gmail scope) — see `Tab API Design Spec (Sainath)` + `Tab Profile / Onboarding v3 (Smita)`.

## Quick start (local dev)

```bash
# prerequisites: node 20, python 3.12, postgres 15 + pgvector, redis (optional)
cp .env.example .env

# backend
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt  # fastapi, uvicorn, psycopg2, pgvector, argon2-cffi
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# frontend (PWA)
cd frontend && npm install && npm run dev  # Next.js 14, http://localhost:3000

# or docker
docker compose up --build
```

Env: `DATABASE_URL`, `KIMI_API_KEY` (or stub via `EXTRACTION_STUB=1`), `EMBEDDING_STUB=1` (384-dim hash), `CSRF_SECRET`, `RESEND_API_KEY` (or `EMAIL_STUB=1`).

## Repo layout (proposed per API spec §4, §10 — Day 3 OpenAPI is source of truth)

```
aai_labs_dealmate/
├── backend/                 # FastAPI — owns canonical deal JSON, dedupe, flows F1-F9
│   ├── app/
│   │   ├── api/v1/         # auth, taxonomy, deals, feed, events, alerts, digest
│   │   ├── models/         # users, taste_profiles, deals, extraction_runs, correction_events, behavioral_events, alerts, digest_prefs
│   │   ├── services/       # extraction_client (Kimi), embedding_client, dedupe, ranking, ssrf Guard
│   │   └── main.py
│   ├── alembic/            # migrations — vector(N) stub until Q3 dim from Rob
│   └── requirements.txt
├── frontend/               # Next.js 14 App Router — Smita (onboarding/profile) + Katherine (feed)
│   ├── app/(auth)/signup, /onboarding, /profile, /alerts, /feed
│   └── components/
├── openapi/                # openapi.yaml — CI-checked, single source of truth (Day 3)
├── docker-compose.yml
├── .env.example
└── dealmate-profile-mock.html  # standalone mock v3 (feed preview hidden on signup) — https://pxl.cl/c4mtd
```

## Week 1 task order (Smita — Profile creation, parent T283451400)

All subtasks are under https://www.internalfb.com/tasks/T283451400, tag `oncallteam-aai-labs-dealmate`:

1. **T283471394** — Profile v2: Align spec & mock with Backend API Spec — **Day 2, blocks all**
2. **T283471441** — Onboarding wizard (3-step, threshold ≥3 cats OR 1cat+price, Option C fallback) — needs `GET /taxonomy` stub
3. **T283471464** — Auth: cookie session + CSRF + forgot 1h token (argon2id, Resend) — Q4 CONFIRMED
4. **T283471456** — Taste profile CRUD + vector recompute (Kimi 384-dim stub)
5. **T283471482** — Alerts & Digest prefs (parse/ambiguities, pause/edit/delete, IANA timezone, preview)
6. **T283471502** — Events & Feed integration (batch, hide immediate, per-deal why_for_you.display, show_expiry)

**Dependency chain:** 1 → (2,4) → 3 → 5 → 6. Enums frozen Day 2 (Sainath + Madhuri allowlist), Kimi dim Q3 stub Day 3.

## API contract (see API Spec Tab for full reference)

*   Auth: `POST /v1/users`, `POST /v1/auth/login` (cookie+CSRF), `GET /v1/taxonomy`, `GET /v1/merchants`
*   Taste: `PUT /v1/users/me/taste`, `POST /v1/users/me/taste/recompute`
*   Deals: `POST /v1/deals/validate-url`, `POST /v1/deals`, `GET /v1/deals/{id}`, `PATCH`, `POST /publish`
*   Feed: `GET /v1/feed?cursor=&limit=20` → `{personalization, needs_onboarding, deals:[{why_for_you, show_expiry, viewer_state}]}`
*   Events: `POST /v1/events` batch, Alerts: `POST /v1/alerts/parse` → `POST /v1/alerts`, Digest: `PUT /digest`, `POST /digest/unsubscribe`

## Links

*   MVP Plan: https://docs.google.com/document/d/1bLCX0feAyxXJW6ve4KM9iJyhzvUk7rJjTQrHoHOkwCg/edit
*   Profile v3: https://docs.google.com/document/d/1jd85r9C5AJ0I1taYqKVp5eg6dSM-KL5A_9XkNMspfgc/edit?tab=t.j7zu9x96cnl
*   API Spec: https://docs.google.com/document/d/1jd85r9C5AJ0I1taYqKVp5eg6dSM-KL5A_9XkNMspfgc/edit?tab=t.c2qfp7e2yfrn
*   Mocks: https://pxl.cl/c2wgj (MVP) + https://pxl.cl/c4mtd (Profile v2, feed preview hidden on signup v3)
