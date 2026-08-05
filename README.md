# Dealmate

AI-native personal deal feed — AAI Labs (Batch 4). Dealmate learns what users buy, ranks community-vetted deals to individual taste, and explains every recommendation ("why this deal").

## Timeline

| | |
|---|---|
| Code complete | Aug 24, 2026 |
| EOM demo | Aug 31, 2026 |
| Advisor | Rob McDaniel |

Daily standup: 11:00 AM. Meeting notes live in the progress log (Meetings Notes tab).

## Week 1 tracks

| Track | Owner | Status |
|---|---|---|
| Feed UI (Meta theme) | Katherine Lui | UI doc in progress |
| API schema (canonical deal JSON) | Sainath Aittla | API Design Spec created |
| Profile creation (taste profile + onboarding) | Smita Trivedi | Profile Onboarding Spec created |
| RSS feed ingestion + MVP plan | Madhuri Abnave | Prototype in `ingestion/` |

## Docs

- [MVP Plan](https://docs.google.com/document/d/1bLCX0feAyxXJW6ve4KM9iJyhzvUk7rJjTQrHoHOkwCg/edit) — scope, exit criteria, Week 1 items
- [Progress Log](https://docs.google.com/document/d/1jd85r9C5AJ0I1taYqKVp5eg6dSM-KL5A_9XkNMspfgc/edit) — running log + meeting notes
- [Ingestion Design](https://docs.google.com/document/d/1NpC_NdxxBjRRK1TmJ5KHRLhblB94WkZcWd2OE8jniFA/edit) — RSS format of record
- [GSD project](https://www.internalfb.com/intern/gsd/3196893067184614/) — tasks (milestone: MVP complete Aug 31)
- [FigJam idea jam](https://www.figma.com/board/Z7J7t0BfaiX5nTHHpiZfIw) — team input
- [UI mock](https://pxl.cl/c2wgj) — feed / submit / alerts surfaces
- [Agent Space](https://metamate.internalmeta.com/space/1356691229949825) — shared team knowledge

## MVP scope (behavior level)

Web app only; manual deal submit with AI extraction + side-by-side human correction UI; RSS ingestion; personalized feed (cosine similarity, no learned ranker); vote/save/hide as taste signals; weekly digest stub; email/password auth, no mailbox scopes.

## Ingestion policy (hard rules)

- Public RSS feeds where offered (respect each feed's TTL); affiliate APIs where approved; user-submitted URLs fetched only with explicit user action and consent
- No unauthorized scraping of closed sites; rate limited; robots.txt respected
- Woot: no public feed — user-submitted only

## `ingestion/` — RSS worker prototype

```bash
python3 ingestion/fetch_feed.py                  # all feeds
python3 ingestion/fetch_feed.py slickdeals_frontpage   # one feed
```

Fetches each configured feed and wraps items in the raw-item envelope (see Ingestion Design doc). Verified seed feeds (Aug 3): Slickdeals frontpage (TTL 5m — poll at 300s, ~300–500 uniques/day), TechBargains, Hip2Save, IsThereAnyDeal, r/buildapcsales.

Not yet implemented: dedupe seen-store, conditional fetch (ETag/304), poll scheduler, normalization-queue handoff.
