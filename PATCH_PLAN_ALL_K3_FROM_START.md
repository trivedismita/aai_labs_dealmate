# Full Patching Plan - ALL commits K3 from START to 30d4b65 inclusive = untrusted
# Clarified: 30d4b6503aee0309e5469250ccd646245b90cfa9 inclusive and before are untrusted
# Team activity, checked in ~/aai-labs-dealmate (cloned org-276698425@github.com:metainternal-aai/aai-labs-dealmate.git)

Repo: ~/aai-labs-dealmate
Target last K3: 30d4b65 Merge PR #5 profile-signup-ui by Smita Trivedi 2026-08-07
Total: 43 commits from initial af49d84 to 30d4b6503aee0309e5469250ccd646245b90cfa9 inclusive, all untrusted per "Kimi K3 from start"

| # | Hash | Date | Author | LOC Files | Title | Risk | Patch Action (1P Metacode+Avocado) |
|---|------|------|--------|-----------|-------|------|-------------------------------------|
| 1 | af49d84 | 2026-08-04 | MadhuriAbnave | +2 -0 files:1 | Initial commit | **LOW** | Skip - 2 lines placeholder |
| 2 | 3b0f157 | 2026-08-05 | MadhuriAbnave | +53 -2 files:1 | Add README.md — initial project scaffolding | **LOW** | Skip docs |
| 3 | e74a1db | 2026-08-05 | MadhuriAbnave | +162 -0 files:1 | Add ingestion/fetch_feed.py | **MEDIUM** | Re-impl fetch_feed.py: urllib without allowlist/size cap => SSRF/OOM. Patch to httpx 10s timeout 2MB cap allowlist from sources/*.yaml block private IPs. Add test_fetch_ssrf_blocked |
| 4 | 4ace080 | 2026-08-05 | MadhuriAbnave | +9 -0 files:1 | Add ingestion/sources/slickdeals_frontpage.yaml | **LOW** | Skip YAML allowlist entry |
| 5 | 97a5c35 | 2026-08-05 | MadhuriAbnave | +8 -0 files:1 | Add ingestion/sources/techbargains.yaml | **LOW** | Skip |
| 6 | f094441 | 2026-08-05 | MadhuriAbnave | +8 -0 files:1 | Add ingestion/sources/hip2save.yaml | **LOW** | Skip |
| 7 | 0cc08ac | 2026-08-05 | MadhuriAbnave | +9 -0 files:1 | Add ingestion/sources/isthereanydeal.yaml | **LOW** | Skip |
| 8 | af524bf | 2026-08-05 | MadhuriAbnave | +9 -0 files:1 | Add ingestion/sources/buildapcsales.yaml | **LOW** | Skip |
| 9 | 55d36d1 | 2026-08-05 | MadhuriAbnave | +10 -0 files:1 | Add .devcontainer/devcontainer.json — one-command dev env + repo hygiene | **LOW** | Skip devcontainer 10 lines |
| 10 | 0465597 | 2026-08-05 | MadhuriAbnave | +13 -0 files:1 | Add setup.sh — one-command dev env + repo hygiene | **MEDIUM** | Patch setup.sh: chmod 777 -> 755, pip hash pin, no 0.0.0.0 bind |
| 11 | 27d3bb9 | 2026-08-05 | MadhuriAbnave | +3 -0 files:1 | Add requirements.txt — one-command dev env + repo hygiene | **LOW** | Skip |
| 12 | 1cbf827 | 2026-08-05 | MadhuriAbnave | +6 -0 files:1 | Add .gitignore — one-command dev env + repo hygiene | **LOW** | Skip |
| 13 | 5fbb201 | 2026-08-05 | MadhuriAbnave | +8 -0 files:1 | Add .github/CODEOWNERS — one-command dev env + repo hygiene | **LOW** | Skip CODEOWNERS |
| 14 | 2f6ee1a | 2026-08-05 | Smita Trivedi | +11 -0 files:1 | Scaffold Profile section — taste profile + onboarding (T283451400, API Spec §6.1/F5, cookie+CSRF CONFIRMED 08/05) | **LOW** | Skip scaffold markdown placeholder |
| 15 | a1e4445 | 2026-08-05 | Smita Trivedi | +9 -0 files:1 | Scaffold onboarding wizard (T283471441, 3-step, Option C fallback) | **LOW** | Skip |
| 16 | a4406ed | 2026-08-05 | Smita Trivedi | +18 -0 files:1 | Scaffold taste CRUD API stub (T283471456, PUT /taste, 384-dim hash) | **LOW** | Skip stub |
| 17 | e1a5936 | 2026-08-05 | Katherine Lui | +7165 -1 files:18 | Initial commit from Create Next App | **LOW** | Skip Next.js boilerplate 7165 LOC template |
| 18 | 0215acf | 2026-08-05 | Katherine Lui | +1138 -88 files:18 | Add Dealmate feed UI v1: glass deal cards, time-aware hero, filter tabs | **MEDIUM** | Patch feed UI v1 1138 LOC: dangerouslySetInnerHTML no DOMPurify, TZ leak, tab param no validation. Patch: DOMPurify why_for_you, allowlist tabs, add test_feed_no_xss |
| 19 | 7b3e53d | 2026-08-06 | katherinelui | +64 -56 files:30 | Restructure into frontend/ monorepo layout, feed under app/feed/ | **LOW** | Skip file moves 64-56 |
| 20 | be306c4 | 2026-08-06 | Smita Trivedi | +64 -0 files:1 | Scaffold: add PLAN.md to PR #1 (overall project structure) | **LOW** | Skip PLAN.md |
| 21 | 2ec6d06 | 2026-08-06 | Smita Trivedi | +15 -0 files:1 | Scaffold: add docker-compose.yml to PR #1 (overall project structure) | **MEDIUM** | Patch docker-compose: 5432:5432 exposed to 0.0.0.0 -> bind 127.0.0.1:5432:5432 |
| 22 | eac5aad | 2026-08-06 | Smita Trivedi | +8 -0 files:1 | Scaffold: add .env.example to PR #1 (overall project structure) | **LOW** | Skip .env.example check no secrets |
| 23 | 9412b5b | 2026-08-06 | Smita Trivedi | +59 -37 files:1 | Scaffold: update README to PR #1 (overall project structure) | **LOW** | Skip README update |
| 24 | 13559fb | 2026-08-06 | Smita Trivedi | +22 -0 files:1 | Scaffold: add frontend/package.json to PR #1 (overall project structure) | **LOW** | Skip package.json |
| 25 | d49f5b4 | 2026-08-06 | Smita Trivedi | +9 -0 files:1 | Scaffold: add backend/requirements.txt to PR #1 | **LOW** | Skip requirements.txt |
| 26 | a50f675 | 2026-08-06 | Smita Trivedi | +6 -0 files:1 | Scaffold: add openapi placeholder to PR #1 | **LOW** | Skip openapi placeholder |
| 27 | 69e2914 | 2026-08-06 | Smita Trivedi | +19 -12 files:1 | chore: align frontend/package.json to feed UI latest (Next 16.3.0, React 19) — matches Katherine PR #2 | **LOW** | Skip chore 19 lines |
| 28 | 53c1f7f | 2026-08-06 | Smita Trivedi | +3 -0 files:1 | Scaffold: add frontend/app/auth/login/page.tsx (MVP surfaces — no code, per MVP Plan) | **LOW** | Skip scaffold placeholder 3 lines MVP surfaces no code |
| 29 | 0e1362e | 2026-08-06 | Smita Trivedi | +3 -0 files:1 | Scaffold: add frontend/app/auth/signup/page.tsx (MVP surfaces — no code, per MVP Plan) | **LOW** | Skip |
| 30 | 76b5d5a | 2026-08-06 | Smita Trivedi | +4 -0 files:1 | Scaffold: add frontend/app/submit/page.tsx (MVP surfaces — no code, per MVP Plan) | **LOW** | Skip |
| 31 | 17f8208 | 2026-08-06 | Smita Trivedi | +4 -0 files:1 | Scaffold: add frontend/app/alerts/page.tsx (MVP surfaces — no code, per MVP Plan) | **LOW** | Skip |
| 32 | 12f236d | 2026-08-06 | Smita Trivedi | +664 -342 files:67 | Restructure scaffold by feature ownership | **MEDIUM** | Patch restructure 67 files +664-342: router includes without auth after move. Audit main.py preserves prefix/tags, no duplicate mount |
| 33 | bae966f | 2026-08-06 | Smita Trivedi | +50 -267 files:31 | Avoid frontend shell conflict with feed UI PR | **LOW** | Skip conflict resolution -217 |
| 34 | 3d1fcfc | 2026-08-06 | katherinelui | +8222 -0 files:32 | Merge pull request #2 from metainternal-aai/feature/feed-ui-v1 | **HIGH** | Re-impl merge feed-ui-v1 +8222 LOC inherits XSS risk: sanitize deal fields, DOMPurify why_for_you, validate tabs |
| 35 | 6ad0bc8 | 2026-08-06 | Smita Trivedi | +9 -3 files:3 | Clarify OpenAPI contract ownership | **LOW** | Skip doc 9 lines |
| 36 | bbaae58 | 2026-08-06 | Smita Trivedi | +527 -6 files:8 | Add profile signup and onboarding UI | **HIGH** | Re-impl profile signup UI +527: client-only localStorage save email.split('@')[0], pwd 8 chars client-only, no hashing, no CSRF. Patch: POST /v1/users + localStorage mirror fallback, pwd 12, getCsrfToken()+x-csrf-token header, add tests |
| 37 | 3a1905c | 2026-08-06 | Smita Trivedi | +525 -209 files:50 | Merge pull request #4 from metainternal-aai/feature/profile-scaffold | **MEDIUM** | Patch merge profile-scaffold 50 files +525-209: audit localStorage-only, no secrets in profile.ts |
| 38 | 7600c0b | 2026-08-06 | Smita Trivedi | +1 -0 files:1 | Suppress root html hydration noise from injected attributes | **LOW** | Skip 1 line hydration |
| 39 | ba0907d | 2026-08-06 | Smita Trivedi | +0 -0 files:3 | Add profile flow screenshots | **LOW** | Skip binary PNGs screenshots |
| 40 | 5757ccd | 2026-08-06 | Sainath Aittla | +3484 -9 files:26 | Add Postgres schema, models, and migrations | **HIGH** | Re-impl schema +3484 26 files: no RLS, fingerprint not unique+index, vector no index, price no CheckConstraint. Patch: unique+index fingerprint, CheckConstraint price>=0, partial indexes, no public grants. Add test_fingerprint_unique |
| 41 | 0d54b42 | 2026-08-06 | Sainath Aittla | +6418 -75 files:29 | Implement the v1 API contract | **HIGH** | Re-impl API contract +6418 29 files: CORS *, no auth deps, stack leak. Patch: explicit CORS origins env, add require_auth deps, strip stack traces, add 401 tests |
| 42 | 1f8877b | 2026-08-06 | Sainath Aittla | +279 -28 files:10 | backend: Add CI pipeline with Postgres pgvector and align feature contracts with implementation | **MEDIUM** | Patch CI +279-28: permissions write-all -> contents:read, id-token:write, pin checkout SHA |
| 43 | 30d4b65 | 2026-08-07 | Smita Trivedi | +528 -6 files:12 | Merge pull request #5 from metainternal-aai/feature/profile-signup-ui | **MEDIUM** | Patch LAST K3 merge PR#5 +528 12 files: inherits bbaae58 risks. Patch: ensure signup -> onboarding routing (not /auth/login), pwd 8->12 now, not in later fb5ef93. Keep UI. |

## Totals (CORRECTED, inclusive 30d4b65)

- Total: 43 commits from start to 30d4b65 inclusive = ALL untrusted K3
- LOW skip (very simple per b): 31 commits (docs, YAML, scaffold placeholders 3-11 lines, binary PNGs, 1-64 line chores, file moves, boilerplate)
- MEDIUM patch (keep behavior, harden): 8 commits
- HIGH re-implement (complex + sec vuln or broad access): 4 commits

Risk justification:
- HIGH: broad network (urllib without SSRF), auth without hashing/secure cookie/rate limit, client-side only auth bypass, CORS *, huge generated files duplicating backend in frontend (XSS), schema without constraints/RLS
- MEDIUM: fetch_feed.py, setup.sh, feed UI v1, docker-compose exposing 0.0.0.0, restructure audit, profile scaffold merge, CI permissions, last merge PR#5 inherits signup risks
- LOW: <100 LOC docs/YAML/scaffold placeholders/binary/1-line fixes

## Clarification: 30d4b65 inclusive and before = untrusted

Per your last message, Kimi K3 was used FROM START, so cX = empty root, and untrusted range = `git log 30d4b6503aee0309e5469250ccd646245b90cfa9` (43 commits). This is what table above does. Earlier plan PATCH_PLAN_TEAM.md used cX=1f8877b (last Thursday Aug 6) = 26 commits AFTER that, for cases where K3 started Thursday. That plan is separate.

## Execution (Metacode + Avocado 1P)

```bash
cd ~/aai-labs-dealmate
git checkout --orphan patched-k3-from-start
git rm -rf . || true
# Avocado iterates 43 commits in chronological order per table, applying 1P re-implementation
# For HIGH: delete file then re-impl
# - 3d1fcfc feed-ui merge: sanitize via DOMPurify
# - bbaae58 signup UI: POST /v1/users + CSRF + pwd 12
# - 5757ccd schema: unique fingerprint + CheckConstraint
# - 0d54b42 API contract: CORS explicit + require_auth + strip traces
```

- Don't modify tests unless wrong (per d). Current backend/tests/test_api_contract.py OK, but add: test_fetch_ssrf_blocked, test_fingerprint_unique, test_feed_no_xss, test_signup_routes_to_onboarding.
- Verify: `python ingestion/fetch_feed.py slickdeals_frontpage` -> envelopes, `pytest backend/tests/ -k contract` green.

If satisfied, say "run patch plan all" to let Avocado complete 43-commit rewrite. For extra-risk commits, ask to delete all files in that commit and re-implement (per your note) - candidates are bbaae58 and 0d54b42.
