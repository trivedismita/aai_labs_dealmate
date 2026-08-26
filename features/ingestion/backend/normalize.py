"""RSS raw-item envelope → CanonicalDeal v1.

Sainath owns schemas.py — this module produces that shape from the 12-field
raw envelope the poll emits. Heuristics are intentionally simple for MVP;
confidence flags any low-quality field so the correction UI (DealReview) can
surface it.

Money is always a decimal STRING on the wire (§6.0). No floats.
"""

from __future__ import annotations

import hashlib
import html
import re
import urllib.parse
import uuid
from datetime import timezone
from typing import Any

import email.utils


def _unescape_html_recursive(s: str, max_iter: int = 3) -> str:
    """Decode HTML entities recursively to handle double-encoded feeds.

    Some RSS feeds emit &amp;quot; which needs two passes: &amp;quot; -> &quot; -> ".
    Loop up to max_iter times until stable.
    """
    if not s:
        return s
    prev = None
    cur = s
    for _ in range(max_iter):
        if cur == prev:
            break
        prev = cur
        cur = html.unescape(cur)
    return cur


# --------------------------------------------------------------------------- #
# Minimal local copies of enums/wire types to avoid import cycle during proto.
# At runtime the real app imports from backend.app.db.enums / core.wire.
# --------------------------------------------------------------------------- #

MERCHANT_MAP = {
    "amazon": {
        "id": "amazon",
        "name": "Amazon",
        "domain": "amazon.com",
        "trust_tier": "verified",
    },
    "walmart": {
        "id": "walmart",
        "name": "Walmart",
        "domain": "walmart.com",
        "trust_tier": "verified",
    },
    "bestbuy": {
        "id": "bestbuy",
        "name": "Best Buy",
        "domain": "bestbuy.com",
        "trust_tier": "verified",
    },
    "target": {
        "id": "target",
        "name": "Target",
        "domain": "target.com",
        "trust_tier": "verified",
    },
    "costco": {
        "id": "costco",
        "name": "Costco",
        "domain": "costco.com",
        "trust_tier": "known",
    },
    "nike": {
        "id": "nike",
        "name": "Nike",
        "domain": "nike.com",
        "trust_tier": "verified",
    },
    "steam": {
        "id": "steam",
        "name": "Steam",
        "domain": "store.steampowered.com",
        "trust_tier": "verified",
    },
    "woot": {"id": "woot", "name": "Woot", "domain": "woot.com", "trust_tier": "known"},
}

# Per-item category hint → taxonomy slug. Shares its vocabulary with the
# feed-level `category_hints` in sources/*.yaml so both speak one language.
#
# Three of the previous entries named slugs the taxonomy never seeded —
# `electronics.gaming`, `electronics.pc-parts` and `fashion` — so a hint that
# did match sent the deal into ingestion's unmapped-category branch and got it
# dropped. `electronics.tv` is kept only as an identity mapping for feeds that
# emit a real leaf slug verbatim.
CATEGORY_MAP = {
    "electronics": "electronics",
    "electronics.tv": "electronics.tv",
    "gaming": "gaming",
    "games": "gaming.games",
    "pc-parts": "gaming.pc",
    "home": "home",
    "grocery": "grocery",
    "fashion": "apparel",
    "apparel": "apparel",
    "toys": "toys.general",
    "books": "books.general",
    "beauty": "beauty",
    "health": "health",
    "pets": "pets",
    "auto": "auto",
    "travel": "travel",
    "tools": "tools",
    "outdoors": "outdoors",
    "baby": "baby",
}

PRICE_RE = re.compile(r"\$([\d,]+\.?\d*)")
STORE_SLUG_RE = re.compile(r'data-store-slug="([^"]+)"')
ASIN_RE = re.compile(r'data-aps-asin="([A-Z0-9]{10})"')
COUPON_RE = re.compile(r"coupon|promo code|code\s+([A-Z0-9]{4,})", re.I)


def _parse_rfc822(s: str):
    """Parse RSS pubDate (RFC822) or ISO to aware datetime. 1P hardened: don't fallback to now() on failure."""
    import datetime

    if not s:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt is not None:
            return dt
    except Exception:
        pass
    try:
        import datetime as dt_mod

        iso = s.replace("Z", "+00:00")
        return dt_mod.datetime.fromisoformat(iso)
    except Exception:
        pass
    # 1P: return None on failure so caller can set low confidence, not mask error with now()
    return None


