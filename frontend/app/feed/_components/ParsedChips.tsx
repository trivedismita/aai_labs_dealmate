"use client";

import type { ParsedAlert, AlertConfidence } from "../_lib/types";

function dotColor(conf: number): string {
  if (conf >= 0.8) return "bg-green-500";
  if (conf >= 0.5) return "bg-amber-500";
  return "bg-red-500";
}

interface ParsedChipsProps {
  parsed: ParsedAlert;
  confidence: AlertConfidence;
  onRemoveAttribute: (attr: string) => void;
  onClearCategory: () => void;
  onClearBrand?: () => void;
  onPriceChange: (price: number | null) => void;
}

export function ParsedChips({
  parsed,
  confidence,
  onRemoveAttribute,
  onClearCategory,
  onClearBrand,
  onPriceChange,
}: ParsedChipsProps) {
  const hasAny = parsed.category || parsed.attributes.length > 0 || parsed.max_price != null || parsed.brand;

  if (!hasAny) {
    return (
      <p className="text-xs text-ink-tertiary">
        Type a product name to see how we understand it — e.g. brand, category, max price.
      </p>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-xs font-semibold text-ink-secondary">Understanding:</span>
      {parsed.category && (
        <button
          type="button"
          onClick={onClearCategory}
          className="glass flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold"
        >
          <span className={`h-2 w-2 rounded-full ${dotColor(confidence.category)}`} />
          {parsed.category}
          <span className="text-ink-tertiary">×</span>
        </button>
      )}
      {parsed.attributes.map((attr) => (
        <button
          key={attr}
          type="button"
          onClick={() => onRemoveAttribute(attr)}
          className="glass flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium"
        >
          <span className={`h-2 w-2 rounded-full ${dotColor(confidence.attributes)}`} />
          {attr}
          <span className="text-ink-tertiary">×</span>
        </button>
      ))}
      {parsed.brand && (
        <button
          type="button"
          onClick={() => onClearBrand?.()}
          className="glass flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium"
        >
          <span className={`h-2 w-2 rounded-full ${dotColor(confidence.brand ?? 0)}`} />
          {parsed.brand}
          <span className="text-ink-tertiary">×</span>
        </button>
      )}
      <span className="glass flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium">
        <span className={`h-2 w-2 rounded-full ${dotColor(confidence.max_price)}`} />
        <input
          type="number"
          value={parsed.max_price ?? ""}
          onChange={(e) => onPriceChange(e.target.value ? Number(e.target.value) : null)}
          placeholder="max $"
          className="w-20 bg-transparent text-xs font-medium outline-none"
        />
      </span>
    </div>
  );
}
