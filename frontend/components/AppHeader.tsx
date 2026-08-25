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
      const me = await fetchMe();
      if (cancelled) return;
      const authed = !!me;
      setIsAuthenticated(authed);
      if (authed) {
        const taste = (me?.taste_profile ?? {}) as TasteHint;
        const cats = Array.isArray(taste.categories) ? taste.categories : [];
        setTasteCategories(cats);
        setHasExpiredHint(false);
      } else {
        setTasteCategories([]);
        // If fetchMe null but we have csrf/localStorage, it's expired session case
        setHasExpiredHint(getHasSessionHint());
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

  // Format categories for header: show first 3, with count of rest, e.g. "electronics.tv, gaming.consoles +2"
  const categoryLabel = (() => {
    if (tasteCategories.length === 0) return null;
    const maxShow = 2;
    const shown = tasteCategories.slice(0, maxShow);
    const rest = tasteCategories.length - shown.length;
    const pretty = shown.map((s) => {
      // Show leaf label: take last part after dot, replace hyphens
      const leaf = s.split('.').pop() || s;
      return leaf.replace(/-/g, ' ');
    }).join(', ');
    return rest > 0 ? `${pretty} +${rest}` : pretty;
  })();

  return (
    <header className="sticky top-0 z-40 border-b border-border bg-white/80 backdrop-blur-xl">
      <div className="mx-auto flex h-14 w-full max-w-[1440px] items-center justify-between gap-4 px-4 md:px-6">
        <DealmateWordmark href="/feed" />
        <div className="flex shrink-0 items-center gap-3">
          {isAuthenticated ? (
            <>
              {categoryLabel && (
                <span className="hidden max-w-[260px] truncate text-xs font-medium text-ink-secondary md:inline" title={tasteCategories.join(', ')}>
                  {categoryLabel}
                </span>
              )}
              <UserMenu />
            </>
          ) : isAuthenticated === null ? (
            // Loading placeholder to avoid layout shift
            <div className="h-8 w-20 animate-pulse rounded-full bg-border/50" />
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
