export interface TasteProfile {
  email: string;
  displayName: string;
  categories: string[];
  merchants: string[];
  priceMin: number;
  priceMax: number;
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
  { id: 'electronics.pc-parts', label: 'PC parts' },
  { id: 'home.kitchen', label: 'Kitchen' },
  { id: 'home.furniture', label: 'Furniture' },
  { id: 'fashion.shoes', label: 'Shoes' },
  { id: 'games.pc', label: 'PC games' },
  { id: 'travel.luggage', label: 'Luggage' },
];

export const MERCHANT_OPTIONS: MerchantOption[] = [
  { id: 'amazon', label: 'Amazon' },
  { id: 'best-buy', label: 'Best Buy' },
  { id: 'target', label: 'Target' },
  { id: 'walmart', label: 'Walmart' },
  { id: 'costco', label: 'Costco' },
  { id: 'newegg', label: 'Newegg' },
];

export function getLocalTimezone() {
  return Intl.DateTimeFormat().resolvedOptions().timeZone || 'America/Los_Angeles';
}

export function buildProfile(partial: Partial<TasteProfile>): TasteProfile {
  const now = new Date().toISOString();
  return {
    email: partial.email?.trim() ?? '',
    displayName: partial.displayName?.trim() || 'there',
    categories: partial.categories ?? [],
    merchants: partial.merchants ?? [],
    priceMin: partial.priceMin ?? 0,
    priceMax: partial.priceMax ?? 500,
    digestOptIn: partial.digestOptIn ?? true,
    timezone: partial.timezone || getLocalTimezone(),
    createdAt: partial.createdAt ?? now,
    updatedAt: now,
  };
}

export const ALLOWED_CATEGORIES = new Set(CATEGORY_OPTIONS.map((c) => c.id));
export const ALLOWED_MERCHANTS = new Set(MERCHANT_OPTIONS.map((m) => m.id));

export function getCsrfToken(): string | null {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(/(?:^|;\s*)dealmate_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

export function isProfileComplete(profile: Pick<TasteProfile, 'categories' | 'priceMin' | 'priceMax' | 'merchants'>) {
  const hasValidPrice = profile.priceMax > profile.priceMin && profile.priceMin >= 0 && profile.priceMax <= 100000;
  const hasValidCats = profile.categories.length >= 3 && profile.categories.every((c) => ALLOWED_CATEGORIES.has(c));
  const hasValidMerch = (profile as TasteProfile).merchants?.length >= 1 && (profile as TasteProfile).merchants.every((m) => ALLOWED_MERCHANTS.has(m));
  // 1P hardened: require 3 cats + valid price + 1 merchant (was bypassable OR)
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
