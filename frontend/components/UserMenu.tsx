'use client';

import { useEffect, useState, useRef } from 'react';
import { useRouter } from 'next/navigation';
import { buildApiUrl } from '../lib/api';
import { getDisplayName, getProfile } from '../lib/profile';

function initialFrom(name: string, email: string): string {
  const s = (name && name !== 'there' ? name : email) || 'there';
  return s.trim().charAt(0).toUpperCase() || 'U';
}

export function UserMenu() {
  const router = useRouter();
  const [displayName, setDisplayName] = useState('there');
  const [email, setEmail] = useState('');
  const [open, setOpen] = useState(false);
  // Deletion asks twice, in place. A destructive, irreversible action one click
  // from a menu that is otherwise all navigation is too easy to hit by accident.
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState('');
  const ref = useRef<HTMLDivElement>(null);

  // Sync with session: try API first, fallback to localStorage
  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const { safeFetch } = await import('../lib/api');
        const res = await safeFetch(buildApiUrl('/v1/users/me'), { credentials: 'include', cache: 'no-store' });
        if (res && res.ok) {
          const data = (await res.json().catch(() => null)) as { email?: string; display_name?: string | null; displayName?: string | null; user?: { email: string; display_name: string | null } } | null;
          if (data) {
            const user = (data as any).user ?? data;
            const apiName = (user as any).display_name ?? (user as any).displayName ?? null;
            const apiEmail = (user as any).email ?? '';
            if (!cancelled) {
              if (apiName) setDisplayName(apiName);
              else if (apiEmail) setDisplayName(apiEmail.split('@')[0]);
              if (apiEmail) setEmail(apiEmail);
              return;
            }
          }
        }
      } catch {}
      // fallback to localStorage — critical for post-signup where API might be 401 due to cookie forwarding delay
      if (!cancelled) {
        const p = getProfile();
        if (p) {
          setDisplayName(p.displayName || p.email.split('@')[0] || 'there');
          setEmail(p.email);
        } else {
          setDisplayName(getDisplayName());
        }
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
    const onAuthChanged = () => {
      void load();
    };
    window.addEventListener('storage', onStorage);
    window.addEventListener('dealmate:auth-changed', onAuthChanged as EventListener);
    window.addEventListener('dealmate:profile-updated', onAuthChanged as EventListener);
    return () => {
      cancelled = true;
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('dealmate:auth-changed', onAuthChanged as EventListener);
      window.removeEventListener('dealmate:profile-updated', onAuthChanged as EventListener);
    };
  }, []);

  useEffect(() => {
    function onClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    }
    if (open) document.addEventListener('mousedown', onClick);
    return () => document.removeEventListener('mousedown', onClick);
  }, [open]);

  async function handleDelete() {
    setDeleting(true);
    try {
      // §6.1: deletion is a mutating request, so it carries the double-submit
      // CSRF token like every other one. Without it the server answers 403 and
      // the account survives — which would look like a silent failure.
      const csrf = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
      const token = csrf ? decodeURIComponent(csrf[1]) : '';
      const res = await fetch(buildApiUrl('/v1/users/me'), {
        method: 'DELETE',
        credentials: 'include',
        headers: token ? { 'X-CSRF-Token': token } : {},
      });
      if (!res.ok && res.status !== 204) {
        setDeleting(false);
        setConfirmDelete(false);
        setError('Could not delete the account. Please try again.');
        return;
      }
    } catch {
      setDeleting(false);
      setConfirmDelete(false);
      setError('Could not reach the server.');
      return;
    }
    try {
      window.localStorage.removeItem('dealmate.profile.v1');
    } catch {}
    try {
      window.dispatchEvent(new CustomEvent('dealmate:auth-changed'));
    } catch {}
    setOpen(false);
    router.push('/auth/signup');
    router.refresh();
  }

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
    try {
      window.dispatchEvent(new CustomEvent('dealmate:auth-changed'));
    } catch {}
    setOpen(false);
    router.push('/auth/login');
    router.refresh();
  }

  const initial = initialFrom(displayName, email);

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
          className="absolute right-0 mt-2 w-56 rounded-2xl border border-border bg-white p-1 shadow-floating"
        >
          {email && (
            <div className="truncate px-3 pb-1 pt-2 text-xs text-ink-secondary" title={email}>
              {email}
            </div>
          )}

          <button
            role="menuitem"
            onClick={() => {
              setOpen(false);
              router.push('/profile');
            }}
            className="w-full rounded-xl px-3 py-2 text-left text-sm font-semibold text-ink hover:bg-ink/5"
          >
            Taste profile
          </button>
          <button
            role="menuitem"
            onClick={() => {
              setOpen(false);
              router.push('/alerts');
            }}
            className="w-full rounded-xl px-3 py-2 text-left text-sm font-semibold text-ink hover:bg-ink/5"
          >
            Alerts
          </button>

          <div className="my-1 h-px bg-border" />

          <button
            role="menuitem"
            onClick={handleLogout}
            className="w-full rounded-xl px-3 py-2 text-left text-sm font-semibold text-ink hover:bg-ink/5"
          >
            Log out
          </button>

          {confirmDelete ? (
            <div className="rounded-xl bg-discount-bg px-3 py-2">
              <p className="text-xs font-semibold text-discount">
                Delete your account permanently? Saved deals and alerts go with it.
              </p>
              <div className="mt-2 flex gap-2">
                <button
                  role="menuitem"
                  onClick={handleDelete}
                  disabled={deleting}
                  className="rounded-lg bg-discount px-2 py-1 text-xs font-bold text-white disabled:opacity-60"
                >
                  {deleting ? 'Deleting…' : 'Yes, delete'}
                </button>
                <button
                  onClick={() => setConfirmDelete(false)}
                  className="rounded-lg px-2 py-1 text-xs font-semibold text-ink hover:bg-ink/5"
                >
                  Cancel
                </button>
              </div>
            </div>
          ) : (
            <button
              role="menuitem"
              onClick={() => {
                setError('');
                setConfirmDelete(true);
              }}
              className="w-full rounded-xl px-3 py-2 text-left text-sm font-semibold text-discount hover:bg-discount-bg"
            >
              Delete account
            </button>
          )}

          {error && (
            <p role="alert" className="px-3 py-2 text-xs font-semibold text-discount">
              {error}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
