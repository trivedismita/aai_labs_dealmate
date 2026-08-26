"""RSS ingestion — API spec §6.8 and §F2.

The endpoint Madhuri's scheduler calls. Polling is a no-op inside the feed's TTL
window: honouring each feed's declared `<ttl>` is a locked requirement of the
ingestion policy, and enforcing it server-side means a misconfigured cron cannot
violate it.

Dedup is enforced at two levels, matching the counters in RssPollResult:
- `rss_seen_guids` (feed_id, guid) PK — same RSS item re-polled → skipped_guid
- `deals.fingerprint` (SHA256 of canonical_url) — same deal from different
  feeds → skipped_existing_url

Key difference from the user-submit flow: there is no human in the loop.
RSS-sourced deals with overall_confidence >= 0.7 auto-publish; anything below
sits in needs_review.

Status: behaviour implemented for MVP — TTL + ETag/304 + guid/fingerprint dedup.
"""

from __future__ import annotations

import hashlib
from typing import Annotated
from datetime import datetime, timezone
from decimal import Decimal

import sqlalchemy as sa
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.core.errors import responses
from backend.app.db.session import get_session
from features.alerts.backend.matching import match_new_deal
from features.deals.backend.taxonomy import BRAND_SLUGS, CATEGORY_SLUGS
from features.deals.backend.taxonomy import MERCHANT_IDS as TAXONOMY_MERCHANT_IDS
from features.deals.backend.models import Deal
from features.profile.backend.embedding import embed_deal
from features.ingestion.backend.models import RssFeed, RssSeenGuid
from features.ingestion.backend.sources_config import category_prior_for
from features.ingestion.backend.normalize import (
    _merchant_from_envelope,
    _strip_utm,
    normalize_envelope,
)
from features.ingestion.backend.schemas import RssPollResult

router = APIRouter(prefix="/internal/ingest", tags=["internal"])


def _conditional_fetch(url: str, etag: str | None, last_modified: str | None):
    """Fetch with If-None-Match / If-Modified-Since. 1P hardened (Metacode patch for K3 SSRF).

    Original K3 used urllib without allowlist/size cap -> SSRF to 169.254.169.254 etc + OOM via r.read().
    Patch: validate https-only + domain allowlist from security.ALLOWED_FEED_DOMAINS + block private IPs + 2MB cap.
    Returns (status, etag, last-mod, body).
    """
    import urllib.request
    import urllib.error

    from backend.app.core.security import is_allowed_ingestion_url, MAX_RESPONSE_BYTES

    # 1P SSRF guard
    ok, reason = is_allowed_ingestion_url(url)
    if not ok:
        raise ValueError(f"SSRF blocked: {url}: {reason}")

    headers = {"User-Agent": "DealmateBot/0.1 (+https://dealmate.internal/about)"}
    if etag:
        headers["If-None-Match"] = etag
    if last_modified:
        headers["If-Modified-Since"] = last_modified
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            # Size guard
            raw = r.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError(f"response too large >{MAX_RESPONSE_BYTES} from {url}")
            return (
                r.status,
                r.headers.get("ETag"),
                r.headers.get("Last-Modified"),
                raw,
            )
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return 304, None, None, b""
        raise


def _normalize_image_url(raw: str | None) -> str | None:
    """Upgrade http and //-relative URLs to https, reject non-https, data:, etc.

    Centralized here because poll_rss_feed is called from main.py's background
    loop via asyncio.to_thread — it must not depend on fetch_feed importing
    correctly in that path, so a tiny local copy is safer than a cross-module import cycle.
    """
    if not raw or not isinstance(raw, str):
        return None
    url = raw.strip().replace("&amp;", "&")
    if not url:
        return None
    low = url.lower()
    if (
        low.startswith("data:")
        or low.startswith("javascript:")
        or low.startswith("blob:")
    ):
        return None
    if url.startswith("//"):
        url = "https:" + url
    if low.startswith("http://"):
        url = "https://" + url[7:]
    if not url.lower().startswith("https://"):
        return None
    if len(url) > 2000:
        return None
    # Upgrade low-res thumbnails to high-res to avoid blurry UI
    try:
        if "hip2save.com" in url and "resize=" in url:
            url = url.split("?")[0]
        if "static.slickdealscdn.com" in url:
            url = (
                url.replace("/125x125/", "/600x600/")
                .replace("/200x200/", "/600x600/")
                .replace("/300x300/", "/600x600/")
            )
        if "techbargains.com" in url:
            url = url.replace("size_125x125", "size_400x400").replace(
                "size_200x200", "size_400x400"
            )
        if "images.unsplash.com" in url:
            import re as _re

            if "w=" in url:
                url = _re.sub(r"w=\d+", "w=1200", url)
            else:
                url += "&w=1200" if "?" in url else "?w=1200"
    except Exception:
        pass
    return url


