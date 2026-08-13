"use client";

import type {
  AlertRow,
  AlertMatch,
  DealUI,
  ParseAlertResponse,
  ParsedAlert,
} from "./types";
import { MOCK_DEALS } from "./mockDeals";
import { mapCanonicalToDealUI } from "./mappers";

// Alerts boundary — today: deterministic mocks shaped like API spec §6.6.
// Later: only this file changes to call real POST /v1/alerts/parse etc.

const STORAGE = "dealmate.alerts.v1";
const LAST_VIEWED = "dealmate.alerts.lastViewed.v1";

// --- Simple NL parser (mock) ---
// Real parser is LLM + taxonomy lookup. Mock uses keyword rules to return
// spec-shaped {parsed, confidence, ambiguities}.

function mockParse(raw: string): ParseAlertResponse {
  const q = raw.toLowerCase().trim();
  const ambiguities: ParseAlertResponse["ambiguities"] = [];
  let category: string | null = null;
  const attributes: string[] = [];
  let max_price: number | null = null;
  let priceConf = 0.0;

  if (q.includes("nike") || q.includes("air force") || q.includes("af1") || q.includes("shoe") || q.includes("sneaker")) {
    category = "apparel.shoes";
  } else if (q.includes("keyboard")) {
    category = "electronics.keyboard";
  } else if (q.includes("monitor") || q.includes("display")) {
    category = "electronics.monitor";
  } else if (q.includes("headphone") || q.includes("audio") || q.includes("earbud")) {
    category = "electronics.audio";
  } else if (q.length > 0) {
    // unknown category → null, low confidence
  }

  if (q.includes("running") || q.includes("run")) attributes.push("running");
  if (q.includes("wireless")) attributes.push("wireless");
  if (q.includes("mechanical")) attributes.push("mechanical");
  if (q.includes("oled")) attributes.push("oled");

  // Price: extract "under $X", "$X", "under X"
  const priceMatch = q.match(/under\s*\$?\s*(\d+)|^\s*\$?\s*(\d+)\s*$/i) || q.match(/\$?\s*(\d+)\s*(dollars|usd)?\s*$/i);
  if (priceMatch) {
    const rawNum = priceMatch[1] ?? priceMatch[2] ?? priceMatch[3];
    if (rawNum) {
      max_price = Number(rawNum);
      priceConf = 0.9;
    }
  } else if (q.includes("cheap") || q.includes("budget")) {
    max_price = 50;
    priceConf = 0.45;
    ambiguities.push({
      field: "max_price",
      snippet: q.match(/cheap|budget/)?.[0] ?? "cheap",
      reason: "We weren't sure about 'cheap' – did you mean under $50?",
    });
  }

  const catConf = category ? 0.92 : q.length ? 0.35 : 0.0;
  const attrConf = attributes.length ? 0.85 : 0.4;

  const parsed: ParsedAlert = {
    category,
    attributes,
    max_price,
    currency: max_price != null ? "USD" : null,
    brand: q.includes("nike") ? "nike" : q.includes("adidas") ? "adidas" : null,
  };

  return {
    parsed,
    confidence: { category: catConf, attributes: attrConf, max_price: priceConf },
    ambiguities,
  };
}

function readAlerts(): AlertRow[] {
  if (typeof window === "undefined") return [];
  try {
    return JSON.parse(window.localStorage.getItem(STORAGE) ?? "[]");
  } catch {
    return [];
  }
}

function writeAlerts(rows: AlertRow[]) {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(STORAGE, JSON.stringify(rows));
  } catch {}
}

function seedMatches(parsed: ParsedAlert): DealUI[] {
  // Return a few mock deals matching the parsed category/brand/price.
  return MOCK_DEALS.filter((d) => {
    const p = Number(d.price.current);
    if (parsed.max_price != null && p > parsed.max_price) return false;
    if (parsed.category && !d.category.includes(parsed.category.split(".").pop() ?? "")) {
      // loose: allow cross-category for demo, but prefer matching
      // We'll still include if brand matches.
      if (!parsed.brand || !d.merchant.id.includes(parsed.brand)) return false;
    }
    if (parsed.brand && !d.merchant.id.includes(parsed.brand) && !d.title.toLowerCase().includes(parsed.brand)) {
      return false;
    }
    return true;
  })
    .slice(0, 6)
    .map(mapCanonicalToDealUI);
}

export async function parseAlert(raw: string): Promise<ParseAlertResponse> {
  await new Promise((r) => setTimeout(r, 300));
  if (!raw.trim()) {
    return {
      parsed: { category: null, attributes: [], max_price: null, currency: null },
      confidence: { category: 0, attributes: 0, max_price: 0 },
      ambiguities: [],
    };
  }
  return mockParse(raw);
}

