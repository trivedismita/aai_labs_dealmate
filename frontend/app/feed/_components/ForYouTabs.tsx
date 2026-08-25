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
  /** Search query for deal name keywords — only shown on for_you tab */
  searchQuery?: string;
  onSearchChange?: (q: string) => void;
}

const ALLOWED_TABS = new Set<FeedTab>(["for_you", "saved", "alerts"]);
const ALLOWED_SORTS = new Set<SortBy>(["relevance", "discount", "priceAsc", "newest"]);

// Following tab hidden for now — collab recall needs full hydration (currently filters only current page)
const TABS: { id: FeedTab; label: string }[] = [
  { id: "for_you", label: "For you" },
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
  searchQuery = "",
  onSearchChange,
}: ForYouTabsProps) {
  // Mirrors the sort allowlist: never hand the parent a slug we didn't offer.
  const allowedCategories = new Set(categories.map((c) => c.slug));

  return (
    <div className="mb-5 flex flex-col gap-3">
      {/* Top row: tabs + search on left, categories+sort on right */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="flex flex-wrap items-center gap-2">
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
          </div>

          {/* Search box — aligned left, just right of tabs, only on For You page */}
          {active === "for_you" && onSearchChange && (
            <div className="relative">
              <span
                className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-tertiary"
                aria-hidden="true"
              >
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <circle cx="11" cy="11" r="8" />
                  <path d="m21 21-4.3-4.3" />
                </svg>
              </span>
              <input
                aria-label="Search deals by name"
                type="text"
                value={searchQuery}
                onChange={(e) => onSearchChange(e.target.value)}
                placeholder="Search deals..."
                className="h-8 w-[200px] rounded-full border border-border bg-white pl-8 pr-8 text-[13px] font-medium text-ink placeholder:text-ink-tertiary outline-none focus:border-fb sm:w-[240px]"
              />
              {searchQuery && (
                <button
                  aria-label="Clear search"
                  onClick={() => onSearchChange("")}
                  className="absolute right-2 top-1/2 -translate-y-1/2 rounded-full p-1 text-ink-tertiary hover:bg-black/5 hover:text-ink"
                >
                  <svg
                    width="12"
                    height="12"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="M18 6 6 18" />
                    <path d="m6 6 12 12" />
                  </svg>
                </button>
              )}
            </div>
          )}
        </div>

        {/* Right side: categories + sort kept at far right */}
        {active !== "alerts" && (
          <div className="ml-auto flex items-center gap-2">
            {categories.length > 0 && (
              <div className="relative">
                <select
                  aria-label="Filter deals by category"
                  value={category}
                  onChange={(e) => {
                    const val = e.target.value;
                    if (val === "" || allowedCategories.has(val)) onCategoryChange(val);
                  }}
                  className="h-8 max-w-[200px] appearance-none rounded-full border border-border bg-white pl-3 pr-8 text-[13px] font-medium text-ink outline-none focus:border-fb"
                >
                  <option value="">All categories</option>
                  {categories.map((c) => (
                    <option key={c.slug} value={c.slug}>
                      {c.label} ({c.count})
                    </option>
                  ))}
                </select>
                <span
                  aria-hidden="true"
                  className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-tertiary"
                >
                  <svg
                    width="12"
                    height="12"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="m6 9 6 6 6-6" />
                  </svg>
                </span>
              </div>
            )}
            <div className="relative">
              <select
                aria-label="Sort deals"
                value={sortBy}
                onChange={(e) => {
                  const val = e.target.value;
                  if (isValidSort(val)) onSortChange(val);
                }}
                className="h-8 appearance-none rounded-full border border-border bg-white pl-3 pr-8 text-[13px] font-medium text-ink outline-none focus:border-fb"
              >
                {SORT_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
              <span
                aria-hidden="true"
                className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-tertiary"
              >
                <svg
                  width="12"
                  height="12"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="m6 9 6 6 6-6" />
                </svg>
              </span>
            </div>
          </div>
        )}
      </div>

      {/* Own line: Submit a deal - prominent CTA with + icon */}
      <div className="flex w-full">
        <button
          type="button"
          onClick={() => onSubmitClick?.()}
          aria-label="Submit a deal"
          className="inline-flex items-center gap-2 rounded-full bg-fb px-5 py-2.5 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.22)] transition hover:bg-fb-hover hover:shadow-[0_4px_16px_rgba(8,102,255,0.28)] active:scale-[0.98]"
        >
          <span
            aria-hidden="true"
            className="flex h-5 w-5 items-center justify-center rounded-full bg-white/20"
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M12 5v14" />
              <path d="M5 12h14" />
            </svg>
          </span>
          Submit a deal
        </button>
      </div>
    </div>
  );
}
