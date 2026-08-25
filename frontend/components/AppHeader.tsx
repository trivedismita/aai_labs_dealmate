'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { DealmateWordmark } from './DealmateWordmark';
import { UserMenu } from './UserMenu';
import { fetchMe } from '../lib/api';

type TasteHint = {
  categories?: string[];
};

export function AppHeader() {
  const router = useRouter();
  const [isAuthenticated, setIsAuthenticated] = useState<boolean | null>(null);
  const [tasteCategories, setTasteCategories] = useState<string[]>([]);
  const [hasExpiredHint, setHasExpiredHint] = useState(false);

  function getHasSessionHint(): boolean {
    if (typeof document === 'undefined') return false;
    const hasCsrf = document.cookie.includes('dealmate_csrf=');
    let hasLocal = false;
    try {
      hasLocal = !!window.localStorage.getItem('dealmate.profile.v1');
    } catch {}
    return hasCsrf || hasLocal;
  }

  function goToLogin() {
    // Use both router and hard navigation fallback for Turbopack dev reliability
    try {
      router.push('/auth/login');
    } catch {}
    // Fallback to full page load if Next router doesn't navigate (e.g., HMR edge)
    if (typeof window !== 'undefined') {
      setTimeout(() => {
        if (window.location.pathname !== '/auth/login') {
          window.location.href = '/auth/login';
        }
      }, 100);
    }
  }

  function goToSignup() {
    try {
      router.push('/auth/signup');
    } catch {}
    if (typeof window !== 'undefined') {
      setTimeout(() => {
        if (window.location.pathname !== '/auth/signup') {
          window.location.href = '/auth/signup';
        }
      }, 100);
    }
  }

  useEffect(() => {
    let cancelled = false;
    async function checkAuth() {
      let me: any = null;
      let isNetworkError = false;
      try {
        // Use direct fetch to differentiate 401 (expired) vs network down (backend unreachable)
        // fetchMe uses safeFetch which swallows to null for both; we need raw status here.
        const { buildApiUrl, safeFetch } = await import('../lib/api');
        // Try raw fetch first to get status code
        let res: Response | null = null;
        try {
          res = await fetch(buildApiUrl('/v1/users/me'), { credentials: 'include', cache: 'no-store' });
        } catch {
          // Network failure — try safeFetch fallback which handles patched fetch
          const { safeFetch: sf } = await import('../lib/api');
          res = await sf(buildApiUrl('/v1/users/me'), { credentials: 'include', cache: 'no-store' });
          if (!res) isNetworkError = true;
        }
        if (res) {
          if (res.ok) {
            try {
              me = await res.json();
            } catch {
              me = null;
            }
          } else if (res.status === 401) {
            me = null;
            isNetworkError = false;
          } else if (res.status === 0 || res.status === 502) {
            // Backend unreachable via our proxy routes returns 502
            isNetworkError = true;
            me = null;
          } else {
            me = null;
          }
        } else {
          isNetworkError = true;
        }
      } catch {
        isNetworkError = true;
      }

      if (cancelled) return;

      // If network error but we have local session hint (csrf or localStorage), treat as still authenticated
      // so header doesn't flash to logged-out after signup when backend briefly down.
      const hasHint = getHasSessionHint();
      const authed = !!me || (isNetworkError && hasHint);

      setIsAuthenticated(authed);
      if (me) {
        const taste = (me?.taste_profile ?? {}) as TasteHint;
        let cats = Array.isArray(taste.categories) ? taste.categories : [];
        // Fallback to localStorage if server taste empty (just after onboarding save, DB may lag)
        if (cats.length === 0) {
          try {
            const { getProfile } = await import('../lib/profile');
            const p = getProfile();
            if (p?.categories?.length) cats = p.categories;
          } catch {}
        }
        setTasteCategories(cats);
        setHasExpiredHint(false);
      } else if (isNetworkError && hasHint) {
        // Keep categories from localStorage
        try {
          const { getProfile } = await import('../lib/profile');
          const p = getProfile();
          setTasteCategories(p?.categories ?? []);
        } catch {
          setTasteCategories([]);
        }
        setHasExpiredHint(false);
      } else {
        setTasteCategories([]);
        // If fetchMe null but we have csrf/localStorage, it's expired session case
        setHasExpiredHint(hasHint);
      }
    }
    void checkAuth();
    // Re-check when storage changes (login/logout writes profile) and on focus/visibility
    const onStorage = () => {
      void checkAuth();
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') void checkAuth();
    };
    const onTasteUpdated = () => {
      void checkAuth();
    };
    window.addEventListener('storage', onStorage);
    window.addEventListener('dealmate:auth-changed', onStorage as EventListener);
    window.addEventListener('dealmate:taste-updated', onTasteUpdated as EventListener);
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      cancelled = true;
      window.removeEventListener('storage', onStorage);
      window.removeEventListener('dealmate:auth-changed', onStorage as EventListener);
      window.removeEventListener('dealmate:taste-updated', onTasteUpdated as EventListener);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, []);

  // Format categories for header: show distinct, Slickdeals-like top-level names.
  // Fix: previously "grocery.general, beauty.general" both mapped to leaf "general" -> "general, general".
  // Now if leaf is "general", show parent (e.g. grocery), and dedupe.
  const categoryLabel = (() => {
    if (tasteCategories.length === 0) return null;
    const seenLower = new Set<string>();
    const distinct: string[] = [];
    for (const raw of tasteCategories) {
      const lower = raw.toLowerCase().trim();
      if (!lower || seenLower.has(lower)) continue;
      seenLower.add(lower);
      distinct.push(raw);
    }
    const maxShow = 2;
    const shown = distinct.slice(0, maxShow);
    const rest = distinct.length - shown.length;
    const prettyParts = shown.map((s) => {
      const parts = s.split('.');
      const leafRaw = parts.pop() || s;
      const parentRaw = parts[0] || '';
      const leaf = leafRaw.replace(/-/g, ' ').trim();
      const parent = parentRaw.replace(/-/g, ' ').trim();
      // If leaf is "general", show parent (e.g. grocery.general -> Grocery)
      if (leaf.toLowerCase() === 'general') {
        return parent ? parent.charAt(0).toUpperCase() + parent.slice(1) : leaf;
      }
      // For top-level (no dot), capitalize
      if (!s.includes('.')) {
        return s.charAt(0).toUpperCase() + s.slice(1);
      }
      // For leaf like electronics.laptop -> Laptop, but keep parent hint if needed?
      // Show leaf capitalized, e.g. laptop -> Laptop, skincare -> Skincare
      return leaf.charAt(0).toUpperCase() + leaf.slice(1);
    });
    // Dedupe pretty (e.g. two generals both mapped to Grocery? actually now distinct parent)
    const prettySeen = new Set<string>();
    const prettyDistinct: string[] = [];
    for (const p of prettyParts) {
      const l = p.toLowerCase();
      if (prettySeen.has(l)) continue;
      prettySeen.add(l);
      prettyDistinct.push(p);
    }
    const pretty = prettyDistinct.join(', ');
    return rest > 0 ? `${pretty} +${rest}` : pretty;
  })();

  return (
    <header className="sticky top-0 z-40 border-b border-border bg-white/80 backdrop-blur-xl">
      <div className="mx-auto flex h-14 w-full max-w-[1440px] items-center justify-between gap-4 px-4 md:px-6">
        <DealmateWordmark href="/feed" />
        <div className="flex shrink-0 items-center gap-3">
          {isAuthenticated === true ? (
            <>
              {categoryLabel && (
                <span className="hidden max-w-[260px] truncate text-xs font-medium text-ink-secondary md:inline" title={tasteCategories.join(', ')}>
                  {categoryLabel}
                </span>
              )}
              <UserMenu />
            </>
          ) : (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={goToLogin}
                className="rounded-full border border-border bg-white px-4 py-1.5 text-sm font-semibold text-ink hover:border-fb/40 cursor-pointer"
              >
                Log in
              </button>
              <button
                type="button"
                onClick={goToSignup}
                className="rounded-full bg-fb px-4 py-1.5 text-sm font-bold text-white shadow-[0_2px_10px_rgba(8,102,255,0.18)] hover:bg-fb-hover cursor-pointer"
              >
                Sign up
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
