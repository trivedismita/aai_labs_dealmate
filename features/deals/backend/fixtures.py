"""Reference fixtures — the §3.3 example deal, verbatim.

Two jobs:

1. Contract-only endpoints return these so Katherine's and Smita's UIs can
   integrate against real, schema-valid payloads before the behaviour lands
   (§12: contracts Day 3, mock server Day 8).
2. Tests assert the fixture validates against `CanonicalDeal`, which is what
   makes "the example in the doc is actually legal" a CI check rather than a
   hope.

Anything returned from here is a fixture, never a database read.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from features.deals.backend.schemas import (
    CanonicalDeal,
    DealExtraction,
    DealMerchant,
    DealPrice,
    DealReview,
    DealSource,
    DealStats,
    Evidence,
)

EXAMPLE_DEAL_ID = uuid.UUID("9f1c2a44-3b7e-4d21-9a6f-0c8e5b1d7a33")
EXAMPLE_USER_ID = uuid.UUID("44e8a1b2-9c3d-4e5f-8a7b-1c2d3e4f5a6b")
EXAMPLE_RUN_ID = uuid.UUID("7c2e9a10-4f5b-4c6d-8e9f-0a1b2c3d4e5f")


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def example_deal() -> CanonicalDeal:
    """API spec §3.3, field for field."""
    return CanonicalDeal(
        deal_id=EXAMPLE_DEAL_ID,
        fingerprint="b3d1f0a9c47e5528a1f0b7c9d2e4a6f8b0c1d3e5f7a9b1c3d5e7f9a1b3c5d7e9",
        canonical_url="https://www.amazon.com/dp/B0CXYZ1234",
        affiliate_url=None,
        status="published",
        source=DealSource(
            type="user_submit",
            feed_id=None,
            guid=None,
            submitted_by_user_id=EXAMPLE_USER_ID,
            discovered_at=_ts("2026-08-04T14:22:11Z"),
            fetched_at=_ts("2026-08-04T14:22:13Z"),
        ),
        merchant=DealMerchant(
            id="amazon", name="Amazon", domain="amazon.com", trust_tier="verified"
        ),
        title='LG C4 65" OLED evo 4K Smart TV (2024)',
        description="OLED evo panel, 144Hz, webOS 24, 4x HDMI 2.1",
        brand="lg",
        model="OLED65C4PUA",
        image_url="https://cdn.dealmate/img/b3d1f0a9c47e5528.jpg",
        image_source_url="https://m.media-amazon.com/images/I/81abc.jpg",
        image_width=1200,
        image_height=900,
        category="electronics.tv",
        attributes=["oled", "65-inch", "4k", "120hz-plus", "smart-tv"],
        price=DealPrice(
            current="1296.99",
            currency="USD",
            list="2699.99",
            discount_pct=52,
            shipping="free",
            coupon_code=None,
            historic_low=None,
        ),
        availability="in_stock",
        expires_at=_ts("2026-08-11T06:59:00Z"),
        expiry_confidence=0.62,
        show_expiry=False,  # expiry_confidence 0.62 < 0.7, so the UI must not show a date
        extraction=DealExtraction(
            run_id=EXAMPLE_RUN_ID,
            model="kimi-k3",
            model_version="k3-2026-07-15",
            extracted_at=_ts("2026-08-04T14:22:19Z"),
            field_confidence={
                "merchant.id": 0.99,
                "title": 0.94,
                "category": 0.91,
                "price.current": 0.97,
                "price.currency": 0.99,
                "price.list": 0.71,
                "attributes": 0.83,
                "expires_at": 0.62,
            },
            evidence={
                "price.current": Evidence(
                    source="page", snippet="$1,296.99", char_start=18422, char_end=18431
                ),
                "expires_at": Evidence(
                    source="page",
                    snippet="Deal ends August 10",
                    char_start=19004,
                    char_end=19023,
                ),
            },
            overall_confidence=0.62,
        ),
        review=DealReview(
            corrected_fields=["price.list", "expires_at"],
            reviewed_by=EXAMPLE_USER_ID,
            reviewed_at=_ts("2026-08-04T14:24:02Z"),
            confirmed_critical=True,
        ),
        stats=DealStats(saves=12, votes=34, hides=2, opens=87),
        created_at=_ts("2026-08-04T14:22:11Z"),
        updated_at=_ts("2026-08-04T14:24:02Z"),
        published_at=_ts("2026-08-04T14:24:02Z"),
        duplicate_of_deal_id=None,
    )
