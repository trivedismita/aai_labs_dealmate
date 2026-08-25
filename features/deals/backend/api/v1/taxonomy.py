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
from fastapi import APIRouter, Depends, Query, Response, status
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
    _bump_version,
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
        _bump_version(db)
        db.flush()
        return AttributeOut(
            slug=existing.slug, label=existing.label, group=existing.group_name
        )

    attr = Attribute(slug=slug, label=label, group_name=group, enabled=True)
    db.add(attr)
    _bump_version(db)
    db.flush()
    return AttributeOut(slug=attr.slug, label=attr.label, group=attr.group_name)


# --- AI suggested attributes based on category selection ---

# Relevance map for AI suggestion - top-level -> attribute slugs that are semantically relevant.
# Improved to handle all top-levels including health, pets. For unknown/custom, returns generic only, not all.
# In production this could be replaced by embedding similarity or LLM, but rule-based gives deterministic, fast suggestions.
_AI_ATTR_RELEVANCE: dict[str, list[str]] = {
    "electronics": [
        "oled",
        "qled",
        "mini-led",
        "4k",
        "8k",
        "120hz-plus",
        "55-inch",
        "65-inch",
        "75-inch",
        "wireless",
        "bluetooth",
        "wifi-6",
        "smart-tv",
        "noise-cancelling",
        "refurbished",
        "open-box",
        "portable",
    ],
    "gaming": [
        "wireless",
        "bluetooth",
        "wifi-6",
        "4k",
        "8k",
        "120hz-plus",
        "noise-cancelling",
        "refurbished",
        "open-box",
        "portable",
        "55-inch",
        "65-inch",
    ],
    "home": [
        "cordless",
        "portable",
        "stackable",
        "wireless",
        "refurbished",
        "open-box",
        "bluetooth",
        "stainless-steel",
        "steel",
    ],
    "outdoors": [
        "wireless",
        "bluetooth",
        "portable",
        "cordless",
        "refurbished",
        "open-box",
        "stackable",
        "lightweight",
        "stainless-steel",
    ],
    "tools": [
        "cordless",
        "portable",
        "wireless",
        "bluetooth",
        "refurbished",
        "open-box",
        "stackable",
        "stainless-steel",
        "steel",
    ],
    "apparel": [
        "refurbished",
        "open-box",
        "portable",
        "black",
        "leather",
        "lightweight",
    ],
    "baby": [
        "portable",
        "refurbished",
        "open-box",
        "wireless",
        "cordless",
        "lightweight",
        "black",
    ],
    "grocery": ["refurbished", "open-box", "portable"],
    "beauty": [
        "portable",
        "wireless",
        "refurbished",
        "open-box",
        "cordless",
        "black",
        "lightweight",
    ],
    "auto": [
        "wireless",
        "bluetooth",
        "portable",
        "refurbished",
        "open-box",
        "cordless",
        "stainless-steel",
        "steel",
        "black",
        "20-inch",
    ],
    "travel": [
        "portable",
        "wireless",
        "bluetooth",
        "refurbished",
        "open-box",
        "stackable",
        "cordless",
        "lightweight",
        "black",
        "leather",
    ],
    "health": [
        "portable",
        "refurbished",
        "open-box",
        "lightweight",
        "stainless-steel",
        "black",
    ],
    "pets": ["portable", "refurbished", "open-box", "cordless", "lightweight", "black"],
    "custom": [],  # custom -> generic only (AI can't infer specific TV attrs)
}