@router.post(
    "/rss/{feed_id}/poll",
    response_model=RssPollResult,
    summary="Poll one RSS feed (TTL + conditional GET + dedup)",
    description=(
        "Skips silently when `now < last_polled_at + ttl_minutes`, returning "
        "`polled: false`. Conditional GET with ETag / Last-Modified → 304 → "
        "`not_modified`. Every item seen goes into exactly one bucket:\n\n"
        "- identical guid previously processed → skipped_guid (rss_seen_guids PK)\n"
        "- same canonical fingerprint already a deal → skipped_existing_url\n"
        "- merchant not in allowlist → skipped_merchant\n"
        "- otherwise → enqueued\n\n"
        "This is the dedup implementation for T283451410."
    ),
    responses=responses(404),
)
def poll_rss_feed(feed_id: str, db: Session = Depends(get_session)) -> RssPollResult:  # type: ignore[no-untyped-def]
    # NOTE: get_db dependency is wired in backend/app/main.py; fallback for tests uses a passed Session.
    # The real app uses `Depends(get_db)` — here we accept None for contract-only builds and require a Session in tests.
    # For MVP we assume a Session is provided via dependency override in the caller.
    if db is None:
        return RssPollResult(polled=False)

    feed: RssFeed | None = db.get(RssFeed, feed_id)
    if feed is None:
        raise HTTPException(status_code=404, detail=f"feed {feed_id} not found")

    if not feed.enabled:
        return RssPollResult(polled=False, items_seen=0)

    now = datetime.now(timezone.utc)

    # 1. TTL guard
    if feed.last_polled_at is not None:
        elapsed = (now - feed.last_polled_at).total_seconds()
        if elapsed < feed.ttl_minutes * 60:
            return RssPollResult(polled=False, items_seen=0)

    # 2. Conditional fetch
    try:
        status, etag_resp, last_mod_resp, raw = _conditional_fetch(
            feed.url, etag=feed.etag, last_modified=feed.last_modified
        )
    except Exception as exc:
        feed.consecutive_errors = (feed.consecutive_errors or 0) + 1
        feed.last_error = str(exc)[:500]
        db.commit()
        return RssPollResult(polled=True, items_seen=0, errors=[str(exc)])

    if status == 304:
        feed.last_polled_at = now
        feed.consecutive_errors = 0
        db.commit()
        return RssPollResult(polled=True, not_modified=True, items_seen=0)

    return _ingest_feed_body(db, feed, raw, now, etag_resp, last_mod_resp)


