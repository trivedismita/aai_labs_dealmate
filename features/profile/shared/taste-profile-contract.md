# Taste profile contract

Implemented in `features/profile/backend/`; published in `openapi/openapi.yaml`.

- Categories, attributes, brands and merchants come from `GET /v1/taxonomy` and
  `GET /v1/merchants`, never hardcoded in the UI. Unknown slugs are 422.
- `PUT /v1/users/me/taste` is a full replace, not a merge — the onboarding UI
  always sends the complete set, and a merge would make deselecting impossible.
- Price range validates `max >= min`; MVP currency is USD only.
- `taste_vector` and `explicit_vector` are internal and never returned. A null
  taste vector is a normal state (onboarding is skippable) and routes the feed to
  the `fallback_popular` path.
- `POST /v1/users/me/taste/recompute` exists so the behavioural loop is
  demonstrable without waiting for the nightly job.
