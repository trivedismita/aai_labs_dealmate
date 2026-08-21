"""Live-database tests for `GET /v1/deals` keyset pagination.

The endpoint used to hardcode `next_cursor: None` behind a 50-row cap, so the
50 newest deals were the only ones any client could reach. These tests lock the
two things a cursor has to get right on a table that is written to continuously:

- a full walk visits every row exactly once, and
- rows sharing a `created_at` are not skipped when a page boundary falls inside
  the group. That case is not hypothetical — one ingest run commits a whole
  feed at once, and the production table has dozens of tied timestamps.

Skipped unless `DEALMATE_TEST_DATABASE_URL` is set; CI sets it.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from backend.app.db.base import import_all_models
from backend.app.db.session import get_engine
from backend.app.main import app
from features.deals.backend.models import Deal
from features.deals.backend.service import fingerprint_for

DATABASE_URL = os.getenv("DEALMATE_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason="set DEALMATE_TEST_DATABASE_URL to run live pagination tests",
)

client = TestClient(app)


def walk(page_size: int) -> list[str]:
    """Page to exhaustion, returning deal ids in the order the API served them."""
    seen: list[str] = []
    cursor: str | None = None
    # A cursor that fails to advance would loop forever; bound the walk well
    # above any real page count so a regression fails loudly instead of hanging.
    for _ in range(500):
        query = f"/v1/deals?limit={page_size}" + (f"&cursor={cursor}" if cursor else "")
        body = client.get(query).json()
        seen.extend(d["deal_id"] for d in body["deals"])
        cursor = body["next_cursor"]
        if cursor is None:
            return seen
    raise AssertionError("pagination did not terminate")


@pytest.fixture
def tied_timestamps() -> list[uuid.UUID]:
    """Five deals sharing one `created_at`, newer than anything already stored.

    Written at the top of the ordering so they land inside the first pages,
    where a page size of 2 is guaranteed to split the group.
    """
    import_all_models()
    created = datetime.now(timezone.utc) + timedelta(days=365)
    ids = [uuid.uuid4() for _ in range(5)]

    with Session(get_engine()) as session:
        merchant_id = session.execute(sa.text("select id from merchants limit 1")).scalar()
        category = session.execute(sa.text("select slug from categories limit 1")).scalar()
        for index, deal_id in enumerate(ids):
            url = f"https://example.test/tie/{deal_id}"
            title = f"Tied timestamp deal {index}"
            session.add(
                Deal(
                    deal_id=deal_id,
                    canonical_url=url,
                    fingerprint=fingerprint_for(url, title, "9.99", merchant_id),
                    product_key=str(deal_id),
                    # Not "rss" — ck_deals_source_rss_has_feed would then demand
                    # a source_feed_id, and the feed registry is irrelevant here.
                    source_type="user_submit",
                    merchant_id=merchant_id,
                    title=title,
                    category_slug=category,
                    price_current=Decimal("9.99"),
                    price_currency="USD",
                    status="published",
                    published_at=created,  # ck_deals_published_has_timestamp
                    created_at=created,
                    updated_at=created,
                )
            )
        session.commit()

    yield ids

    with Session(get_engine()) as session:
        session.execute(sa.delete(Deal).where(Deal.deal_id.in_(ids)))
        session.commit()


def test_full_walk_visits_every_row_exactly_once():
    with Session(get_engine()) as session:
        total = session.execute(sa.select(sa.func.count()).select_from(Deal)).scalar()

    seen = walk(page_size=7)

    assert len(seen) == len(set(seen)), "pagination repeated a deal"
    assert len(seen) == total, f"walked {len(seen)} rows, table holds {total}"


def test_page_boundary_inside_tied_timestamps_skips_nothing(tied_timestamps):
    # Page size 2 against a group of 5 forces boundaries at offsets 2 and 4,
    # both inside the tie. Ordering on created_at alone drops the remainder.
    seen = set(walk(page_size=2))

    missing = [str(i) for i in tied_timestamps if str(i) not in seen]
    assert not missing, f"tied-timestamp rows lost across page boundary: {missing}"


def test_cursor_is_absent_on_the_last_page():
    with Session(get_engine()) as session:
        total = session.execute(sa.select(sa.func.count()).select_from(Deal)).scalar()

    # A page that exactly exhausts the table must not advertise another page.
    body = client.get(f"/v1/deals?limit={min(total, 50)}").json()
    if total <= 50:
        assert body["next_cursor"] is None
    else:
        assert body["next_cursor"] is not None


def test_malformed_cursor_is_rejected_rather_than_restarting():
    assert client.get("/v1/deals?cursor=not-a-real-cursor").status_code == 422