export async function listAlerts(): Promise<AlertRow[]> {
  await new Promise((r) => setTimeout(r, 200));
  const rows = readAlerts();
  // Enrich with fresh match counts for demo
  if (rows.length === 0) {
    // Seed 2 alerts for first-time viewing
    const seeded: AlertRow[] = [
      {
        id: "alert_nike_af1",
        raw_nl_input: "Nike air force 1 under $120",
        parsed: { category: "apparel.shoes", attributes: [], max_price: 120, currency: "USD", brand: "nike" },
        confidence: { category: 0.92, attributes: 0.4, max_price: 0.9 },
        ambiguities: [],
        status: "active",
        scope: "new_deals_only",
        match_count: 5,
        created_at: new Date(Date.now() - 86400 * 1000 * 2).toISOString(),
        updated_at: new Date().toISOString(),
        matches_preview: seedMatches({ category: "apparel.shoes", attributes: [], max_price: 120, currency: "USD", brand: "nike" }).slice(0, 3),
      },
      {
        id: "alert_adidas_run",
        raw_nl_input: "adidas running shoes",
        parsed: { category: "apparel.shoes", attributes: ["running"], max_price: null, currency: null, brand: "adidas" },
        confidence: { category: 0.88, attributes: 0.85, max_price: 0 },
        ambiguities: [],
        status: "active",
        scope: "new_deals_only",
        match_count: 3,
        created_at: new Date(Date.now() - 86400 * 1000).toISOString(),
        updated_at: new Date().toISOString(),
        matches_preview: seedMatches({ category: "apparel.shoes", attributes: ["running"], max_price: null, currency: null, brand: "adidas" }).slice(0, 3),
      },
    ];
    writeAlerts(seeded);
    return seeded;
  }
  return rows;
}

export async function createAlert(raw: string, parsed: ParsedAlert): Promise<AlertRow> {
  await new Promise((r) => setTimeout(r, 250));
  const rows = readAlerts();
  if (rows.length >= 20) {
    throw new Error("MAX_ALERTS_REACHED");
  }
  const confidence = { category: parsed.category ? 0.9 : 0.35, attributes: parsed.attributes.length ? 0.8 : 0.4, max_price: parsed.max_price != null ? 0.85 : 0 };
  const newAlert: AlertRow = {
    id: `alert_${Date.now()}`,
    raw_nl_input: raw,
    parsed,
    confidence,
    ambiguities: [],
    status: "active",
    scope: "new_deals_only",
    match_count: 0,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    matches_preview: seedMatches(parsed).slice(0, 3),
  };
  newAlert.match_count = newAlert.matches_preview.length;
  const updated = [newAlert, ...rows];
  writeAlerts(updated);
  return newAlert;
}

export async function updateAlertStatus(id: string, status: "active" | "paused"): Promise<void> {
  const rows = readAlerts();
  const updated = rows.map((r) => (r.id === id ? { ...r, status, updated_at: new Date().toISOString() } : r));
  writeAlerts(updated);
}

export async function deleteAlertRow(id: string): Promise<void> {
  const rows = readAlerts();
  writeAlerts(rows.filter((r) => r.id !== id));
}

export async function listAlertMatches(id: string, cursor?: string | null): Promise<{ matches: AlertMatch[]; next_cursor: null }> {
  void cursor;
  const rows = readAlerts();
  const row = rows.find((r) => r.id === id);
  if (!row) return { matches: [], next_cursor: null };
  const matches: AlertMatch[] = row.matches_preview.map((deal) => ({
    alert_id: id,
    deal_id: deal.id,
    matched_at: new Date(Date.now() - Math.random() * 86400000).toISOString(),
    deal,
  }));
  return { matches, next_cursor: null };
}

// Red dot watermark – client-only until server provides has_new
export function getLastViewed(): Record<string, string> {
  if (typeof window === "undefined") return {};
  try {
    return JSON.parse(window.localStorage.getItem(LAST_VIEWED) ?? "{}");
  } catch {
    return {};
  }
}

export function setLastViewed(alertId: string) {
  if (typeof window === "undefined") return;
  try {
    const map = getLastViewed();
    map[alertId] = new Date().toISOString();
    window.localStorage.setItem(LAST_VIEWED, JSON.stringify(map));
  } catch {}
}

export function computeNewCount(matches: AlertMatch[], lastViewedIso: string | null): number {
  if (!lastViewedIso) return matches.length;
  const last = new Date(lastViewedIso).getTime();
  return matches.filter((m) => new Date(m.matched_at).getTime() > last).length;
}
