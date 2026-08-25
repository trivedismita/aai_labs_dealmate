import type { FeedResponse, EventPayload, SimilarUser, CollabDeal, TaxonomyCategory } from "./types";
import { MOCK_DEALS } from "./mockDeals";
import { buildApiUrl } from "../../../lib/api";

// Data boundary. Tries real GET /v1/feed first, falls back to mock so
// `TestClient` without DB and local dev without backend still render.

// One screenful and a bit, not the whole catalogue. Requesting everything made
// personalization invisible: ranking changes the *order* of the feed, so a page
// holding all 613 deals shows the same cards to everyone and only the top few
// differ. It also shipped ~1.7 MB of DOM on every load and on every refetch.
export const PAGE_SIZE = 24;

export async function fetchFeed(opts: {
  cursor?: string | null;
  limit?: number;
  simulateFallback?: boolean;
  q?: string | null;
}): Promise<FeedResponse> {
  const { cursor = null, limit = PAGE_SIZE, simulateFallback = false, q = null } = opts;

  // Simulate network latency so loading states are visible in dev.
  await new Promise((r) => setTimeout(r, 250));

  // Filter by keyword search on title when q is provided (mock path) — multi-keyword AND
  let filtered = MOCK_DEALS;
  if (q && q.trim()) {
    const keywords = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (keywords.length > 0) {
      filtered = MOCK_DEALS.filter((d) => {
        const titleLower = d.title.toLowerCase();
        return keywords.every((kw) => titleLower.includes(kw));
      });
    }
  }

  const start = cursor ? Number(cursor) : 0;
  const page = filtered.slice(start, start + limit).map((d) =>
    // Spec §F4: on the fallback path, why_for_you is null on every card.
    simulateFallback ? { ...d, why_for_you: null } : d,
  );
  const next = start + limit < filtered.length ? String(start + limit) : null;

  return {
    personalization: simulateFallback ? "fallback_popular" : "taste_vector",
    needs_onboarding: simulateFallback,
    deals: page,
    next_cursor: next,
  };
}

export async function fetchFeedFromApi(opts: {
  cursor?: string | null;
  limit?: number;
  cookieHeader?: string;
  q?: string | null;
}): Promise<FeedResponse | null> {
  try {
    const params = new URLSearchParams();
    if (opts.cursor) params.set("cursor", opts.cursor);
    if (opts.limit) params.set("limit", String(opts.limit));
    if (opts.q && opts.q.trim()) params.set("q", opts.q.trim());
    const url = buildApiUrl(`/v1/feed${params.toString() ? "?" + params.toString() : ""}`);
    const headers: Record<string, string> = {};
    if (opts.cookieHeader) headers["Cookie"] = opts.cookieHeader;
    const res = await fetch(url, {
      headers,
      credentials: "include",
      cache: "no-store",
    });
    if (!res.ok) {
      // Feed is public - 401 should not happen for anonymous (backend OptionalUser), but if it does, treat as fallback to mock
      return null;
    }
    const data = (await res.json()) as FeedResponse;
    // Basic shape guard: deals must be array
    if (!Array.isArray((data as unknown as { deals: unknown }).deals)) return null;
    return data;
  } catch {
    return null;
  }
}

/**
 * Deals the signed-in user saved — `GET /v1/deals/saved`, feed-shaped.
 *
 * Filtering the loaded page client-side would only ever show saves that happen
 * to be in the current 20 cards, which silently under-reports the moment the
 * user has saved anything older. Returns null when signed out or unreachable so
 * the caller can fall back to the client-side filter.
 */
export async function fetchSavedDeals(): Promise<FeedResponse["deals"] | null> {
  try {
    const res = await fetch(buildApiUrl("/v1/deals/saved?limit=50"), {
      credentials: "include",
      cache: "no-store",
    });
    if (!res.ok) {
      if (res.status === 401 && typeof window !== 'undefined') {
        // Don't redirect immediately for saved - but if user explicitly on saved tab, the main guard via fetchMe will handle
      }
      return null;
    }
    const data = (await res.json()) as { deals?: FeedResponse["deals"] };
    return Array.isArray(data.deals) ? data.deals : null;
  } catch {
    return null;
  }
}

export async function fetchSimilarUsers(limit = 10): Promise<SimilarUser[] | null> {
  try {
    const res = await fetch(buildApiUrl(`/v1/users/me/similar?limit=${limit}`), {
      credentials: "include",
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = (await res.json()) as SimilarUser[];
    return Array.isArray(data) ? data : null;
  } catch {
    return null;
  }
}

export async function fetchCollabDeals(limit = 20): Promise<CollabDeal[] | null> {
  try {
    const res = await fetch(buildApiUrl(`/v1/feed/collab?limit=${limit}`), {
      credentials: "include",
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = (await res.json()) as CollabDeal[];
    return Array.isArray(data) ? data : null;
  } catch {
    return null;
  }
}

/**
 * Category vocabulary for the feed's filter — `GET /v1/taxonomy` (§6.2).
 *
 * Unlike the feed calls this is public and identical for everyone, so it is
 * left cacheable: the endpoint sends `Cache-Control: max-age=3600` and an ETag,
 * and forcing `no-store` here would refetch the same 22 rows on every mount.
 * Returns null when unreachable — the caller falls back to slug-derived labels
 * rather than dropping the filter.
 */
export async function fetchTaxonomy(): Promise<TaxonomyCategory[] | null> {
  try {
    const res = await fetch(buildApiUrl("/v1/taxonomy"), { credentials: "include" });
    if (!res.ok) return null;
    const data = (await res.json()) as { categories?: TaxonomyCategory[] };
    return Array.isArray(data.categories) ? data.categories : null;
  } catch {
    return null;
  }
}

export async function sendEvents(events: EventPayload[]): Promise<{ accepted: number }> {
  // POST /v1/events accepts batches of <= 20. Mock just acknowledges.
  await new Promise((r) => setTimeout(r, 100));
  return { accepted: Math.min(events.length, 20) };
}

/**
 * Record behavioural signals, preferring the real endpoint.
 *
 * Events are fire-and-forget by nature: the UI has already flipped the card
 * optimistically, so a signed-out user or an unreachable API degrades to the
 * local acknowledgement rather than surfacing an error nobody can act on.
 */
export async function recordEvents(events: EventPayload[]): Promise<{ accepted: number }> {
  return (await sendEventsToApi(events)) ?? (await sendEvents(events));
}

export async function sendEventsToApi(events: EventPayload[], cookieHeader?: string): Promise<{ accepted: number } | null> {
  try {
    const url = buildApiUrl("/v1/events");
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (cookieHeader) headers["Cookie"] = cookieHeader;
    // CSRF if available
    if (typeof document !== "undefined") {
      const m = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
      if (m) headers["X-CSRF-Token"] = decodeURIComponent(m[1]);
    }
    const res = await fetch(url, {
      method: "POST",
      headers,
      credentials: "include",
      body: JSON.stringify({ events }),
    });
    if (!res.ok) return null;
    return (await res.json()) as { accepted: number };
  } catch {
    return null;
  }
}
