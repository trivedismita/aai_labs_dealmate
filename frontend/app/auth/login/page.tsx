'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useState } from 'react';
import { DealmateWordmark } from '../../../components/DealmateWordmark';
import { getProfile, saveProfile } from '../../../lib/profile';

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');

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
    try {
      const csrf = getCsrfToken();
      const resp = await fetch('/v1/auth/login', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(csrf ? { 'x-csrf-token': csrf } : {}),
        },
        body: JSON.stringify({ email, password }),
      });
      if (!resp.ok && resp.status !== 404) {
        const data = await resp.json().catch(() => ({}));
        if (data?.error?.message) {
          setError(data.error.message);
          return;
        }
      }
    } catch {
      // Contract-only at 30d4b65, fallback to localStorage
    }
    const existing = getProfile();
    saveProfile({ ...existing, email, displayName: existing?.displayName || email.split('@')[0] });
    router.push(existing ? '/feed' : '/onboarding');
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
          <p className="mt-2 text-sm text-ink-secondary">Local stub until the backend auth endpoint is wired.</p>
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
          <button className="h-11 rounded-full bg-fb px-5 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.28)] hover:bg-fb-hover">
            Continue
          </button>
        </form>
        <p className="mt-5 text-sm text-ink-secondary">
          New to Dealmate? <Link className="font-semibold text-fb" href="/auth/signup">Create a profile</Link>
        </p>
      </section>
    </main>
  );
}
