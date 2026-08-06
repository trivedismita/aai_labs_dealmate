import type { DealUI, Filters, SortBy } from "./types";

// Pure filtering — unit testable, no side effects.

export function applyFilters(deals: DealUI[], filters: Filters): DealUI[] {
  let out = deals.filter((d) => !d.isHidden);

  if (filters.q.trim()) {
    const q = filters.q.trim().toLowerCase();
    out = out.filter(
      (d) =>
        d.title.toLowerCase().includes(q) ||
        d.merchantName.toLowerCase().includes(q) ||
        d.category.toLowerCase().includes(q) ||
        d.attributes.some((a) => a.toLowerCase().includes(q)),
    );
  }
  if (filters.categories.length) {
    out = out.filter((d) => filters.categories.includes(d.category));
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

export const DEFAULT_FILTERS: Filters = {
  q: "",
  categories: [],
  merchants: [],
  priceMin: null,
  priceMax: null,
  minDiscountPct: null,
  sortBy: "relevance",
};
