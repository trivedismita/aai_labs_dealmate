"""Natural-language alert parsing — API spec §6.6.

The production parser is an LLM constrained to the taxonomy. This deterministic
stand-in uses the same interface and can propose a normalized category when the
current taxonomy has no match. Proposal is side-effect free; the create route
persists it so parsing still never creates an alert or mutates shared state.
"""

from __future__ import annotations

import re
from decimal import Decimal

from features.alerts.backend.schemas import Ambiguity, ParsedAlert
from features.deals.backend.taxonomy import ATTRIBUTES, BRANDS, CATEGORIES
from features.deals.backend.taxonomy_registry import (
    AttributeValue,
    BrandValue,
    CategoryValue,
    category_slug_for,
)

#: Words a user would actually type → the leaf slug they mean. Keyed on the
#: phrase because "tv" must not match inside "tvs" by accident of substring.
_CATEGORY_WORDS: dict[str, str] = {
    "tv": "electronics.tv",
    "tvs": "electronics.tv",
    "television": "electronics.tv",
    "oled tv": "electronics.tv",
    "qled tv": "electronics.tv",
    "oled": "electronics.tv",
    "qled": "electronics.tv",
    "mini-led": "electronics.tv",
    "4k tv": "electronics.tv",
    "4k television": "electronics.tv",
    "laptop": "electronics.laptop",
    "laptops": "electronics.laptop",
    "notebook": "electronics.laptop",
    "macbook": "electronics.laptop",
    "headphone": "electronics.audio",
    "headphones": "electronics.audio",
    "earbuds": "electronics.audio",
    "speaker": "electronics.audio",
    "audio": "electronics.audio",
    "phone": "electronics.phone",
    "iphone": "electronics.phone",
    "smartphone": "electronics.phone",
    "watch": "electronics.wearable",
    "smartwatch": "electronics.wearable",
    "wearable": "electronics.wearable",
    "kitchen": "home.kitchen",
    "coffee": "home.kitchen",
    "kettle": "home.kitchen",
    "blender": "home.kitchen",
    "cookware": "home.kitchen",
    "instant pot": "home.kitchen",
    "instant-pot": "home.kitchen",
    "furniture": "home.furniture",
    "desk": "home.furniture",
    "chair": "home.furniture",
    "vacuum": "home.appliance",
    "appliance": "home.appliance",
    "shoes": "apparel.shoes",
    "sneakers": "apparel.shoes",
    "trainers": "apparel.shoes",
    "boots": "apparel.shoes",
    "running shoes": "apparel.shoes",
    "air force": "apparel.shoes",
    "air force 1": "apparel.shoes",
    "air force one": "apparel.shoes",
    "af1": "apparel.shoes",
    "nike": "apparel.shoes",
    "adidas": "apparel.shoes",
    "console": "gaming.console",
    "switch": "gaming.console",
    "playstation": "gaming.console",
    "xbox": "gaming.console",
    "keyboard": "gaming.pc",
    "mouse": "gaming.pc",
    "gpu": "gaming.pc",
    "game": "gaming.games",
    "games": "gaming.games",
    "tent": "outdoors.camping",
    "camping": "outdoors.camping",
    "backpack": "outdoors.camping",
    "treadmill": "outdoors.fitness",
    "fitness": "outdoors.fitness",
    "luggage": "travel.luggage",
    "suitcase": "travel.luggage",
    "carry-on": "travel.luggage",
    "stroller": "baby.gear",
    "drill": "tools.power",
    "tools": "tools.power",
    "skincare": "beauty.skincare",
    "tires": "auto.parts",
}

#: Phrasings that map onto an attribute slug the taxonomy already defines.
_ATTRIBUTE_WORDS: dict[str, str] = {
    "oled": "oled",
    "qled": "qled",
    "mini-led": "mini-led",
    "miniled": "mini-led",
    "4k": "4k",
    "8k": "8k",
    "55 inch": "55-inch",
    "55-inch": "55-inch",
    '55"': "55-inch",
    "65 inch": "65-inch",
    "65-inch": "65-inch",
    '65"': "65-inch",
    "75 inch": "75-inch",
    "75-inch": "75-inch",
    '75"': "75-inch",
    "120hz": "120hz-plus",
    "144hz": "120hz-plus",
    "240hz": "120hz-plus",
    "high refresh": "120hz-plus",
    "wireless": "wireless",
    "bluetooth": "bluetooth",
    "wifi 6": "wifi-6",
    "wifi-6": "wifi-6",
    "refurbished": "refurbished",
    "refurb": "refurbished",
    "open box": "open-box",
    "open-box": "open-box",
    "cordless": "cordless",
    "portable": "portable",
    "stackable": "stackable",
    "smart tv": "smart-tv",
    "smart-tv": "smart-tv",
    # Activity attributes — additive, maps running family to running slug
    "running": "running",
    "run": "running",
    "runner": "running",
    "trail": "running",
    "basketball": "running",
    "running shoes": "running",
}

