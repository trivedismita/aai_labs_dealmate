'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useEffect, useState } from 'react';
import { DealmateWordmark } from '../../../components/DealmateWordmark';
import {
  CATEGORY_OPTIONS,
  MERCHANT_OPTIONS,
  TasteProfile,
  buildProfile,
  getLocalTimezone,
  getProfile,
  isProfileComplete,
  saveProfile,
} from '../../../lib/profile';

type Mode = 'onboarding' | 'profile';

interface ProfileFormProps {
  mode: Mode;
}

function toggleValue(values: string[], value: string) {
  return values.includes(value) ? values.filter((item) => item !== value) : [...values, value];
}

export function ProfileForm({ mode }: ProfileFormProps) {
  const router = useRouter();
  const [profile, setProfile] = useState<TasteProfile>(() => buildProfile({ timezone: 'America/Los_Angeles' }));
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const existing = getProfile();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- hydrate client-only localStorage profile after mount
    setProfile(buildProfile({ ...existing, timezone: existing?.timezone || getLocalTimezone() }));
  }, []);

  function updateProfile(partial: Partial<TasteProfile>) {
    setProfile((current) => buildProfile({ ...current, ...partial, createdAt: current.createdAt }));
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // 1P hardened: require 3 cats + valid price range + 1 merchant (was bypassable OR)
    if (!isProfileComplete(profile)) {
      setError('Choose at least 3 categories, set min < max price, and pick at least 1 merchant.');
      setMessage('');
      return;
    }
    if (profile.priceMax <= profile.priceMin || profile.priceMin < 0 || profile.priceMax > 100000) {
      setError('Maximum price must be greater than minimum price (0-100000).');
      setMessage('');
      return;
    }
    saveProfile(profile);
    setError('');
    setMessage('Taste profile saved.');
    if (mode === 'onboarding') router.push('/feed');
  }

  const title = mode === 'onboarding' ? 'Tune your feed' : 'Taste profile';
  const eyebrow = mode === 'onboarding' ? 'Step 2 of 2' : 'Profile';
  const description = mode === 'onboarding'
    ? 'Pick the categories, stores, and price range Dealmate should prioritize.'
    : 'Update your preferences. These settings will later map to GET/PUT /v1/users/me/taste.';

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
            <p className="text-sm font-semibold uppercase tracking-[0.22em] text-fb">{eyebrow}</p>
            <h1 className="mt-2 font-display text-[40px] font-bold leading-none tracking-tight text-ink md:text-[52px]">{title}</h1>
            <p className="mt-3 max-w-2xl text-[15px] leading-7 text-ink-secondary">{description}</p>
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
                  placeholder="Smita"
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
            <p className="mt-1 text-sm text-ink-secondary">Choose at least 3, or 1 category with a price range.</p>
            <div className="mt-4 flex flex-wrap gap-2">
              {CATEGORY_OPTIONS.map((category) => {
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
            </div>
          </section>

          <section className="rounded-3xl bg-white/70 p-4 md:p-5">
            <h2 className="font-display text-2xl font-semibold text-ink">Merchants</h2>
            <div className="mt-4 flex flex-wrap gap-2">
              {MERCHANT_OPTIONS.map((merchant) => {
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
            <button className="rounded-full bg-fb px-6 py-3 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.28)] hover:bg-fb-hover">
              {mode === 'onboarding' ? 'Save and view feed' : 'Save profile'}
            </button>
            {mode === 'onboarding' && (
              <Link href="/feed" className="rounded-full border border-border bg-white px-6 py-3 text-sm font-bold text-ink hover:border-fb/40">
                Skip for now
              </Link>
            )}
          </div>
        </form>
      </section>
    </main>
  );
}
