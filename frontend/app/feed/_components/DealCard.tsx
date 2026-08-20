"use client";

import { Fragment, useEffect, useState } from "react";
import { Heart } from "lucide-react";
import type { DealUI, TaxonomyCategory } from "../_lib/types";
import { displayPrice } from "../_lib/mappers";

interface DealCardProps {
  deal: DealUI;
  onSave: (id: string) => void;
  onOpen: (id: string) => void;
  /** Taxonomy for dynamic label lookup – avoids hardcoded top-level map (Argus) */
  taxonomy?: TaxonomyCategory[];
}

function humanizeSlug(slug: string): string {
  return slug
    .replace(/-/g, " ")
    .replace(/\./g, " ")
    .split(" ")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ")
    .trim();
}

function categoryDisplayLabel(categorySlug: string, taxonomy?: TaxonomyCategory[]): string {
  if (!categorySlug) return "General";
  const top = categorySlug.split(".")[0] || "";
  // Prefer taxonomy label for top-level slug (dynamic, not hardcoded)
  if (taxonomy) {
    const found = taxonomy.find((c) => c.slug === top);
    if (found?.label) return found.label;
  }
  // Fallback map only for legacy slugs where taxonomy not yet loaded – minimal
  const fallback: Record<string, string> = {
    electronics: "Electronics",
    health: "Health",
    grocery: "Grocery",
    beauty: "Beauty",
    home: "Home",
    apparel: "Apparel",
    gaming: "Gaming",
    outdoors: "Outdoors",
    baby: "Baby",
    tools: "Tools",
    auto: "Auto",
    travel: "Travel",
    pets: "Pets",
    custom: "General",
  };
  return fallback[top] ?? humanizeSlug(top);
}

function upgradeToHighRes(url: string): string {
  // Avoid blurry upscaled thumbnails: rewrite low-res RSS URLs to high-res
  try {
    if (url.includes("hip2save.com") && url.includes("resize=")) {
      return url.split("?")[0];
    }
    if (url.includes("static.slickdealscdn.com")) {
      return url
        .replace("/125x125/", "/600x600/")
        .replace("/200x200/", "/600x600/")
        .replace("/300x300/", "/600x600/");
    }
    if (url.includes("techbargains.com")) {
      return url.replace("size_125x125", "size_400x400").replace("size_200x200", "size_400x400");
    }
    if (url.includes("images.unsplash.com")) {
      if (/w=\d+/.test(url)) {
        return url.replace(/w=\d+/, "w=1200");
      }
      return url + (url.includes("?") ? "&w=1200" : "?w=1200");
    }
  } catch {}
  return url;
}

function fallbackImageForCategory(category: string): string {
  const mapping: Record<string, string> = {
    electronics: "https://images.unsplash.com/photo-1498049794561-7780e7231666?q=80&w=1200&auto=format&fit=crop",
    home: "https://images.unsplash.com/photo-1586023492125-27b2c045efd7?q=80&w=1200&auto=format&fit=crop",
    fashion: "https://images.unsplash.com/photo-1489987707025-afc232f7ea0f?q=80&w=1200&auto=format&fit=crop",
    beauty: "https://images.unsplash.com/photo-1596462502278-27bfdc403348?q=80&w=1200&auto=format&fit=crop",
    sports: "https://images.unsplash.com/photo-1461896836934-ffe607ba8211?q=80&w=1200&auto=format&fit=crop",
    toys: "https://images.unsplash.com/photo-1596461404969-9ae70f2830c1?q=80&w=1200&auto=format&fit=crop",
  };
  const top = category.split(".")[0] || "";
  return mapping[top] || "https://images.unsplash.com/photo-1607082348824-0a96f2a4b9da?q=80&w=1200&auto=format&fit=crop";
}

