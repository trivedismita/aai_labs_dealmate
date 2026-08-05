# Dealmate MVP Implementation Plan — Execution Order

**Parent Task:** T283451400 — Profile creation — taste profile + onboarding (https://www.internalfb.com/tasks/T283451400)
**GSD:** Dealmate — MVP (3196893067184614) — Target Aug 31, 2026, Code complete Aug 24
**Docs:** MVP Plan https://docs.google.com/document/d/1bLCX0feAyxXJW6ve4KM9iJyhzvUk7rJjTQrHoHOkwCg/edit | Progress Log https://docs.google.com/document/d/1jd85r9C5AJ0I1taYqKVp5eg6dSM-KL5A_9XkNMspfgc/edit (Tabs: API Spec `t.c2qfp7e2yfrn`, Profile v3 `t.j7zu9x96cnl`) | Mocks pxl.cl/c2wgj + pxl.cl/c4mtd (v3 feed preview hidden on signup)

**Auth CONFIRMED 2026-08-05:** httpOnly + Secure + SameSite=Lax 7-day session cookie + CSRF token on every mutating request (Bearer removed) — API Spec §F8, §11 Q4.

---

## Order of Execution (Week 1 → Week 4)

### Week 1 — Aug 4-9 — Freeze contracts + scaffold

| # | Task | Owner | Brief Details | Blocks |
|---|------|-------|---------------|--------|
| 1 | **T283623506** Backend: Taxonomy & Merchants API (Day 2) | aittlasainath | Canonical deal JSON v1 §3.4 seed (8 top-level, ~30 leaves `electronics.tv … travel.luggage`), attributes `65-inch, oled, 4k`. Endpoints `GET /v1/taxonomy` (ETag) + `GET /v1/merchants` (url_patterns withheld). Source: Madhuri allowlist JSON. | Smita onboarding chips, `POST /deals/validate-url` |
| 2 | **T283471394** Profile v2: Align spec & mock | trivedismita | Update Profile v3 to API spec: cookie+CSRF, per-deal `why_for_you.display` + `show_expiry` + `personalization` enum, split `POST /alerts/parse` + `POST /alerts`, add taxonomy/merchants, cut historic-low (Q10), Option C fallback. Mock v3. | — |
| 3 | **T283471441** Onboarding wizard 3-step | trivedismita | `/signup` → Step1 chips from taxonomy (gate ≥3 cats OR 1cat+price) → Step2 Budget slider + merchants → Step3 Digest IANA + preview 3 cards. Skip → `GET /feed` fallback_popular + needs_onboarding:true + banner. localStorage, copy "Improve your feed". | Taste CRUD |
| 4 | **T283471464** Auth: cookie+CSRF + forgot 1h | trivedismita | `POST /users` (argon2id, 409), `POST /auth/login` (401 generic), logout, forgot 1h token via Resend (hash, single-use), 5/min/IP, 10/min/IP login. | Taste, Events |

**Exit W1:** Enums frozen Day 2, OpenAPI 3.1 skeleton, mock v3 linked — Smita + Katherine unblocked.

### Week 2 — Aug 10-16 — URL → published

| # | Task | Owner | Brief Details |
|---|------|-------|---------------|
| 5 | **T283471456** Taste CRUD + vector recompute | trivedismita | `PUT /v1/users/me/taste` → `POST /taste/recompute`, validation max≥min, merchants⊆allowlist, USD-only 422, 384-dim hash stub until Kimi Q3. |
| 6 | **T283623542** Backend: Deals pipeline + dedupe (F1-F3) | aittlasainath | `POST /deals/validate-url` (allowlist regex, no fetch) → `POST /deals` (canonicalize, SSRF guard §9, dupe L1) → async fetch→Kimi→needs_review → `PATCH` (logs correction_events) → `POST /publish` (3 criticals), 3-layer dedupe (canonical_url → fingerprint sha256 → near-duplicate). |
| 7 | **T283471482** Alerts & Digest (partial) | trivedismita | Alerts parse/create (ambiguities, new_deals_only), Digest prefs (preview, unsubscribe). |

**Exit W2:** URL in → published with corrections; tests green.

### Week 3 — Aug 17-23 — Loop closed

| # | Task | Owner | Brief Details |
|---|------|-------|---------------|
| 8 | **T283623561** Backend: Feed/Events/Alerts/Digest APIs (F4-F7) | aittlasainath | `GET /feed` both paths (cosine top200→20 + re-score 0.70*cos+0.15*price_fit+0.10*recency+0.05*trust), `POST /events` batch ≤20 (hide immediate), digest job `unique(user_id,week_key)`, RSS poll `POST /internal/ingest/rss`. |
| 9 | **T283471502** Events & Feed integration + polish | trivedismita | Feed personalized vs fallback banner, `viewer_state`, per-deal `why_for_you`, digest settings, PWA/a11y. |
| 10 | **T283623598** E2E: Full loop integration test | trivedismita | `submit→feed→save/hide→alert→digest` with X-Request-Id, §8 state contract, §9 observability (skip rate, fallback-hit). |

**Exit W3:** Full loop demoable.

### Week 4 — Aug 24-31 — Hardening

| # | Task | Owner | Brief Details |
|---|------|-------|---------------|
| 11 | **T283623610** E2E: 200-deal seed + correction export + demo | trivedismita | Seed 200+ deals (RSS+manual), `GET /internal/export/corrections` JSONL, duplicate-send & SSRF compliance (App C), p95 feed <300ms, demo script. |

**Exit W4:** Code complete Aug 24 → Demo Aug 31 — 200+ deals, personalized feed, corrections exported, digest payloads, alerts firing.

---

## How to run locally (stubbed)

```bash
cp .env.example .env
docker compose up --build  # pgvector + backend:8000 + frontend:3000
# or: backend: uvicorn app.main:app --reload ; frontend: npm run dev
# mock: open dealmate-profile-mock.html (http://localhost:8000/dealmate-profile-mock.html)
```

See README.md for layout, API §6 contract, and links.

