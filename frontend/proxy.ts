import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

// Protected routes that require auth.
// /feed is PUBLIC: logged-out users can view personalized or fallback feed, but header shows login/signup.
// Other routes like profile, onboarding, alerts, deal submit require auth.
const PROTECTED_PREFIXES = ['/profile', '/onboarding', '/alerts', '/deals'];
const AUTH_ROUTES = ['/auth/login', '/auth/signup'];
const PUBLIC_EXACT = new Set<string>(['/', '/favicon.ico', '/feed']);

// Session cookie name must match backend/features/auth/backend/schemas.py SESSION_COOKIE_NAME
const SESSION_COOKIE = 'dealmate_session';

function isProtectedPath(pathname: string): boolean {
  // Root "/" is handled by page.tsx redirect logic, but middleware will let through and page does redirect.
  // We treat it as protected to let server component decide.
  if (PUBLIC_EXACT.has(pathname)) return false;
  if (pathname.startsWith('/_next') || pathname.startsWith('/api') === false) {
    // Allow static assets
    if (
      pathname.startsWith('/_next') ||
      pathname.match(/\.(png|jpg|jpeg|gif|svg|ico|css|js|map|woff|woff2|ttf)$/)
    ) {
      return false;
    }
  }
  if (AUTH_ROUTES.some((r) => pathname === r || pathname.startsWith(r + '/'))) return false;
  // Protect listed prefixes, and also any path that is not explicitly public should be protected
  // For this app, most meaningful pages are protected; default to protected if not auth route.
  if (PROTECTED_PREFIXES.some((prefix) => pathname === prefix || pathname.startsWith(prefix + '/'))) {
    return true;
  }
  // For unknown paths, don't block - let Next handle 404, but root is special.
  return false;
}

function isAuthRoute(pathname: string): boolean {
  return AUTH_ROUTES.some((r) => pathname === r || pathname.startsWith(r + '/'));
}

export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const hasSession = request.cookies.has(SESSION_COOKIE);
  // For auth pages with "next" param, preserve it on redirect.

  // If user is on protected route without session -> redirect to login
  if (isProtectedPath(pathname) && !hasSession) {
    const loginUrl = request.nextUrl.clone();
    loginUrl.pathname = '/auth/login';
    // Preserve where they were trying to go
    const nextPath = `${pathname}${search || ''}`;
    if (nextPath !== '/feed') {
      loginUrl.searchParams.set('next', nextPath);
    }
    return NextResponse.redirect(loginUrl);
  }

  // Auth routes (/auth/login, /auth/signup) are always allowed, even with session.
  // Previously we redirected logged-in users to /feed, but that caused infinite loops for expired sessions:
  // expired cookie still exists (httpOnly), so hasSession=true, and /auth/login without reason got bounced to /feed,
  // which then 401'd and bounced back to login. For slickdeals.net-like behavior, auth pages should always be reachable.
  if (isAuthRoute(pathname)) {
    return NextResponse.next();
  }

  return NextResponse.next();
}

// Matcher: run on all page routes, but explicitly exclude API proxies and health checks
// to avoid interfering with Next.js rewrites to backend. Rewrites run after proxy,
// so excluding v1/health/internal here lets them hit next.config.ts rewrites directly.
export const config = {
  matcher: [
    /*
     * Match all request paths except for the ones starting with:
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - v1, health, internal (proxied to backend via rewrites)
     * - favicon.ico (favicon file)
     * Match all pages, including / and /feed.
     */
    '/((?!_next/static|_next/image|v1|health|internal|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|css|js)$).*)',
  ],
};
