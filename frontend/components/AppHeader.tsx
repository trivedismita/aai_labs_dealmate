'use client';

import Link from 'next/link';
import { DealmateWordmark } from './DealmateWordmark';
import { UserMenu } from './UserMenu';

type ActiveTab = 'feed' | 'submit' | 'alerts';

export function AppHeader({ active }: { active: ActiveTab }) {
  const tabClass = (tab: ActiveTab) =>
    tab === active
      ? 'rounded-full bg-ink px-3.5 py-1.5 text-sm font-semibold text-white'
      : 'rounded-full px-3.5 py-1.5 text-sm font-semibold text-ink-secondary hover:bg-white hover:text-ink';

  return (
    <header className="sticky top-0 z-40 h-14 border-b border-border bg-white/80 backdrop-blur-xl">
      <div className="mx-auto flex h-full w-full max-w-[1440px] items-center justify-between px-4 md:px-6">
        <div className="flex items-center gap-8">
          <DealmateWordmark href="/feed" />
          <nav className="hidden items-center gap-1 md:flex" aria-label="Primary">
            <Link href="/feed" className={tabClass('feed')} aria-current={active === 'feed' ? 'page' : undefined}>
              Feed
            </Link>
            <Link href="/deals/submit" className={tabClass('submit')} aria-current={active === 'submit' ? 'page' : undefined}>
              Submit
            </Link>
            <Link href="/alerts" className={tabClass('alerts')} aria-current={active === 'alerts' ? 'page' : undefined}>
              Alerts
            </Link>
          </nav>
        </div>
        <div className="flex items-center gap-3">
          <span className="hidden text-xs font-medium text-ink-secondary md:inline">Beta · taste profile: electronics, value-tier</span>
          <UserMenu />
        </div>
      </div>
    </header>
  );
}
