# Alerts contract

Implemented in `features/alerts/backend/`; published in `openapi/openapi.yaml`.

- `POST /v1/alerts/parse` returns parsed intent plus ambiguities and **creates
  nothing** — the user edits the chips first. Unrecognised tokens become
  ambiguities; the model never invents an enum value.
- `POST /v1/alerts` creates, re-validating `parsed` server-side. Max 20 active.
- Every alert carries `scope: "new_deals_only"`. Month 1 matches newly published
  deals; there is no continuous price polling, so the UI must say so.
- Matching is fan-out on publish, deduped by the `(alert_id, deal_id)` primary key.

Digest (§6.7):

- `PUT /v1/users/me/digest` takes an IANA timezone — the digest sends 09:00
  Monday local, which an offset cannot express across daylight saving.
- Unsubscribe is `GET` (landing page, no state change) plus `POST` (performs it,
  no auth, idempotent). A mutating GET would let link prefetchers unsubscribe
  people who never clicked.
- Duplicate-send protection is `UNIQUE (user_id, week_key)` on `digest_sends`.
