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

  const mobileTabClass = (tab: ActiveTab) =>
    tab === active
      ? 'rounded-full bg-ink px-3.5 py-1.5 text-sm font-semibold text-white'
      : 'rounded-full bg-white px-3.5 py-1.5 text-sm font-semibold text-ink-secondary hover:bg-white hover:text-ink border border-transparent hover:border-border';

  return (
    <header className="sticky top-0 z-40 border-b border-border bg-white/80 backdrop-blur-xl">
      <div className="mx-auto flex w-full max-w-[1440px] flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-2 md:flex-nowrap md:gap-8 md:px-6 md:py-0 md:h-14">
        {/* Left: logo + desktop nav */}
        <div className="flex items-center gap-4 md:gap-8">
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
        {/* Right: beta + profile — always pushed to far right via justify-between */}
        <div className="flex shrink-0 items-center gap-3">
          <span className="hidden text-xs font-medium text-ink-secondary md:inline">Beta · taste profile: electronics, value-tier</span>
          <UserMenu />
        </div>
        {/* Mobile nav — full-width second row on <md, hidden on md+ */}
        <nav
          className="flex w-full items-center gap-1 overflow-x-auto pb-1 [-ms-overflow-style:none] [scrollbar-width:none] md:hidden [&::-webkit-scrollbar]:hidden"
          aria-label="Primary mobile"
        >
          <Link href="/feed" className={mobileTabClass('feed')} aria-current={active === 'feed' ? 'page' : undefined}>
            Feed
          </Link>
          <Link href="/deals/submit" className={mobileTabClass('submit')} aria-current={active === 'submit' ? 'page' : undefined}>
            Submit
          </Link>
          <Link href="/alerts" className={mobileTabClass('alerts')} aria-current={active === 'alerts' ? 'page' : undefined}>
            Alerts
          </Link>
        </nav>
      </div>
    </header>
  );
}
