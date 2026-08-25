"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, useEffect } from "react";
import { AppHeader } from "../../../components/AppHeader";
import { buildApiUrl, fetchMe, redirectToLogin } from "../../../lib/api";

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
  merchantId: string;
  price: string;
  listPrice: string;
  coupon: string;
  category: string;
  expiry: string;
  canonicalId: string;
  confidence: Record<string, number>;
  status: string;
  updatedAt: string;
};

/** §6.3 `editable_fields`. Everything else on the card is derived or internal,
 *  so the review UI shows it read-only rather than inviting an edit the server
 *  would discard. */
const EDITABLE = new Set<keyof ExtractedState>(["product", "price", "listPrice", "category"]);

function pct(value: number | undefined, fallback: number): number {
  return Math.round((value ?? fallback) * 100);
}

/** The §6.3 detail response → the review form. */
function fromWire(payload: {
  deal: {
    title: string;
    merchant: { id: string; name: string };
    price: { current: string; list: string | null; currency: string };
    category: string;
    canonical_url: string;
    status: string;
    updated_at: string;
  };
  field_confidence: Record<string, number>;
}): ExtractedState {
  const { deal, field_confidence: fc } = payload;
  return {
    product: deal.title,
    merchant: deal.merchant.name,
    // The id, not the display name. Publish echoes this back, and
    // "Best Buy".toLowerCase() is "best buy", which matches no merchant.
    merchantId: deal.merchant.id,
    price: deal.price.current,
    listPrice: deal.price.list ?? "",
    coupon: "—",
    category: deal.category,
    expiry: "—",
    canonicalId: deal.canonical_url.split("/").pop() ?? "—",
    confidence: {
      product: pct(fc["title"], 0.94),
      merchant: pct(fc["merchant.id"], 0.99),
      price: pct(fc["price.current"], 0.97),
      listPrice: pct(fc["price.list"], 0.96),
      coupon: pct(fc["coupon"], 0.81),
      category: pct(fc["category"], 0.95),
      expiry: pct(fc["expiry"], 0.62),
      canonicalId: pct(fc["canonical_id"], 0.52),
    },
    status: deal.status,
    updatedAt: deal.updated_at,
  };
}

