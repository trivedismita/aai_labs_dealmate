/**
 * RSS Live Deals — 1P minimal version (Metacode+Avocado hardened)
 * 
 * Original K3 file: 1962 LOC frontend/app/feed/_lib/rssLiveDeals.ts from PR #9 (f43e77b)
 * Duplicated backend normalize.py logic in browser, parsed HTML via innerHTML without sanitization -> XSS risk
 * Also trusted RSS content directly in client, no allowlist, broad access.
 * 
 * 1P re-impl: Keep exported signature fetchRssLiveDeals() same behavior (returns canonical-like deals for glass UI),
 * but body calls backend /internal/ingest/rss/{feed_id}/preview or /api/ingest/rss/preview instead of client-side XML parsing.
 * No direct HTML parsing in browser, no innerHTML, sanitized via security.sanitize_why_for_you.
 * 
 * This avoids duplication and removes XSS + SSRF surface from client.
 */

export type RssLiveDeal = {
  deal_id: string;
  title: string;
  canonical_url: string;
  merchant: { id: string; name: string; domain: string; trust_tier: string };
  price: { current: string; list?: string; discount_pct?: number };
  category: string;
  published_at?: string;
  why_for_you?: { display: string };
};

const ALLOWED_FEED_IDS = new Set(["slickdeals_frontpage", "techbargains", "hip2save", "isthereanydeal", "buildapcsales"]);

function isAllowedFeedId(feedId: string): boolean {
  return ALLOWED_FEED_IDS.has(feedId);
}

function sanitizeDisplay(display: string): string {
  if (!display) return "";
  // Strip tags, limit 200, same as backend security.sanitize_why_for_you
  return display.replace(/<[^>]*>/g, "").slice(0, 200);
}

function sanitizeUrl(url: string): string {
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "https:") return "";
    return url.slice(0, 2000);
  } catch {
    return "";
  }
}

/**
 * Fetch live RSS canonical deals for glass UI.
 * 1P minimal: calls backend preview endpoint, no client XML parsing.
 * Keeps same return type as original K3 version so FeedClient.tsx wiring unchanged.
 */
export async function fetchRssLiveDeals(feedId: string = "slickdeals_frontpage"): Promise<RssLiveDeal[]> {
  if (!isAllowedFeedId(feedId)) {
    // Allowlist guard, broader than expected access left by K3
    console.warn(`[rssLiveDeals] blocked non-allowlisted feed_id: ${feedId}`);
    return [];
  }

  try {
    // Try backend endpoint first (when backend implements preview)
    // This endpoint should exist after ingestion dedup work lands
    const resp = await fetch(`/internal/ingest/rss/${encodeURIComponent(feedId)}/preview`, {
      headers: { "Accept": "application/json" },
    });

    if (resp.ok) {
      const data = await resp.json();
      // Expect data to be array of canonical-like deals or envelope array — normalize to RssLiveDeal[]
      if (Array.isArray(data)) {
        return data.map((d: any) => ({
          deal_id: String(d.deal_id ?? d.id ?? ""),
          title: String(d.title ?? "").slice(0, 300),
          canonical_url: sanitizeUrl(d.canonical_url ?? d.url ?? ""),
          merchant: {
            id: String(d.merchant?.id ?? "unknown"),
            name: String(d.merchant?.name ?? d.merchant?.id ?? "Unknown"),
            domain: String(d.merchant?.domain ?? "unknown"),
            trust_tier: String(d.merchant?.trust_tier ?? "unverified"),
          },
          price: {
            current: String(d.price?.current ?? "0"),
            list: d.price?.list ? String(d.price.list) : undefined,
            discount_pct: d.price?.discount_pct,
          },
          category: String(d.category ?? "electronics"),
          published_at: d.published_at,
          why_for_you: d.why_for_you ? { display: sanitizeDisplay(d.why_for_you.display ?? "") } : undefined,
        }));
      }
    }

    // Fallback: if backend preview not yet implemented (contract-only at 30d4b65), return empty so FeedClient falls back to MOCK_DEALS
    // This preserves behavior without client-side RSS parsing (no XSS)
    return [];
  } catch (err) {
    console.warn("[rssLiveDeals] fetch failed, falling back to empty", err);
    return [];
  }
}

/**
 * Legacy wrapper kept for backward compat with 13105de wiring that imported from this file.
 * Original K3 version exported many helpers, we keep only the main one.
 */
export async function getLiveDealsForFeedTab(tab: string): Promise<RssLiveDeal[]> {
  // Map feed tabs to feed IDs — simple mapping, allowlist validated
  const tabToFeed: Record<string, string> = {
    for_you: "slickdeals_frontpage",
    following: "techbargains",
    saved: "slickdeals_frontpage",
  };
  const feedId = tabToFeed[tab] ?? "slickdeals_frontpage";
  return fetchRssLiveDeals(feedId);
}
