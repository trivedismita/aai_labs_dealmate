'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import React, { FormEvent, useState, Suspense } from 'react';
import { DealmateWordmark } from '../../../components/DealmateWordmark';
import { buildApiUrl, safeFetch } from '../../../lib/api';
import { saveProfile } from '../../../lib/profile';

interface AuthApiResponse {
  error?: {
    message?: string;
  };
}

function getSafeNextParam(next: string | null): string | null {
  if (!next) return null;
  if (!next.startsWith('/') || next.startsWith('//')) return null;
  return next;
}

function SignupForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const nextParam = getSafeNextParam(searchParams.get('next'));
  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [backendStatus, setBackendStatus] = useState<'checking' | 'ok' | 'down'>('checking');

  // Slickdeals-like public feed means signup can be attempted anytime, but if backend is down we show banner
  // to avoid cryptic "Unable to reach" after submit.
  // eslint-disable-next-line react-hooks/set-state-in-effect -- initial mount check
  React.useEffect(() => {
    let cancelled = false;
    async function checkHealth() {
      const res = await safeFetch(buildApiUrl('/health'), { cache: 'no-store' });
      if (!cancelled) setBackendStatus(res && res.ok ? 'ok' : 'down');
    }
    void checkHealth();
    return () => { cancelled = true; };
  }, []);

  function getCsrfToken(): string | null {
    if (typeof document === 'undefined') return null;
    const match = document.cookie.match(/(?:^|;\s*)dealmate_csrf=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : null;
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!email.includes('@')) {
      setError('Enter a valid email address.');
      return;
    }
    // 1P hardened: sync with backend MIN_PASSWORD_LENGTH 12 per fb5ef93
    if (password.length < 12) {
      setError('Use at least 12 characters for the password.');
      return;
    }
    setError('');
    setIsSubmitting(true);
    try {
      const csrf = getCsrfToken();
      const resp = await safeFetch(buildApiUrl('/v1/users'), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(csrf ? { 'x-csrf-token': csrf } : {}),
        },
        credentials: 'include',
        body: JSON.stringify({ email, display_name: displayName || email.split('@')[0], password }),
      });
      if (!resp) {
        setError(`Unable to reach signup service at ${buildApiUrl('/v1/users')} (Failed to fetch). Is backend running? Try: docker compose up — backend should be at ${buildApiUrl('/health')}`);
        return;
      }
      // `&& resp.status !== 404` used to be here, letting a 404 continue to
      // onboarding as though the account had been created. That dated from
      // when POST /v1/users was a stub; it is real now, so a non-2xx means no
      // account exists and sending the user onward would be a lie they only
      // discover when their next sign-in fails.
      if (!resp.ok) {
        const data = (await resp.json().catch(() => ({}))) as AuthApiResponse;
        setError(data.error?.message || 'Unable to create account.');
        return;
      }

      // Sync header with session: persist display_name/email so UserMenu shows correct initial (not hard-coded K)
      // Save with updatedAt now so header can read immediately
      saveProfile({ displayName: displayName || email.split('@')[0], email, categories: [] });
      try {
        window.dispatchEvent(new CustomEvent('dealmate:auth-changed'));
        window.dispatchEvent(new CustomEvent('dealmate:profile-updated'));
        // Also persist for other tabs
        localStorage.setItem('dealmate:auth-updated-at', String(Date.now()));
      } catch {}

      // Honor next param only if it's onboarding or feed - onboarding is default after signup
      if (nextParam && nextParam !== '/auth/login' && nextParam !== '/auth/signup' && nextParam !== '/onboarding') {
        router.push('/onboarding');
      } else {
        router.push('/onboarding');
      }
      router.refresh();
      return;
    } catch (err) {
      // No fall-through: an unreachable server means no account was created,
      // and routing to onboarding would have the user configure a profile that
      // has nowhere to be saved.
      const apiUrl = buildApiUrl('/v1/users');
      const healthUrl = buildApiUrl('/health');
      const details = err instanceof Error ? err.message : String(err);
      // Failed to fetch is typical when backend not running or CORS blocks credentials
      if (details.includes('Failed to fetch') || details.includes('NetworkError') || details.includes('Load failed')) {
        setError(`Unable to reach signup service at ${apiUrl} (${details}). Is backend running? Try: docker compose up — backend should be at ${healthUrl} and FRONTEND_ORIGIN=${typeof window !== 'undefined' ? window.location.origin : 'http://localhost:3000'} must be in ALLOWED_ORIGINS.`);
      } else {
        setError(`Signup failed: ${details} (API: ${apiUrl})`);
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-[920px] items-center px-4 py-10 md:px-6">
      <section className="glass glass-edge w-full rounded-[28px] p-6 md:p-10">
        <div className="flex items-center justify-between gap-4">
          <DealmateWordmark href="/feed" />
          <Link
            className="rounded-full border border-border bg-white px-4 py-2 text-sm font-semibold text-ink hover:border-fb/40"
            href="/auth/login"
          >
            Log in
          </Link>
        </div>

        <div className="mt-8 grid gap-8 md:grid-cols-[1.05fr_0.95fr] md:items-start">
          <div>
            <p className="mb-3 text-sm font-semibold uppercase tracking-[0.22em] text-fb">Personalized deal agent</p>
            <h1 className="font-display text-[42px] font-bold leading-[0.95] tracking-tight text-ink md:text-[56px]">
              Create your deal profile
            </h1>
            <p className="mt-4 max-w-md text-[15px] leading-7 text-ink-secondary">
              Sign up with email and password, then tell Dealmate what categories, stores, and price ranges matter to you.
            </p>
            {backendStatus === 'down' && (
              <p className="mt-4 rounded-2xl bg-discount-bg px-3 py-2 text-sm font-medium text-discount" role="alert">
                Backend unreachable at {buildApiUrl('/health')}. Run <code className="rounded bg-white/70 px-1">docker compose up</code> or check NEXT_PUBLIC_API_BASE and FRONTEND_ORIGIN CORS.
              </p>
            )}
            <p className="mt-5 text-sm text-ink-secondary">
              Already have an account? <Link className="font-semibold text-fb" href="/auth/login">Log in</Link>
            </p>
          </div>

          <form
            onSubmit={handleSubmit}
            className="rounded-3xl bg-white/75 p-5 shadow-floating"
            aria-describedby={error ? 'signup-error' : undefined}
          >
            <div className="grid gap-4">
              <label className="grid gap-1.5 text-sm font-semibold text-ink">
                Display name
                <input
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                  placeholder="Your name"
                  autoComplete="name"
                />
              </label>
              <label className="grid gap-1.5 text-sm font-semibold text-ink">
                Email
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                  placeholder="you@example.com"
                  autoComplete="email"
                />
              </label>
              <label className="grid gap-1.5 text-sm font-semibold text-ink">
                Password
                <input
                  type="password"
                  required
                  minLength={12}
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
                  placeholder="At least 12 characters"
                  autoComplete="new-password"
                />
              </label>
              {error && (
                <p id="signup-error" className="rounded-2xl bg-discount-bg px-3 py-2 text-sm font-medium text-discount" role="alert">
                  {error}
                </p>
              )}
              <button
                disabled={isSubmitting}
                className="mt-1 h-11 rounded-full bg-fb px-5 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.28)] hover:bg-fb-hover disabled:opacity-60"
              >
                {isSubmitting ? 'Creating…' : 'Continue to onboarding'}
              </button>
            </div>
          </form>
        </div>
      </section>
    </main>
  );
}

export default function SignupPage() {
  return (
    <Suspense fallback={<div className="mx-auto flex min-h-screen w-full max-w-[920px] items-center px-4 py-10"><p className="text-sm text-ink-secondary">Loading…</p></div>}>
      <SignupForm />
    </Suspense>
  );
}
