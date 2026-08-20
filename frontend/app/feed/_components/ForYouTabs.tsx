"use client";

import type { CategoryFilterOption, FeedTab, SortBy } from "../_lib/types";

interface ForYouTabsProps {
  active: FeedTab;
  counts: { for_you: number; following: number; saved: number; alerts: number };
  alertsNewCount?: number;
  sortBy: SortBy;
  /** Top-level categories present on the active tab, pre-sorted by label. */
  categories: CategoryFilterOption[];
  /** Selected category slug, or "" for all. */
  category: string;
  onTabChange: (tab: FeedTab) => void;
  onSortChange: (sort: SortBy) => void;
  onCategoryChange: (category: string) => void;
  onSubmitClick?: () => void;
}

const ALLOWED_TABS = new Set<FeedTab>(["for_you", "following", "saved", "alerts"]);
const ALLOWED_SORTS = new Set<SortBy>(["relevance", "discount", "priceAsc", "newest"]);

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

function isValidTab(tab: string): tab is FeedTab {
  return ALLOWED_TABS.has(tab as FeedTab);
}
function isValidSort(sort: string): sort is SortBy {
  return ALLOWED_SORTS.has(sort as SortBy);
}

export function ForYouTabs({
  active,
  counts,
  alertsNewCount = 0,
  sortBy,
  categories,
  category,
  onTabChange,
  onSortChange,
  onCategoryChange,
  onSubmitClick,
}: ForYouTabsProps) {
  // Mirrors the sort allowlist: never hand the parent a slug we didn't offer.
  const allowedCategories = new Set(categories.map((c) => c.slug));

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
              onClick={() => {
                if (isValidTab(tab.id)) onTabChange(tab.id);
              }}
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

        {/* Submit — lives in the same tablist, next to Alerts, opens modal */}
        <button
          type="button"
          onClick={() => onSubmitClick?.()}
          aria-label="Submit a deal"
          className="glass glass-edge flex items-center gap-1.5 whitespace-nowrap rounded-full border border-fb/20 bg-fb-light px-4 py-[7px] text-[13px] font-semibold text-fb transition hover:border-fb/40 hover:bg-fb/10"
        >
          <span aria-hidden="true" className="text-[14px] leading-none">+</span>
          Submit
        </button>
      </div>

      {active !== "alerts" && (
        <div className="ml-auto flex items-center gap-2">
          {categories.length > 0 && (
            <select
              aria-label="Filter deals by category"
              value={category}
              onChange={(e) => {
                const val = e.target.value;
                if (val === "" || allowedCategories.has(val)) onCategoryChange(val);
              }}
              className="h-8 max-w-[200px] rounded-full border border-border bg-white px-3 text-[13px] font-medium text-ink outline-none focus:border-fb"
            >
              <option value="">All categories</option>
              {categories.map((c) => (
                <option key={c.slug} value={c.slug}>
                  {c.label} ({c.count})
                </option>
              ))}
            </select>
          )}
          <select
            aria-label="Sort deals"
            value={sortBy}
            onChange={(e) => {
              const val = e.target.value;
              if (isValidSort(val)) onSortChange(val);
            }}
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
