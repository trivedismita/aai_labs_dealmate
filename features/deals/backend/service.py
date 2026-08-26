"""Deal URL normalization and merchant-page extraction."""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import re
import socket
import time
import urllib.request
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
from typing import Any, Iterable
from urllib.parse import parse_qs, unquote, urljoin, urlparse, urlunparse

from features.deals.backend.taxonomy import ATTRIBUTES, UNCATEGORIZED_SLUG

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

_MAX_PAGE_BYTES = 2097152
_FETCH_TIMEOUT_SECONDS = 7
_USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36 Dealmate/1.0"

_CATEGORY_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    # Highest priority: health & supplements – previously missing, caused multivitamin → electronics
    (
        (
            "multivitamin",
            "vitamin",
            "supplement",
            "probiotic",
            "collagen",
            "omega",
            "fish oil",
            "magnesium",
            "zinc",
            "vitamin d",
            "vitamin c",
            "gummy vitamin",
            "multivitamin gummies",
        ),
        "health.supplement",
    ),
    (
        (
            "protein powder",
            "protein bar",
            "protein shake",
            "creatine",
            "pre workout",
            "whey protein",
        ),
        "health.supplement",
    ),
    # Grocery & pantry – tea, coffee etc should not become electronics
    (
        ("green tea", "black tea", "herbal tea", "tea bags", "matcha", "chai tea"),
        "grocery.pantry",
    ),
    (("coffee", "espresso", "cold brew", "k-cup", "coffee beans"), "grocery.pantry"),
    (
        ("snack", "chocolate", "cookies", "chips", "granola", "energy bar"),
        "grocery.pantry",
    ),
    (
        ("olive oil", "cooking oil", "honey", "peanut butter", "almond butter"),
        "grocery.pantry",
    ),
    # Pet & baby – more specific than generic, always use canonical slugs (lowercase dot)
    (
        (
            "pet supply",
            "dog food",
            "cat food",
            "aquarium",
            "dog treats",
            "cat treats",
            "pet food",
        ),
        "pets.pet-food",
    ),
    (
        ("diaper", "baby formula", "baby food", "stroller", "car seat", "baby carrier"),
        "baby.gear",
    ),
    # Electronics – specific, canonical slugs (includes networking like QGOO AC1300 adapter)
    (("television", " oled ", " qled ", " smart tv", " tv "), "electronics.tv"),
    (
        (
            "laptop",
            "notebook",
            "macbook",
            "chromebook",
            "wifi adapter",
            "wi-fi adapter",
            "network adapter",
            "wireless adapter",
            "usb wifi",
            "ac1300",
            "ac1200",
            "router",
            "modem",
            "wifi extender",
        ),
        "electronics.laptop",
    ),
    (
        ("headphone", "earbud", "airpod", "airpods", "speaker", "soundbar", "earbuds"),
        "electronics.audio",
    ),
    (
        ("smartphone", "iphone", "android phone", "galaxy s", "pixel phone"),
        "electronics.phone",
    ),
    (("ipad", "galaxy tab", "android tablet", "tablet computer"), "custom.tablet"),
    (
        ("smartwatch", "fitness tracker", "apple watch", "galaxy watch"),
        "electronics.wearable",
    ),
    (
        ("console", "playstation", "xbox", "nintendo switch", "ps5", "ps4"),
        "gaming.console",
    ),
    (("video game", " pc game", "game download"), "gaming.games"),
    (("keyboard", "gaming mouse", "graphics card", " gpu ", "gaming pc"), "gaming.pc"),
    (("shoe", "sneaker", "boot", "sandal", "running shoe"), "apparel.shoes"),
    (("skincare", "moisturizer", "serum", "sunscreen", "retinol"), "beauty.skincare"),
    (
        (
            "toothpaste",
            "toothbrush",
            "mouthwash",
            "shampoo",
            "conditioner",
            "deodorant",
            "lotion",
            "soap bar",
        ),
        "beauty.skincare",
    ),
    (("power tool", "drill", "saw kit", "power tools", "sander"), "tools.power"),
    (("tent", "sleeping bag", "camping", "hiking"), "outdoors.camping"),
    (
        ("treadmill", "exercise bike", "dumbbell", "yoga mat", "resistance band"),
        "outdoors.fitness",
    ),
    (("luggage", "suitcase", "carry-on", "backpack", "duffel"), "travel.luggage"),
    (
        ("vacuum", "washer", "dryer", "refrigerator", "air purifier", "humidifier"),
        "home.appliance",
    ),
    (
        (
            "sofa",
            "couch",
            "desk",
            "chair",
            "table",
            "bed frame",
            "mattress",
            "furniture",
        ),
        "home.furniture",
    ),
    (
        (
            "cookware",
            "coffee maker",
            "blender",
            "air fryer",
            "knife set",
            "cutting board",
            "kitchen",
        ),
        "home.kitchen",
    ),
    (("book", "paperback", "hardcover", "kindle"), "custom.books"),
    (("toy", "lego", "doll", "action figure"), "custom.toys"),
    (("auto part", "car part", "motor oil", "brake pad"), "auto.parts"),
)

