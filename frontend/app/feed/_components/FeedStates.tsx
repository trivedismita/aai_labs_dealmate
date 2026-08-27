"use client";

export function OnboardingBanner({ onAction }: { onAction?: () => void }) {
  return (
    <div
      role="status"
      className="glass glass-edge mb-5 flex flex-wrap items-center gap-3 rounded-2xl border-fb/15 px-4 py-3.5"
    >
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-fb-light text-fb">✦</span>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-ink">Popular deals — complete your taste for personalized picks</p>
        <p className="text-[13px] text-ink-secondary">Answer a few questions and your agent will rank these for you.</p>
      </div>
      {onAction && (
        <button
          onClick={onAction}
          className="rounded-full bg-fb px-4 py-2 text-[13px] font-semibold text-white shadow-[0_3px_12px_rgba(8,102,255,0.28)] hover:bg-fb-hover"
        >
          Improve your feed
        </button>
      )}
    </div>
  );
}

export function EmptyState({ onAction }: { onAction?: () => void }) {
  return (
    <div className="glass flex flex-col items-center gap-3 rounded-2xl px-6 py-16 text-center">
      <span className="text-4xl" aria-hidden="true">◇</span>
      <p className="font-display text-lg font-semibold text-ink">No deals match right now</p>
      <p className="max-w-sm text-sm text-ink-secondary">
        Nothing here fits your current filters. Try broadening them, or check back later — new deals land throughout the day.
      </p>
      {onAction && (
        <button
          onClick={onAction}
          className="mt-1 rounded-full bg-fb px-4 py-2 text-[13px] font-semibold text-white hover:bg-fb-hover"
        >
          Reset filters
        </button>
      )}
    </div>
  );
}

export function SavedEmptyState({ onBrowse }: { onBrowse?: () => void }) {
  return (
    <div className="glass flex flex-col items-center gap-3 rounded-2xl px-6 py-16 text-center">
      <span
        className="flex h-12 w-12 items-center justify-center rounded-full bg-fb-light text-xl text-fb"
        aria-hidden="true"
      >
        ♡
      </span>
      <p className="font-display text-lg font-semibold text-ink">Your saved deals will appear here</p>
      <p className="max-w-sm text-sm leading-relaxed text-ink-secondary">
        Found a deal worth remembering? Save it and we&apos;ll keep it safe here — no more digging through your feed to find it
        again.
      </p>
      {onBrowse && (
        <button
          onClick={onBrowse}
          className="mt-1 rounded-full bg-fb px-5 py-2 text-[13px] font-semibold text-white hover:bg-fb-hover"
        >
          Browse deals
        </button>
      )}
    </div>
  );
}

export function ErrorState({ onRetry }: { onRetry?: () => void }) {
  return (
    <div className="glass flex flex-col items-center gap-3 rounded-2xl px-6 py-16 text-center" role="alert">
      <span className="text-4xl" aria-hidden="true">⚠</span>
      <p className="font-display text-lg font-semibold text-ink">Couldn&apos;t load deals</p>
      <p className="max-w-sm text-sm text-ink-secondary">Something went wrong fetching your feed.</p>
      {onRetry && (
        <button
          onClick={onRetry}
          className="mt-1 rounded-full bg-fb px-4 py-2 text-[13px] font-semibold text-white hover:bg-fb-hover"
        >
          Retry
        </button>
      )}
    </div>
  );
}
