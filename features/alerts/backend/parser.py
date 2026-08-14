"""Natural-language alert parsing — API spec §6.6.

The production parser is an LLM constrained to the taxonomy. This is the
deterministic stand-in behind the same interface (§7): keyword and pattern
rules over the seeded vocabulary.

The rule that matters is the same for both, and it is the reason parse and
create are separate endpoints: **the parser never invents an enum value.**
Every category, attribute and brand it emits is a slug that exists in the
taxonomy; anything it cannot resolve goes to `ambiguities` for the user to fix.
An invented slug would be accepted, stored, and then match nothing at all,
forever, with no error anywhere to explain why the alert never fired.
"""

from __future__ import annotations

import re
from decimal import Decimal

from features.alerts.backend.schemas import Ambiguity, ParsedAlert
from features.deals.backend.taxonomy import ATTRIBUTES, BRANDS, CATEGORIES

#: Words a user would actually type → the leaf slug they mean. Keyed on the
#: phrase because "tv" must not match inside "tvs" by accident of substring.
_CATEGORY_WORDS: dict[str, str] = {
    "tv": "electronics.tv", "tvs": "electronics.tv", "television": "electronics.tv",
    "oled tv": "electronics.tv", "laptop": "electronics.laptop",
    "laptops": "electronics.laptop", "notebook": "electronics.laptop",
    "macbook": "electronics.laptop", "headphone": "electronics.audio",
    "headphones": "electronics.audio", "earbuds": "electronics.audio",
    "speaker": "electronics.audio", "audio": "electronics.audio",
    "phone": "electronics.phone", "iphone": "electronics.phone",
    "smartphone": "electronics.phone", "watch": "electronics.wearable",
    "smartwatch": "electronics.wearable", "wearable": "electronics.wearable",
    "kitchen": "home.kitchen", "coffee": "home.kitchen", "kettle": "home.kitchen",
    "blender": "home.kitchen", "cookware": "home.kitchen",
    "furniture": "home.furniture", "desk": "home.furniture", "chair": "home.furniture",
    "vacuum": "home.appliance", "appliance": "home.appliance",
    "shoes": "apparel.shoes", "sneakers": "apparel.shoes", "trainers": "apparel.shoes",
    "boots": "apparel.shoes", "console": "gaming.console", "switch": "gaming.console",
    "playstation": "gaming.console", "xbox": "gaming.console",
    "keyboard": "gaming.pc", "mouse": "gaming.pc", "gpu": "gaming.pc",
    "game": "gaming.games", "games": "gaming.games",
    "tent": "outdoors.camping", "camping": "outdoors.camping",
    "backpack": "outdoors.camping", "treadmill": "outdoors.fitness",
    "fitness": "outdoors.fitness", "luggage": "travel.luggage",
    "suitcase": "travel.luggage", "carry-on": "travel.luggage",
    "stroller": "baby.gear", "drill": "tools.power", "tools": "tools.power",
    "skincare": "beauty.skincare", "tires": "auto.parts",
}

#: Phrasings that map onto an attribute slug the taxonomy already defines.
_ATTRIBUTE_WORDS: dict[str, str] = {
    "oled": "oled", "qled": "qled", "mini-led": "mini-led", "miniled": "mini-led",
    "4k": "4k", "8k": "8k", "55 inch": "55-inch", "55-inch": "55-inch",
    '55"': "55-inch", "65 inch": "65-inch", "65-inch": "65-inch", '65"': "65-inch",
    "75 inch": "75-inch", "75-inch": "75-inch", '75"': "75-inch",
    "120hz": "120hz-plus", "144hz": "120hz-plus", "240hz": "120hz-plus",
    "high refresh": "120hz-plus", "wireless": "wireless", "bluetooth": "bluetooth",
    "wifi 6": "wifi-6", "wifi-6": "wifi-6", "refurbished": "refurbished",
    "refurb": "refurbished", "open box": "open-box", "open-box": "open-box",
    "cordless": "cordless", "portable": "portable", "stackable": "stackable",
    "smart tv": "smart-tv", "smart-tv": "smart-tv",
}

