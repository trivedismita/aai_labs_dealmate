import { redirect } from 'next/navigation';

// Alerts are a tab on the feed, not a separate page — but the submit page's nav
// links to /alerts, and shipping a nav link to a 404 is worse than a redirect.
export default function AlertsPage() {
  redirect('/feed?tab=alerts');
}
