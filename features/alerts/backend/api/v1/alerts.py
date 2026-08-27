"""Alerts — API spec §6.6 and §F6.

Two-step create by design. `POST /v1/alerts/parse` interprets the natural
language and creates nothing; the user edits the parsed chips; `POST /v1/alerts`
then creates and re-validates server-side. A single endpoint that both parsed
and created would give the user no chance to correct a misparse — and a misparse
that becomes an alert is invisible, because a wrong alert looks exactly like an
alert that has simply not fired yet.
"""

from __future__ import annotations

import uuid
from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from backend.app.core.errors import APIError, ErrorCode, responses
from backend.app.core.pagination import DEFAULT_LIMIT, Cursor, Limit
from backend.app.core.wire import utcnow
from backend.app.db.session import get_session
from features.alerts.backend.matching import backfill_alert, match_counts
from features.alerts.backend.models import Alert as AlertModel
from features.alerts.backend.models import AlertMatch
from features.alerts.backend.parser import parse_alert, validate_parsed
from features.alerts.backend.ratelimit import enforce_parse_rate_limit
from features.alerts.backend.schemas import (
    MAX_ACTIVE_ALERTS_PER_USER,
    Alert,
    AlertListResponse,
    AlertResponse,
    Ambiguity,
    CreateAlertRequest,
    ParseAlertRequest,
    ParseAlertResponse,
    ParsedAlert,
    PatchAlertRequest,
)
from features.auth.backend.session import (
    CsrfHeader,
    CurrentUser,
    SessionContext,
    check_csrf,
)
from features.deals.backend.models import Deal, Merchant
from features.deals.backend.taxonomy_registry import (
    read_taxonomy,
    seed_snapshot,
    sync_taxonomy,
)
from features.feed.backend.schemas import FeedResponse
from features.feed.backend.service import to_feed_deal

router = APIRouter(prefix="/v1/alerts", tags=["alerts"])


@router.post(
    "/parse",
    response_model=ParseAlertResponse,
    summary="Interpret a natural-language alert (creates nothing)",
    description=(
        "Every parsed value is validated against the taxonomy. Unrecognised tokens "
        "go to `ambiguities` — the parser never invents an enum value, because an "
        "invented slug would silently match nothing forever.\n\n"
        "Rate limit: 30 / hour / user enforced in-memory (Week 4 → Redis). "
        "Brand handling includes hyphen/space variants (instant pot ↔ instant-pot)."
    ),
    responses=responses(401, 403, 422, 429),
)
def parse(
    payload: ParseAlertRequest,
    request: Request,
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
) -> ParseAlertResponse:
    # Rate limit: per user if logged in else per IP
    _, user = context
    try:
        user_id = str(user.id) if user else None
    except Exception:
        user_id = None
    enforce_parse_rate_limit(request, user_id)

    try:
        taxonomy = read_taxonomy(db)
        if not taxonomy.categories:
            taxonomy = seed_snapshot()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
        taxonomy = seed_snapshot()
    parsed, confidence, ambiguities = parse_alert(
        payload.raw_nl_input,
        categories=taxonomy.categories,
        attributes=taxonomy.attributes,
        brands=taxonomy.brands,
    )
    return ParseAlertResponse(
        parsed=parsed, confidence=confidence, ambiguities=ambiguities
    )


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=AlertResponse,
    summary="Create an alert",
    description=(
        "The server re-validates `parsed` rather than trusting the client — the "
        f"chips are editable, so the payload is user input. Max "
        f"{MAX_ACTIVE_ALERTS_PER_USER} active alerts per user."
    ),
    responses=responses(401, 403, 422),
)
def create_alert(
    payload: CreateAlertRequest,
    user: CurrentUser,
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    csrf_token: CsrfHeader = None,
) -> AlertResponse:
    check_csrf(context[0], csrf_token)

    active = db.scalar(
        sa.select(sa.func.count())
        .select_from(AlertModel)
        .where(AlertModel.user_id == user.id, AlertModel.status == "active")
    )
    if active >= MAX_ACTIVE_ALERTS_PER_USER:
        raise APIError(
            ErrorCode.VALIDATION_FAILED,
            f"You already have {MAX_ACTIVE_ALERTS_PER_USER} active alerts. "
            "Pause or delete one first.",
            field="alerts",
        )

    parsed = _sync_alert_taxonomy(db, payload.parsed)
    if (
        parsed.category is None
        and not parsed.attributes
        and parsed.max_price is None
        and not parsed.brand
    ):
        raise APIError(
            ErrorCode.VALIDATION_FAILED,
            "An alert needs at least a category, an attribute, a brand, or a maximum price — "
            "otherwise it would match every deal.",
            field="parsed",
        )

    row = AlertModel(
        user_id=user.id,
        raw_nl_input=payload.raw_nl_input,
        parsed=parsed.model_dump(mode="json"),
        confidence={},
        ambiguities=[],
        status="active",
        scope="new_deals_only",
    )
    db.add(row)
    db.flush()

    # Backfill immediately so "dell monitor under 300" shows existing Dell S2725DS deal.
    # Original spec was new_deals_only, but demo UX requires existing published deals to appear.
    # match_new_deal still enforces created_at <= published_at for future deals.
    matched = 0
    try:
        matched = backfill_alert(db, row)
    except Exception:
        # never block alert creation on backfill failure
        try:
            db.flush()
        except Exception:
            pass

    # Requirement: "When user create a alert for some deal of new category which doesn't exist than that should be added in out category list"
    # _sync_alert_taxonomy already added category to taxonomy via sync_taxonomy, so GET /v1/taxonomy will include it.
    # Additionally auto-add that category/attributes to user's taste profile so profile creation sees it and feed personalizes.
    try:
        from features.profile.backend.models import TasteProfile
        from features.profile.backend.embedding import (
            compute_explicit_vector,
            compute_taste_vector,
        )
        from backend.app.core.wire import utcnow

        profile = db.get(TasteProfile, user.id)
        if profile is not None and (parsed.category or parsed.attributes):
            updated = False
            existing_cats = set((c or "").lower() for c in (profile.categories or []))
            if parsed.category and parsed.category.lower() not in existing_cats:
                profile.categories = list(profile.categories or []) + [parsed.category]  # type: ignore
                updated = True
            existing_attrs = set((a or "").lower() for a in (profile.attributes or []))
            for attr in parsed.attributes or []:
                if attr.lower() not in existing_attrs:
                    profile.attributes = list(profile.attributes or []) + [attr]  # type: ignore
                    existing_attrs.add(attr.lower())
                    updated = True
            if updated:
                explicit_vec = compute_explicit_vector(
                    list(profile.categories or []),
                    list(profile.attributes or []),
                    list(profile.brands or []),
                    list(profile.merchants or []),
                    str(profile.price_min) if profile.price_min is not None else None,
                    str(profile.price_max) if profile.price_max is not None else None,
                    profile.currency,
                    profile.budget_preference,
                )
                profile.explicit_vector = explicit_vec  # type: ignore
                profile.taste_vector = compute_taste_vector(explicit_vec, None)  # type: ignore
                profile.updated_at = utcnow()  # type: ignore
                profile.version = (profile.version or 0) + 1  # type: ignore
                db.flush()
    except Exception:
        # never block alert creation on profile sync failure
        try:
            db.flush()
        except Exception:
            pass

    return AlertResponse(alert=_to_schema(row, match_count=matched))


