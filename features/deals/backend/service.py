"""Deals service — Submit & Extract flow (Week 2).

Implements the idempotent submit → poll → correction → publish state machine
behind `features/deals/backend/api/v1/deals.py`. Stub extraction when
`EXTRACTION_STUB=1`, real Kimi K3 path deferred behind `POST /internal/deals/extract`.

Dedupe §3.6: L1 canonical_url unique, L2 fingerprint sha256 hex index,
L3 (merchant_id, product_key).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import parse_qs, urlparse, urlunparse

from sqlalchemy.orm import Session

from backend.app.core.errors import APIError, ErrorCode

# Canonicalize: strip tracking params, normalize scheme/host/trailing slash.
_TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "ref",
        "tag",
        "affiliate",
    }
)


def canonicalize_url(raw: str) -> str:
    """Normalize URL for dedupe L1. Lowercases host, strips fragment, filters tracking query params."""
    parsed = urlparse(raw.strip())
    scheme = (parsed.scheme or "https").lower()
    host = (parsed.hostname or "").lower()
    if not host:
        raise APIError(ErrorCode.VALIDATION_FAILED, "Malformed URL")
    # Rebuild netloc with port if non-standard
    port = f":{parsed.port}" if parsed.port and parsed.port not in (80, 443) else ""
    netloc = f"{host}{port}"
    # Strip tracking params
    qs = parse_qs(parsed.query, keep_blank_values=True)
    filtered = {k: v for k, v in qs.items() if k.lower() not in _TRACKING_PARAMS}
    # urlencode sorted
    query = (
        "&".join(f"{k}={v[0]}" for k, v in sorted(filtered.items())) if filtered else ""
    )
    path = parsed.path.rstrip("/") or "/"
    # Reconstruct without fragment, without userinfo
    return urlunparse((scheme, netloc, path, "", query, ""))


def fingerprint_for(
    canonical_url: str, title: str, price_current: str, merchant_id: str
) -> str:
    """Dedupe L2 fingerprint — sha256 hex of stable fields."""
    seed = "|".join(
        [
            canonical_url.lower(),
            title.strip().lower(),
            price_current,
            merchant_id.lower(),
        ]
    )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def product_key_for(brand: str | None, model: str | None, title: str) -> str:
    """Dedupe L3 product_key — brand|model|normalized_title hash fragment."""
    parts = [
        (brand or "").lower().strip(),
        (model or "").lower().strip(),
        title.lower().strip(),
    ]
    seed = "|".join(parts)
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


# --- Validation ----------------------------------------------------------- #


# Import taxonomy allowlists lazily to avoid circular imports at import time.
def _get_taxonomy():
    from features.deals.backend.taxonomy import (
        ATTRIBUTE_SLUGS,
        BRAND_SLUGS,
        CATEGORY_SLUGS,
        LEAF_CATEGORY_SLUGS,
        MERCHANT_IDS,
        MERCHANTS,
    )

    return {
        "LEAF_CATEGORY_SLUGS": LEAF_CATEGORY_SLUGS,
        "ATTRIBUTE_SLUGS": ATTRIBUTE_SLUGS,
        "BRAND_SLUGS": BRAND_SLUGS,
        "MERCHANT_IDS": MERCHANT_IDS,
        "MERCHANTS": MERCHANTS,
    }


def validate_taxonomy_slugs(
    *,
    category: str | None = None,
    attributes: list[str] | None = None,
    brand: str | None = None,
    merchant_id: str | None = None,
) -> None:
    tax = _get_taxonomy()
    if category is not None and category.lower() not in tax["LEAF_CATEGORY_SLUGS"]:
        raise APIError(ErrorCode.VALIDATION_FAILED, f"Unknown category: {category}")
    if attributes is not None:
        for a in attributes:
            if a.lower() not in tax["ATTRIBUTE_SLUGS"]:
                raise APIError(ErrorCode.VALIDATION_FAILED, f"Unknown attribute: {a}")
    if (
        brand is not None
        and brand not in (None, "")
        and brand.lower() not in tax["BRAND_SLUGS"]
    ):
        raise APIError(ErrorCode.VALIDATION_FAILED, f"Unknown brand: {brand}")
    if merchant_id is not None and merchant_id.lower() not in tax["MERCHANT_IDS"]:
        raise APIError(ErrorCode.VALIDATION_FAILED, f"Unknown merchant: {merchant_id}")


# --- Stub extraction ------------------------------------------------------ #


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def run_extraction_stub(db: Session, deal_id: uuid.UUID) -> dict:
    """Populate a pending deal with fixture-like extraction data.
    Returns field_confidence and evidence dicts (caller writes to deals row)."""
    # Deterministic per-deal confidence so retries are testable
    seed = str(deal_id)
    h = hashlib.sha256(seed.encode()).hexdigest()
    # Map first byte to confidence 0.6..0.99
    base = 0.6 + (int(h[:2], 16) / 255.0) * 0.39
    return {
        "field_confidence": {
            "merchant.id": round(min(0.99, base + 0.05), 2),
            "title": round(min(0.94, base), 2),
            "category": round(min(0.91, base - 0.02), 2),
            "price.current": round(min(0.97, base + 0.08), 2),
            "price.currency": 0.99,
            "attributes": round(min(0.83, base - 0.05), 2),
            "expires_at": round(0.62, 2),
        },
        "evidence": {
            "price.current": {
                "source": "page",
                "snippet": "$1,296.99",
                "char_start": 18422,
                "char_end": 18431,
            },
            "title": {
                "source": "page",
                "snippet": 'LG C4 65" OLED',
                "char_start": 18000,
                "char_end": 18014,
            },
        },
        "overall_confidence": round(0.62, 2),
    }
