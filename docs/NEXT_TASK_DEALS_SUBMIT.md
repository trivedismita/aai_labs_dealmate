# Next Task: Deals Submit & Extract Flow (Week 2)

**Branch:** `feat/deals-submit-extract` (from `66153b6` — onboarding + deterministic embedding fix, base `origin/main` @ `30d4b65`)  
**Plan sources:** `features/deals/shared/deal-contract.md`, `features/deals/backend/schemas.py:325` (CanonicalDeal v1), `taxonomy.py:263`, `models.py:485`, `api/v1/deals.py:208` (8 contract-only handlers), `openapi/openapi.yaml:1033`, `backend/tests/test_api_contract.py:418`, `.opencode/plans/1786550519787-nimble-panda.md`, `.opencode/plans/1786405082840-witty-planet.md`  
**Remote PR context:** `origin/trivedismita-onboarding-pr` @ `c8c0b74` (PR #12, OPEN), `origin/codex/signup-success-login` @ `f124fb4` (PR #11), local `feat/deals-submit-extract` includes all 7 commits `285f6de..66153b` (+ embedding fix) — `git diff origin/main..HEAD` = 22 files, +2244/-234.

## 1. Why (Week 2 milestone per PLAN.md)

Feature order per `PLAN.md:22` is 1 auth → 2 profile → **3 deals** → 4 feed → 5 alerts → 6 ingestion. Auth/profile shipped (argon2id, 12-char, 3-step wizard, `compute_explicit_vector`/`compute_taste_vector` 384d hash L2-norm, live taxonomy/merchants chips). Next is deals submit-through-published state machine — the capture path that feeds the personalized feed and the `correction_events` research export (`GET /internal/export/corrections` → DealExtractionBench, §F9).

## 2. Extracted Feature — 8 Operations (currently contract-only, return `example_deal()`)

| # | Endpoint | Spec | Implement |
|---|----------|------|-----------|
| 1 | `POST /v1/deals/validate-url` | allowlist regex only, **no network fetch**, safe per keystroke | keep regex via `MERCHANT_ALLOWLIST` + `MERCHANTS[].url_patterns` (`[.]` not `\.`), return `ValidateUrlResponse{valid, merchant_id, canonical_url, reason}` |
| 2 | `POST /v1/deals` | `Idempotency-Key: UUID` required, 202 `{deal_id, status=extracting, poll_url=/v1/deals/{id}, poll_after_ms=1500}`, rate 20/hr/user, reuse same key same body → same deal, different body → 422, dedupe L1 `canonical_url` unique → 409 `DUPLICATE_DEAL` | create `deals` row `status=extracting`, `extraction_runs` row `attempt_no=1`, `field_confidence={}`, `evidence={}`, store `IdempotencyKey` (unique per user), stub extraction inline when `EXTRACTION_STUB=1` else enqueue `POST /internal/deals/extract` |
| 3 | `GET /v1/deals/{id}` | poll until `status != extracting`, returns `DealDetailResponse{deal: CanonicalDeal, editable_fields, critical_fields}` with per-field `confidence`/`evidence`/`overall_confidence` | read `deals` + join `merchants` for `DealMerchant`, map DB columns → `CanonicalDeal` (§3.2), compute `show_expiry = expires_at != null && expiry_confidence >= 0.7` (persisted), `editable_fields=EDITABLE_FIELDS`, `critical_fields=CRITICAL_FIELDS` |
| 4 | `PATCH /v1/deals/{id}` | allowed `needs_review`/`failed` only, `If-Unmodified-Since: <updated_at>` guard → 409 `STALE_WRITE`, each changed field → `correction_events` append-only (never updated/deleted, RESTRICT on deal delete, SET NULL on user delete), recompute `fingerprint = sha256(canonical_url|title|price|merchant)`, rerun dedupe L2/L3 → 409 `DUPLICATE_DEAL` if collides, validate slugs vs taxonomy (`CATEGORY_SLUGS`, `ATTRIBUTE_SLUGS`, `BRAND_SLUGS`, `MERCHANT_IDS`) | service `patch_deal()` validates, writes events with `value_before/after`, `model_confidence`, `source_type` snapshot, `model/model_version` from `extraction_runs` |
| 5 | `POST /v1/deals/{id}/publish` | body `confirmed{merchant_id, price_current, currency}` must exactly match stored — mismatch → 422 `CRITICAL_NOT_CONFIRMED` listing which of the 3 disagreed, sets `status=published`, `published_at=now`, `confirmed_critical=true`, bumps `TaxonomyVersion` not needed, compute `embedding` L2-norm for feed, set `image_status`, enforce `price_currency='USD'` only else 422 `UNSUPPORTED_CURRENCY` | service `publish_deal()` checks transition `needs_review`/`failed` → `published` |
| 6 | `POST /v1/deals/{id}/retry` | max 3 retries (attempt 1 initial + 3), 4th → 429 `RETRY_LIMIT_EXCEEDED`, returns new `SubmitDealAccepted` 202 | increment `retry_count`, create new `ExtractionRun` `attempt_no=retry_count+1`, reset `status=extracting` |
| 7 | `POST /v1/deals/{id}/reject` | terminal `rejected`, idempotent | set `status=rejected` |
| 8 | `GET /v1/deals` / `GET /v1/deals/saved` | opaque keyset cursor `limit≤50` `next_cursor`, caller-scoped (`submitted_by_user_id`, `viewer_state`) | `list_my_deals` filters `submitted_by_user_id=user.id`, `list_saved` joins `saves` (feed fixture) |

**Dedupe (§3.6) 3 layers:** L1 `canonical_url` unique (normalize `https`, `www.`, trailing `/`, affiliate params stripped), L2 `fingerprint` sha256 hex index, L3 `(merchant_id, product_key)` for price-change case — product_key = `brand|model|normalized_title` hash.

**Money & wire (§6.0):** `numeric(12,2)` → decimal string `re.fullmatch(r"\d+(\.\d{1,2})?")`, `timestamptz` → RFC3339 `Z`, `+00:00` never, `X-Request-Id` echoed, error envelope `{"error":{code,message},"request_id"}`.

**Taxonomy ownership:** `features/deals/backend/taxonomy.py` — 11 top +22 leaves (counts prose mismatch noted), 15 attrs, 20 brands placeholder, 8 merchants placeholder (`amazon`, `bestbuy`, `walmart`, `target`, `newegg`, `bhphotovideo`, `costco`, `homedepot`) with `[.]` regex (SQLAlchemy JSONB escaping-safe), `CRITICAL_FIELDS=("merchant.id","price.current","price.currency")`, `EDITABLE_FIELDS=15` paths, `SUPPORTED_CURRENCIES={"USD"}`.

**Extraction stub:** `EXTRACTION_STUB=1` (`.env.example`) → deterministic fixture (`example_deal()` with `kimi-k3/k3-2026-07-15`, `field_confidence` per field, `evidence` page spans, `overall=0.62`, `show_expiry=false` because `expiry_confidence 0.62<0.7`); real path `KIMI_API_KEY` + fetch `DealmateBot/0.1` → parse HTML → call Kimi K3 constrained to taxonomy enums (never invent slugs → `ambiguities`).

## 3. Files to Change (only this set, regenerated `openapi.yaml` never hand-edited)

- **New** `features/deals/backend/service.py` — `canonicalize_url()`, `fingerprint_for()`, `submit_deal(db, user, url, idempotency_key)`, `run_extraction_stub(db, deal)`, `patch_deal(db, deal_id, payload, if_unmodified_since, user)`, `publish_deal(db, deal_id, confirmed, user)`, `retry_deal()`, `reject_deal()`; helpers `dedupe_check()`, `write_correction_events()`; respects `RETRY_LIMIT=3`, `load_dotenv()` for stub flag.
- **Edit** `features/deals/backend/models.py` — already has `Deal`, `ExtractionRun`, `CorrectionEvent`, `TaxonomyVersion`, `Category`, `Attribute`, `Brand`, `Merchant`; verify `IdempotencyKey` exists in `backend/app/db/models.py` (add `features/deals/backend/models.py` if missing: `idempotency_keys` with `user_id, key, deal_id, created_at` unique `(user_id,key)`).
- **Edit** `features/deals/backend/schemas.py` — confirm `SubmitDealRequest{url}`, `SubmitDealAccepted{deal_id,status=extracting,poll_url,poll_after_ms=1500}`, `PatchDealRequest` `extra=forbid`, `PublishDealRequest{confirmed{merchant_id,price_current,currency}}`, `ValidateUrlRequest/Response`, `TaxonomyResponse`, `MerchantsResponse`, `CorrectionExportRow`.
- **Edit** `features/deals/backend/api/v1/deals.py:208` — replace 8 `CONTRACT_ONLY` stubs with real DB calls via `service.py`, `Depends(get_session)`, `Cookie(alias=SESSION_COOKIE_NAME)` auth via `_get_user_from_session` pattern from `profile/taste.py`, `Header(alias=Idempotency-Key)`, `Header(alias=If-Unmodified-Since)`; remove `openapi_extra=CONTRACT_ONLY` after behavior lands (keep until tests flip).
- **Edit** `features/deals/backend/api/v1/internal.py:56` — add `POST /internal/deals/extract` worker (optional inline stub, queue stub for now).
- **No change** `backend/app/main.py` — `deals_router` already wired; verify `Idempotency-Key` in CORS `allow_headers`.
- **Generated** `openapi/openapi.yaml` via `python backend/scripts/export_openapi.py` (CI `backend/scripts/export_openapi.py --check` must pass).
- **New** `frontend/app/deals/submit/page.tsx` — URL input (debounced `POST /v1/deals/validate-url` regex feedback), `POST /v1/deals` with `Idempotency-Key: crypto.randomUUID()`, poll `poll_url` every `poll_after_ms` (1500) until `status != extracting`, render `confidence`/`evidence` chips, `EDITABLE_FIELDS` form (taxonomy-validated), `PATCH` with `If-Unmodified-Since: deal.updated_at` (409 `STALE_WRITE` banner), `POST /publish` with echoed `confirmed` (422 `CRITICAL_NOT_CONFIRMED` per-field error), success → `router.push('/feed')`. Respect `frontend/app` ownership (Katherine) — `features/deals/frontend/README.md` reserved, concrete route stays in `frontend/app/deals/submit`.
- **Tests** `backend/tests/test_deals_submit_contract.py` (new) + keep `test_api_contract.py:418` — `test_idempotency_key_required`, `test_submit_202_poll`, `test_patch_409_stale`, `test_publish_422_critical`, `test_dedupe_409`, `test_validate_url_no_fetch`.

## 4. Validation (Build-Agent Exit Criteria)

```bash
# Backend
pytest backend/tests -q  # 60 passed (existing) + new deals tests, 40 skipped
python backend/scripts/export_openapi.py --check  # exits 0, no drift
# Frontend
npm --prefix frontend run build  # Next.js 16.3
# Manual
curl -s -X POST http://localhost:8000/v1/deals/validate-url -H "Content-Type: application/json" -d '{"url":"https://www.amazon.com/dp/B0CXYZ1234"}' | jq  # valid:true valid via regex
curl -s -X POST http://localhost:8000/v1/deals -H "Idempotency-Key: $(uuidgen)" -H "Content-Type: application/json" -b "dealmate_session=..." -d '{"url":"https://www.amazon.com/dp/B0CXYZ1234"}' | jq  # 202 deal_id poll_url poll_after_ms 1500
# then poll GET /v1/deals/{id} until status != extracting, PATCH with If-Unmodified-Since (409 vs 200), POST /publish echoed (422 vs 200), duplicate submit → 409 DUPLICATE_DEAL
```

Artifacts: `artifacts/submit-validate.png`, `artifacts/submit-poll.png`, `artifacts/submit-correction.png`, `artifacts/submit-publish.png`, `TEST_PLAN_DEALS.md` update.

## 5. Vercel Git Connection (from open request)

- Vercel project `meta-applied-ai-labs/aai_labs_dealmate` → `Settings > Git > Connected Git Repository` at https://vercel.com/meta-applied-ai-labs/aai_labs_dealmate/settings/git — connect `metainternal-aai/aai-labs-dealmate` (SSH `org-276698425@github.com:...`).
- Requires GitHub Org Owner to install Vercel GitHub App for `metainternal-aai` (only select `aai-labs-dealmate`), then pick repo + production branch `main`, set **Root Directory = `frontend`** (monorepo: `frontend/package.json` has Next.js, `backend` is FastAPI elsewhere), Framework Preset `Next.js`, auto-deploy on push.
- `vercel.json` not required at root; `frontend/vercel.json` optionally sets `framework: nextjs`. Verify `NEXT_PUBLIC_API_BASE=http://localhost:8000` vs prod `https://api.dealmate.internal` per `.env.example`.

## 6. Submit Steps (after implementation)

```bash
sl add --reason "stage deals service - sl help add" features/deals/backend/service.py frontend/app/deals/submit/page.tsx
sl commit --message "feat(deals): Submit & Extract flow — idempotent submit → poll → correction → publish

Idempotent POST /v1/deals (202 poll_url 1500), GET /{id} confidence/evidence, PATCH If-Unmodified-Since 409 STALE_WRITE + correction_events, POST /publish 422 CRITICAL_NOT_CONFIRMED, dedupe 3 layers, taxonomy-validated, inline stub extraction.

Test Plan: pytest -q + export_openapi --check + npm run build" --reason "commit deals - sl help commit"
sl push --reason "push deals branch - sl help push"  # or git push -u origin feat/deals-submit-extract
gh pr create --base main --title "feat(deals): Submit & Extract flow" --body-file PR_DESCRIPTION_DEALS.md --repo metainternal-aai/aai-labs-dealmate  # reviewers: @MadhuriAbnave per CODEOWNERS
```

Out of scope post-MVP: `GET /v1/search?category=&preference=`, `learned_ranker`, digest.

## 7. Open Decisions (from nimble-panda Q&A)

1. Branch base = `feat/deals-submit-extract` from `66153b` (includes PR #12 onboarding + embedding fix) — keeps demo linear; alternative clean fork from `origin/main` would isolate deals but lose Week1 context. Chosen: from HEAD, PR body will note dependency on PR #12 until landed.
2. Submit path = GitHub PR (jf submit unsupported for this repo, `capability "submit" unsupported`), not codimango bench (no `codimango/` harness).
3. Extraction = stub-only `EXTRACTION_STUB=1` inline for MVP (no `KIMI_API_KEY` worker), wired via `service.run_extraction_stub` writing `field_confidence`/`evidence` from fixture; real worker behind `POST /internal/deals/extract` stubbed for later.

