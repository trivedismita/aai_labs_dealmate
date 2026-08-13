"use client";

import { useEffect, useState } from "react";
import type { ParseAlertResponse } from "../_lib/types";
import { parseAlert } from "../_lib/alertsApi";
import { ParsedChips } from "./ParsedChips";
import { AmbiguityBanner } from "./AmbiguityBanner";

interface AlertCreateModalProps {
  open: boolean;
  onClose: () => void;
  onCreate: (raw: string, parsed: import("../_lib/types").ParsedAlert) => void;
}

export function AlertCreateModal({ open, onClose, onCreate }: AlertCreateModalProps) {
  const [raw, setRaw] = useState("");
  const [parseRes, setParseRes] = useState<ParseAlertResponse | null>(null);
  const [parsing, setParsing] = useState(false);

  useEffect(() => {
    if (!raw.trim()) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- clear parse when input empty
      setParseRes(null);
      return;
    }
    const t = setTimeout(() => {
      void (async () => {
        setParsing(true);
        try {
          const res = await parseAlert(raw);
          setParseRes(res);
        } finally {
          setParsing(false);
        }
      })();
    }, 400);
    return () => clearTimeout(t);
  }, [raw]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center pt-[15vh]">
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm" onClick={onClose} />
      <div className="glass glass-edge relative w-full max-w-[640px] rounded-2xl p-5 shadow-2xl">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-lg font-semibold">Create price alert</h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-full border border-border bg-white px-3 py-1 text-xs font-semibold"
          >
            Esc
          </button>
        </div>
        <div className="mt-4 flex items-center gap-2 rounded-xl bg-white px-3 py-3">
          <span className="text-ink-tertiary">⌕</span>
          <input
            autoFocus
            value={raw}
            onChange={(e) => setRaw(e.target.value)}
            placeholder='e.g. "Nike Air Force 1 under $120"'
            className="flex-1 bg-transparent text-[15px] font-medium outline-none"
            aria-label="New alert description"
          />
          <span className="text-xs text-ink-tertiary">{parsing ? "parsing…" : "⌘K"}</span>
        </div>

        {parseRes && (
          <div className="mt-3 flex flex-col gap-2">
            <ParsedChips
              parsed={parseRes.parsed}
              confidence={parseRes.confidence}
              onRemoveAttribute={(attr) =>
                setParseRes((prev) =>
                  prev ? { ...prev, parsed: { ...prev.parsed, attributes: prev.parsed.attributes.filter((a) => a !== attr) } } : null,
                )
              }
              onClearCategory={() => setParseRes((prev) => (prev ? { ...prev, parsed: { ...prev.parsed, category: null } } : null))}
              onPriceChange={(price) => setParseRes((prev) => (prev ? { ...prev, parsed: { ...prev.parsed, max_price: price, currency: price != null ? "USD" : null } } : null))}
            />
            <AmbiguityBanner ambiguities={parseRes.ambiguities} />
          </div>
        )}

        <div className="mt-4 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded-full border border-border bg-white px-4 py-2 text-sm font-semibold">
            Cancel
          </button>
          <button
            type="button"
            disabled={!raw.trim() || !parseRes}
            onClick={() => {
              if (parseRes) onCreate(raw.trim(), parseRes.parsed);
              setRaw("");
              setParseRes(null);
            }}
            className="rounded-full bg-[#111322] px-4 py-2 text-sm font-semibold text-white disabled:opacity-40"
          >
            Create alert
          </button>
        </div>
      </div>
    </div>
  );
}
