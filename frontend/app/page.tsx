import { redirect } from 'next/navigation';

// Feed is public product page - logged-out users see feed with login/signup CTA in header.
// Root always goes to feed; auth handling (expired session redirect) lives in feed/page.tsx server guard and client guard.
export default function RootPage() {
  redirect('/feed');
}
