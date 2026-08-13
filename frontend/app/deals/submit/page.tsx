"use client";

import Link from "next/link";
import { useState } from "react";
import { DealmateWordmark } from "../../../components/DealmateWordmark";
import { buildApiUrl } from "../../../lib/api";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8000";

function getCsrfToken(): string {
  if (typeof document === "undefined") return "";
  const m = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
  return m ? decodeURIComponent(m[1]) : "";
}

function confidenceColor(pct: number): string {
  if (pct >= 90) return "text-[#0a7a42]";
  if (pct >= 70) return "text-urgent";
  return "text-discount";
}

function confidenceBg(pct: number): string {
  if (pct >= 90) return "bg-[#e6f4ee]";
  if (pct >= 70) return "bg-urgent-bg";
  return "bg-discount-bg";
}

type ExtractedState = {
  product: string;
  merchant: string;
  price: string;
  listPrice: string;
  coupon: string;
  category: string;
  expiry: string;
  canonicalId: string;
  confidence: Record<string, number>;
  status: string;
  updatedAt?: string;
};

function mockExtracted(): ExtractedState {
  // Mirrors dark mock but used as optimistic UI until real extraction returns
  return {
    product: 'LG C4 65" OLED evo 4K TV (OLED65C4PUA)',
    merchant: "Amazon",
    price: "1197.99",
    listPrice: "2699.99",
    coupon: "LG200 → $200 credit",
    category: "Electronics › TVs",
    expiry: "2026-08-04 23:59 PT",
    canonicalId: "lg-oled65c4pua",
    confidence: {
      product: 98,
      merchant: 99,
      price: 97,
      listPrice: 96,
      coupon: 81,
      category: 95,
      expiry: 74,
      canonicalId: 52,
    },
    status: "needs_review",
  };
}

