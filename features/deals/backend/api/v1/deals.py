from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Header, HTTPException, Response, status

from features.deals.backend.service import (
    canonicalize_url,
    fingerprint_for,
    run_extraction_stub,
)

router = APIRouter(prefix="/v1/deals", tags=["deals"])

# In-memory store for brief PR (real DB wiring follows in next PR)
_DEALS: dict[str, dict] = {}
_IDEMPOTENCY: dict[str, str] = {}


@router.post("/validate-url")
def validate_url(body: dict):
    url = body.get("url", "")
    # allowlist regex only, no fetch
    allowed = re_match_allowlist(url)
    if allowed:
        try:
            canon = canonicalize_url(url)
        except ValueError:
            return {"valid": False, "reason": "Malformed URL"}
        return {"valid": True, "merchant_id": allowed, "canonical_url": canon}
    return {"valid": False, "reason": "Unsupported merchant"}


def re_match_allowlist(url: str) -> str | None:
    patterns = {
        "amazon": r"amazon\.com",
        "bestbuy": r"bestbuy\.com",
        "walmart": r"walmart\.com",
        "target": r"target\.com",
        "newegg": r"newegg\.com",
    }
    low = url.lower()
    for mid, pat in patterns.items():
        if re.search(pat, low):
            return mid
    return None


@router.post("", status_code=status.HTTP_202_ACCEPTED)
def create_deal(
    body: dict,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    if not idempotency_key:
        raise HTTPException(
            status_code=422,
            detail={
                "error": {
                    "code": "MISSING_IDEMPOTENCY_KEY",
                    "message": "Idempotency-Key required",
                }
            },
        )
    url = body.get("url")
    if not url:
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "VALIDATION_FAILED", "message": "url required"}},
        )
    # dedupe Idempotency-Key
    if idempotency_key in _IDEMPOTENCY:
        deal_id = _IDEMPOTENCY[idempotency_key]
        return {
            "deal_id": deal_id,
            "status": "extracting",
            "poll_url": f"/v1/deals/{deal_id}",
            "poll_after_ms": 1500,
        }
    # validate
    merchant = re_match_allowlist(url)
    if not merchant:
        raise HTTPException(
            status_code=422,
            detail={
                "error": {
                    "code": "VALIDATION_FAILED",
                    "message": "Unsupported merchant",
                }
            },
        )
    canon = canonicalize_url(url)
    # dedupe L1 canonical_url
    for d in _DEALS.values():
        if d["canonical_url"] == canon:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "DUPLICATE_DEAL",
                        "message": "Duplicate canonical_url",
                    }
                },
            )
    deal_id = str(uuid.uuid4())
    fp = fingerprint_for(canon, 'LG C4 65" OLED', "1197.99", merchant)
    stub = run_extraction_stub(deal_id)
    _DEALS[deal_id] = {
        "deal_id": deal_id,
        "url": url,
        "canonical_url": canon,
        "merchant_id": merchant,
        "fingerprint": fp,
        "status": "needs_review",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "title": 'LG C4 65" OLED evo 4K TV (OLED65C4PUA)',
        "price_current": "1197.99",
        "price_list": "2699.99",
        "price_currency": "USD",
        "category": "electronics.tv",
        "field_confidence": stub["field_confidence"],
        "evidence": stub["evidence"],
        "overall_confidence": stub["overall"],
    }
    _IDEMPOTENCY[idempotency_key] = deal_id
    response.headers["Location"] = f"/v1/deals/{deal_id}"
    return {
        "deal_id": deal_id,
        "status": "extracting",
        "poll_url": f"/v1/deals/{deal_id}",
        "poll_after_ms": 1500,
    }


