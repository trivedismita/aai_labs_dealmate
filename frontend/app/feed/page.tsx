import { fetchFeed, fetchFeedFromApi } from "./_lib/api";
import { mapCanonicalToDealUI } from "./_lib/mappers";
import { FeedClient } from "./_components/FeedClient";
import { ErrorState } from "./_components/FeedStates";
import type { FeedResponse, FeedTab } from "./_lib/types";
import { cookies } from "next/headers";
import { AppHeader } from "../../components/AppHeader";

export const dynamic = "force-dynamic";

const TAB_PARAMS = new Set<FeedTab>(["for_you", "following", "saved", "alerts"]);

export default async function FeedPage({ searchParams }: PageProps<"/feed">) {
  const requestedTab = (await searchParams).tab;
  const initialTab =
    typeof requestedTab === "string" && TAB_PARAMS.has(requestedTab as FeedTab)
      ? (requestedTab as FeedTab)
      : "for_you";

  let feed: FeedResponse | null = null;
  try {
    // Try real API first with forwarded cookies (so taste_vector vs fallback
    // reflects the actual user's onboarding state). Fallback to mock so
    // local dev and TestClient without DB still render.
    const cookieHeader = (await cookies()).toString();
    const apiFeed = await fetchFeedFromApi({ cookieHeader, limit: 1000 });
    feed = apiFeed ?? (await fetchFeed({ limit: 1000 }));
  } catch {
    try {
      feed = await fetchFeed({ limit: 1000 });
    } catch {
      feed = null;
    }
  }

  return (
    <div className="min-h-screen">
      <AppHeader active="feed" />

      <main className="mx-auto w-full max-w-[1440px] px-4 py-5 md:px-6 md:py-6">
        {feed ? (
          <FeedClient
            initialDeals={feed.deals.map(mapCanonicalToDealUI)}
            personalization={feed.personalization}
            needsOnboarding={feed.needs_onboarding}
            initialTab={initialTab}
          />
        ) : (
          <ErrorState />
        )}
      </main>
    </div>
  );
}
