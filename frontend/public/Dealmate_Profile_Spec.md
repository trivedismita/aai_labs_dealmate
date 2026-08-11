# Dealmate — User Profile & Onboarding Spec (MVP Month 1)

**Owner:** Smita Trivedi (trivedismita@meta.com) — Profile creation  
**Status:** Draft for Week 1 review | **Target:** Aug 31, 2026 (MVP)  
**Reviewers:** Sainath Aittla (API schema), Katherine Lui (Feed UI), Madhuri Abnave (Ingestion/Digest), Rob McDaniel  
**Repo:** `aai_labs_dealmate` (ID 1054107510506268) | On-call: `aai_labs_dealmate`  
**Source docs:** [MVP Plan (Month 1)](https://docs.google.com/document/d/1bLCX0feAyxXJW6ve4KM9iJyhzvUk7rJjTQrHoHOkwCg/edit?tab=t.0) | [Progress Log](https://docs.google.com/document/d/1jd85r9C5AJ0I1taYqKVp5eg6dSM-KL5A_9XkNMspfgc/edit)

---

## 1. Summary

Profile + Onboarding is the cold-start input to cosine-similarity ranking. MVP has **no learned ranker** — `taste_vector` derived from explicit onboarding + implicit `vote/save/hide` events is the sole ranking input.

This spec satisfies the **Aug 3 MVP UI Readiness Review P0s**: onboarding/taste editing, `why-for-you` without model jargon, `save/hide` persistence, digest `opt-in/timezone/unsubscribe`, and all loading/empty/error states with responsive + PWA + a11y.

## 2. Goals / Non-Goals

**Goals (MVP):**
- Email/password signup (no Gmail/mailbox scope) + 90s onboarding → non-empty personalized feed immediately
- Editable taste profile: categories / attributes / brands / merchants / price+currency / budget
- Implicit signals: `vote/save/hide/open` logged as behavioral events, nudges `taste_vector`
- NL Alerts with parsed preview (category, attributes, max_price, currency) editable before save; pause/edit/delete
- Weekly digest stub: opt-in, IANA timezone, delivery status, duplicate-send protection, 1-click unsubscribe

**Non-Goals (locked out of MVP, deferred to v1/v1.1):**
- OAuth/Gmail, native mobile, learned ranker / LLM re-rank, price history charts, seller dashboard, user-submitted affiliate links + commission sharing, continuous merchant price monitoring (Month-1 alerts match newly submitted deals only)

## 3. User Stories

1. New user creates account, picks 3+ categories + budget, opts into digest, sees ranked feed with `Why for you: Electronics · Wireless · Under $200`
2. Returning user edits taste chips; next feed fetch reflects change
3. User `save/hide/vote` on any card; feed updates instantly and persists across sessions
4. User types `65-inch OLED under $800` → inspects/edits parsed fields → creates alert → later pauses/deletes it
5. User toggles digest, changes timezone, unsubscribes via token link without login

## 4. Data Model

> Enums (`category`, `attribute`, `brand`, `merchant`, `currency`) MUST match Sainath's canonical deal JSON v1. Versioned for migration.

```
User {
  id: string uuid PK
  email: string unique // RFC5322, lowercased
  password_hash: string // argon2id, never returned
  display_name?: string // 1-50 chars
  created_at: datetime
  onboarding_completed: bool
  onboarding_completed_at?: datetime
}

TasteProfile { // 1:1 User
  user_id: FK -> User.id
  version: int = 1
  categories: string[] enum // >=1 required to complete onboarding
  attributes: string[] enum
  brands: string[] // optional
  merchants: string[] enum // subset of supported-merchant allowlist (Madhuri's registry)
  price_range: { min?: number >=0, max?: number >=0, currency: string ISO4217 } // currency required if any price set
  budget_preference?: "budget" | "mid" | "premium"
  taste_vector?: float[] // server-computed via Kimi K3 embedding, dim TBD, null until onboarding
  updated_at: datetime
}

Alert {
  id: uuid PK
  user_id: FK
  raw_nl_input: string // e.g. "65-inch OLED under $800"
  parsed: { category: string enum, attributes: string[] enum, max_price?: number, currency: string }
  status: "active" | "paused"
  created_at, updated_at: datetime
}

DigestPref {
  user_id: FK PK
  opted_in: bool default false
  timezone: string IANA // e.g. "America/Los_Angeles", auto-detected
  frequency: string = "weekly" // stub only
  last_sent_at?: datetime
  unsubscribe_token: string unique // 32B random, for GET /digest/unsubscribe?token=
}

BehavioralEvent { // append-only
  id: uuid PK
  user_id: FK, deal_id: FK -> Deal.id
  action: "vote" | "save" | "hide" | "open" | "submit-correction"
  created_at: datetime
}
```

Validation: `max >= min` if both set; `merchants` subset of allowlist; `currency` required if `max` set. PII encrypted at rest.

## 5. API Contract

Base: `/v1`, auth = Bearer JWT (httpOnly cookie, 7d). Rate limit `POST /users` 5/min/IP.

```
POST   /v1/users {email, password, display_name?} -> 201 {user}
POST   /v1/auth/login {email, password} -> {token}
POST   /v1/auth/forgot {email} -> 202 // 1h token emailed
POST   /v1/auth/reset {token, password}

GET    /v1/users/me -> {user, taste_profile, digest_pref}
PUT    /v1/users/me {display_name}

GET    /v1/users/me/taste -> {taste_profile}
PUT    /v1/users/me/taste {categories, attributes, brands, merchants, price_range, budget_preference} -> {taste_profile, taste_vector}
POST   /v1/users/me/taste/recompute -> {taste_vector} // also auto on PUT

POST   /v1/alerts {raw_nl_input} -> {parsed_preview} // Kimi K3 parse, editable
POST   /v1/alerts/confirm {raw_nl_input, parsed} -> 201 {alert}
GET    /v1/alerts -> {alerts[]}
PUT    /v1/alerts/{id} {parsed, status} -> {alert}
DELETE /v1/alerts/{id}

POST   /v1/events {deal_id, action} -> 202 // vote/save/hide/open
GET    /v1/feed?cursor=&limit=20 -> {deals[], next_cursor, why_for_you: {matched_categories[], matched_attributes[], budget_match}}
PUT    /v1/users/me/digest {opted_in, timezone} -> {digest_pref}
GET    /v1/digest/unsubscribe?token=... -> 200 // no auth, idempotent
```

All `taste` writes recompute `taste_vector` server-side.

## 6. Onboarding Flow

```
/signup  email + password + confirm -> inline validation (email format, pw 8+ chars, match) -> create
  |
/onboarding Step1: Categories  multi-select chips (from enum) + attributes typeahead -> require >=3 categories OR 1 category+price before Next enabled
  |
Step2: Budget & Merchants  price slider (min/max + currency select) + budget tier + merchant multi-select (allowlist)
  |
Step3: Digest & Preview  opt-in checkbox + timezone auto-detect (editable) -> "Create Taste Profile" -> POST /taste -> vector -> live preview of 3 cards with why-for-you chips
  |
/feed  personalized; if skipped -> empty state "Complete your taste profile to see deals for you" + CTA
```

Wizard state persisted to `localStorage` until account creation — no loss on refresh. Copy: `Improve your feed`, never `SFT/training` per review. Progress bar, back/next, 90s target.

**Decision needed (raise with Rob):** blocking vs skippable onboarding. Spec supports skippable with persistent CTA.

## 7. Profile UI Spec (PWA, responsive, a11y)

**Surfaces:**
- `/signup`, `/login`, `/forgot` — inline validation, loading/success/error, show-password toggle
- `/onboarding` — 3-step wizard, progress bar, visible focus, aria-live on save, keyboard nav
- `/profile` — view/edit chips inline, price slider, merchant multi-select, `Matched to you because...` explanation
- `/profile/alerts` — NL input -> parsed preview (category dropdown, chips, max_price+currency) editable, list with pause/edit/delete, empty: `No alerts yet — try 'laptops under $800'`
- `/profile/settings` — digest toggle, timezone select, delivery status `Last sent: —`, unsubscribe preview, delete account (confirm)

**States for every workflow (P0 cross-cutting):** skeleton/loading, empty, validation, failure+retry, success toast, pagination, no-results. Desktop 2-col, mobile single-col, installable PWA manifest. Keyboard nav, visible focus, semantic labels, `aria-live`.

## 8. Ranking Integration

1. `PUT /taste` -> server embeds `categories+attributes+brands` via Kimi K3 + price/budget features -> `taste_vector`.
2. `GET /feed` does cosine retrieval over deal embeddings (computed at ingestion) top-200 -> top-20 by score (no LLM re-rank in MVP). `why_for_you` = overlap of `taste_profile` vs deal tags, not vector.
3. `POST /events` batched (nightly) to nudge vector: `save/vote +weight`, `hide -weight`; `hide` also filters feed immediately.

Remove `cosine top-200 -> LLM re-rank` copy from UI; keep for arch doc only.

## 9. Digest Stub

Default `opted_in=false`. Weekly job queries `opted_in=true`, builds top-N personal deals (cosine), sends email with duplicate protection (`last_sent_at` + idempotency `user_id+week`). Token link `GET /digest/unsubscribe?token=` sets `opted_in=false` without auth.

## 10. Dependencies

- **Sainath (API schema):** lock enums by Day 2; you version `TasteProfile.version` against it
- **Katherine (Feed UI):** agree `why_for_you` shape + `save/hide` event contract; reuse Meta theme tokens
- **Madhuri (Ingestion):** share supported-merchant allowlist JSON for URL validation + merchant select; clarify digest send job owner
- **Rob:** confirm skippable onboarding + Kimi K3 dim/owner

## 11. Acceptance Criteria

- [ ] Signup + taste profile -> non-empty personalized feed with why-for-you (no model jargon)
- [ ] Currency required if price set; incorrect merchant/price/currency cannot publish without confirm
- [ ] Save/hide updates feed and persists across sessions
- [ ] Alert NL -> editable parsed fields -> create/pause/edit/delete works; note `Month-1 matches newly submitted deals only`
- [ ] Digest opt-in/timezone/unsubscribe works end-to-end
- [ ] All flows responsive + keyboard + focus + semantic labels

## 12. Risks & Mitigations

- Taxonomy drift -> versioned profile, sync Day 2
- Amazon PA-API latency -> mock adapter for demo
- Privacy (no Gmail scope) -> minimal PII, tokenized unsubscribe, encrypted at rest
- Scope creep (search, price history, seller dashboard, affiliate links) -> explicitly out of MVP

## 13. Timeline

- Week 1: This spec review + `dealmate-profile-mock.html` (4 surfaces + all states)
- Week 2: Auth + Taste CRUD + Kimi stub + tests
- Week 3: Alerts + digest pref + feed integration with Katherine
- Week 4: A11y/PWA polish + 200-deal beta -> Code complete Aug 24, Demo Aug 31

## 14. Open Questions

1. Blocking vs skippable onboarding?
2. Kimi K3 vector dim + compute owner?
3. Digest send job owner?
4. Password reset email provider?

---
Next: generate `dealmate-profile-mock.html` implementing this spec for FigJam demo.
