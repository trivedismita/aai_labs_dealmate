import { fetchFeed, fetchFeedFromApi } from "./_lib/api";
import { mapCanonicalToDealUI } from "./_lib/mappers";
import { FeedClient } from "./_components/FeedClient";
import { ErrorState } from "./_components/FeedStates";
import type { FeedResponse } from "./_lib/types";
import { cookies } from "next/headers";

export const dynamic = "force-dynamic";

export default async function FeedPage() {
  let feed: FeedResponse | null = null;
  try {
    // Try real API first with forwarded cookies (so taste_vector vs fallback
    // reflects the actual user's onboarding state). Fallback to mock so
    // local dev and TestClient without DB still render.
    const cookieHeader = (await cookies()).toString();
    const apiFeed = await fetchFeedFromApi({ cookieHeader });
    feed = apiFeed ?? (await fetchFeed({}));
  } catch {
    try {
      feed = await fetchFeed({});
    } catch {
      feed = null;
    }
  }

  return (
    <div className="min-h-screen">
      {/* Header: wordmark + avatar only (final mock F) */}
      <header className="sticky top-0 z-40 h-14 border-b border-border bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex h-full w-full max-w-[1440px] items-center justify-between px-4 md:px-6">
          <span className="font-display text-[22px] font-bold tracking-tight">
            <span className="text-fb">deal</span>
            <span className="text-ink">mate</span>
          </span>
          <div
            className="flex h-8 w-8 items-center justify-center rounded-full bg-fb-light text-sm font-bold text-fb"
            aria-label="Your account"
          >
            K
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1440px] px-4 py-5 md:px-6 md:py-6">
        {feed ? (
          <FeedClient
            initialDeals={feed.deals.map(mapCanonicalToDealUI)}
            personalization={feed.personalization}
            needsOnboarding={feed.needs_onboarding}
          />
        ) : (
          <ErrorState />
        )}
      </main>
    </div>
  );
}
