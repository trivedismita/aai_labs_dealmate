import type { FeedResponse, EventPayload } from "./types";
import { MOCK_DEALS } from "./mockDeals";

// Data boundary. Today: mock shaped exactly like GET /v1/feed (API spec §6.4).
// Later: only this file changes to call the real endpoint.

const PAGE_SIZE = 20;

export async function fetchFeed(opts: {
  cursor?: string | null;
  limit?: number;
  simulateFallback?: boolean;
}): Promise<FeedResponse> {
  const { cursor = null, limit = PAGE_SIZE, simulateFallback = false } = opts;

  // Simulate network latency so loading states are visible in dev.
  await new Promise((r) => setTimeout(r, 250));

  const start = cursor ? Number(cursor) : 0;
  const page = MOCK_DEALS.slice(start, start + limit).map((d) =>
    // Spec §F4: on the fallback path, why_for_you is null on every card.
    simulateFallback ? { ...d, why_for_you: null } : d,
  );
  const next = start + limit < MOCK_DEALS.length ? String(start + limit) : null;

  return {
    personalization: simulateFallback ? "fallback_popular" : "taste_vector",
    needs_onboarding: simulateFallback,
    deals: page,
    next_cursor: next,
  };
}

export async function sendEvents(events: EventPayload[]): Promise<{ accepted: number }> {
  // POST /v1/events accepts batches of <= 20. Mock just acknowledges.
  await new Promise((r) => setTimeout(r, 100));
  return { accepted: Math.min(events.length, 20) };
}
