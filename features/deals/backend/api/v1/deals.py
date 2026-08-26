"""Deals — submit, correct, publish. API spec §6.3.

Everything here is database-backed, including drafts. That matters for one
reason: `correction_events` foreign-keys `deals` with ON DELETE RESTRICT, so a
correction cannot be recorded against a draft that only exists in a dict. Since
the corrections *are* the research output this product is built to produce
(§4.5 — this becomes DealExtractionBench), the draft has to be a real row from
the moment it is submitted, not from the moment it is published.

Extraction is synchronous for the local MVP: a submit returns `extracting`, and
the first poll fetches the approved merchant page and reads JSON-LD/Open Graph
metadata. Merchant bot protection falls back to URL-derived fields with low
confidence so the review UI never shows an unrelated fixture product.
"""

from __future__ import annotations

import html
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from urllib.parse import urlparse


def _unescape_recursive(s: str | None) -> str | None:
    if not s:
        return s
    prev = None
    cur = s
    for _ in range(3):
        if cur == prev:
            break
        prev = cur
        cur = html.unescape(cur)
    return cur


import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy.orm import Session

from backend.app.core.errors import APIError, ErrorCode
from backend.app.core.pagination import Cursor, decode_cursor, encode_cursor
from backend.app.core.wire import rfc3339
from backend.app.db.session import get_session
from features.auth.backend.models import User as UserModel
from features.auth.backend.session import (
    CsrfHeader,
    OptionalUser,
    SessionContext,
    check_csrf,
)
from features.deals.backend.models import (
    Brand,
    CorrectionEvent,
    Deal,
    ExtractionRun,
    Merchant,
)
from features.deals.backend.service import (
    canonicalize_url,
    extract_deal_page,
    fingerprint_for,
    is_allowed_external_url,
    is_private_host,
)
from features.deals.backend.taxonomy import CATEGORY_SLUGS, UNCATEGORIZED_SLUG
from features.deals.backend.taxonomy import MERCHANTS as MERCHANT_SEED
from features.deals.backend.taxonomy_registry import sync_taxonomy
from features.feed.backend.models import UserDealState
from features.profile.backend.embedding import embed_deal

router = APIRouter(prefix="/v1/deals", tags=["deals"])

#: Process-local, and deliberately not the durable guard. The unique index on
#: `deals.canonical_url` is what actually prevents a duplicate across restarts
#: and across processes; this map only lets a client retry the same key and get
#: 202 with the same id back rather than a 409. The `idempotency_keys` table
#: cannot serve here because its primary key includes `user_id`, and §6.3 submit
#: is reachable without a session.
_IDEMPOTENCY: dict[str, uuid.UUID] = {}

EXTRACTION_MODEL = "page-metadata"
EXTRACTION_MODEL_VERSION = "v1"

#: Editable in the review UI. Everything else is derived or internal.
EDITABLE_FIELDS = ["title", "price.current", "price.list", "category", "attributes"]
#: §6.3: publish must echo these back, so a misread merchant or price cannot be
#: published by clicking through.
CRITICAL_FIELDS = ["merchant.id", "price.current", "price.currency"]

MAX_RETRIES = 3


def _fail(code: str, message: str, http_status: int) -> HTTPException:
    return HTTPException(
        status_code=http_status, detail={"error": {"code": code, "message": message}}
    )


# --------------------------------------------------------------------------- #
# URL validation — reads the merchant allowlist, not a second copy of it
# --------------------------------------------------------------------------- #


def match_allowlist(db: Session, url: str) -> str | None:
    """Return the merchant id whose `url_patterns` accept this URL.

    Reads the same rows `GET /v1/merchants` serves, so the allowlist cannot be
    accurate in one place and stale in the other. Falls back to the in-process
    seed those rows were loaded from when the database is unreachable — the same
    arrangement that keeps `GET /v1/taxonomy` answerable with no database.
    """
    try:
        candidates = db.execute(
            sa.select(Merchant.id, Merchant.url_patterns).where(
                Merchant.enabled.is_(True)
            )
        ).all()
    except Exception:
        candidates = [(m.id, m.url_patterns) for m in MERCHANT_SEED]

    for merchant_id, patterns in candidates:
        for pattern in patterns or []:
            try:
                if re.match(pattern, url, flags=re.IGNORECASE):
                    return merchant_id
            except re.error:
                continue
    return None


