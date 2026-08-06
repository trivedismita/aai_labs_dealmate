"""Reference feed card — the §6.4 example, verbatim.

Derived from the §3.3 canonical deal so the two examples cannot disagree about
the same deal.
"""

from __future__ import annotations

from features.deals.backend.fixtures import example_deal
from features.feed.backend.schemas import FeedDeal, FeedPrice, ViewerState, WhyForYou


def example_feed_deal() -> FeedDeal:
    deal = example_deal()
    return FeedDeal(
        deal_id=deal.deal_id,
        canonical_url=deal.canonical_url,
        status=deal.status,
        title=deal.title,
        description=deal.description,
        brand=deal.brand,
        image_url=deal.image_url,
        image_width=deal.image_width,
        image_height=deal.image_height,
        merchant=deal.merchant,
        category=deal.category,
        attributes=deal.attributes,
        price=FeedPrice(
            current=deal.price.current,
            currency=deal.price.currency,
            list=deal.price.list,
            discount_pct=deal.price.discount_pct,
            shipping=deal.price.shipping,
            coupon_code=deal.price.coupon_code,
        ),
        availability=deal.availability,
        expires_at=deal.expires_at,
        show_expiry=deal.show_expiry,
        stats=deal.stats,
        viewer_state=ViewerState(saved=False, voted=False, hidden=False, opened_at=None),
        why_for_you=WhyForYou(
            matched_categories=["electronics.tv"],
            matched_attributes=["oled", "65-inch"],
            matched_brand="lg",
            budget_match=True,
            display="Electronics · TV · OLED · Under $1,500",
        ),
        published_at=deal.published_at,
    )
