'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useEffect, useMemo, useState } from 'react';
import { DealmateWordmark } from '../../../components/DealmateWordmark';
import {
  ATTRIBUTE_OPTIONS,
  BUDGET_OPTIONS,
  CATEGORY_OPTIONS,
  COMMON_TIMEZONES,
  MERCHANT_OPTIONS,
  TasteProfile,
  CategoryOption,
  buildProfile,
  getCsrfToken,
  getLocalTimezone,
  getProfile,
  isProfileComplete,
  isValidEmail,
  isValidTimezone,
  saveProfile,
  validatePriceRange,
  validateProfile,
} from '../../../lib/profile';
import { buildApiUrl, fetchMe, redirectToLogin, safeFetch } from '../../../lib/api';

type Mode = 'onboarding' | 'profile';

interface ProfileFormProps {
  mode: Mode;
}

/** The §6.1 taste profile as it comes off the wire — money is a decimal string. */
interface TasteProfileWire {
  categories?: string[];
  attributes?: string[];
  brands?: string[];
  merchants?: string[];
  price_range?: { min: string | null; max: string | null; currency: string };
  budget_preference?: 'budget' | 'mid' | 'premium' | null;
}

function toggleValue(values: string[], value: string) {
  return values.includes(value) ? values.filter((item) => item !== value) : [...values, value];
}

