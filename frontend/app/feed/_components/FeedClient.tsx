"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { DealUI, FeedTab, Personalization, SortBy, SimilarUser, TaxonomyCategory } from "../_lib/types";
import { fetchFeedFromApi, fetchSavedDeals, recordEvents, fetchSimilarUsers, fetchCollabDeals, fetchTaxonomy } from "../_lib/api";
import { timeGreeting, mapCanonicalToDealUI } from "../_lib/mappers";
import { applyFilters, categoryOptions, DEFAULT_FILTERS } from "../_lib/filters";
import { getSavedOverrides, setSavedOverride, makeEvent } from "../_lib/savedDeals";
import { getDisplayName, saveProfile } from "../../../lib/profile";
import { fetchMe } from "../../../lib/api";
import { DealsGrid } from "./DealsGrid";
import { ForYouTabs } from "./ForYouTabs";
import { OnboardingBanner, EmptyState } from "./FeedStates";
import { AlertsTab } from "./AlertsTab";
import { listAlerts, getLastViewed, listAlertMatches, computeNewCount } from "../_lib/alertsApi";

interface FeedClientProps {
  initialDeals: DealUI[];
  personalization: Personalization;
  needsOnboarding: boolean;
  initialTab?: FeedTab;
  initialCursor?: string | null;
}

