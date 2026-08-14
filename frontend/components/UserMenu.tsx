'use client';

import { useEffect, useState, useRef } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { buildApiUrl, fetchMe } from '../lib/api';
import { getDisplayName, getProfile } from '../lib/profile';

function initialFrom(name: string, email: string): string {
  const s = (name && name !== 'there' ? name : email) || 'there';
  return s.trim().charAt(0).toUpperCase() || 'U';
}

export function UserMenu() {
  const router = useRouter();
  const [displayName, setDisplayName] = useState('there');
  const [email, setEmail] = useState('');
  // Unknown until /me answers, so the first paint commits to neither state and
  // a signed-in user never sees a "Log in" link flash.
  const [signedIn, setSignedIn] = useState<boolean | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // Sync with session: try API first, fallback to localStorage
  useEffect(() => {
    let cancelled = false;
    async function load() {
      const me = await fetchMe();
      if (cancelled) return;
      if (me) {
        setSignedIn(true);
        setDisplayName(me.user.display_name || me.user.email.split('@')[0]);
        setEmail(me.user.email);
        return;
      }
      // No session. localStorage may still hold a profile from a signup that
      // happened while the API was down, so the menu is not empty offline.
      const p = getProfile();
      setSignedIn(Boolean(p));
      if (p) {
        setDisplayName(p.displayName || p.email.split('@')[0] || 'there');
        setEmail(p.email);
      } else {
        setDisplayName(getDisplayName());
      }
    }
    load();
    // also sync when localStorage changes (signup/login writes)
    const onStorage = () => {
      const p = getProfile();
      if (p) {
        setDisplayName(p.displayName || p.email.split('@')[0] || 'there');
        setEmail(p.email);
      }
    };
    window.addEventListener('storage', onStorage);
    return () => {
      cancelled = true;
      window.removeEventListener('storage', onStorage);
    };
  }, []);

  useEffect(() => {
    function onClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    if (open) document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, [open]);

  async function handleLogout() {
    try {
      const csrf = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
      const token = csrf ? decodeURIComponent(csrf[1]) : '';
      await fetch(buildApiUrl('/v1/auth/logout'), {
        method: 'POST',
        credentials: 'include',
        headers: token ? { 'X-CSRF-Token': token } : {},
      });
    } catch {}
    try {
      window.localStorage.removeItem('dealmate.profile.v1');
    } catch {}
    setOpen(false);
    setSignedIn(false);
    router.push('/auth/login');
    router.refresh();
  }

  async function handleDeleteAccount() {
    // Irreversible and one click from a menu, so it asks. The confirm text says
    // what survives, because "delete everything" would not be true — corrections
    // are anonymised and kept (§4 retention).
    const confirmed = window.confirm(
      `Permanently delete ${email || 'your account'}?\n\n` +
        'Your profile, saved deals, alerts and digest settings are removed. ' +
        'Corrections you made to deal data are kept but no longer linked to you.\n\n' +
        'This cannot be undone.',
    );
    if (!confirmed) return;

    setDeleting(true);
    try {
      const csrf = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
      const token = csrf ? decodeURIComponent(csrf[1]) : '';
      const res = await fetch(buildApiUrl('/v1/users/me'), {
        method: 'DELETE',
        credentials: 'include',
        headers: token ? { 'X-CSRF-Token': token } : {},
      });
      if (!res.ok && res.status !== 204) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body?.error?.message || `Could not delete the account (${res.status})`);
      }
      try {
        window.localStorage.removeItem('dealmate.profile.v1');
      } catch {}
      setOpen(false);
      setSignedIn(false);
      router.push('/auth/signup');
      router.refresh();
    } catch (err) {
      window.alert(err instanceof Error ? err.message : String(err));
    } finally {
      setDeleting(false);
    }
  }

  const initial = initialFrom(displayName, email);

  if (signedIn === false) {
    return (
      <div className="flex items-center gap-2">
        <Link
          href="/auth/login"
          className="rounded-full border border-border bg-white px-4 py-1.5 text-sm font-semibold text-ink hover:border-fb/40"
        >
          Log in
        </Link>
        <Link
          href="/auth/signup"
          className="rounded-full bg-fb px-4 py-1.5 text-sm font-semibold text-white hover:bg-fb-hover"
        >
          Sign up
        </Link>
      </div>
    );
  }

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen((v) => !v)}
        aria-label="Account menu"
        aria-haspopup="menu"
        aria-expanded={open}
        className="flex h-8 w-8 items-center justify-center rounded-full bg-fb-light text-sm font-bold text-fb ring-1 ring-border hover:bg-fb/10"
        title={displayName !== 'there' ? `${displayName} (${email})` : email || 'Account'}
      >
        {initial}
      </button>
      {open && (
        <div
          role="menu"
          className="absolute right-0 mt-2 w-52 rounded-2xl border border-border bg-white p-1 shadow-floating"
        >
          <div className="px-3 py-2">
            <p className="text-sm font-semibold text-ink truncate">{displayName !== 'there' ? displayName : email || 'Account'}</p>
            {email && <p className="text-xs text-ink-secondary truncate">{email}</p>}
          </div>
          <div className="my-1 border-t border-border" />
          <Link
            role="menuitem"
            href="/profile"
            onClick={() => setOpen(false)}
            className="block w-full rounded-xl px-3 py-2 text-left text-sm font-semibold text-ink hover:bg-ink/5"
          >
            Taste profile
          </Link>
          <button
            role="menuitem"
            onClick={handleLogout}
            className="w-full rounded-xl px-3 py-2 text-left text-sm font-semibold text-ink hover:bg-ink/5"
          >
            Log out
          </button>
          <div className="my-1 border-t border-border" />
          <button
            role="menuitem"
            onClick={handleDeleteAccount}
            disabled={deleting}
            className="w-full rounded-xl px-3 py-2 text-left text-sm font-semibold text-discount hover:bg-discount-bg/50 disabled:opacity-60"
          >
            {deleting ? 'Deleting…' : 'Delete account'}
          </button>
        </div>
      )}
    </div>
  );
}
