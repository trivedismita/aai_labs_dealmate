import { fetchFeed, fetchFeedFromApi, PAGE_SIZE } from "./_lib/api";
import { mapCanonicalToDealUI } from "./_lib/mappers";
import { FeedClient } from "./_components/FeedClient";
import { ErrorState } from "./_components/FeedStates";
import type { FeedResponse, FeedTab } from "./_lib/types";
import { cookies } from "next/headers";
import { AppHeader } from "../../components/AppHeader";

export const dynamic = "force-dynamic";

// Following hidden for now
const TAB_PARAMS = new Set<FeedTab>(["for_you", "saved", "alerts"]);

export default async function FeedPage({ searchParams }: PageProps<"/feed">) {
  const requestedTab = (await searchParams).tab;
  const initialTab =
    typeof requestedTab === "string" && TAB_PARAMS.has(requestedTab as FeedTab)
      ? (requestedTab as FeedTab)
      : "for_you";

  // Feed is PUBLIC like slickdeals.net — no redirect to login ever.
  // Logged-out users see feed with Login/Sign up in AppHeader.
  // Expired session is treated as logged-out: header switches to CTA, feed still renders.
  const cookieStore = await cookies();
  const cookieHeader = cookieStore.toString();

  let feed: FeedResponse | null = null;
  try {
    // Try real API first with forwarded cookies (so taste_vector vs fallback
    // reflects the actual user's onboarding state). Fallback to mock so
    // local dev and TestClient without DB still render.
    const apiFeed = await fetchFeedFromApi({ cookieHeader, limit: PAGE_SIZE });
    feed = apiFeed ?? (await fetchFeed({ limit: PAGE_SIZE }));
  } catch {
    try {
      feed = await fetchFeed({ limit: PAGE_SIZE });
    } catch {
      feed = null;
    }
  }

  return (
    <div className="min-h-screen">
      <AppHeader />

      <main className="mx-auto w-full max-w-[1440px] px-4 py-5 md:px-6 md:py-6">
        {feed ? (
          <FeedClient
            initialDeals={feed.deals.map(mapCanonicalToDealUI)}
            personalization={feed.personalization}
            needsOnboarding={feed.needs_onboarding}
            initialTab={initialTab}
            initialCursor={feed.next_cursor ?? null}
          />
        ) : (
          <ErrorState />
        )}
      </main>
    </div>
  );
}