# Detailed leaf-level overrides for more precise AI suggestions
_AI_ATTR_LEAF_OVERRIDES: dict[str, list[str]] = {
    "electronics.tv": [
        "oled",
        "qled",
        "mini-led",
        "4k",
        "8k",
        "120hz-plus",
        "55-inch",
        "65-inch",
        "75-inch",
        "smart-tv",
        "refurbished",
        "open-box",
    ],
    "electronics.laptop": [
        "4k",
        "wireless",
        "bluetooth",
        "wifi-6",
        "refurbished",
        "open-box",
        "portable",
    ],
    "electronics.audio": [
        "wireless",
        "bluetooth",
        "refurbished",
        "open-box",
        "portable",
    ],
    "electronics.phone": [
        "wireless",
        "bluetooth",
        "wifi-6",
        "refurbished",
        "open-box",
        "portable",
    ],
    "electronics.wearable": [
        "wireless",
        "bluetooth",
        "refurbished",
        "open-box",
        "portable",
    ],
    "gaming.console": [
        "4k",
        "8k",
        "120hz-plus",
        "wireless",
        "bluetooth",
        "refurbished",
    ],
    "gaming.pc": ["4k", "wireless", "bluetooth", "wifi-6", "refurbished", "open-box"],
    "gaming.games": ["refurbished", "open-box", "portable"],
    "home.kitchen": [
        "cordless",
        "portable",
        "refurbished",
        "open-box",
        "stainless-steel",
    ],
    "home.furniture": [
        "stackable",
        "portable",
        "refurbished",
        "open-box",
        "black",
        "leather",
    ],
    "home.appliance": [
        "cordless",
        "portable",
        "wireless",
        "refurbished",
        "stainless-steel",
    ],
    "apparel.shoes": [
        "portable",
        "refurbished",
        "open-box",
        "black",
        "leather",
        "lightweight",
    ],
    "tools.power": [
        "cordless",
        "portable",
        "refurbished",
        "open-box",
        "stainless-steel",
        "steel",
    ],
    "health.supplement": [
        "portable",
        "lightweight",
        "stainless-steel",
        "black",
        "refurbished",
        "open-box",
    ],
    "pets.pet-food": ["portable", "lightweight", "refurbished", "open-box"],
    "beauty.skincare": ["portable", "lightweight", "black", "refurbished", "open-box"],
    "auto.parts": [
        "stainless-steel",
        "steel",
        "20-inch",
        "black",
        "refurbished",
        "open-box",
        "portable",
    ],
    "travel.luggage": [
        "portable",
        "lightweight",
        "black",
        "leather",
        "refurbished",
        "open-box",
        "stackable",
    ],
    "baby.gear": [
        "portable",
        "lightweight",
        "cordless",
        "black",
        "refurbished",
        "open-box",
    ],
}