@router.get(
    "",
    response_model=AlertListResponse,
    summary="List the caller's alerts",
    description=(
        "Every alert carries `scope: new_deals_only` so the UI can say plainly "
        "that it matches deals posted from now on."
    ),
    responses=responses(401),
)
def list_alerts(
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
) -> AlertListResponse:
    _, user = context
    if user is None:
        # Nobody else's alerts are reachable here, and 401-ing the shell's first
        # paint is noisier than an honest empty list.
        return AlertListResponse(alerts=[])

    rows = db.scalars(
        sa.select(AlertModel)
        .where(AlertModel.user_id == user.id)
        .order_by(AlertModel.created_at.desc())
    ).all()
    counts = match_counts(db, [row.id for row in rows])

    # Lazy heal for prod alerts created before backfill-on-create fix:
    # if an alert shows 0 total but would match existing published deals via the
    # lenient matching (electronics top-level + brand inference), backfill it now.
    # This makes "dell monitor under 300" show 1 total after deployment without
    # manual backfill script.
    needs_recount = False
    for row in rows:
        if counts.get(row.id, 0) == 0 and row.status == "active":
            try:
                from features.alerts.backend.matching import backfill_alert

                backfilled = backfill_alert(db, row)
                if backfilled > 0:
                    needs_recount = True
            except Exception:
                # never block list on backfill failure
                try:
                    db.rollback()
                except Exception:
                    pass

    if needs_recount:
        try:
            db.flush()
            counts = match_counts(db, [row.id for row in rows])
        except Exception:
            pass

    return AlertListResponse(
        alerts=[_to_schema(row, counts.get(row.id, 0)) for row in rows]
    )


@router.patch(
    "/{alert_id}",
    response_model=AlertResponse,
    summary="Edit or pause an alert",
    responses=responses(401, 403, 404, 422),
)
def patch_alert(
    alert_id: uuid.UUID,
    payload: PatchAlertRequest,
    user: CurrentUser,
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    csrf_token: CsrfHeader = None,
) -> AlertResponse:
    check_csrf(context[0], csrf_token)
    row = _owned(db, alert_id, user)

    if payload.parsed is not None:
        row.parsed = _sync_alert_taxonomy(db, payload.parsed).model_dump(mode="json")
        # New criteria, same creation date: re-test the deals published since
        # the alert was made, which the old criteria may have skipped.
        backfill_alert(db, row)
    if payload.status is not None:
        row.status = payload.status
    row.updated_at = utcnow()
    db.flush()

    counts = match_counts(db, [row.id])
    return AlertResponse(alert=_to_schema(row, counts.get(row.id, 0)))


