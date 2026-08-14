import { redirect } from 'next/navigation';

// The feed is the product. There is no marketing page to land on, and a 404 at
// the root is the first thing anyone running this locally would hit.
export default function RootPage() {
  redirect('/feed');
}
