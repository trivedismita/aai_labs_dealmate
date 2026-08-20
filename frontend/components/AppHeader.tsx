'use client';

import { DealmateWordmark } from './DealmateWordmark';
import { UserMenu } from './UserMenu';

export function AppHeader() {
  return (
    <header className="sticky top-0 z-40 border-b border-border bg-white/80 backdrop-blur-xl">
      <div className="mx-auto flex h-14 w-full max-w-[1440px] items-center justify-between gap-4 px-4 md:px-6">
        <DealmateWordmark href="/feed" />
        <div className="flex shrink-0 items-center gap-3">
          <span className="hidden text-xs font-medium text-ink-secondary md:inline">Beta · taste profile: electronics, value-tier</span>
          <UserMenu />
        </div>
      </div>
    </header>
  );
}
