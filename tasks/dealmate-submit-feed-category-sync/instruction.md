# Deal Submission → Feed & Category Sync

## Context
Dealmate is a personal deal feed. Users submit deals via `POST /v1/deals` → extraction poll → publish. The feed is personalized via taste vectors and taxonomy (categories, attributes, brands). Currently:

- When a user submits a deal, it auto-publishes and redirects to `/feed`, but it is **not** auto-saved and not boosted to first position.
- If submitted deal has a new category (e.g. `Books` → `custom.books`) or new attributes, that category should appear in profile/taste creation, but there is no explicit CRUD API for categories, and profile auto-add is missing.
- When user creates an alert for a new category which doesn't exist, that should be added to category list. Currently `sync_taxonomy` handles it internally, but no dedicated endpoint to fetch/add/update categories exists for frontend that works both locally and prod.
- Frontend `lib/profile.ts` has hardcoded `CATEGORY_OPTIONS` fallback; backend already has `GET /v1/taxonomy` but no POST/PUT/DELETE.

## Tasks (must all work locally via docker-compose + prod on AWS)

### 1. Submit → Feed: first preferred deal
- When user publishes a deal (`POST /v1/deals/{id}/publish`), create `user_deal_states` with `saved=True` for the submitting user, and record a behavioral event `save`.
- In feed ranking (`features/feed/backend/service.py`), give **own submitted deals** a strong boost so they appear first. Add constant `W_OWN_SUBMISSION = 10.0` and if `deal.submitted_by_user_id == user.id`, add to score.
- Frontend `FeedClient` should detect newly published deal? But backend boost is primary. Ensure after publish, `GET /v1/feed` returns user's own deal first.
- Also ensure `publish_deal` in `features/deals/backend/api/v1/deals.py` creates `UserDealState` and `BehavioralEvent`.

### 2. New category from deal → taste profile
- When a deal is submitted with a new category or attributes (via correction or extraction), ensure that category is:
  - Persisted via `sync_taxonomy` (already done in `_apply_extraction` and `_collect_corrections` and `publish_deal`)
  - Added to submitting user's taste profile automatically if they have one: append category/attributes to `taste_profiles` and recompute explicit_vector/taste_vector.
- Implement helper `_auto_add_to_taste_profile(db, user_id, category_slug, attributes)` called from `publish_deal`.
- Ensure frontend `ProfileForm` fetches taxonomy from `/v1/taxonomy` and shows dynamic `custom.*` categories (already listens to `dealmate:taxonomy-updated` event). Dispatch that event on publish is already done; verify it remains.

### 3. Alert new category → category list
- When user creates alert `POST /v1/alerts` with new category (e.g. "books", "pets"), `sync_taxonomy` already creates it. Ensure that category appears in `GET /v1/taxonomy` immediately and in profile options.
- No extra change needed beyond ensuring `read_taxonomy` reads enabled categories.

### 4. Category CRUD API (replace hardcoded/mock)
- Currently `GET /v1/taxonomy` exists, `GET /v1/merchants` serves seed. Create explicit CRUD for categories:
  - `GET /v1/taxonomy/categories` → list categories (alias of taxonomy but only categories)
  - `POST /v1/taxonomy/categories` → create new category body `{slug?, label, parent_slug?}`. If slug missing, derive via `category_slug_for`. Normalize. Return 201. Need auth optional? Allow authenticated only or open? For MVP, allow authenticated + CSRF. Create parent if missing (like `custom`).
  - `PUT /v1/taxonomy/categories/{slug}` → update label/enabled/parent. Bump version.
  - `DELETE /v1/taxonomy/categories/{slug}` → soft delete (enabled=False) if leaf, else 400 if has children or is referenced? For simplicity, set enabled=False and bump version.
  - Same for attributes: `POST /v1/taxonomy/attributes` body `{slug?, label, group?}`.
