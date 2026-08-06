# Deal contract

Canonical deal JSON v1 (API spec §3) is implemented in
`features/deals/backend/schemas.py` and published in `openapi/openapi.yaml`.
That is the source of truth — this note is orientation, not a second copy.

Manual submit sequence:

1. `POST /v1/deals/validate-url` — allowlist regex only, no network fetch.
2. `POST /v1/deals` with an `Idempotency-Key` — 202, extraction runs async.
3. Poll `GET /v1/deals/{id}` — returns per-field confidence, evidence spans, and
   `editable_fields` / `critical_fields` so the correction UI hardcodes neither.
4. `PATCH /v1/deals/{id}` — each changed field writes a `correction_event`.
5. `POST /v1/deals/{id}/publish` — merchant, price and currency must be echoed
   back and must match. Mismatch is 422 `CRITICAL_NOT_CONFIRMED`.

Dedupe is three layers (§3.6): unique `canonical_url`, then the `fingerprint`
index, then `(merchant_id, product_key)` for the price-change case.

This feature also owns the shared vocabulary — `GET /v1/taxonomy` and
`GET /v1/merchants` — because category, attribute, brand and merchant are deal
fields first, and every other surface validates against them. The seed lives in
`features/deals/backend/taxonomy.py`.

Open: the merchant allowlist is a placeholder pending Madhuri's JSON, and the
brand list is a placeholder pending the Day-3 taxonomy review.
