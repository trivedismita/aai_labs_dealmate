'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { FormEvent, useState } from 'react';
import { DealmateWordmark } from '../../../components/DealmateWordmark';
import { getProfile, saveProfile } from '../../../lib/profile';

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState('');

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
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
        <form onSubmit={handleSubmit} className="mt-6 grid gap-4">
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
