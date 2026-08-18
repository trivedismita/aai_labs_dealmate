#!/usr/bin/env python
"""(Re)compute every stored vector.

Run this after changing the embedder, the document builders, or `VECTOR_DIM`.
Deals and taste profiles must be embedded by the *same* version of the *same*
model or `<=>` compares vectors from two different spaces and returns confident
nonsense — so this does both in one pass and there is no option to do one.

    python backend/scripts/backfill_embeddings.py            # only what is missing
    python backend/scripts/backfill_embeddings.py --all      # re-embed everything

Deals are embedded regardless of status: a `needs_review` deal is one edit away
from being published, and embedding at publish time only would leave the first
feed request after a publish unranked.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import sqlalchemy as sa

from backend.app.core.wire import utcnow
from backend.app.db.base import import_all_models
from backend.app.db.session import get_sessionmaker
from features.deals.backend.models import Deal
from features.feed.backend.models import BehavioralEvent
from features.profile.backend.embedding import (
    compute_explicit_vector,
    compute_taste_vector,
    embed_deal,
)
from features.profile.backend.models import TasteProfile

import_all_models()

BATCH = 500


def backfill_deals(db, force: bool) -> int:
    query = sa.select(Deal)
    if not force:
        query = query.where(Deal.embedding.is_(None))

    done = 0
    for deal in db.scalars(query).all():
        deal.embedding = embed_deal(
            deal.title,
            deal.category_slug,
            list(deal.attributes or []),
            deal.brand_slug,
            deal.merchant_id,
            deal.description,
        )
        done += 1
        if done % BATCH == 0:
            db.flush()
    return done


def backfill_taste_profiles(db, force: bool) -> int:
    query = sa.select(TasteProfile)
    if not force:
        query = query.where(TasteProfile.taste_vector.is_(None))

    done = 0
    for profile in db.scalars(query).all():
        explicit = compute_explicit_vector(
            list(profile.categories or []),
            list(profile.attributes or []),
            list(profile.brands or []),
            list(profile.merchants or []),
        )
        # §F5: behaviour nudges the anchor. The nudge uses the embeddings of the
        # deals the user actually engaged with — real vectors from this space,
        # which is what makes the blend meaningful rather than decorative.
        engaged = db.scalars(
            sa.select(Deal.embedding)
            .join(BehavioralEvent, BehavioralEvent.deal_id == Deal.deal_id)
            .where(
                BehavioralEvent.user_id == profile.user_id,
                BehavioralEvent.action.in_(["save", "vote"]),
                Deal.embedding.is_not(None),
            )
            .limit(200)
        ).all()

        profile.explicit_vector = explicit
        profile.taste_vector = compute_taste_vector(
            explicit, [list(v) for v in engaged if v is not None]
        )
        profile.updated_at = utcnow()
        done += 1
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--all", action="store_true", help="re-embed rows that already have a vector"
    )
    args = parser.parse_args()

    with get_sessionmaker()() as db:
        deals = backfill_deals(db, args.all)
        profiles = backfill_taste_profiles(db, args.all)
        db.commit()

        remaining = db.scalar(
            sa.select(sa.func.count()).select_from(Deal).where(Deal.embedding.is_(None))
        )

    print(f"deals embedded         : {deals}")
    print(f"taste profiles embedded: {profiles}")
    print(f"deals still unembedded : {remaining}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
