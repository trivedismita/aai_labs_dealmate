import { AppHeader } from '../../components/AppHeader';
import { cookies } from 'next/headers';
import { redirect } from 'next/navigation';
import { buildApiUrl } from '../../lib/api';

export const dynamic = 'force-dynamic';

const SESSION_COOKIE = 'dealmate_session';

export default async function AlertsPage() {
  const cookieStore = await cookies();
  if (!cookieStore.has(SESSION_COOKIE)) {
    redirect('/auth/login?next=/alerts');
  }
  try {
    const cookieHeader = cookieStore.toString();
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 3000);
    const res = await fetch(buildApiUrl('/v1/users/me'), {
      headers: { Cookie: cookieHeader },
      cache: 'no-store',
      signal: controller.signal,
    }).catch(() => null as unknown as Response);
    clearTimeout(timeout);
    if (res && res.status === 401) {
      redirect('/auth/login?next=/alerts&reason=expired');
    }
  } catch {}
  return (
    <AlertsPageContent />
  );
}

function AlertsPageContent() {
  return (
    <div className="min-h-screen">
      <AppHeader />

      <main className="mx-auto w-full max-w-[1280px] px-4 py-6 md:px-6 md:py-8">
        <div className="max-w-[960px]">
          <h1 className="font-display text-[30px] font-bold tracking-tight text-ink md:text-[36px]">Price-drop alerts</h1>
          <p className="mt-2 max-w-[720px] text-[15px] leading-6 text-ink-secondary">
            Describe the deal you want in plain language. MVP ships the alert parser + weekly digest stub.
          </p>
        </div>

        <div className="mt-6 grid gap-6 lg:grid-cols-[420px_1fr]">
          <section className="glass glass-edge rounded-[20px] p-5 md:p-6">
            <h2 className="text-xs font-bold uppercase tracking-[0.14em] text-ink-tertiary">New alert</h2>
            <p className="mt-3 text-sm text-ink-secondary">Natural language → structured threshold</p>
            <form className="mt-4 space-y-3">
              <textarea
                placeholder='e.g. 65" OLED TV under $800'
                rows={3}
                className="w-full rounded-2xl border border-border bg-white px-4 py-3 text-sm text-ink placeholder:text-ink-tertiary outline-none focus:border-fb"
              />
              <button
                type="button"
                className="h-10 w-full rounded-full bg-fb px-5 text-sm font-bold text-white shadow-[0_2px_10px_rgba(8,102,255,0.18)] hover:bg-fb-hover"
              >
                Create alert
              </button>
            </form>
            <p className="mt-3 text-xs text-ink-tertiary">
              Parsed → {'{'} category: &quot;tv&quot;, attrs: {'{'} size: 65, panel: &quot;OLED&quot; {'}'}, condition: price &lt; 800 USD {'}'}
            </p>
          </section>

          <section className="space-y-4">
            <div className="glass glass-edge rounded-[20px] p-5">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <h3 className="text-[15px] font-semibold text-ink">65&quot; OLED under $800</h3>
                  <p className="mt-1 text-xs text-ink-secondary">Created Jul 30 · 2 near-misses this week (best: $1,198 LG C4)</p>
                </div>
                <span className="rounded-full bg-fb-light px-3 py-1 text-xs font-bold text-fb">Active</span>
              </div>
            </div>
            <div className="glass glass-edge rounded-[20px] p-5">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <h3 className="text-[15px] font-semibold text-ink">RTX 5070 Ti any model under $650</h3>
                  <p className="mt-1 text-xs text-ink-secondary">Created Jul 29 · no matches yet</p>
                </div>
                <span className="rounded-full bg-white border border-border px-3 py-1 text-xs font-semibold text-ink-secondary">Active</span>
              </div>
            </div>
            <p className="text-xs text-ink-tertiary">
              <span className="font-semibold">Weekly digest (stub):</span> every Monday 9 AM — your top 5 personal matches + alert near-misses via Resend. One-click unsubscribe. Currently 5 subscribers (dogfood group).
            </p>
          </section>
        </div>
      </main>
    </div>
  );
}
