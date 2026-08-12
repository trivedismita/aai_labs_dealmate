"""Deals service — Submit & Extract (PR #14).

Minimal implementation for brief PR: canonicalize + fingerprint + stub extraction.
Real DB wiring deferred; in-memory fallback when DB not ready.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse, urlunparse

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
    p = urlparse(raw.strip())
    scheme = (p.scheme or "https").lower()
    host = (p.hostname or "").lower()
    if not host:
        raise ValueError("Malformed URL")
    port = f":{p.port}" if p.port and p.port not in (80, 443) else ""
    netloc = f"{host}{port}"
    qs = parse_qs(p.query, keep_blank_values=True)
    filtered = {k: v for k, v in qs.items() if k.lower() not in _TRACKING_PARAMS}
    query = (
        "&".join(f"{k}={v[0]}" for k, v in sorted(filtered.items())) if filtered else ""
    )
    path = p.path.rstrip("/") or "/"
    return urlunparse((scheme, netloc, path, "", query, ""))


def fingerprint_for(canonical_url: str, title: str, price: str, merchant: str) -> str:
    seed = "|".join(
        [canonical_url.lower(), title.strip().lower(), price, merchant.lower()]
    )
    return hashlib.sha256(seed.encode()).hexdigest()


def run_extraction_stub(deal_id: str) -> dict:
    h = hashlib.sha256(deal_id.encode()).hexdigest()
    base = 0.6 + (int(h[:2], 16) / 255) * 0.39
    return {
        "field_confidence": {
            "merchant.id": round(min(0.99, base + 0.05), 2),
            "title": round(min(0.94, base), 2),
            "price.current": round(min(0.97, base + 0.08), 2),
            "price.currency": 0.99,
            "expiry": 0.62,
        },
        "evidence": {"price.current": {"source": "page", "snippet": "$1,197.99"}},
        "overall": 0.62,
    }
