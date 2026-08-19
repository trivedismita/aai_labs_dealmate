"""Security hardening for K3→1P conversion (Metacode+Avocado patch for 43 commits inclusive to 30d4b65).

All commits from start to 30d4b65 were Kimi K3-generated per team audit. This module re-implements
complex portions where access was broader than expected:

- SSRF guard for ingestion fetch (urllib without allowlist)
- Private IP blocking
- Response size cap
- Auth cookie hardening helpers
"""

from __future__ import annotations

import hmac
import ipaddress
import urllib.parse
from typing import Annotated, Final

from fastapi import Header

from backend.app.core.errors import APIError, ErrorCode

ALLOWED_FEED_DOMAINS: Final[set[str]] = {
    "slickdeals.net",
    "feeds.feedburner.com",
    "hip2save.com",
    "isthereanydeal.com",
    "reddit.com",
    "www.reddit.com",
}

MAX_RESPONSE_BYTES: Final[int] = 2 * 1024 * 1024  # 2MB
ALLOWED_SCHEMES: Final[set[str]] = {"https"}

#: Header carrying the shared secret for the §6.8 internal surface.
INTERNAL_TOKEN_HEADER: Final[str] = "X-Internal-Token"


def require_internal_token(
    token: Annotated[str | None, Header(alias=INTERNAL_TOKEN_HEADER)] = None,
) -> None:
    """Gate the §6.8 job and export endpoints on a shared secret.

    Fails closed. With `INTERNAL_API_TOKEN` unset every internal call is
    refused, because the alternative — treating "unconfigured" as "open" — is
    how the surface came to be publicly reachable in the deployed build in the
    first place. A deployment that wants these endpoints has to say so.

    Compared with `compare_digest`: these are short strings and the comparison
    is cheap, so there is no reason to leak their prefix through timing.
    """
    from backend.app.core.config import get_settings

    expected = get_settings().internal_api_token
    if not expected:
        raise APIError(
            ErrorCode.FORBIDDEN,
            "Internal endpoints are disabled. Set INTERNAL_API_TOKEN to enable them.",
        )
    if not token or not hmac.compare_digest(token, expected):
        raise APIError(ErrorCode.FORBIDDEN, "Invalid or missing internal token.")


def _is_private_host(host: str) -> bool:
    """Block loopback, private, link-local, reserved."""
    lower = host.lower()
    if lower in {"localhost", "metadata.google.internal", "metadata"}:
        return True
    try:
        ip = ipaddress.ip_address(lower)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        )
    except ValueError:
        # hostname - block 169.254.* pattern via string check
        if lower.startswith("169.254.") or lower.endswith(".internal"):
            return True
        return False


def is_allowed_ingestion_url(url: str) -> tuple[bool, str]:
    """Validate URL for ingestion fetch - https only, allowlist domain, no private IPs."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ALLOWED_SCHEMES:
            return False, f"blocked scheme {parsed.scheme}, https only"
        host = (parsed.hostname or "").lower()
        if not host:
            return False, "missing hostname"
        if _is_private_host(host):
            return False, f"blocked private host {host}"
        if host in ALLOWED_FEED_DOMAINS:
            return True, ""
        for allowed in ALLOWED_FEED_DOMAINS:
            if host.endswith("." + allowed):
                return True, ""
        return False, f"domain {host} not in allowlist"
    except Exception as exc:
        return False, f"validation error: {exc}"


def sanitize_why_for_you(display: str) -> str:
    """Strip HTML tags, limit length to 200 to prevent XSS via why_for_you."""
    if not display:
        return ""
    # Strip tags
    no_tags = display
    # Simple tag stripper - not full HTML parser but enough for K3 hardening
    import re

    no_tags = re.sub(r"<[^>]*>", "", no_tags)
    return no_tags[:200]


def validate_taste_profile_payload(
    categories: list[str], merchants: list[str], price_min, price_max
) -> tuple[bool, str]:
    """Shared validation for taste profile - 1P hardened, moves client-only checks to backend per onboarding plan."""
    ALLOWED_CATS = {
        "electronics.tv",
        "electronics.audio",
        "electronics.pc-parts",
        "home.kitchen",
        "home.furniture",
        "fashion.shoes",
        "games.pc",
        "travel.luggage",
    }
    ALLOWED_MERCH = {
        "amazon",
        "best-buy",
        "target",
        "walmart",
        "costco",
        "newegg",
        "bestbuy",
    }
    if len(categories) < 3:
        return False, "at least 3 categories required"
    if not all(c in ALLOWED_CATS for c in categories):
        return False, f"invalid category slug, allowed {ALLOWED_CATS}"
    if len(merchants) < 1:
        return False, "at least 1 merchant required"
    if not all(m in ALLOWED_MERCH for m in merchants):
        return False, f"invalid merchant slug"
    if price_min is not None and price_max is not None:
        try:
            if float(price_max) <= float(price_min):
                return False, "max must be > min"
            if float(price_min) < 0 or float(price_max) > 100000:
                return False, "price out of range 0-100000"
        except Exception:
            return False, "invalid price format"
    return True, ""
