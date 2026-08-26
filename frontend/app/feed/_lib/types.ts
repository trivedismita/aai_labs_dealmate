// Wire-facing types mirror the tentative canonical deal JSON v1 from the API
// Design Spec (§3.2). Keep decimal prices as strings here — never floats.

export type DealStatus =
  | "extracting"
  | "needs_review"
  | "published"
  | "rejected"
  | "duplicate"
  | "expired"
  | "failed";

// "similar_users" is the cold-start ranking: no taste profile yet, ordered by
// what people with overlapping saves also saved.
export type Personalization =
  | "taste_vector"
  | "fallback_popular"
  | "taste_vector_collab"
  | "similar_users";

// What the ranking rested on, reported separately from which ranking ran.
// "implicit" means we inferred it from behaviour and the user can still beat it
// by answering onboarding — so the prompt stays, without nagging someone who
// already answered.
export type ProfileType = "explicit" | "implicit" | "none";

export interface SimilarUser {
  user_id: string;
  display_name: string;
  similarity: number;
  shared_categories: string[];
  shared_brands: string[];
  shared_merchants: string[];
  taste_overlap: number;
  behavioral_overlap: number;
  saved_count: number;
}

export interface CollabDeal {
  deal_id: string;
  save_count: number;
  voter_count: number;
  similar_user_ids: string[];
}

export type EventAction =
  | "vote"
  | "save"
  | "unsave"
  | "hide"
  | "unhide"
  | "open";

export interface CanonicalMerchant {
  id: string;
  name: string;
  domain: string;
  trust_tier: "verified" | "known" | "unverified";
}

export interface CanonicalPrice {
  current: string; // decimal string, e.g. "1296.99"
  currency: string; // ISO-4217, MVP USD only
  list: string | null;
  discount_pct: number | null;
  shipping: "free" | "paid" | "unknown";
  coupon_code: string | null;
  historic_low: null; // reserved, always null in MVP
}

export interface CanonicalDeal {
  schema_version: number;
  deal_id: string;
  canonical_url: string;
  status: DealStatus;
  merchant: CanonicalMerchant;
  title: string;
  description: string | null;
  brand: string | null;
  image_url: string | null; // derived from image_key; only this may render
  image_width: number | null;
  image_height: number | null;
  category: string; // slug, e.g. "electronics.tv"
  attributes: string[];
  price: CanonicalPrice;
  availability: "in_stock" | "out_of_stock" | "unknown";
  expires_at: string | null; // RFC3339 Z
  show_expiry: boolean;
  stats: { saves: number; votes: number; hides: number; opens: number };
  // Render verbatim, never derive client-side. Null only when there is nothing
  // true to say — the fallback_popular path with no favourite and no alert
  // match — so consumers must still handle null.
  // Collab extension: similar_save_count + similar_user_names for social proof.
  // Placement extension: saved_pin and matched_alerts explain why a card is at
  // the top of the page. The server already orders on them; these are for
  // display, not for re-sorting client-side.
  why_for_you: {
    display: string;
    similar_save_count?: number;
    similar_user_names?: string[];
    matched_alerts?: string[];
    saved_pin?: boolean;
  } | null;
  viewer_state: {
    saved: boolean;
    voted: boolean;
    hidden: boolean;
    opened_at: string | null;
  };
  published_at: string | null;
}

export interface FeedResponse {
  personalization: Personalization;
  profile_type?: ProfileType;
  signal_count?: number;
  needs_onboarding: boolean;
  deals: CanonicalDeal[];
  next_cursor: string | null;
  similar_users?: SimilarUser[];
  collab_deals?: CollabDeal[];
}

// UI-facing shape. DealCard and grid only ever see DealUI.
export interface DealUI {
  id: string;
  url: string;
  title: string;
  imageUrl: string | null;
  imageWidth: number | null;
  imageHeight: number | null;
  merchantId: string;
  merchantName: string;
  category: string;
  attributes: string[];
  price: string; // display-ready decimal string
  originalPrice: string | null;
  discountPct: number | null;
  expiresAt: string | null;
  showExpiry: boolean;
  // Computed at the boundary (server render time) — never recompute per render
  // client-side, or SSR/hydration timestamps diverge.
  expiryLabel: string | null;
  isExpired: boolean;
  savesCount: number;
  whyForYou: string; // empty string when the wire sends null (fallback path)
  isSaved: boolean;
  isHidden: boolean;
  publishedAt: string | null;
}

// `GET /v1/taxonomy` categories (§3.4) — two levels, `parent` null on the
// top-level rows. Fetched rather than hardcoded so the client never carries its
// own copy of the enum.
export interface TaxonomyCategory {
  slug: string;
  label: string;
  parent: string | null;
}

export type SortBy =
  | "relevance"
  | "newest"
  | "discount"
  | "priceAsc"
  | "priceDesc";

export interface Filters {
  q: string;
  categories: string[];
  merchants: string[];
  priceMin: number | null;
  priceMax: number | null;
  minDiscountPct: number | null;
  sortBy: SortBy;
}

// One entry in the feed's category dropdown. `slug` is a top-level category,
// and `count` is how many deals on the current tab sit under it — a deal on the
// leaf `electronics.tv` counts towards `electronics`.
export interface CategoryFilterOption {
  slug: string;
  label: string;
  count: number;
}

export type FeedTab = "for_you" | "following" | "saved" | "alerts";

// Alerts – mirrors API spec §6.6, DB alerts table §4.7

export type AlertStatus = "active" | "paused";

export interface ParsedAlert {
  category: string | null; // e.g. "apparel.shoes", from taxonomy – null when unknown
  attributes: string[]; // e.g. ["running"], from taxonomy
  max_price: number | null;
  currency: string | null; // ISO-4217, MVP USD only
  brand?: string | null;
}

export interface AlertConfidence {
  category: number; // 0..1
  attributes: number;
  max_price: number;
  brand?: number;
}

export interface AlertAmbiguity {
  field: "category" | "attributes" | "max_price" | "brand" | "general";
  snippet: string; // raw piece user typed
  reason: string; // human-readable, e.g. "We weren't sure about 'cheap'"
}

export interface ParseAlertResponse {
  parsed: ParsedAlert;
  confidence: AlertConfidence;
  ambiguities: AlertAmbiguity[];
}

export interface AlertRow {
  id: string; // uuid
  raw_nl_input: string;
  parsed: ParsedAlert;
  confidence: AlertConfidence;
  ambiguities: AlertAmbiguity[];
  status: AlertStatus;
  scope: string; // default "new_deals_only"
  match_count: number;
  new_count?: number; // client-computed from matched_at vs lastViewed
  created_at: string;
  updated_at: string;
  // Latest matched deals (canonical shape, mapped to DealUI for display)
  matches_preview: DealUI[];
}

export interface AlertMatch {
  alert_id: string;
  deal_id: string;
  matched_at: string;
  deal: DealUI;
}

export interface EventPayload {
  deal_id: string;
  action: EventAction;
  client_event_id: string;
  occurred_at: string;
}