export function DealCard({ deal, onSave, onOpen, taxonomy }: DealCardProps) {
  const [imgError, setImgError] = useState(false);
  const [currentSrc, setCurrentSrc] = useState<string | null>(deal.imageUrl ? upgradeToHighRes(deal.imageUrl) : null);
  const [fallbackTried, setFallbackTried] = useState(false);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reset chain when deal changes
    setImgError(false);
    setFallbackTried(false);
    setCurrentSrc(deal.imageUrl ? upgradeToHighRes(deal.imageUrl) : null);
  }, [deal.id, deal.imageUrl]);

  const metaParts: string[] = [];
  if (deal.savesCount > 0) metaParts.push(`${deal.savesCount} saves`);
  if (deal.whyForYou) metaParts.push(deal.whyForYou);

  return (
    <article
      className={`glass glass-edge glass-hover group flex cursor-pointer flex-col overflow-hidden rounded-2xl ${
        deal.isExpired ? "opacity-60" : ""
      } hover:-translate-y-0.5`}
      onClick={() => onOpen(deal.id)}
      onKeyDown={(e) => {
        // Only open when the card itself is focused — Enter on the nested
        // save button must not also open the deal.
        if (e.key === "Enter" && e.target === e.currentTarget) onOpen(deal.id);
      }}
      tabIndex={0}
      role="link"
      aria-label={deal.title}
    >
      <div className="relative aspect-[4/3] overflow-hidden bg-gradient-to-br from-[#f0f4ff] to-[#f6f7fb]">
        {currentSrc && !imgError ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={currentSrc}
            alt=""
            width={deal.imageWidth ?? 800}
            height={deal.imageHeight ?? 600}
            loading="lazy"
            decoding="async"
            referrerPolicy="no-referrer"
            onError={() => {
              if (!fallbackTried) {
                setCurrentSrc(fallbackImageForCategory(deal.category));
                setFallbackTried(true);
              } else {
                setImgError(true);
              }
            }}
            className="h-full w-full object-cover transition-transform duration-500 ease-out group-hover:scale-[1.04]"
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center">
            <span className="font-display text-5xl font-bold text-ink-tertiary">
              {deal.merchantName.charAt(0)}
            </span>
          </div>
        )}

        {deal.discountPct != null && deal.discountPct >= 15 && (
          <span
            className={`absolute left-2.5 top-2.5 z-[3] rounded-full border px-2.5 py-1 text-xs font-extrabold tracking-wide backdrop-blur-md ${
              deal.discountPct >= 40
                ? "border-discount bg-discount text-white shadow-[0_2px_12px_rgba(228,29,68,0.35)]"
                : "border-white/60 bg-white/85 text-discount shadow-floating"
            }`}
          >
            -{deal.discountPct}%
          </span>
        )}

        <button
          type="button"
          aria-label={deal.isSaved ? "Unsave deal" : "Save deal"}
          aria-pressed={deal.isSaved}
          onClick={(e) => {
            e.stopPropagation();
            onSave(deal.id);
          }}
          className={`absolute right-2.5 top-2.5 z-[3] flex h-9 w-9 items-center justify-center rounded-full border shadow-floating backdrop-blur-md transition-transform hover:scale-105 ${
            deal.isSaved
              ? "border-fb bg-fb text-white shadow-[0_4px_16px_rgba(8,102,255,0.32)]"
              : "border-white/70 bg-white/85 text-ink-secondary hover:bg-white"
          }`}
        >
          <Heart size={16} fill={deal.isSaved ? "currentColor" : "none"} />
        </button>
      </div>

      <div className="relative z-[1] flex flex-1 flex-col gap-1.5 p-3.5">
        <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-ink-secondary">
          <span className="flex h-5 w-5 items-center justify-center rounded-full border border-fb/10 bg-fb-light text-[10px] font-extrabold text-fb">
            {deal.merchantName.charAt(0)}
          </span>
          <span className="truncate">
            {deal.merchantName} · {categoryDisplayLabel(deal.category, taxonomy)}
          </span>
        </div>

        <h3 className="min-h-10 text-[15px] font-semibold leading-snug text-ink [display:-webkit-box] [-webkit-box-orient:vertical] [-webkit-line-clamp:2] overflow-hidden">
          {deal.title}
        </h3>

        <div className="mt-0.5 flex items-baseline gap-2">
          <span className="font-price text-xl font-extrabold tracking-tight text-ink">
            {displayPrice(deal.price)}
          </span>
          {deal.originalPrice && (
            <span className="text-[13px] text-ink-tertiary line-through">
              {displayPrice(deal.originalPrice)}
            </span>
          )}
          {deal.discountPct != null && (
            <span className="ml-auto rounded-full border border-discount/10 bg-discount-bg px-2 py-0.5 text-[11px] font-bold text-discount backdrop-blur-sm">
              -{deal.discountPct}%
            </span>
          )}
        </div>

        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-ink-secondary">
          {deal.showExpiry && deal.expiryLabel && !deal.isExpired && (
            <>
              <span className="rounded-full border border-urgent/10 bg-urgent-bg px-2 py-0.5 text-[11px] font-bold text-urgent">
                {deal.expiryLabel}
              </span>
              {metaParts.length > 0 && <span aria-hidden="true">•</span>}
            </>
          )}
          {deal.isExpired && (
            <>
              <span className="rounded-full bg-ink-tertiary/10 px-2 py-0.5 text-[11px] font-bold text-ink-tertiary">
                Expired
              </span>
              {metaParts.length > 0 && <span aria-hidden="true">•</span>}
            </>
          )}
          {metaParts.map((part, i) => (
            <Fragment key={i}>
              {i > 0 && <span aria-hidden="true">•</span>}
              <span className={i === metaParts.length - 1 ? "truncate" : undefined}>
                {part}
              </span>
            </Fragment>
          ))}
        </div>
      </div>
    </article>
  );
}
