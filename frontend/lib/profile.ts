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

// Common IANA timezones for digest scheduling (§6.7). Auto-detect via Intl, fallback to LA.
export const COMMON_TIMEZONES: string[] = [
  'America/Los_Angeles',
  'America/Denver',
  'America/Chicago',
  'America/New_York',
  'America/Anchorage',
  'Pacific/Honolulu',
  'America/Toronto',
  'America/Mexico_City',
  'America/Sao_Paulo',
  'Europe/London',
  'Europe/Paris',
  'Europe/Berlin',
  'Asia/Kolkata',
  'Asia/Dubai',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Asia/Shanghai',
  'Australia/Sydney',
  'Pacific/Auckland',
  'UTC',
];

// Validation patterns — strict enough to catch typos, permissive for dynamic taxonomy (custom.* etc.)
const CATEGORY_SLUG_RE = /^[a-z0-9]+(\.[a-z0-9-]+)?$/;
const GENERIC_SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const ATTRIBUTE_SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function isValidCategorySlug(slug: string): boolean {
  if (!slug) return false;
  const trimmed = slug.toLowerCase().trim();
  if (!trimmed) return false;
  if (trimmed.length > 100) return false;
  // Allow any category (user request) - keep format check lenient, not strict taxonomy
  // Accepts any non-empty string, including free-form like "My Custom Stuff"
  return true;
}

export function isValidMerchantId(slug: string): boolean {
  if (!slug) return false;
  const lowered = slug.toLowerCase().trim();
  if (!lowered) return false;
  if (ALLOWED_MERCHANTS.has(lowered)) return true;
  return GENERIC_SLUG_RE.test(lowered);
}

export function isValidAttributeSlug(slug: string): boolean {
  if (!slug) return false;
  const lowered = slug.toLowerCase().trim();
  if (!lowered) return false;
  if (lowered.length > 80) return false;
  // Strict kebab-case, e.g. wireless, oled, 55-inch, wifi-6, organic (discoverable)
  if (!ATTRIBUTE_SLUG_RE.test(lowered)) return false;
  return true;
}

export function isValidEmail(email: string): boolean {
  if (!email) return false;
  return EMAIL_RE.test(email.trim());
}

export function isValidDisplayName(name: string): boolean {
  if (!name) return true; // optional, defaults to 'there' for backwards compat, but validated when provided
  const trimmed = name.trim();
  if (trimmed === '' || trimmed.toLowerCase() === 'there') return true; // allow empty -> placeholder
  return trimmed.length >= 1 && trimmed.length <= 50;
}

// Validate IANA timezone via Intl if available, else fallback to common list check
export function isValidTimezone(tz: string): boolean {
  if (!tz) return false;
  const trimmed = tz.trim();
  if (!trimmed) return false;
  // Quick path: known common list
  if (COMMON_TIMEZONES.includes(trimmed)) return true;
  try {
    // Intl.supportedValuesOf is more robust when available (Node 18+, modern browsers)
    // but ZoneInfo validation happens server-side too (§6.7 returns 422 INVALID_TIMEZONE)
    Intl.DateTimeFormat(undefined, { timeZone: trimmed });
    return true;
  } catch {
    return false;
  }
}

export function getLocalTimezone() {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return isValidTimezone(tz) ? tz : 'America/Los_Angeles';
  } catch {
    return 'America/Los_Angeles';
  }
}

export function validatePriceRange(min: number, max: number): string | null {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return 'Price must be a valid number.';
  if (min < 0) return 'Minimum price cannot be negative.';
  if (max <= 0) return 'Maximum price must be greater than 0.';
  if (max <= min) return 'Maximum price must be greater than minimum price.';
  if (max > 100000) return 'Maximum price must be $100,000 or less.';
  return null;
}

export function buildProfile(partial: Partial<TasteProfile>): TasteProfile {
  const now = new Date().toISOString();
  // Normalize: lowercase, trim, dedupe, and keep discovered attributes like 'organic'
  const normalizeList = (arr: string[] | undefined) =>
    Array.from(new Set((arr ?? []).map((s) => s.toLowerCase().trim()).filter(Boolean)));

  const categories = normalizeList(partial.categories);
  const attributes = normalizeList(partial.attributes).filter((s) => isValidAttributeSlug(s));
  const brands = normalizeList(partial.brands);
  const merchants = normalizeList(partial.merchants);

  // Clamp price to safe range to avoid UI blow-out, validation will surface errors separately
  const rawMin = partial.priceMin ?? 0;
  const rawMax = partial.priceMax ?? 500;
  const priceMin = Number.isFinite(rawMin) ? rawMin : 0;
  const priceMax = Number.isFinite(rawMax) ? rawMax : 500;

  return {
    email: partial.email?.trim() ?? '',
    displayName: partial.displayName?.trim() || 'there',
    categories,
    attributes,
    brands,
    merchants,
    priceMin,
    priceMax,
    budgetPreference: partial.budgetPreference ?? null,
    // Spec says digest default is opt-out (false). Previous code defaulted true -> fixed.
    digestOptIn: partial.digestOptIn ?? false,
    timezone: partial.timezone && isValidTimezone(partial.timezone) ? partial.timezone : getLocalTimezone(),
    createdAt: partial.createdAt ?? now,
    updatedAt: now,
  };
}

export function isProfileComplete(profile: Pick<TasteProfile, 'categories' | 'priceMin' | 'priceMax' | 'merchants'>) {
  const priceError = validatePriceRange(profile.priceMin, profile.priceMax);
  const hasValidPrice = priceError === null;
  const hasValidCats = profile.categories.length >= 1 && profile.categories.every((c) => isValidCategorySlug(c));
  const hasValidMerch =
    (profile as TasteProfile).merchants?.length >= 1 &&
    (profile as TasteProfile).merchants.every((m) => isValidMerchantId(m));
  // Relaxed: require 1+ category (was 3) per user request
  return hasValidCats && hasValidPrice && hasValidMerch;
}

// Detailed validation for UI error messages — returns map of field -> error
export function validateProfile(profile: TasteProfile): Record<string, string> {
  const errors: Record<string, string> = {};

  if (profile.email && !isValidEmail(profile.email)) {
    errors.email = 'Enter a valid email address.';
  }

  if (!isValidDisplayName(profile.displayName)) {
    errors.displayName = 'Display name must be 1-50 characters.';
  }

  if (profile.categories.length < 1) {
    errors.categories = 'Pick at least 1 category to personalize your feed.';
  } else {
    const invalidCat = profile.categories.find((c) => !isValidCategorySlug(c));
    if (invalidCat) errors.categories = `Invalid category: ${invalidCat}`;
  }

  const priceErr = validatePriceRange(profile.priceMin, profile.priceMax);
  if (priceErr) errors.price = priceErr;

  if (!profile.merchants || profile.merchants.length < 1) {
    errors.merchants = 'Choose at least one store.';
  } else {
    const invalidMerch = profile.merchants.find((m) => !isValidMerchantId(m));
    if (invalidMerch) errors.merchants = `Invalid merchant: ${invalidMerch}`;
  }

  const invalidAttr = profile.attributes.find((a) => !isValidAttributeSlug(a));
  if (invalidAttr) errors.attributes = `Invalid attribute: ${invalidAttr}`;

  if (!isValidTimezone(profile.timezone)) {
    errors.timezone = 'Select a valid IANA timezone.';
  }

  return errors;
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
