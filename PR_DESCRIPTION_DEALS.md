# PR: feat(deals): Submit & Extract flow — idempotent submit → poll → correction → publish

**Branch:** `feat/deals-submit-extract` (from `66153b6` Fix taste embedding, base `origin/main` @ `30d4b65`, builds on PR #12 `trivedismita-onboarding-pr` @ `c8c0b74` until landed)  
**Plan:** `.opencode/plans/1786550519787-nimble-panda.md` + `docs/NEXT_TASK_DEALS_SUBMIT.md` + `.opencode/plans/1786405082840-witty-planet.md`  
**Contracts:** `features/deals/shared/deal-contract.md`, `features/deals/backend/schemas.py` (CanonicalDeal v1), `taxonomy.py` (CRITICAL/EDITABLE), `models.py` (Deal/ExtractionRun/CorrectionEvent), `api/v1/deals.py` 8 contract-only stubs → real, `openapi/openapi.yaml` 35 ops, `backend/tests/test_api_contract.py` (Idempotency-Key 422/202, STALE_WRITE 409, CRITICAL_NOT_CONFIRMED 422).

## Summary

Week 2 milestone per `PLAN.md:22` (auth → profile → **deals** → feed/alerts/ingestion). Makes the submit state machine real behind the already-stable contract. Previously all 8 handlers returned `example_deal()` fixture (`x-dealmate-implementation: contract-only`). This PR wires `POST /v1/deals` idempotent 202 → `GET /v1/deals/{id}` poll with confidence/evidence → `PATCH` with `If-Unmodified-Since` 409 + `correction_events` → `POST /publish` echoed critical check 422, 3-layer dedupe, taxonomy-validated, inline stub extraction when `EXTRACTION_STUB=1`.

Sequence:
```
POST /v1/deals/validate-url (regex, no fetch) → POST /v1/deals Idempotency-Key 202 {deal_id,poll_url,poll_after_ms:1500}
  → poll GET /v1/deals/{id} until status != extracting (confidence/evidence + editable/critical)
  → PATCH /v1/deals/{id} If-Unmodified-Since → 409 STALE_WRITE vs 200 corrections_logged + fingerprint recompute + dedupe
  → POST /v1/deals/{id}/publish {confirmed{merchant_id,price_current,currency}} → 422 CRITICAL_NOT_CONFIRMED vs 200 published
  → appears in GET /v1/feed (taste_vector path)
```

## Changes (planned — this PR description is the task draft; implementation diff follows this file)

### Backend service (new)
- `features/deals/backend/service.py` — `canonicalize_url()` (https/www/trailing/affiliate strip), `fingerprint_for()` (sha256 hex), `submit_deal()`, `run_extraction_stub()` (writes `field_confidence`/`evidence` from fixture, `overall=min`, `model=kimi-k3/k3-2026-07-15`), `patch_deal()`, `publish_deal()`, `retry_deal()`, `reject_deal()`, `dedupe_check()` L1/L2/L3, `write_correction_events()` append-only (RESTRICT on deal, SET NULL on user). Rate 20/hr/user, retry max 3 → 429.

### DB / schemas
- `features/deals/backend/models.py` — verify `Deal`/`ExtractionRun`/`CorrectionEvent`/`IdempotencyKey` (unique `(user_id,key)`), `SHOW_EXPIRY_SQL`/`DISCOUNT_PCT_SQL` unchanged, `price_currency='USD'` check, `image_status`, `retry_count 0..3`.
- `features/deals/backend/schemas.py` — `SubmitDealRequest{url}`, `SubmitDealAccepted{deal_id,status=extracting,poll_url,poll_after_ms=1500}`, `PatchDealRequest` `extra=forbid`, `PublishDealRequest{confirmed{merchant_id,price_current,currency}}`.

### Routers
- `features/deals/backend/api/v1/deals.py:208` — replace 8 `CONTRACT_ONLY` stubs with real `Depends(get_session)` + `Cookie(alias=SESSION_COOKIE_NAME)` auth + `Header(alias=Idempotency-Key)` / `Header(alias=If-Unmodified-Since)`, remove `openapi_extra` after behavior lands.
- `features/deals/backend/api/v1/internal.py:56` — `POST /internal/deals/extract` worker stub (inline for MVP).

### Frontend
- `frontend/app/deals/submit/page.tsx` (new) — debounced `POST /v1/deals/validate-url`, `POST /v1/deals` with `Idempotency-Key: crypto.randomUUID()`, poll `poll_url` every `poll_after_ms`, render `confidence`/`evidence` chips, `EDITABLE_FIELDS` form taxonomy-validated, `PATCH` with `If-Unmodified-Since` (409 banner), `POST /publish` echoed (422 per-field), success → `router.push('/feed')`. Respects `frontend/app` ownership (Katherine) — `features/deals/frontend/README.md` stays reserved.

### Generated
- `openapi/openapi.yaml` — `python backend/scripts/export_openapi.py` (CI `export_openapi.py --check`).

## Extraction Feature (from docs/specs)

- CanonicalDeal v1 §3.3 fixture `example_deal()` (LG C4 65" OLED, `price_current 1296.99` `list 2699.99` `discount 52` `shipping free`, `expiry_confidence 0.62 → show_expiry false`, `field_confidence` per field, `evidence` page spans). All taxonomy slugs validated (`LEAF_CATEGORY_SLUGS`, `ATTRIBUTE_SLUGS`, `BRAND_SLUGS`, `MERCHANT_IDS`). Money decimal string, timestamp `Z`, cursor `limit≤50`, error envelope + `X-Request-Id`. `url_patterns` with `[.]` not `\.` (JSONB escaping-safe) withheld from `GET /v1/merchants`.
- Vercel: connect `metainternal-aai/aai-labs-dealmate` at https://vercel.com/meta-applied-ai-labs/aai_labs_dealmate/settings/git — GitHub App install for org, Root Directory `frontend`, prod branch `main`, Framework `Next.js`.

## Test Plan

```bash
pytest backend/tests -q  # 60 passed + new deals tests
python backend/scripts/export_openapi.py --check
npm --prefix frontend run build
# manual with DB:
curl -s -X POST http://localhost:8000/v1/deals/validate-url -H "Content-Type: application/json" -d '{"url":"https://www.amazon.com/dp/B0CXYZ1234"}' | jq
curl -s -X POST http://localhost:8000/v1/deals -H "Idempotency-Key: $(uuidgen)" -H "Content-Type: application/json" -b "dealmate_session=..." -d '{"url":"https://www.amazon.com/dp/B0CXYZ1234"}' | jq  # 202
# poll GET /v1/deals/{id} until needs_review, PATCH with If-Unmodified-Since (409 vs 200), POST /publish bad vs good (422 vs 200), duplicate submit → 409, retry 4th → 429
```

## Verification

- `sl status` shows `features/deals/backend/**` + `frontend/app/deals/**` + `openapi.yaml`, `sl sl` linear on `origin/main` via `66153b`.
- `gh pr view` with base `main`, reviewers `@MadhuriAbnave`.
- Screenshots `artifacts/submit-*.png`.

## Notes

- `jf submit` unsupported (capability submit unsupported) — push via `sl push` + `gh pr create --base main`.
- Out of scope post-MVP: `GET /v1/search`, `learned_ranker`.