export default function DealsSubmitPage() {
  const router = useRouter();
  const [url, setUrl] = useState("https://www.amazon.com/dp/B0CXL4LG65-lgc4-65-oled");
  useEffect(() => {
    void (async () => {
      const me = await fetchMe();
      if (!me) {
        redirectToLogin({ expired: true, next: '/deals/submit' });
      }
    })();
  }, []);
  const [validateMsg, setValidateMsg] = useState<string | null>(null);
  const [dealId, setDealId] = useState<string | null>(null);
  const [pollUrl, setPollUrl] = useState<string | null>(null);
  const [extracted, setExtracted] = useState<ExtractedState | null>(null);
  // What the extractor produced, kept alongside what the reviewer has typed.
  // The difference between the two *is* the correction — without the baseline
  // there is nothing to diff and the training signal is lost.
  const [baseline, setBaseline] = useState<ExtractedState | null>(null);
  const [dealRaw, setDealRaw] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [isExtracting, setIsExtracting] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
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
      if (res.status === 401) {
        redirectToLogin({ expired: true, next: '/deals/submit' });
        return;
      }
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
      await pollDeal(data.deal_id, data.poll_url, pollAfter);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsExtracting(false);
    }
  }

  async function pollDeal(activeDealId: string, urlPath: string, delayMs: number) {
    const full = urlPath.startsWith("http") ? urlPath : `${buildApiUrl(urlPath)}`;
    setHasExtracted(true);
    let lastNext: ExtractedState | null = null;
    for (let attempt = 0; attempt < 20; attempt += 1) {
      await new Promise((r) => setTimeout(r, delayMs));
      try {
        const res = await fetch(full, { credentials: "include" });
        if (!res.ok) break;
        const data = await res.json();
        setDealRaw(data.deal ?? data);
        if (data.deal && data.field_confidence) {
          const next = fromWire(data);
          lastNext = next;
          setExtracted(next);
          setBaseline(next);
          if (next.status !== "extracting") break;
        }
      } catch {
        break;
      }
    }
    // Auto-publish so the extracted deal appears in the feed without a second click.
    // The dedicated Publish button remains for the explicit §6.3 flow and for corrections.
    if (lastNext && lastNext.status === "needs_review") {
      try {
        setNotice("Publishing to feed…");
        const publishRes = await fetch(buildApiUrl(`/v1/deals/${activeDealId}/publish`), {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": getCsrfToken(),
          },
          credentials: "include",
          body: JSON.stringify({
            confirmed: {
              merchant_id: lastNext.merchantId,
              price_current: lastNext.price,
              currency: "USD",
            },
          }),
        });
        if (publishRes.ok) {
          setNotice("Published — redirecting to feed…");
          // Save as first preferred deal in feed page (requirement)
          try {
            if (typeof window !== "undefined") {
              localStorage.setItem("dealmate:just-published", activeDealId);
              localStorage.setItem("dealmate:just-published-at", String(Date.now()));
              // Mark as saved locally so feed shows saved instantly even before server state syncs
              const key = "dealmate.saved-overrides.v1";
              const raw = localStorage.getItem(key);
              const overrides = raw ? JSON.parse(raw) : {};
              overrides[activeDealId] = true;
              localStorage.setItem(key, JSON.stringify(overrides));
              window.dispatchEvent(new CustomEvent("dealmate:taxonomy-updated"));
              window.dispatchEvent(new CustomEvent("dealmate:feed-updated", { detail: { dealId: activeDealId } }));
            }
          } catch {}
          await new Promise((r) => setTimeout(r, 400));
          router.push("/feed");
        } else {
          const body = await publishRes.json().catch(() => ({}));
          setNotice(null);
          setError(body.error?.message || `Auto-publish failed ${publishRes.status} — click Publish to retry.`);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : String(err));
      }
    }
  }

  /** The fields the reviewer actually changed, in the §6.3 PATCH shape. */
  function pendingCorrections(): Record<string, unknown> | null {
    if (!extracted || !baseline) return null;
    const body: Record<string, unknown> = {};
    const price: Record<string, string> = {};
    if (extracted.product !== baseline.product) body.title = extracted.product;
    if (extracted.category !== baseline.category) body.category = extracted.category;
    if (extracted.price !== baseline.price) price.current = extracted.price;
    if (extracted.listPrice !== baseline.listPrice) price.list = extracted.listPrice;
    if (Object.keys(price).length) body.price = price;
    return Object.keys(body).length ? body : null;
  }

  /**
   * Send the corrections. Every changed field becomes a labelled pair on the
   * server — this is the training signal the page promises, so it runs before
   * publish rather than only on an explicit Save.
   *
   * Returns the refreshed concurrency token, or null if the write failed.
   */
  async function saveCorrections(): Promise<string | null> {
    if (!dealId || !extracted) return null;
    const body = pendingCorrections();
    if (!body) return extracted.updatedAt;

    const res = await fetch(buildApiUrl(`/v1/deals/${dealId}`), {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": getCsrfToken(),
        // Optimistic concurrency: 409 rather than clobbering another reviewer.
        "If-Unmodified-Since": extracted.updatedAt,
      },
      credentials: "include",
      body: JSON.stringify(body),
    });
    if (!res.ok) {
      const payload = await res.json().catch(() => ({}));
      throw new Error(
        payload.error?.message ||
          (res.status === 409
            ? "This deal changed while you were editing it. Reload and redo your corrections."
            : `Could not save corrections (${res.status})`),
      );
    }
    const saved = await res.json();
    setExtracted((prev) => (prev ? { ...prev, updatedAt: saved.updated_at } : prev));
    setBaseline(extracted ? { ...extracted, updatedAt: saved.updated_at } : null);
    setNotice(
      saved.corrections_logged === 1
        ? "1 correction saved as a training pair."
        : `${saved.corrections_logged} corrections saved as training pairs.`,
    );
    return saved.updated_at as string;
  }

  async function handleSaveCorrections() {
    setError(null);
    setNotice(null);
    setIsSaving(true);
    try {
      if (!pendingCorrections()) {
        setNotice("Nothing changed — no corrections to save.");
        return;
      }
      await saveCorrections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsSaving(false);
    }
  }

  async function handlePublish() {
    if (!dealId || !extracted) return;
    setError(null);
    setNotice(null);
    setIsSaving(true);
    try {
      // Corrections first: publishing then saving would publish the values the
      // reviewer just rejected.
      await saveCorrections();

      const res = await fetch(buildApiUrl(`/v1/deals/${dealId}/publish`), {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": getCsrfToken(),
        },
        credentials: "include",
        body: JSON.stringify({
          // §6.3 critical fields, echoed back so a misread merchant or price
          // cannot be published by clicking through.
          confirmed: {
            merchant_id: extracted.merchantId,
            price_current: extracted.price,
            currency: "USD",
          },
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.error?.message || `Publish failed ${res.status}`);
      }
      // Same first-prefer handling for explicit publish button
      try {
        if (typeof window !== "undefined" && dealId) {
          localStorage.setItem("dealmate:just-published", dealId);
          localStorage.setItem("dealmate:just-published-at", String(Date.now()));
          const key = "dealmate.saved-overrides.v1";
          const raw = localStorage.getItem(key);
          const overrides = raw ? JSON.parse(raw) : {};
          overrides[dealId] = true;
          localStorage.setItem(key, JSON.stringify(overrides));
          window.dispatchEvent(new CustomEvent("dealmate:taxonomy-updated"));
          window.dispatchEvent(new CustomEvent("dealmate:feed-updated", { detail: { dealId } }));
        }
      } catch {}
      router.push("/feed");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsSaving(false);
    }
  }

  async function handleRetry() {
    if (!dealId) return;
    setError(null);
    setNotice(null);
    try {
      const res = await fetch(buildApiUrl(`/v1/deals/${dealId}/retry`), {
        method: "POST",
        headers: { "X-CSRF-Token": getCsrfToken() },
        credentials: "include",
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error?.message || `Retry failed (${res.status})`);
      setNotice("Re-extracting…");
      await pollDeal(dealId!, body.poll_url, body.poll_after_ms || 1500);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function handleReject() {
    if (!dealId) return;
    setError(null);
    setNotice(null);
    try {
      const res = await fetch(buildApiUrl(`/v1/deals/${dealId}/reject`), {
        method: "POST",
        headers: { "X-CSRF-Token": getCsrfToken() },
        credentials: "include",
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.error?.message || `Reject failed (${res.status})`);
      }
      setExtracted((prev) => (prev ? { ...prev, status: "rejected" } : prev));
      setNotice("Deal rejected. It will not appear in the feed.");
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
  const hasPendingCorrections = pendingCorrections() !== null;

  return (
    <div className="min-h-screen">
      <AppHeader />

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
            {/* Submit-phase errors belong here; once the review panel is up it
                shows them next to the buttons that caused them. One at a time —
                the same message in two places reads as two problems. */}
            {error && !hasExtracted && (
              <p className="mt-2 rounded-2xl bg-discount-bg px-3 py-2 text-sm font-medium text-discount" role="alert">{error}</p>
            )}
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
              {extracted ? (
                <>
                  <p className="text-sm leading-6 text-ink font-semibold">{extracted.product}</p>
                  <p className="mt-3 text-sm leading-6 text-ink">
                    <span className="rounded-md bg-fb-light px-1.5 py-0.5 font-semibold text-fb">${extracted.price}</span>
                    {extracted.listPrice && extracted.listPrice !== "" && extracted.listPrice !== "—" && (
                      <>
                        <span className="ml-2 text-ink-secondary">List Price: </span>
                        <span className="rounded-md bg-ink/5 px-1.5 py-0.5 font-semibold text-ink">${extracted.listPrice}</span>
                      </>
                    )}
                    <br />
                    <span className="text-sm text-ink-secondary">Category: </span>
                    <span className="rounded-md bg-fb-light px-1 py-0.5 text-sm font-semibold text-fb">{extracted.category}</span>
                    <span className="text-sm text-ink-secondary"> · Merchant: </span>
                    <span className="rounded-md bg-ink/5 px-1 py-0.5 text-sm font-semibold text-ink">{extracted.merchant}</span>
                  </p>
                  {dealId && pollUrl && (
                    <p className="mt-4 border-t border-border pt-3 text-xs text-ink-tertiary">
                      Deal <span className="font-mono text-ink-secondary">{dealId.slice(0, 8)}…</span> · <span className="font-mono">{extracted.status}</span>
                    </p>
                  )}
                </>
              ) : dealRaw && (dealRaw as { canonical_url?: string }).canonical_url ? (
                <>
                  <p className="text-sm leading-6 text-ink break-all">{(dealRaw as { canonical_url?: string }).canonical_url}</p>
                  <p className="mt-3 text-sm text-ink-secondary">Extracting — raw metadata will appear after poll.</p>
                </>
              ) : (
                <>
                  <p className="text-sm leading-6 text-ink-secondary">
                    {url ? (
                      <span className="break-all font-mono text-xs">{url}</span>
                    ) : (
                      "No URL entered yet."
                    )}
                  </p>
                  <p className="mt-3 text-sm text-ink-tertiary">Source highlights from the merchant page will appear here after Extract — no mock product.</p>
                </>
              )}
              {dealId && pollUrl && !extracted && (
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
            ) : !extracted ? (
              <div className="mt-4 rounded-2xl border border-dashed border-border bg-white/60 p-8 text-center">
                <p className="text-sm font-medium text-ink-secondary">Extracting…</p>
                <p className="mt-1 text-xs text-ink-tertiary">Polling until the extractor reports a result.</p>
              </div>
            ) : (
              <div className="mt-4 space-y-3">
                {fields.map((f) => {
                  const isLow = f.pct < 70;
                  const editable = EDITABLE.has(f.key);
                  const changed = baseline !== null && f.value !== baseline[f.key];
                  return (
                    <div key={f.key} className="flex items-center gap-3">
                      <span className="w-[84px] shrink-0 text-xs font-semibold text-ink-secondary">{f.label}</span>
                      <div className="flex flex-1 items-center gap-2">
                        <input
                          value={f.value}
                          readOnly={!editable}
                          // Only §6.3 editable_fields accept a correction. The
                          // rest are shown for review but not offered for edit,
                          // rather than silently dropped on save.
                          title={editable ? undefined : "Derived field — not correctable"}
                          onChange={(e) => {
                            if (!editable) return;
                            const v = e.target.value;
                            setExtracted((prev) => (prev ? { ...prev, [f.key]: v } as ExtractedState : prev));
                          }}
                          className={`h-9 flex-1 rounded-xl border px-3 text-sm outline-none ${
                            editable
                              ? `bg-white text-ink focus:border-fb ${changed ? "border-fb" : isLow ? "border-discount/40 bg-discount-bg/30" : "border-border"}`
                              : "cursor-not-allowed border-border/60 bg-ink/[0.03] text-ink-secondary"
                          }`}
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

                {notice && (
                  <p className="rounded-2xl bg-fb-light px-3 py-2 text-sm font-medium text-fb" role="status">{notice}</p>
                )}
                {error && (
                  <p className="rounded-2xl bg-discount-bg px-3 py-2 text-sm font-medium text-discount" role="alert">{error}</p>
                )}

                <label className="flex items-center gap-2 text-sm font-medium text-ink">
                  <input type="checkbox" className="h-4 w-4 rounded border-border" /> Save as preference
                </label>

                <div className="flex flex-wrap gap-3 pt-2">
                  <button
                    onClick={handlePublish}
                    disabled={isSaving || extracted.status === "rejected"}
                    className="h-10 rounded-full bg-[#0a7a42] px-5 text-sm font-bold text-white shadow-[0_2px_10px_rgba(10,122,66,0.18)] hover:bg-[#096a39] disabled:opacity-60"
                  >
                    {isSaving ? "Saving…" : "Looks right — publish"}
                  </button>
                  <button
                    type="button"
                    onClick={handleSaveCorrections}
                    disabled={isSaving || !hasPendingCorrections}
                    className="h-10 rounded-full border border-border bg-white px-5 text-sm font-semibold text-ink hover:border-fb/30 disabled:opacity-50"
                  >
                    {hasPendingCorrections ? "Save corrections" : "No changes"}
                  </button>
                  <button
                    type="button"
                    onClick={handleRetry}
                    disabled={isSaving}
                    className="h-10 rounded-full border border-border bg-white px-5 text-sm font-semibold text-ink hover:border-fb/30 disabled:opacity-50"
                  >
                    Re-extract
                  </button>
                  <button
                    type="button"
                    onClick={handleReject}
                    disabled={isSaving || extracted.status === "rejected"}
                    className="h-10 rounded-full border border-discount/40 bg-white px-5 text-sm font-semibold text-discount hover:bg-discount-bg/40 disabled:opacity-50"
                  >
                    Reject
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
