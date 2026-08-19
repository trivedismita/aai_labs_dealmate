"use client";

import { Fragment, useEffect, useState } from "react";
import { Heart } from "lucide-react";
import type { DealUI } from "../_lib/types";
import { displayPrice } from "../_lib/mappers";

interface DealCardProps {
  deal: DealUI;
  onSave: (id: string) => void;
  onOpen: (id: string) => void;
}

export function DealCard({ deal, onSave, onOpen }: DealCardProps) {
  const [imgError, setImgError] = useState(false);

  // A transient network failure should not permanently hide the image.
  // If the deal identity or its image URL changes, retry loading.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reset error when image source changes so a retried URL is attempted
    setImgError(false);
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
        {deal.imageUrl && !imgError ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={deal.imageUrl}
            alt=""
            width={deal.imageWidth ?? 800}
            height={deal.imageHeight ?? 600}
            loading="lazy"
            decoding="async"
            referrerPolicy="no-referrer"
            onError={() => setImgError(true)}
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
            {deal.merchantName} · {deal.category.split(".").pop()}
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
