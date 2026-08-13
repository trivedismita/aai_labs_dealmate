"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import type { DealUI, FeedTab, Personalization, SortBy } from "../_lib/types";
import { fetchFeedFromApi, sendEvents } from "../_lib/api";
import { timeGreeting, mapCanonicalToDealUI } from "../_lib/mappers";
import { applyFilters, DEFAULT_FILTERS } from "../_lib/filters";
import { getSavedOverrides, setSavedOverride, makeEvent } from "../_lib/savedDeals";
import { getDisplayName } from "../../../lib/profile";
import { DealsGrid } from "./DealsGrid";
import { ForYouTabs } from "./ForYouTabs";
import { OnboardingBanner, EmptyState } from "./FeedStates";
import { AlertsTab } from "./AlertsTab";
import { listAlerts, getLastViewed, listAlertMatches, computeNewCount } from "../_lib/alertsApi";

interface FeedClientProps {
  initialDeals: DealUI[];
  personalization: Personalization;
  needsOnboarding: boolean;
}

export function FeedClient({ initialDeals, personalization, needsOnboarding }: FeedClientProps) {
  const router = useRouter();
  const [deals, setDeals] = useState<DealUI[]>(initialDeals);
  const [currentPersonalization, setCurrentPersonalization] = useState<Personalization>(personalization);
  const [currentNeedsOnboarding, setCurrentNeedsOnboarding] = useState(needsOnboarding);
  const [tab, setTab] = useState<FeedTab>("for_you");
  const [sortBy, setSortBy] = useState<SortBy>("relevance");
  // Time-of-day greeting is client-local; SSR may differ, suppressed on the h1.
  const [greeting] = useState(() => timeGreeting());
  const [userName, setUserName] = useState("there");
  const [alertsCount, setAlertsCount] = useState(0);
  const [alertsNewCount, setAlertsNewCount] = useState(0);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate client-only localStorage profile after mount
    setUserName(getDisplayName());
    setDeals((prev) => {
      const overrides = getSavedOverrides();
      return prev.map((d) => ({ ...d, isSaved: overrides[d.id] ?? d.isSaved }));
    });
    void refreshAlertsCount();
    // Re-validate personalization client-side with real API cookies.
    // Server component may have rendered fallback without cookies; client has them.
    void (async () => {
      const apiFeed = await fetchFeedFromApi({});
      if (apiFeed) {
        setDeals(apiFeed.deals.map(mapCanonicalToDealUI));
        setCurrentPersonalization(apiFeed.personalization);
        setCurrentNeedsOnboarding(apiFeed.needs_onboarding);
      }
    })();
  }, []);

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
    const nowSaved = setSavedOverride(id, !current);
    setDeals((prev) => prev.map((d) => (d.id === id ? { ...d, isSaved: nowSaved } : d)));
    void sendEvents([makeEvent(id, nowSaved ? "save" : "unsave")]);
  }

  function handleOpen(id: string) {
    void sendEvents([makeEvent(id, "open")]);
    const deal = deals.find((d) => d.id === id);
    if (deal) window.open(deal.url, "_blank", "noopener,noreferrer");
  }

  const visible = useMemo(() => {
    let out = deals;
    if (tab === "saved") out = out.filter((d) => d.isSaved);
    // "following" is a no-op for now: follows arrive with the alerts feature.
    return applyFilters(out, { ...DEFAULT_FILTERS, sortBy });
  }, [deals, tab, sortBy]);

  const counts = useMemo(
    () => ({
      for_you: deals.length,
      following: 0,
      saved: deals.filter((d) => d.isSaved).length,
      alerts: alertsCount,
    }),
    [deals, alertsCount],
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

      {/* Filter bar below hero – now includes Alerts with red dot */}
      <ForYouTabs
        active={tab}
        counts={counts}
        alertsNewCount={alertsNewCount}
        sortBy={sortBy}
        onTabChange={(t) => {
          setTab(t);
          if (t === "alerts") void refreshAlertsCount();
        }}
        onSortChange={setSortBy}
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
      ) : visible.length === 0 ? (
        <EmptyState />
      ) : (
        <>
          {currentPersonalization === "fallback_popular" && !currentNeedsOnboarding && (
            <p className="mb-4 text-[13px] text-ink-secondary">
              Showing popular deals while your taste profile loads.
            </p>
          )}
          <DealsGrid deals={visible} onSave={handleSave} onOpen={handleOpen} />
        </>
      )}
    </>
  );
}
