# Feed contract

Implemented in `features/feed/backend/schemas.py`; published in
`openapi/openapi.yaml` under `GET /v1/feed` and `POST /v1/events`.

- Personalized path: cosine candidates with deterministic rescoring.
- Fallback path: popular deals, `needs_onboarding: true`, `why_for_you: null` on
  every card. Both paths are non-empty whenever any published deal exists.
- `personalization` is an enum, not a boolean, so v1 can add `learned_ranker`
  without a breaking change.
- Cards carry `why_for_you` (per deal, server-rendered), `show_expiry`
  (server-computed from `expiry_confidence >= 0.7`) and `viewer_state`.

`FeedDeal` is a projection of the canonical deal, importing merchant, price and
stats from `features/deals/backend/schemas.py` so the shapes cannot drift. It is
a superset of the §6.4 example: `stats.hides`, `stats.opens`,
`viewer_state.hidden` and `viewer_state.opened_at` are included because
`frontend/app/feed/_lib/types.ts` reads them and `hidden` is needed to filter.

`price.historic_low` is absent from the feed response — no price history exists
in MVP, and the field being present at all invites a badge we cannot build.

Events: batch up to 20; `client_event_id` is unique per user, so a client retry
collides in the database rather than double-counting.
