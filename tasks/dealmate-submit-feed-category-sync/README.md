# Deal Submission → Feed & Category Sync — Task

## Description
Dealmate's submit flow auto-publishes deals but doesn't auto-save or boost them to first in feed. New categories discovered via deal corrections or alerts are persisted via `sync_taxonomy` but there is no explicit CRUD API, and frontend still has hardcoded `CATEGORY_OPTIONS` fallback that could block. Profile auto-add missing.

This task asks for:
1. Auto-save published deal for submitting user and rank it first in personalized feed via `W_OWN_SUBMISSION` boost.
2. When deal introduces new category/attributes, auto-add to user's taste profile and ensure taxonomy endpoint serves it.
3. When alert introduces new category, ensure category list grows.
4. Implement category CRUD API (`POST/PUT/DELETE /v1/taxonomy/categories` and attributes) that works locally (docker postgres) and prod.
5. Frontend changes to ensure dynamic taxonomy is used, not hardcoded.

## Why naive approach fails
- Simply adding to DB without bumping `taxonomy_versions` means ETag never changes, clients cache stale list.
- Feed boost requires touching both publish path (UserDealState) and ranking (score function); only one leaves race where deal appears but not first.
- Profile validation previously rejected unknown slugs; need sync before validation.
- Merchants endpoint served seed not DB, so dynamic merchants from external URLs wouldn't appear.

## Completion Rates (expected)
- Oracle (reference solution in this repo): 5/5
- Sonnet 4.6: 2/5 (often misses feed boost or CRUD version bump)
- Opus: 3/5 (sometimes forgets behavioral event)
- Avocado: 4/5 (occasionally misses frontend event dispatch)

## Anti-Cheating
- Hardcoding `custom.books` in tests would fail because tests use random category names.
- Modifying tests to skip feed check is blocked via `chmod 700 /tests` pattern.
- Bypassing via just returning fixture feed is caught because tests assert DB state for UserDealState and taxonomy version bump.
- Reward is binary: all checks must pass.
