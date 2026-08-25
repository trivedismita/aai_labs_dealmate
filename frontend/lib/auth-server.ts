import { cookies } from 'next/headers';
import { buildApiUrl } from './api';

const SESSION_COOKIE = 'dealmate_session';

/**
 * Server-side auth check: forward cookies to backend /v1/users/me
 * Returns user if session is valid, null if not signed in or expired.
 *
 * Uses absolute backend URL (buildApiUrl is server-aware now).
 */
export async function getServerSessionUser(): Promise<{
  id: string;
  email: string;
  display_name: string | null;
  onboarding_completed: boolean;
} | null> {
  try {
    const cookieStore = await cookies();
    const cookieHeader = cookieStore.toString();
    if (!cookieHeader.includes(SESSION_COOKIE)) {
      return null;
    }
    // Add timeout so a down backend doesn't hang RSC render
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 3000);
    const res = await fetch(buildApiUrl('/v1/users/me'), {
      headers: { Cookie: cookieHeader },
      cache: 'no-store',
      signal: controller.signal,
    }).catch(() => null as unknown as Response);
    clearTimeout(timeout);
    if (!res || !res.ok) {
      return null;
    }
    const data = await res.json().catch(() => null);
    if (!data) return null;
    // Support both wrapped {user:{}} and flat response shapes
    if (data.user) return data.user;
    if (data.email) return data as any;
    return null;
  } catch {
    return null;
  }
}

export async function requireServerAuth(): Promise<{
  id: string;
  email: string;
  display_name: string | null;
  onboarding_completed: boolean;
} | null> {
  return getServerSessionUser();
}
