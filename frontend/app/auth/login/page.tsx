'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { FormEvent, useState, useEffect, Suspense } from 'react';
import { DealmateWordmark } from '../../../components/DealmateWordmark';
import { buildApiUrl, safeFetch } from '../../../lib/api';
import { getProfile, saveProfile } from '../../../lib/profile';

interface AuthApiResponse {
  error?: {
    message?: string;
  };
  user?: {
    email: string;
    display_name: string | null;
    onboarding_completed?: boolean;
  };
}

function getSafeNextParam(next: string | null): string | null {
  if (!next) return null;
  // Prevent open redirect - only allow internal paths
  if (!next.startsWith('/') || next.startsWith('//')) return null;
  return next;
}

function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const nextParam = getSafeNextParam(searchParams.get('next'));
  const reason = searchParams.get('reason');
  const isExpired = reason === 'expired';
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [info, setInfo] = useState('');
  const [backendStatus, setBackendStatus] = useState<'checking' | 'ok' | 'down'>('checking');

  useEffect(() => {
    if (isExpired) {
      setInfo('Your session expired. Please sign in again.');
    }
  }, [isExpired]);

  useEffect(() => {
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
    setError('');
    setIsSubmitting(true);
    try {
      const csrf = getCsrfToken();
      const resp = await safeFetch(buildApiUrl('/v1/auth/login'), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(csrf ? { 'x-csrf-token': csrf } : {}),
        },
        credentials: 'include',
        body: JSON.stringify({ email, password }),
      });
      if (!resp) {
        setError(`Unable to reach login service at ${buildApiUrl('/v1/auth/login')} (Failed to fetch). Is backend running? Check ${buildApiUrl('/health')} and ensure FRONTEND_ORIGIN is allowed.`);
        return;
      }
      if (!resp.ok) {
        const data = (await resp.json().catch(() => ({}))) as AuthApiResponse;
        // Including 404. That used to fall through to the localStorage mirror
        // below, from when login was a contract-only stub — but it stopped
        // being one, and the fall-through outlived it: any email plus any
        // 12-character string then produced a signed-in-looking session with
        // no password check at all. It granted no server authority, which is
        // arguably worse, because the UI said "logged in" while every
        // authenticated request kept 401-ing.
        setError(data.error?.message || 'Email or password is incorrect.');
        return;
      } else {
        const data = (await resp.json().catch(() => ({}))) as AuthApiResponse;
        if (data.user) {
          const existing = getProfile();
          saveProfile({
            ...existing,
            email: data.user.email,
            displayName: data.user.display_name || data.user.email.split('@')[0],
          });
          try {
            window.dispatchEvent(new CustomEvent('dealmate:auth-changed'));
            window.dispatchEvent(new CustomEvent('dealmate:profile-updated'));
          } catch {}
          // Honor ?next param if present, but only if onboarding is done. If not onboarded, onboarding takes precedence.
          if (!data.user.onboarding_completed) {
            router.push('/onboarding');
          } else if (nextParam) {
            router.push(nextParam);
          } else {
            router.push('/feed');
          }
          // Ensure server components re-read cookies (session) and header updates
          router.refresh();
          return;
        }
        // ok but no user — fall through to error handled below
        setError(data.error?.message || 'Unable to log in.');
        return;
      }
    } catch (err) {
      // Unreachable backend is a failure to log in, not a licence to pretend.
      const apiUrl = buildApiUrl('/v1/auth/login');
      const healthUrl = buildApiUrl('/health');
      const details = err instanceof Error ? err.message : String(err);
      if (details.includes('Failed to fetch') || details.includes('NetworkError') || details.includes('Load failed')) {
        setError(`Unable to reach login service at ${apiUrl} (${details}). Is backend running? Check ${healthUrl} and ensure FRONTEND_ORIGIN=${typeof window !== 'undefined' ? window.location.origin : 'http://localhost:3000'} is allowed.`);
      } else {
        setError(`Login failed: ${details} (API: ${apiUrl})`);
      }
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-[560px] items-center px-4 py-10 md:px-6">
      <section className="glass glass-edge w-full rounded-[28px] p-6 md:p-8">
        <div className="flex items-center justify-between gap-4">
          <DealmateWordmark href="/feed" />
          <Link className="text-sm font-semibold text-fb" href="/auth/signup">Sign up</Link>
        </div>
        <div className="mt-8">
          <p className="mb-3 text-sm font-semibold uppercase tracking-[0.22em] text-fb">Welcome back</p>
          <h1 className="font-display text-[40px] font-bold tracking-tight text-ink">Log in</h1>
          <p className="mt-2 text-sm text-ink-secondary">Use the email and password from your Dealmate account.</p>
          {info && (
            <p className="mt-3 rounded-2xl bg-fb-light px-3 py-2 text-sm font-medium text-fb" role="status">
              {info}
            </p>
          )}
          {backendStatus === 'down' && (
            <p className="mt-3 rounded-2xl bg-discount-bg px-3 py-2 text-sm font-medium text-discount" role="alert">
              Backend unreachable at {buildApiUrl('/health')}. Run <code className="rounded bg-white/70 px-1">docker compose up</code> to start it.
            </p>
          )}
        </div>
        <form onSubmit={handleSubmit} className="mt-6 grid gap-4" aria-describedby={error ? 'login-error' : undefined}>
          <label className="grid gap-1.5 text-sm font-semibold text-ink">
            Email
            <input
              type="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              className="h-11 rounded-2xl border border-border bg-white px-3 text-sm outline-none focus:border-fb"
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
              autoComplete="current-password"
            />
          </label>
          {error && (
            <p id="login-error" className="rounded-2xl bg-discount-bg px-3 py-2 text-sm font-medium text-discount" role="alert">
              {error}
            </p>
          )}
          <button
            disabled={isSubmitting}
            className="h-11 rounded-full bg-fb px-5 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.28)] hover:bg-fb-hover disabled:opacity-60"
          >
            {isSubmitting ? 'Signing in…' : 'Continue'}
          </button>
        </form>
        <p className="mt-5 text-sm text-ink-secondary">
          New to Dealmate? <Link className="font-semibold text-fb" href="/auth/signup">Create a profile</Link>
        </p>
      </section>
    </main>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={<div className="mx-auto flex min-h-screen w-full max-w-[560px] items-center px-4 py-10"><p className="text-sm text-ink-secondary">Loading…</p></div>}>
      <LoginForm />
    </Suspense>
  );
}