#: Vague budget words. These become an ambiguity, never a silent number — a user
#: who typed "cheap" and got a $50 ceiling they never asked for would not know
#: why their alert stopped firing.
_VAGUE_PRICE = ("cheap", "budget", "affordable", "inexpensive", "under a lot")
#: Size words with no single answer in the taxonomy.
_VAGUE_SIZE = {
    "big": ["65-inch", "75-inch"],
    "large": ["65-inch", "75-inch"],
    "small": ["55-inch"],
}

_CATEGORY_SLUGS = {c.slug for c in CATEGORIES}
_ATTRIBUTE_SLUGS = {a.slug for a in ATTRIBUTES}
_BRAND_SLUGS = {b.slug for b in BRANDS}

MAX_PRICE_CEILING = Decimal(100000)


def parse_alert(
    raw: str,
    *,
    categories: list[CategoryValue] | None = None,
    attributes: list[AttributeValue] | None = None,
    brands: list[BrandValue] | None = None,
) -> tuple[ParsedAlert, dict[str, float], list[Ambiguity]]:
    """Interpret `raw` against the taxonomy.

    Returns the parsed alert, a per-field confidence map, and everything that
    could not be resolved.
    """
    text = raw.lower().strip()
    ambiguities: list[Ambiguity] = []

    if categories is None:
        category_values = [
            CategoryValue(c.slug, c.label, c.parent_slug) for c in CATEGORIES
        ]
    else:
        category_values = categories
    if attributes is None:
        attribute_values = [
            AttributeValue(a.slug, a.label, a.group_name) for a in ATTRIBUTES
        ]
    else:
        attribute_values = attributes
    if brands is None:
        brand_values = [BrandValue(b.slug, b.label) for b in BRANDS]
    else:
        brand_values = brands

    category, category_confidence = _match_category(text, category_values)
    matched_attributes = _match_attributes(text, attribute_values)
    brand = _match_brand(text, brand_values)
    max_price, price_confidence = _match_price(text)

    if category is None and text:
        inferred = _infer_category(raw, matched_attributes, brand)
        if inferred:
            category = category_slug_for(inferred)
            category_confidence = 0.6
        else:
            ambiguities.append(
                Ambiguity(
                    token=raw.strip()[:60],
                    reason="No category could be inferred",
                    suggestions=[
                        "Include a product category, such as books or pet supplies"
                    ],
                )
            )

    for word in _VAGUE_PRICE:
        if word in text and max_price is None:
            ambiguities.append(
                Ambiguity(
                    token=word,
                    reason=f"'{word}' is not a price we can match on",
                    suggestions=["Set a maximum price"],
                )
            )
            break

    for word, suggestions in _VAGUE_SIZE.items():
        if re.search(rf"\b{word}\b", text) and not any(
            a.endswith("-inch") for a in matched_attributes
        ):
            ambiguities.append(
                Ambiguity(token=word, reason="Ambiguous size", suggestions=suggestions)
            )
            break

    parsed = ParsedAlert(
        category=category,
        attributes=matched_attributes,
        max_price=f"{max_price:.2f}" if max_price is not None else None,
        currency="USD",
        brand=brand,
    )
    confidence = {
        "category": category_confidence,
        "attributes": 0.85 if matched_attributes else 0.4,
        "max_price": price_confidence,
        "brand": 0.9 if brand else 0.0,
    }
    return parsed, confidence, ambiguities


def _match_category(
    text: str, categories: list[CategoryValue]
) -> tuple[str | None, float]:
    for word in sorted(_CATEGORY_WORDS, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text):
            return _CATEGORY_WORDS[word], 0.92
    phrases: list[tuple[str, str]] = []
    for category in categories:
        if category.parent is None:
            continue
        phrases.append((category.label.lower(), category.slug))
        phrases.append(
            (category.slug.rsplit(".", 1)[-1].replace("-", " "), category.slug)
        )
    for phrase, slug in sorted(phrases, key=lambda item: len(item[0]), reverse=True):
        if not phrase:
            continue
        if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text):
            return slug, 0.9
    return None, 0.0


def _match_attributes(text: str, attributes: list[AttributeValue]) -> list[str]:
    found: list[str] = []
    for word in sorted(_ATTRIBUTE_WORDS, key=len, reverse=True):
        if word in text:
            slug = _ATTRIBUTE_WORDS[word]
            if slug not in found:
                found.append(slug)
    phrases: list[tuple[str, str]] = []
    for attribute in attributes:
        phrases.append((attribute.label.lower(), attribute.slug))
        phrases.append((attribute.slug.replace("-", " "), attribute.slug))
    for phrase, slug in sorted(phrases, key=lambda item: len(item[0]), reverse=True):
        if not phrase:
            continue
        if re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text):
            if slug not in found:
                found.append(slug)
    return found