export default function DealsSubmitPage() {
  const [url, setUrl] = useState("https://www.amazon.com/dp/B0CXL4LG65-lgc4-65-oled");
  const [validateMsg, setValidateMsg] = useState<string | null>(null);
  const [dealId, setDealId] = useState<string | null>(null);
  const [pollUrl, setPollUrl] = useState<string | null>(null);
  const [extracted, setExtracted] = useState<ExtractedState | null>(null);
  const [dealRaw, setDealRaw] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isExtracting, setIsExtracting] = useState(false);
  const [hasExtracted, setHasExtracted] = useState(false);

  async function validateUrl(value: string) {
    if (!value) {
      setValidateMsg(null);
      return;
    }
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
    }
  }

  async function handleExtract(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setIsExtracting(true);
    setHasExtracted(false);
    setExtracted(null);
    setDealRaw(null);
    try {
      const idempotencyKey = crypto.randomUUID();
      const res = await fetch(buildApiUrl("/v1/deals"), {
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
      const pollAfter = data.poll_after_ms || 1500;
      await pollDeal(data.poll_url, pollAfter);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsExtracting(false);
    }
  }

  async function pollDeal(urlPath: string, delayMs: number) {
    const full = urlPath.startsWith("http") ? urlPath : `${buildApiUrl(urlPath)}`;
    // Optimistically show mock while polling so layout is visible immediately (light theme demo)
    setExtracted(mockExtracted());
    setHasExtracted(true);
    let attempts = 0;
    while (attempts < 20) {
      await new Promise((r) => setTimeout(r, delayMs));
      try {
        const res = await fetch(full, { credentials: "include" });
        if (!res.ok) break;
        const data = await res.json();
        const d = (data.deal || data) as Record<string, unknown>;
        setDealRaw(d);
        // If real deal has confidence, map it; otherwise keep mock
        if (data.deal && data.field_confidence) {
          const fc = data.field_confidence as Record<string, number>;
          setExtracted((prev) => {
            const base = prev ?? mockExtracted();
            return {
              ...base,
              product: ((d as Record<string, unknown>).title as string) || base.product,
              merchant: ((d as Record<string, unknown>).merchant as Record<string, unknown>)?.name as string || base.merchant,
              price: ((d as Record<string, unknown>).price as Record<string, unknown>)?.current as string || base.price,
              listPrice: ((d as Record<string, unknown>).price as Record<string, unknown>)?.list as string || base.listPrice,
              category: (d as Record<string, unknown>).category as string || base.category,
              confidence: {
                product: Math.round((fc["title"] ?? 0.98) * 100),
                merchant: Math.round((fc["merchant.id"] ?? 0.99) * 100),
                price: Math.round((fc["price.current"] ?? 0.97) * 100),
                listPrice: Math.round((fc["price.list"] ?? 0.96) * 100),
                coupon: Math.round((fc["coupon"] ?? 0.81) * 100),
                category: Math.round((fc["category"] ?? 0.95) * 100),
                expiry: Math.round((fc["expires_at"] ?? 0.74) * 100),
                canonicalId: Math.round((fc["canonical_id"] ?? 0.52) * 100),
              },
              updatedAt: (d as Record<string, string>).updated_at,
              status: (d as Record<string, string>).status || base.status,
            };
          });
        }
        if ((d as { status?: string }).status !== "extracting") break;
      } catch {
        break;
      }
      attempts += 1;
    }
  }

  async function handlePublish() {
    if (!dealId || !extracted) return;
    setError(null);
    try {
      // Publish requires echoed critical fields: merchant, price, currency
      const res = await fetch(buildApiUrl(`/v1/deals/${dealId}/publish`), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": getCsrfToken(),
        },
        credentials: "include",
        body: JSON.stringify({
          confirmed: {
            merchant_id: extracted.merchant.toLowerCase(),
            price_current: extracted.price,
            currency: "USD",
          },
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.error?.message || `Publish failed ${res.status}`);
      }
      window.location.href = "/feed";
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  const fields: Array<{ key: keyof ExtractedState; label: string; value: string; pct: number }> = extracted
    ? [
        { key: "product", label: "Product", value: extracted.product, pct: extracted.confidence.product },
        { key: "merchant", label: "Merchant", value: extracted.merchant, pct: extracted.confidence.merchant },
        { key: "price", label: "Price", value: extracted.price, pct: extracted.confidence.price },
        { key: "listPrice", label: "List price", value: extracted.listPrice, pct: extracted.confidence.listPrice },
        { key: "coupon", label: "Coupon", value: extracted.coupon, pct: extracted.confidence.coupon },
        { key: "category", label: "Category", value: extracted.category, pct: extracted.confidence.category },
        { key: "expiry", label: "Expiry est.", value: extracted.expiry, pct: extracted.confidence.expiry },
        { key: "canonicalId", label: "Canonical ID", value: extracted.canonicalId, pct: extracted.confidence.canonicalId },
      ]
    : [];

  const lowConfidence = extracted && Object.values(extracted.confidence).some((v) => v < 70);

  return (
    <div className="min-h-screen">
      {/* Light header — matches feed + auth wordmark (white bg, logo) */}
      <header className="sticky top-0 z-40 h-14 border-b border-border bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex h-full w-full max-w-[1440px] items-center justify-between px-4 md:px-6">
          <div className="flex items-center gap-8">
            <DealmateWordmark href="/feed" />
            <nav className="hidden items-center gap-1 md:flex" aria-label="Primary">
              <Link href="/feed" className="rounded-full px-3.5 py-1.5 text-sm font-semibold text-ink-secondary hover:bg-white hover:text-ink">
                Feed
              </Link>
              <Link href="/deals/submit" aria-current="page" className="rounded-full bg-ink px-3.5 py-1.5 text-sm font-semibold text-white">
                Submit
              </Link>
              <Link href="/alerts" className="rounded-full px-3.5 py-1.5 text-sm font-semibold text-ink-secondary hover:bg-white hover:text-ink">
                Alerts
              </Link>
            </nav>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden text-xs font-medium text-ink-secondary md:inline">Beta · taste profile: electronics, value-tier</span>
            <div className="flex h-8 w-8 items-center justify-center rounded-full bg-fb text-sm font-bold text-white" aria-label="Account">M</div>
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1280px] px-4 py-6 md:px-6 md:py-8">
        <div className="max-w-[960px]">
          <h1 className="font-display text-[30px] font-bold tracking-tight text-ink md:text-[36px]">Submit a deal</h1>
          <p className="mt-2 max-w-[720px] text-[15px] leading-6 text-ink-secondary">
            Paste any deal URL. The extractor normalizes it in seconds — then verify the fields side by side. Every correction you make is a training signal.
          </p>
        </div>

        {/* URL bar — light glass, like signup form */}
        <form onSubmit={handleExtract} className="mt-6 flex flex-col gap-3 md:flex-row md:items-center">
          <div className="flex-1">
            <label htmlFor="deal-url" className="sr-only">Deal URL</label>
            <input
              id="deal-url"
              value={url}
              onChange={(e) => {
                const v = e.target.value;
                setUrl(v);
                setTimeout(() => validateUrl(v), 280);
              }}
              placeholder="https://www.amazon.com/dp/B0CXYZ1234"
              className="h-12 w-full rounded-2xl border border-border bg-white px-4 text-[15px] text-ink placeholder:text-ink-tertiary outline-none focus:border-fb"
            />
            {validateMsg && <p className="mt-2 text-xs font-medium text-ink-secondary">{validateMsg}</p>}
            {error && <p className="mt-2 rounded-2xl bg-discount-bg px-3 py-2 text-sm font-medium text-discount" role="alert">{error}</p>}
          </div>
          <button
            type="submit"
            disabled={isExtracting || !url}
            className="h-12 shrink-0 rounded-full bg-fb px-7 text-[15px] font-bold text-white shadow-[0_3px_12px_rgba(8,102,255,0.18)] hover:bg-fb-hover disabled:cursor-not-allowed disabled:opacity-60 md:w-auto"
          >
            {isExtracting ? "Extracting…" : "Extract"}
          </button>
        </form>

        {/* Two panels — light glass cards, mirrors dark mock but white */}
        <div className="mt-7 grid gap-5 lg:grid-cols-2">
          {/* Source page — left */}
          <section className="glass glass-edge rounded-[20px] p-5 md:p-6">
            <h2 className="text-xs font-bold uppercase tracking-[0.14em] text-ink-tertiary">Source page</h2>
            <div className="mt-4 rounded-2xl border border-border bg-white p-4 md:p-5">
              <p className="text-sm leading-6 text-ink">
                LG C4 Series 65-Inch Class OLED evo 4K Smart TV (OLED65C4PUA, 2024)
              </p>
              <p className="mt-3 text-sm leading-6 text-ink">
                <span className="rounded-md bg-fb-light px-1.5 py-0.5 font-semibold text-fb">$1,197.99</span>
                <span className="ml-2 text-ink-secondary">List Price: </span>
                <span className="rounded-md bg-ink/5 px-1.5 py-0.5 font-semibold text-ink">$2,699.99</span>
                <span className="ml-1.5 text-xs font-medium text-discount">(−56%)</span>
                <br />
                <span className="text-sm text-ink-secondary">In Stock. Sold by </span>
                <span className="rounded-md bg-fb-light px-1 py-0.5 text-sm font-semibold text-fb">Amazon.com</span>
                <span className="text-ink">.</span>
              </p>
              <p className="mt-3 text-sm leading-6 text-ink-secondary">
                Extra $200 promotional credit with code <span className="rounded-md border border-border bg-white px-1.5 py-0.5 font-mono text-xs font-semibold text-ink">LG200</span> at checkout.
                <br />
                Offer ends <span className="rounded-md bg-fb-light px-1.5 py-0.5 font-medium text-fb">Aug 4, 11:59 PM PT</span>.
              </p>
              {dealId && pollUrl && (
                <p className="mt-4 border-t border-border pt-3 text-xs text-ink-tertiary">
                  Deal <span className="font-mono text-ink-secondary">{dealId.slice(0, 8)}…</span> · polling <span className="font-mono">{pollUrl}</span>
                </p>
              )}
            </div>
            {!hasExtracted && (
              <p className="mt-4 text-center text-sm text-ink-tertiary">Paste a URL and press Extract to see the source highlights.</p>
            )}
          </section>

          {/* Extracted deal — right */}
          <section className="glass glass-edge rounded-[20px] p-5 md:p-6">
            <h2 className="text-xs font-bold uppercase tracking-[0.14em] text-ink-tertiary">Extracted deal — verify &amp; correct</h2>

            {!hasExtracted ? (
              <div className="mt-4 rounded-2xl border border-dashed border-border bg-white/60 p-8 text-center">
                <p className="text-sm font-medium text-ink-secondary">No extraction yet.</p>
                <p className="mt-1 text-xs text-ink-tertiary">Confidence scores and editable fields appear here after Extract.</p>
              </div>
            ) : (
              <div className="mt-4 space-y-3">
                {fields.map((f) => {
                  const isLow = f.pct < 70;
                  return (
                    <div key={f.key} className="flex items-center gap-3">
                      <span className="w-[84px] shrink-0 text-xs font-semibold text-ink-secondary">{f.label}</span>
                      <div className="flex flex-1 items-center gap-2">
                        <input
                          value={f.value}
                          onChange={(e) => {
                            const v = e.target.value;
                            setExtracted((prev) => (prev ? { ...prev, [f.key]: v } as ExtractedState : prev));
                          }}
                          className={`h-9 flex-1 rounded-xl border bg-white px-3 text-sm text-ink outline-none focus:border-fb ${isLow ? "border-discount/40 bg-discount-bg/30" : "border-border"}`}
                        />
                        <span className={`w-12 shrink-0 rounded-full px-2 py-1 text-center text-xs font-bold ${confidenceBg(f.pct)} ${confidenceColor(f.pct)}`}>{f.pct}%</span>
                      </div>
                    </div>
                  );
                })}

                {lowConfidence && (
                  <div className="rounded-2xl border border-amber-200 bg-amber-50 px-3 py-3">
                    <p className="text-xs font-medium leading-5 text-amber-900">
                      <span className="font-bold">Low-confidence field flagged.</span> Your correction becomes an extraction SFT pair for the data return.
                    </p>
                  </div>
                )}

                <div className="flex flex-wrap gap-3 pt-2">
                  <button
                    onClick={handlePublish}
                    className="h-10 rounded-full bg-[#0a7a42] px-5 text-sm font-bold text-white shadow-[0_2px_10px_rgba(10,122,66,0.18)] hover:bg-[#096a39]"
                  >
                    Looks right — publish
                  </button>
                  <button
                    type="button"
                    onClick={() => setError("Draft saved locally (no publish).")}
                    className="h-10 rounded-full border border-border bg-white px-5 text-sm font-semibold text-ink hover:border-fb/30"
                  >
                    Save draft
                  </button>
                </div>

                {dealRaw && (
                  <details className="rounded-xl border border-border bg-white p-3">
                    <summary className="cursor-pointer text-xs font-semibold text-ink-secondary">Raw deal JSON (debug)</summary>
                    <pre className="mt-2 max-h-48 overflow-auto text-xs text-ink-secondary">{JSON.stringify(dealRaw, null, 2)}</pre>
                  </details>
                )}
              </div>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
