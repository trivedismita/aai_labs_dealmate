export interface TasteProfile {
  email: string;
  displayName: string;
  categories: string[];
  attributes: string[];
  brands: string[];
  merchants: string[];
  priceMin: number;
  priceMax: number;
  budgetPreference: 'budget' | 'mid' | 'premium' | null;
  digestOptIn: boolean;
  timezone: string;
  createdAt: string;
  updatedAt: string;
}

export interface CategoryOption {
  id: string;
  label: string;
}

export interface MerchantOption {
  id: string;
  label: string;
}

export const PROFILE_STORAGE_KEY = 'dealmate.profile.v1';

export const CATEGORY_OPTIONS: CategoryOption[] = [
  { id: 'electronics.tv', label: 'TVs' },
  { id: 'electronics.audio', label: 'Audio' },
  { id: 'gaming.pc', label: 'PC games' },
  { id: 'home.kitchen', label: 'Kitchen' },
  { id: 'home.furniture', label: 'Furniture' },
  { id: 'apparel.shoes', label: 'Shoes' },
  { id: 'outdoors.camping', label: 'Camping' },
  { id: 'travel.luggage', label: 'Luggage' },
];

export const MERCHANT_OPTIONS: MerchantOption[] = [
  { id: 'amazon', label: 'Amazon' },
  { id: 'bestbuy', label: 'Best Buy' },
  { id: 'target', label: 'Target' },
  { id: 'walmart', label: 'Walmart' },
  { id: 'costco', label: 'Costco' },
  { id: 'newegg', label: 'Newegg' },
];

export const ATTRIBUTE_OPTIONS: string[] = [
  'wireless',
  'oled',
  'bluetooth',
  '55-inch',
  '65-inch',
  '4k',
  'cordless',
  'portable',
];

export const BUDGET_OPTIONS: { id: 'budget' | 'mid' | 'premium'; label: string }[] = [
  { id: 'budget', label: 'Budget' },
  { id: 'mid', label: 'Mid' },
  { id: 'premium', label: 'Premium' },
];

export const ALLOWED_CATEGORIES = new Set(CATEGORY_OPTIONS.map((c) => c.id));
export const ALLOWED_MERCHANTS = new Set(MERCHANT_OPTIONS.map((m) => m.id));

// Validation for dynamic taxonomy: accepts any slug matching backend pattern, not just hardcoded fallback
const CATEGORY_SLUG_RE = /^[a-z0-9]+(\.[a-z0-9-]+)?$/;
const GENERIC_SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

export function isValidCategorySlug(slug: string): boolean {
  if (!slug) return false;
  const lowered = slug.toLowerCase();
  if (ALLOWED_CATEGORIES.has(lowered)) return true;
  return CATEGORY_SLUG_RE.test(lowered);
}

export function isValidMerchantId(slug: string): boolean {
  if (!slug) return false;
  const lowered = slug.toLowerCase();
  if (ALLOWED_MERCHANTS.has(lowered)) return true;
  // Allow any reasonable slug for dynamic merchants (external merchants from submit flow)
  return GENERIC_SLUG_RE.test(lowered) || CATEGORY_SLUG_RE.test(lowered) || /^[a-z0-9-]+$/.test(lowered);
}

export function isValidAttributeSlug(slug: string): boolean {
  if (!slug) return false;
  const lowered = slug.toLowerCase().trim();
  if (!lowered) return false;
  // Attributes are single tokens, kebab-case, allow any non-empty reasonable string
  return GENERIC_SLUG_RE.test(lowered) || /^[a-z0-9-_]+$/.test(lowered) || lowered.length <= 80;
}

export function getLocalTimezone() {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || 'America/Los_Angeles';
}

export function buildProfile(partial: Partial<TasteProfile>): TasteProfile {
  const now = new Date().toISOString();
  // Migrate legacy invalid slugs: OLED -> oled (lowercase), organic -> drop (not in taxonomy)
  const rawAttrs = (partial.attributes ?? []).map((s) => s.toLowerCase());
  const attrs = rawAttrs.filter((s) => s !== 'organic');
  return {
    email: partial.email?.trim() ?? '',
    displayName: partial.displayName?.trim() || 'there',
    categories: (partial.categories ?? []).map((s) => s.toLowerCase()),
    attributes: attrs,
    brands: (partial.brands ?? []).map((s) => s.toLowerCase()),
    merchants: (partial.merchants ?? []).map((s) => s.toLowerCase()),
    priceMin: partial.priceMin ?? 0,
    priceMax: partial.priceMax ?? 500,
    budgetPreference: partial.budgetPreference ?? null,
    digestOptIn: partial.digestOptIn ?? true,
    timezone: partial.timezone || getLocalTimezone(),
    createdAt: partial.createdAt ?? now,
    updatedAt: now,
  };
}

export function isProfileComplete(profile: Pick<TasteProfile, 'categories' | 'priceMin' | 'priceMax' | 'merchants'>) {
  const hasValidPrice = profile.priceMax > profile.priceMin && profile.priceMin >= 0 && profile.priceMax <= 100000;
  const hasValidCats = profile.categories.length >= 3 && profile.categories.every((c) => isValidCategorySlug(c));
  const hasValidMerch = (profile as TasteProfile).merchants?.length >= 1 && (profile as TasteProfile).merchants.every((m) => isValidMerchantId(m));
  // Updated to accept dynamic categories from DB (custom.*) and external merchants from submit flow
  // Works both locally (docker postgres) and prod (AWS)
  return hasValidCats && hasValidPrice && hasValidMerch;
}

export function getProfile(): TasteProfile | null {
  if (typeof window === 'undefined') return null;
  const raw = window.localStorage.getItem(PROFILE_STORAGE_KEY);
  if (!raw) return null;
  try {
    return buildProfile(JSON.parse(raw) as Partial<TasteProfile>);
  } catch {
    return null;
  }
}

export function saveProfile(profile: Partial<TasteProfile>) {
  if (typeof window === 'undefined') return buildProfile(profile);
  const existing = getProfile();
  const next = buildProfile({ ...existing, ...profile, createdAt: existing?.createdAt });
  window.localStorage.setItem(PROFILE_STORAGE_KEY, JSON.stringify(next));
  return next;
}

export function getDisplayName() {
  return getProfile()?.displayName || 'there';
}

export function getCsrfToken(): string | null {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
  return match ? decodeURIComponent(match[1]) : null;
}