def _ingest_feed_body(
    db: Session,
    feed: RssFeed,
    raw: bytes,
    now: datetime,
    etag_resp: str | None = None,
    last_mod_resp: str | None = None,
) -> RssPollResult:
    """Parse a feed document and enqueue what is new.

    Split out from `poll_rss_feed` so the bytes can arrive from somewhere
    other than this process. Everything that makes ingestion correct lives
    here — guid and fingerprint dedupe, the merchant and category FK guards,
    embedding, alert matching — so a caller that supplies its own bytes gets
    exactly the same treatment as one that fetched them.

    The reason this matters in this deployment: the service runs with VPC
    egress so it can reach a private RDS, the VPC has no NAT, and an
    organisation SCP forbids creating an internet gateway. So the process
    that can reach the database is precisely the one that cannot reach
    slickdeals.net. Separating "fetch" from "ingest" lets the fetch happen
    wherever there is internet and the ingest happen where there is a
    database.
    """
    feed_id = feed.feed_id

    # 3. Parse — reuse prototype parsers
    is_atom = raw.lstrip().startswith(b"<feed")
    try:
        import xml.etree.ElementTree as ET
        from features.ingestion.backend.fetch_feed import (
            NS,
            text,
            envelope,
            _extract_item_media_urls,
            first_img,
        )

        root = ET.fromstring(raw)
        fetched_iso = now.isoformat().replace("+00:00", "Z")
        envs = []
        if is_atom:
            for e in root.findall("atom:entry", NS):
                content_el = e.find("atom:content", NS)
                summary_el = e.find("atom:summary", NS)
                link = next(
                    (
                        l.get("href")
                        for l in e.findall("atom:link", NS)
                        if l.get("rel") in (None, "alternate")
                    ),
                    None,
                )
                author_el = e.find("atom:author/atom:name", NS)
                # Collect enclosure links (atom:link rel=enclosure) + media:content
                extra_urls = []
                try:
                    for lb in e.findall("atom:link", NS):
                        if lb.get("rel") == "enclosure":
                            href = lb.get("href")
                            if href:
                                extra_urls.append(href)
                except Exception:
                    pass
                extra_urls.extend(_extract_item_media_urls(e))
                envs.append(
                    envelope(
                        feed_id,
                        external_id=text(e, "atom:id"),
                        url=link,
                        title=text(e, "atom:title"),
                        published_at=text(e, "atom:published")
                        or text(e, "atom:updated"),
                        author=author_el.text if author_el is not None else None,
                        categories=[
                            c.get("label") or c.get("term")
                            for c in e.findall("atom:category", NS)
                        ],
                        summary=summary_el.text if summary_el is not None else None,
                        content=content_el.text if content_el is not None else None,
                        fetched_at=fetched_iso,
                        extra_image_urls=extra_urls,
                    )
                )
        else:
            for it in root.findall(".//item"):
                envs.append(
                    envelope(
                        feed_id,
                        external_id=text(it, "guid") or text(it, "link"),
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
                )
    except Exception as exc:
        feed.consecutive_errors = (feed.consecutive_errors or 0) + 1
        feed.last_error = f"parse: {exc}"[:500]
        db.commit()
        return RssPollResult(polled=True, items_seen=0, errors=[f"parse: {exc}"])

    # 4. Deduplicate + enqueue
    result = RssPollResult(polled=True, items_seen=len(envs))

    # The feed's declared category, resolved once per poll rather than per item.
    # Used only where the title itself was inconclusive — see
    # `normalize._category_from_envelope`.
    feed_category_prior = category_prior_for(feed_id)

    existing_guids = set(
        r[0]
        for r in db.execute(
            sa.select(RssSeenGuid.guid).where(RssSeenGuid.feed_id == feed_id)
        ).all()
    )

    for env in envs:
        guid = (env.get("external_id") or env.get("url") or "")[:500]

        # Level 1: guid dedup — with remediation for existing NULL/low-res images
        # PR #35 fixed new ingests but left old rows NULL in RDS because deploy only runs alembic.
        # On AWS, those rows stay broken until backfilled. This path makes the next scheduled
        # ingest.yml run (every 15m) heal them: if we now can extract a high-res image for a guid
        # we've seen before, update the existing deal if its image is missing or low-res.
        if guid in existing_guids:
            result.skipped_guid += 1
            try:
                existing_deal = db.execute(
                    sa.select(Deal)
                    .where(Deal.source_guid == guid, Deal.source_feed_id == feed_id)
                    .limit(1)
                ).scalar_one_or_none()
                if existing_deal:
                    # Re-normalize with high-res upgrade
                    new_img = _normalize_image_url(env.get("image_url"))
                    if new_img:
                        # Upgrade if existing is NULL or low-res (contains 125x125, 300x300, ?resize, w=800)
                        old = existing_deal.image_key or ""
                        is_low_res = (
                            not existing_deal.image_key
                            or "125x125" in old
                            or "200x200" in old
                            or "300x300" in old
                            or "resize=" in old
                            or "w=800" in old
                        )
                        if is_low_res or not old:
                            existing_deal.image_key = new_img
                            existing_deal.image_source_url = new_img
                            try:
                                from backend.app.db.enums import ImageStatus

                                existing_deal.image_status = ImageStatus.PENDING
                            except Exception:
                                existing_deal.image_status = "pending"
                            # Use high-res dimensions if we upgraded
                            if (
                                "600x600" in new_img
                                or "w=1200" in new_img
                                or "?" not in new_img
                            ):
                                existing_deal.image_width = 600
                                existing_deal.image_height = 600
                            else:
                                existing_deal.image_width = 300
                                existing_deal.image_height = 300
            except Exception:
                # Never fail the poll because of backfill
                pass
            continue

        # Level 2: fingerprint dedup (cross-feed)
        canonical_url = _strip_utm(env.get("url") or "")
        fp = hashlib.sha256(canonical_url.encode()).hexdigest()
        if (
            db.execute(
                sa.select(Deal.deal_id).where(Deal.fingerprint == fp).limit(1)
            ).first()
            is not None
        ):
            result.skipped_existing_url += 1
            db.add(RssSeenGuid(feed_id=feed_id, guid=guid))
            existing_guids.add(guid)
            continue

        # Level 3: merchant allowlist — skip only if explicitly blocked (unknown allowed, low conf)
        # For MVP we treat MERCHANT_MAP as allowlist and count unverified as skipped_merchant if desired
        merch = _merchant_from_envelope(env)
        if merch["trust_tier"] == "unverified" and merch["domain"] == "unknown":
            # Allow but mark low conf — alternatively increment skipped_merchant
            pass

        try:
            canon = normalize_envelope(
                env,
                category_hints=env.get("categories") or [],
                category_prior=feed_category_prior,
            )

            # product_key is required NOT NULL (FK dedupe layer 3)
            canonical_url = canon["canonical_url"]
            product_key = (
                canonical_url.rstrip("/").rsplit("/", maxsplit=1)[-1]
                or guid
                or "unknown"
            )
            # price_current is Money column (Decimal)
            price_curr_raw = canon["price"]["current"]
            try:
                price_curr = Decimal(str(price_curr_raw))
            except Exception:
                price_curr = Decimal("0.00")

            price_list_raw = canon["price"].get("list")
            try:
                price_list = (
                    Decimal(str(price_list_raw)) if price_list_raw is not None else None
                )
            except Exception:
                price_list = None

            # Normalize image URLs: upgrade http:// and // to https:// instead of dropping them.
            # Dropping http images was the reported "some previews not showing" bug — many feeds emit http.
            image_key = _normalize_image_url(canon.get("image_url"))
            image_source_url = _normalize_image_url(canon.get("image_source_url"))
            # If one flavor survived normalization and the other didn't, keep them in sync so
            # image_source_url remains provenance but still https-valid for the DB CHECK.
            if image_key and not image_source_url:
                image_source_url = image_key
            if image_source_url and not image_key:
                image_key = image_source_url

            # Guarantee a preview image — if extraction failed (hip2save thumbnail-image before fix, etc.),
            # use category-based Unsplash high-res fallback. External URLs are temporary (pending, not cached).
            if not image_key:
                _FALLBACK = {
                    "electronics": "https://images.unsplash.com/photo-1498049794561-7780e7231666?q=80&w=1200&auto=format&fit=crop",
                    "home": "https://images.unsplash.com/photo-1586023492125-27b2c045efd7?q=80&w=1200&auto=format&fit=crop",
                    "fashion": "https://images.unsplash.com/photo-1489987707025-afc232f7ea0f?q=80&w=1200&auto=format&fit=crop",
                    "beauty": "https://images.unsplash.com/photo-1596462502278-27bfdc403348?q=80&w=1200&auto=format&fit=crop",
                    "sports": "https://images.unsplash.com/photo-1461896836934-ffe607ba8211?q=80&w=1200&auto=format&fit=crop",
                    "toys": "https://images.unsplash.com/photo-1596461404969-9ae70f2830c1?q=80&w=1200&auto=format&fit=crop",
                }
                _DEFAULT = "https://images.unsplash.com/photo-1607082348824-0a96f2a4b9da?q=80&w=1200&auto=format&fit=crop"
                top = (
                    (canon.get("category") or "").split(".")[0]
                    if isinstance(canon.get("category"), str)
                    else ""
                )
                fb = _FALLBACK.get(top, _DEFAULT)
                image_key = fb
                image_source_url = fb

            deal_status = canon["status"]
            published_at = now if deal_status == "published" else None

            # FK guards. `deals` foreign-keys both merchant_id and
            # category_slug, and the normalizer can produce values for either
            # that the taxonomy does not seed — but the two want opposite
            # treatment, because they are different kinds of claim.
            #
            # Merchant is skipped rather than relabelled: defaulting to
            # "amazon" satisfies the foreign key by storing a false fact about
            # who is selling, and that fact is load-bearing downstream —
            # W_MERCHANT scores it and `why_for_you` renders it, so a Zappos
            # deal would be recommended *because* the user likes Amazon and
            # then labelled Amazon on the card. `skipped_merchant` is what this
            # endpoint's own description already promises here.
            raw_merchant_id = canon["merchant"]["id"]
            if raw_merchant_id not in TAXONOMY_MERCHANT_IDS:
                result.skipped_merchant += 1
                db.add(RssSeenGuid(feed_id=feed_id, guid=guid))
                existing_guids.add(guid)
                continue
            merchant_id = raw_merchant_id

            # Category degrades to its parent instead, because the parent is
            # still true — `electronics.gaming` is not a seeded slug but the
            # deal genuinely is electronics, and every leaf's parent is seeded.
            # Blanket-defaulting to "electronics" would be a guess for a
            # `home.*` deal, and category is the single heaviest ranking term
            # (W_CATEGORY 4.0) as well as what alerts match on.
            raw_category = canon["category"]
            if raw_category in CATEGORY_SLUGS:
                category_slug = raw_category
            elif raw_category.split(".", maxsplit=1)[0] in CATEGORY_SLUGS:
                category_slug = raw_category.split(".", maxsplit=1)[0]
            else:
                # Nothing true left to say; storing a wrong category is worse
                # than not storing the deal, since it misroutes every ranking
                # and alert decision that follows.
                result.errors.append(f"{guid}: unmapped category {raw_category}"[:300])
                db.add(RssSeenGuid(feed_id=feed_id, guid=guid))
                existing_guids.add(guid)
                continue

            deal_row = Deal(
                deal_id=canon["deal_id"],
                fingerprint=canon["fingerprint"],
                product_key=product_key[:200],
                canonical_url=canonical_url,
                title=canon["title"][:300],
                description=canon.get("description"),
                brand_slug=(
                    canon.get("brand") if canon.get("brand") in BRAND_SLUGS else None
                ),
                image_key=image_key,
                image_source_url=image_source_url,
                # External URLs are a temporary fallback until real object-store caching exists.
                # Mark pending, not cached, to be honest about not having downloaded.
                image_status="pending" if image_key else "none",
                image_width=canon.get("image_width") if image_key else None,
                image_height=canon.get("image_height") if image_key else None,
                status=deal_status,
                source_type="rss",
                source_feed_id=feed_id,
                source_guid=guid[:500],
                category_slug=category_slug,
                attributes=list(canon.get("attributes") or []),
                price_current=price_curr,
                price_list=price_list,
                merchant_id=merchant_id,
                published_at=published_at,
                overall_confidence=canon.get("extraction", {}).get(
                    "overall_confidence"
                ),
                field_confidence=canon.get("extraction", {}).get(
                    "field_confidence", {}
                ),
                evidence=canon.get("extraction", {}).get("evidence", {}),
                extraction_model=canon.get("extraction", {}).get("model"),
                extraction_model_version=canon.get("extraction", {}).get(
                    "model_version"
                ),
            )
            # Embedded here, not left for the nightly backfill. A deal with a
            # NULL embedding is ordered `nullslast` by the pgvector recall in
            # feed/service.py, so once the corpus passes MAX_CANDIDATES an
            # unembedded deal is not merely unranked — it is cut from the
            # candidate set before scoring and can never appear in a
            # personalised feed. Live RSS is precisely the case the vector
            # exists for: these deals mostly land in the catch-all `electronics`
            # category, where taxonomy matching cannot separate them and only
            # the title text carries the signal.
            deal_row.embedding = embed_deal(
                deal_row.title,
                deal_row.category_slug,
                list(deal_row.attributes or []),
                deal_row.brand_slug,
                deal_row.merchant_id,
                deal_row.description,
            )
            db.add(deal_row)
            db.add(RssSeenGuid(feed_id=feed_id, guid=guid))
            existing_guids.add(guid)
            result.enqueued += 1

            # §6.6: alerts are new_deals_only, and this path publishes directly
            # rather than going through deals.py's publish endpoint — so
            # without this an alert never fires for an ingested deal, which is
            # every deal on the live feed.
            if deal_row.status == "published":
                db.flush()
                match_new_deal(db, deal_row)
        except Exception as exc:
            result.errors.append(f"{guid}: {exc}"[:300])
            db.rollback()
            continue

    feed.last_polled_at = now
    feed.consecutive_errors = 0
    feed.last_error = None
    # Only the poll path has these: they come from the response headers of a
    # fetch this process made. A submitted body carries no validators we could
    # replay, so they stay as they were rather than being cleared.
    if etag_resp:
        feed.etag = etag_resp
    if last_mod_resp:
        feed.last_modified = last_mod_resp
    db.commit()
    return result


@router.post(
    "/rss/{feed_id}/submit",
    response_model=RssPollResult,
    summary="Ingest a feed document fetched elsewhere",
    description=(
        "Takes the raw feed XML in the request body and runs it through the "
        "same pipeline as `/poll` — guid and fingerprint dedupe, merchant and "
        "category allowlist guards, embedding, alert matching. The only "
        "difference is who performed the HTTP GET.\n\n"
        "Exists because the two capabilities this service needs are mutually "
        "exclusive in its deployment: reaching the private database requires "
        "VPC egress, the VPC has no NAT, and an organisation policy forbids "
        "creating an internet gateway. A caller that *does* have internet "
        "fetches the bytes and posts them here.\n\n"
        "No TTL guard: the caller owns its own cadence, and the guid dedupe "
        "already makes a re-post of unchanged content a no-op."
    ),
    responses=responses(404),
)
def submit_rss_feed(
    feed_id: str,
    raw: Annotated[bytes, Body(media_type="application/xml")],
    db: Session = Depends(get_session),
) -> RssPollResult:
    feed: RssFeed | None = db.get(RssFeed, feed_id)
    if feed is None:
        raise HTTPException(status_code=404, detail=f"feed {feed_id} not found")
    if not feed.enabled:
        return RssPollResult(polled=False, items_seen=0)
    if not raw:
        raise HTTPException(status_code=400, detail="empty body")
    # Same ceiling the fetch path enforces. Token-gated, so this is not an open
    # DoS, but a submitted body should not be able to do what a fetched one is
    # explicitly stopped from doing — the largest real feed is ~800 KB, so 2 MB
    # is generous rather than tight.
    from backend.app.core.security import MAX_RESPONSE_BYTES

    if len(raw) > MAX_RESPONSE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"body exceeds {MAX_RESPONSE_BYTES} bytes",
        )
    return _ingest_feed_body(db, feed, raw, datetime.now(timezone.utc))


