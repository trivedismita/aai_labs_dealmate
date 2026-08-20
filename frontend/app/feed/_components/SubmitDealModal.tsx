"use client";

import { useEffect, useState } from "react";
import { buildApiUrl } from "../../../lib/api";

function getCsrfToken(): string {
  if (typeof document === "undefined") return "";
  const m = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
  return m ? decodeURIComponent(m[1]) : "";
}

type ExtractedForPublish = {
  merchantId: string;
  merchantName: string;
  price: string;
  listPrice?: string | null;
  product: string;
  category: string;
  attributes?: string[];
  brandSlug?: string | null;
  status: string;
  updatedAt?: string;
  confidence?: Record<string, number>;
};

function fromWireForPublish(payload: {
  deal: {
    title: string;
    merchant: { id: string; name: string };
    price: { current: string; list: string | null; currency: string };
    category: string;
    canonical_url: string;
    status: string;
    updated_at: string;
    attributes?: string[] | null;
    brand_slug?: string | null;
  };
  field_confidence: Record<string, number>;
}): ExtractedForPublish {
  const { deal, field_confidence } = payload;
  // deal may have attributes at top-level or inside deal object depending on backend version
  const attrs = (payload as any).deal?.attributes ?? (payload as any).attributes ?? [];
  return {
    product: deal.title,
    merchantId: deal.merchant.id,
    merchantName: deal.merchant.name,
    price: deal.price.current,
    listPrice: deal.price.list,
    category: deal.category,
    attributes: Array.isArray(attrs) ? attrs : [],
    brandSlug: (deal as any).brand_slug ?? null,
    status: deal.status,
    updatedAt: deal.updated_at,
    confidence: field_confidence,
  };
}

interface SubmitDealModalProps {
  open: boolean;
  onClose: () => void;
  onPublished?: (dealId: string) => void;
}