- Ensure these work with DB when `DATABASE_URL` is set (local docker postgres and AWS prod). Fallback to seed_snapshot when DB unreachable still ok for GET.
- Add schemas in `features/deals/backend/schemas.py` if needed.
- Wire new router in `backend/app/main.py` or extend existing taxonomy router.
- Run `python backend/scripts/export_openapi.py` to regenerate spec.
- Frontend: replace reliance on hardcoded `CATEGORY_OPTIONS` fallback with dynamic fetch; but keep fallback for offline. `ProfileForm.tsx` already fetches; ensure merchants also fetch from DB (currently `get_merchants` returns seed, not DB). Change to read from DB.

### 5. Feed first prefer saved
- In `frontend/app/feed/_components/FeedClient.tsx`, after publish redirect, ensure deal appears as saved. Since backend now saves it, `getSavedOverrides` merging will show saved. Also consider adding query param `?just_submitted=<deal_id>` to highlight.
- For submit page `frontend/app/deals/submit/page.tsx`, after publish, dispatch `dealmate:feed-updated` and store deal id in localStorage to allow FeedClient to prioritize.

## Files expected to change
- `features/deals/backend/api/v1/taxonomy.py` → add CRUD endpoints
- `features/deals/backend/api/v1/deals.py` → auto-save + auto-add to taste profile on publish
- `features/feed/backend/service.py` → own-submission boost
- `features/feed/backend/models.py` → check if need import
- `features/profile/backend/models.py` or `api/v1/taste.py` → helper for auto-add
- `frontend/lib/profile.ts` → maybe enlarge fallback or remove hardcoded restriction
- `frontend/app/profile/_components/ProfileForm.tsx` → ensure loads taxonomy version changes
- `frontend/app/feed/_components/FeedClient.tsx` → first prefer logic if needed
- `backend/app/main.py` → router wiring (if new router file, use same)
- `openapi/openapi.yaml` → regenerate

## Validation
```bash
# backend
pytest backend/tests -q
python backend/scripts/export_openapi.py --check

# local e2e with docker
docker compose up -d db
DEALMATE_TEST_DATABASE_URL=... pytest -q (or manual)
./scripts/dev.sh backend & ./scripts/dev.sh frontend &

# manual curl
# 1. Submit deal with new category "Books"
curl -X POST http://localhost:8000/v1/deals -H "Idempotency-Key: $(uuidgen)" -H "Content-Type: application/json" -d '{"url":"https://www.amazon.com/dp/B0CXL4LG65"}'
# poll GET /v1/deals/{id}
# PATCH category to "Books"
curl -X PATCH ... -H "If-Unmodified-Since: ..." -d '{"category":"Books"}'
# publish
curl -X POST http://localhost:8000/v1/deals/{id}/publish -d '{"confirmed":{...}}'
# check taxonomy includes custom.books
curl http://localhost:8000/v1/taxonomy | jq .categories | grep books
# check feed first item is own deal
curl http://localhost:8000/v1/feed -H "Cookie: dealmate_session=..." | jq .deals[0].deal_id
# check taste profile includes custom.books if user had profile
curl http://localhost:8000/v1/users/me/taste -H "Cookie: ..."
# 2. Create alert with new category
curl -X POST http://localhost:8000/v1/alerts/parse -d '{"raw_nl_input":"pet food under $50"}'
curl -X POST http://localhost:8000/v1/alerts -d '{"raw_nl_input":"pet food under $50","parsed":{"category":"pets.food",...}}'
curl http://localhost:8000/v1/taxonomy | jq ... pets

# frontend
npm --prefix frontend run build
```

## Success Criteria
- New deal appears in feed immediately after submit/publish and is saved + first (boosted).
- New category from deal appears in `/v1/taxonomy` and in profile/taste creation options without code change.
- New category from alert appears in category list.
- Category CRUD works locally (docker postgres) and prod (AWS, same code path using `read_taxonomy`/`sync_taxonomy`).
- No hardcoded category list blocks new categories in profile validation.
