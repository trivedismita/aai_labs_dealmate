"use client";

import type {
  AlertRow,
  AlertMatch,
  AlertStatus,
  CanonicalDeal,
  ParseAlertResponse,
  ParsedAlert,
} from "./types";
import { mapCanonicalToDealUI } from "./mappers";
import { buildApiUrl, safeFetch } from "../../../lib/api";

// Alerts boundary — API spec §6.6.
//
// Money is a decimal string on the wire and a number in the UI, so that
// conversion happens here and nowhere else. Everything above this file works in
// `AlertRow`/`ParsedAlert`; everything below it is the wire format.
//
// The one thing still local is the red-dot watermark: the server has no
// per-viewer `has_new`, and "which matches has this person already looked at"
// is genuinely browser state rather than account state.

const LAST_VIEWED = "dealmate.alerts.lastViewed.v1";

interface WireParsed {
  category: string | null;
  attributes: string[];
  max_price: string | null;
  currency: string;
  brand: string | null;
}

interface WireAmbiguity {
  token: string;
  reason: string;
  suggestions: string[];
}

interface WireAlert {
  id: string;
  raw_nl_input: string;
  parsed: WireParsed;
  ambiguities: WireAmbiguity[];
  status: AlertStatus;
  scope: string;
  match_count: number;
  created_at: string;
  updated_at: string;
}

function csrfHeaders(): Record<string, string> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (typeof document !== "undefined") {
    const match = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
    if (match) headers["X-CSRF-Token"] = decodeURIComponent(match[1]);
  }
  return headers;
}

async function call<T>(path: string, init?: RequestInit): Promise<T | null> {
  const res = await safeFetch(buildApiUrl(path), {
    credentials: "include",
    cache: "no-store",
    ...init,
  });
  if (!res) {
    throw new Error("Unable to reach the alerts service — backend may be down.");
  }
  if (!res.ok) {
    // status 0 comes from GlobalFetchHandler synthetic offline response
    if (res.status === 0) {
      throw new Error("Unable to reach the alerts service — backend unreachable.");
    }
    const body = await res.json().catch(() => ({}));
    // Surface the server's own message: "You already have 20 active alerts"
    // is actionable, "request failed" is not.
    throw new Error(body?.error?.message || `Request failed (${res.status})`);
  }
  if (res.status === 204) return null;
  return (await res.json().catch(() => null)) as T;
}

function toParsedAlert(wire: WireParsed): ParsedAlert {
  return {
    category: wire.category,
    attributes: wire.attributes ?? [],
    max_price: wire.max_price != null ? Number(wire.max_price) : null,
    currency: wire.currency ?? null,
    brand: wire.brand ?? null,
  };
}

function toWireParsed(parsed: ParsedAlert): WireParsed {
  return {
    category: parsed.category,
    attributes: parsed.attributes,
    // Decimal string, two places — money is never a float on the wire (§6.0).
    max_price: parsed.max_price != null ? parsed.max_price.toFixed(2) : null,
    currency: "USD",
    brand: parsed.brand ?? null,
  };
}

function toAlertRow(wire: WireAlert): AlertRow {
  const parsed = toParsedAlert(wire.parsed);
  return {
    id: wire.id,
    raw_nl_input: wire.raw_nl_input,
    parsed,
    // A stored alert carries no per-field confidence: its values were resolved
    // to taxonomy slugs before it was saved, so there is nothing left to be
    // unsure about. Reported as certain rather than as a fabricated score.
    confidence: {
      category: parsed.category ? 1 : 0,
      attributes: parsed.attributes.length ? 1 : 0,
      max_price: parsed.max_price != null ? 1 : 0,
      brand: parsed.brand ? 1 : 0,
    },
    ambiguities: (wire.ambiguities ?? []).map((a) => ({
      field: "general" as const,
      snippet: a.token,
      reason: a.reason,
    })),
    status: wire.status,
    scope: wire.scope,
    match_count: wire.match_count,
    created_at: wire.created_at,
    updated_at: wire.updated_at,
    // Filled in by listAlertMatches — the list endpoint returns counts, not cards.
    matches_preview: [],
  };
}

export async function parseAlert(raw: string): Promise<ParseAlertResponse> {
  if (!raw.trim()) {
    return {
      parsed: { category: null, attributes: [], max_price: null, currency: null, brand: null },
      confidence: { category: 0, attributes: 0, max_price: 0, brand: 0 },
      ambiguities: [],
    };
  }
  const wire = await call<{
    parsed: WireParsed;
    confidence: Record<string, number>;
    ambiguities: WireAmbiguity[];
  }>("/v1/alerts/parse", {
    method: "POST",
    headers: csrfHeaders(),
    body: JSON.stringify({ raw_nl_input: raw }),
  });
  if (!wire) throw new Error("Unable to parse that alert.");

  return {
    parsed: toParsedAlert(wire.parsed),
    confidence: {
      category: wire.confidence.category ?? 0,
      attributes: wire.confidence.attributes ?? 0,
      max_price: wire.confidence.max_price ?? 0,
      brand: wire.confidence.brand ?? 0,
    },
    ambiguities: wire.ambiguities.map((a) => ({
      field: "general" as const,
      snippet: a.token,
      reason: a.suggestions.length
        ? `${a.reason} — try ${a.suggestions.join(", ")}`
        : a.reason,
    })),
  };
}

export async function listAlerts(): Promise<AlertRow[]> {
  const wire = await call<{ alerts: WireAlert[] }>("/v1/alerts");
  return (wire?.alerts ?? []).map(toAlertRow);
}

export async function createAlert(raw: string, parsed: ParsedAlert): Promise<AlertRow> {
  const wire = await call<{ alert: WireAlert }>("/v1/alerts", {
    method: "POST",
    headers: csrfHeaders(),
    body: JSON.stringify({ raw_nl_input: raw, parsed: toWireParsed(parsed) }),
  });
  if (!wire) throw new Error("Unable to create that alert.");
  return toAlertRow(wire.alert);
}

export async function updateAlertStatus(id: string, status: AlertStatus): Promise<void> {
  await call(`/v1/alerts/${id}`, {
    method: "PATCH",
    headers: csrfHeaders(),
    body: JSON.stringify({ status }),
  });
}

export async function deleteAlertRow(id: string): Promise<void> {
  await call(`/v1/alerts/${id}`, { method: "DELETE", headers: csrfHeaders() });
}

export async function listAlertMatches(
  id: string,
  cursor?: string | null,
): Promise<{ matches: AlertMatch[]; next_cursor: string | null }> {
  const query = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  const wire = await call<{ deals: CanonicalDeal[]; next_cursor: string | null }>(
    `/v1/alerts/${id}/matches${query}`,
  ).catch(() => null);

  const deals = wire?.deals ?? [];
  return {
    matches: deals.map((deal) => ({
      alert_id: id,
      deal_id: deal.deal_id,
      // The feed projection carries no per-match timestamp. Matches come back
      // newest-first and published_at is the closest honest stand-in.
      matched_at: deal.published_at ?? new Date().toISOString(),
      deal: mapCanonicalToDealUI(deal),
    })),
    next_cursor: wire?.next_cursor ?? null,
  };
}

// Red-dot watermark — client-only, see the note at the top of this file.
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
  } catch {
    // Quota or private mode: the dot stays until reload. Not worth surfacing.
  }
}

export function computeNewCount(matches: AlertMatch[], lastViewedIso: string | null): number {
  if (!lastViewedIso) return matches.length;
  const last = new Date(lastViewedIso).getTime();
  return matches.filter((m) => new Date(m.matched_at).getTime() > last).length;
}