def get_or_create_external_merchant(db: Session, host: str) -> Merchant:
    """Create a merchant row for an external host, or return the existing one."""
    domain = host.lower().strip()
    if domain.startswith("www."):
        domain = domain[4:]
    merchant_id = domain.split(".")[0] if "." in domain else domain
    merchant_id = re.sub(r"[^a-z0-9-]", "-", merchant_id).strip("-") or "external"
    try:
        existing = db.get(Merchant, merchant_id)
        if existing is not None:
            return existing
        existing = db.scalar(sa.select(Merchant).where(Merchant.domain == domain))
        if existing is not None:
            return existing
    except Exception:
        pass
    try:
        merchant = Merchant(
            id=merchant_id,
            name=domain.title(),
            domain=domain,
            url_patterns=[f"^https://(www[.])?{re.escape(domain)}/.+"],
            trust_tier="known",
            enabled=True,
        )
        db.add(merchant)
        db.flush()
        return merchant
    except Exception:
        return Merchant(
            id=merchant_id,
            name=domain,
            domain=domain,
            url_patterns=[],
            trust_tier="known",
            enabled=True,
        )


@router.post("/validate-url")
def validate_url(body: dict, db: Annotated[Session, Depends(get_session)]):
    url = (body.get("url") or "").strip()
    if not url:
        return {"valid": False, "reason": "Enter a deal URL"}
    # Check private host first for correct reason
    try:
        parsed = urlparse(url)
        host = parsed.hostname or ""
        if host and is_private_host(host):
            return {"valid": False, "reason": "BLOCKED_HOST"}
    except Exception:
        pass
    merchant_id = match_allowlist(db, url)
    if not merchant_id:
        # Try external allowlist
        ok, reason = is_allowed_external_url(url)
        if ok:
            # Derive merchant_id for external
            try:
                host = urlparse(url).hostname or "external"
                if host.startswith("www."):
                    host = host[4:]
                merchant_id = host.split(".")[0] if "." in host else host
                merchant_id = (
                    re.sub(r"[^a-z0-9-]", "-", merchant_id.lower()).strip("-")
                    or "external"
                )
            except Exception:
                merchant_id = "external"
        else:
            if reason == "BLOCKED_HOST":
                return {"valid": False, "reason": "BLOCKED_HOST"}
            if reason == "MALFORMED_URL":
                return {"valid": False, "reason": "MALFORMED_URL"}
            return {"valid": False, "reason": "Unsupported merchant"}
    try:
        canonical = canonicalize_url(url)
    except ValueError:
        return {"valid": False, "reason": "Malformed URL"}
    return {"valid": True, "merchant_id": merchant_id, "canonical_url": canonical}


