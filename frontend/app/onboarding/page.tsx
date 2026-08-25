import { ProfileForm } from '../profile/_components/ProfileForm';
import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';
import { buildApiUrl } from '../../lib/api';

const SESSION_COOKIE = 'dealmate_session';
export const dynamic = 'force-dynamic';

export default async function OnboardingPage() {
  const cookieStore = await cookies();
  if (!cookieStore.has(SESSION_COOKIE)) {
    redirect('/auth/login?next=/onboarding');
  }
  // Validate expiry server-side
  try {
    const cookieHeader = cookieStore.toString();
    const res = await fetch(buildApiUrl('/v1/users/me'), {
      headers: { Cookie: cookieHeader },
      cache: 'no-store',
    });
    if (res.status === 401) {
      redirect('/auth/login?next=/onboarding&reason=expired');
    }
  } catch {
    // Allow through in dev if backend unreachable but cookie exists
  }
  return <ProfileForm mode="onboarding" />;
}