# Generic words that should never become a category by themselves
_GENERIC_CATEGORY_STOPWORDS = frozenset(
    {
        "100",
        "30",
        "60",
        "90",
        "amazon",
        "and",
        "best",
        "bottle",
        "capsules",
        "chewables",
        "count",
        "ct",
        "deal",
        "for",
        "free",
        "gummies",
        "iu",
        "limited",
        "made",
        "mcg",
        "mg",
        "natural",
        "nature",
        "new",
        "organic",
        "oz",
        "pack",
        "prime",
        "sale",
        "shipping",
        "softgels",
        "tablets",
        "target",
        "the",
        "time",
        "top",
        "walmart",
        "with",
    }
)

_DISCOVERABLE_ATTRIBUTES = (
    "noise cancelling",
    "waterproof",
    "rechargeable",
    "eco friendly",
    "organic",
    "hardcover",
    "paperback",
    "stainless steel",
    "energy efficient",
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


# --- External helpers required by tests ---


def is_private_host(host: str) -> bool:
    raw = host.strip().lower()
    if ":" in raw and raw.count(":") > 1:
        # likely IPv6, strip brackets
        raw = raw.strip("[]")
    else:
        if ":" in raw:
            raw = raw.split(":")[0]
    raw = raw.strip("[]").lower()
    if raw in (
        "localhost",
        "metadata.google.internal",
        "metadata.google.internal.",
        "instance-data",
    ):
        return True
    if raw.endswith(".internal"):
        return True
    try:
        ip = ipaddress.ip_address(raw)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        )
    except ValueError:
        return False


def is_allowed_external_url(url: str) -> tuple[bool, str]:
    try:
        parsed = urlparse(url.strip())
        if parsed.scheme != "https":
            return False, "MALFORMED_URL"
        host = parsed.hostname
        if not host:
            return False, "MALFORMED_URL"
        if is_private_host(host):
            return False, "BLOCKED_HOST"
        return True, ""
    except Exception:
        return False, "MALFORMED_URL"


def fetch_deal_html(url: str) -> str:
    ok, reason = is_allowed_external_url(url)
    if not ok:
        raise ValueError(reason)
    parsed = urlparse(url)
    host = parsed.hostname or ""
    html_text, _ = _fetch_product_page(url, host)
    return html_text