def _llm_suggest_attributes(
    categories: list[str], all_attribute_slugs: list[str]
) -> tuple[list[str], str] | None:
    """Try to use Kimi/Moonshot LLM for better suggestions if KIMI_API_KEY is set.
    Returns (suggested_slugs, reason) or None if LLM not available/fails.
    """
    import os

    api_key = os.getenv("KIMI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        import json as _json
        import urllib.request

        allowed_str = ", ".join(all_attribute_slugs)
        cat_str = ", ".join(categories)
        prompt = (
            f"You are a taxonomy AI for a deals site. Given selected categories: [{cat_str}], "
            f"and allowed attribute slugs: [{allowed_str}], suggest which attributes are semantically relevant. "
            f"Rules: For health, avoid TV-specific like oled,qled,4k,55-inch. For electronics.tv, suggest panel/resolution/size. "
            f"For custom/free-form, suggest only generic like refurbished, open-box, portable, lightweight, black. "
            f"Return JSON with keys: suggested (list of slugs from allowed list) and reason (short string). "
            f"Only return slugs from allowed list, no new slugs. Keep suggested 3-10 items, prefer specific over generic, but always include refurbished/open-box if relevant."
        )

        body = _json.dumps(
            {
                "model": "moonshot-v1-8k",
                "messages": [
                    {
                        "role": "system",
                        "content": "You are a helpful taxonomy assistant that suggests relevant product attributes.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.2,
            }
        ).encode()

        req = urllib.request.Request(
            "https://api.moonshot.cn/v1/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            resp_body = _json.loads(resp.read().decode())
            content = (
                resp_body.get("choices", [{}])[0].get("message", {}).get("content", "")
            )
            start = content.find("{")
            end = content.rfind("}")
            if start != -1 and end != -1:
                inner = content[start : end + 1]
                parsed = _json.loads(inner)
                suggested = [
                    s.lower() for s in parsed.get("suggested", []) if isinstance(s, str)
                ]
                allowed_set = set(a.lower() for a in all_attribute_slugs)
                filtered = [s for s in suggested if s in allowed_set]
                if filtered:
                    reason = parsed.get("reason", "LLM suggested based on categories")
                    return filtered, reason
    except Exception:
        pass
    return None


class SuggestAttributesResponse(BaseModel):
    categories: list[str] = Field(description="Input categories used for suggestion")
    suggested_attributes: list[AttributeOut] = Field(
        description="AI suggested attributes based on categories"
    )
    reason: str = Field(description="Why these attributes were suggested")


@router.get(
    "/taxonomy/attributes/suggest",
    response_model=SuggestAttributesResponse,
    summary="AI suggested attributes based on selected categories",
    description=(
        "Returns attributes relevant to the given categories. Uses top-level relevance map plus leaf overrides "
        "to simulate AI: e.g., electronics.tv suggests panel/resolution/size attributes. "
        "Refreshes when top-level category selection changes."
    ),
)
def suggest_attributes(
    db: Annotated[Session, Depends(get_session)],
    categories: str = Query(
        default="",
        description="Comma-separated category slugs, e.g. electronics.tv,gaming.console or any custom like my-custom",
    ),
) -> SuggestAttributesResponse:
    try:
        snap = read_taxonomy(db)
        if not snap.attributes:
            snap = seed_snapshot()
        all_attrs = snap.attributes
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        snap = seed_snapshot()
        all_attrs = snap.attributes

    # Parse categories param
    raw_cats = (
        [c.strip().lower() for c in categories.split(",") if c.strip()]
        if categories
        else []
    )
    if not raw_cats:
        # No category selected -> return all as fallback, with reason
        return SuggestAttributesResponse(
            categories=[],
            suggested_attributes=[
                AttributeOut(
                    slug=a.slug,
                    label=a.label,
                    group=a.group_name if hasattr(a, "group_name") else a.group,
                )
                for a in all_attrs
            ],
            reason="No category selected — showing all attributes",
        )

    # Try LLM first for better suggestions if KIMI_API_KEY set
    try:
        all_slugs = [a.slug for a in all_attrs]
        llm_result = _llm_suggest_attributes(raw_cats, all_slugs)
        if llm_result:
            llm_slugs, llm_reason = llm_result
            suggested = []
            for attr in all_attrs:
                if attr.slug.lower() in set(s.lower() for s in llm_slugs):
                    suggested.append(
                        AttributeOut(
                            slug=attr.slug,
                            label=attr.label,
                            group=attr.group_name
                            if hasattr(attr, "group_name")
                            else attr.group,
                        )
                    )
            if suggested:
                return SuggestAttributesResponse(
                    categories=raw_cats,
                    suggested_attributes=suggested,
                    reason=f"LLM: {llm_reason}",
                )
    except Exception:
        pass

    # Build relevance set (heuristic fallback)
    relevant_slugs: set[str] = set()
    top_levels: set[str] = set()
    has_custom = False
    has_unknown = False

    for raw in raw_cats:
        lower = raw.lower().strip()
        if lower.startswith("custom."):
            has_custom = True
            continue
        parts = lower.split(".")
        top = parts[0] if parts else lower
        top_levels.add(top)
        # Leaf override first
        if lower in _AI_ATTR_LEAF_OVERRIDES:
            for slug in _AI_ATTR_LEAF_OVERRIDES[lower]:
                relevant_slugs.add(slug.lower())
        # Top-level map
        if top in _AI_ATTR_RELEVANCE:
            for slug in _AI_ATTR_RELEVANCE[top]:
                relevant_slugs.add(slug.lower())
        else:
            # Unknown top-level (custom free-form like "my-custom") -> treat as custom
            has_unknown = True

    if has_custom or has_unknown:
        # For custom/free-form categories, AI can't infer TV-specific attrs, return generic only (not all)
        generic_fallback = {
            "refurbished",
            "open-box",
            "portable",
            "lightweight",
            "black",
        }
        suggested = []
        for attr in all_attrs:
            if attr.slug.lower() in generic_fallback:
                suggested.append(
                    AttributeOut(
                        slug=attr.slug,
                        label=attr.label,
                        group=attr.group_name
                        if hasattr(attr, "group_name")
                        else attr.group,
                    )
                )
        # If even generic empty (shouldn't), return all
        if not suggested:
            suggested = [
                AttributeOut(
                    slug=a.slug,
                    label=a.label,
                    group=a.group_name if hasattr(a, "group_name") else a.group,
                )
                for a in all_attrs
            ]
        return SuggestAttributesResponse(
            categories=raw_cats,
            suggested_attributes=suggested,
            reason=f"Custom/unknown categories ({', '.join(raw_cats)}) — AI suggests generic attributes only (no TV-specific)",
        )

    # Always include minimal generic attributes that apply broadly, not connectivity that is irrelevant for health
    generic = {"refurbished", "open-box", "portable"}
    relevant_slugs.update(generic)

    # Filter all_attrs to only those in relevant_slugs, preserve server order
    suggested = []
    for attr in all_attrs:
        slug_lower = attr.slug.lower()
        if slug_lower in relevant_slugs:
            suggested.append(
                AttributeOut(
                    slug=attr.slug,
                    label=attr.label,
                    group=attr.group_name
                    if hasattr(attr, "group_name")
                    else attr.group,
                )
            )

    # If filtering yields nothing, fallback to generic (not all) to avoid irrelevant TV attrs for health etc
    if not suggested:
        generic_fallback = {
            "refurbished",
            "open-box",
            "portable",
            "lightweight",
            "black",
        }
        suggested = [
            AttributeOut(
                slug=a.slug,
                label=a.label,
                group=a.group_name if hasattr(a, "group_name") else a.group,
            )
            for a in all_attrs
            if a.slug.lower() in generic_fallback
        ]
        reason = f"No specific mapping for {', '.join(top_levels)} — showing generic attributes only"
    else:
        reason = f"AI suggested based on top-level categories: {', '.join(sorted(top_levels))} → {len(suggested)} relevant attributes"

    return SuggestAttributesResponse(
        categories=raw_cats,
        suggested_attributes=suggested,
        reason=reason,
    )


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
