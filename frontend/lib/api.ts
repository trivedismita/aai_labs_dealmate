export function buildApiUrl(path: string) {
  // Use relative URLs by default so browser goes via Next.js rewrites (same-origin), avoiding CORS and localhost mismatch
  // when frontend is on :3001 but backend only on devserver's localhost:8000.
  // NEXT_PUBLIC_API_BASE can still override to absolute (e.g., http://localhost:8000) for direct calls.
  const rawBase = process.env.NEXT_PUBLIC_API_BASE ?? '';
  const baseUrl = rawBase.replace(/\/$/, '');
  return `${baseUrl}${path}`;
}

/** `GET /v1/users/me` — §6.1. Everything the app shell needs on first paint. */
export interface MeResponse {
  user: {
    id: string;
    email: string;
    display_name: string | null;
    onboarding_completed: boolean;
  };
  taste_profile: unknown | null;
  digest_pref: {
    opted_in: boolean;
    timezone: string;
    last_sent_at: string | null;
    next_send_at: string | null;
  } | null;
  onboarding_completed: boolean;
}

/**
 * Read the current session, or null when signed out.
 *
 * Previously this treated 401 as ordinary signed-out because feed was public.
 * Now feed is protected, so callers that need auth should redirect when this returns null.
 * We keep returning null (not throwing) so callers can decide handling.
 */
export async function fetchMe(): Promise<MeResponse | null> {
  try {
    const res = await fetch(buildApiUrl('/v1/users/me'), {
      credentials: 'include',
      cache: 'no-store',
    });
    if (!res.ok) return null;
    return (await res.json()) as MeResponse;
  } catch {
    return null;
  }
}

/**
 * Client-side helper: redirect to login when session is missing or expired.
 * Clears local profile and preserves intended destination via ?next.
 * Use this for any 401 handling in client components.
 */
export function redirectToLogin(options?: { expired?: boolean; next?: string }) {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.removeItem('dealmate.profile.v1');
  } catch {}
  try {
    // Try to clear cookies (csrf is readable, session is httpOnly but attempt anyway)
    document.cookie = 'dealmate_session=; Max-Age=0; Path=/; SameSite=Lax';
    document.cookie = 'dealmate_csrf=; Max-Age=0; Path=/; SameSite=Lax';
  } catch {}
  try {
    window.dispatchEvent(new CustomEvent('dealmate:auth-changed'));
  } catch {}
  const nextParam = options?.next || window.location.pathname + window.location.search;
  const url = new URL('/auth/login', window.location.origin);
  if (nextParam && nextParam !== '/auth/login' && nextParam !== '/auth/signup') {
    url.searchParams.set('next', nextParam);
  }
  if (options?.expired) {
    url.searchParams.set('reason', 'expired');
  }
  window.location.href = url.toString();
}

/**
 * Check if a fetch Response is 401 and trigger redirect if so.
 * Returns true if it was 401 (and redirect triggered), false otherwise.
 */
export function handle401IfNeeded(res: Response, next?: string): boolean {
  if (res.status === 401) {
    redirectToLogin({ expired: true, next });
    return true;
  }
  return false;
}