export function SubmitDealModal({ open, onClose, onPublished }: SubmitDealModalProps) {
  const [url, setUrl] = useState("");
  const [validateMsg, setValidateMsg] = useState<string | null>(null);
  const [validating, setValidating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [isExtracting, setIsExtracting] = useState(false);
  const [dealId, setDealId] = useState<string | null>(null);
  const [extracted, setExtracted] = useState<ExtractedForPublish | null>(null);

  // Reset when opened
  useEffect(() => {
    if (open) {
      setUrl("");
      setValidateMsg(null);
      setError(null);
      setNotice(null);
      setIsExtracting(false);
      setDealId(null);
      setExtracted(null);
    }
  }, [open]);

  // Esc to close
  useEffect(() => {
    if (!open) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  async function validateUrl(value: string) {
    if (!value) {
      setValidateMsg(null);
      return;
    }
    setValidating(true);
    try {
      const res = await fetch(buildApiUrl("/v1/deals/validate-url"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: value }),
      });
      const data = await res.json();
      if (data.valid) {
        setValidateMsg(`✓ ${data.merchant_id ?? "valid"} — ${data.canonical_url ?? value}`);
      } else {
        setValidateMsg(`✗ ${data.reason || "Unsupported merchant"}`);
      }
    } catch {
      setValidateMsg(null);
    } finally {
      setValidating(false);
    }
  }

  async function pollAndPublish(activeDealId: string, pollPath: string, delayMs: number) {
    const full = pollPath.startsWith("http") ? pollPath : `${buildApiUrl(pollPath)}`;
    let lastExtracted: ExtractedForPublish | null = null;
    let lastPollData: any = null;

    for (let attempt = 0; attempt < 20; attempt += 1) {
      await new Promise((r) => setTimeout(r, delayMs));
      try {
        const res = await fetch(full, { credentials: "include" });
        if (!res.ok) break;
        const data = await res.json();
        lastPollData = data;
        if (data.deal && data.field_confidence) {
          const next = fromWireForPublish(data);
          lastExtracted = next;
          setExtracted(next);
          setNotice(`Extracted: ${next.product.slice(0, 60)} — ${next.category} ${next.attributes?.length ? `· ${next.attributes.join(", ")}` : ""}`);
          if (next.status !== "extracting") break;
        }
      } catch {
        break;
      }
    }

    // Auto-publish – ensures correct fields populated via LLM analysis before publish
    if (lastExtracted && lastExtracted.status === "needs_review") {
      setNotice(`Publishing "${lastExtracted.product.slice(0, 50)}" to feed…`);
      try {
        const publishRes = await fetch(buildApiUrl(`/v1/deals/${activeDealId}/publish`), {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": getCsrfToken(),
          },
          credentials: "include",
          body: JSON.stringify({
            confirmed: {
              merchant_id: lastExtracted.merchantId,
              price_current: lastExtracted.price,
              currency: "USD",
            },
          }),
        });
        if (!publishRes.ok) {
          const body = await publishRes.json().catch(() => ({}));
          throw new Error(body.error?.message || `Auto-publish failed ${publishRes.status}`);
        }

        // Mirror the existing submit page's localStorage + event side effects so feed pins it instantly
        try {
          if (typeof window !== "undefined") {
            localStorage.setItem("dealmate:just-published", activeDealId);
            localStorage.setItem("dealmate:just-published-at", String(Date.now()));
            const key = "dealmate.saved-overrides.v1";
            const raw = localStorage.getItem(key);
            const overrides = raw ? JSON.parse(raw) : {};
            overrides[activeDealId] = true;
            localStorage.setItem(key, JSON.stringify(overrides));
            window.dispatchEvent(new CustomEvent("dealmate:taxonomy-updated"));
            window.dispatchEvent(new CustomEvent("dealmate:feed-updated", { detail: { dealId: activeDealId } }));
          }
        } catch {}

        setNotice("Published — updating feed…");
        onPublished?.(activeDealId);
        // Small delay for UX then close
        await new Promise((r) => setTimeout(r, 500));
        onClose();
      } catch (err) {
        setNotice(null);
        setError(err instanceof Error ? err.message : String(err));
      }
    } else if (lastPollData?.deal?.status === "failed") {
      setError("Extraction failed. Try another URL or retry.");
    } else if (lastExtracted) {
      setError(`Extraction ended with status: ${lastExtracted.status}. Check deal status.`);
    } else {
      setError("Extraction timed out waiting for result. Try again.");
    }
  }

  async function handleExtract(e: React.FormEvent) {
    e.preventDefault();
    if (!url.trim()) {
      setError("Please paste a deal URL.");
      return;
    }
    setError(null);
    setNotice(null);
    setIsExtracting(true);
    setDealId(null);

    try {
      const idempotencyKey = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
      const res = await fetch(buildApiUrl("/v1/deals"), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Idempotency-Key": idempotencyKey,
          "X-CSRF-Token": getCsrfToken(),
        },
        credentials: "include",
        body: JSON.stringify({ url: url.trim() }),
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
      setNotice(`Extracting ${data.deal_id.slice(0, 8)}…`);
      const pollAfter = data.poll_after_ms || 1500;
      await pollAndPublish(data.deal_id, data.poll_url, pollAfter);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsExtracting(false);
    }
  }

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      {/* backdrop */}
      <div className="absolute inset-0 bg-black/40 backdrop-blur-sm" onClick={onClose} aria-hidden="true" />
      {/* modal */}
      <div className="glass glass-edge relative flex w-full max-w-[560px] flex-col rounded-[24px] p-6 shadow-2xl md:p-7">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="font-display text-[22px] font-bold tracking-tight text-ink">Submit a deal</h2>
            <p className="mt-1 text-[13px] leading-5 text-ink-secondary">Paste any deal URL. The extractor normalizes it in seconds and publishes to your feed.</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-border bg-white text-ink-secondary hover:text-ink"
          >
            <span aria-hidden="true" className="text-[18px] leading-none">×</span>
          </button>
        </div>

        <form onSubmit={handleExtract} className="mt-6 flex flex-col gap-3">
          <div>
            <label htmlFor="submit-deal-url" className="sr-only">
              Deal URL
            </label>
            <input
              id="submit-deal-url"
              autoFocus
              value={url}
              onChange={(e) => {
                const v = e.target.value;
                setUrl(v);
                // debounce validate
                if ((handleExtract as any)._t) clearTimeout((handleExtract as any)._t);
                (handleExtract as any)._t = setTimeout(() => validateUrl(v), 350);
              }}
              onBlur={(e) => validateUrl(e.target.value)}
              placeholder="https://www.amazon.com/dp/B0CXYZ1234"
              className="h-12 w-full rounded-2xl border border-border bg-white px-4 text-[15px] text-ink placeholder:text-ink-tertiary outline-none focus:border-fb"
              disabled={isExtracting}
            />
            <div className="mt-2 flex items-center gap-2 text-xs">
              {validating ? (
                <span className="font-medium text-ink-tertiary">Validating…</span>
              ) : validateMsg ? (
                <span className={`font-medium ${validateMsg.startsWith("✓") ? "text-[#0a7a42]" : "text-discount"}`}>{validateMsg}</span>
              ) : null}
            </div>
          </div>

          {error && (
            <p className="rounded-2xl bg-discount-bg px-3 py-2.5 text-sm font-medium text-discount" role="alert">
              {error}
            </p>
          )}
          {notice && !error && (
            <p className="rounded-2xl bg-fb-light px-3 py-2.5 text-sm font-medium text-fb" role="status">
              {notice}
            </p>
          )}

          {extracted && (
            <div className="rounded-2xl border border-border bg-white p-3">
              <p className="text-[13px] font-semibold text-ink">{extracted.product}</p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                <span className="rounded-full bg-fb-light px-2.5 py-1 text-[11px] font-semibold text-fb">{extracted.category}</span>
                {extracted.brandSlug && (
                  <span className="rounded-full bg-ink/5 px-2.5 py-1 text-[11px] font-semibold text-ink">{extracted.brandSlug}</span>
                )}
                {extracted.merchantName && (
                  <span className="rounded-full bg-ink/5 px-2.5 py-1 text-[11px] font-semibold text-ink">{extracted.merchantName}</span>
                )}
                <span className="rounded-full bg-[#e6f4ee] px-2.5 py-1 text-[11px] font-bold text-[#0a7a42]">${extracted.price}</span>
                {extracted.listPrice && (
                  <span className="rounded-full bg-ink/5 px-2.5 py-1 text-[11px] font-medium text-ink-secondary line-through">${extracted.listPrice}</span>
                )}
              </div>
              {extracted.attributes && extracted.attributes.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                  {extracted.attributes.map((a) => (
                    <span key={a} className="rounded-full border border-border bg-white px-2 py-0.5 text-[10px] font-medium text-ink-secondary">
                      {a}
                    </span>
                  ))}
                </div>
              )}
              {extracted.confidence && (
                <p className="mt-2 text-[11px] text-ink-tertiary">
                  Confidence: cat {Math.round((extracted.confidence["category"] ?? 0) * 100)}% · title {Math.round((extracted.confidence["title"] ?? 0) * 100)}% · price {Math.round((extracted.confidence["price.current"] ?? 0) * 100)}%
                  {extracted.confidence["brand"] ? ` · brand ${Math.round(extracted.confidence["brand"] * 100)}%` : ""}
                </p>
              )}
            </div>
          )}

          <div className="mt-2 flex items-center justify-end gap-3">
            <button
              type="button"
              onClick={onClose}
              disabled={isExtracting}
              className="h-10 rounded-full border border-border bg-white px-5 text-sm font-semibold text-ink hover:border-fb/30 disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isExtracting || !url.trim()}
              className="h-10 rounded-full bg-fb px-6 text-sm font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.18)] hover:bg-fb-hover disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isExtracting ? (notice?.includes("Publishing") ? "Publishing…" : "Extracting…") : "Extract & publish"}
            </button>
          </div>

          {dealId && (
            <p className="mt-1 text-center text-[11px] font-mono text-ink-tertiary">
              Deal {dealId.slice(0, 8)}… {isExtracting ? "· processing" : ""}
            </p>
          )}
        </form>

        <p className="mt-5 text-center text-[11px] leading-4 text-ink-tertiary">
          Everything stays on feed. No new page. After publish, the deal is pinned as saved and appears at the top.
        </p>
      </div>
    </div>
  );
}
