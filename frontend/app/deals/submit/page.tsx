"use client";

import { useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

function getCsrfToken(): string {
  if (typeof document === "undefined") return "";
  const m = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
  return m ? decodeURIComponent(m[1]) : "";
}

export default function DealsSubmitPage() {
  const [url, setUrl] = useState("");
  const [validateMsg, setValidateMsg] = useState<string | null>(null);
  const [dealId, setDealId] = useState<string | null>(null);
  const [pollUrl, setPollUrl] = useState<string | null>(null);
  const [deal, setDeal] = useState<Record<string, unknown> | null>(null);
  const [editable, setEditable] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function validateUrl(value: string) {
    if (!value) {
      setValidateMsg(null);
      return;
    }
    try {
      const res = await fetch(`${API_BASE}/v1/deals/validate-url`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: value }),
      });
      const data = await res.json();
      if (data.valid) {
        setValidateMsg(`✓ ${data.merchant_id} — ${data.canonical_url}`);
      } else {
        setValidateMsg(`✗ ${data.reason || "invalid"}`);
      }
    } catch {
      setValidateMsg(null);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setIsSubmitting(true);
    try {
      const idempotencyKey = crypto.randomUUID();
      const res = await fetch(`${API_BASE}/v1/deals`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
          "X-CSRF-Token": getCsrfToken(),
        },
        credentials: "include",
        body: JSON.stringify({ url }),
      });
      if (res.status === 409) {
        const body = await res.json();
        throw new Error(body.error?.message || "Duplicate deal");
      }
      if (res.status !== 202) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.error?.message || `Submit failed ${res.status}`);
      }
      const data = await res.json();
      setDealId(data.deal_id);
      setPollUrl(data.poll_url);
      // Poll every poll_after_ms until status != extracting
      const pollAfter = data.poll_after_ms || 1500;
      pollDeal(data.poll_url, pollAfter);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsSubmitting(false);
    }
  }

  async function pollDeal(urlPath: string, delayMs: number) {
    const full = urlPath.startsWith("http") ? urlPath : `${API_BASE}${urlPath}`;
    let attempts = 0;
    while (attempts < 20) {
      await new Promise((r) => setTimeout(r, delayMs));
      const res = await fetch(full, { credentials: "include" });
      if (!res.ok) break;
      const data = await res.json();
      const d = (data.deal || data) as Record<string, unknown>;
      setDeal(d);
      if (Array.isArray(data.editable_fields)) setEditable(data.editable_fields as string[]);
      if ((d as { status?: string }).status !== "extracting") break;
      attempts += 1;
    }
  }

  return (
    <main className="mx-auto max-w-2xl p-6">
      <h1 className="font-display text-3xl font-semibold text-ink">Submit a deal</h1>
      <p className="mt-2 text-sm text-ink-secondary">
        Paste a merchant URL — we validate via allowlist regex (no fetch), then extract async.
      </p>

      <form onSubmit={handleSubmit} className="mt-6 space-y-4">
        <div>
          <label className="text-sm font-medium text-ink">URL</label>
          <input
            value={url}
            onChange={(e) => {
              const v = e.target.value;
              setUrl(v);
              // debounced validate
              setTimeout(() => validateUrl(v), 300);
            }}
            placeholder="https://www.amazon.com/dp/B0CXYZ1234"
            className="mt-1 w-full rounded-xl border border-border bg-white px-4 py-3 text-sm text-ink focus:border-fb/40 focus:outline-none"
          />
          {validateMsg && <p className="mt-2 text-xs text-ink-secondary">{validateMsg}</p>}
        </div>
        {error && <p className="rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700">{error}</p>}
        <button
          type="submit"
          disabled={isSubmitting || !url}
          className="w-full rounded-full bg-fb px-6 py-3 text-sm font-semibold text-white disabled:opacity-50"
        >
          {isSubmitting ? "Submitting…" : "Submit → extract"}
        </button>
      </form>

      {dealId && (
        <section className="mt-8 rounded-3xl bg-white/70 p-4">
          <h2 className="font-display text-xl font-semibold text-ink">Deal {dealId}</h2>
          {pollUrl && <p className="mt-1 text-xs text-ink-secondary">Polling {pollUrl} every 1500ms…</p>}
          {deal ? (
            <pre className="mt-4 max-h-96 overflow-auto rounded-xl bg-ink p-4 text-xs text-white">
              {JSON.stringify({ deal, editable_fields: editable }, null, 2)}
            </pre>
          ) : (
            <p className="mt-4 text-sm text-ink-secondary">Extracting…</p>
          )}
          {editable.length > 0 && (
            <p className="mt-3 text-xs text-ink-secondary">
              Editable: {editable.join(", ")} — PATCH with If-Unmodified-Since, then POST /publish with
              confirmed merchant/price/currency.
            </p>
          )}
        </section>
      )}
    </main>
  );
}