def extract_fields_from_html(html_text: str, base_url: str) -> dict[str, Any]:
    metadata = _extract_metadata(html_text, base_url)
    fields: dict[str, Any] = {}
    title = _clean_text(metadata.get("title"))
    if title:
        fields["title"] = title
    else:
        fields["title"] = _title_from_url(base_url)
    desc = _clean_text(metadata.get("description"))
    if desc:
        fields["description"] = desc
    price = _decimal(metadata.get("price_current"))
    if price is not None:
        fields["price_current"] = str(price)
    else:
        m = re.search(r"\$\s*([\d,]+\.\d{2})", html_text)
        if m:
            try:
                p = _decimal(m.group(1))
                if p is not None:
                    fields["price_current"] = str(p)
            except Exception:
                pass
    list_price = _decimal(metadata.get("price_list"))
    if list_price is not None:
        fields["price_list"] = str(list_price)
    else:
        m2 = re.search(r"List Price:\s*\$\s*([\d,]+\.\d{2})", html_text, re.IGNORECASE)
        if m2:
            try:
                p2 = _decimal(m2.group(1))
                if p2 is not None:
                    fields["price_list"] = str(p2)
            except Exception:
                pass
    img = metadata.get("image_url")
    if img:
        fields["image_source_url"] = _https_url(img, base_url)
    else:
        m_img = re.search(r'<img[^>]+src="([^"]+)"', html_text, re.IGNORECASE)
        if m_img:
            fields["image_source_url"] = _https_url(m_img.group(1), base_url)

    # Brand – enhanced inference from title if missing
    raw_brand = metadata.get("brand")
    if raw_brand:
        fields["brand"] = raw_brand
    else:
        try:
            from features.deals.backend.category_classifier import (
                enhanced_brand_extraction,
            )

            inferred_brand = enhanced_brand_extraction(
                fields.get("title", ""), fields.get("description"), None
            )
            if inferred_brand:
                fields["brand"] = inferred_brand
        except Exception:
            pass

    # Attributes – comprehensive
    fields["attributes"] = _infer_attributes(
        fields.get("title", ""),
        fields.get("description"),
        metadata.get("attributes") or [],
    )

    # Category – LLM-aware based on product name
    fields["category"] = _infer_category(
        fields.get("title", ""),
        metadata.get("category"),
        description=fields.get("description"),
        brand=fields.get("brand"),
        attributes=fields.get("attributes"),
    )

    fields["availability"] = _availability(metadata.get("availability"))
    if "price_current" not in fields and metadata.get("price_current"):
        p = _decimal(metadata.get("price_current"))
        if p is not None:
            fields["price_current"] = str(p)
    return fields


def run_external_extraction(html_text: str, url: str) -> dict[str, Any]:
    fields = extract_fields_from_html(html_text, url)
    title_conf = 0.93 if fields.get("title") else 0.45
    price_conf = 0.94 if fields.get("price_current") else 0.15
    category_conf = 0.85 if fields.get("category") else 0.65
    field_confidence = {
        "merchant.id": 0.99,
        "title": title_conf,
        "price.current": price_conf,
        "price.currency": 0.99,
        "category": category_conf,
        "attributes": 0.82 if fields.get("attributes") else 0.35,
        "expiry": 0.0,
    }
    if fields.get("price_list"):
        field_confidence["price.list"] = 0.8
    overall = min(0.99, title_conf, price_conf)
    return {
        "fields": fields,
        "field_confidence": field_confidence,
        "evidence": {},
        "overall": overall,
    }


def get_or_create_external_merchant(db, domain: str):
    try:
        from features.deals.backend.models import Merchant

        existing = None
        try:
            if hasattr(db, "get"):
                existing = db.get(
                    Merchant, domain.split(".")[0] if "." in domain else domain
                )
        except Exception:
            existing = None
        if existing is None:
            try:
                import sqlalchemy as sa

                existing = db.scalar(
                    sa.select(Merchant).where(
                        Merchant.id
                        == (domain.split(".")[0] if "." in domain else domain)
                    )
                )
            except Exception:
                existing = None
        if existing:
            return existing
    except Exception:
        pass
    try:
        from features.deals.backend.models import Merchant

        mid = domain.split(".")[0] if domain.count(".") >= 1 else domain
        # handle www.example.com -> example
        if domain.startswith("www."):
            mid = domain.split(".")[1]
        elif "." in domain:
            mid = domain.split(".")[0]
        merchant = Merchant(
            id=mid,
            name=domain,
            domain=domain,
            url_patterns=[f"^https://(www[.])?{re.escape(domain)}/.+"],
            trust_tier="known",
            enabled=True,
        )
    except Exception:

        class _M:
            pass

        merchant = _M()
        merchant.id = domain.split(".")[0]
        merchant.domain = domain
        merchant.name = domain
    try:
        db.add(merchant)
        db.flush()
    except Exception:
        pass
    return merchant


# --- Existing extraction helpers ---


