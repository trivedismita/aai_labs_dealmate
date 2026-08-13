"use client";

import type { AlertRow, AlertMatch } from "../_lib/types";
import { DealCard } from "./DealCard";

interface AlertRowProps {
  alert: AlertRow;
  matches: AlertMatch[];
  newCount: number;
  onSave: (id: string) => void;
  onOpen: (id: string) => void;
  onDelete: (id: string) => void;
}

export function AlertRow({ alert, matches, newCount, onSave, onOpen, onDelete }: AlertRowProps) {
  return (
    <div className="glass glass-edge rounded-2xl p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-display text-[16px] font-semibold tracking-tight">{alert.raw_nl_input}</h3>
            {newCount > 0 && (
              <span className="inline-flex items-center gap-1 rounded-full bg-[#111322] px-2.5 py-0.5 text-[11px] font-bold text-white">
                <span className="h-1.5 w-1.5 rounded-full bg-red-500" /> {newCount} new
              </span>
            )}
            <span className="text-xs text-ink-tertiary">· {alert.match_count} total</span>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {alert.parsed.category && (
              <span className="rounded-full bg-white px-2.5 py-1 text-[11px] font-semibold">{alert.parsed.category}</span>
            )}
            {alert.parsed.attributes.map((a) => (
              <span key={a} className="rounded-full bg-white px-2.5 py-1 text-[11px] font-medium">{a}</span>
            ))}
            {alert.parsed.max_price != null && (
              <span className="rounded-full bg-white px-2.5 py-1 text-[11px] font-medium">${alert.parsed.max_price}</span>
            )}
            <span className={`ml-1 rounded-full px-2 py-0.5 text-[11px] font-bold ${alert.status === "active" ? "bg-green-100 text-green-700" : "bg-ink-tertiary/10 text-ink-tertiary"}`}>
              {alert.status === "active" ? "Active" : "Paused"}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => onDelete(alert.id)}
            className="h-8 rounded-full border border-border bg-white px-3 text-xs font-semibold text-ink-secondary hover:bg-ink/5"
          >
            Delete
          </button>
        </div>
      </div>

      {matches.length > 0 && (
        <div className="mt-4">
          <div className="flex gap-3 overflow-x-auto pb-2">
            {matches.slice(0, 6).map((m) => (
              <div key={m.deal_id} className="min-w-[260px] max-w-[260px]">
                <DealCard deal={m.deal} onSave={onSave} onOpen={onOpen} />
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
