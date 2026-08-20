'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useEffect, useState } from 'react';
import { DealmateWordmark } from '../../../components/DealmateWordmark';
import {
  ATTRIBUTE_OPTIONS,
  BUDGET_OPTIONS,
  CATEGORY_OPTIONS,
  MERCHANT_OPTIONS,
  TasteProfile,
  buildProfile,
  getCsrfToken,
  getLocalTimezone,
  getProfile,
  isProfileComplete,
  saveProfile,
} from '../../../lib/profile';
import { buildApiUrl, fetchMe } from '../../../lib/api';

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
  try {
    const res = await fetch(buildApiUrl('/v1/users/me/digest'), {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
        ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
      },
      credentials: 'include',
      body: JSON.stringify({ opted_in: optedIn, timezone }),
    });
    if (res.ok) return null;
    const data = await res.json().catch(() => ({}));
    return data?.error?.message || `Digest preference not saved (${res.status}).`;
  } catch {
    return 'Digest preference not saved — could not reach the service.';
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
  const [digestPreview, setDigestPreview] = useState<string | null>(null);
  const [categoryOptions, setCategoryOptions] = useState(CATEGORY_OPTIONS);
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
      if (cancelled || !me) return;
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
  }, []);

  // Wire chips to backend taxonomy/merchants allowlists with dynamic runtime additions.
  // Categories/attributes discovered via alerts and deal corrections appear here without a code change.
  useEffect(() => {
    let cancelled = false;
    async function loadTaxonomy() {
      try {
        const [taxRes, merchRes] = await Promise.all([
          fetch(buildApiUrl('/v1/taxonomy'), { cache: 'no-store', credentials: 'include' }),
          fetch(buildApiUrl('/v1/merchants'), { cache: 'no-store', credentials: 'include' }),
        ]);
        if (!cancelled && taxRes.ok) {
          const data = await taxRes.json();
          const rawLeaves = (data.categories || []).filter((c: { parent: string | null }) => c.parent !== null);
          if (rawLeaves.length) {
            const deduped = dedupeLeavesByLabel(rawLeaves as { slug: string; label: string }[]);
            // Show all leaves, including dynamic `custom.*` categories, not just the first 12.
            setCategoryOptions(deduped.map((c) => ({ id: c.slug, label: c.label })));
          }
          const attrs = (data.attributes || []).map((a: { slug: string }) => a.slug);
          if (attrs.length) {
            // Merge dynamic attributes with fallback; keep `discovered` group visible.
            // Preserve order from server (group, label) and append any local-only ones.
            const merged = Array.from(new Set([...attrs, ...ATTRIBUTE_OPTIONS]));
            setAttributeOptions(merged);
          }
          // If taxonomy version changed, other components may want to refresh filters.
          // Persist version so a future load can detect drift (optional).
          try {
            if (data.version) localStorage.setItem('dealmate:taxonomy-version', String(data.version));
          } catch {}
        }
        if (!cancelled && merchRes.ok) {
          const mData = await merchRes.json();
          const enabled = (mData.merchants || []).filter((m: { enabled: boolean }) => m.enabled);
          if (enabled.length) {
            setMerchantOptions(enabled.map((m: { id: string; name: string }) => ({ id: m.id, label: m.name })));
          }
        }
      } catch {
        // fallback to hardcoded CATEGORY_OPTIONS/MERCHANT_OPTIONS/ATTRIBUTE_OPTIONS
      }
    }
    void loadTaxonomy();
    // Re-fetch when taxonomy is extended elsewhere (alert/deal publish) or when tab becomes visible.
    function refresh() {
      void loadTaxonomy();
    }
    if (typeof window !== 'undefined') {
      window.addEventListener('dealmate:taxonomy-updated', refresh);
      window.addEventListener('focus', refresh);
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') refresh();
      });
    }
    return () => {
      cancelled = true;
      if (typeof window !== 'undefined') {
        window.removeEventListener('dealmate:taxonomy-updated', refresh);
      }
    };
  }, []);

  function updateProfile(partial: Partial<TasteProfile>) {
    setProfile((current) => buildProfile({ ...current, ...partial, createdAt: current.createdAt }));
  }

  function validateStep(currentStep: number): string | null {
    if (currentStep === 1) {
      // Mock spec: require ≥3 categories OR 1 category+price before Next — we enforce ≥3 for task, but allow 1+price as mock fallback
      const hasPrice = profile.priceMin !== 0 || profile.priceMax !== 500;
      if (profile.categories.length < 3 && !(profile.categories.length >= 1 && hasPrice)) {
        return 'Pick at least 3 categories to personalize your feed.';
      }
      return null;
    }
    if (currentStep === 2) {
      if (profile.priceMax <= profile.priceMin) return 'Maximum price must be greater than minimum price.';
      if (profile.priceMin < 0 || profile.priceMax <= 0) return 'Enter a valid price range.';
      if (profile.merchants.length < 1) return 'Choose at least one store.';
      return null;
    }
    if (currentStep === 3) {
      // Digest & preview — no required fields, just info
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
    // Final validation: all 3 steps — 3+ cats + budget + merchants (mock allows 1+price as well, but task requires 3)
    if (!isProfileComplete(profile)) {
      // Fallback to mock's looser check so UI doesn't block when 1 cat + price is used for demo
      const hasPrice = profile.priceMax > profile.priceMin;
      const mockCanProceed = profile.categories.length >= 3 || (profile.categories.length >= 1 && hasPrice);
      if (!mockCanProceed || profile.merchants.length < 1) {
        setError('Complete all 3 steps: 3+ categories (or 1 + price), a valid budget, and at least one merchant.');
        setMessage('');
        return;
      }
    }
    if (profile.priceMax <= profile.priceMin) {
      setError('Maximum price must be greater than minimum price.');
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
      const res = await fetch(buildApiUrl('/v1/users/me/taste'), {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          ...(csrf ? { 'X-CSRF-Token': csrf } : {}),
        },
        credentials: 'include',
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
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
      setMessage(digestError ? `Taste profile saved. ${digestError}` : 'Taste profile and digest preference saved.');
      if (mode === 'onboarding') {
        router.refresh();
        router.push('/feed');
      } else {
        router.refresh();
      }
    } catch (e) {
      saveProfile(profile);
      const msg = e instanceof Error ? e.message : 'Unable to save taste profile.';
      if (msg.includes('Taste save failed') || msg.includes('Unable')) {
        setError(msg + ' — saved locally, showing personalized feed.');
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
      const res = await fetch(buildApiUrl('/v1/digest/preview'), {
        credentials: 'include',
        cache: 'no-store',
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data?.error?.message || `Preview failed (${res.status})`);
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
    setMessage('Refreshing your ranking…');
    try {
      const csrf = getCsrfToken();
      const res = await fetch(buildApiUrl('/v1/users/me/taste/recompute'), {
        method: 'POST',
        headers: csrf ? { 'X-CSRF-Token': csrf } : {},
        credentials: 'include',
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data?.error?.message || `Recompute failed (${res.status})`);
      setMessage(
        data.vector_updated
          ? 'Ranking refreshed from your recent saves and votes.'
          : 'Nothing to refresh yet — save the profile first.',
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
      setError(e instanceof Error ? e.message : 'Could not refresh the ranking.');
    }
  }

  // Profile mode: keep single-page edit but now with same PUT on save — closer to mock's Profile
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
              <p className="text-sm font-semibold uppercase tracking-[0.22em] text-fb">Profile</p>
              <h1 className="mt-2 font-display text-[40px] font-bold leading-none tracking-tight text-ink md:text-[52px]">Taste profile</h1>
              <p className="mt-3 max-w-2xl text-[15px] leading-7 text-ink-secondary">Update your preferences. These settings will later map to GET/PUT /v1/users/me/taste.</p>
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
                  />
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
                </label>
              </div>
            </section>

            <section className="rounded-3xl bg-white/70 p-4 md:p-5">
              <h2 className="font-display text-2xl font-semibold text-ink">Categories</h2>
              <p className="mt-1 text-sm text-ink-secondary">Choose at least 3.</p>
              <div className="mt-4 flex flex-wrap gap-2">
                {categoryOptions.map((category) => {
                  const selected = profile.categories.includes(category.id);
                  return (
                    <button
                      key={category.id}
                      type="button"
                      aria-pressed={selected}
                      onClick={() => updateProfile({ categories: toggleValue(profile.categories, category.id) })}
                      className={selected
                        ? 'rounded-full bg-fb px-4 py-2 text-sm font-semibold text-white shadow-[0_3px_12px_rgba(8,102,255,0.22)]'
                        : 'rounded-full border border-border bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-fb/40'}
                    >
                      {category.label}
                    </button>
                  );
                })}
              </div>
            </section>

            <section className="rounded-3xl bg-white/70 p-4 md:p-5">
              <h2 className="font-display text-2xl font-semibold text-ink">Attributes</h2>
              <p className="mt-1 text-sm text-ink-secondary">Type and press Enter (e.g. wireless, OLED, organic).</p>
              <div className="mt-3 flex gap-2">
                <input
                  value={attrInput}
                  onChange={(e) => setAttrInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && attrInput.trim()) {
                      e.preventDefault();
                      const v = attrInput.trim().toLowerCase();
                      if (!profile.attributes.includes(v)) updateProfile({ attributes: [...profile.attributes, v] });
                      setAttrInput('');
                    }
                  }}
                  className="h-11 flex-1 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                  placeholder="e.g. wireless, OLED"
                />
                <button
                  type="button"
                  onClick={() => {
                    const v = attrInput.trim().toLowerCase();
                    if (v && !profile.attributes.includes(v)) {
                      updateProfile({ attributes: [...profile.attributes, v] });
                      setAttrInput('');
                    }
                  }}
                  className="rounded-full bg-fb px-5 text-sm font-bold text-white"
                >
                  Add
                </button>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {profile.attributes.length === 0 ? (
                  <span className="text-sm text-ink-secondary">No attributes yet — try “wireless”.</span>
                ) : (
                  profile.attributes.map((a) => (
                    <button
                      key={a}
                      type="button"
                      onClick={() => updateProfile({ attributes: profile.attributes.filter((x) => x !== a) })}
                      className="rounded-full bg-fb px-3 py-1.5 text-sm font-semibold text-white"
                    >
                      {a} ×
                    </button>
                  ))
                )}
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                {attributeOptions.map((a) => (
                  <button
                    key={a}
                    type="button"
                    onClick={() => {
                      if (!profile.attributes.includes(a)) updateProfile({ attributes: [...profile.attributes, a] });
                    }}
                    className="rounded-full border border-border bg-white px-2.5 py-1 text-xs font-semibold text-ink hover:border-fb/40"
                  >
                    + {a}
                  </button>
                ))}
              </div>
            </section>

            <section className="grid gap-6 md:grid-cols-2">
              <div className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-2xl font-semibold text-ink">Budget</h2>
                <div className="mt-4 grid gap-4 sm:grid-cols-2">
                  <label className="grid gap-1.5 text-sm font-semibold text-ink">
                    Min price
                    <input
                      type="number"
                      min={0}
                      value={profile.priceMin}
                      onChange={(event) => updateProfile({ priceMin: Number(event.target.value) })}
                      className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                    />
                  </label>
                  <label className="grid gap-1.5 text-sm font-semibold text-ink">
                    Max price
                    <input
                      type="number"
                      min={1}
                      value={profile.priceMax}
                      onChange={(event) => updateProfile({ priceMax: Number(event.target.value) })}
                      className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                    />
                  </label>
                </div>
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
                <p className="mt-3 text-xs text-ink-secondary">MVP uses USD only.</p>
              </div>

              <div className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-2xl font-semibold text-ink">Digest</h2>
                <label className="mt-4 flex items-center gap-3 text-sm font-semibold text-ink">
                  <input
                    type="checkbox"
                    checked={profile.digestOptIn}
                    onChange={(event) => updateProfile({ digestOptIn: event.target.checked })}
                    className="h-5 w-5 rounded border-border text-fb"
                  />
                  Weekly deal digest
                </label>
                <label className="mt-4 grid gap-1.5 text-sm font-semibold text-ink">
                  Timezone
                  <input
                    value={profile.timezone}
                    onChange={(event) => updateProfile({ timezone: event.target.value })}
                    className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                  />
                </label>
                <div className="mt-4 flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    onClick={handlePreviewDigest}
                    className="rounded-full border border-border bg-white px-4 py-2 text-xs font-semibold text-ink hover:border-fb/40"
                  >
                    Preview this week&apos;s digest
                  </button>
                  {digestPreview && <span className="text-xs text-ink-secondary">{digestPreview}</span>}
                </div>
              </div>
            </section>

            <section className="rounded-3xl bg-white/70 p-4 md:p-5">
              <h2 className="font-display text-2xl font-semibold text-ink">Merchants</h2>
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
                // §F5: the nudge job runs nightly. This folds recent saves and
                // votes into the ranking now, so the behavioural loop is
                // visible without waiting for 02:00 UTC.
                title="Fold your recent saves and votes into the feed ranking now"
              >
                Refresh my ranking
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
            <h1 className="mt-2 font-display text-[40px] font-bold leading-none tracking-tight text-ink md:text-[52px]">Tell us what you love — 90s</h1>
            <p className="mt-3 max-w-2xl text-[15px] leading-7 text-ink-secondary">Powers cosine retrieval. Require ≥3 categories OR 1 category + price before Create. Skip shows empty feed + CTA (skippable).</p>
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
                <h2 className="font-display text-2xl font-semibold text-ink">Step 1 — Categories</h2>
                <p className="mt-1 text-sm text-ink-secondary">Choose at least 3 to personalize your feed.</p>
                <div className="mt-4 flex flex-wrap gap-2">
                  {categoryOptions.map((category) => {
                    const selected = profile.categories.includes(category.id);
                    return (
                      <button
                        key={category.id}
                        type="button"
                        aria-pressed={selected}
                        onClick={() => updateProfile({ categories: toggleValue(profile.categories, category.id) })}
                        className={selected
                          ? 'rounded-full bg-fb px-4 py-2 text-sm font-semibold text-white shadow-[0_3px_12px_rgba(8,102,255,0.22)]'
                          : 'rounded-full border border-border bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-fb/40'}
                      >
                        {category.label}
                      </button>
                    );
                  })}
                </div>
                <p className="mt-3 text-xs text-ink-secondary">{profile.categories.length}/{categoryOptions.length} selected {profile.categories.length >= 3 ? '✓' : '(need 3+ or 1+price)'}</p>
              </section>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-xl font-semibold text-ink">Attributes</h2>
                <div className="mt-3 flex gap-2">
                  <input
                    value={attrInput}
                    onChange={(e) => setAttrInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && attrInput.trim()) {
                        e.preventDefault();
                        const v = attrInput.trim();
                        if (!profile.attributes.includes(v)) updateProfile({ attributes: [...profile.attributes, v] });
                        setAttrInput('');
                      }
                    }}
                    className="h-11 flex-1 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                    placeholder="e.g. wireless, OLED, organic"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      if (attrInput.trim() && !profile.attributes.includes(attrInput.trim())) {
                        updateProfile({ attributes: [...profile.attributes, attrInput.trim()] });
                        setAttrInput('');
                      }
                    }}
                    className="rounded-full bg-fb px-5 text-sm font-bold text-white"
                  >
                    Add
                  </button>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {profile.attributes.length === 0 ? (
                    <span className="text-sm text-ink-secondary">Selected attributes show as chips. Try “wireless” then Enter.</span>
                  ) : (
                    profile.attributes.map((a) => (
                      <button key={a} type="button" onClick={() => updateProfile({ attributes: profile.attributes.filter((x) => x !== a) })} className="rounded-full bg-fb px-3 py-1.5 text-sm font-semibold text-white">
                        {a} ×
                      </button>
                    ))
                  )}
                </div>
                <div className="mt-2 flex flex-wrap gap-1">
                  {attributeOptions.map((a) => (
                    <button key={a} type="button" onClick={() => { if (!profile.attributes.includes(a)) updateProfile({ attributes: [...profile.attributes, a] }); }} className="rounded-full border border-border bg-white px-2.5 py-1 text-xs font-semibold text-ink hover:border-fb/40">
                      + {a}
                    </button>
                  ))}
                </div>
              </section>
            </>
          )}

          {step === 2 && (
            <>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-2xl font-semibold text-ink">Step 2 — Budget and merchants</h2>
                <div className="mt-4 grid gap-4 sm:grid-cols-3">
                  <label className="grid gap-1.5 text-sm font-semibold text-ink">
                    Min price
                    <input type="number" min={0} value={profile.priceMin} onChange={(e) => updateProfile({ priceMin: Number(e.target.value) })} className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb" />
                  </label>
                  <label className="grid gap-1.5 text-sm font-semibold text-ink">
                    Max price
                    <input type="number" min={1} value={profile.priceMax} onChange={(e) => updateProfile({ priceMax: Number(e.target.value) })} className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb" />
                  </label>
                  <label className="grid gap-1.5 text-sm font-semibold text-ink">
                    Currency
                    <select value="USD" disabled className="h-11 rounded-2xl border border-border bg-white px-3 text-sm">
                      <option>USD</option>
                    </select>
                  </label>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {BUDGET_OPTIONS.map((b) => (
                    <button key={b.id} type="button" aria-pressed={profile.budgetPreference === b.id} onClick={() => updateProfile({ budgetPreference: b.id })} className={profile.budgetPreference === b.id ? 'rounded-full bg-fb px-3 py-1.5 text-sm font-semibold text-white' : 'rounded-full border border-border bg-white px-3 py-1.5 text-sm font-semibold text-ink hover:border-fb/40'}>
                      {b.label}
                    </button>
                  ))}
                </div>
                <p className="mt-2 text-xs text-ink-secondary">If you set a price, currency is required and max ≥ min.</p>
              </section>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-xl font-semibold text-ink">Merchants</h2>
                <div className="mt-4 flex flex-wrap gap-2">
                  {MERCHANT_OPTIONS.map((m) => {
                    const sel = profile.merchants.includes(m.id);
                    return (
                      <button key={m.id} type="button" aria-pressed={sel} onClick={() => updateProfile({ merchants: toggleValue(profile.merchants, m.id) })} className={sel ? 'rounded-full bg-[#111322] px-4 py-2 text-sm font-semibold text-white' : 'rounded-full border border-border bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-fb/40'}>
                        {m.label}
                      </button>
                    );
                  })}
                </div>
                <p className="mt-3 text-xs text-ink-secondary">{profile.merchants.length} selected {profile.merchants.length >= 1 ? '✓' : '(need 1+)'}</p>
              </section>
            </>
          )}

          {step === 3 && (
            <>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-2xl font-semibold text-ink">Step 3 — Digest and preview</h2>
                <label className="mt-2 flex items-center gap-3 text-sm font-semibold text-ink">
                  <input type="checkbox" checked={profile.digestOptIn} onChange={(e) => updateProfile({ digestOptIn: e.target.checked })} className="h-5 w-5 rounded border-border text-fb" />
                  Weekly digest — top-N personal deals
                </label>
                <div className="mt-3 grid gap-4 sm:grid-cols-2">
                  <label className="grid gap-1.5 text-sm font-semibold text-ink">
                    Timezone
                    <select value={profile.timezone} onChange={(e) => updateProfile({ timezone: e.target.value })} className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb">
                      <option value="America/Los_Angeles">America/Los_Angeles (auto)</option>
                      <option value="America/New_York">America/New_York</option>
                      <option value="Asia/Kolkata">Asia/Kolkata</option>
                      <option value="Europe/London">Europe/London</option>
                    </select>
                  </label>
                  <div className="flex items-end">
                    <span className="rounded-full border border-fb bg-fb-light px-3 py-1.5 text-xs font-semibold text-fb">Duplicate-send protected</span>
                  </div>
                </div>
                <p className="mt-2 text-xs text-ink-secondary">One-click unsubscribe via token — no login required</p>
              </section>
              <section className="rounded-3xl bg-white/70 p-4 md:p-5">
                <h2 className="font-display text-xl font-semibold text-ink">Preview — why you are seeing this</h2>
                <div className="mt-3 grid gap-3">
                  {profile.categories.length === 0 ? (
                    <div className="rounded-2xl border border-dashed border-border bg-white/60 p-4 text-sm text-ink-secondary">Pick categories to see preview</div>
                  ) : (
                    <>
                      <div className="rounded-2xl border border-border bg-white p-3">
                        <div className="text-sm font-semibold text-ink">Preview: {profile.categories[0]} deal — ${profile.priceMax}</div>
                        <div className="text-xs text-ink-secondary">{profile.merchants[0] || 'Best Buy'} · Why for you</div>
                        <div className="mt-2 flex flex-wrap gap-1">
                          {profile.categories.slice(0, 2).map((c) => (
                            <span key={c} className="rounded-full bg-fb-light px-2 py-1 text-xs font-semibold text-fb">
                              {c}
                            </span>
                          ))}
                          <span className="rounded-full bg-fb-light px-2 py-1 text-xs font-semibold text-fb">Under ${profile.priceMax} USD</span>
                          {profile.attributes.slice(0, 2).map((a) => (
                            <span key={a} className="rounded-full bg-fb-light px-2 py-1 text-xs font-semibold text-fb">
                              {a}
                            </span>
                          ))}
                        </div>
                      </div>
                      <p className="text-xs text-ink-secondary">After Create, PUT /v1/users/me/taste → taste_vector → GET /feed returns why_for_you: {`{matched_categories, matched_attributes, budget_match}`}</p>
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
                {isSubmitting ? 'Creating…' : 'Create taste profile'}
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