def _match_brand(text: str, brands: list[BrandValue]) -> str | None:
    # Handle both hyphen and space variants (instant pot ↔ instant-pot) by checking
    # multiple normalizations. We test against original lower text and a spaced
    # version where hyphens are spaces, so "instant-pot" matches "instant pot".
    text_spaced = text.replace("-", " ")
    for brand in brands:
        slug = brand.slug.lower()
        label = brand.label.lower()
        # Build variants: slug, slug with spaces, label, label with hyphen, slug without hyphen, etc.
        phrases = {
            slug,
            slug.replace("-", " "),
            slug.replace("-", ""),
            label,
            label.replace(" ", "-"),
            label.replace(" ", " "),
            label.replace("-", " "),
            label.replace("-", ""),
        }
        # Check both raw and spaced text for each phrase
        for phrase in phrases:
            if not phrase:
                continue
            # word-boundary match on both original and hyphen-normalized text
            pattern = rf"(?<!\w){re.escape(phrase)}(?!\w)"
            if re.search(pattern, text) or re.search(pattern, text_spaced):
                return brand.slug
    return None


def _infer_category(raw: str, attributes: list[str], brand: str | None) -> str | None:
    """Extract a conservative category phrase for a value outside the registry."""
    text = raw.lower()
    text = re.sub(
        r"(?:under|below|less than|max|<=?)\s*\$?\s*[\d,]+(?:\.\d{1,2})?", " ", text
    )
    text = re.sub(r"\$\s*[\d,]+(?:\.\d{1,2})?", " ", text)
    for attribute in attributes:
        for variant in {
            attribute,
            attribute.replace("-", " "),
            attribute.replace("-", ""),
        }:
            if not variant:
                continue
            text = re.sub(rf"(?<!\w){re.escape(variant)}(?!\w)", " ", text)
    if brand:
        for variant in {brand, brand.replace("-", " "), brand.replace("-", "")}:
            if not variant:
                continue
            text = re.sub(rf"(?<!\w){re.escape(variant)}(?!\w)", " ", text)
    stop_words = frozenset(
        {
            "a",
            "an",
            "alert",
            "alerts",
            "any",
            "cheap",
            "deal",
            "deals",
            "discount",
            "find",
            "for",
            "good",
            "inexpensive",
            "me",
            "new",
            "notify",
            "of",
            "on",
            "please",
            "sale",
            "the",
            "when",
            "with",
        }
    )
    words = [
        w
        for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", text)
        if w not in stop_words and not w.isdigit()
    ]
    if not words:
        return None
    return " ".join(words[:4])


def _match_price(text: str) -> tuple[Decimal | None, float]:
    """`under $800`, `below 800`, `< 800`, or a bare `$800`."""
    explicit = re.search(
        r"(?:under|below|less than|max|<=?)\s*\$?\s*([\d,]+(?:\.\d{1,2})?)", text
    )
    if explicit:
        return _clamp(explicit.group(1)), 0.95
    bare = re.search(r"\$\s*([\d,]+(?:\.\d{1,2})?)", text)
    if bare:
        # A bare number is likelier a budget than a product code, but not certain.
        return _clamp(bare.group(1)), 0.7
    return None, 0.0


def _clamp(raw: str) -> Decimal | None:
    try:
        value = Decimal(raw.replace(",", ""))
    except Exception:
        return None
    if value <= 0 or value > MAX_PRICE_CEILING:
        return None
    return value


def validate_parsed(
    parsed: ParsedAlert,
    category_slugs: set[str] | frozenset[str] | None = None,
    attribute_slugs: set[str] | frozenset[str] | None = None,
    brand_slugs: set[str] | frozenset[str] | None = None,
) -> ParsedAlert:
    """Re-validate a client-supplied `parsed` before it is stored.

    The create route first persists newly proposed values, then passes the
    resulting live slug sets here. Anything still unknown is dropped rather
    than silently storing criteria that can never match.
    """
    if category_slugs is None:
        category_slugs = _CATEGORY_SLUGS
    if attribute_slugs is None:
        attribute_slugs = _ATTRIBUTE_SLUGS
    if brand_slugs is None:
        brand_slugs = _BRAND_SLUGS
    category = parsed.category if parsed.category in category_slugs else None
    attributes = [a for a in parsed.attributes if a in attribute_slugs]
    brand = parsed.brand if parsed.brand in brand_slugs else None
    max_price = parsed.max_price
    if max_price is not None and _clamp(max_price) is None:
        max_price = None
    return ParsedAlert(
        category=category,
        attributes=attributes,
        max_price=max_price,
        currency="USD",
        brand=brand,
    )
