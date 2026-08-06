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

export type Personalization = "taste_vector" | "fallback_popular";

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
  // Render verbatim, never derive client-side. Null on the fallback_popular
  // path (spec §F4), so consumers must handle null.
  why_for_you: { display: string } | null;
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
  needs_onboarding: boolean;
  deals: CanonicalDeal[];
  next_cursor: string | null;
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

export type FeedTab = "for_you" | "following" | "saved";

export interface EventPayload {
  deal_id: string;
  action: EventAction;
  client_event_id: string;
  occurred_at: string;
}
