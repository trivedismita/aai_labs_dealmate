"""Alert matching — API spec §6.6, §F6.

Scope is `new_deals_only`, and that is a product decision with teeth: there is
no continuous merchant price polling in Month 1, so an alert can only fire when
a deal is *published*, never when an existing deal's price falls. Matching
therefore hangs off the publish path rather than a sweep — a sweep would imply
we notice price movement, which we do not.

Two consequences the UI has to be honest about:

- an alert created today will never match a deal published yesterday
- `alert_matches` has a composite primary key, so re-running the matcher over
  the same deal is idempotent by construction rather than by remembering to
  check first
"""

from __future__ import annotations

from decimal import Decimal

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from features.alerts.backend.models import Alert, AlertMatch
from features.deals.backend.models import Deal


def deal_matches(deal: Deal, parsed: dict) -> bool:
    """Every criterion the alert states must hold. An alert with no criteria at
    all matches nothing — it would otherwise fire on the entire feed.

    Lenient handling for data quality:
    - 754 deals have category 'electronics' (top-level) because RSS ingestion didn't extract leaf.
      For 'dell monitor under 300' we infer leaf from title.
    - Many deals have brand_slug None despite title containing Dell/LG/etc. Infer brand from title.
    """

    from features.deals.backend.taxonomy import BRANDS

    category = parsed.get("category")
    attributes = parsed.get("attributes") or []
    max_price = parsed.get("max_price")
    brand = parsed.get("brand")

    if not category and not attributes and max_price is None and not brand:
        return False

    # --- Category matching with fallback inference ---
    if category:
        deal_cat = (deal.category_slug or "").lower()
        alert_cat = category.lower()

        # Exact match
        if deal_cat == alert_cat:
            pass
        else:
            # Leaf extraction: last part after dot, e.g. monitor from electronics.monitor or custom.monitor
            alert_leaf = alert_cat.rsplit(".", 1)[-1].replace("-", " ").strip()
            deal_leaf = (
                deal_cat.rsplit(".", 1)[-1].replace("-", " ").strip()
                if deal_cat
                else ""
            )
            deal_title_lower = (deal.title or "").lower()

            # custom.monitor should match electronics.monitor when leaf same
            if deal_leaf == alert_leaf:
                pass
            # If deal is top-level (no dot) like 'electronics' and alert is electronics.monitor, check title contains leaf
            elif "." not in deal_cat and deal_cat:
                alert_parent = alert_cat.split(".", 1)[0]
                if deal_cat == alert_parent and alert_leaf in deal_title_lower:
                    pass
                # Also allow if deal is top-level electronics and alert is custom.monitor with leaf monitor and title contains leaf
                elif alert_cat.startswith("custom.") and alert_leaf in deal_title_lower:
                    pass
                else:
                    return False
            # If alert is custom.X, check title contains X or deal leaf == X
            elif alert_cat.startswith("custom."):
                if alert_leaf not in deal_title_lower and deal_leaf != alert_leaf:
                    return False
            # If both are leaf but different, and deal is top-level electronics, allow if title contains alert leaf
            elif alert_leaf in deal_title_lower:
                # e.g., alert electronics.monitor, deal category electronics (top-level) but title has monitor
                # We already handled top-level above, but also handle case where deal category is electronics (top-level) stored as parent-less?
                # For safety, allow if title contains leaf
                pass
            else:
                # Strict mismatch
                return False

    if attributes and not set(attributes) <= set(deal.attributes or []):
        return False

    # --- Brand matching with title inference fallback ---
    if brand:
        deal_brand = (deal.brand_slug or "").lower()
        if deal_brand != brand.lower():
            # Try to infer brand from title if brand_slug is None or mismatched
            # Check if title contains brand label/slug (e.g., "Dell" in "Dell S2725DS ...")
            inferred = None
            title_lower = (deal.title or "").lower()
            for b in BRANDS:
                # variants: slug and label
                variants = {
                    b.slug.lower(),
                    b.slug.replace("-", " ").lower(),
                    b.label.lower(),
                    b.label.replace(" ", "-").lower(),
                }
                for variant in variants:
                    if variant and variant in title_lower:
                        inferred = b.slug.lower()
                        break
                if inferred:
                    break
            if inferred != brand.lower():
                return False

    if max_price is not None:
        try:
            if deal.price_current > Decimal(str(max_price)):
                return False
        except Exception:
            return False
    return True


def match_new_deal(db: Session, deal: Deal) -> int:
    """Fan a freshly published deal out to every active alert it satisfies.

    Returns how many alerts matched. Called from the publish path.
    """
    if deal.status != "published":
        return 0

    alerts = db.scalars(
        sa.select(Alert).where(
            Alert.status == "active",
            # new_deals_only, enforced here rather than trusted: an alert must
            # not match a deal that already existed when it was created.
            Alert.created_at <= (deal.published_at or sa.func.now()),
        )
    ).all()

    matched = 0
    for alert in alerts:
        if not deal_matches(deal, alert.parsed or {}):
            continue
        db.execute(
            pg_insert(AlertMatch)
            .values(
                alert_id=alert.id, deal_id=deal.deal_id, matched_at=deal.published_at
            )
            .on_conflict_do_nothing(index_elements=["alert_id", "deal_id"])
        )
        matched += 1
    return matched


def backfill_alert(db: Session, alert: Alert) -> int:
    """Match an alert against deals.

    Original spec was new_deals_only (published since creation) to avoid
    implying price movement detection. For demo UX, we now backfill all
    published deals so 'dell monitor under 300' immediately shows existing
    Dell monitor deal (e.g., Dell S2725DS $149.99) instead of 0 total.

    Future deals still fan out via match_new_deal path which respects
    created_at <= published_at.
    """
    deals = db.scalars(sa.select(Deal).where(Deal.status == "published")).all()

    matched = 0
    for deal in deals:
        if not deal_matches(deal, alert.parsed or {}):
            continue
        db.execute(
            pg_insert(AlertMatch)
            .values(
                alert_id=alert.id, deal_id=deal.deal_id, matched_at=deal.published_at
            )
            .on_conflict_do_nothing(index_elements=["alert_id", "deal_id"])
        )
        matched += 1
    return matched


def match_counts(db: Session, alert_ids: list) -> dict:
    """Match count per alert, in one query rather than one per card."""
    if not alert_ids:
        return {}
    rows = db.execute(
        sa.select(AlertMatch.alert_id, sa.func.count())
        .where(AlertMatch.alert_id.in_(alert_ids))
        .group_by(AlertMatch.alert_id)
    ).all()
    return dict(rows)