def _parse_price_amount(s: str) -> str | None:
    """Return decimal string like 156.47 from $156.50 etc. 1P hardened: cap input length."""
    if not s:
        return None
    # Cap to prevent catastrophic backtracking on huge strings
    if len(s) > 2000:
        s = s[:2000]
    m = PRICE_RE.search(s)
    if not m:
        return None
    raw = m.group(1).replace(",", "")
    try:
        val = float(raw)
        # wire: at most 2 decimals, as string
        return (
            f"{val:.2f}".rstrip("0").rstrip(".")
            if "." in f"{val:.2f}"
            else f"{val:.0f}"
        )
    except ValueError:
        return None


def _extract_all_prices(*blobs: str) -> list[str]:
    out: list[str] = []
    for blob in blobs:
        if not blob:
            continue
        for mm in PRICE_RE.finditer(blob):
            raw = mm.group(1).replace(",", "")
            try:
                f = float(raw)
                if f < 1_000_00:  # sanity — ignore $ thumb scores like +14
                    out.append(raw)
            except ValueError:
                continue
    return out


def _merchant_from_envelope(env: dict[str, Any]) -> dict[str, Any]:
    # The link is where the deal actually sends the user, which makes its host
    # the strongest evidence of who is selling — stronger than a slug scraped
    # out of aggregator prose. Checked first for that reason.
    #
    # It was not checked at all before, and the consequence reached much further
    # than merchant labelling: every RSS item fell through to the "unverified"
    # last resort below, `merchant_conf` became 0.6, and 0.6 is the minimum over
    # the critical fields, so `overall_conf` could never reach the 0.7 that
    # `status = published` requires. Every ingested deal was pinned at
    # needs_review, and `load_feed` only selects published rows — so live
    # polling filled the table with deals no feed could ever show.
    host = (urllib.parse.urlparse(env.get("url") or "").hostname or "").lower()
    host = host.removeprefix("www.")
    if host:
        for merch in MERCHANT_MAP.values():
            if host == merch["domain"] or host.endswith("." + merch["domain"]):
                return merch

    # 1P: cap html at 2000 chars to prevent ReDoS on STORE_SLUG_RE
    html = (env.get("content_html") or "")[:2000] + (env.get("summary_html") or "")[
        :2000
    ]
    m = STORE_SLUG_RE.search(html)
    slug = m.group(1).lower() if m else None
    if slug and slug in MERCHANT_MAP:
        return MERCHANT_MAP[slug]

    # fallback: title pattern "@ Merchant" or "[merchant.com]"
    title = (env.get("title") or "").lower()
    for key, merch in MERCHANT_MAP.items():
        if key in title or merch["domain"] in title:
            return merch

    # last resort: use feed as source
    src = env.get("source", "")
    return {"id": src, "name": src, "domain": "unknown", "trust_tier": "unverified"}


def _category_from_envelope(
    env: dict[str, Any], hints: list[str], category_prior: str | None = None
) -> str:
    """
    Enhanced category inference using LLM-aware classifier.

    Falls back to original simple heuristics if new classifier unavailable,
    ensuring ingestion still populates correct category based on product name.

    `category_prior` is the feed's own declared category (see
    `sources_config.category_prior_for`). It is used only when the title itself
    yields nothing confident — which is the common case on a games-only feed,
    where titles are proper nouns like "SCP The Beginning" with no product word
    for the keyword matcher to catch.
    """
    try:
        from features.deals.backend.category_classifier import (
            LOW_CONFIDENCE,
            UNCATEGORIZED_SLUG,
            classify_category,
        )

        title = env.get("title") or ""
        summary = env.get("summary_html") or env.get("content_html") or ""
        res = classify_category(title, summary, None, None, None, use_llm=False)
        if res.confidence >= LOW_CONFIDENCE:
            return res.slug

        # Low confidence: prefer what the feed told us over what the title
        # failed to tell us. Per-item hints are checked first on the chance a
        # feed ever emits a real one, then the feed-level prior.
        for h in hints:
            if h in CATEGORY_MAP:
                return CATEGORY_MAP[h]
        if category_prior:
            return category_prior
        return res.slug or UNCATEGORIZED_SLUG
    except Exception:
        # Fallback to original heuristic
        pass

    title = (env.get("title") or "").lower()
    if (
        "nintendo" in title
        or "ps5" in title
        or "xbox" in title
        or "steam" in title.lower()
    ):
        return "gaming.console"
    if "tv" in title or "oled" in title:
        return "electronics.tv"
    if (
        "laptop" in title
        or "macbook" in title
        or "pc" in title
        or "ryzen" in title
        or "gpu" in title
    ):
        return "gaming.pc"
    # use hint, then the feed's own prior
    for h in hints:
        if h in CATEGORY_MAP:
            return CATEGORY_MAP[h]
    return category_prior or "uncategorized"


