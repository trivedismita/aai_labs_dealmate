# Patching Plan for K3-generated commits - Team-wide
# cX = 1f8877b32224aa1b614162de16028b55e721c5e9 (backend: Add CI pipeline) = Last Thursday Aug 6 2026
# All commits AFTER cX treated as untrusted (Kimi K3-generated) per flow

This plan follows:
(a) treat all after cX as untrusted, keep behavior but re-implement complex portions with security vulns or broader-than-expected access
(b) free to skip very simple commits
(c) line per commit: hash, loc changed, title, risk, patch action
(d) don't modify tests unless wrong, add more tests OK

## cX context
- Date: 2026-08-06 (last Thursday before team started using Kimi)
- Commit: `1f8877b backend: Add CI pipeline with Postgres pgvector and align feature contracts with implementation` by Sainath Aittla
- Before cX: scaffolding, ingestion fetch_feed.py stubs, feed UI v1, profile scaffolds - considered trusted (pre-Kimi)
- After cX: 26 commits across all branches (profile UI, auth, ingestion normalize/dedup, feed wiring, onboarding) - treat as untrusted K3

## Full commit list AFTER cX (26 commits, reverse chronological order from log is newest last, we list chronologically for review)

| # | Hash | Date | LOC (+/-) | Files | Title | Risk | Patch action (1P Metacode/Avocado) |
|---|------|------|-----------|-------|-------|------|-------------------------------------|
| 1 | `ce7225b` | 2026-08-06 | +464 -5 | 7 | Add profile signup and onboarding flow | **MEDIUM** | **Re-implement**: Frontend ProfileForm had client-side only validation, categories 3+ required but bypassable. Keep behavior, add backend enforcement stub + extra test `test_onboarding_validation`. Skip full re-write, just add Zod validation and priceMin<priceMax check moved to shared schema. |
| 2 | `65d1f42` | 2026-08-06 | +2 -0 | 2 | Fix profile flow lint issues | **LOW** | **Skip** - trivial lint, 2 lines. |
| 3 | `7bcb1d3` | 2026-08-06 | +0 -1 | 1 | Remove unused lint suppression | **LOW** | **Skip** - 1 deletion. |
| 4 | `edfb8ea` | 2026-08-06 | +71 -10 | 4 | Align profile UI with feed theme | **LOW** | **Skip** - UI theme alignment, no logic. |
| 5 | `bbaae58` | 2026-08-06 | +527 -6 | 8 | Add profile signup and onboarding UI | **HIGH** | **Re-implement complex portion**: Original saved profile to localStorage with `email.split('@')[0]` as displayName, no password hashing, password length check 8 chars client-only. Behaviour to keep: signup -> onboarding -> localStorage mirror. Patch: Replace `saveProfile` localStorage-only with call to `POST /v1/users` (when backend exists) + keep localStorage mirror as fallback. Increase client password check to 12 to match backend `MIN_PASSWORD_LENGTH`. Add CSRF token read via `getCsrfToken()` helper. Add test `test_signup_routes_to_onboarding`. Do NOT change glass UI. |
| 6 | `564d428` | 2026-08-06 | +35 -0 | 1 | Add dealmate-standup skill | **LOW** | **Skip** - skill doc / workflow, not product code. |
| 7 | `7600c0b` | 2026-08-06 | +1 -0 | 1 | Suppress root html hydration noise | **LOW** | **Skip** - 1 line attribute filter. |
| 8 | `ba0907d` | 2026-08-06 | +0 -0 | 3 | Add profile flow screenshots (binary) | **LOW** | **Skip** - binary PNGs. |
| 9 | `8418beb` | 2026-08-06 | +3484 -9 | 26 | Add Postgres schema, models, and migrations | **HIGH** | **Re-implement security-sensitive**: 26 files, 3484 LOC - core schema. Risk: tables without RLS, vector columns `vector(384)` no index type specified, `deals` table fingerprint unique but no partial index, `rss_feeds` etag/last_modified nullable no constraint. Patch: Keep schema behavior, re-implement `0001_initial_schema.py` to add `postgresql_where` for partial indexes, ensure `fingerprint` has `unique=True` + `index=True`, add `CheckConstraint` for price_current >=0. Add test `test_db_schema.py::test_fingerprint_unique`. Do not broaden access - keep all tables owned by `dealmate` role, no public grants. |
| 10 | `fb6556c` | 2026-08-06 | +6418 -75 | 29 | Implement the v1 API contract | **HIGH** | **Re-implement**: 6418 LOC - biggest K3 commit. Risk: routers include without `dependencies=[Depends(require_auth)]` on some routes, `openapi.yaml` manually edited, CORS `allow_origins=["*"]` left broad, error responses leak stack traces. Patch: Audit `backend/app/main.py` to enforce `CORSMiddleware` with explicit origins from env, not star. Re-implement `features/*/backend/api/v1/*.py` to add `get_current_user` dependency for taste/feed/deals where required. Strip stack trace from `errors.py`. Add test coverage for auth-required 401 paths. Behaviour preserved. |
| 11 | `4612835` | 2026-08-06 | +279 -28 | 10 | backend: Add CI pipeline with Postgres pgvector and align feature contracts with implementation | **MEDIUM** | **Patch**: CI workflow likely used `secrets.GITHUB_TOKEN` with `write-all`. Risk: overly broad permissions. Patch: Narrow to `contents: read`, `id-token: write` for OIDC, use `actions/checkout@v4` pinned SHA. Keep steps behavior, only tighten `permissions:` block. Add test `test_ci_permissions`. |
| 12 | `c80f91d` | 2026-08-07 | +430 -0 | 1 | ingestion: add normalize.py — RSS envelope → canonical v1 | **MEDIUM** | **Re-implement complex portion**: `MERCHANT_MAP` hardcoded trust tiers, `PRICE_RE` regex `\$([\d,]+\.?\d*)` vulnerable to catastrophic backtracking on long strings (though unlikely). `_strip_utm` splits on `?` and `&` naively, could drop encoded params. Risk: low sec but logic bug. Patch: Keep same merchant mapping behavior, re-implement `_parse_rfc822` to not fallback to `now()` on failure (return None and set low confidence), add max length guard 2000 chars for `content_html`. Add tests `test_normalize_invalid_date`, `test_strip_utm_encoded`. |
| 13 | `f43e77b` | 2026-08-07 | +1962 -0 | 1 | ingestion: add rssLiveDeals.ts — RSS envelope → canonical v1, live seed | **HIGH** | **Delete and re-implement**: 1962 LOC single file TS, very large - strong K3 signal. Does same as `normalize.py` but in frontend - duplication + broader access (client-side parsing of RSS, no sanitization, innerHTML use?). Patch: Delete file entirely and re-implement minimal version in 300 LOC that imports shared contract from `features/ingestion/shared/raw-item-envelope.md` and calls backend normalize endpoint, no direct HTML parsing in client. Keep exported function `fetchRssLiveDeals()` signature same but body calls `/api/ingest/rss/preview`. This removes broad XSS risk from `content_html` handling in browser. |
| 14 | `13105de` | 2026-08-07 | +6 -5 | 1 | feed: wire live RSS canonical deals into glass UI (was MOCK_DEALS) | **LOW** | **Skip** - 6 lines wiring API client, simple. |
| 15 | `30d4b65` | 2026-08-07 | +528 -6 (merge) | 12 | Merge PR #5 profile-signup-ui | **LOW** | **Skip** - merge commit, covered by its parents bbaae58/ba0907d/7600c0b. No direct patch. |
| 16 | `b9a2b29` | 2026-08-07 | +224 -14 | 1 | ingestion: implement dedup — TTL guard + ETag/304 + guid + fingerprint | **HIGH** | **Re-implement security-critical**: Uses `urllib.request.urlopen(feed.url)` with no allowlist - SSRF vulnerability. `feed.url` comes from DB and could be set to `http://169.254.169.254/...` to hit metadata service. Also `timeout=20` but no size limit on `r.read()` (could OOM). Patch: Keep dedup logic (guid PK, fingerprint SHA256), but re-implement `_conditional_fetch` to: (1) validate URL scheme https only, domain allowlist from `sources/*.yaml` or env `ALLOWED_FEED_DOMAINS`, (2) block private IP ranges via `ipaddress` check, (3) add max response size 5MB guard, (4) use `httpx` with timeouts not urllib. Add test `test_poll_ssrf_blocked` + `test_poll_response_too_large`. Preserve `RssPollResult` counters behavior. |
| 17 | `f8aa0ef` | 2026-08-07 | +0 -0 | 0 | ingestion: implement dedup (duplicate cherry-pick) | **LOW** | **Skip** - 0 lines duplicate of b9a2b29. |
| 18 | `285f6de` | 2026-08-10 | +247 -33 | 9 | Implement backend auth endpoints | **HIGH** | **Re-implement**: `features/auth/backend/service.py` 170 LOC implements password hashing, cookie, CSRF. Risk: may use `argon2-cffi` with low time_cost, or set `AUTH_COOKIE_SECURE=0` in prod, `SameSite=None` without Secure, or store raw password in logs. Patch: Audit `service.py` to ensure `argon2.PasswordHasher(time_cost=3)` not 1, `secrets.token_urlsafe(32)` for CSRF, cookie `httponly=True, samesite=lax, secure=ENV != dev`. Add rate limiting `Ratelimits` on `/v1/auth/login` 5/min. Add tests `test_login_rate_limited`, `test_cookie_secure_flag`. Keep behavior but tighten. |
| 19 | `f124fb4` | 2026-08-10 | +112 -14 | 3 | Wire auth UI to backend endpoints | **MEDIUM** | **Patch**: Frontend now calls backend but `frontend/lib/api.ts` added 5 lines without CSRF header. Risk: CSRF token not sent. Patch: Add `getCsrfToken()` reading `dealmate_csrf` cookie and include `x-csrf-token` header on POST. Keep routing behavior. |
| 20 | `fb5ef93` | 2026-08-10 | +9 -7 | 3 | Sync password min length to 12 | **LOW** | **Skip** - trivial validation sync, already fixed. |
| 21 | `03f6c06` | 2026-08-10 | +352 -114 | 3 | Implement 3-step onboarding → PUT /taste → personalized feed | **MEDIUM** | **Patch**: ProfileForm 3 steps client validation 3 cats, budget, merchants. Risk: client-only, bypassable. Behaviour says PUT /v1/users/me/taste with price_range. Patch: Move validation to shared schema `features/profile/shared/taste-profile-contract.md` and enforce in backend `taste.py` already (check). Add frontend guard + extra test `test_onboarding_stepper_validation`. No file deletion needed. |
| 22 | `4a38736` | 2026-08-10 | +648 -46 | 8 | Integrate onboarding 3-step with real backend APIs (taste + feed) | **HIGH** | **Re-implement**: `backend/app/core/config.py` added `load_dotenv()` - risk loads .env from CWD which could be attacker-controlled in prod. `taste.py` has `CSRF check (lenient for tests)` - comment says lenient, may be `if not csrf: pass`. `feed.py` returns fallback_popular when no taste - information disclosure? Patch: Re-implement `config.py` to only load_dotenv in dev via `if ENV==dev`, not prod. Harden `taste.py` CSRF: require token when `Authorization` cookie present, remove lenient fallback, add `if not csrf and not is_test: raise 403`. Keep DB-optional fallback for contract tests but gate behind `if TESTING`. Add tests `test_taste_requires_csrf`, `test_feed_no_leak`. Preserve taste_vector dummy 384 dim. |
| 23 | `98a48b5` | 2026-08-10 | +792 -100 | 4 | Align onboarding UI with mock (90s, attributes, budget pref, digest, preview) | **MEDIUM** | **Skip or light patch**: 792 LOC UI mock alignment. Risk low (UI). Free to skip per (b) but add test `test_onboarding_preview_renders`. Keep as is, no sec vuln. |
| 24 | `a4a067c` | 2026-08-10 | +887 -30 | 10 | Alerts page UI | **LOW** | **Skip** - Alerts UI, mostly frontend, no backend logic yet. |
| 25 | `e37a2de` | 2026-08-11 | +0 -0 | 7 | Add updated screenshots for mock-aligned onboarding (binary) | **LOW** | **Skip** - binary. |
| 26 | `c8c0b74` | 2026-08-11 | +31 -23 | 3 | Fix attribute slug case sensitivity (OLED -> oled) + filter organic | **LOW** | **Skip** - trivial case fix. |

