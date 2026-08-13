"use client";

import { useState, useEffect } from "react";

interface AlertInputProps {
  value: string;
  onChange: (v: string) => void;
  onSubmit: () => void;
  loading?: boolean;
}

export function AlertInput({ value, onChange, onSubmit, loading = false }: AlertInputProps) {
  const [local, setLocal] = useState(value);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sync controlled value to local for example chips UX
    setLocal(value);
  }, [value]);

  const examples = ["Nike air force 1", "adidas running shoes under $120"];

  return (
    <div className="glass glass-edge rounded-2xl p-4">
      <p className="mb-3 text-[13px] leading-relaxed text-ink-secondary">
        Describe a product you’re interested in and we’ll alert you when it goes on sale.
      </p>
      <div className="flex items-center gap-3">
        <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-fb-light text-fb">✦</span>
        <div className="flex-1">
          <input
            autoFocus
            value={local}
            onChange={(e) => {
              const v = e.target.value;
              setLocal(v);
              onChange(v);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") onSubmit();
            }}
            placeholder='Describe alert — e.g. "Nike Air Force 1 under $120"'
            className="w-full bg-transparent text-[15px] font-medium text-ink placeholder:text-ink-tertiary outline-none"
            aria-label="Describe product for alert"
          />
        </div>
        <button
          type="button"
          onClick={onSubmit}
          disabled={!local.trim() || loading}
          className="rounded-full bg-[#111322] px-4 py-2 text-[13px] font-semibold text-white shadow-[0_2px_10px_rgba(0,0,0,0.14)] disabled:opacity-40 disabled:cursor-not-allowed hover:bg-black"
        >
          {loading ? "Parsing…" : "Create alert"}
        </button>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <span className="text-[11px] font-semibold text-ink-secondary">Try:</span>
        {examples.map((ex) => (
          <button
            key={ex}
            type="button"
            onClick={() => {
              setLocal(ex);
              onChange(ex);
            }}
            className="rounded-full border border-border bg-white px-3 py-1 text-[12px] font-medium text-ink-secondary hover:bg-ink/5"
          >
            {ex}
          </button>
        ))}
      </div>
    </div>
  );
}