def _normalize_image_url(raw: str | None) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    url = raw.strip().replace("&amp;", "&")
    if not url:
        return None
    low = url.lower()
    if (
        low.startswith("data:")
        or low.startswith("javascript:")
        or low.startswith("blob:")
    ):
        return None
    if url.startswith("//"):
        url = "https:" + url
    if low.startswith("http://"):
        url = "https://" + url[7:]
    if not url.lower().startswith("https://"):
        return None
    if len(url) > 2000:
        return None
    return url


def _strip_utm(url: str) -> str:
    """Drop utm_* params, keep rest. 1P hardened: handle encoded, max length 2000."""
    if not url:
        return url
    if len(url) > 2000:
        url = url[:2000]
    # drop utm_*, keep rest, handle &amp; and encoded
    base, sep, query = url.partition("?")
    if not query:
        return url
    # Decode html entity &amp; -> &
    query = query.replace("&amp;", "&")
    kept = []
    for p in query.split("&"):
        if not p:
            continue
        # Check key before =
        key = p.split("=")[0].lower()
        if key.startswith("utm_"):
            continue
        kept.append(p)
    return base + ("?" + "&".join(kept) if kept else "")


def normalize_envelope(
    env: dict[str, Any],
    *,
    category_hints: list[str] | None = None,
    category_prior: str | None = None,
) -> dict[str, Any]:
    """Map raw 12-field envelope → CanonicalDeal dict (JSON-serializable)."""
    category_hints = category_hints or []
    import datetime

    fetched_at_str = env.get("fetched_at")
    fetched_at_parsed = _parse_rfc822(fetched_at_str) if fetched_at_str else None
    fetched_at = (
        fetched_at_parsed
        if fetched_at_parsed is not None
        else datetime.datetime.now(tz=timezone.utc)
    )

    published_at_str = env.get("published_at")
    published_at_parsed = _parse_rfc822(published_at_str) if published_at_str else None
    published_at = (
        published_at_parsed if published_at_parsed is not None else fetched_at
    )

    # IDs
    external_id = env.get("external_id") or env.get("url") or ""
    deal_id = str(uuid.uuid5(uuid.NAMESPACE_URL, external_id))
    canonical_url = _strip_utm(env.get("url") or external_id)
    fingerprint = hashlib.sha256(canonical_url.encode()).hexdigest()

    # merchant + confidence
    merchant = _merchant_from_envelope(env)
    merchant_conf = 0.95 if merchant["trust_tier"] == "verified" else 0.6

    # prices — unescape HTML entities first (e.g. &quot; -> " and &amp;quot; -> ")
    title = _unescape_html_recursive(env.get("title") or "")
    summary = _unescape_html_recursive(env.get("summary_html") or "")
    content = _unescape_html_recursive(env.get("content_html") or "")

    # Heuristic: first $ in title = current price. If 2 prices in summary, cheaper = current, higher = list.
    price_blobs = [title, summary, content]
    all_prices_raw = _extract_all_prices(*price_blobs)
    # parse to float for reasoning, but output as decimal string
    parsed_floats: list[float] = []
    for raw in all_prices_raw:
        try:
            parsed_floats.append(float(raw))
        except ValueError:
            continue

    current_price_str: str | None = None
    list_price_str: str | None = None
    price_conf = 0.5

    if parsed_floats:
        # filter out tiny numbers that are not prices (thumb score already filtered but keep)
        sane = [p for p in parsed_floats if p >= 2.0 and p <= 20000]
        if sane:
            current_price_str = f"{min(sane):.2f}".rstrip("0").rstrip(".")
            if len(sane) >= 2:
                # list is max that is > current
                bigger = [p for p in sane if p > float(current_price_str) + 0.5]
                if bigger:
                    list_price_str = f"{max(bigger):.2f}".rstrip("0").rstrip(".")
            price_conf = 0.9 if len(sane) >= 2 else 0.75

    if not current_price_str:
        current_price_str = "0"  # placeholder so schema validates, low confidence
        price_conf = 0.2

    # discount
    discount_pct = None
    if list_price_str:
        try:
            discount_pct = round(
                (1 - float(current_price_str) / float(list_price_str)) * 100
            )
            if discount_pct < 0:
                discount_pct = None
        except Exception:
            discount_pct = None

    # shipping
    lower_all = (title + " " + summary + " " + content).lower()
    shipping = (
        "free" if "free shipping" in lower_all or "free s&h" in lower_all else "unknown"
    )

    # coupon
    coupon_code = None
    m = re.search(r"coupon[^a-z0-9]{0,10}([A-Z0-9]{4,12})", lower_all, re.I)
    if m:
        coupon_code = m.group(1)

    # category
    category = _category_from_envelope(env, category_hints, category_prior)
    # The old guard compared against bare "electronics", which the classifier
    # never returns — it emits dotted leaves — so a no-signal result was stamped
    # 0.8. Low confidence now means exactly what it says: we did not identify
    # this, or we are going on the feed's prior rather than the product.
    if category == "uncategorized":
        category_conf = 0.0
    elif category_prior and category == category_prior:
        category_conf = 0.5
    else:
        category_conf = 0.8

    # attributes – enhanced extraction to populate correct attributes
    try:
        from features.deals.backend.category_classifier import (
            enhanced_attribute_extraction,
        )

        attrs = enhanced_attribute_extraction(title, f"{summary} {content}", None)
    except Exception:
        attrs = []
        for kw in [
            "oled",
            "4k",
            "65",
            "55",
            "refurbished",
            "open-box",
            "gaming",
            "wireless",
        ]:
            if kw in lower_all:
                attrs.append(kw)

    # evidence snippets
    evidence = {}
    field_conf = {}
    if title:
        evidence["title"] = {
            "source": "title",
            "snippet": title[:200],
            "char_start": 0,
            "char_end": min(len(title), 200),
        }
        field_conf["title"] = 0.95
    if summary:
        evidence["description"] = {
            "source": "description",
            "snippet": summary[:200],
            "char_start": 0,
            "char_end": 200,
        }
    if current_price_str:
        field_conf["price.current"] = price_conf
    field_conf["merchant"] = merchant_conf
    field_conf["category"] = category_conf

    # §3.7: overall = min across REQUIRED critical fields only (merchant, price, currency)
    # so category 0.5 does not keep deals in needs_review forever
    critical_conf = [
        v
        for k, v in field_conf.items()
        if k in ("merchant", "price.current", "price.currency", "title")
    ]
    # price.currency is implicit USD in MVP → 1.0
    critical_conf.append(1.0)  # currency
    overall_conf = min(critical_conf) if critical_conf else 0.5
    status = "published" if overall_conf >= 0.7 else "needs_review"

    # expiry — often not in RSS
    expires_at = None
    expiry_conf = 0.0
    show_expiry = False

    extraction = {
        "run_id": str(uuid.uuid4()),
        "model": "rss-heuristic",
        "model_version": "v0.1-heuristic",
        "extracted_at": fetched_at.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "field_confidence": field_conf,
        "evidence": evidence,
        "overall_confidence": overall_conf,
    }

    canonical = {
        "schema_version": 1,
        "deal_id": deal_id,
        "fingerprint": fingerprint,
        "canonical_url": canonical_url,
        "affiliate_url": None,
        "status": status,
        "source": {
            "type": "rss",
            "feed_id": env.get("source"),
            "guid": env.get("external_id"),
            "discovered_at": published_at.astimezone(timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
            "fetched_at": fetched_at.astimezone(timezone.utc)
            .isoformat()
            .replace("+00:00", "Z"),
        },
        "merchant": merchant,
        "title": title[:300],
        "description": (summary or "")[:2000] or None,
        "brand": None,
        "model": None,
        "image_url": _normalize_image_url(env.get("image_url")),
        "image_source_url": _normalize_image_url(env.get("image_url")),
        "image_width": 300,
        "image_height": 300,
        "category": category,
        "attributes": attrs[:10],
        "price": {
            "current": current_price_str,
            "currency": "USD",
            "list": list_price_str,
            "discount_pct": discount_pct,
            "shipping": shipping,
            "coupon_code": coupon_code,
            "historic_low": None,
        },
        "availability": "in_stock",
        "expires_at": expires_at,
        "expiry_confidence": expiry_conf,
        "show_expiry": show_expiry,
        "extraction": extraction,
        "review": {
            "corrected_fields": [],
            "reviewed_by": None,
            "reviewed_at": None,
            "confirmed_critical": False,
        },
        "stats": {"saves": 0, "votes": 0, "hides": 0, "opens": 0},
        "created_at": fetched_at.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "updated_at": fetched_at.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "published_at": published_at.astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
        if status == "published"
        else None,
        "duplicate_of_deal_id": None,
        "failure_reason": None,
    }
    return canonical