def extract_deal_page(
    canonical_url: str, merchant_domain: str, *, page_html: str | None = None
) -> dict[str, Any]:
    """Extract reviewable deal fields from structured merchant-page metadata.

    Network failures and merchant bot protection are normal. In that case the
    result is derived from the submitted URL with deliberately low confidence,
    never replaced with an unrelated fixture product.
    """
    started = time.monotonic()
    fetch_error = None
    final_url = canonical_url
    metadata: dict[str, Any] = {}
    if page_html is None:
        try:
            page_html, final_url = _fetch_product_page(canonical_url, merchant_domain)
        except Exception as exc:
            page_html = ""
            fetch_error = str(exc)[:300]
    try:
        if page_html:
            metadata = _extract_metadata(page_html, final_url)
        else:
            metadata = {}
    except Exception as exc:
        metadata = {}
        fetch_error = (fetch_error or "") + f"metadata parse failed: {exc}"[:300]

    title = _clean_text(metadata.get("title")) or _title_from_url(canonical_url)
    description = _clean_text(metadata.get("description")) or None
    price_current = _decimal(metadata.get("price_current"))
    price_list = _decimal(metadata.get("price_list"))
    if (
        price_list is not None
        and price_current is not None
        and price_list <= price_current
    ):
        price_list = None

    # Enhanced brand inference from title if metadata missing
    raw_brand = _clean_text(metadata.get("brand")) or None
    try:
        from features.deals.backend.category_classifier import enhanced_brand_extraction

        brand = enhanced_brand_extraction(title, description, raw_brand)
    except Exception:
        brand = raw_brand

    # Attributes – comprehensive extraction (colors, storage, etc.)
    attributes = _infer_attributes(title, description, metadata.get("attributes") or [])

    # Category – LLM-aware analysis based on product name, description, brand, attributes
    declared_cat = _clean_text(metadata.get("category"))
    category = _infer_category(title, declared_cat, description, brand, attributes)

    availability = _availability(metadata.get("availability"))

    # Improved confidence scoring based on analysis source
    title_confidence = 0.93 if metadata.get("title") else 0.45
    price_confidence = 0.94 if price_current is not None else 0.15

    # Category confidence: higher if matched via keywords/brand/LLM vs fallback
    try:
        from features.deals.backend.category_classifier import classify_category

        cat_result = classify_category(
            title, description, declared_cat, brand, attributes, use_llm=False
        )
        # Map source to confidence boost
        if cat_result.source == "llm":
            category_confidence = 0.93
        elif cat_result.source in ("brand", "attribute"):
            category_confidence = 0.88
        elif cat_result.source == "heuristic" and cat_result.confidence > 0.7:
            category_confidence = 0.85
        elif cat_result.source == "embedding":
            category_confidence = 0.72
        else:
            category_confidence = (
                0.65 if metadata.get("category") else max(0.55, cat_result.confidence)
            )
    except Exception:
        category_confidence = 0.85 if metadata.get("category") else 0.65

    field_confidence = {
        "merchant.id": 0.99,
        "title": title_confidence,
        "price.current": price_confidence,
        "price.currency": 0.99,
        "category": category_confidence,
        "attributes": 0.82 if attributes else 0.35,
        "brand": 0.9 if brand else 0.4,
        "expiry": 0.0,
    }
    if price_list is not None:
        field_confidence["price.list"] = 0.8

    evidence: dict[str, Any] = {}
    evidence["title"] = {
        "source": "page" if metadata.get("title") else "url",
        "snippet": title,
    }
    if price_current is not None:
        evidence["price.current"] = {
            "source": "page",
            "snippet": f"${price_current:.2f}",
        }
    if metadata.get("category"):
        evidence["category"] = {
            "source": "page",
            "snippet": str(metadata.get("category"))[:200],
        }
    if attributes:
        evidence["attributes"] = {
            "source": "analysis",
            "snippet": ", ".join(attributes[:5]),
        }
    if brand:
        evidence["brand"] = {
            "source": "analysis" if not metadata.get("brand") else "page",
            "snippet": brand,
        }

    overall = min(0.99, title_confidence, price_confidence)

    return {
        "title": title,
        "description": description,
        "price_current": price_current or Decimal("0.00"),
        "price_list": price_list,
        "category": category,
        "attributes": attributes,
        "brand": brand,
        "image_source_url": _https_url(metadata.get("image_url"), final_url),
        "availability": availability,
        "field_confidence": field_confidence,
        "evidence": evidence,
        "overall": overall,
        "latency_ms": round((time.monotonic() - started) * 1000),
        "raw_output": {
            "source_url": final_url,
            "metadata": metadata,
            "fetch_error": fetch_error,
        },
    }