@router.patch(
    "/rss/{feed_id}/config",
    summary="Update feed config dynamically (ttl, enabled)",
)
def update_rss_feed_config(
    feed_id: str, payload: dict, db: Session = Depends(get_session)
):
    """Dynamically update a feed's ttl_minutes / enabled without redeploy.

    Called to tune SlickDeals polling: PATCH /internal/ingest/rss/slickdeals_frontpage/config {ttl_minutes: 10}
    """
    if db is None:
        raise HTTPException(status_code=500, detail="DB not wired")
    feed = db.get(RssFeed, feed_id)
    if feed is None:
        raise HTTPException(status_code=404, detail=f"feed {feed_id} not found")
    if "ttl_minutes" in payload:
        ttl = int(payload["ttl_minutes"])
        if ttl <= 0:
            raise HTTPException(status_code=400, detail="ttl_minutes must be >0")
        feed.ttl_minutes = ttl
    if "enabled" in payload:
        feed.enabled = bool(payload["enabled"])
    db.commit()
    return {
        "feed_id": feed.feed_id,
        "ttl_minutes": feed.ttl_minutes,
        "enabled": feed.enabled,
        "url": feed.url,
    }


@router.get(
    "/rss/feeds",
    summary="List all RSS feeds with dynamic config",
)
def list_rss_feeds(db: Session = Depends(get_session)):
    """List all RSS feeds with current TTL, enabled flag and poll status."""
    if db is None:
        return []
    feeds = db.execute(sa.select(RssFeed)).scalars().all()
    return [
        {
            "feed_id": f.feed_id,
            "url": f.url,
            "ttl_minutes": f.ttl_minutes,
            "enabled": f.enabled,
            "last_polled_at": f.last_polled_at,
            "consecutive_errors": f.consecutive_errors,
            "last_error": f.last_error,
        }
        for f in feeds
    ]
