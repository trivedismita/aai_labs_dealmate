"""Taxonomy and merchants — API spec §6.2.

Enums are served as a fetchable list so no client hardcodes them: Smita's
onboarding chips, Katherine's filter chips, and URL validation all read from
here. Both responses are cacheable for an hour with an ETag; the taxonomy only
changes when the team agrees to change it.

These two endpoints serve the in-process seed
(`features/deals/backend/taxonomy.py`), which is the same data migration 0003
loads into the reference tables. Reading the seed keeps `GET /v1/taxonomy`
answerable with no database, which is what lets the frontends integrate on Day 3.
"""

from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Response

from features.deals.backend import taxonomy as seed
from features.deals.backend.schemas import (
    AttributeOut,
    BrandOut,
    CategoryOut,
    MerchantOut,
    MerchantsResponse,
    TaxonomyResponse,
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
        "The shared vocabulary every surface validates against. Cache for an hour "
        "and revalidate with the ETag; adding a value is non-breaking, removing "
        "or renaming one bumps `schema_version`."
    ),
)
def get_taxonomy(response: Response) -> TaxonomyResponse:
    payload = TaxonomyResponse(
        version=seed.TAXONOMY_VERSION,
        categories=[
            CategoryOut(slug=c.slug, label=c.label, parent=c.parent_slug) for c in seed.CATEGORIES
        ],
        attributes=[
            AttributeOut(slug=a.slug, label=a.label, group=a.group_name) for a in seed.ATTRIBUTES
        ],
        brands=[BrandOut(slug=b.slug, label=b.label) for b in seed.BRANDS],
    )
    response.headers["Cache-Control"] = CACHE_CONTROL
    response.headers["ETag"] = _etag(payload.model_dump(mode="json"))
    return payload


@router.get(
    "/merchants",
    response_model=MerchantsResponse,
    summary="Merchant allowlist",
    description=(
        "The stores we accept submissions from. `url_patterns` is withheld — it is "
        "server-side validation logic, not client data."
    ),
)
def get_merchants(response: Response) -> MerchantsResponse:
    payload = MerchantsResponse(
        version=seed.MERCHANT_ALLOWLIST_VERSION,
        merchants=[
            MerchantOut(
                id=m.id, name=m.name, domain=m.domain, trust_tier=m.trust_tier, enabled=True
            )
            for m in seed.MERCHANTS
        ],
    )
    response.headers["Cache-Control"] = CACHE_CONTROL
    response.headers["ETag"] = _etag(payload.model_dump(mode="json"))
    return payload
