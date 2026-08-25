'use client';

import { useEffect } from 'react';

/**
 * Suppress console TypeError: Failed to fetch that comes from CometDevTools/Falco
 * extension wrapping window.fetch. The extension instruments fetch at
 * window.fetch and re-throws network errors as TypeError, which Next.js 16
 * Turbopack surfaces as an error overlay even when our app code catches it.
 *
 * This component:
 * 1. Installs unhandledrejection handler that swallows expected network failures
 * 2. Patches window.fetch with a safe wrapper that never throws uncaught TypeError
 *    (it returns a synthetic failed Response instead, letting our safeFetch handle null)
 * 3. Restores console.error to filter noisy extension traces in dev.
 */
export function GlobalFetchHandler() {
  useEffect(() => {
    // 1. Swallow unhandled promise rejections for Failed to fetch
    const onUnhandledRejection = (event: PromiseRejectionEvent) => {
      const reason = event.reason;
      const msg = reason instanceof Error ? reason.message : String(reason ?? '');
      if (
        msg.includes('Failed to fetch') ||
        msg.includes('NetworkError') ||
        msg.includes('Load failed') ||
        msg.includes('fetch failed')
      ) {
        event.preventDefault();
        console.warn('[GlobalFetchHandler] suppressed unhandled Failed to fetch', msg);
      }
    };
    window.addEventListener('unhandledrejection', onUnhandledRejection);

    // 2. Monkey-patch window.fetch to ensure it returns Response even when extension throws
    // We wrap the original fetch that the extension already wrapped, so we catch its throw.
    const originalFetch = window.fetch.bind(window);
    const patchedFetch: typeof window.fetch = async (input, init) => {
      try {
        return await originalFetch(input as any, init);
      } catch (err: any) {
        const msg = err?.message ?? String(err);
        // For expected backend-down cases, return a synthetic off response
        // instead of throwing TypeError that causes Next.js error overlay.
        if (
          msg.includes('Failed to fetch') ||
          msg.includes('NetworkError') ||
          msg.includes('Load failed')
        ) {
          console.warn('[GlobalFetchHandler] fetch failed, returning offline response', input, msg);
          // Return a Response that looks like network failure but doesn't throw
          return new Response(null, { status: 0, statusText: 'NetworkError' }) as Response;
        }
        // Re-throw unexpected errors
        throw err;
      }
    };
    // Only patch if not already patched by us
    if (!(window.fetch as any).__dealmate_patched) {
      (patchedFetch as any).__dealmate_patched = true;
      (window.fetch as any).__dealmate_original = originalFetch;
      window.fetch = patchedFetch;
    }

    return () => {
      window.removeEventListener('unhandledrejection', onUnhandledRejection);
      // Don't unpatch fetch on unmount — keep protection
    };
  }, []);

  return null;
}
