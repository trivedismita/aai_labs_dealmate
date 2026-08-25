function getServerBase(): string {
  // Server-side (RSC, Route Handlers, proxy) needs absolute URL.
  // NEXT_PUBLIC_API_BASE may be set in .env.example, otherwise fallback to localhost.
  // Allow override via API_BASE / INTERNAL_API_BASE for docker / prod.
  const candidates = [
    process.env.NEXT_PUBLIC_API_BASE,
    process.env.API_BASE,
    process.env.API_BASE_INTERNAL,
    process.env.INTERNAL_API_BASE,
  ];
  for (const c of candidates) {
    if (c && c.trim()) return c.trim().replace(/\/$/, '');
  }
  return 'http://localhost:8000';
}

export function buildApiUrl(path: string) {
  // Client: relative URLs via Next.js rewrites (same-origin) to avoid CORS and
  // localhost mismatch when frontend is on :3001 but backend on :8000.
  // Server: absolute URL required — Node fetch cannot parse relative URLs,
  // and rewrites only apply to browser → Next server hops, not server → backend.
  if (typeof window === 'undefined') {
    return `${getServerBase()}${path}`;
  }
  const rawBase = (process.env.NEXT_PUBLIC_API_BASE ?? '').trim();
  if (!rawBase) return path; // relative → uses rewrites in next.config.ts
  return `${rawBase.replace(/\/$/, '')}${path}`;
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
 * Safe fetch wrapper — prevents "Failed to fetch" TypeError from bubbling as
 * unhandled rejection (which Meta's CometDevToolsNestFalco instrumentation
 * surfaces as `window.fetch` error). Always returns a Response or null.
 */
export async function safeFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response | null> {
  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), init?.signal ? 0 : 10000);
    // Don't override signal if caller provided one
    const res = await fetch(input, {
      ...init,
      signal: init?.signal ?? controller.signal,
    });
    clearTimeout(timeout);
    return res;
  } catch (err) {
    // Network down / CORS / backend not running — swallow to avoid console TypeError
    // overlay in Next.js 16 Turbopack + extension wrapper.
    if (typeof window !== 'undefined') {
      const msg = err instanceof Error ? err.message : String(err);
      if (msg.includes('Failed to fetch') || msg.includes('NetworkError') || msg.includes('Load failed') || msg.includes('aborted')) {
        console.warn('[api] fetch failed (backend unreachable):', input, msg);
        return null;
      }
    }
    return null;
  }
}

/**
 * Read the current session, or null when signed out.
 *
 * Returns null on 401 or network failure — never throws so callers don't get
 * unhandled promise rejections that trigger Next.js error overlay.
 */
export async function fetchMe(): Promise<MeResponse | null> {
  const res = await safeFetch(buildApiUrl('/v1/users/me'), {
    credentials: 'include',
    cache: 'no-store',
  });
  if (!res || !res.ok) return null;
  try {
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