class _ProductHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self.scripts: list[str] = []
        self._in_script = False
        self._script_type = ""
        self._script_buf = ""
        self.meta: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            key = (
                attrs_dict.get("property")
                or attrs_dict.get("name")
                or attrs_dict.get("itemprop")
                or ""
            )
            content = attrs_dict.get("content") or ""
            if key and content:
                self.meta[key.lower()] = content
            if attrs_dict.get("property") == "og:price:amount" and content:
                self.meta["og:price:amount"] = content
        elif tag == "script":
            typ = attrs_dict.get("type", "")
            if "ld+json" in typ:
                self._in_script = True
                self._script_type = typ
                self._script_buf = ""

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._in_script:
            self._in_script = False
            if self._script_buf.strip():
                self.scripts.append(self._script_buf)

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_script:
            self._script_buf += data


def _extract_metadata(page_html: str, page_url: str) -> dict[str, Any]:
    parser = _ProductHTMLParser()
    try:
        parser.feed(page_html)
    except Exception:
        pass
    metadata: dict[str, Any] = {}
    og_title = parser.meta.get("og:title") or parser.meta.get("twitter:title")
    if og_title:
        metadata["title"] = og_title.strip()
    elif parser.title.strip():
        metadata["title"] = parser.title.strip()
    desc = (
        parser.meta.get("og:description")
        or parser.meta.get("description")
        or parser.meta.get("twitter:description")
    )
    if desc:
        metadata["description"] = desc.strip()
    img = parser.meta.get("og:image") or parser.meta.get("twitter:image")
    if img:
        metadata["image_url"] = urljoin(page_url, img.strip())
    price_meta = (
        parser.meta.get("og:price:amount")
        or parser.meta.get("product:price:amount")
        or parser.meta.get("og:price")
    )
    if price_meta:
        metadata["price_current"] = price_meta.strip()
    product = _find_product_json_ld(parser.scripts)
    if product:
        prod_meta = _metadata_from_product(product)
        for k, v in prod_meta.items():
            if v and k not in metadata:
                metadata[k] = v
            elif k in ("price_current", "price_list", "category", "attributes") and v:
                metadata[k] = v
    if "price_current" not in metadata:
        m = re.search(r"\$\s*([\d,]+\.\d{2})", page_html)
        if m:
            metadata["price_current"] = m.group(1)
    if "price_list" not in metadata:
        m2 = re.search(r"List Price:\s*\$\s*([\d,]+\.\d{2})", page_html, re.IGNORECASE)
        if m2:
            metadata["price_list"] = m2.group(1)
    return metadata


def _find_product_json_ld(scripts: list[str]) -> dict[str, Any] | None:
    for script in scripts:
        try:
            data = json.loads(script)
        except Exception:
            continue
        for item in _walk_json(data):
            types = item.get("@type")
            if isinstance(types, str):
                types = [types]
            if isinstance(types, list) and any(
                isinstance(t, str) and t.lower() == "product" for t in types
            ):
                return item
        if isinstance(data, dict) and data.get("@type") == "Product":
            return data
    return None


