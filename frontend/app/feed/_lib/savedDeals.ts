"use client";

import type { EventPayload, EventAction } from "./types";

// Persistence boundary. Today: localStorage + idempotent event ids.
// Later: server-backed viewer state via POST /v1/events.
//
// Stored as an override map ({ dealId: boolean }) so unsaving a deal the
// server had pre-marked as saved actually persists — the wire value is the
// base, the override wins when present.

const KEY = "dealmate.saved-overrides.v1";

export function getSavedOverrides(): Record<string, boolean> {
  if (typeof window === "undefined") return {};
  try {
    const raw = window.localStorage.getItem(KEY);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as Record<string, boolean>)
      : {};
  } catch {
    return {};
  }
}

export function setSavedOverride(id: string, saved: boolean): boolean {
  if (typeof window === "undefined") return saved;
  const map = getSavedOverrides();
  map[id] = saved;
  try {
    window.localStorage.setItem(KEY, JSON.stringify(map));
  } catch {
    // Quota / private-mode write failures: state stays in-memory for the session.
  }
  return saved;
}

export function newClientEventId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `evt_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

export function makeEvent(dealId: string, action: EventAction): EventPayload {
  return {
    deal_id: dealId,
    action,
    client_event_id: newClientEventId(),
    occurred_at: new Date().toISOString(),
  };
}