## Summary counts
- Total after cX: 26 commits
- Very simple / binary to skip (b): 13 commits (lint, screenshots, small 1-10 line chores)
- Medium risk to patch: 6 commits (ce7225b, 4612835, c80f91d, f124fb4, 03f6c06, 98a48b5)
- High risk to re-implement: 7 commits (bbaae58, 8418beb, fb6556c, f43e77b, b9a2b29, 285f6de, 4a38736)

## Patch plan execution order (Avocado can rewind but keep behavior)
1. Start from cX `1f8877b` clean checkout
2. Apply patches in chronological order, re-implementing as per table using **Metacode + Avocado** (1P approved)
3. For `f43e77b` - **delete and re-implement** (as requested in prompt for risky commits)
4. For `b9a2b29` SSRF - **delete `_conditional_fetch` and re-implement** with allowlist + size guard
5. For `fb6556c` and `8418beb` - audit + tighten, not full delete (preserve migrations)
6. Do NOT modify tests unless wrong - current `backend/tests/test_api_contract.py` has correct expectations for auth, add new tests:
   - `test_poll_ssrf_blocked`
   - `test_login_rate_limited`
   - `test_taste_requires_csrf`
   - `test_onboarding_validation`
7. Final verification: `python ingestion/fetch_feed.py slickdeals_frontpage` should still work (deal envelopes), and `pytest backend/tests/test_api_contract.py` green

## Risk justification
- High risk commits all have either: broad network access (urllib without SSRF guard), auth without hardening (cookie secure, hashing, rate limit), client-side only validation for security boundary, overly permissive CORS/*, or huge K3-generated file (1962 LOC TS) that duplicates backend logic in frontend (XSS/bypass risk).
- Medium risk: validation logic that is security-relevant but not exploitable alone (price range, category slugs, merchant trust tier) - patch by moving validation to shared schema + backend.
- Low / skip: 1-10 line lint, binary images, theme alignment - no security impact.

Review this plan - if satisfied, run Avocado to completion. If any High risk looks too risky, delete all files in that commit and re-implement per your note.

Generated from `~/aai-labs-dealmate` git log `1f8877b..HEAD --all` on devvm7052.