def _walk_json(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk_json(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_json(child)


def _metadata_from_product(product: dict[str, Any]) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    offers = product.get("offers")
    offer = None
    if isinstance(offers, list) and offers:
        offer = offers[0]
    elif isinstance(offers, dict):
        offer = offers
    if isinstance(offer, dict):
        if offer.get("price") is not None:
            meta["price_current"] = str(offer.get("price"))
        if offer.get("highPrice"):
            meta["price_list"] = str(offer.get("highPrice"))
        elif offer.get("listPrice"):
            meta["price_list"] = str(offer.get("listPrice"))
        avail = offer.get("availability") or ""
        if isinstance(avail, str):
            meta["availability"] = avail
    brand = product.get("brand")
    if isinstance(brand, dict):
        brand = brand.get("name")
    if brand:
        meta["brand"] = str(brand)
    image = product.get("image")
    if isinstance(image, list) and image:
        image = image[0]
    if isinstance(image, dict):
        image = image.get("url") or image.get("contentUrl")
    if isinstance(image, str):
        meta["image_url"] = image
    cat = product.get("category")
    if isinstance(cat, str):
        meta["category"] = cat
    attrs = []
    for prop in product.get("additionalProperty") or []:
        if isinstance(prop, dict):
            value = prop.get("value")
            if value:
                attrs.append(str(value))
    if attrs:
        meta["attributes"] = attrs
    name = product.get("name")
    if isinstance(name, str):
        meta["title"] = name
    desc = product.get("description")
    if isinstance(desc, str):
        meta["description"] = desc
    return meta


class _MerchantRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, merchant_domain: str):
        self.merchant_domain = merchant_domain

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlparse(newurl)
        host = parsed.hostname or ""
        if (
            host
            and self.merchant_domain not in host
            and host not in self.merchant_domain
        ):
            if self.merchant_domain and self.merchant_domain not in host:
                raise ValueError("Merchant redirect left the approved domain")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_product_page(url: str, merchant_domain: str) -> tuple[str, str]:
    _validate_fetch_url(url, merchant_domain)
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    opener = urllib.request.build_opener(_MerchantRedirectHandler(merchant_domain))
    response = opener.open(request, timeout=_FETCH_TIMEOUT_SECONDS)
    final_url = response.geturl()
    raw = response.read(_MAX_PAGE_BYTES)
    charset = response.headers.get_content_charset() or "utf-8"
    try:
        return raw.decode(charset, errors="replace"), final_url
    except Exception:
        return raw.decode("utf-8", errors="replace"), final_url


def _validate_fetch_url(url: str, merchant_domain: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError("Only HTTPS merchant pages can be extracted")
    host = parsed.hostname or ""
    if not host:
        raise ValueError("Malformed URL")
    if is_private_host(host):
        raise ValueError("Blocked private host")


def _infer_category(
    title: str,
    declared_category: str | None,
    description: str | None = None,
    brand: str | None = None,
    attributes: Iterable[Any] | None = None,
) -> str:
    """
    LLM-aware category inference.

    Uses CategoryClassifier which combines:
    - Declared category scoring
    - Brand → category mapping
    - Attribute → category mapping
    - Token overlap + embedding similarity (agent analysis)
    - Optional LLM (Kimi/OpenAI) when KIMI_API_KEY + EXTRACTION_STUB=0 + LLM_CLASSIFIER_ENABLED=1

    This ensures when we extract deals it populates correct category based on product name.
    """
    try:
        from features.deals.backend.category_classifier import classify_category

        # Determine if we should attempt LLM
        use_llm = False
        try:
            import os

            if os.getenv("KIMI_API_KEY") or os.getenv("OPENAI_API_KEY"):
                if os.getenv("LLM_CLASSIFIER_ENABLED", "0").lower() in {
                    "1",
                    "true",
                    "yes",
                    "on",
                }:
                    use_llm = True
                # Also respect extraction_stub flag: if stub=0 and key present, allow LLM
                elif os.getenv("EXTRACTION_STUB", "1") == "0":
                    use_llm = True
        except Exception:
            use_llm = False

        result = classify_category(
            product_name=title,
            description=description,
            declared_category=declared_category,
            brand=brand,
            attributes=attributes,
            use_llm=use_llm,
        )
        return result.slug
    except Exception:
        # Fallback to original heuristic if classifier fails for any reason
        pass

    if declared_category and declared_category.strip():
        cat = declared_category.strip()
        parts = re.split(r"\s*(?:>|/|\\||›|:)\s*", cat)
        for candidate in reversed(parts):
            candidate = candidate.strip()
            if candidate:
                for needles, category in _CATEGORY_HINTS:
                    for needle in needles:
                        if needle.strip().lower() in candidate.lower():
                            return category
                return candidate
        return cat
    lowered = f" {title.lower()} "
    for needles, category in _CATEGORY_HINTS:
        for needle in needles:
            if needle.strip().lower() in lowered:
                return category
    fallback = _fallback_category_from_title(title)
    if fallback:
        return fallback
    # "Books" was never a taxonomy slug — it is a label, and returning it here
    # produced a category the FK could not resolve. The other arm defaulted the
    # rest of the catalogue to a TV.
    return "books.general" if "book" in lowered else UNCATEGORIZED_SLUG


def _fallback_category_from_title(title: str) -> str | None:
    """Guess a category phrase from a deal title when no hint matches.

    Conservative: only returns a short label that is in the allowed fallback
    noun set to avoid noisy custom.* categories (Argus suggestion). For
    health-related titles like multivitamin, the hint table already returns
    health.supplement, so fallback returning None is safe and falls back to
    electronics.tv instead of creating custom.multivitamin noise. The caller
    can decide to keep None and let sync handle canonical slugs.

    Example: "Yoga Pants Leggings" -> "Leggings" (allowed) -> custom.leggings
    "Apple AirPods Pro" -> hint catches audio before fallback, so None path not used.
    """
    if not title:
        return None
    words = re.findall(r"[a-zA-Z]{3,}", title)
    if not words:
        return None
    lowered_words = [w.lower() for w in words]
    filtered = [w for w in lowered_words if w not in _GENERIC_CATEGORY_STOPWORDS]
    if not filtered:
        return None
    # Allowlist of product-type nouns that are reasonable as custom categories
    # - keeps noise low, addresses Argus "len>=5 heuristic produces noisy custom categories"
    _ALLOWED_FALLBACK_NOUNS = frozenset(
        {
            "book",
            "books",
            "toy",
            "toys",
            "shoe",
            "shoes",
            "legging",
            "leggings",
            "pants",
            "jacket",
            "hoodie",
            "jeans",
            "glasses",
            "watch",
            "bag",
            "luggage",
            "tent",
            "chair",
            "table",
            "sofa",
            "mattress",
            "pillow",
            "blanket",
            "coffee",
            "tea",
            "chocolate",
            "honey",
            "oil",
            "powder",
            "protein",
            "vitamin",
            "multivitamin",
            "supplement",
            "probiotic",
            "collagen",
            "shampoo",
            "soap",
            "lotion",
            "cream",
            "serum",
            "food",
            "treats",
            "kibble",
        }
    )
    last = filtered[-1]
    # If last word is not in allowlist and not a known health/grocery noun, don't create noisy custom
    if last not in _ALLOWED_FALLBACK_NOUNS:
        # Try two-word phrase where last word is allowed
        if len(filtered) >= 2 and filtered[-1] in _ALLOWED_FALLBACK_NOUNS:
            # ok, use last
            return last.title()
        # Special case: if title contains health-related words but hint missed, map to Health
        if any(w in filtered for w in ("multivitamin", "vitamin", "supplement")):
            return "health.supplement"
        return None
    # Single allowed noun is okay
    return last.title()


def _infer_attributes(
    title: str, description: str | None, structured_attributes: Iterable[Any]
) -> list[str]:
    """
    Enhanced attribute extraction – ensures correct fields populated.

    Uses LLM-aware analysis when possible (via category_classifier.enhanced_attribute_extraction)
    that extracts:
    - Base discoverable phrases (noise cancelling, waterproof, etc.)
    - Sizes (55-inch, 65-inch, etc.)
    - Capacities (128GB, 1TB), RAM, resolution, refresh rate
    - Colors, materials, apparel sizes
    - Preserves structured attributes from JSON-LD/OpenGraph
    """
    try:
        from features.deals.backend.category_classifier import (
            enhanced_attribute_extraction,
        )

        return enhanced_attribute_extraction(title, description, structured_attributes)
    except Exception:
        # Fallback to original simple logic
        pass

    found: list[str] = []
    for attr in structured_attributes:
        if isinstance(attr, str) and attr:
            cleaned = attr.strip().lower()
            if cleaned not in found:
                found.append(cleaned)
    text = f"{title} {description or ''}".lower()
    for phrase in _DISCOVERABLE_ATTRIBUTES:
        if phrase in text and phrase not in found:
            norm = phrase.replace(" ", "-") if phrase == "eco friendly" else phrase
            if norm not in found:
                found.append(norm)
    for m in re.finditer(
        r"\b(\d{2,3})\s*(?:-|\s)?inch(?:es)?\b|\b(\d{2,3})[\"”]", text
    ):
        size = m.group(1) or m.group(2)
        if size:
            val = f"{size}-inch"
            if val not in found:
                found.append(val)
    unique = []
    for item in found:
        if item not in unique:
            unique.append(item)
    return unique[:20]


def _availability(value: Any) -> str:
    if not value:
        return "unknown"
    lowered = str(value).lower()
    if "outofstock" in lowered or "out_of_stock" in lowered or "soldout" in lowered:
        return "out_of_stock"
    if "instock" in lowered or "in_stock" in lowered or "available" in lowered:
        return "in_stock"
    return "unknown"


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        s = str(value).replace(",", "").strip()
        m = re.search(r"[\d,]+(?:\.\d{1,2})?", s)
        if m:
            s = m.group(0).replace(",", "")
        parsed = Decimal(s)
        if parsed < 0 or parsed > Decimal("1000000"):
            return None
        return parsed
    except (InvalidOperation, ValueError, AttributeError):
        return None


def _clean_text(value: Any) -> str:
    if not value:
        return ""
    s = str(value)
    s = re.sub(r"<[^>]+>", " ", s)
    # Decode HTML entities recursively: feeds sometimes double-encode as &amp;quot; -> &quot; -> "
    prev = None
    cur = s
    for _ in range(3):
        if cur == prev:
            break
        prev = cur
        cur = html.unescape(cur)
    s = cur
    s = " ".join(s.split())
    return s[:2000]


def _title_from_url(url: str) -> str:
    """
    Extract human-readable title from URL path.

    Enhanced to handle ASINs robustly and prefer descriptive slugs
    for better LLM category analysis.
    """
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    ignore = frozenset({"gp", "products", "site", "product", "p", "ip", "dp"})

    def useful(part: str) -> bool:
        lowered = part.lower()
        if lowered in ignore:
            return False
        # ASIN-like: B0 followed by 6+ alnum, or 10-char alnum uppercase, or typical Amazon ID patterns
        if re.fullmatch(r"b0[a-z0-9]{6,}", lowered):
            return False
        if (
            re.fullmatch(r"[a-z0-9]{10}", lowered)
            and lowered[0] == "b"
            and lowered[1] == "0"
        ):
            return False
        if re.fullmatch(r"[A-Z0-9]{10}", part):
            # Could be ASIN if starts with B0
            if part.upper().startswith("B0"):
                return False
        if re.fullmatch(r"(?:a-\d+|[a-f0-9]{20,})", lowered):
            return False
        if not re.search(r"[a-z]", lowered):
            return False
        # Too short and likely not descriptive
        if len(part) < 4:
            return False
        return True

    candidates = [p for p in parts if useful(p)]
    if candidates:
        # Prefer longest descriptive candidate with most words / dashes
        # This ensures "Nike-Air-Force-1-Running-Shoes" beats short slugs
        def score_candidate(c: str) -> int:
            # More dashes and longer = more descriptive
            return len(c) + c.count("-") * 5 + c.count("_") * 3

        candidate = max(candidates, key=score_candidate)
        cleaned = unquote(candidate).replace("-", " ").replace("_", " ").strip()
        cleaned = " ".join(w.capitalize() for w in cleaned.split())
        if cleaned:
            return cleaned[:300]
    host = parsed.hostname or "deal"
    return host.title()


def _https_url(value: Any, base_url: str) -> str | None:
    if not value:
        return None
    s = str(value).strip()
    if not s:
        return None
    resolved = urljoin(base_url, s)
    parsed = urlparse(resolved)
    if parsed.scheme != "https":
        if parsed.scheme == "http":
            resolved = "https://" + resolved.split("://", 1)[1]
        else:
            return None
    return resolved
