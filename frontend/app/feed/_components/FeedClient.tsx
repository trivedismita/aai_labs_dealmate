"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { DealUI, FeedTab, Personalization, SortBy, SimilarUser, TaxonomyCategory } from "../_lib/types";
import { fetchFeedFromApi, fetchSavedDeals, recordEvents, fetchSimilarUsers, fetchCollabDeals, fetchTaxonomy } from "../_lib/api";
import { timeGreeting, mapCanonicalToDealUI } from "../_lib/mappers";
import { applyFilters, categoryOptions, DEFAULT_FILTERS } from "../_lib/filters";
import { getSavedOverrides, setSavedOverride, makeEvent } from "../_lib/savedDeals";
import { getDisplayName, getProfile, saveProfile } from "../../../lib/profile";
import { fetchMe } from "../../../lib/api";
import { DealsGrid } from "./DealsGrid";
import { ForYouTabs } from "./ForYouTabs";
import { OnboardingBanner, EmptyState, SavedEmptyState } from "./FeedStates";
import { AlertsTab } from "./AlertsTab";
import { SubmitDealModal } from "./SubmitDealModal";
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
  const [savedDeals, setSavedDeals] = useState<DealUI[] | null>(null);
  const [currentPersonalization, setCurrentPersonalization] = useState<Personalization>(personalization);
  const [currentNeedsOnboarding, setCurrentNeedsOnboarding] = useState(needsOnboarding);
  const [tab, setTab] = useState<FeedTab>(initialTab);
  const [cursor, setCursor] = useState<string | null>(initialCursor);
  const [loadingMore, setLoadingMore] = useState(false);
  const [sortBy, setSortBy] = useState<SortBy>("relevance");
  const [category, setCategory] = useState(""); // single dropdown selection (further narrow)
  const [profileCategories, setProfileCategories] = useState<string[]>([]); // all categories from taste profile
  // Search by deal name keywords — only active on For You tab, debounced backend fetch
  const [searchQuery, setSearchQuery] = useState("");
  const [isSearching, setIsSearching] = useState(false);
  // Labels for the dropdown. Empty until GET /v1/taxonomy answers, and stays
  // empty if it never does — options fall back to slug-derived labels.
  const [taxonomy, setTaxonomy] = useState<TaxonomyCategory[]>([]);
  const [greeting] = useState(() => timeGreeting());
  const [userName, setUserName] = useState("there");
  const [alertsCount, setAlertsCount] = useState(0);
  const [alertsNewCount, setAlertsNewCount] = useState(0);
  const [similarUsers, setSimilarUsers] = useState<SimilarUser[] | null>(null);
  const [collabDealIds, setCollabDealIds] = useState<Set<string> | null>(null);
  const [submitOpen, setSubmitOpen] = useState(false);

  const refetchFeed = useCallback(async () => {
    // When profile filter active, request larger candidate set so client filter has enough matches.
    // Read from localStorage directly to avoid dep on profileCategories state (prevents infinite loop).
    let needProfile = false;
    try {
      const p = getProfile();
      needProfile = !!(p?.categories && p.categories.length > 0);
    } catch {}
    const apiFeed = await fetchFeedFromApi({ limit: needProfile ? 100 : 24 });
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
      setCursor(apiFeed.next_cursor ?? null);
      if (apiFeed.similar_users) setSimilarUsers(apiFeed.similar_users);
      if (apiFeed.collab_deals) setCollabDealIds(new Set(apiFeed.collab_deals.map((c) => c.deal_id)));
    }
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

  function hasSessionHint(): boolean {
    if (typeof document === 'undefined') return false;
    const hasCsrf = document.cookie.includes('dealmate_csrf=');
    let hasLocalProfile = false;
    try {
      hasLocalProfile = !!window.localStorage.getItem('dealmate.profile.v1');
    } catch {}
    return hasCsrf || hasLocalProfile;
  }

  function handleSessionExpired() {
    // Slickdeals.net behavior: expired session does NOT redirect, just becomes logged-out
    // Clear local hints and notify header to switch to Login/Sign up
    // IMPORTANT: dealmate_session is HttpOnly — JS cannot delete it via document.cookie.
    // We must call logout API so server clears HttpOnly cookie, otherwise we end up with
    // session cookie present but csrf cookie missing → CSRF_FAILED on next mutating request.
    try {
      window.localStorage.removeItem('dealmate.profile.v1');
    } catch {}
    try {
      // Clear readable csrf cookie via JS
      document.cookie = 'dealmate_csrf=; Max-Age=0; Path=/; SameSite=Lax';
      // Also call logout API to clear HttpOnly session cookie server-side
      const m = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
      const csrf = m ? decodeURIComponent(m[1]) : "";
      fetch('http://localhost:8000/v1/auth/logout', {
        method: 'POST',
        credentials: 'include',
        headers: csrf ? { 'X-CSRF-Token': csrf } : {},
      }).catch(() => {});
    } catch {}
    try {
      window.dispatchEvent(new CustomEvent('dealmate:auth-changed'));
    } catch {}
    setUserName(getDisplayName());
  }

  useEffect(() => {
    const tasteHandler = () => {
      try {
        const p = getProfile();
        const cats = (p?.categories ?? []).map((c) => c.toLowerCase().trim()).filter(Boolean);
        if (cats.length) setProfileCategories(cats);
      } catch {}
      void refetchFeed();
    };
    const handler = () => {
      void refetchFeed();
    };
    window.addEventListener("dealmate:taste-updated", tasteHandler);
    window.addEventListener("dealmate:taxonomy-updated", handler);
    window.addEventListener("dealmate:feed-updated", handler);
    const onVisibility = async () => {
      if (document.visibilityState === "visible") {
        // If had previous session but now invalid, treat as logged-out, don't redirect
        if (hasSessionHint()) {
          const me = await fetchMe();
          if (!me) {
            handleSessionExpired();
            return;
          }
        }
        void refetchFeed();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    // Periodic session check every 5 minutes (only if had session) - become logged-out, no redirect
    const interval = setInterval(async () => {
      if (!hasSessionHint()) return;
      const me = await fetchMe();
      if (!me) {
        handleSessionExpired();
      }
    }, 5 * 60 * 1000);
    return () => {
      window.removeEventListener("dealmate:taste-updated", tasteHandler);
      window.removeEventListener("dealmate:taxonomy-updated", handler);
      window.removeEventListener("dealmate:feed-updated", handler);
      document.removeEventListener("visibilitychange", onVisibility);
      clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial client-only hydration from localStorage + profile
    setUserName(getDisplayName());
    setDeals((prev) => {
      const overrides = getSavedOverrides();
      return prev.map((d) => ({ ...d, isSaved: overrides[d.id] ?? d.isSaved }));
    });
    // Load all profile categories and apply as feed filter (user request: feed shows only selected categories)
    try {
      const p = getProfile();
      const cats = (p?.categories ?? []).map((c) => c.toLowerCase().trim()).filter(Boolean);
      if (cats.length > 0) {
        // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate profile categories
        setProfileCategories(cats);
      }
    } catch {}
    void refreshAlertsCount();
    void (async () => {
      const me = await fetchMe();
      if (!me) {
        if (hasSessionHint()) {
          handleSessionExpired();
        }
        return;
      }
      const name = me.user.display_name || me.user.email.split("@")[0];
      setUserName(name);
      saveProfile({ email: me.user.email, displayName: name });
      try {
        const cats = (me.taste_profile as { categories?: string[] })?.categories || [];
        const normalized = cats.map((c) => c.toLowerCase().trim()).filter(Boolean);
        if (normalized.length > 0) {
          const p = getProfile();
          if (!p?.categories?.length) {
            saveProfile({ ...p, categories: normalized } as any);
          }
          // eslint-disable-next-line react-hooks/set-state-in-effect -- sync profile→feed filter
          setProfileCategories((prev) => (prev.length ? prev : normalized));
        }
      } catch {}
    })();
    void refetchFeed();
  }, []);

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
      const matchesArr = await Promise.all(rows.map((r) => listAlertMatches(r.id)));
      const newTotal = matchesArr.reduce(
        (sum, { matches }, i) => sum + computeNewCount(matches, lastViewed[rows[i].id] ?? null),
        0,
      );
      setAlertsCount(rows.length);
      setAlertsNewCount(newTotal);
    } catch {
      // alerts are optional – ignore fetch failures, keep previous count
    }
  }

  function handleSave(id: string) {
    const current = deals.find((d) => d.id === id)?.isSaved ?? false;
    const nowSaved = setSavedOverride(id, !current);
    setDeals((prev) => prev.map((d) => (d.id === id ? { ...d, isSaved: nowSaved } : d)));
    setSavedDeals(null);
    void recordEvents([makeEvent(id, nowSaved ? "save" : "unsave")]);
  }

  function handleOpen(id: string) {
    void recordEvents([makeEvent(id, "open")]);
    const deal = deals.find((d) => d.id === id);
    if (deal) window.open(deal.url, "_blank", "noopener,noreferrer");
  }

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

  const tabDeals = useMemo(() => {
    if (tab === "saved") {
      return savedDeals ?? deals.filter((d) => d.isSaved);
    }
    if (tab === "following") {
      if (collabDealIds && collabDealIds.size > 0) {
        const collabFiltered = deals.filter((d) => collabDealIds.has(d.id));
        if (collabFiltered.length > 0) return collabFiltered;
      }
      return deals.filter((d) => d.whyForYou.includes("people like you") || d.whyForYou.includes("Popular with") || d.whyForYou.includes("Saved by"));
    }
    return deals;
  }, [deals, savedDeals, tab, collabDealIds]);

  // Base feed filtered by profile categories (user request: after selecting profile categories, feed shows only those)
  // Applied only on For You tab — Saved/Following/Alerts have their own semantics.
  const filteredByProfile = useMemo(() => {
    if (tab !== "for_you") return tabDeals;
    if (profileCategories.length === 0) return tabDeals;
    // Use applyFilters for subtree matching (electronics matches electronics.tv etc.)
    return applyFilters(tabDeals, {
      ...DEFAULT_FILTERS,
      categories: profileCategories,
    });
  }, [tabDeals, profileCategories, tab]);

  const categories = useMemo(() => categoryOptions(filteredByProfile, taxonomy), [filteredByProfile, taxonomy]);
  const activeCategory = categories.some((c) => c.slug === category) ? category : "";

  const visible = useMemo(() => {
    // filteredByProfile already enforces profileCategories for For You.
    // Dropdown `activeCategory` further narrows within it; empty = show all profile-matching deals.
    const baseFiltered = applyFilters(filteredByProfile, {
      ...DEFAULT_FILTERS,
      q: tab === "for_you" ? searchQuery : "",
      sortBy,
      categories: activeCategory ? [activeCategory] : [],
    });
    // First prefer: just-published deal pinned first (requirement)
    // Backend already boosts via W_OWN_SUBMISSION, frontend pin ensures instant visibility
    // Merge with search: pin still applies after keyword filtering
    try {
      if (typeof window !== "undefined") {
        const justId = localStorage.getItem("dealmate:just-published");
        const justAt = localStorage.getItem("dealmate:just-published-at");
        const isRecent = justAt ? Date.now() - Number(justAt) < 24 * 60 * 60 * 1000 : true;
        if (justId && isRecent) {
          const idx = baseFiltered.findIndex((d) => d.id === justId);
          if (idx > 0) {
            const copy = [...baseFiltered];
            const [first] = copy.splice(idx, 1);
            copy.unshift(first);
            return copy;
          }
        }
        if (justAt && !isRecent) {
          localStorage.removeItem("dealmate:just-published");
          localStorage.removeItem("dealmate:just-published-at");
        }
      }
    } catch {}
    return baseFiltered;
  }, [filteredByProfile, sortBy, activeCategory, searchQuery, tab]);

  const counts = useMemo(
    () => ({
      // When profile filter active, show filtered count so user sees effect (e.g. 12/613 for their cats)
      for_you: tab === "for_you" && profileCategories.length > 0 ? filteredByProfile.length : deals.length,
      following: collabDealIds?.size ?? similarUsers?.length ?? 0,
      saved: savedDeals?.length ?? deals.filter((d) => d.isSaved).length,
      alerts: alertsCount,
    }),
    [deals, savedDeals, alertsCount, collabDealIds, similarUsers, filteredByProfile, profileCategories, tab],
  );

  return (
    <>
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
            Curated by your personal agent from 48 sources. No spam, just things you&apos;ve been asking about in chat.
          </p>
        </div>
      </div>

      {currentNeedsOnboarding && <OnboardingBanner onAction={() => router.push("/onboarding")} />}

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
        onSubmitClick={() => setSubmitOpen(true)}
      />

      <SubmitDealModal open={submitOpen} onClose={() => setSubmitOpen(false)} onPublished={() => void refetchFeed()} />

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
            activeCategory ? (
              <EmptyState onAction={() => setCategory("")} />
            ) : (
              <div className="rounded-[20px] border border-border bg-white p-8 text-center">
                <p className="text-sm font-medium text-ink">No collab deals yet.</p>
                <p className="mt-1 text-xs text-ink-tertiary">When people with similar taste save deals, they&apos;ll appear here. Try For You in the meantime.</p>
              </div>
            )
          ) : (
            <DealsGrid deals={visible} onSave={handleSave} onOpen={handleOpen} taxonomy={taxonomy} />
          )}
        </>
      ) : visible.length === 0 ? (
        tab === "saved" ? (
          <SavedEmptyState onBrowse={() => setTab("for_you")} />
        ) : searchQuery.trim() ? (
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
        ) : profileCategories.length > 0 && filteredByProfile.length === 0 ? (
          <div className="glass flex flex-col items-center gap-3 rounded-2xl px-6 py-16 text-center">
            <span className="text-4xl" aria-hidden="true">🛍️</span>
            <p className="font-display text-lg font-semibold text-ink">No deals match your profile categories</p>
            <p className="max-w-sm text-sm text-ink-secondary">
              You selected: {profileCategories.join(", ")}. No current deals match. Try adding more categories in your profile or clear the filter.
            </p>
            <div className="mt-2 flex gap-2">
              <button
                onClick={() => setProfileCategories([])}
                className="rounded-full bg-white border border-border px-4 py-2 text-[13px] font-semibold text-ink hover:border-fb/40"
              >
                Show all deals
              </button>
              <button
                onClick={() => router.push("/profile")}
                className="rounded-full bg-fb px-4 py-2 text-[13px] font-semibold text-white hover:bg-fb-hover"
              >
                Edit profile
              </button>
            </div>
          </div>
        ) : (
          <EmptyState onAction={activeCategory ? () => setCategory("") : profileCategories.length ? () => setProfileCategories([]) : undefined} />
        )
      ) : (
        <>
          {tab === "for_you" && profileCategories.length > 0 && (
            <div className="mb-4 flex flex-wrap items-center gap-2 rounded-2xl bg-fb-light px-4 py-2.5">
              <span className="text-xs font-semibold text-fb">Filtered by your profile:</span>
              <div className="flex flex-wrap gap-1.5">
                {profileCategories.map((c) => (
                  <span key={c} className="rounded-full bg-white px-2.5 py-1 text-xs font-medium text-ink border border-fb/20">
                    {c}
                  </span>
                ))}
              </div>
              <button
                onClick={() => {
                  setProfileCategories([]);
                  try {
                    const p = getProfile();
                    if (p) {
                      // keep in memory but clear filter for this session
                      // Don't wipe localStorage — just clear UI filter
                    }
                  } catch {}
                }}
                className="ml-2 text-xs font-semibold text-fb underline hover:text-fb-hover"
              >
                Clear
              </button>
              <span className="text-xs text-ink-tertiary">({filteredByProfile.length} deals)</span>
            </div>
          )}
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
          <DealsGrid deals={visible} onSave={handleSave} onOpen={handleOpen} taxonomy={taxonomy} />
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