function toNumber(value: string | null | undefined, fallback: number): number {
  if (value == null) return fallback;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export function dedupeLeavesByLabel(
  leaves: { slug: string; label: string }[],
): { slug: string; label: string }[] {
  // Deduplicate by label (case-insensitive) to avoid showing Health twice
  // when both health.general and health.supplement exist, and Pet Food twice
  // when custom.pets-pet-food and pets.pet-food coexist.
  const seen = new Map<string, { slug: string; label: string }>();
  for (const c of leaves) {
    const key = c.label.trim().toLowerCase();
    if (!key) continue;
    const existing = seen.get(key);
    if (!existing) {
      seen.set(key, c);
    } else {
      const isExistingCustom = existing.slug.startsWith('custom.');
      const isNewCustom = c.slug.startsWith('custom.');
      const isExistingGeneral = existing.slug.endsWith('.general');
      const isNewGeneral = c.slug.endsWith('.general');
      // Always prefer non-custom over custom, regardless of length
      if (isExistingCustom && !isNewCustom) {
        seen.set(key, c);
      } else if (!isExistingCustom && isNewCustom) {
        // keep existing canonical
      } else if (isExistingGeneral && !isNewGeneral) {
        // Prefer specific leaf (supplement) over generic general
        seen.set(key, c);
      } else if (!isExistingGeneral && isNewGeneral) {
        // keep existing specific
      } else if (c.slug.length < existing.slug.length) {
        // For same tier, prefer shorter canonical (pets.pet-food vs custom.pets-pet-food)
        seen.set(key, c);
      }
    }
  }
  return Array.from(seen.values());
}

/**
 * Persist the digest opt-in and timezone (§6.7).
 *
 * Returns a message on failure rather than throwing: the taste profile has
 * already saved by this point, and losing that confirmation because the digest
 * call failed would misreport what actually happened.
 */
async function saveDigestPref(
  csrf: string | null,
  optedIn: boolean,
  timezone: string,
): Promise<string | null> {
  const res = await safeFetch(buildApiUrl('/v1/users/me/digest'), {
    method: 'PUT',
    headers: {
      'Content-Type': 'application/json',
      ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
    },
    credentials: 'include',
    body: JSON.stringify({ opted_in: optedIn, timezone }),
  });
  if (!res) return 'Digest preference not saved — could not reach the service.';
  if (res.ok) return null;
  try {
    const data = await res.json().catch(() => ({}));
    return data?.error?.message || `Digest preference not saved (${res.status}).`;
  } catch {
    return `Digest preference not saved (${res.status}).`;
  }
}

export function ProfileForm({ mode }: ProfileFormProps) {
  const router = useRouter();
  const [profile, setProfile] = useState<TasteProfile>(() => buildProfile({ timezone: 'America/Los_Angeles' }));
  const [step, setStep] = useState(1);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [attrInput, setAttrInput] = useState('');
  const [catInput, setCatInput] = useState('');
  const [digestPreview, setDigestPreview] = useState<string | null>(null);
  const [categoryOptions, setCategoryOptions] = useState(CATEGORY_OPTIONS);
  const [topLevelOptions, setTopLevelOptions] = useState<CategoryOption[]>([]);
  const [groupedLeafOptions, setGroupedLeafOptions] = useState<Record<string, CategoryOption[]>>({});
  const [merchantOptions, setMerchantOptions] = useState(MERCHANT_OPTIONS);
  const [attributeOptions, setAttributeOptions] = useState(ATTRIBUTE_OPTIONS);

  useEffect(() => {
    const existing = getProfile();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate client-only localStorage profile after mount
    setProfile(buildProfile({ ...existing, timezone: existing?.timezone || getLocalTimezone() }));
  }, []);

  // localStorage only knows what this browser has typed. The server is the
  // record — without this, signing in somewhere new renders an empty form over
  // a profile that exists, and saving it would overwrite the real one.
  useEffect(() => {
    let cancelled = false;
    async function loadSavedTaste() {
      const me = await fetchMe();
      if (cancelled) return;
      if (!me) {
        // Session expired while on onboarding/profile - redirect to login
        redirectToLogin({ expired: true, next: mode === 'onboarding' ? '/onboarding' : '/profile' });
        return;
      }
      const saved = (me.taste_profile ?? {}) as TasteProfileWire;
      setProfile((current) =>
        buildProfile({
          ...current,
          email: me.user.email,
          displayName: me.user.display_name || current.displayName,
          // §6.7 lives on its own endpoint but arrives in the same bootstrap
          // read, so the checkbox reflects what the server has.
          digestOptIn: me.digest_pref?.opted_in ?? current.digestOptIn,
          timezone: me.digest_pref?.timezone || current.timezone,
          categories: saved.categories ?? current.categories,
          attributes: saved.attributes ?? current.attributes,
          brands: saved.brands ?? current.brands,
          merchants: saved.merchants ?? current.merchants,
          priceMin: toNumber(saved.price_range?.min, current.priceMin),
          priceMax: toNumber(saved.price_range?.max, current.priceMax),
          budgetPreference: saved.budget_preference ?? current.budgetPreference,
          createdAt: current.createdAt,
        }),
      );
    }
    void loadSavedTaste();
    return () => {
      cancelled = true;
    };
  }, [mode]);

  // Wire chips to backend taxonomy/merchants allowlists.
  // Cleanup: removed aggressive focus/visibilitychange listeners that caused flicker.
  // Only refresh on explicit `dealmate:taxonomy-updated` event (publish/alert flow).
  useEffect(() => {
    let cancelled = false;

    async function loadTaxonomy() {
      try {
        const [taxRes, merchRes] = await Promise.all([
          safeFetch(buildApiUrl('/v1/taxonomy'), { cache: 'no-store', credentials: 'include' }),
          safeFetch(buildApiUrl('/v1/merchants'), { cache: 'no-store', credentials: 'include' }),
        ]);

        if (cancelled) return;

        if (taxRes && taxRes.ok) {
          const data = await taxRes.json().catch(() => null);
          if (data) {
            const allCats = (data.categories || []) as { slug: string; label: string; parent: string | null }[];
            const parents = allCats.filter((c) => c.parent === null);
            const rawLeaves = allCats.filter((c) => c.parent !== null);
            if (parents.length) {
              const topOpts = parents.map((c) => ({ id: c.slug, label: c.label }));
              setTopLevelOptions((prev) => {
                if (prev.length === topOpts.length && prev.every((p, i) => p.id === topOpts[i].id)) return prev;
                return topOpts;
              });
            }
            if (rawLeaves.length) {
              const deduped = dedupeLeavesByLabel(rawLeaves as { slug: string; label: string }[]);
              const next = deduped.map((c) => ({ id: c.slug, label: c.label }));
              setCategoryOptions((prev) => {
                if (prev.length === next.length && prev.every((p, i) => p.id === next[i].id)) return prev;
                return next;
              });
              // Build grouped map: parent slug -> leaves
              const grouped: Record<string, CategoryOption[]> = {};
              for (const leaf of rawLeaves) {
                const parent = leaf.parent || 'custom';
                if (!grouped[parent]) grouped[parent] = [];
                // Avoid dup by slug
                if (!grouped[parent].some((g) => g.id === leaf.slug)) {
                  grouped[parent].push({ id: leaf.slug, label: leaf.label });
                }
              }
              // Dedupe each group by label via our helper
              for (const parent in grouped) {
                const dedupedGroup = dedupeLeavesByLabel(
                  grouped[parent].map((g) => ({ slug: g.id, label: g.label }))
                ).map((c) => ({ id: c.slug, label: c.label }));
                grouped[parent] = dedupedGroup;
              }
              setGroupedLeafOptions(grouped);
            }
            const attrs = (data.attributes || []).map((a: { slug: string }) => a.slug.toLowerCase().trim()).filter(Boolean);
            if (attrs.length) {
              const seen = new Set<string>();
              const merged: string[] = [];
              for (const a of [...attrs, ...ATTRIBUTE_OPTIONS.map((s) => s.toLowerCase())]) {
                const lower = a.toLowerCase().trim();
                if (!lower || seen.has(lower)) continue;
                seen.add(lower);
                merged.push(lower);
              }
              setAttributeOptions((prev) => {
                if (prev.length === merged.length && prev.every((p, i) => p === merged[i])) return prev;
                return merged;
              });
            }
            try {
              if (data.version) localStorage.setItem('dealmate:taxonomy-version', String(data.version));
            } catch {}
          }
        }

        if (!cancelled && merchRes && merchRes.ok) {
          const mData = await merchRes.json().catch(() => null);
          if (mData) {
            const enabled = (mData.merchants || []).filter((m: { enabled: boolean }) => m.enabled);
            if (enabled.length) {
              const next = enabled.map((m: { id: string; name: string }) => ({ id: m.id, label: m.name }));
              setMerchantOptions((prev) => {
                if (prev.length === next.length && prev.every((p, i) => p.id === next[i].id)) return prev;
                return next;
              });
            }
          }
        }
      } catch {
        // fallback to hardcoded constants
      }
    }

    void loadTaxonomy();

    function handleTaxonomyUpdated() {
      void loadTaxonomy();
    }

    if (typeof window !== 'undefined') {
      window.addEventListener('dealmate:taxonomy-updated', handleTaxonomyUpdated);
    }

    return () => {
      cancelled = true;
      if (typeof window !== 'undefined') {
        window.removeEventListener('dealmate:taxonomy-updated', handleTaxonomyUpdated);
      }
    };
  }, []);

  function updateProfile(partial: Partial<TasteProfile>) {
    setProfile((current) => buildProfile({ ...current, ...partial, createdAt: current.createdAt }));
  }

  function getMerchantLabel(id: string): string {
    const found = merchantOptions.find((m) => m.id.toLowerCase() === id.toLowerCase());
    if (found) return found.label;
    // Fallback: pretty print slug (e.g., "bhphotovideo" -> "Bhphotovideo", "home-depot" -> "Home Depot")
    return id.split(/[-_]/).map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
  }

  function getCategoryLabel(id: string): string {
    const found = categoryOptions.find((c) => c.id.toLowerCase() === id.toLowerCase());
    if (found) return found.label;
    // Fallback: leaf part after dot, pretty
    const leaf = id.split('.').pop() || id;
    return leaf.split(/[-_]/).map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
  }

  // Fallback relevance map when backend AI endpoint is unreachable — domain accurate, no black/portable for pet-food
  const ATTR_BY_TOP_LEVEL: Record<string, string[]> = {
    electronics: ["oled","qled","mini-led","4k","8k","120hz-plus","55-inch","65-inch","75-inch","wireless","bluetooth","wifi-6","smart-tv"],
    gaming: ["wireless","bluetooth","wifi-6","4k","8k","120hz-plus","55-inch","65-inch"],
    home: ["cordless","stainless-steel","steel","stackable"],
    outdoors: ["portable","lightweight","waterproof","stainless-steel"],
    tools: ["cordless","stainless-steel","steel"],
    apparel: ["black","leather","cotton","lightweight"],
    baby: ["organic","hypoallergenic","portable","lightweight"],
    grocery: ["organic","gluten-free","natural"],
    beauty: ["organic","hypoallergenic","fragrance-free","natural"],
    auto: ["stainless-steel","steel","20-inch"],
    travel: ["lightweight","leather","20-inch","waterproof","stackable"],
    health: ["organic","natural","hypoallergenic"],
    pets: ["organic","grain-free","high-protein","natural","hypoallergenic"],
    custom: [],
  };

  const [aiSuggestedAttrs, setAiSuggestedAttrs] = useState<string[] | null>(null);
  const [aiLoading, setAiLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const timeout = setTimeout(async () => {
      if (profile.categories.length === 0) {
        if (!cancelled) {
          setAiSuggestedAttrs([]);
        }
        return;
      }
      setAiLoading(true);
      try {
        const catsParam = profile.categories.join(',');
        const res = await safeFetch(buildApiUrl(`/v1/taxonomy/attributes/suggest?categories=${encodeURIComponent(catsParam)}`), {
          cache: 'no-store',
          credentials: 'include',
        });
        if (!res || !res.ok) throw new Error(`suggest failed ${res?.status ?? 'offline'}`);
        const data = await res.json().catch(() => null) as { suggested_attributes: { slug: string; label: string }[] } | null;
        if (!data) throw new Error('suggest failed');
        if (cancelled) return;
        const slugs = (data.suggested_attributes || []).map((a) => a.slug.toLowerCase());
        setAiSuggestedAttrs(slugs);
      } catch {
        if (!cancelled) {
          setAiSuggestedAttrs(null);
        }
      } finally {
        if (!cancelled) setAiLoading(false);
      }
    }, 400);
    return () => {
      cancelled = true;
      clearTimeout(timeout);
    };
  }, [profile.categories]);

  const filteredAttributeOptions = useMemo(() => {
    // No category selected → no default suggestions (user request)
    if (profile.categories.length === 0) return [];
    // If AI suggested available, use it (LLM/backend) - most accurate, union across all selected categories
    if (aiSuggestedAttrs) {
      if (aiSuggestedAttrs.length === 0) {
        // Even when backend says no specific attrs, keep already-selected visible so they don't vanish
        if (profile.attributes.length === 0) return [];
        const selSet = new Set(profile.attributes.map((s) => s.toLowerCase()));
        return attributeOptions.filter((opt) => selSet.has(opt.toLowerCase()));
      }
      const relevant = new Set(aiSuggestedAttrs.map((s) => s.toLowerCase()));
      // Keep already selected visible extra so chips don't disappear when adding a second category
      for (const sel of profile.attributes) relevant.add(sel.toLowerCase());
      return attributeOptions.filter((opt) => relevant.has(opt.toLowerCase()));
    }
    // Fallback static map when AI endpoint unavailable
    if (profile.categories.length === 0) return [];
    const topLevels = new Set<string>();
    for (const raw of profile.categories) {
      const lower = raw.toLowerCase().trim();
      if (!lower) continue;
      if (lower.startsWith('custom.')) {
        topLevels.add('custom');
        continue;
      }
      const parts = lower.split('.');
      const top = parts[0];
      if (top) topLevels.add(top);
      else topLevels.add(lower);
    }
    // For mixed known + custom, show known + generic, not generic only (fixes skincare disappearing)
    const hasCustomOrUnknown = topLevels.has('custom') || Array.from(topLevels).some((t) => !(t in ATTR_BY_TOP_LEVEL));
    if (hasCustomOrUnknown) {
      const genericOnly = new Set(["portable","lightweight","black"]);
      const relevant = new Set<string>();
      for (const tl of topLevels) {
        const attrs = ATTR_BY_TOP_LEVEL[tl] || [];
        for (const a of attrs) relevant.add(a.toLowerCase());
      }
      // Merge known relevant + generic + always keep selected visible
      for (const g of genericOnly) relevant.add(g);
      for (const sel of profile.attributes) relevant.add(sel.toLowerCase());
      // If we have known relevant, include them; else just generic+selected
      return attributeOptions.filter((opt) => relevant.has(opt.toLowerCase()));
    }
    const relevant = new Set<string>();
    for (const tl of topLevels) {
      const attrs = ATTR_BY_TOP_LEVEL[tl] || [];
      for (const a of attrs) relevant.add(a.toLowerCase());
    }
    // Always keep already-selected attributes visible so they don't disappear when adding categories
    for (const sel of profile.attributes) relevant.add(sel.toLowerCase());
    if (relevant.size === 0) {
      const genericOnly = new Set(["portable","lightweight","black"]);
      for (const g of genericOnly) relevant.add(g);
      return attributeOptions.filter((opt) => relevant.has(opt.toLowerCase()));
    }
    return attributeOptions.filter((opt) => relevant.has(opt.toLowerCase()));
  }, [profile.categories, attributeOptions, aiSuggestedAttrs, profile.attributes]);

  function validateStep(currentStep: number): string | null {
    if (currentStep === 1) {
      // User wants no mandatory category — allow 0 to get default feed
      const invalidAttr = profile.attributes.find((a) => !a || a.trim().length === 0);
      if (invalidAttr !== undefined) {
        return 'Remove empty attributes.';
      }
      return null;
    }
    if (currentStep === 2) {
      const priceErr = validatePriceRange(profile.priceMin, profile.priceMax);
      if (priceErr) return priceErr;
      // Allow 0 merchants as well for default view — was required before
      return null;
    }
    if (currentStep === 3) {
      if (profile.digestOptIn && !isValidTimezone(profile.timezone)) {
        return 'Select a valid timezone for the weekly digest.';
      }
      return null;
    }
    return null;
  }

  function handleNext() {
    const err = validateStep(step);
    if (err) {
      setError(err);
      setMessage('');
      return;
    }
    setError('');
    setStep((s) => Math.min(3, s + 1));
  }

  function handleBack() {
    setError('');
    setMessage('');
    setStep((s) => Math.max(1, s - 1));
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    // Strict validation using centralized helper
    const validationErrors = validateProfile(profile);
    // For profile mode, also validate email if present
    if (mode === 'profile' && profile.email && !isValidEmail(profile.email)) {
      validationErrors.email = 'Enter a valid email address.';
    }

    if (!isProfileComplete(profile)) {
      const firstErr = Object.values(validationErrors)[0];
      setError(firstErr || 'Pick at least one category, set a price range, and choose at least one store.');
      setMessage('');
      return;
    }

    // Surface detailed errors
    if (Object.keys(validationErrors).length > 0) {
      const firstErr = Object.values(validationErrors)[0];
      setError(firstErr);
      setMessage('');
      return;
    }

    setIsSubmitting(true);
    setError('');
    setMessage('');

    const payload = {
      categories: profile.categories,
      attributes: profile.attributes.map((a) => a.toLowerCase()),
      brands: profile.brands,
      merchants: profile.merchants,
      price_range: {
        min: String(profile.priceMin),
        max: String(profile.priceMax),
        currency: 'USD',
      },
      budget_preference: profile.budgetPreference,
    };

    try {
      const csrf = getCsrfToken();
      const res = await safeFetch(buildApiUrl('/v1/users/me/taste'), {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
        },
        credentials: 'include',
        body: JSON.stringify(payload),
      });
      if (!res) throw new Error('Unable to reach service — backend may be down. Saved locally.');
      if (!res.ok) {
        if (res.status === 401) {
          redirectToLogin({ expired: true, next: mode === 'onboarding' ? '/onboarding' : '/profile' });
          return;
        }
        const data = await res.json().catch(() => ({}));
        const msg = data?.error?.message || `Taste save failed (${res.status})`;
        throw new Error(msg);
      }
      // The digest toggle and timezone live on their own endpoint (§6.7). Saving
      // the taste profile and leaving the checkbox in localStorage would mean
      // the switch appears to work and never sends anything.
      const digestError = await saveDigestPref(csrf, profile.digestOptIn, profile.timezone);
      saveProfile(profile);
      // Notify any mounted FeedClient that taste has changed so it can refetch immediately
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('dealmate:taste-updated'));
        // Also broadcast via storage event for other tabs
        try {
          localStorage.setItem('dealmate:taste-updated-at', String(Date.now()));
        } catch {}
      }
      setMessage(digestError ? `Profile saved. ${digestError}` : 'Profile saved.');
      if (mode === 'onboarding') {
        router.refresh();
        router.push('/feed');
      } else {
        router.refresh();
      }
    } catch (e) {
      saveProfile(profile);
      const msg = e instanceof Error ? e.message : 'Unable to save profile.';
      if (msg.includes('Taste save failed') || msg.includes('Unable')) {
        setError(msg + ' — saved locally.');
        if (mode === 'onboarding') router.push('/feed');
      } else {
        setError(msg);
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handlePreviewDigest() {
    setDigestPreview('checking…');
    try {
      const res = await safeFetch(buildApiUrl('/v1/digest/preview'), {
        credentials: 'include',
        cache: 'no-store',
      });
      if (!res) throw new Error('Backend unreachable — could not load preview.');
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error((data as any)?.error?.message || `Preview failed (${res.status})`);
      // `would_send: false` with a reason is a normal answer (§6.7), not an
      // error — a thin week is skipped rather than mailed empty.
      setDigestPreview(
        data.would_send
          ? `${data.deals.length} deals would be sent. ${data.reason ?? ''}`.trim()
          : data.reason || 'Would not send this week.',
      );
    } catch (e) {
      setDigestPreview(e instanceof Error ? e.message : 'Could not load the preview.');
    }
  }

  async function handleRecompute() {
    setError('');
    setMessage('Refreshing your feed…');
    try {
      const csrf = getCsrfToken();
      const res = await safeFetch(buildApiUrl('/v1/users/me/taste/recompute'), {
        method: 'POST',
        headers: csrf ? { 'X-CSRF-Token': csrf } : {},
        credentials: 'include',
      });
      if (!res) throw new Error('Could not refresh — try again.');
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.error?.message || `Refresh failed (${res.status})`);
      setMessage(
        data.vector_updated
          ? 'Your feed is up to date.'
          : 'Nothing to refresh yet — save your profile first.',
      );
      if (data.vector_updated && typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('dealmate:taste-updated'));
        try {
          localStorage.setItem('dealmate:taste-updated-at', String(Date.now()));
        } catch {}
        router.refresh();
      }
    } catch (e) {
      setMessage('');
      setError(e instanceof Error ? e.message : 'Could not refresh your feed.');
    }
  }

  if (mode === 'profile') {
    return (
      <main className="mx-auto w-full max-w-[1080px] px-4 py-8 md:px-6 md:py-12">
        <div className="mb-5 flex items-center justify-between gap-4">
          <DealmateWordmark href="/feed" />
          <div className="flex items-center gap-3">
            <Link href="/feed" className="rounded-full border border-border bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-fb/40">
              Back to feed
            </Link>
            <div
              className="hidden h-8 w-8 items-center justify-center rounded-full bg-fb-light text-sm font-bold text-fb sm:flex"
              aria-label="Your account"
            >
              {profile.displayName?.[0]?.toUpperCase() || 'D'}
            </div>
          </div>
        </div>

        <section className="glass glass-edge rounded-[28px] p-5 md:p-8">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <h1 className="mt-2 font-display text-[40px] font-bold leading-none tracking-tight text-ink md:text-[52px]">Your profile</h1>
              <p className="mt-3 text-[15px] leading-7 text-ink-secondary">Update what you like and where you shop.</p>
            </div>
          </div>

          <form onSubmit={handleSubmit} className="mt-7 grid gap-6" aria-describedby={[error && 'profile-error', message && 'profile-message'].filter(Boolean).join(' ') || undefined}>
            <section className="rounded-3xl bg-white/70 p-4 md:p-5">
              <h2 className="font-display text-2xl font-semibold text-ink">Account</h2>
              <div className="mt-4 grid gap-4 md:grid-cols-2">
                <label className="grid gap-1.5 text-sm font-semibold text-ink">
                  Display name
                  <input
                    value={profile.displayName === 'there' ? '' : profile.displayName}
                    onChange={(event) => updateProfile({ displayName: event.target.value })}
                    className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                    placeholder="Your name"
                    maxLength={50}
                  />
                  {profile.displayName !== 'there' && profile.displayName.trim().length > 50 && (
                    <span className="text-xs font-normal text-discount">Max 50 characters.</span>
                  )}
                </label>
                <label className="grid gap-1.5 text-sm font-semibold text-ink">
                  Email
                  <input
                    type="email"
                    value={profile.email}
                    onChange={(event) => updateProfile({ email: event.target.value })}
                    className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                    placeholder="you@example.com"
                  />
                  {profile.email && !isValidEmail(profile.email) && (
                    <span className="text-xs font-normal text-discount">Enter a valid email.</span>
                  )}
                </label>
              </div>
            </section>

            <section className="rounded-3xl bg-white/70 p-4 md:p-5">
              <h2 className="font-display text-2xl font-semibold text-ink">Categories</h2>
              <p className="mt-1 text-sm text-ink-secondary">Pick the categories you care about.</p>
              <div className="mt-4 flex flex-wrap gap-2">
                {(topLevelOptions.length > 0 ? topLevelOptions.filter((t) => t.id !== 'custom') : [
                  { id: 'electronics', label: 'Electronics' },
                  { id: 'home', label: 'Home' },
                  { id: 'apparel', label: 'Clothing & Accessories' },
                  { id: 'gaming', label: 'Gaming' },
                  { id: 'outdoors', label: 'Outdoors & Sporting Goods' },
                  { id: 'baby', label: 'Babies & Kids' },
                  { id: 'grocery', label: 'Grocery' },
                  { id: 'beauty', label: 'Health & Beauty' },
                  { id: 'tools', label: 'Tools' },
                  { id: 'auto', label: 'Autos' },
                  { id: 'travel', label: 'Travel' },
                  { id: 'pets', label: 'Pets' },
                  { id: 'books', label: 'Books' },
                ]).map((top) => {
                  const selected = profile.categories.map((c) => c.toLowerCase()).includes(top.id.toLowerCase()) || 
                                   profile.categories.some((c) => c.toLowerCase().startsWith(top.id.toLowerCase() + '.'));
                  return (
                    <button
                      key={top.id}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => {
                        // If any leaf under this top is selected, clear them and select top; else toggle top
                        const topLower = top.id.toLowerCase();
                        const hasLeaf = profile.categories.some((c) => c.toLowerCase().startsWith(topLower + '.'));
                        const hasTop = profile.categories.map((c) => c.toLowerCase()).includes(topLower);
                        if (hasLeaf) {
                          // Replace leaf selections under this top with top itself
                          const filtered = profile.categories.filter((c) => !c.toLowerCase().startsWith(topLower + '.') && c.toLowerCase() !== topLower);
                          updateProfile({ categories: [...filtered, top.id] });
                        } else {
                          updateProfile({ categories: toggleValue(profile.categories, top.id) });
                        }
                      }}
                      className={selected
                        ? 'rounded-full bg-fb px-5 py-2.5 text-sm font-semibold text-white shadow-[0_3px_12px_rgba(8,102,255,0.22)]'
                        : 'rounded-full border border-border bg-white px-5 py-2.5 text-sm font-semibold text-ink hover:border-fb/40 hover:bg-fb-light'}
                    >
                      {top.label} {selected ? '✓' : '+'}
                    </button>
                  );
                })}
              </div>
              <div className="mt-4 flex gap-2">
                <input
                  value={catInput}
                  onChange={(e) => setCatInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && catInput.trim()) {
                      e.preventDefault();
                      const v = catInput.trim();
                      const lower = v.toLowerCase();
                      if (v && !profile.categories.map((x) => x.toLowerCase()).includes(lower)) {
                        updateProfile({ categories: [...profile.categories, lower] });
                      }
                      setCatInput('');
                    }
                  }}
                  className="h-11 flex-1 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                  placeholder="Add any category"
                />
                <button
                  type="button"
                  onClick={() => {
                    const v = catInput.trim();
                    const lower = v.toLowerCase();
                    if (v && !profile.categories.map((x) => x.toLowerCase()).includes(lower)) {
                      updateProfile({ categories: [...profile.categories, lower] });
                      setCatInput('');
                    }
                  }}
                  className="rounded-full bg-fb px-5 text-sm font-bold text-white"
                >
                  Add
                </button>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {profile.categories
                  .filter((c) => !categoryOptions.some((opt) => opt.id.toLowerCase() === c.toLowerCase()) && !topLevelOptions.some((opt) => opt.id.toLowerCase() === c.toLowerCase()))
                  .map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => updateProfile({ categories: profile.categories.filter((x) => x.toLowerCase() !== c.toLowerCase()) })}
                      className="rounded-full bg-[#111322] px-3 py-1.5 text-sm font-semibold text-white"
                    >
                      {getCategoryLabel(c)} ×
                    </button>
                  ))}
              </div>
              <div className="mt-3 flex items-center gap-3">
                <p className="text-xs text-ink-secondary">{profile.categories.length} selected {profile.categories.length === 0 ? '(default feed)' : ''}</p>
                {profile.categories.length > 0 && (
                  <button type="button" onClick={() => updateProfile({ categories: [] })} className="text-xs font-semibold text-ink-secondary underline hover:text-fb">
                    Clear all
                  </button>
                )}
              </div>
            </section>

            <section className="rounded-3xl bg-white/70 p-4 md:p-5">
              <h2 className="font-display text-2xl font-semibold text-ink">Attributes</h2>
              <div className="mt-3 flex flex-wrap gap-2">
                {profile.attributes.length === 0 ? (
                  <span className="text-sm text-ink-secondary">No attributes selected.</span>
                ) : (
                  profile.attributes.map((a) => (
                    <button
                      key={a}
                      type="button"
                      onClick={() => updateProfile({ attributes: profile.attributes.filter((x) => x.toLowerCase() !== a.toLowerCase()) })}
                      className="rounded-full bg-fb px-3 py-1.5 text-sm font-semibold text-white"
                    >
                      {a} ×
                    </button>
                  ))
                )}
              </div>
              <div className="mt-4 flex flex-wrap gap-1.5">
                {filteredAttributeOptions.map((a) => {
                  const lower = a.toLowerCase();
                  const selected = profile.attributes.map((x) => x.toLowerCase()).includes(lower);
                  return (
                    <button
                      key={a}
                      type="button"
                      disabled={selected}
                      onClick={() => {
                        if (!selected) updateProfile({ attributes: [...profile.attributes, lower] });
                      }}
                      className={
                        selected
                          ? 'rounded-full bg-fb-light px-2.5 py-1 text-xs font-semibold text-fb opacity-60'
                          : 'rounded-full border border-border bg-white px-2.5 py-1 text-xs font-semibold text-ink hover:border-fb/40'
                      }
                    >
                      {a} {selected ? '✓' : '+'}
                    </button>
                  );
                })}
              </div>
            </section>

            <section className="rounded-3xl bg-white/70 p-4 md:p-5">
              <h2 className="font-display text-2xl font-semibold text-ink">Budget</h2>
              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                <label className="grid gap-1.5 text-sm font-semibold text-ink">
                  Min
                  <div className="relative">
                    <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-ink-secondary">$</span>
                    <input
                      type="number"
                      min={0}
                      max={100000}
                      value={profile.priceMin}
                      onChange={(event) => updateProfile({ priceMin: Number(event.target.value) })}
                      className="h-11 w-full rounded-2xl border border-border bg-white pl-6 pr-3 text-sm outline-none focus:border-fb"
                      placeholder="0"
                    />
                  </div>
                </label>
                <label className="grid gap-1.5 text-sm font-semibold text-ink">
                  Max
                  <div className="relative">
                    <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-ink-secondary">$</span>
                    <input
                      type="number"
                      min={1}
                      max={100000}
                      value={profile.priceMax}
                      onChange={(event) => updateProfile({ priceMax: Number(event.target.value) })}
                      className="h-11 w-full rounded-2xl border border-border bg-white pl-6 pr-3 text-sm outline-none focus:border-fb"
                      placeholder="100"
                    />
                  </div>
                </label>
              </div>
              {(() => {
                const err = validatePriceRange(profile.priceMin, profile.priceMax);
                return err ? <p className="mt-2 text-xs font-semibold text-discount">{err}</p> : null;
              })()}
              <div className="mt-3 flex flex-wrap gap-2">
                {BUDGET_OPTIONS.map((b) => (
                  <button
                    key={b.id}
                    type="button"
                    aria-pressed={profile.budgetPreference === b.id}
                    onClick={() => updateProfile({ budgetPreference: b.id })}
                    className={profile.budgetPreference === b.id ? 'rounded-full bg-fb px-3 py-1.5 text-sm font-semibold text-white' : 'rounded-full border border-border bg-white px-3 py-1.5 text-sm font-semibold text-ink hover:border-fb/40'}
                  >
                    {b.label}
                  </button>
                ))}
              </div>
            </section>

            <section className="rounded-3xl bg-white/70 p-4 md:p-5">
              <h2 className="font-display text-2xl font-semibold text-ink">Merchants</h2>
              <p className="mt-1 text-sm text-ink-secondary">Pick your favorite stores.</p>
              <div className="mt-4 flex flex-wrap gap-2">
                {merchantOptions.map((merchant) => {
                  const selected = profile.merchants.includes(merchant.id);
                  return (
                    <button
                      key={merchant.id}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => updateProfile({ merchants: toggleValue(profile.merchants, merchant.id) })}
                      className={selected
                        ? 'rounded-full bg-[#111322] px-4 py-2 text-sm font-semibold text-white'
                        : 'rounded-full border border-border bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-fb/40'}
                    >
                      {merchant.label}
                    </button>
                  );
                })}
              </div>
            </section>

            {error && <p id="profile-error" className="rounded-2xl bg-discount-bg px-4 py-3 text-sm font-semibold text-discount" role="alert">{error}</p>}
            {message && <p id="profile-message" className="rounded-2xl bg-fb-light px-4 py-3 text-sm font-semibold text-fb" role="status">{message}</p>}

            <div className="flex flex-wrap gap-3">
              <button disabled={isSubmitting} className="rounded-full bg-fb px-6 py-3 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.28)] hover:bg-fb-hover disabled:opacity-65">
                {isSubmitting ? 'Saving…' : 'Save profile'}
              </button>
              <button
                type="button"
                onClick={handleRecompute}
                className="rounded-full border border-border bg-white px-6 py-3 text-sm font-bold text-ink hover:border-fb/40"
                title="Refresh your feed"
              >
                Refresh my feed
              </button>
            </div>
          </form>
        </section>
      </main>
    );
  }

  // Onboarding mode: 3-step wizard — matches mock (90s, 3 steps, preview)
  return (
    <main className="mx-auto w-full max-w-[1080px] px-4 py-8 md:px-6 md:py-12">
      <div className="mb-5 flex items-center justify-between gap-4">
        <DealmateWordmark href="/feed" />
        <div className="flex items-center gap-3">
          <Link href="/feed" className="rounded-full border border-border bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-fb/40">
            Back to feed
          </Link>
          <div
            className="hidden h-8 w-8 items-center justify-center rounded-full bg-fb-light text-sm font-bold text-fb sm:flex"
            aria-label="Your account"
          >
            {profile.displayName?.[0]?.toUpperCase() || 'D'}
          </div>
        </div>
      </div>

      <section className="glass glass-edge rounded-[28px] p-5 md:p-8">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-sm font-semibold uppercase tracking-[0.22em] text-fb">Step {step} of 3</p>
            <h1 className="mt-2 font-display text-[40px] font-bold leading-none tracking-tight text-ink md:text-[52px]">Onboarding</h1>
            <p className="mt-3 max-w-2xl text-[15px] leading-7 text-ink-secondary">Choose your favorite categories and merchants to personalize your feed.</p>
            <div className="mt-4 h-2 w-full max-w-md overflow-hidden rounded-full bg-border">
              <div className="h-full bg-fb transition-all" style={{ width: `${(step / 3) * 100}%` }} />
            </div>
            <div className="mt-2 flex gap-2">
              {[1, 2, 3].map((s) => (
                <div
                  key={s}
                  className={s === step ? 'h-2 w-8 rounded-full bg-fb' : s < step ? 'h-2 w-8 rounded-full bg-fb/40' : 'h-2 w-8 rounded-full bg-border'}
                />
              ))}
            </div>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="mt-7 grid gap-6" aria-describedby={[error && 'profile-error', message && 'profile-message'].filter(Boolean).join(' ') || undefined}>
          {step === 1 && (
            <>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-2xl font-semibold text-ink">Categories</h2>
                <p className="mt-1 text-sm text-ink-secondary">Pick the categories you care about.</p>
                <div className="mt-4 flex flex-wrap gap-2">
                  {(topLevelOptions.length > 0 ? topLevelOptions.filter((t) => t.id !== 'custom') : [
                    { id: 'electronics', label: 'Tech & Electronics' },
                    { id: 'home', label: 'Home & Home Improvement' },
                    { id: 'apparel', label: 'Clothing & Accessories' },
                    { id: 'gaming', label: 'Video Games' },
                    { id: 'outdoors', label: 'Sporting Goods' },
                    { id: 'baby', label: 'Babies & Kids' },
                    { id: 'grocery', label: 'Grocery' },
                    { id: 'beauty', label: 'Health & Beauty' },
                    { id: 'tools', label: 'Tools' },
                    { id: 'auto', label: 'Autos' },
                    { id: 'travel', label: 'Travel & Vacations' },
                    { id: 'pets', label: 'Pets' },
                    { id: 'books', label: 'Books & Magazines' },
                  ]).map((top) => {
                    const selected = profile.categories.map((c) => c.toLowerCase()).includes(top.id.toLowerCase()) ||
                                     profile.categories.some((c) => c.toLowerCase().startsWith(top.id.toLowerCase() + '.'));
                    return (
                      <button
                        key={top.id}
                        type="button"
                        aria-pressed={selected}
                        onClick={() => {
                          const topLower = top.id.toLowerCase();
                          const hasLeaf = profile.categories.some((c) => c.toLowerCase().startsWith(topLower + '.'));
                          const hasTop = profile.categories.map((c) => c.toLowerCase()).includes(topLower);
                          if (hasLeaf) {
                            const filtered = profile.categories.filter((c) => !c.toLowerCase().startsWith(topLower + '.') && c.toLowerCase() !== topLower);
                            updateProfile({ categories: [...filtered, top.id] });
                          } else {
                            updateProfile({ categories: toggleValue(profile.categories, top.id) });
                          }
                        }}
                        className={selected
                          ? 'rounded-full bg-fb px-5 py-2.5 text-sm font-semibold text-white shadow-[0_3px_12px_rgba(8,102,255,0.22)]'
                          : 'rounded-full border border-border bg-white px-5 py-2.5 text-sm font-semibold text-ink hover:border-fb/40 hover:bg-fb-light'}
                      >
                        {top.label} {selected ? '✓' : '+'}
                      </button>
                    );
                  })}
                </div>
                <div className="mt-4 flex gap-2">
                  <input
                    value={catInput}
                    onChange={(e) => setCatInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && catInput.trim()) {
                        e.preventDefault();
                        const v = catInput.trim();
                        const lower = v.toLowerCase();
                        if (v && !profile.categories.map((x) => x.toLowerCase()).includes(lower)) {
                          updateProfile({ categories: [...profile.categories, lower] });
                        }
                        setCatInput('');
                      }
                    }}
                    className="h-11 flex-1 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                    placeholder="Add any category"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      const v = catInput.trim();
                      const lower = v.toLowerCase();
                      if (v && !profile.categories.map((x) => x.toLowerCase()).includes(lower)) {
                        updateProfile({ categories: [...profile.categories, lower] });
                        setCatInput('');
                      }
                    }}
                    className="rounded-full bg-fb px-5 text-sm font-bold text-white"
                  >
                    Add
                  </button>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {profile.categories
                    .filter((c) => !categoryOptions.some((opt) => opt.id.toLowerCase() === c.toLowerCase()) && !topLevelOptions.some((opt) => opt.id.toLowerCase() === c.toLowerCase()))
                    .map((c) => (
                      <button
                        key={c}
                        type="button"
                        onClick={() => updateProfile({ categories: profile.categories.filter((x) => x.toLowerCase() !== c.toLowerCase()) })}
                        className="rounded-full bg-[#111322] px-3 py-1.5 text-sm font-semibold text-white"
                      >
                        {getCategoryLabel(c)} ×
                      </button>
                    ))}
                </div>
                <div className="mt-3 flex items-center gap-3">
                  <p className="text-xs text-ink-secondary">{profile.categories.length} selected {profile.categories.length === 0 ? '(default feed)' : ''}</p>
                  {profile.categories.length > 0 && (
                    <button type="button" onClick={() => updateProfile({ categories: [] })} className="text-xs font-semibold text-ink-secondary underline hover:text-fb">
                      Clear all
                    </button>
                  )}
                </div>
              </section>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-xl font-semibold text-ink">Attributes</h2>
                <div className="mt-3 flex flex-wrap gap-2">
                  {profile.attributes.length === 0 ? (
                    <span className="text-sm text-ink-secondary">No attributes selected.</span>
                  ) : (
                    profile.attributes.map((a) => (
                      <button
                        key={a}
                        type="button"
                        onClick={() => updateProfile({ attributes: profile.attributes.filter((x) => x.toLowerCase() !== a.toLowerCase()) })}
                        className="rounded-full bg-fb px-3 py-1.5 text-sm font-semibold text-white"
                      >
                        {a} ×
                      </button>
                    ))
                  )}
                </div>
                <div className="mt-4 flex flex-wrap gap-1.5">
                  {filteredAttributeOptions.map((a) => {
                    const lower = a.toLowerCase();
                    const selected = profile.attributes.map((x) => x.toLowerCase()).includes(lower);
                    return (
                      <button
                        key={a}
                        type="button"
                        disabled={selected}
                        onClick={() => {
                          if (!selected) updateProfile({ attributes: [...profile.attributes, lower] });
                        }}
                        className={
                          selected
                            ? 'rounded-full bg-fb-light px-2.5 py-1 text-xs font-semibold text-fb opacity-60'
                            : 'rounded-full border border-border bg-white px-2.5 py-1 text-xs font-semibold text-ink hover:border-fb/40'
                        }
                      >
                        {a} {selected ? '✓' : '+'}
                      </button>
                    );
                  })}
                </div>
              </section>
            </>
          )}

          {step === 2 && (
            <>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-2xl font-semibold text-ink">Budget</h2>
                <div className="mt-4 grid gap-4 sm:grid-cols-2">
                  <label className="grid gap-1.5 text-sm font-semibold text-ink">
                    Min
                    <div className="relative">
                      <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-ink-secondary">$</span>
                      <input type="number" min={0} max={100000} value={profile.priceMin} onChange={(e) => updateProfile({ priceMin: Number(e.target.value) })} className="h-11 w-full rounded-2xl border border-border bg-white pl-6 pr-3 text-sm outline-none focus:border-fb" placeholder="0" />
                    </div>
                  </label>
                  <label className="grid gap-1.5 text-sm font-semibold text-ink">
                    Max
                    <div className="relative">
                      <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-ink-secondary">$</span>
                      <input type="number" min={1} max={100000} value={profile.priceMax} onChange={(e) => updateProfile({ priceMax: Number(e.target.value) })} className="h-11 w-full rounded-2xl border border-border bg-white pl-6 pr-3 text-sm outline-none focus:border-fb" placeholder="100" />
                    </div>
                  </label>
                </div>
                {(() => {
                  const err = validatePriceRange(profile.priceMin, profile.priceMax);
                  return err ? <p className="mt-2 text-xs font-semibold text-discount">{err}</p> : null;
                })()}
                <div className="mt-3 flex flex-wrap gap-2">
                  {BUDGET_OPTIONS.map((b) => (
                    <button key={b.id} type="button" aria-pressed={profile.budgetPreference === b.id} onClick={() => updateProfile({ budgetPreference: b.id })} className={profile.budgetPreference === b.id ? 'rounded-full bg-fb px-3 py-1.5 text-sm font-semibold text-white' : 'rounded-full border border-border bg-white px-3 py-1.5 text-sm font-semibold text-ink hover:border-fb/40'}>
                      {b.label}
                    </button>
                  ))}
                </div>
              </section>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-xl font-semibold text-ink">Stores</h2>
                <div className="mt-4 flex flex-wrap gap-2">
                  {merchantOptions.map((m) => {
                    const sel = profile.merchants.includes(m.id);
                    return (
                      <button key={m.id} type="button" aria-pressed={sel} onClick={() => updateProfile({ merchants: toggleValue(profile.merchants, m.id) })} className={sel ? 'rounded-full bg-[#111322] px-4 py-2 text-sm font-semibold text-white' : 'rounded-full border border-border bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-fb/40'}>
                        {m.label}
                      </button>
                    );
                  })}
                </div>
                {profile.merchants.length > 0 && (
                  <button type="button" onClick={() => updateProfile({ merchants: [] })} className="mt-3 text-xs font-semibold text-ink-secondary underline hover:text-fb">
                    Clear stores
                  </button>
                )}
              </section>
            </>
          )}

          {step === 3 && (
            <>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-2xl font-semibold text-ink">Weekly digest</h2>
                <p className="mt-1 text-sm text-ink-secondary">Get your top deals every Monday at 9am local time.</p>
                <label className="mt-3 flex items-center gap-3 text-sm font-semibold text-ink">
                  <input type="checkbox" checked={profile.digestOptIn} onChange={(e) => updateProfile({ digestOptIn: e.target.checked })} className="h-5 w-5 rounded border-border text-fb" />
                  Enable weekly digest
                </label>
                <div className="mt-4 grid gap-4 sm:grid-cols-2">
                  <label className="grid gap-1.5 text-sm font-semibold text-ink">
                    Timezone
                    <select value={profile.timezone} onChange={(e) => updateProfile({ timezone: e.target.value })} className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb">
                      {COMMON_TIMEZONES.map((tz) => (
                        <option key={tz} value={tz}>
                          {tz}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="flex items-center">
                    <span className="text-xs text-ink-secondary">Auto-detected: {getLocalTimezone()}</span>
                  </div>
                </div>
                <p className="mt-3 text-xs text-ink-secondary">You can unsubscribe anytime with one click.</p>
              </section>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-xl font-semibold text-ink">Preview</h2>
                <div className="mt-3 grid gap-3">
                  {profile.categories.length === 0 ? (
                    <div className="rounded-2xl border border-dashed border-border bg-white/60 p-4 text-sm text-ink-secondary">Pick categories to see preview</div>
                  ) : (
                    <>
                      <div className="rounded-2xl border border-border bg-white p-3">
                        <div className="text-sm font-semibold text-ink">{getCategoryLabel(profile.categories[0])} — under ${profile.priceMax}</div>
                        <div className="text-xs text-ink-secondary">{profile.merchants[0] ? getMerchantLabel(profile.merchants[0]) : 'Best Buy'}</div>
                        <div className="mt-2 flex flex-wrap gap-1">
                          {profile.categories.slice(0, 2).map((c) => (
                            <span key={c} className="rounded-full bg-fb-light px-2 py-1 text-xs font-semibold text-fb">
                              {getCategoryLabel(c)}
                            </span>
                          ))}
                          <span className="rounded-full bg-fb-light px-2 py-1 text-xs font-semibold text-fb">Under ${profile.priceMax}</span>
                          {profile.attributes.slice(0, 2).map((a) => (
                            <span key={a} className="rounded-full bg-fb-light px-2 py-1 text-xs font-semibold text-fb">
                              {a}
                            </span>
                          ))}
                        </div>
                      </div>
                    </>
                  )}
                </div>
              </section>
            </>
          )}

          {error && <p id="profile-error" className="rounded-2xl bg-discount-bg px-4 py-3 text-sm font-semibold text-discount" role="alert">{error}</p>}
          {message && <p id="profile-message" className="rounded-2xl bg-fb-light px-4 py-3 text-sm font-semibold text-fb" role="status">{message}</p>}

          <div className="flex flex-wrap gap-3">
            {step > 1 && (
              <button type="button" onClick={handleBack} className="rounded-full border border-border bg-white px-6 py-3 text-sm font-bold text-ink hover:border-fb/40">
                Back
              </button>
            )}
            {step < 3 ? (
              <button type="button" onClick={handleNext} className="rounded-full bg-fb px-6 py-3 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.28)] hover:bg-fb-hover">
                Next
              </button>
            ) : (
              <button disabled={isSubmitting} className="rounded-full bg-fb px-6 py-3 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.28)] hover:bg-fb-hover disabled:opacity-65">
                {isSubmitting ? 'Saving…' : 'Save and continue'}
              </button>
            )}
            <button type="button" onClick={() => router.push('/feed')} className="rounded-full border border-border bg-white px-6 py-3 text-sm font-bold text-ink hover:border-fb/40">
              Skip for now
            </button>
          </div>
        </form>
      </section>
    </main>
  );
}
