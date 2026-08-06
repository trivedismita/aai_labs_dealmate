# Raw item envelope

RSS ingestion emits raw source items before deal extraction:

- `source`
- `source_type`
- `fetched_at`
- `external_id`
- `url`
- `title`
- `published_at`
- `author`
- `categories`
- `summary_html`
- `content_html`
- `image_url`

## Backend interface

`POST /internal/ingest/rss/{feed_id}/poll` (API spec §6.8, flow §F2) is the entry
point; the response shape is `features/ingestion/backend/schemas.py`.

The poll is a no-op inside the feed's TTL window and returns `polled: false`.
Enforcing the TTL server-side means a misconfigured cron cannot violate the
ingestion policy. Every item a poll sees is accounted for in exactly one counter,
so a feed that quietly stops producing deals shows up as a shift between buckets
rather than as silence.

State lives in `rss_feeds` (url, `ttl_minutes`, ETag, Last-Modified, error
counters) and `rss_seen_guids` (composite PK — re-polling cannot duplicate).
Both are seeded from `features/ingestion/backend/sources/*.yaml` by migration 0003.