#: Vague budget words. These become an ambiguity, never a silent number — a user
#: who typed "cheap" and got a $50 ceiling they never asked for would not know
#: why their alert stopped firing.
_VAGUE_PRICE = ("cheap", "budget", "affordable", "inexpensive", "under a lot")
#: Size words with no single answer in the taxonomy.
_VAGUE_SIZE = {"big": ["65-inch", "75-inch"], "large": ["65-inch", "75-inch"], "small": ["55-inch"]}

_CATEGORY_SLUGS = {c.slug for c in CATEGORIES}
_ATTRIBUTE_SLUGS = {a.slug for a in ATTRIBUTES}
_BRAND_SLUGS = {b.slug for b in BRANDS}

MAX_PRICE_CEILING = Decimal(100000)


def parse_alert(raw: str) -> tuple[ParsedAlert, dict[str, float], list[Ambiguity]]:
    """Interpret `raw` against the taxonomy.

    Returns the parsed alert, a per-field confidence map, and everything that
    could not be resolved.
    """
    text = raw.lower().strip()
    ambiguities: list[Ambiguity] = []

    category, category_confidence = _match_category(text)
    attributes = _match_attributes(text)
    brand = _match_brand(text)
    max_price, price_confidence = _match_price(text)

    if category is None and text:
        ambiguities.append(
            Ambiguity(
                token=raw.strip()[:60],
                reason="No category in our list matched this",
                suggestions=["Pick a category chip below"],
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
            a.endswith("-inch") for a in attributes
        ):
            ambiguities.append(
                Ambiguity(token=word, reason="Ambiguous size", suggestions=suggestions)
            )
            break

    parsed = ParsedAlert(
        category=category,
        attributes=attributes,
        max_price=f"{max_price:.2f}" if max_price is not None else None,
        currency="USD",
    )
    confidence = {
        "category": category_confidence,
        "attributes": 0.85 if attributes else 0.4,
        "max_price": price_confidence,
    }
    if brand:
        confidence["brand"] = 0.9
    return parsed, confidence, ambiguities


def _match_category(text: str) -> tuple[str | None, float]:
    # Longest phrase first, so "oled tv" beats "tv" and "open box" beats "box".
    for word in sorted(_CATEGORY_WORDS, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text):
            return _CATEGORY_WORDS[word], 0.92
    return None, 0.0


def _match_attributes(text: str) -> list[str]:
    found: list[str] = []
    for word in sorted(_ATTRIBUTE_WORDS, key=len, reverse=True):
        if word in text:
            slug = _ATTRIBUTE_WORDS[word]
            if slug not in found:
                found.append(slug)
    return found


def _match_brand(text: str) -> str | None:
    for slug in _BRAND_SLUGS:
        if re.search(rf"(?<!\w){re.escape(slug.replace('-', ' '))}(?!\w)", text):
            return slug
    return None


def _match_price(text: str) -> tuple[Decimal | None, float]:
    """`under $800`, `below 800`, `< 800`, or a bare `$800`."""
    explicit = re.search(r"(?:under|below|less than|max|<=?)\s*\$?\s*([\d,]+(?:\.\d{1,2})?)", text)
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


def validate_parsed(parsed: ParsedAlert) -> ParsedAlert:
    """Re-validate a client-supplied `parsed` before it is stored.

    The chips are editable, so this payload is user input on the way back in.
    Unknown slugs are dropped rather than rejected: the user edited a chip we
    offered, and failing the whole create over one stale slug is worse than
    saving the rest.
    """
    category = parsed.category if parsed.category in _CATEGORY_SLUGS else None
    attributes = [a for a in parsed.attributes if a in _ATTRIBUTE_SLUGS]
    max_price = parsed.max_price
    if max_price is not None and _clamp(max_price) is None:
        max_price = None
    return ParsedAlert(
        category=category, attributes=attributes, max_price=max_price, currency="USD"
    )
