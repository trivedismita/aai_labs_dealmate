"""Taxonomy loader — cached sets + fuzzy suggestions for validation.

Loads leaf categories, attributes, brands as frozensets for fast membership
checks. When a slug is not found, `suggest_similar` returns difflib close
matches to help the user correct a typo rather than silently storing a
criterion that never matches.
"""

from __future__ import annotations

import difflib
import functools
from typing import Iterable

from features.deals.backend.taxonomy import ATTRIBUTES, BRANDS, CATEGORIES


@functools.lru_cache(maxsize=1)
def _category_slugs() -> frozenset[str]:
    return frozenset(c.slug for c in CATEGORIES)


@functools.lru_cache(maxsize=1)
def _attribute_slugs() -> frozenset[str]:
    return frozenset(a.slug for a in ATTRIBUTES)


@functools.lru_cache(maxsize=1)
def _brand_slugs() -> frozenset[str]:
    return frozenset(b.slug for b in BRANDS)


def is_valid_category(slug: str) -> bool:
    return slug in _category_slugs()


def is_valid_attribute(slug: str) -> bool:
    return slug in _attribute_slugs()


def is_valid_brand(slug: str) -> bool:
    return slug in _brand_slugs()


def suggest_similar(
    invalid_slug: str, valid_slugs: Iterable[str], n: int = 3, cutoff: float = 0.6
) -> list[str]:
    """Return up to n close matches for an invalid slug."""
    return difflib.get_close_matches(
        invalid_slug, list(valid_slugs), n=n, cutoff=cutoff
    )
