import type { CanonicalDeal, DealUI } from "./types";

// Canonical deal JSON v1 (API spec §3) -> DealUI.
// Only this file knows wire format: decimal strings, RFC3339, gating rules.

function decodeHtmlEntities(input: string): string {
  if (!input || !input.includes("&")) return input;
  // Fast path for common entities without DOM
  const entities: Record<string, string> = {
    "&quot;": '"',
    "&#34;": '"',
    "&apos;": "'",
    "&#39;": "'",
    "&amp;": "&",
    "&lt;": "<",
    "&gt;": ">",
    "&nbsp;": " ",
  };
  let decoded = input;
  // Decode recursively to handle &amp;quot; -> &quot; -> "
  for (let i = 0; i < 3; i++) {
    let next = decoded;
    // numeric decimal &#123;
    next = next.replace(/&#(\d+);/g, (_m, code: string) => {
      const n = Number(code);
      return Number.isFinite(n) ? String.fromCharCode(n) : _m;
    });
    // numeric hex &#x....
    next = next.replace(/&#x([0-9a-fA-F]+);/g, (_m, hex: string) => {
      const n = parseInt(hex, 16);
      return Number.isFinite(n) ? String.fromCharCode(n) : _m;
    });
    // named
    next = next.replace(/&(quot|apos|amp|lt|gt|nbsp|#34|#39);/g, (m) => entities[m] ?? m);
    if (next === decoded) break;
    decoded = next;
  }
  // If still has entities and we're in browser, use textarea trick for full coverage
  if (decoded.includes("&") && typeof document !== "undefined") {
    try {
      const ta = document.createElement("textarea");
      ta.innerHTML = decoded;
      return ta.value;
    } catch {
      // fallback
    }
  }
  return decoded;
}

export function mapCanonicalToDealUI(d: CanonicalDeal): DealUI {
  // Expiry text computed once at the boundary so SSR and hydration agree.
  const expiryLabel =
    d.show_expiry && d.expires_at ? relativeExpiry(d.expires_at) : null;
  // 1P hardening: sanitize why_for_you display to prevent XSS, strip tags, limit length
  const rawWhy = d.why_for_you?.display ?? "";
  const sanitizedWhy = rawWhy.replace(/<[^>]*>/g, "").slice(0, 200);

  // Validate canonical_url is https and not overly broad (basic SSRF guard for feed)
  let safeUrl = d.canonical_url;
  try {
    const parsed = new URL(safeUrl);
    if (parsed.protocol !== "https:") {
      safeUrl = "";
    }
  } catch {
    safeUrl = "";
  }

  return {
    id: d.deal_id,
    url: safeUrl,
    title: decodeHtmlEntities(d.title).slice(0, 300),
    imageUrl: d.image_url,
    imageWidth: d.image_width,
    imageHeight: d.image_height,
    merchantId: d.merchant.id,
    merchantName: d.merchant.name,
    category: d.category,
    attributes: d.attributes.slice(0, 20),
    price: d.price.current,
    originalPrice: d.price.list,
    discountPct: d.price.discount_pct,
    expiresAt: d.expires_at,
    showExpiry: d.show_expiry,
    expiryLabel,
    isExpired: expiryLabel === "Expired",
    savesCount: d.stats.saves,
    // Spec §F4: why_for_you is null on the fallback path — degrade to empty. Sanitized above.
    whyForYou: sanitizedWhy,
    isSaved: d.viewer_state.saved,
    isHidden: d.viewer_state.hidden,
    publishedAt: d.published_at,
  };
}

// Display-only parse. Never use floats for money logic — wire stays string.
export function displayPrice(decimal: string): string {
  const n = Number(decimal);
  if (!Number.isFinite(n)) return decimal;
  return n % 1 === 0 ? `$${n}` : `$${n.toFixed(2)}`;
}

export function timeGreeting(now: Date = new Date()): string {
  const h = now.getHours();
  if (h >= 5 && h < 12) return "morning";
  if (h >= 12 && h < 17) return "afternoon";
  if (h >= 17 && h < 21) return "evening";
  return "night";
}

export function relativeExpiry(expiresAt: string, now: Date = new Date()): string {
  const ms = new Date(expiresAt).getTime() - now.getTime();
  if (ms <= 0) return "Expired";
  const hours = Math.floor(ms / 3_600_000);
  if (hours < 24) return `Ends in ${hours}h`;
  const days = Math.floor(hours / 24);
  return `${days}d left`;
}
