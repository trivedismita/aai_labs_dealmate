import type {
  CategoryFilterOption,
  DealUI,
  Filters,
  SortBy,
  TaxonomyCategory,
} from "./types";

// Pure filtering — unit testable, no side effects.

export function applyFilters(deals: DealUI[], filters: Filters): DealUI[] {
  let out = deals.filter((d) => !d.isHidden);

  if (filters.q.trim()) {
    const keywords = filters.q
      .trim()
      .toLowerCase()
      .split(/\s+/)
      .filter(Boolean);
    if (keywords.length > 0) {
      out = out.filter((d) => {
        const haystack = `${d.title} ${d.merchantName} ${d.category} ${d.attributes.join(" ")}`.toLowerCase();
        // For deal name keyword search, require all keywords in title OR overall haystack
        // Primary: check title contains all keywords (spec: name of the deals)
        const titleLower = d.title.toLowerCase();
        const allInTitle = keywords.every((kw) => titleLower.includes(kw));
        if (allInTitle) return true;
        // Fallback: all keywords somewhere in combined fields (merchant/category/attributes)
        return keywords.every((kw) => haystack.includes(kw));
      });
    }
  }
  if (filters.categories.length) {
    // Entries match a whole subtree, not one exact slug. Ingestion frequently
    // lands a deal on the top-level `electronics` rather than a leaf
    // (features/feed/backend/service.py), so exact equality against
    // "electronics" would drop every `electronics.tv` and vice versa.
    // We match bidirectionally: parent filter matches child deal and child filter matches parent catch-all.
    out = out.filter((d) =>
      filters.categories.some(
        (c) =>
          d.category === c ||
          d.category.startsWith(`${c}.`) ||
          c.startsWith(`${d.category}.`),
      ),
    );
  }
  if (filters.merchants.length) {
    out = out.filter((d) => filters.merchants.includes(d.merchantId));
  }
  if (filters.priceMin != null) {
    out = out.filter((d) => Number(d.price) >= filters.priceMin!);
  }
  if (filters.priceMax != null) {
    out = out.filter((d) => Number(d.price) <= filters.priceMax!);
  }
  if (filters.minDiscountPct != null) {
    out = out.filter((d) => (d.discountPct ?? 0) >= filters.minDiscountPct!);
  }

  return sortDeals(out, filters.sortBy);
}

export function sortDeals(deals: DealUI[], sortBy: SortBy): DealUI[] {
  const arr = [...deals];
  switch (sortBy) {
    case "newest":
      return arr.sort(
        (a, b) =>
          new Date(b.publishedAt ?? 0).getTime() -
          new Date(a.publishedAt ?? 0).getTime(),
      );
    case "discount":
      return arr.sort((a, b) => (b.discountPct ?? 0) - (a.discountPct ?? 0));
    case "priceAsc":
      return arr.sort((a, b) => Number(a.price) - Number(b.price));
    case "priceDesc":
      return arr.sort((a, b) => Number(b.price) - Number(a.price));
    case "relevance":
    default:
      return arr;
  }
}

/**
 * The categories worth offering in the filter, labelled from the taxonomy.
 *
 * Two deliberate narrowings:
 *
 * Top-level only. The taxonomy has 22 leaves, but a deal may carry either a
 * leaf or the catch-all parent, so a leaf-level dropdown would split "TV" and
 * "Electronics" into options that each hide half the matches. Rolling up to the
 * 11 parents gives one unambiguous choice per subtree.
 *
 * Present-in-feed only. `applyFilters` runs client-side over the loaded page,
 * so an option for a category with nothing loaded could only ever select an
 * empty grid. Hidden deals are skipped for the same reason — `applyFilters`
 * drops them first, so counting them would overstate every option.
 */
export function categoryOptions(
  deals: DealUI[],
  taxonomy: TaxonomyCategory[],
): CategoryFilterOption[] {
  const labels = new Map(taxonomy.map((c) => [c.slug, c.label]));
  const counts = new Map<string, number>();
  for (const deal of deals) {
    if (deal.isHidden || !deal.category) continue;
    const parent = deal.category.split(".")[0];
    counts.set(parent, (counts.get(parent) ?? 0) + 1);
  }

  return [...counts]
    .map(([slug, count]) => ({
      slug,
      count,
      label: labels.get(slug) ?? humanizeSlug(slug),
    }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

/** Readable stand-in for a slug the taxonomy response didn't cover. */
function humanizeSlug(slug: string): string {
  const words = slug.replace(/-/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export const DEFAULT_FILTERS: Filters = {
  q: "",
  categories: [],
  merchants: [],
  priceMin: null,
  priceMax: null,
  minDiscountPct: null,
  sortBy: "relevance",
};