@router.get("/{deal_id}")
def get_deal(deal_id: str):
    d = _DEALS.get(deal_id)
    if not d:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "NOT_FOUND", "message": "Deal not found"}},
        )
    # simulate extracting → needs_review after first poll
    if d["status"] == "extracting":
        d["status"] = "needs_review"
    return {
        "deal": {
            "deal_id": d["deal_id"],
            "title": d["title"],
            "merchant": {"id": d["merchant_id"], "name": d["merchant_id"].title()},
            "price": {
                "current": d["price_current"],
                "list": d["price_list"],
                "currency": d["price_currency"],
            },
            "category": d["category"],
            "canonical_url": d["canonical_url"],
            "fingerprint": d["fingerprint"],
            "status": d["status"],
            "updated_at": d["updated_at"],
        },
        "field_confidence": d["field_confidence"],
        "evidence": d["evidence"],
        "overall_confidence": d["overall_confidence"],
        "editable_fields": ["title", "price.current", "price.list", "category"],
        "critical_fields": ["merchant.id", "price.current", "price.currency"],
    }


@router.patch("/{deal_id}")
def patch_deal(
    deal_id: str,
    body: dict,
    if_unmodified_since: str | None = Header(default=None, alias="If-Unmodified-Since"),
):
    d = _DEALS.get(deal_id)
    if not d:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "NOT_FOUND", "message": "Deal not found"}},
        )
    if if_unmodified_since and if_unmodified_since != d["updated_at"]:
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "STALE_WRITE",
                    "message": "Deal modified since If-Unmodified-Since",
                }
            },
        )
    # apply patch (simplified)
    if "title" in body:
        d["title"] = body["title"]
    if "price" in body:
        d["price_current"] = body["price"].get("current", d["price_current"])
    d["updated_at"] = datetime.now(timezone.utc).isoformat()
    d["fingerprint"] = fingerprint_for(
        d["canonical_url"], d["title"], d["price_current"], d["merchant_id"]
    )
    return {
        "deal_id": deal_id,
        "status": d["status"],
        "updated_at": d["updated_at"],
        "corrections_logged": 1,
    }


@router.post("/{deal_id}/publish")
def publish_deal(deal_id: str, body: dict):
    d = _DEALS.get(deal_id)
    if not d:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "NOT_FOUND", "message": "Deal not found"}},
        )
    confirmed = body.get("confirmed", {})
    if (
        confirmed.get("merchant_id") != d["merchant_id"]
        or confirmed.get("price_current") != d["price_current"]
        or confirmed.get("currency") != d["price_currency"]
    ):
        raise HTTPException(
            status_code=422,
            detail={
                "error": {
                    "code": "CRITICAL_NOT_CONFIRMED",
                    "message": "Confirmed merchant/price/currency must match",
                }
            },
        )
    d["status"] = "published"
    d["published_at"] = datetime.now(timezone.utc).isoformat()
    return {"deal_id": deal_id, "status": "published"}


@router.post("/{deal_id}/retry")
def retry_deal(deal_id: str):
    d = _DEALS.get(deal_id)
    if not d:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "NOT_FOUND", "message": "Deal not found"}},
        )
    if d.get("retry_count", 0) >= 3:
        raise HTTPException(
            status_code=429,
            detail={
                "error": {"code": "RETRY_LIMIT_EXCEEDED", "message": "Max 3 retries"}
            },
        )
    d["retry_count"] = d.get("retry_count", 0) + 1
    d["status"] = "extracting"
    return {
        "deal_id": deal_id,
        "status": "extracting",
        "poll_url": f"/v1/deals/{deal_id}",
        "poll_after_ms": 1500,
    }


@router.post("/{deal_id}/reject")
def reject_deal(deal_id: str):
    d = _DEALS.get(deal_id)
    if not d:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "NOT_FOUND", "message": "Deal not found"}},
        )
    d["status"] = "rejected"
    return {"deal_id": deal_id, "status": "rejected"}


@router.get("")
def list_deals(limit: int = 20):
    items = list(_DEALS.values())[-limit:]
    return {"deals": items, "next_cursor": None}


@router.get("/saved")
def list_saved(limit: int = 20):
    # for now same as list, viewer_state saved filter is client-side
    items = [d for d in _DEALS.values() if d.get("status") == "published"][-limit:]
    return {"deals": items, "next_cursor": None}
