'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useState } from 'react';
import { DealmateWordmark } from '../../../components/DealmateWordmark';
import { buildApiUrl } from '../../../lib/api';

interface AuthApiResponse {
  error?: {
    message?: string;
  };
}

function getCsrfToken(): string | null {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(/(?:^|;\s*)dealmate_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

export default function SignupPage() {
  const router = useRouter();
  const [email, setEmail] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!email.includes('@')) {
      setError('Enter a valid email address.');
      return;
    }
    if (password.length < 12) {
      setError('Use at least 12 characters for the password.');
      return;
    }

    setError('');
    setIsSubmitting(true);
    try {
      const csrf = getCsrfToken();
      const response = await fetch(buildApiUrl('/v1/users'), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(csrf ? { 'x-csrf-token': csrf } : {}),
        },
        credentials: 'include',
        body: JSON.stringify({ email, display_name: displayName || null, password }),
      });
      const data = (await response.json()) as AuthApiResponse;

      if (!response.ok) {
        setError(data.error?.message || 'Unable to create account.');
        return;
      }

      router.push('/onboarding');
    } catch {
      setError('Unable to reach the signup service.');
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
                  placeholder="Smita"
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
                className="mt-1 h-11 rounded-full bg-fb px-5 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.28)] hover:bg-fb-hover disabled:cursor-not-allowed disabled:opacity-65"
              >
                {isSubmitting ? 'Creating account…' : 'Create account'}
              </button>
            </div>
          </form>
        </div>
      </section>
    </main>
  );
}
