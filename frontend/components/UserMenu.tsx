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
  const ref = useRef<HTMLDivElement>(null);

  // Sync with session: try API first, fallback to localStorage
  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const res = await fetch(buildApiUrl('/v1/users/me'), { credentials: 'include', cache: 'no-store' });
        if (res.ok) {
          const data = (await res.json()) as { email?: string; display_name?: string | null; displayName?: string | null };
          const apiName = data.display_name ?? data.displayName ?? null;
          const apiEmail = data.email ?? '';
          if (!cancelled) {
            if (apiName) setDisplayName(apiName);
            else if (apiEmail) setDisplayName(apiEmail.split('@')[0]);
            if (apiEmail) setEmail(apiEmail);
            return;
          }
        }
      } catch {}
      // fallback to localStorage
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
          className="absolute right-0 mt-2 w-48 rounded-2xl border border-border bg-white p-1 shadow-floating"
        >
          <div className="px-3 py-2">
            <p className="text-sm font-semibold text-ink truncate">{displayName !== 'there' ? displayName : email || 'Account'}</p>
            {email && <p className="text-xs text-ink-secondary truncate">{email}</p>}
          </div>
          <div className="my-1 border-t border-border" />
          <button
            role="menuitem"
            onClick={handleLogout}
            className="w-full rounded-xl px-3 py-2 text-left text-sm font-semibold text-ink hover:bg-ink/5"
          >
            Log out
          </button>
        </div>
      )}
    </div>
  );
}