# --------------------------------------------------------------------------- #
# Submit
# --------------------------------------------------------------------------- #


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def create_deal(
    body: dict,
    response: Response,
    db: Annotated[Session, Depends(get_session)],
    user: OptionalUser = None,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    if not idempotency_key:
        raise _fail("MISSING_IDEMPOTENCY_KEY", "Idempotency-Key required", 422)

    replayed = _IDEMPOTENCY.get(idempotency_key)
    if replayed is not None:
        return _accepted(response, replayed)

    url = (body.get("url") or "").strip()
    if not url:
        raise _fail("VALIDATION_FAILED", "url required", 422)

    # Check private host early
    try:
        host = urlparse(url).hostname or ""
        if host and is_private_host(host):
            raise _fail("VALIDATION_FAILED", "Blocked host", 422)
    except HTTPException:
        raise
    except Exception:
        pass

    merchant_id = match_allowlist(db, url)
    if not merchant_id:
        ok, reason = is_allowed_external_url(url)
        if ok:
            host = urlparse(url).hostname or "external"
            # Ensure external merchant exists
            try:
                merchant = get_or_create_external_merchant(db, host)
                merchant_id = merchant.id
            except Exception:
                # Fallback to host-derived id
                if host.startswith("www."):
                    host = host[4:]
                merchant_id = host.split(".")[0] if "." in host else host
                merchant_id = (
                    re.sub(r"[^a-z0-9-]", "-", merchant_id.lower()).strip("-")
                    or "external"
                )
        else:
            if reason == "BLOCKED_HOST":
                raise _fail("VALIDATION_FAILED", "Blocked host", 422)
            raise _fail("VALIDATION_FAILED", "Unsupported merchant", 422)

    try:
        canonical = canonicalize_url(url)
    except ValueError as exc:
        raise _fail("MALFORMED_URL", "Malformed URL", 422) from exc

    # Dedupe layer 1 (§3.6). The unique index would raise anyway; checking first
    # turns an IntegrityError into the documented 409.
    if db.scalar(sa.select(Deal.deal_id).where(Deal.canonical_url == canonical)):
        raise _fail("DUPLICATE_DEAL", "Duplicate canonical_url", 409)

    deal = _create_draft(db, canonical, merchant_id, user)
    _IDEMPOTENCY[idempotency_key] = deal.deal_id
    return _accepted(response, deal.deal_id)


def _accepted(response: Response, deal_id: uuid.UUID) -> dict:
    response.headers["Location"] = f"/v1/deals/{deal_id}"
    return {
        "deal_id": str(deal_id),
        "status": "extracting",
        "poll_url": f"/v1/deals/{deal_id}",
        "poll_after_ms": 1500,
    }


def _create_draft(
    db: Session, canonical: str, merchant_id: str, user: UserModel | None
) -> Deal:
    """Insert the draft as `extracting`. The first poll runs the stub."""
    product_key = canonical.rstrip("/").rsplit("/", maxsplit=1)[-1] or "unknown"
    deal = Deal(
        canonical_url=canonical,
        # Recomputed on every PATCH — this is dedupe layer 2, and a correction
        # to the title or price changes what the deal *is*.
        fingerprint=fingerprint_for(canonical, product_key, "0.00", merchant_id),
        product_key=product_key,
        status="extracting",
        source_type="user_submit",
        submitted_by_user_id=user.id if user else None,
        merchant_id=merchant_id,
        title=_title_from(product_key),
        # A draft has not been extracted yet, so nothing is known about what it
        # is. Seeding a real category here meant every deal that failed or
        # never finished extraction stayed a TV.
        category_slug=UNCATEGORIZED_SLUG,
        price_current=Decimal("0.00"),
        price_currency="USD",
        availability="unknown",
        extraction_model=EXTRACTION_MODEL,
        extraction_model_version=EXTRACTION_MODEL_VERSION,
    )
    db.add(deal)
    db.flush()
    return deal


def _title_from(product_key: str, canonical_url: str | None = None) -> str:
    """
    A placeholder the stub overwrites. Derived from the URL rather than
    hardcoded so two submissions are visibly different while extracting.

    Enhanced: if product_key looks like an ASIN (B0...), try to extract
    descriptive slug from canonical_url's path for better LLM category analysis.
    """
    # If product_key looks like Amazon ASIN, try to get descriptive part from URL
    is_asin_like = bool(
        __import__("re").fullmatch(
            r"(?:B0[A-Z0-9]{6,}|[A-Z0-9]{10})", product_key.upper()
        )
        or len(product_key) <= 4
    )
    if is_asin_like and canonical_url:
        try:
            from features.deals.backend.service import _title_from_url

            title_from_url = _title_from_url(canonical_url)
            if (
                title_from_url
                and title_from_url.lower() != product_key.lower()
                and "deal" not in title_from_url.lower()
                or len(title_from_url) > len(product_key)
            ):
                # Use URL-derived title if more meaningful
                if len(title_from_url) > 4 and not title_from_url.lower().startswith(
                    "b0"
                ):
                    return title_from_url[:300]
        except Exception:
            pass

    cleaned = product_key.replace("-", " ").replace("_", " ").strip()
    return (cleaned[:300] or "Untitled deal").title()


# --------------------------------------------------------------------------- #
# Poll and read
# --------------------------------------------------------------------------- #


@router.get("/saved")
def list_saved(
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    limit: int = 20,
):
    """Deals the caller saved, newest save first (§6.3).

    Declared before `/{deal_id}` — FastAPI matches in order, and `saved` would
    otherwise be parsed as a deal id.
    """
    _, user = context
    if user is None:
        return {"deals": [], "next_cursor": None}

    rows = db.execute(
        sa.select(Deal, Merchant)
        .join(Merchant, Merchant.id == Deal.merchant_id)
        .join(UserDealState, UserDealState.deal_id == Deal.deal_id)
        .where(
            UserDealState.user_id == user.id,
            UserDealState.saved.is_(True),
            Deal.status == "published",
        )
        .order_by(UserDealState.updated_at.desc())
        .limit(min(limit, 50))
    ).all()

    # Feed-shaped, so the saved tab reuses the deal card unchanged.
    from features.feed.backend.service import to_feed_deal

    return {
        "deals": [
            to_feed_deal(deal, merchant, state=None).model_dump(mode="json")
            for deal, merchant in rows
        ],
        "next_cursor": None,
    }


@router.get("")
def list_deals(
    db: Annotated[Session, Depends(get_session)],
    limit: int = 20,
    cursor: Cursor = None,
):
    """Newest-created deals first, keyset-paged on `(created_at, deal_id)`.

    Keyset rather than an offset (§6.0): ingestion inserts continuously, so by
    the time a client asks for page two an offset has shifted underneath it and
    would repeat the rows the new inserts pushed down.

    `created_at` alone is not a stable key — one ingest run commits a whole
    feed's worth of rows, and duplicate timestamps are routine in this table.
    `deal_id` breaks the tie so a page boundary can never land inside a group of
    equal timestamps and drop the rest of it.
    """
    page_size = min(limit, 50)

    query = (
        sa.select(Deal, Merchant)
        .join(Merchant, Merchant.id == Deal.merchant_id)
        .order_by(Deal.created_at.desc(), Deal.deal_id.desc())
    )

    after = _deals_cursor(cursor)
    if after is not None:
        # Row-value comparison, so the tie-break is part of the seek itself
        # rather than a second filter over the equal-timestamp block.
        query = query.where(sa.tuple_(Deal.created_at, Deal.deal_id) < after)

    # One row beyond the page answers "is there more" without a second COUNT
    # query, and without reporting a next_cursor that leads to an empty page.
    rows = db.execute(query.limit(page_size + 1)).all()
    has_more = len(rows) > page_size
    rows = rows[:page_size]

    next_cursor = None
    if has_more and rows:
        last_deal, _ = rows[-1]
        next_cursor = encode_cursor(
            {
                # Full precision, not rfc3339() — that truncates to whole
                # seconds, which would fold distinct rows onto one cursor
                # position and skip every row sharing the boundary second.
                "ts": last_deal.created_at.isoformat(),
                "id": str(last_deal.deal_id),
            }
        )

    return {
        "deals": [_deal_payload(deal, merchant) for deal, merchant in rows],
        "next_cursor": next_cursor,
    }


@router.get("/{deal_id}")
def get_deal(deal_id: uuid.UUID, db: Annotated[Session, Depends(get_session)]):
    deal, merchant = _load(db, deal_id)

    # The stub stands in for an async extractor: the first poll is where the
    # work "finishes".
    if deal.status == "extracting":
        _apply_extraction(db, deal)

    return {
        "deal": _deal_payload(deal, merchant),
        "field_confidence": deal.field_confidence or {},
        "evidence": deal.evidence or {},
        "overall_confidence": deal.overall_confidence,
        "editable_fields": EDITABLE_FIELDS,
        "critical_fields": CRITICAL_FIELDS,
    }


def _apply_extraction(db: Session, deal: Deal) -> None:
    # Try real extraction via page metadata; fallback to stub-like values on failure
    try:
        merchant_domain = deal.merchant_id
        # Resolve actual domain from merchant table if possible
        try:
            m = db.get(Merchant, deal.merchant_id)
            if m is not None:
                merchant_domain = m.domain
        except Exception:
            pass
        result = extract_deal_page(deal.canonical_url, merchant_domain)
        # Sync taxonomy for discovered category/attributes
        try:
            resolved_cat, resolved_attrs = sync_taxonomy(
                db, result.get("category"), result.get("attributes") or []
            )
            if resolved_cat:
                result["category"] = resolved_cat
            if resolved_attrs:
                result["attributes"] = resolved_attrs
        except Exception:
            pass
        # Use extracted fields – unescape HTML entities (e.g. &quot; -> ")
        raw_title = result.get("title")
        deal.title = _unescape_recursive(raw_title) if raw_title else deal.title
        # price handling
        pc = result.get("price_current")
        if isinstance(pc, Decimal):
            deal.price_current = pc
        elif pc is not None:
            try:
                deal.price_current = Decimal(str(pc))
            except Exception:
                pass
        pl = result.get("price_list")
        if isinstance(pl, Decimal):
            deal.price_list = pl
        elif pl is not None:
            try:
                deal.price_list = Decimal(str(pl))
            except Exception:
                deal.price_list = None
        else:
            deal.price_list = None
        # category and attributes from extraction
        if result.get("category"):
            deal.category_slug = result["category"]
        # attributes
        if result.get("attributes") is not None:
            deal.attributes = result["attributes"]
        brand = result.get("brand")
        if brand:
            try:
                from features.deals.backend.category_classifier import (
                    ensure_brand_in_db,
                )

                bs = ensure_brand_in_db(brand)
                if bs:
                    deal.brand_slug = bs
                else:
                    deal.brand_slug = None
            except Exception:
                deal.brand_slug = None
            except Exception:
                try:
                    if db.get(Brand, brand.lower()) is not None:
                        deal.brand_slug = brand.lower()
                    else:
                        deal.brand_slug = None
                except Exception:
                    try:
                        db.rollback()
                    except Exception:
                        pass
                    deal.brand_slug = None
        availability = result.get("availability")
        if availability:
            deal.availability = availability
        field_conf = result.get("field_confidence") or {}
        ev = result.get("evidence") or {}
        overall = result.get("overall")
        # Create extraction run
        run = ExtractionRun(
            deal_id=deal.deal_id,
            attempt_no=min(deal.retry_count + 1, 4),
            model=EXTRACTION_MODEL,
            model_version=EXTRACTION_MODEL_VERSION,
            field_confidence=field_conf,
            evidence=ev,
            overall_confidence=overall,
        )
        db.add(run)
        db.flush()
        deal.extraction_run_id = run.run_id
        deal.extracted_at = _now()
        deal.field_confidence = field_conf
        deal.evidence = ev
        deal.overall_confidence = overall
        deal.status = "needs_review"
        deal.updated_at = _now()
        _refresh_fingerprint(deal)
        return
    except Exception:
        pass
    # Fallback to old stub behavior if extraction fails
    from features.deals.backend.service import run_extraction_stub

    stub = run_extraction_stub(str(deal.deal_id))
    run = ExtractionRun(
        deal_id=deal.deal_id,
        attempt_no=min(deal.retry_count + 1, 4),
        model=EXTRACTION_MODEL,
        model_version=EXTRACTION_MODEL_VERSION,
        field_confidence=stub["field_confidence"],
        evidence=stub["evidence"],
        overall_confidence=stub["overall"],
    )
    db.add(run)
    db.flush()

    # Fallback – derive from URL so every external URL extracts distinct, recognizable info.
    # Now with LLM-aware category + attribute + brand analysis.
    fallback_title = _title_from(deal.product_key, deal.canonical_url)
    deal.title = fallback_title
    deal.price_current = Decimal("0.00")
    deal.price_list = None
    try:
        from features.deals.backend.service import _infer_category
        from features.deals.backend.category_classifier import (
            enhanced_attribute_extraction,
            enhanced_brand_extraction,
        )
        from features.deals.backend.taxonomy_registry import sync_taxonomy as _sync_tax

        # Enhanced extraction ensures correct fields populated even in fallback
        inferred_brand = enhanced_brand_extraction(fallback_title, None, None)
        inferred_attrs = enhanced_attribute_extraction(fallback_title, None, None)
        guessed = _infer_category(
            fallback_title, None, None, inferred_brand, inferred_attrs
        )

        # sync to ensure custom category exists
        resolved_cat, resolved_attrs = _sync_tax(db, guessed, inferred_attrs)
        deal.category_slug = resolved_cat or guessed or UNCATEGORIZED_SLUG
        deal.attributes = resolved_attrs or inferred_attrs or []
        if inferred_brand:
            try:
                from features.deals.backend.category_classifier import (
                    ensure_brand_in_db,
                )

                bs = ensure_brand_in_db(inferred_brand)
                if bs:
                    # Verify it exists in current session
                    try:
                        if db.get(Brand, bs) is not None:
                            deal.brand_slug = bs
                        else:
                            # Try to fetch after separate creation committed
                            # Expire and re-get
                            try:
                                db.expire_all()
                            except Exception:
                                pass
                            if db.get(Brand, bs) is not None:
                                deal.brand_slug = bs
                            else:
                                deal.brand_slug = None
                    except Exception:
                        deal.brand_slug = bs  # Assume exists after ensure
                else:
                    deal.brand_slug = None
            except Exception:
                deal.brand_slug = None
        else:
            deal.brand_slug = None
    except Exception:
        # Extraction failed outright. That is not evidence the deal is a TV.
        deal.category_slug = UNCATEGORIZED_SLUG
        deal.brand_slug = None
        deal.attributes = []
    deal.availability = "unknown"
    deal.extraction_run_id = run.run_id
    deal.extracted_at = _now()
    deal.field_confidence = stub["field_confidence"]
    deal.evidence = stub["evidence"]
    deal.overall_confidence = stub["overall"]
    deal.status = "needs_review"
    deal.updated_at = _now()
    _refresh_fingerprint(deal)


# --------------------------------------------------------------------------- #
# Correct — the research output
# --------------------------------------------------------------------------- #


@router.patch("/{deal_id}")
def patch_deal(
    deal_id: uuid.UUID,
    body: dict,
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    csrf_token: CsrfHeader = None,
    if_unmodified_since: str | None = Header(default=None, alias="If-Unmodified-Since"),
):
    """Apply the reviewer's corrections and log every one of them.

    Each changed field becomes an append-only `correction_events` row carrying
    the model's confidence in the value it got wrong — which is the labelled
    pair the extraction benchmark is built from. A correction that is applied
    but not logged is the one failure mode that silently destroys the dataset,
    so the log write is not conditional on anything.
    """
    session_row, user = context
    check_csrf(session_row, csrf_token)

    deal, _merchant = _load(db, deal_id)

    # Optimistic concurrency (§6.3): two reviewers on the same deal must not
    # silently overwrite each other.
    #
    # Resolution caveat, inherent to the header the spec chose: `updated_at` goes
    # out as RFC3339 whole seconds (§6.0), so two writes inside the same second
    # carry the same token and the later one is not caught. Human review is
    # seconds apart and this catches it; a script racing itself is not caught.
    # Closing that gap needs a real ETag over the row, which is a contract
    # change rather than a fix here.
    if if_unmodified_since and if_unmodified_since != rfc3339(deal.updated_at):
        raise _fail("STALE_WRITE", "Deal modified since If-Unmodified-Since", 409)

    corrections = _collect_corrections(db, deal, body)
    for field_path, before, after in corrections:
        _apply_correction(deal, field_path, after)
        db.add(
            CorrectionEvent(
                deal_id=deal.deal_id,
                run_id=deal.extraction_run_id,
                user_id=user.id if user else None,
                field_path=field_path,
                value_before=before,
                value_after=after,
                model_confidence=(deal.field_confidence or {}).get(field_path),
                # Snapshotted: the deal may be re-sourced later, and the export
                # needs to know what it was when the human corrected it.
                source_type=deal.source_type,
                model=deal.extraction_model,
                model_version=deal.extraction_model_version,
            )
        )

    if corrections:
        changed = sorted({path for path, _, _ in corrections})
        deal.corrected_fields = sorted(set(deal.corrected_fields or []) | set(changed))
        deal.updated_at = _now()
        _refresh_fingerprint(deal)
        db.flush()

    return {
        "deal_id": str(deal.deal_id),
        "status": deal.status,
        "updated_at": rfc3339(deal.updated_at),
        "corrections_logged": len(corrections),
    }


def _collect_corrections(
    db: Session, deal: Deal, body: dict
) -> list[tuple[str, Any, Any]]:
    """Diff the payload against the row. Only genuine changes are logged — a
    reviewer who reads a field and leaves it alone has not corrected anything,
    and counting that as a label would poison the dataset with noise."""
    proposed: list[tuple[str, Any, Any]] = []

    if "title" in body:
        proposed.append(("title", deal.title, str(body["title"])[:300]))
    if "category" in body:
        raw_cat = str(body["category"])
        # Sync taxonomy to allow dynamic categories
        try:
            resolved, _ = sync_taxonomy(db, raw_cat, [])
            raw_cat = resolved or raw_cat
        except Exception:
            pass
        proposed.append(("category", deal.category_slug, raw_cat))
    if "attributes" in body:
        attrs = body.get("attributes")
        if not isinstance(attrs, list):
            raise _fail(
                "VALIDATION_FAILED",
                "attributes must be a list of at most 20 strings",
                422,
            )
        if len(attrs) > 20:
            raise _fail(
                "VALIDATION_FAILED",
                "attributes must be a list of at most 20 strings",
                422,
            )
        if not all(isinstance(a, str) for a in attrs):
            raise _fail(
                "VALIDATION_FAILED",
                "attributes must be a list of at most 20 strings",
                422,
            )
        # Sync each attribute to taxonomy
        try:
            _, resolved_attrs = sync_taxonomy(db, None, attrs)
            attrs = resolved_attrs
        except Exception:
            pass
        proposed.append(("attributes", list(deal.attributes or []), attrs))
    price = body.get("price") or {}
    if "current" in price:
        proposed.append(
            ("price.current", _money(deal.price_current), _money(price["current"]))
        )
    if "list" in price:
        proposed.append(("price.list", _money(deal.price_list), _money(price["list"])))

    changed = [
        (path, before, after) for path, before, after in proposed if before != after
    ]

    for path, _, after in changed:
        if path == "category":
            # No longer reject unknown slugs; sync already ensures existence, but keep validation for empty
            if not after:
                raise _fail("VALIDATION_FAILED", "Unknown category slug: empty", 422)
        if path == "attributes":
            if len(after) > 20:
                raise _fail(
                    "VALIDATION_FAILED",
                    "attributes must be a list of at most 20 strings",
                    422,
                )
        if (
            path.startswith("price.")
            and after is not None
            and _to_decimal(after) is None
        ):
            raise _fail("VALIDATION_FAILED", f"{path} is not a decimal", 422)
    return changed


def _apply_correction(deal: Deal, field_path: str, after: Any) -> None:
    if field_path == "title":
        deal.title = after
    elif field_path == "category":
        deal.category_slug = after
    elif field_path == "attributes":
        deal.attributes = after
    elif field_path == "price.current":
        deal.price_current = _to_decimal(after) or Decimal("0.00")
    elif field_path == "price.list":
        deal.price_list = _to_decimal(after)


# --------------------------------------------------------------------------- #
# Publish, retry, reject
# --------------------------------------------------------------------------- #


@router.post("/{deal_id}/publish")
def publish_deal(
    deal_id: uuid.UUID,
    body: dict,
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    csrf_token: CsrfHeader = None,
):
    session_row, user = context
    check_csrf(session_row, csrf_token)

    deal, _merchant = _load(db, deal_id)
    if deal.status == "published":
        raise _fail("ALREADY_PUBLISHED", "Deal is already published", 409)

    confirmed = body.get("confirmed") or {}
    if (
        confirmed.get("merchant_id") != deal.merchant_id
        or confirmed.get("price_current") != _money(deal.price_current)
        or confirmed.get("currency") != deal.price_currency
    ):
        raise _fail(
            "CRITICAL_NOT_CONFIRMED",
            "Confirmed merchant/price/currency must match",
            422,
        )

    # Ensure category/attributes are persisted in taxonomy before publish
    try:
        sync_taxonomy(db, deal.category_slug, list(deal.attributes or []))
    except Exception:
        pass

    now = _now()
    deal.status = "published"
    deal.published_at = now
    deal.updated_at = now
    deal.confirmed_critical = True
    deal.reviewed_by = user.id if user else None
    deal.reviewed_at = now
    # If deal was submitted anonymously but published by authenticated user, attribute submission to publisher
    if user is not None and deal.submitted_by_user_id is None:
        deal.submitted_by_user_id = user.id
    # Embedded at publish, per the column comment — and at publish rather than
    # at submit because the reviewer's corrections are part of what the deal
    # means. Same space as the taste vectors, so `<=>` can compare them.
    deal.embedding = embed_deal(  # type: ignore[assignment]
        deal.title,
        deal.category_slug,
        list(deal.attributes or []),
        deal.brand_slug,
        deal.merchant_id,
        deal.description,
    )
    db.flush()

    # --- Auto-save published deal for submitting/publishing user as first preferred ---
    # Requirement: submit -> feed + saved as first preferred
    # Use nested transaction (savepoint) so failure in side-effects does NOT rollback core publish fields
    try:
        if user is not None:
            try:
                with db.begin_nested():
                    from features.feed.backend.models import (
                        BehavioralEvent,
                        UserDealState,
                    )

                    existing_state = db.get(UserDealState, (user.id, deal.deal_id))
                    if existing_state is None:
                        db.add(
                            UserDealState(
                                user_id=user.id,
                                deal_id=deal.deal_id,
                                saved=True,
                                voted=False,
                                hidden=False,
                                opened_at=None,
                                updated_at=now,
                            )
                        )
                    else:
                        existing_state.saved = True  # type: ignore
                        existing_state.updated_at = now  # type: ignore

                    # Record behavioral event for collab/vector
                    try:
                        db.add(
                            BehavioralEvent(
                                user_id=user.id,
                                deal_id=deal.deal_id,
                                action="save",
                                client_event_id=f"publish-save-{deal.deal_id}",
                                occurred_at=now,
                                created_at=now,
                            )
                        )
                    except Exception:
                        pass

                    # Merge category/attrs into taste profile for personalization
                    try:
                        from features.profile.backend.models import TasteProfile
                        from features.profile.backend.embedding import (
                            compute_explicit_vector,
                            compute_taste_vector,
                        )
                        from backend.app.core.wire import utcnow

                        profile = db.get(TasteProfile, user.id)
                        if profile is not None:
                            existing_cats = set(
                                c.lower() for c in (profile.categories or [])
                            )
                            new_cat = (
                                deal.category_slug.lower()
                                if deal.category_slug
                                else None
                            )
                            added = False
                            if new_cat and new_cat not in existing_cats:
                                profile.categories = list(profile.categories or []) + [
                                    deal.category_slug
                                ]  # type: ignore
                                added = True
                            existing_attrs = set(
                                a.lower() for a in (profile.attributes or [])
                            )
                            for attr in deal.attributes or []:
                                if attr.lower() not in existing_attrs:
                                    profile.attributes = list(
                                        profile.attributes or []
                                    ) + [attr]  # type: ignore
                                    existing_attrs.add(attr.lower())
                                    added = True
                            if added:
                                explicit_vec = compute_explicit_vector(
                                    list(profile.categories or []),
                                    list(profile.attributes or []),
                                    list(profile.brands or []),
                                    list(profile.merchants or []),
                                    str(profile.price_min)
                                    if profile.price_min is not None
                                    else None,
                                    str(profile.price_max)
                                    if profile.price_max is not None
                                    else None,
                                    profile.currency,
                                    profile.budget_preference,
                                )
                                profile.explicit_vector = explicit_vec  # type: ignore
                                profile.taste_vector = compute_taste_vector(
                                    explicit_vec, None
                                )  # type: ignore
                                profile.updated_at = utcnow()  # type: ignore
                                profile.version = (profile.version or 0) + 1  # type: ignore
                    except Exception:
                        # Taste merge is best-effort, don't break savepoint for it
                        pass
            except Exception:
                # Side-effects failed, but core publish (status, embedding, reviewed_by etc) already flushed
                # and remains – nested rollback only undid the savepoint
                pass
    except Exception:
        # Never break publish – side-effects are best-effort
        pass

    # §6.6: alerts are new_deals_only, so publish is the moment they can fire.
    from features.alerts.backend.matching import match_new_deal

    matched = match_new_deal(db, deal)
    return {
        "deal_id": str(deal.deal_id),
        "status": "published",
        "alerts_matched": matched,
        "saved": True,
    }


@router.post("/{deal_id}/retry")
def retry_deal(deal_id: uuid.UUID, db: Annotated[Session, Depends(get_session)]):
    deal, _ = _load(db, deal_id)
    if deal.retry_count >= MAX_RETRIES:
        raise _fail("RETRY_LIMIT_EXCEEDED", f"Max {MAX_RETRIES} retries", 429)
    deal.retry_count += 1
    deal.status = "extracting"
    deal.updated_at = _now()
    return {
        "deal_id": str(deal.deal_id),
        "status": "extracting",
        "poll_url": f"/v1/deals/{deal.deal_id}",
        "poll_after_ms": 1500,
    }


@router.post("/{deal_id}/reject")
def reject_deal(deal_id: uuid.UUID, db: Annotated[Session, Depends(get_session)]):
    deal, _ = _load(db, deal_id)
    deal.status = "rejected"
    deal.updated_at = _now()
    return {"deal_id": str(deal.deal_id), "status": "rejected"}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _load(db: Session, deal_id: uuid.UUID) -> tuple[Deal, Merchant]:
    row = db.execute(
        sa.select(Deal, Merchant)
        .join(Merchant, Merchant.id == Deal.merchant_id)
        .where(Deal.deal_id == deal_id)
    ).first()
    if row is None:
        raise _fail("NOT_FOUND", "Deal not found", 404)
    return row[0], row[1]


def _deals_cursor(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    """Decode a `list_deals` keyset position, or None to start at the newest row.

    A malformed cursor is rejected rather than silently restarting the scan: a
    client that pages with a corrupted token should hear about it, not receive
    page one again and loop forever.
    """
    payload = decode_cursor(cursor)
    if not payload:
        return None

    try:
        seen_at = datetime.fromisoformat(str(payload.get("ts")))
        deal_id = uuid.UUID(str(payload.get("id")))
    except (TypeError, ValueError) as exc:
        raise APIError(
            ErrorCode.VALIDATION_FAILED,
            "Cursor is not valid. Restart pagination without a cursor.",
            field="cursor",
        ) from exc

    # `created_at` is timestamptz; comparing it against a naive value would
    # raise in the driver rather than return a wrong page, but assume UTC to
    # match how rfc3339() reads naive timestamps elsewhere.
    if seen_at.tzinfo is None:
        seen_at = seen_at.replace(tzinfo=timezone.utc)
    return seen_at, deal_id


def _deal_payload(deal: Deal, merchant: Merchant) -> dict:
    """
    Payload for poll endpoint – now includes attributes and brand to ensure
    correct fields are visible to the modal preview (LLM-aware extraction).
    """
    return {
        "deal_id": str(deal.deal_id),
        "title": _unescape_recursive(deal.title) or deal.title,
        "merchant": {"id": merchant.id, "name": merchant.name},
        "price": {
            "current": _money(deal.price_current),
            "list": _money(deal.price_list),
            "currency": deal.price_currency,
        },
        "category": deal.category_slug,
        "attributes": list(deal.attributes or []),
        "brand_slug": deal.brand_slug,
        "description": getattr(deal, "description", None),
        "canonical_url": deal.canonical_url,
        "fingerprint": deal.fingerprint,
        "status": deal.status,
        "updated_at": rfc3339(deal.updated_at),
    }


def _refresh_fingerprint(deal: Deal) -> None:
    deal.fingerprint = fingerprint_for(
        deal.canonical_url,
        deal.title,
        _money(deal.price_current) or "0.00",
        deal.merchant_id,
    )


def _money(value: Decimal | str | None) -> str | None:
    if value is None:
        return None
    parsed = _to_decimal(value)
    return None if parsed is None else f"{parsed:.2f}"


def _to_decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _now() -> datetime:
    return datetime.now(timezone.utc)
