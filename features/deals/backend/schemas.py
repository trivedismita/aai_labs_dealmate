"""Canonical deal JSON v1 — API spec §3, plus the §6.3 request/response bodies.

This module is the one contract between ingestion, extraction, correction, feed
and alerts. Other features import `CanonicalDeal` and its parts rather than
redeclaring the deal shape; that is the whole point of §3.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.core.wire import Confidence, DecimalStr, Sha256Hex, Timestamp
from backend.app.db.enums import (
    AvailabilityKind,
    DealStatus,
    EvidenceSource,
    ShippingKind,
    SourceType,
    TrustTier,
)
from features.deals.backend.taxonomy import MAX_ATTRIBUTES_PER_DEAL

SCHEMA_VERSION = 1


# --------------------------------------------------------------------------- #
# §3.7 Confidence and evidence
# --------------------------------------------------------------------------- #


class Evidence(BaseModel):
    """The source text span a field was extracted from. Required so the
    correction UI can show *why* a low-confidence field is flagged (§8.2)."""

    source: EvidenceSource
    snippet: str
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)


# --------------------------------------------------------------------------- #
# §3.2 Field reference
# --------------------------------------------------------------------------- #


class DealSource(BaseModel):
    type: SourceType
    feed_id: str | None = Field(default=None, description="Required when type=rss")
    guid: str | None = Field(default=None, description="RSS <guid> when present")
    submitted_by_user_id: uuid.UUID | None = Field(
        default=None, description="Required when type=user_submit"
    )
    discovered_at: Timestamp
    fetched_at: Timestamp | None = None


class DealMerchant(BaseModel):
    """Joined from the `merchants` table at read time, not stored on the deal row."""

    id: str
    name: str
    domain: str
    trust_tier: TrustTier


class DealPrice(BaseModel):
    current: DecimalStr
    currency: str = Field(default="USD", description="ISO-4217. MVP validates USD only.")
    list: DecimalStr | None = Field(default=None, description="Merchant's stated was-price")
    discount_pct: int | None = Field(default=None, ge=0, le=100, description="Derived; null when list is null")
    shipping: ShippingKind = ShippingKind.UNKNOWN
    coupon_code: str | None = None
    historic_low: None = Field(
        default=None, description="Reserved for v1. Always null in MVP — no price history exists."
    )


class DealExtraction(BaseModel):
    run_id: uuid.UUID
    model: str = Field(examples=["kimi-k3"])
    model_version: str = Field(description="Pinned for reproducibility", examples=["k3-2026-07-15"])
    extracted_at: Timestamp
    field_confidence: dict[str, Confidence] = Field(default_factory=dict)
    evidence: dict[str, Evidence] = Field(default_factory=dict)
    overall_confidence: Confidence = Field(description="Min across required fields")


class DealReview(BaseModel):
    corrected_fields: list[str] = Field(default_factory=list)
    reviewed_by: uuid.UUID | None = None
    reviewed_at: Timestamp | None = None
    confirmed_critical: bool = Field(
        default=False, description="Merchant + price + currency explicitly confirmed"
    )


class DealStats(BaseModel):
    saves: int = 0
    votes: int = 0
    hides: int = 0
    opens: int = 0


class CanonicalDeal(BaseModel):
    """The full record. `GET /v1/deals/{id}` returns exactly this plus the
    editable/critical field lists."""

    model_config = ConfigDict(json_schema_extra={"title": "Canonical deal JSON v1"})

    schema_version: Literal[1] = SCHEMA_VERSION
    deal_id: uuid.UUID
    fingerprint: Sha256Hex
    canonical_url: str
    affiliate_url: str | None = Field(default=None, description="Always null in MVP")
    status: DealStatus

    source: DealSource
    merchant: DealMerchant

    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=2000)
    brand: str | None = None
    model: str | None = None

    image_url: str | None = Field(
        default=None,
        description=(
            "The only image the client may render. Served from our cache once cached, "
            "falling back to the source URL until then."
        ),
    )
    image_source_url: str | None = Field(
        default=None, description="Original merchant URL. Provenance only — never rendered."
    )
    image_width: int | None = Field(default=None, gt=0)
    image_height: int | None = Field(default=None, gt=0)

    category: str = Field(description="Exactly one leaf slug")
    attributes: list[str] = Field(default_factory=list, max_length=MAX_ATTRIBUTES_PER_DEAL)

    price: DealPrice
    availability: AvailabilityKind = AvailabilityKind.UNKNOWN
    expires_at: Timestamp | None = None
    expiry_confidence: Confidence = 0.0
    show_expiry: bool = Field(
        default=False,
        description="Server-computed: expires_at is set AND expiry_confidence >= 0.7",
    )

    extraction: DealExtraction | None = None
    review: DealReview = Field(default_factory=DealReview)
    stats: DealStats = Field(default_factory=DealStats)

    created_at: Timestamp
    updated_at: Timestamp
    published_at: Timestamp | None = None
    duplicate_of_deal_id: uuid.UUID | None = None
    failure_reason: str | None = Field(default=None, description="Set when status=failed")


class DealDetailResponse(BaseModel):
    """`GET /v1/deals/{id}` — the deal plus the field lists, so the correction UI
    does not hardcode which fields are editable or critical (§6.3)."""

    deal: CanonicalDeal
    editable_fields: list[str]
    critical_fields: list[str]


# --------------------------------------------------------------------------- #
# §6.3 Requests
# --------------------------------------------------------------------------- #


class ValidateUrlRequest(BaseModel):
    url: str = Field(examples=["https://www.amazon.com/dp/B0CXYZ1234"])


class ValidateUrlResponse(BaseModel):
    """Pure allowlist regex — no network fetch, so this is safe to call on every
    (debounced) keystroke."""

    valid: bool
    merchant_id: str | None = None
    canonical_url: str | None = None
    reason: Literal["UNSUPPORTED_MERCHANT", "MALFORMED_URL", "BLOCKED_HOST"] | None = None


class SubmitDealRequest(BaseModel):
    url: str


class SubmitDealAccepted(BaseModel):
    deal_id: uuid.UUID
    status: Literal[DealStatus.EXTRACTING] = DealStatus.EXTRACTING
    poll_url: str
    poll_after_ms: int = 1500


class PricePatch(BaseModel):
    current: DecimalStr | None = None
    currency: str | None = None
    list: DecimalStr | None = None
    shipping: ShippingKind | None = None
    coupon_code: str | None = None


class PatchDealRequest(BaseModel):
    """Every field the correction UI may edit. Each changed field writes a
    `correction_event` — this is the research asset (§F9)."""

    model_config = ConfigDict(extra="forbid")

    title: Annotated[str, Field(min_length=1, max_length=300)] | None = None
    description: Annotated[str, Field(max_length=2000)] | None = None
    brand: str | None = None
    model: str | None = None
    category: str | None = None
    attributes: list[str] | None = Field(default=None, max_length=MAX_ATTRIBUTES_PER_DEAL)
    merchant_id: str | None = None
    price: PricePatch | None = None
    availability: AvailabilityKind | None = None
    expires_at: Timestamp | None = None
    image_source_url: str | None = None


class PatchDealResponse(BaseModel):
    deal: CanonicalDeal
    corrections_logged: int


class ConfirmedCritical(BaseModel):
    """Echoed back by the client so publish can verify the user saw the values
    they are confirming — not merely that a checkbox was ticked."""

    merchant_id: str
    price_current: DecimalStr
    currency: str


class PublishDealRequest(BaseModel):
    confirmed: ConfirmedCritical


class PublishDealResponse(BaseModel):
    deal: CanonicalDeal


class RejectDealRequest(BaseModel):
    reason: str


class DealListResponse(BaseModel):
    deals: list[CanonicalDeal]
    next_cursor: str | None = None


# --------------------------------------------------------------------------- #
# §6.2 Taxonomy and merchants
# --------------------------------------------------------------------------- #


class CategoryOut(BaseModel):
    slug: str
    label: str
    parent: str | None = None


class AttributeOut(BaseModel):
    slug: str
    label: str
    group: str


class BrandOut(BaseModel):
    slug: str
    label: str


class TaxonomyResponse(BaseModel):
    version: int
    categories: list[CategoryOut]
    attributes: list[AttributeOut]
    brands: list[BrandOut]


class MerchantOut(BaseModel):
    """`url_patterns` is deliberately absent: it is our validation logic, not
    client data, and publishing it invites clients to re-implement validation."""

    id: str
    name: str
    domain: str
    trust_tier: TrustTier
    enabled: bool


class MerchantsResponse(BaseModel):
    version: int
    merchants: list[MerchantOut]


# --------------------------------------------------------------------------- #
# §F9 Research export
# --------------------------------------------------------------------------- #


class CorrectionExportRow(BaseModel):
    """One JSONL line, self-contained so benchmark construction needs no joins."""

    correction_id: uuid.UUID
    deal_id: uuid.UUID
    field_path: str
    value_before: object | None = None
    value_after: object | None = None
    model_confidence: Confidence | None = None
    model: str | None = None
    model_version: str | None = None
    evidence: dict[str, Evidence] = Field(default_factory=dict)
    source_type: SourceType
    page_text_ref: str | None = None
    corrected_at: Timestamp
