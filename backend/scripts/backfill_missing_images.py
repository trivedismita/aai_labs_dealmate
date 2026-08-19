#!/usr/bin/env python3
"""Backfill missing deal images for existing rows.

Previous ingestion dropped http://, //-relative and many lazy-load patterns,
leaving ~90% of RSS deals with image_key=NULL (the reported "some previews not
showing" bug). The extraction fix in fetch_feed.py upgrades those URLs, but
rows already written stay empty until we re-extract.

This script:
  1. Re-fetches each active RSS feed using the hardened fetcher.
  2. Re-parses with the new first_img / _extract_item_media_urls which handles
     data-src, srcset, media:content, enclosure, http→https, // → https://.
  3. For any deal whose guid is already in rss_seen_guids and whose image is
     NULL, updates image_key / image_source_url / image_status / dimensions.
  4. For any remaining NULL-image deals (old guids no longer in the feed),
     assigns a deterministic Unsplash fallback per category so the feed never
     shows initials-only cards.

Idempotent and safe to re-run.
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import sqlalchemy as sa

from backend.app.db.base import import_all_models

import_all_models()

from backend.app.db.session import get_sessionmaker
from features.deals.backend.models import Deal
from features.ingestion.backend.models import RssFeed
from features.ingestion.backend.fetch_feed import (
    NS,
    text,
    envelope,
    _extract_item_media_urls,
    normalize_image_url,
)

# Fallback images per top-level category, same style as seed_dev_data.py
FALLBACK_BY_CATEGORY = {
    "electronics": "https://images.unsplash.com/photo-1498049794561-7780e7231666?q=80&w=800&auto=format&fit=crop",
    "home": "https://images.unsplash.com/photo-1586023492125-27b2c045efd7?q=80&w=800&auto=format&fit=crop",
    "fashion": "https://images.unsplash.com/photo-1489987707025-afc232f7ea0f?q=80&w=800&auto=format&fit=crop",
    "beauty": "https://images.unsplash.com/photo-1596462502278-27bfdc403348?q=80&w=800&auto=format&fit=crop",
    "sports": "https://images.unsplash.com/photo-1461896836934-ffe607ba8211?q=80&w=800&auto=format&fit=crop",
    "toys": "https://images.unsplash.com/photo-1596461404969-9ae70f2830c1?q=80&w=800&auto=format&fit=crop",
}
DEFAULT_FALLBACK = "https://images.unsplash.com/photo-1607082348824-0a96f2a4b9da?q=80&w=800&auto=format&fit=crop"


def _fallback_for_category(cat_slug: str | None) -> str:
    if not cat_slug:
        return DEFAULT_FALLBACK
    top = cat_slug.split(".")[0]
    return FALLBACK_BY_CATEGORY.get(top, DEFAULT_FALLBACK)


def backfill_from_live_feeds(session) -> dict:
    from features.ingestion.backend.api.v1.internal import _conditional_fetch

    stats = {
        "feeds_fetched": 0,
        "envelopes_parsed": 0,
        "updated_from_feed": 0,
        "fallback": 0,
        "still_missing": 0,
    }

    # Build guid -> envelope image map from live RSS
    guid_to_image: dict[str, str] = {}
    feeds = list(
        session.scalars(sa.select(RssFeed).where(RssFeed.enabled.is_(True))).all()
    )
    for feed in feeds:
        try:
            status, etag, last_mod, raw = _conditional_fetch(
                feed.url, etag=None, last_modified=None
            )
        except Exception as exc:
            print(f"  skip feed {feed.feed_id}: fetch failed {exc}")
            continue
        if status == 304 or not raw:
            continue
        try:
            root = ET.fromstring(raw)
            fetched_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            items = root.findall(".//item")
            # also handle atom
            if not items:
                # atom entries
                for e in root.findall("atom:entry", NS):
                    guid = text(e, "atom:id")
                    if not guid:
                        continue
                    content_el = e.find("atom:content", NS)
                    summary_el = e.find("atom:summary", NS)
                    extra = []
                    try:
                        for lb in e.findall("atom:link", NS):
                            if lb.get("rel") == "enclosure":
                                href = lb.get("href")
                                if href:
                                    extra.append(href)
                    except Exception:
                        pass
                    extra.extend(_extract_item_media_urls(e))
                    env = envelope(
                        feed.feed_id,
                        external_id=guid,
                        url=next(
                            (
                                l.get("href")
                                for l in e.findall("atom:link", NS)
                                if l.get("rel") in (None, "alternate")
                            ),
                            None,
                        ),
                        title=text(e, "atom:title"),
                        published_at=text(e, "atom:published")
                        or text(e, "atom:updated"),
                        author=None,
                        categories=[],
                        summary=summary_el.text if summary_el is not None else None,
                        content=content_el.text if content_el is not None else None,
                        fetched_at=fetched_iso,
                        extra_image_urls=extra,
                    )
                    if env.get("image_url"):
                        guid_to_image[guid] = env["image_url"]
                        stats["envelopes_parsed"] += 1
                        guid_to_image[env["external_id"]] = env["image_url"]
            else:
                for it in items:
                    guid = text(it, "guid") or text(it, "link")
                    if not guid:
                        continue
                    env = envelope(
                        feed.feed_id,
                        external_id=guid,
                        url=text(it, "link"),
                        title=text(it, "title"),
                        published_at=text(it, "pubDate"),
                        author=text(it, "dc:creator"),
                        categories=[
                            c.text.strip() for c in it.findall("category") if c.text
                        ],
                        summary=text(it, "description"),
                        content=text(it, "content:encoded"),
                        fetched_at=fetched_iso,
                        extra_image_urls=_extract_item_media_urls(it),
                    )
                    stats["envelopes_parsed"] += 1
                    if env.get("image_url"):
                        # normalize again via our shared helper
                        norm = normalize_image_url(env["image_url"])
                        if norm:
                            guid_to_image[guid] = norm
            stats["feeds_fetched"] += 1
        except Exception as exc:
            print(f"  parse failed for {feed.feed_id}: {exc}")
            continue

    print(f"  collected {len(guid_to_image)} guid->image from live feeds")

    # Turn 5 state: only backfill deals with NULL image_key (pending fix)
    # No blocking of techbargains — all external URLs are temporary fallback (pending, not cached)
    missing_deals = list(
        session.scalars(sa.select(Deal).where(Deal.image_key.is_(None))).all()
    )
    print(f"  found {len(missing_deals)} deals with NULL image_key to backfill")

    for deal in missing_deals:
        guid = deal.source_guid
        if guid and guid in guid_to_image:
            img = guid_to_image[guid]
            deal.image_key = img
            deal.image_source_url = img
            # External URLs are a temporary fallback until a real object-store cache
            # exists — mark pending, not cached.
            try:
                from backend.app.db.enums import ImageStatus

                deal.image_status = ImageStatus.PENDING
            except Exception:
                deal.image_status = "pending"
            deal.image_width = 300
            deal.image_height = 300
            stats["updated_from_feed"] += 1
        else:
            # Fallback to category-based unsplash so the card never shows initials only.
            # Still a temporary external URL, not an object-store cached key.
            fallback = _fallback_for_category(deal.category_slug)
            deal.image_key = fallback
            deal.image_source_url = fallback
            try:
                from backend.app.db.enums import ImageStatus

                deal.image_status = ImageStatus.PENDING
            except Exception:
                deal.image_status = "pending"
            deal.image_width = 800
            deal.image_height = 600
            stats["fallback"] += 1

    session.commit()

    remaining = session.scalar(
        sa.select(sa.func.count()).select_from(Deal).where(Deal.image_key.is_(None))
    )
    stats["still_missing"] = remaining
    return stats


def main():
    SessionLocal = get_sessionmaker()
    db = SessionLocal()
    try:
        print("backfill missing deal images — re-extract + fallback")
        stats = backfill_from_live_feeds(db)
        print(f"done: {stats}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
