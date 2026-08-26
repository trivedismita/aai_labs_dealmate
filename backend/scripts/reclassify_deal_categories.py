#!/usr/bin/env python3
"""Re-classify existing deals whose category came from a default, not a signal.

Fixing the classifier only fixes deals ingested *after* the fix. Rows already
written keep whatever the old pipeline stamped on them, and on the development
database that was 79.3% `electronics` — 651 rows on the bare parent (unseeded
`electronics.*` leaves flattened by ingestion's FK guard) and 118 on
`electronics.tv` (the hardcoded classifier fallback).

Scope. By default only rows sitting on a known default sink are touched:

    electronics        the flatten target
    electronics.tv     the old hardcoded fallback
    uncategorized      re-tried in case new keywords now cover it

A genuine 65" OLED and a defaulted duct tape are both `electronics.tv` in the
database and cannot be told apart by category alone — so the title is
re-classified and the row is only rewritten when the classifier is confident.
A real TV re-classifies to `electronics.tv` and the update is a no-op; the duct
tape moves to `tools.power`. `--all` widens the scan to every deal.

Rows the classifier cannot place confidently are left exactly as they are:
rewriting them to `uncategorized` would be truthful but would empty the feed,
and that is a product call, not this script's.

    python backend/scripts/reclassify_deal_categories.py              # dry run
    python backend/scripts/reclassify_deal_categories.py --apply
    python backend/scripts/reclassify_deal_categories.py --apply --all

Idempotent and safe to re-run.
"""

from __future__ import annotations

import argparse
import collections
import sys

import sqlalchemy as sa

from backend.app.db.base import import_all_models

import_all_models()

from backend.app.db.session import get_sessionmaker
from features.deals.backend.category_classifier import (
    LOW_CONFIDENCE,
    classify_category,
    enhanced_brand_extraction,
)
from features.deals.backend.models import Deal
from features.deals.backend.taxonomy import CATEGORY_SLUGS, UNCATEGORIZED_SLUG

#: Categories that were assigned because nothing else was, not because the deal
#: is one of these things.
DEFAULT_SINKS = ("electronics", "electronics.tv", UNCATEGORIZED_SLUG)


def resolve(title: str, description: str | None) -> tuple[str, float]:
    """Classify a stored deal the same way ingestion now would."""
    brand = enhanced_brand_extraction(title, description)
    result = classify_category(title, description, brand=brand)
    return result.slug, result.confidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the changes (default is a dry run that prints them)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="scan every deal, not just those on a default-sink category",
    )
    parser.add_argument(
        "--limit", type=int, default=0, help="stop after N rows (0 = no limit)"
    )
    args = parser.parse_args()

    session = get_sessionmaker()()
    query = sa.select(Deal)
    if not args.all:
        query = query.where(Deal.category_slug.in_(DEFAULT_SINKS))
    if args.limit:
        query = query.limit(args.limit)

    deals = session.execute(query).scalars().all()
    print(f"scanning {len(deals)} deal(s){'' if args.all else ' on default sinks'}")

    moves: collections.Counter[str] = collections.Counter()
    skipped_low_confidence = 0
    unchanged = 0

    for deal in deals:
        slug, confidence = resolve(deal.title or "", deal.description)

        if slug == deal.category_slug:
            unchanged += 1
            continue
        # Never trade a category for a guess that is weaker than the one that
        # produced the mess in the first place.
        if confidence < LOW_CONFIDENCE or slug == UNCATEGORIZED_SLUG:
            skipped_low_confidence += 1
            continue
        # The FK is RESTRICT: a slug missing from `categories` would abort the
        # whole transaction on flush. Migration 0005 seeds every slug the
        # classifier can emit, but a database that has not run it yet would
        # otherwise fail opaquely here.
        if slug not in CATEGORY_SLUGS:
            print(f"  ! {slug} is not seeded; run alembic upgrade head", file=sys.stderr)
            skipped_low_confidence += 1
            continue

        moves[f"{deal.category_slug} -> {slug}"] += 1
        if args.apply:
            deal.category_slug = slug

    if args.apply:
        session.commit()
        print("committed")
    else:
        print("dry run — nothing written; pass --apply to commit")

    print(f"\n  unchanged:               {unchanged}")
    print(f"  left alone (low conf):   {skipped_low_confidence}")
    print(f"  reclassified:            {sum(moves.values())}")
    if moves:
        print("\n  top moves:")
        for move, count in moves.most_common(25):
            print(f"    {count:>5}  {move}")

    session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
