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
    all matches nothing — it would otherwise fire on the entire feed."""
    category = parsed.get("category")
    attributes = parsed.get("attributes") or []
    max_price = parsed.get("max_price")
    brand = parsed.get("brand")

    if not category and not attributes and max_price is None and not brand:
        return False
    if category and deal.category_slug != category:
        return False
    if attributes and not set(attributes) <= set(deal.attributes or []):
        return False
    if brand:
        deal_brand = (deal.brand_slug or "").lower()
        if deal_brand != brand.lower():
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
    """Match an alert against deals published since it was created.

    Only needed when an alert's criteria are edited: deals published between
    creation and the edit were in scope for the alert but were tested against
    the old criteria. Still bounded by `created_at`, so the new_deals_only
    promise holds.
    """
    deals = db.scalars(
        sa.select(Deal).where(
            Deal.status == "published", Deal.published_at >= alert.created_at
        )
    ).all()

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
