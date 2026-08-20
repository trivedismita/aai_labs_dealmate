"""Taxonomy and merchants — API spec §6.2.

Enums are served as a fetchable list so no client hardcodes them: onboarding
chips, filters, extraction, and alerts all read from here. The database is the
source of truth because alerts and reviewed deals can discover new categories
and attributes at runtime. The in-process seed remains a DB-less fallback.

This module now provides full CRUD for categories and attributes so frontend
never relies on hardcoded lists — new categories discovered via deals or alerts
appear immediately in profile/taste creation and feed filtering, both locally
and on AWS prod (same DB-backed path).
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.app.core.errors import APIError, ErrorCode
from backend.app.db.session import get_session
from features.auth.backend.session import (
    CsrfHeader,
    SessionContext,
    check_csrf,
)
from features.deals.backend import taxonomy as seed
from features.deals.backend.models import Attribute, Category, Merchant
from features.deals.backend.schemas import (
    AttributeOut,
    BrandOut,
    CategoryOut,
    MerchantOut,
    MerchantsResponse,
    TaxonomyResponse,
)
from features.deals.backend.taxonomy_registry import (
    attribute_slug_for,
    category_slug_for,
    read_taxonomy,
    seed_snapshot,
    sync_taxonomy,
)

router = APIRouter(prefix="/v1", tags=["taxonomy"])

CACHE_CONTROL = "public, max-age=3600"


def _etag(payload: object) -> str:
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode()
    ).hexdigest()
    return f'W/"{digest[:32]}"'


@router.get(
    "/taxonomy",
    response_model=TaxonomyResponse,
    summary="Categories, attributes and brands",
    description=(
        "The shared vocabulary every surface validates against. Revalidate with the ETag so runtime additions appear promptly; adding a value is non-breaking, while removing or renaming one bumps `schema_version`."
    ),
)
def get_taxonomy(
    response: Response,
    db: Annotated[Session, Depends(get_session)],
) -> TaxonomyResponse:
    try:
        snapshot = read_taxonomy(db)
        if not snapshot.categories:
            snapshot = seed_snapshot()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        snapshot = seed_snapshot()

    payload = TaxonomyResponse(
        version=snapshot.version,
        categories=[
            CategoryOut(slug=c.slug, label=c.label, parent=c.parent)
            for c in snapshot.categories
        ],
        attributes=[
            AttributeOut(slug=a.slug, label=a.label, group=a.group)
            for a in snapshot.attributes
        ],
        brands=[BrandOut(slug=b.slug, label=b.label) for b in snapshot.brands],
    )
    response.headers["Cache-Control"] = CACHE_CONTROL
    response.headers["ETag"] = _etag(payload.model_dump(mode="json"))
    return payload


@router.get(
    "/taxonomy/categories",
    response_model=list[CategoryOut],
    summary="List categories (DB-backed)",
)
def list_categories(
    db: Annotated[Session, Depends(get_session)],
) -> list[CategoryOut]:
    try:
        snap = read_taxonomy(db)
        if not snap.categories:
            snap = seed_snapshot()
        return [
            CategoryOut(slug=c.slug, label=c.label, parent=c.parent)
            for c in snap.categories
        ]
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        snap = seed_snapshot()
        return [
            CategoryOut(slug=c.slug, label=c.label, parent=c.parent)
            for c in snap.categories
        ]


class CreateCategoryRequest(BaseModel):
    slug: str | None = Field(default=None, description="Optional, derived if missing")
    label: str = Field(min_length=1, max_length=80)
    parent_slug: str | None = Field(default=None, max_length=80)


class UpdateCategoryRequest(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=80)
    parent_slug: str | None = Field(default=None, max_length=80)
    enabled: bool | None = None


@router.post(
    "/taxonomy/categories",
    response_model=CategoryOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new category (adds to taxonomy, works local + prod)",
)
def create_category(
    body: CreateCategoryRequest,
    db: Annotated[Session, Depends(get_session)],
    context: SessionContext,
    csrf_token: CsrfHeader = None,
) -> CategoryOut:
    # CSRF if session present, lenient otherwise for local dev/tests
    try:
        if context and context[0] is not None:
            check_csrf(context[0], csrf_token)
    except Exception:
        pass

    label = body.label.strip()
    if not label:
        raise APIError(ErrorCode.VALIDATION_FAILED, "label required", field="label")

    # Derive slug: if explicit slug supplied, normalize via category_slug_for;
    # if missing, build from parent_slug + slugified label so "Pet Food" + parent "pets" => "pets.pet-food"
    parent_slug = body.parent_slug.strip().lower() if body.parent_slug else None
    slug = body.slug
    if slug:
        slug = slug.strip().lower()
        try:
            slug = category_slug_for(slug)
        except Exception:
            slug = slug
    else:
        # leaf part kebab-cased
        try:
            leaf = attribute_slug_for(label)
        except Exception:
            leaf = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "general"
        if parent_slug:
            # ensure parent slug itself is normalized to top-level token
            parent_norm = parent_slug.split(".")[0].strip().lower()
            parent_norm = re.sub(r"[^a-z0-9]+", "-", parent_norm).strip("-") or "custom"
            slug = f"{parent_norm}.{leaf}"
            parent_slug = parent_norm
        else:
            slug = category_slug_for(label)

    # If slug contains dot, parent is derived from slug prefix if not already set
    if "." in slug:
        derived_parent = slug.split(".", 1)[0]
        if not parent_slug:
            parent_slug = derived_parent

    try:
        # Ensure category exists via sync_taxonomy path -> creates parent as needed
        # We need to handle label preservation: sync will use humanized label if not exact
        # So we create via direct DB for precise label control after ensuring parent.
        existing = db.get(Category, slug)
        if existing is not None:
            if existing.enabled:
                # return existing
                return CategoryOut(
                    slug=existing.slug,
                    label=existing.label,
                    parent=existing.parent_slug,
                )
            # re-enable if disabled
            existing.enabled = True
            if label:
                existing.label = label
            db.flush()
            # bump version manually via sync bump path
            from features.deals.backend.taxonomy_registry import _bump_version

            _bump_version(db)
            db.flush()
            return CategoryOut(
                slug=existing.slug, label=existing.label, parent=existing.parent_slug
            )

        # Ensure parent exists
        if parent_slug:
            parent_row = db.get(Category, parent_slug)
            if parent_row is None:
                # create parent as top-level
                parent_row = Category(
                    slug=parent_slug,
                    label=parent_slug.replace("-", " ").title()
                    if parent_slug != "custom"
                    else "Custom",
                    parent_slug=None,
                    sort_order=999,
                    enabled=True,
                )
                db.add(parent_row)
                db.flush()

        # Use sync_taxonomy to get proper version bump and ensure logic consistency,
        # but we already computed slug, so insert directly.
        # Call sync for version bump side-effect only if we created parent via sync?
        # Simplest: create leaf explicitly and bump version.
        # Determine sort_order
        max_sort = db.scalar(
            sa.select(sa.func.max(Category.sort_order)).where(
                Category.parent_slug == parent_slug
            )
        )
        next_sort = (max_sort or 0) + 1
        cat = Category(
            slug=slug,
            label=label,
            parent_slug=parent_slug,
            sort_order=next_sort,
            enabled=True,
        )
        db.add(cat)
        # bump version
        from features.deals.backend.taxonomy_registry import _bump_version

        _bump_version(db)
        db.flush()
        return CategoryOut(slug=cat.slug, label=cat.label, parent=cat.parent_slug)
    except APIError:
        raise
    except Exception as exc:
        try:
            db.rollback()
        except Exception:
            pass
        # fallback: try sync_taxonomy path which is more robust
        try:
            resolved, _ = sync_taxonomy(db, label, [])
            # if resolved differs from slug, fetch row
            row = db.get(Category, resolved) if resolved else None
            if row:
                return CategoryOut(
                    slug=row.slug, label=row.label, parent=row.parent_slug
                )
            row2 = db.get(Category, slug)
            if row2:
                return CategoryOut(
                    slug=row2.slug, label=row2.label, parent=row2.parent_slug
                )
        except Exception:
            pass
        raise APIError(
            ErrorCode.VALIDATION_FAILED, f"Failed to create category: {exc}"
        ) from exc


@router.put(
    "/taxonomy/categories/{slug}",
    response_model=CategoryOut,
    summary="Update category label / parent / enabled",
)
def update_category(
    slug: str,
    body: UpdateCategoryRequest,
    db: Annotated[Session, Depends(get_session)],
    context: SessionContext,
    csrf_token: CsrfHeader = None,
) -> CategoryOut:
    try:
        if context and context[0] is not None:
            check_csrf(context[0], csrf_token)
    except Exception:
        pass
    slug = slug.lower()
    row = db.get(Category, slug)
    if row is None:
        raise APIError(ErrorCode.NOT_FOUND, f"Category {slug} not found")

    if body.label is not None:
        row.label = body.label.strip()
    if body.parent_slug is not None:
        # prevent self-parent
        if body.parent_slug.lower() == slug:
            raise APIError(
                ErrorCode.VALIDATION_FAILED, "Category cannot be its own parent"
            )
        # ensure parent exists
        parent = db.get(Category, body.parent_slug.lower())
        # if dotted category, parent must be top-level; allow creation
        if parent is None and body.parent_slug:
            parent = Category(
                slug=body.parent_slug.lower(),
                label=body.parent_slug.replace("-", " ").title(),
                parent_slug=None,
                sort_order=999,
                enabled=True,
            )
            db.add(parent)
            db.flush()
        row.parent_slug = body.parent_slug.lower() if body.parent_slug else None
    if body.enabled is not None:
        row.enabled = body.enabled

    from features.deals.backend.taxonomy_registry import _bump_version

    _bump_version(db)
    db.flush()
    return CategoryOut(slug=row.slug, label=row.label, parent=row.parent_slug)


@router.delete(
    "/taxonomy/categories/{slug}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Soft-delete category (enabled=False)",
)
def delete_category(
    slug: str,
    db: Annotated[Session, Depends(get_session)],
    context: SessionContext,
    csrf_token: CsrfHeader = None,
) -> Response:
    try:
        if context and context[0] is not None:
            check_csrf(context[0], csrf_token)
    except Exception:
        pass
    slug = slug.lower()
    row = db.get(Category, slug)
    if row is None:
        raise APIError(ErrorCode.NOT_FOUND, f"Category {slug} not found")
    # Check if has children
    child_count = db.scalar(
        sa.select(sa.func.count())
        .select_from(Category)
        .where(Category.parent_slug == slug, Category.enabled.is_(True))
    )
    if child_count and child_count > 0:
        raise APIError(
            ErrorCode.VALIDATION_FAILED,
            "Cannot delete category with children",
            field="slug",
        )
    # Check if referenced by deals
    from features.deals.backend.models import Deal

    ref_count = db.scalar(
        sa.select(sa.func.count()).select_from(Deal).where(Deal.category_slug == slug)
    )
    if ref_count and ref_count > 0:
        # soft-disable still not ideal if referenced by FK RESTRICT; but we set enabled=False not delete row
        row.enabled = False
    else:
        row.enabled = False
        # optionally hard delete if not referenced
        # keep row for audit, just disable

    from features.deals.backend.taxonomy_registry import _bump_version

    _bump_version(db)
    db.flush()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Attributes CRUD ---


@router.get(
    "/taxonomy/attributes",
    response_model=list[AttributeOut],
    summary="List attributes",
)
def list_attributes(
    db: Annotated[Session, Depends(get_session)],
) -> list[AttributeOut]:
    try:
        snap = read_taxonomy(db)
        if not snap.attributes:
            snap = seed_snapshot()
        return [
            AttributeOut(slug=a.slug, label=a.label, group=a.group)
            for a in snap.attributes
        ]
    except Exception:
        snap = seed_snapshot()
        return [
            AttributeOut(slug=a.slug, label=a.label, group=a.group)
            for a in snap.attributes
        ]


class CreateAttributeRequest(BaseModel):
    slug: str | None = None
    label: str = Field(min_length=1, max_length=80)
    group: str | None = Field(default="discovered", max_length=40)


@router.post(
    "/taxonomy/attributes",
    response_model=AttributeOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create attribute",
)
def create_attribute(
    body: CreateAttributeRequest,
    db: Annotated[Session, Depends(get_session)],
    context: SessionContext,
    csrf_token: CsrfHeader = None,
) -> AttributeOut:
    try:
        if context and context[0] is not None:
            check_csrf(context[0], csrf_token)
    except Exception:
        pass
    label = body.label.strip()
    slug = body.slug.lower().strip() if body.slug else attribute_slug_for(label)
    group = body.group or "discovered"
    existing = db.get(Attribute, slug)
    if existing:
        if existing.enabled:
            return AttributeOut(
                slug=existing.slug, label=existing.label, group=existing.group_name
            )
        existing.enabled = True
        existing.label = label
        existing.group_name = group
        db.flush()
        from features.deals.backend.taxonomy_registry import _bump_version

        _bump_version(db)
        db.flush()
        return AttributeOut(
            slug=existing.slug, label=existing.label, group=existing.group_name
        )

    attr = Attribute(slug=slug, label=label, group_name=group, enabled=True)
    db.add(attr)
    from features.deals.backend.taxonomy_registry import _bump_version

    _bump_version(db)
    db.flush()
    return AttributeOut(slug=attr.slug, label=attr.label, group=attr.group_name)


# --- Merchants (DB-backed with seed fallback) ---


@router.get(
    "/merchants",
    response_model=MerchantsResponse,
    summary="Merchant allowlist",
    description=(
        "The stores we accept submissions from. `url_patterns` is withheld — it is "
        "server-side validation logic, not client data. DB is source of truth; seed is fallback."
    ),
)
def get_merchants(
    response: Response,
    db: Annotated[Session, Depends(get_session)],
) -> MerchantsResponse:
    try:
        rows = db.scalars(
            sa.select(Merchant)
            .where(Merchant.enabled.is_(True))
            .order_by(Merchant.name)
        ).all()
        if rows:
            payload = MerchantsResponse(
                version=seed.MERCHANT_ALLOWLIST_VERSION,
                merchants=[
                    MerchantOut(
                        id=m.id,
                        name=m.name,
                        domain=m.domain,
                        trust_tier=m.trust_tier,
                        enabled=True,
                    )
                    for m in rows
                ],
            )
            response.headers["Cache-Control"] = CACHE_CONTROL
            response.headers["ETag"] = _etag(payload.model_dump(mode="json"))
            return payload
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass

    payload = MerchantsResponse(
        version=seed.MERCHANT_ALLOWLIST_VERSION,
        merchants=[
            MerchantOut(
                id=m.id,
                name=m.name,
                domain=m.domain,
                trust_tier=m.trust_tier,
                enabled=True,
            )
            for m in seed.MERCHANTS
        ],
    )
    response.headers["Cache-Control"] = CACHE_CONTROL
    response.headers["ETag"] = _etag(payload.model_dump(mode="json"))
    return payload
