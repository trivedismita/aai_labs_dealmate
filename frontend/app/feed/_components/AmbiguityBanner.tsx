"use client";

import type { AlertAmbiguity } from "../_lib/types";

export function AmbiguityBanner({ ambiguities }: { ambiguities: AlertAmbiguity[] }) {
  if (ambiguities.length === 0) return null;
  return (
    <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5">
      {ambiguities.map((a, i) => (
        <p key={i} className="text-xs leading-relaxed text-amber-900">
          <span className="font-semibold">⚠ We weren’t sure about “{a.snippet}”</span> – {a.reason}
        </p>
      ))}
    </div>
  );
}