export function FeedClient({
  initialDeals,
  personalization,
  needsOnboarding,
  initialTab = "for_you",
  initialCursor = null,
}: FeedClientProps) {
  const router = useRouter();
  const [deals, setDeals] = useState<DealUI[]>(initialDeals);
  // null until GET /v1/deals/saved answers; distinguishes "not loaded" from
  // "loaded and genuinely empty".
  const [savedDeals, setSavedDeals] = useState<DealUI[] | null>(null);
  const [currentPersonalization, setCurrentPersonalization] = useState<Personalization>(personalization);
  const [currentNeedsOnboarding, setCurrentNeedsOnboarding] = useState(needsOnboarding);
  const [tab, setTab] = useState<FeedTab>(initialTab);
  const [cursor, setCursor] = useState<string | null>(initialCursor);
  const [loadingMore, setLoadingMore] = useState(false);
  const [sortBy, setSortBy] = useState<SortBy>("relevance");
  // "" is "All categories". Holds a top-level slug such as "electronics".
  const [category, setCategory] = useState("");
  // Search by deal name keywords — only active on For You tab, debounced backend fetch
  const [searchQuery, setSearchQuery] = useState("");
  const [isSearching, setIsSearching] = useState(false);
  // Labels for the dropdown. Empty until GET /v1/taxonomy answers, and stays
  // empty if it never does — options fall back to slug-derived labels.
  const [taxonomy, setTaxonomy] = useState<TaxonomyCategory[]>([]);
  // Time-of-day greeting is client-local; SSR may differ, suppressed on the h1.
  const [greeting] = useState(() => timeGreeting());
  const [userName, setUserName] = useState("there");
  const [alertsCount, setAlertsCount] = useState(0);
  const [alertsNewCount, setAlertsNewCount] = useState(0);
  const [similarUsers, setSimilarUsers] = useState<SimilarUser[] | null>(null);
  const [collabDealIds, setCollabDealIds] = useState<Set<string> | null>(null);

  // Reusable feed refetch — used on mount, after taste profile changes, and on visibility restore
  const refetchFeed = useCallback(async () => {
    const apiFeed = await fetchFeedFromApi({});
    if (apiFeed) {
      const overrides = getSavedOverrides();
      setDeals(
        apiFeed.deals.map(mapCanonicalToDealUI).map((d) => ({
          ...d,
          isSaved: overrides[d.id] ?? d.isSaved,
        })),
      );
      setCurrentPersonalization(apiFeed.personalization);
      setCurrentNeedsOnboarding(apiFeed.needs_onboarding);
      // Back to page one: a re-rank invalidates any cursor into the old order.
      setCursor(apiFeed.next_cursor ?? null);
      if (apiFeed.similar_users) setSimilarUsers(apiFeed.similar_users);
      if (apiFeed.collab_deals) setCollabDealIds(new Set(apiFeed.collab_deals.map((c) => c.deal_id)));
    }
    // Also refresh collab separately so Following tab stays fresh even when feed collab empty
    const sim = await fetchSimilarUsers(10);
    if (sim) setSimilarUsers(sim);
    const collab = await fetchCollabDeals(20);
    if (collab) setCollabDealIds(new Set(collab.map((c) => c.deal_id)));
  }, []);

  const loadMore = useCallback(async () => {
    if (!cursor || loadingMore) return;
    setLoadingMore(true);
    try {
      const next = await fetchFeedFromApi({
        cursor,
        q: tab === "for_you" ? searchQuery : undefined,
      });
      if (next) {
        const overrides = getSavedOverrides();
        const mapped = next.deals.map(mapCanonicalToDealUI).map((d) => ({
          ...d,
          isSaved: overrides[d.id] ?? d.isSaved,
        }));
        // Guard against a duplicate id slipping in: the cursor is a position in
        // a ranking that is recomputed per request, so a deal can shift across
        // the page boundary between calls.
        setDeals((prev) => {
          const seen = new Set(prev.map((d) => d.id));
          return [...prev, ...mapped.filter((d) => !seen.has(d.id))];
        });
        setCursor(next.next_cursor ?? null);
      } else {
        setCursor(null);
      }
    } finally {
      setLoadingMore(false);
    }
  }, [cursor, loadingMore, tab, searchQuery]);

  // Keep client state in sync when SSR props change (e.g. after router.refresh() / navigation)
  useEffect(() => {
    const overrides = getSavedOverrides();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sync SSR DealUI props to client state after navigation/refresh
    setDeals(initialDeals.map((d) => ({ ...d, isSaved: overrides[d.id] ?? d.isSaved })));
  }, [initialDeals]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sync personalization prop
    setCurrentPersonalization(personalization);
  }, [personalization]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sync needsOnboarding prop
    setCurrentNeedsOnboarding(needsOnboarding);
  }, [needsOnboarding]);

  // Listen for taste profile updates (dispatched by ProfileForm after PUT /v1/users/me/taste)
  useEffect(() => {
    const handler = () => {
      void refetchFeed();
    };
    window.addEventListener("dealmate:taste-updated", handler);
    // Also refetch when tab becomes visible again (user returned from profile tab)
    const onVisibility = () => {
      if (document.visibilityState === "visible") void refetchFeed();
    };
    document.addEventListener("visibilitychange", onVisibility);
    // Deliberately not bound to window focus as well. Focus and
    // visibilitychange both fire on an ordinary tab switch, so the feed was
    // being refetched twice for every alt-tab.
    return () => {
      window.removeEventListener("dealmate:taste-updated", handler);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [refetchFeed]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate client-only localStorage profile after mount
    setUserName(getDisplayName());
    setDeals((prev) => {
      const overrides = getSavedOverrides();
      return prev.map((d) => ({ ...d, isSaved: overrides[d.id] ?? d.isSaved }));
    });
    void refreshAlertsCount();
    // The greeting name comes from localStorage, which is empty on a browser
    // where the session was restored from the cookie alone — "Good afternoon,
    // there" reads as broken. The session knows who this is; ask it.
    void (async () => {
      const me = await fetchMe();
      if (!me) return;
      const name = me.user.display_name || me.user.email.split("@")[0];
      setUserName(name);
      saveProfile({ email: me.user.email, displayName: name });
    })();
    // Re-validate personalization client-side with real API cookies.
    // Server component may have rendered fallback without cookies; client has them.
    void refetchFeed();
  }, [refetchFeed]);

  // Category labels are static reference data — fetched once, never refetched
  // alongside the feed.
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const categories = await fetchTaxonomy();
      if (!cancelled && categories) setTaxonomy(categories);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Debounced backend search on For You tab — keyword search by deal name.
  // Client-side filter via applyFilters gives instant feedback, but backend
  // search ensures deals beyond the loaded page are searchable.
  useEffect(() => {
    if (tab !== "for_you") return;
    const trimmed = searchQuery.trim();

    if (!trimmed) return;

    const handler = setTimeout(() => {
      void (async () => {
        setIsSearching(true);
        try {
          const apiFeed = await fetchFeedFromApi({ q: trimmed, limit: 50 });
          if (apiFeed) {
            const overrides = getSavedOverrides();
            setDeals(
              apiFeed.deals.map(mapCanonicalToDealUI).map((d) => ({
                ...d,
                isSaved: overrides[d.id] ?? d.isSaved,
              })),
            );
            setCursor(apiFeed.next_cursor ?? null);
          }
        } finally {
          setIsSearching(false);
        }
      })();
    }, 350);

    return () => clearTimeout(handler);
  }, [searchQuery, tab]);

  // When clearing search, restore full feed (separate effect to avoid
  // setState directly in the search effect body)
  const prevSearchRef = useRef("");
  useEffect(() => {
    const prev = prevSearchRef.current;
    prevSearchRef.current = searchQuery;
    if (prev.trim() && !searchQuery.trim() && tab === "for_you") {
      void (async () => {
        const apiFeed = await fetchFeedFromApi({ limit: 24 });
        if (apiFeed) {
          const overrides = getSavedOverrides();
          setDeals(
            apiFeed.deals.map(mapCanonicalToDealUI).map((d) => ({
              ...d,
              isSaved: overrides[d.id] ?? d.isSaved,
            })),
          );
          setCursor(apiFeed.next_cursor ?? null);
        }
      })();
    }
  }, [searchQuery, tab]);

  async function refreshAlertsCount() {
    try {
      const rows = await listAlerts();
      const lastViewed = getLastViewed();
      // Parallelize per-alert match fetches – sequential would be 20 * 200ms = 4s blocking
      const matchesArr = await Promise.all(rows.map((r) => listAlertMatches(r.id)));
      const newTotal = matchesArr.reduce(
        (sum, { matches }, i) => sum + computeNewCount(matches, lastViewed[rows[i].id] ?? null),
        0,
      );
      setAlertsCount(rows.length);
      setAlertsNewCount(newTotal);
    } catch {
      // ignore – alerts are optional
    }
  }

  function handleSave(id: string) {
    const current = deals.find((d) => d.id === id)?.isSaved ?? false;
    // The override is written before the request so the card flips instantly
    // and survives a reload even when the user is signed out.
    const nowSaved = setSavedOverride(id, !current);
    setDeals((prev) => prev.map((d) => (d.id === id ? { ...d, isSaved: nowSaved } : d)));
    // Drop the cached saved list so the tab re-reads rather than showing a
    // count that no longer matches what the server holds.
    setSavedDeals(null);
    void recordEvents([makeEvent(id, nowSaved ? "save" : "unsave")]);
  }

  function handleOpen(id: string) {
    void recordEvents([makeEvent(id, "open")]);
    const deal = deals.find((d) => d.id === id);
    if (deal) window.open(deal.url, "_blank", "noopener,noreferrer");
  }

  // Saves older than the loaded page only exist server-side, so the saved tab
  // asks for them rather than filtering what happens to be on screen.
  useEffect(() => {
    if (tab !== "saved") return;
    let cancelled = false;
    void (async () => {
      const wire = await fetchSavedDeals();
      if (cancelled || !wire) return;
      const overrides = getSavedOverrides();
      setSavedDeals(
        wire
          .map(mapCanonicalToDealUI)
          .map((d) => ({ ...d, isSaved: overrides[d.id] ?? true }))
          .filter((d) => d.isSaved),
      );
    })();
    return () => {
      cancelled = true;
    };
  }, [tab]);

  // Which deals the active tab is about, before sort and category are applied.
  // Split out from `visible` so the category dropdown can offer exactly the
  // categories this tab holds rather than the ones that survived its own filter.
  const tabDeals = useMemo(() => {
    if (tab === "saved") {
      return savedDeals ?? deals.filter((d) => d.isSaved);
    }
    if (tab === "following") {
      // People like you: deals saved by similar users (collab) that you haven't hidden
      if (collabDealIds && collabDealIds.size > 0) {
        const collabFiltered = deals.filter((d) => collabDealIds.has(d.id));
        if (collabFiltered.length > 0) return collabFiltered;
      }
      // Fallback: show deals where why_for_you has collab signal (boosted).
      // Empty until the collab fetch completes.
      return deals.filter((d) => d.whyForYou.includes("people like you") || d.whyForYou.includes("Popular with") || d.whyForYou.includes("Saved by"));
    }
    return deals;
  }, [deals, savedDeals, tab, collabDealIds]);

  const categories = useMemo(() => categoryOptions(tabDeals, taxonomy), [tabDeals, taxonomy]);

  // A category picked on one tab may hold nothing on the next, and a refetch can
  // retire it entirely. Ignoring the stale selection rather than clearing it
  // means switching back restores the filter instead of silently losing it.
  const activeCategory = categories.some((c) => c.slug === category) ? category : "";

  const visible = useMemo(
    () =>
      applyFilters(tabDeals, {
        ...DEFAULT_FILTERS,
        q: tab === "for_you" ? searchQuery : "",
        sortBy,
        categories: activeCategory ? [activeCategory] : [],
      }),
    [tabDeals, sortBy, activeCategory, searchQuery, tab],
  );

  const counts = useMemo(
    () => ({
      for_you: deals.length,
      following: collabDealIds?.size ?? similarUsers?.length ?? 0,
      saved: savedDeals?.length ?? deals.filter((d) => d.isSaved).length,
      alerts: alertsCount,
    }),
    [deals, savedDeals, alertsCount, collabDealIds, similarUsers],
  );

  return (
    <>
      {/* Hero: time-aware greeting, two lines, same display font */}
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1
            suppressHydrationWarning
            className="font-display text-[34px] font-bold leading-[0.95] tracking-tight text-ink"
          >
            Good {greeting}, {userName} —
            <br />
            <span className="font-semibold text-ink-secondary">here&apos;s your top deals for today</span>
          </h1>
          <p className="mt-2 max-w-[520px] text-[15px] leading-relaxed text-ink-secondary">
            Curated by your personal agent from 48 sources. No spam, just things you&apos;ve been
            asking about in chat.
          </p>
        </div>
      </div>

      {currentNeedsOnboarding && <OnboardingBanner onAction={() => router.push("/onboarding")} />}

      {/* Filter bar below hero – includes search box on For You (right side) */}
      <ForYouTabs
        active={tab}
        counts={counts}
        alertsNewCount={alertsNewCount}
        sortBy={sortBy}
        categories={categories}
        category={activeCategory}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        onTabChange={(t) => {
          // Clear search when leaving For You so other tabs aren't affected
          if (t !== "for_you" && searchQuery) setSearchQuery("");
          setTab(t);
          if (t === "alerts") void refreshAlertsCount();
        }}
        onSortChange={setSortBy}
        onCategoryChange={setCategory}
      />

      {tab === "alerts" ? (
        <AlertsTab
          onSave={handleSave}
          onOpen={handleOpen}
          onCountsChange={(total, newTotal) => {
            setAlertsCount(total);
            setAlertsNewCount(newTotal);
          }}
        />
      ) : tab === "following" ? (
        <>
          {similarUsers && similarUsers.length > 0 ? (
            <div className="mb-6 glass glass-edge rounded-[20px] p-5">
              <h2 className="text-xs font-bold uppercase tracking-[0.14em] text-ink-tertiary">People like you</h2>
              <p className="mt-2 text-[13px] text-ink-secondary">
                We found {similarUsers.length} users with similar taste (Jaccard on categories/brands/merchants + co-saves). Their saves power your Following feed.
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                {similarUsers.map((u) => (
                  <span key={u.user_id} className="rounded-full border border-border bg-white px-3 py-1 text-xs font-semibold text-ink">
                    {u.display_name} · {(u.similarity * 100).toFixed(0)}% · {u.shared_categories.slice(0,2).join(", ") || u.shared_brands.slice(0,1).join(", ") || "similar taste"} ({u.saved_count} saves)
                  </span>
                ))}
              </div>
            </div>
          ) : (
            <div className="mb-6 rounded-[20px] border border-dashed border-border bg-white/60 p-5 text-center">
              <p className="text-sm text-ink-secondary">No similar users yet — save a few deals to build your taste signal.</p>
            </div>
          )}
          {visible.length === 0 ? (
            // Distinguish "nobody like you saved anything" from "your category
            // filter excluded what they did save" — only the latter is fixable.
            activeCategory ? (
              <EmptyState onAction={() => setCategory("")} />
            ) : (
              <div className="rounded-[20px] border border-border bg-white p-8 text-center">
                <p className="text-sm font-medium text-ink">No collab deals yet.</p>
                <p className="mt-1 text-xs text-ink-tertiary">When people with similar taste save deals, they&apos;ll appear here. Try For You in the meantime.</p>
              </div>
            )
          ) : (
            <DealsGrid deals={visible} onSave={handleSave} onOpen={handleOpen} />
          )}
        </>
      ) : visible.length === 0 ? (
        searchQuery.trim() ? (
          <div className="glass flex flex-col items-center gap-3 rounded-2xl px-6 py-16 text-center">
            <span className="text-4xl" aria-hidden="true">🔍</span>
            <p className="font-display text-lg font-semibold text-ink">No deals found for “{searchQuery.trim()}”</p>
            <p className="max-w-sm text-sm text-ink-secondary">
              Try a different keyword or check for typos. Search looks at deal names.
            </p>
            <button
              onClick={() => {
                setSearchQuery("");
                setCategory("");
              }}
              className="mt-1 rounded-full bg-fb px-4 py-2 text-[13px] font-semibold text-white hover:bg-fb-hover"
            >
              Clear search
            </button>
          </div>
        ) : (
          <EmptyState onAction={activeCategory ? () => setCategory("") : undefined} />
        )
      ) : (
        <>
          {currentPersonalization === "fallback_popular" && !currentNeedsOnboarding && (
            <p className="mb-4 text-[13px] text-ink-secondary">
              Showing popular deals while your taste profile loads.
            </p>
          )}
          {currentPersonalization === "taste_vector_collab" && (
            <p className="mb-4 text-[13px] text-ink-secondary">
              Boosted with <span className="font-semibold text-ink">people like you</span> · {similarUsers?.length ?? 0} similar users, {collabDealIds?.size ?? 0} collab candidates
            </p>
          )}
          {isSearching && tab === "for_you" && (
            <p className="mb-4 text-[13px] text-ink-tertiary animate-pulse">Searching deals for “{searchQuery.trim()}”...</p>
          )}
          <DealsGrid deals={visible} onSave={handleSave} onOpen={handleOpen} />
          {tab === "for_you" && cursor && (
            <div className="mt-6 flex justify-center">
              <button
                onClick={() => void loadMore()}
                disabled={loadingMore || isSearching}
                className="rounded-full border border-border bg-white px-6 py-2.5 text-sm font-semibold text-ink hover:border-fb/40 disabled:opacity-60"
              >
                {loadingMore ? "Loading…" : searchQuery.trim() ? "Show more results" : "Show more deals"}
              </button>
            </div>
          )}
        </>
      )}
    </>
  );
}
