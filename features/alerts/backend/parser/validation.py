"""Validation guard — API spec §6.6.

Never invents a slug. Invented values become null + ambiguity with suggestions.
Negative prices are rejected. Price always Decimal 2-decimal string.
Brand None → confidence 0.0, max_price None → 0.0.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Iterable

from features.alerts.backend.schemas import ParsedAlert
from features.deals.backend.taxonomy import ATTRIBUTES, BRANDS, CATEGORIES
from .taxonomy_loader import (
    _attribute_slugs,
    _brand_slugs,
    _category_slugs,
    suggest_similar,
)

MAX_PRICE_CEILING = Decimal(100000)

# Negative price patterns: "-5", "$-5", "-$20", "under $-100", "$ -5", etc.
_NEGATIVE_PRICE_RE = re.compile(r"-\s*\$?\s*\d|\\$\s*-\s*\d")


def _clamp_raw(raw: str) -> Decimal | None:
    try:
        value = Decimal(raw.replace(",", "").strip())
    except (InvalidOperation, AttributeError, ValueError):
        return None
    if value <= 0 or value > MAX_PRICE_CEILING:
        return None
    return value


def _normalize_price(value: str | None) -> str | None:
    """Normalize price to 2-decimal string, rejecting negatives."""
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    # Reject negative patterns before parsing
    if _NEGATIVE_PRICE_RE.search(value):
        return None
    # Strip $ and spaces, then parse
    cleaned = value.replace("$", "").replace(",", "").strip()
    try:
        dec = Decimal(cleaned)
    except (InvalidOperation, ValueError):
        return None
    if dec <= 0 or dec > MAX_PRICE_CEILING:
        return None
    quantized = dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{quantized:.2f}"


def validate_parsed(
    parsed: ParsedAlert,
    category_slugs: set[str] | frozenset[str] | None = None,
    attribute_slugs: set[str] | frozenset[str] | None = None,
    brand_slugs: set[str] | frozenset[str] | None = None,
) -> ParsedAlert:
    """Re-validate client-supplied parsed before storage.

    Drops unknown slugs rather than storing criteria that can never match.
    Brand None → handled via confidence in parse layer, but slug validated here.
    """
    if category_slugs is None:
        category_slugs = _category_slugs()
    if attribute_slugs is None:
        attribute_slugs = _attribute_slugs()
    if brand_slugs is None:
        brand_slugs = _brand_slugs()

    category = parsed.category if parsed.category in category_slugs else None
    attributes = [a for a in parsed.attributes if a in attribute_slugs]
    brand = parsed.brand if parsed.brand in brand_slugs else None
    max_price = _normalize_price(parsed.max_price)

    return ParsedAlert(
        category=category,
        attributes=attributes,
        max_price=max_price,
        currency="USD",
        brand=brand,
    )


def validate_with_suggestions(
    parsed: ParsedAlert,
    category_slugs: Iterable[str] | None = None,
    attribute_slugs: Iterable[str] | None = None,
    brand_slugs: Iterable[str] | None = None,
) -> tuple[ParsedAlert, list[dict]]:
    """Return validated parsed + list of ambiguity dicts for invented slugs."""
    if category_slugs is None:
        category_slugs = _category_slugs()
    if attribute_slugs is None:
        attribute_slugs = _attribute_slugs()
    if brand_slugs is None:
        brand_slugs = _brand_slugs()

    ambiguities: list[dict] = []

    if parsed.category and parsed.category not in category_slugs:
        suggestions = suggest_similar(parsed.category, category_slugs)
        ambiguities.append(
            {
                "field": "category",
                "snippet": parsed.category,
                "reason": f"Unknown category '{parsed.category}'",
                "suggestions": suggestions or ["Include a product category"],
            }
        )

    for attr in parsed.attributes:
        if attr not in attribute_slugs:
            suggestions = suggest_similar(attr, attribute_slugs)
            ambiguities.append(
                {
                    "field": "attributes",
                    "snippet": attr,
                    "reason": f"Unknown attribute '{attr}'",
                    "suggestions": suggestions,
                }
            )

    if parsed.brand and parsed.brand not in brand_slugs:
        suggestions = suggest_similar(parsed.brand, brand_slugs)
        ambiguities.append(
            {
                "field": "brand",
                "snippet": parsed.brand,
                "reason": f"Unknown brand '{parsed.brand}'",
                "suggestions": suggestions,
            }
        )

    if parsed.max_price and _normalize_price(parsed.max_price) is None:
        # Negative or invalid price
        ambiguities.append(
            {
                "field": "max_price",
                "snippet": parsed.max_price,
                "reason": "Invalid price — must be positive USD",
                "suggestions": ["Set a maximum price like $120"],
            }
        )

    validated = validate_parsed(
        parsed, set(category_slugs), set(attribute_slugs), set(brand_slugs)
    )
    return validated, ambiguities
