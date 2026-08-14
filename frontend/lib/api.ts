export function buildApiUrl(path: string) {
  const defaultBaseUrl = process.env.NODE_ENV === 'development' ? 'http://localhost:8000' : '';
  const baseUrl = (process.env.NEXT_PUBLIC_API_BASE || defaultBaseUrl).replace(/\/$/, '');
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
 * A 401 here is the ordinary signed-out answer, not a failure — the feed is
 * meaningful to a visitor, so callers treat null as a state rather than an error.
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
