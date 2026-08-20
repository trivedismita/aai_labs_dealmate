"""Database-backed taxonomy discovery and synchronization.

The seed in :mod:`features.deals.backend.taxonomy` is the bootstrap vocabulary,
not the permanent ceiling. Alerts, extraction, and human deal corrections can
discover categories and attributes after deployment; this module normalizes
those values, persists them in the shared lookup tables, and bumps the taxonomy
version so every consumer sees one consistent vocabulary.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

import sqlalchemy as sa
from sqlalchemy.orm import Session

import features.deals.backend.taxonomy as seed
from features.deals.backend.models import Attribute, Brand, Category, TaxonomyVersion

CUSTOM_CATEGORY_PARENT = "custom"
CUSTOM_ATTRIBUTE_GROUP = "discovered"
MAX_TAXONOMY_VALUE_LENGTH = 80

_VALID_CATEGORY_SLUG = re.compile(r"^[a-z0-9]+(?:\.[a-z0-9-]+)?$")
_VALID_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


@dataclass(frozen=True)
class CategoryValue:
    slug: str
    label: str
    parent: str | None


@dataclass(frozen=True)
class AttributeValue:
    slug: str
    label: str
    group: str


@dataclass(frozen=True)
class BrandValue:
    slug: str
    label: str


@dataclass(frozen=True)
class TaxonomySnapshot:
    version: int
    categories: list[CategoryValue]
    attributes: list[AttributeValue]
    brands: list[BrandValue]


def seed_snapshot() -> TaxonomySnapshot:
    """Return the bootstrap taxonomy for DB-less contract/test operation."""
    return TaxonomySnapshot(
        version=seed.TAXONOMY_VERSION,
        categories=[
            CategoryValue(c.slug, c.label, c.parent_slug) for c in seed.CATEGORIES
        ],
        attributes=[
            AttributeValue(a.slug, a.label, a.group_name) for a in seed.ATTRIBUTES
        ],
        brands=[BrandValue(b.slug, b.label) for b in seed.BRANDS],
    )


def read_taxonomy(db: Session) -> TaxonomySnapshot:
    """Read the enabled, persisted taxonomy in display order."""
    categories = db.scalars(
        sa.select(Category)
        .where(Category.enabled.is_(True))
        .order_by(
            Category.parent_slug.nullsfirst(),
            Category.sort_order,
            Category.label,
        )
    ).all()
    attributes = db.scalars(
        sa.select(Attribute)
        .where(Attribute.enabled.is_(True))
        .order_by(Attribute.group_name, Attribute.label)
    ).all()
    brands = db.scalars(
        sa.select(Brand).where(Brand.enabled.is_(True)).order_by(Brand.label)
    ).all()
    version_row = db.get(TaxonomyVersion, 1)
    version = version_row.version if version_row else seed.TAXONOMY_VERSION
    return TaxonomySnapshot(
        version=version,
        categories=[
            CategoryValue(c.slug, c.label, c.parent_slug) for c in categories
        ],
        attributes=[
            AttributeValue(a.slug, a.label, a.group_name) for a in attributes
        ],
        brands=[BrandValue(b.slug, b.label) for b in brands],
    )


def sync_taxonomy(
    db: Session,
    category: str | None = None,
    attributes: Iterable[str] | None = None,
) -> tuple[str | None, list[str]]:
    """Resolve and persist a category plus attributes, returning canonical slugs.

    Unknown undotted categories are placed below the stable ``custom`` parent,
    e.g. ``Books`` becomes ``custom.books``. Explicit two-level values such as
    ``pets.food`` retain their requested hierarchy. Attributes are normalized to
    kebab-case and grouped as ``discovered``.
    """
    category_rows = list(
        db.scalars(sa.select(Category).where(Category.enabled.is_(True))).all()
    )
    attribute_rows = list(
        db.scalars(sa.select(Attribute).where(Attribute.enabled.is_(True))).all()
    )
    changed = False
    resolved_category: str | None = None
    if category is not None:
        resolved_category, category_changed = _ensure_category(
            db, category_rows, category
        )
        changed = changed or category_changed
    resolved_attributes: list[str] = []
    for raw_attribute in attributes or []:
        slug, attribute_changed = _ensure_attribute(
            db, attribute_rows, raw_attribute
        )
        if slug not in resolved_attributes:
            resolved_attributes.append(slug)
        changed = changed or attribute_changed
    if changed:
        _bump_version(db)
        db.flush()
    return resolved_category, resolved_attributes


def category_slug_for(value: str) -> str:
    """Return the canonical slug a new category value would receive."""
    raw = _clean_value(value)
    lowered = raw.lower()
    if _VALID_CATEGORY_SLUG.fullmatch(lowered) and "." in lowered:
        return lowered
    if _VALID_SLUG.fullmatch(lowered) and "." not in lowered:
        leaf = lowered
    else:
        leaf = _slugify(raw)
    return f"{CUSTOM_CATEGORY_PARENT}.{leaf}"


def attribute_slug_for(value: str) -> str:
    """Return the canonical slug a new attribute value would receive."""
    raw = _clean_value(value)
    lowered = raw.lower()
    if _VALID_SLUG.fullmatch(lowered):
        return lowered
    return _slugify(raw)


def _ensure_category(
    db: Session, rows: list[Category], raw_value: str
) -> tuple[str, bool]:
    raw = _clean_value(raw_value)
    lookup = raw.casefold()
    leaf_rows = [row for row in rows if row.parent_slug is not None]
    for row in leaf_rows:
        if row.slug.casefold() == lookup or row.label.casefold() == lookup:
            return row.slug, False
    normalized_leaf = _slugify(raw)
    matching_leaf_parts = [
        row for row in leaf_rows if row.slug.rsplit(".", 1)[-1] == normalized_leaf
    ]
    if len(matching_leaf_parts) == 1:
        return matching_leaf_parts[0].slug, False
    lowered = raw.lower()
    if _VALID_CATEGORY_SLUG.fullmatch(lowered) and "." in lowered:
        parent_slug, leaf_part = lowered.split(".", 1)
        category_slug = lowered
    else:
        top_level = next(
            (
                row
                for row in rows
                if row.parent_slug is None
                and (row.slug.casefold() == lookup or row.label.casefold() == lookup)
            ),
            None,
        )
        if top_level is not None:
            parent_slug = top_level.slug
            leaf_part = "general"
            category_slug = f"{parent_slug}.{leaf_part}"
        else:
            parent_slug = CUSTOM_CATEGORY_PARENT
            leaf_part = normalized_leaf
            category_slug = f"{parent_slug}.{leaf_part}"
    for row in leaf_rows:
        if row.slug == category_slug:
            return row.slug, False
    parent = next((r for r in rows if r.slug == parent_slug), None)
    if parent is None:
        parent = Category(
            slug=parent_slug,
            label="Custom" if parent_slug == CUSTOM_CATEGORY_PARENT else _humanize(parent_slug),
            parent_slug=None,
            sort_order=_next_sort_order(rows, None),
            enabled=True,
        )
        db.add(parent)
        rows.append(parent)
    label = _category_label(raw, leaf_part)
    leaf = Category(
        slug=category_slug,
        label=label,
        parent_slug=parent_slug,
        sort_order=_next_sort_order(rows, parent_slug),
        enabled=True,
    )
    db.add(leaf)
    rows.append(leaf)
    return category_slug, True


def _ensure_attribute(
    db: Session, rows: list[Attribute], raw_value: str
) -> tuple[str, bool]:
    raw = _clean_value(raw_value)
    lookup = raw.casefold()
    for row in rows:
        if row.slug.casefold() == lookup or row.label.casefold() == lookup:
            return row.slug, False
    slug = attribute_slug_for(raw)
    for row in rows:
        if row.slug == slug:
            return row.slug, False
    attribute = Attribute(
        slug=slug,
        label=_display_label(raw, slug),
        group_name=CUSTOM_ATTRIBUTE_GROUP,
        enabled=True,
    )
    db.add(attribute)
    rows.append(attribute)
    return slug, True


def _bump_version(db: Session) -> None:
    row = db.get(TaxonomyVersion, 1)
    now = datetime.now(timezone.utc)
    if row is None:
        db.add(
            TaxonomyVersion(id=1, version=seed.TAXONOMY_VERSION + 1, updated_at=now)
        )
        return
    row.version = (row.version or seed.TAXONOMY_VERSION) + 1
    row.updated_at = now


def _next_sort_order(rows: list[Category], parent_slug: str | None) -> int:
    siblings = [r.sort_order for r in rows if r.parent_slug == parent_slug]
    return max(siblings, default=-1) + 1


def _clean_value(value: str) -> str:
    cleaned = " ".join(str(value).strip().split())[:MAX_TAXONOMY_VALUE_LENGTH]
    if not cleaned:
        raise ValueError("Taxonomy values cannot be empty")
    return cleaned


def _slugify(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value.lower()).strip("-")
    slug = slug[:MAX_TAXONOMY_VALUE_LENGTH].rstrip("-")
    if not slug:
        raise ValueError(f"Could not create a taxonomy slug from {value!r}")
    return slug


def _category_label(raw: str, leaf_part: str) -> str:
    if "." in raw and _VALID_CATEGORY_SLUG.fullmatch(raw.lower()):
        return _humanize(leaf_part)
    return _display_label(raw, leaf_part)


def _display_label(raw: str, slug: str) -> str:
    if raw.lower() == slug:
        return _humanize(slug)
    if _VALID_SLUG.fullmatch(raw.lower()):
        return _humanize(slug)
    return raw[:MAX_TAXONOMY_VALUE_LENGTH]


def _humanize(slug: str) -> str:
    return slug.replace("-", " ").strip().title()
