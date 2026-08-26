"use client";

import { useEffect, useState } from "react";
import type { AlertRow, ParseAlertResponse, AlertMatch } from "../_lib/types";
import { parseAlert, listAlerts, createAlert, deleteAlertRow, listAlertMatches, getLastViewed, setLastViewed, computeNewCount } from "../_lib/alertsApi";
import { AlertInput } from "./AlertInput";
import { ParsedChips } from "./ParsedChips";
import { AmbiguityBanner } from "./AmbiguityBanner";
import { AlertRow as AlertRowComp } from "./AlertRow";

interface AlertsTabProps {
  onSave: (id: string) => void;
  onOpen: (id: string) => void;
  onCountsChange?: (total: number, newTotal: number) => void;
}

export function AlertsTab({ onSave, onOpen, onCountsChange }: AlertsTabProps) {
  const [raw, setRaw] = useState("");
  const [parseRes, setParseRes] = useState<ParseAlertResponse | null>(null);
  const [parsing, setParsing] = useState(false);
  const [creating, setCreating] = useState(false);
  const [alerts, setAlerts] = useState<AlertRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [matchesMap, setMatchesMap] = useState<Record<string, { newCount: number; total: number }>>({});
  // eslint-disable-next-line @typescript-eslint/no-unused-vars -- kept for future watermark display
  const [lastViewed, setLastViewedState] = useState<Record<string, string>>({});
  const [fullMatches, setFullMatches] = useState<Record<string, AlertMatch[]>>({});

  // Debounced parse with seq dedup + error handling (Phase 1: abort+seq was in alertsApi but removed)
  // Fixes "dell monitor under 400" showing Parsing… forever when LLM gateway times out or 429 rate limit.
  useEffect(() => {
    if (!raw.trim()) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- clear parse when input empty
      setParseRes(null);
      setParsing(false);
      return;
    }
    // eslint-disable-next-line react-hooks/set-state-in-effect -- sequence tracking for dedup
    let cancelled = false;
    const t = setTimeout(() => {
      void (async () => {
        setParsing(true);
        setError(null);
        try {
          const res = await parseAlert(raw);
          if (!cancelled) {
            setParseRes(res);
          }
        } catch (e) {
          if (!cancelled) {
            const msg = (e as Error).message || "Unable to parse";
            // Surface rate limit / validation errors rather than silently leaving Create disabled
            if (msg.toLowerCase().includes("rate limit")) {
              setError(msg + " — try again in a minute. Showing last understanding if available.");
            } else {
              setError(msg);
            }
            // Keep previous parseRes if exists so user can still create from last understanding
          }
        } finally {
          if (!cancelled) {
            setParsing(false);
          }
        }
      })();
    }, 350);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [raw]);

  // Load alerts – parallelize per-alert matches (was sequential await in loop → N+1 blocking)
  async function load() {
    const rows = await listAlerts().catch((e: Error) => {
      setError(e.message);
      return [] as AlertRow[];
    });
    setAlerts(rows);
    const lv = getLastViewed();
    setLastViewedState(lv);
    const matchesResults = await Promise.all(rows.map((r) => listAlertMatches(r.id)));
    const map: Record<string, { newCount: number; total: number }> = {};
    const full: Record<string, AlertMatch[]> = {};
    matchesResults.forEach(({ matches }, i) => {
      const r = rows[i];
      const newC = computeNewCount(matches, lv[r.id] ?? null);
      map[r.id] = { newCount: newC, total: matches.length };
      full[r.id] = matches;
    });
    setMatchesMap(map);
    setFullMatches(full);
    if (onCountsChange) {
      const totalNew = Object.values(map).reduce((s, v) => s + v.newCount, 0);
      onCountsChange(rows.length, totalNew);
    }
  }

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- load() sets state after async boundary (localStorage + matches)
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- load is stable for initial mount
  }, []);

  async function handleCreate() {
    if (!raw.trim()) {
      setError("Type something first — e.g. 'dell monitor under $400'");
      return;
    }
    if (!parseRes) {
      setError("Still parsing or rate-limited — wait a moment then try again. If this persists, try a simpler phrase like 'monitor under $400'.");
      return;
    }
    // Must have at least one criterion (category, attribute, brand, or price) — otherwise matches every deal
    const p = parseRes.parsed;
    if (!p.category && (!p.attributes || p.attributes.length === 0) && p.max_price == null && !p.brand) {
      setError("We couldn't understand a category, brand, or price from that — try 'dell monitor under $400'.");
      return;
    }
    setCreating(true);
    setError(null);
    try {
      await createAlert(raw.trim(), parseRes.parsed);
      setRaw("");
      setParseRes(null);
      // Requirement: new category from alert should appear in category list / profile
      if (typeof window !== "undefined") {
        window.dispatchEvent(new CustomEvent("dealmate:taxonomy-updated"));
      }
      await load();
    } catch (e) {
      const msg = (e as Error).message || "";
      // CSRF failure means session cookie still present but csrf cookie was deleted via JS (handleSessionExpired can't delete HttpOnly session)
      // Surface actionable message and trigger re-login
      if (msg.toLowerCase().includes("csrf")) {
        setError("CSRF token missing or invalid — your session expired. Please log out and log in again, or clear cookies for localhost and sign in as demo@example.com / dealmate-demo.");
        try {
          if (typeof window !== "undefined") {
            // Try to clear via logout endpoint so HttpOnly session is removed too
            const m = document.cookie.match(/(?:^|; )dealmate_csrf=([^;]*)/);
            const csrf = m ? decodeURIComponent(m[1]) : "";
            await fetch("http://localhost:8000/v1/auth/logout", {
              method: "POST",
              credentials: "include",
              headers: csrf ? { "X-CSRF-Token": csrf } : {},
            }).catch(() => {});
            window.dispatchEvent(new CustomEvent("dealmate:auth-changed"));
          }
        } catch {}
      } else {
        // The server's message is the useful one — "You already have 20 active
        // alerts", "Sign in to continue" — so it is shown rather than replaced.
        setError(msg);
      }
    } finally {
      setCreating(false);
    }
  }

  async function handleDelete(id: string) {
    setError(null);
    try {
      await deleteAlertRow(id);
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function handleViewAlert(id: string) {
    setLastViewed(id);
    setLastViewedState((prev) => ({ ...prev, [id]: new Date().toISOString() }));
    // after viewing, recompute new counts locally
    setMatchesMap((prev) => ({ ...prev, [id]: { ...(prev[id] ?? { total: 0 }), newCount: 0 } }));
    if (onCountsChange) {
      const totalNew = Object.values({ ...matchesMap, [id]: { ...(matchesMap[id] ?? { total: 0 }), newCount: 0 } }).reduce((s, v) => s + v.newCount, 0);
      onCountsChange(alerts.length, totalNew);
    }
  }

  const empty = alerts.length === 0;

  return (
    <div className="flex flex-col gap-4">
      <AlertInput value={raw} onChange={setRaw} onSubmit={handleCreate} loading={parsing || creating} />

      {error && (
        <p className="rounded-2xl bg-discount-bg px-4 py-3 text-sm font-medium text-discount" role="alert">
          {error}
        </p>
      )}

      {parseRes && (
        <div className="glass rounded-2xl p-4">
          <div className="flex flex-col gap-3">
            <ParsedChips
              parsed={parseRes.parsed}
              confidence={parseRes.confidence}
              onRemoveAttribute={(attr) =>
                setParseRes((prev) =>
                  prev ? { ...prev, parsed: { ...prev.parsed, attributes: prev.parsed.attributes.filter((a) => a !== attr) } } : null,
                )
              }
              onClearCategory={() =>
                setParseRes((prev) => (prev ? { ...prev, parsed: { ...prev.parsed, category: null } } : null))
              }
              onClearBrand={() =>
                setParseRes((prev) => (prev ? { ...prev, parsed: { ...prev.parsed, brand: null } } : null))
              }
              onPriceChange={(price) =>
                setParseRes((prev) =>
                  prev ? { ...prev, parsed: { ...prev.parsed, max_price: price, currency: price != null ? "USD" : null } } : null,
                )
              }
            />
            <AmbiguityBanner ambiguities={parseRes.ambiguities} />
          </div>
        </div>
      )}

      {empty ? (
        <div className="glass flex flex-col items-center gap-2 rounded-2xl px-6 py-16 text-center">
          <span className="text-3xl">🔔</span>
          <p className="font-display text-lg font-semibold">No alerts yet</p>
          <p className="max-w-sm text-sm text-ink-secondary">
            Describe a product above — e.g. “Nike air force 1” or “adidas running shoes under $120” — and we’ll notify you when it’s on sale.
          </p>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          {alerts.map((a) => {
            const enriched: AlertRow = {
              ...a,
              match_count: matchesMap[a.id]?.total ?? a.match_count,
            };
            return (
              <div key={a.id} onMouseEnter={() => handleViewAlert(a.id)} onFocus={() => handleViewAlert(a.id)}>
                <AlertRowComp
                  alert={enriched}
                  matches={fullMatches[a.id] ?? []}
                  newCount={matchesMap[a.id]?.newCount ?? 0}
                  onSave={onSave}
                  onOpen={onOpen}
                  onDelete={handleDelete}
                />
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
