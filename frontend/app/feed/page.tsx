import { fetchFeed, fetchFeedFromApi } from "./_lib/api";
import { mapCanonicalToDealUI } from "./_lib/mappers";
import { FeedClient } from "./_components/FeedClient";
import { ErrorState } from "./_components/FeedStates";
import type { FeedResponse, FeedTab } from "./_lib/types";
import { cookies } from "next/headers";
import Link from "next/link";
import { UserMenu } from "../../components/UserMenu";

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
      {/* Header: wordmark + nav + avatar (final mock F) */}
      <header className="sticky top-0 z-40 h-14 border-b border-border bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex h-full w-full max-w-[1440px] items-center justify-between px-4 md:px-6">
          <div className="flex items-center gap-8">
            <span className="font-display text-[22px] font-bold tracking-tight">
              <span className="text-fb">deal</span>
              <span className="text-ink">mate</span>
            </span>
            <nav className="hidden items-center gap-1 md:flex" aria-label="Primary">
              <Link
                href="/feed"
                aria-current="page"
                className="rounded-full bg-ink px-3.5 py-1.5 text-sm font-semibold text-white"
              >
                Feed
              </Link>
              <Link
                href="/deals/submit"
                className="rounded-full px-3.5 py-1.5 text-sm font-semibold text-ink-secondary hover:bg-white hover:text-ink"
              >
                Submit
              </Link>
              <Link
                href="/profile"
                className="rounded-full px-3.5 py-1.5 text-sm font-semibold text-ink-secondary hover:bg-white hover:text-ink"
              >
                Profile
              </Link>
            </nav>
          </div>
          <UserMenu />
        </div>
      </header>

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
