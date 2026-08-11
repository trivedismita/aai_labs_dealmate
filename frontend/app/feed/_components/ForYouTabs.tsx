"use client";

import type { FeedTab, SortBy } from "../_lib/types";

interface ForYouTabsProps {
  active: FeedTab;
  counts: { for_you: number; following: number; saved: number; alerts: number };
  alertsNewCount?: number;
  sortBy: SortBy;
  onTabChange: (tab: FeedTab) => void;
  onSortChange: (sort: SortBy) => void;
}

const TABS: { id: FeedTab; label: string }[] = [
  { id: "for_you", label: "For you" },
  { id: "following", label: "Following" },
  { id: "saved", label: "Saved" },
  { id: "alerts", label: "Alerts" },
];

const SORT_OPTIONS: { value: SortBy; label: string }[] = [
  { value: "relevance", label: "Most relevant" },
  { value: "discount", label: "Highest discount" },
  { value: "priceAsc", label: "Lowest price" },
  { value: "newest", label: "Ending soon" },
];

export function ForYouTabs({
  active,
  counts,
  alertsNewCount = 0,
  sortBy,
  onTabChange,
  onSortChange,
}: ForYouTabsProps) {
  return (
    <div className="mb-5 flex flex-wrap items-center gap-3">
      <div role="tablist" aria-label="Feed tabs" className="flex flex-wrap items-center gap-2">
        {TABS.map((tab) => {
          const isActive = active === tab.id;
          const count = counts[tab.id] ?? 0;
          const isAlerts = tab.id === "alerts";
          return (
            <button
              key={tab.id}
              role="tab"
              aria-selected={isActive}
              onClick={() => onTabChange(tab.id)}
              className={
                isActive
                  ? "relative flex items-center gap-1.5 whitespace-nowrap rounded-full bg-[#111322] px-4 py-[7px] text-[13px] font-semibold text-white shadow-[0_2px_10px_rgba(0,0,0,0.14)]"
                  : "glass glass-edge relative flex items-center gap-1.5 whitespace-nowrap rounded-full px-4 py-[7px] text-[13px] font-medium text-ink"
              }
            >
              {isActive && (
                <span className="h-1.5 w-1.5 rounded-full bg-white" aria-hidden="true" />
              )}
              {tab.label}
              {isAlerts ? (
                <>
                  {count > 0 && <span className={isActive ? "opacity-80" : "text-ink-tertiary"}>• {count}</span>}
                  {alertsNewCount > 0 && (
                    <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white">
                      {alertsNewCount > 9 ? "9+" : alertsNewCount}
                    </span>
                  )}
                </>
              ) : (
                count > 0 && <span className={isActive ? "opacity-80" : "text-ink-tertiary"}>• {count}</span>
              )}
            </button>
          );
        })}
      </div>

      {active !== "alerts" && (
        <div className="ml-auto flex items-center gap-2">
          <select
            aria-label="Sort deals"
            value={sortBy}
            onChange={(e) => onSortChange(e.target.value as SortBy)}
            className="h-8 rounded-full border border-border bg-white px-3 text-[13px] font-medium text-ink outline-none focus:border-fb"
          >
            {SORT_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
      )}
    </div>
  );
}