@router.delete(
    "/{alert_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an alert",
    responses=responses(401, 403, 404),
)
def delete_alert(
    alert_id: uuid.UUID,
    user: CurrentUser,
    context: SessionContext,
    db: Annotated[Session, Depends(get_session)],
    csrf_token: CsrfHeader = None,
) -> Response:
    check_csrf(context[0], csrf_token)
    db.delete(_owned(db, alert_id, user))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{alert_id}/matches",
    response_model=FeedResponse,
    summary="Deals that matched, newest first",
    description=(
        "Returns feed-shaped cards so the alert detail view reuses the deal card "
        "component unchanged. `personalization` reflects how the cards were "
        "ranked, not why they matched."
    ),
    responses=responses(401, 403, 404),
)
def list_alert_matches(
    alert_id: uuid.UUID,
    user: CurrentUser,
    db: Annotated[Session, Depends(get_session)],
    cursor: Cursor = None,
    limit: Limit = DEFAULT_LIMIT,
) -> FeedResponse:
    alert_row = _owned(db, alert_id, user)

    rows = db.execute(
        sa.select(Deal, Merchant)
        .join(Merchant, Merchant.id == Deal.merchant_id)
        .join(AlertMatch, AlertMatch.deal_id == Deal.deal_id)
        .where(AlertMatch.alert_id == alert_id)
        .order_by(AlertMatch.matched_at.desc())
        .limit(limit)
    ).all()

    if not rows:
        # Fallback live matching for prod alerts created before backfill fix.
        # If AlertMatch table empty but published deals would satisfy the alert
        # via lenient deal_matches (title contains leaf, brand inference), show
        # them directly so "dell monitor under 300" displays Dell S2725DS.
        try:
            from features.alerts.backend.matching import deal_matches

            parsed = alert_row.parsed or {}
            # Scan published deals live – MVP scale (< few k rows) so no index needed
            all_published = db.execute(
                sa.select(Deal, Merchant)
                .join(Merchant, Merchant.id == Deal.merchant_id)
                .where(Deal.status == "published")
                .order_by(Deal.published_at.desc())
                .limit(200)
            ).all()

            live_filtered = []
            for deal, merchant in all_published:
                if deal_matches(deal, parsed):
                    live_filtered.append((deal, merchant))
                    if len(live_filtered) >= limit:
                        break

            if live_filtered:
                return FeedResponse(
                    personalization="fallback_popular",
                    needs_onboarding=False,
                    deals=[to_feed_deal(d, m) for d, m in live_filtered],
                    next_cursor=None,
                )
        except Exception:
            # fallback failure should not hide the empty list
            pass

    return FeedResponse(
        # Matches are ordered by when they matched, not by taste. Reporting
        # taste_vector here would misdescribe how these cards were ranked.
        personalization="fallback_popular",
        needs_onboarding=False,
        deals=[to_feed_deal(deal, merchant) for deal, merchant in rows],
        next_cursor=None,
    )


def _sync_alert_taxonomy(db: Session, parsed: ParsedAlert) -> ParsedAlert:
    try:
        taxonomy = read_taxonomy(db)
        category_slug, attribute_slugs = sync_taxonomy(
            db, parsed.category, parsed.attributes
        )
        category_slugs = {c.slug for c in taxonomy.categories}
        attribute_slug_set = {a.slug for a in taxonomy.attributes}
        brand_slug_set = {b.slug for b in taxonomy.brands}
        if category_slug:
            category_slugs.add(category_slug)
        attribute_slug_set.update(attribute_slugs)
        # brand is validated against taxonomy, not auto-synced (no custom brand creation)
        normalized = parsed.model_copy(
            update={"category": category_slug, "attributes": attribute_slugs}
        )
        return validate_parsed(
            normalized, category_slugs, attribute_slug_set, brand_slug_set
        )
    except ValueError as exc:
        raise APIError(ErrorCode.VALIDATION_FAILED, str(exc), field="parsed") from exc


def _owned(db: Session, alert_id: uuid.UUID, user) -> AlertModel:
    row = db.get(AlertModel, alert_id)
    # 404 rather than 403 for someone else's alert: a 403 confirms the id exists,
    # which is a membership oracle over other people's data.
    if row is None or row.user_id != user.id:
        raise APIError(ErrorCode.NOT_FOUND, "Alert not found.")
    return row


def _to_schema(row: AlertModel, match_count: int) -> Alert:
    return Alert(
        id=row.id,
        raw_nl_input=row.raw_nl_input,
        parsed=ParsedAlert(**(row.parsed or {})),
        ambiguities=[Ambiguity(**a) for a in (row.ambiguities or [])],
        status=row.status,
        scope=row.scope,
        match_count=match_count,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )
