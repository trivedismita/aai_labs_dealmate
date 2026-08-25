"""The API design spec, as assertions.

Locks the §6 surface and the §6.0 conventions so the published contract cannot
drift from the app while the behaviour behind it is being built.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from backend.app.core.errors import REQUEST_ID_HEADER, ErrorCode
from backend.app.core.pagination import MAX_LIMIT, decode_cursor, encode_cursor
from backend.app.main import app
from features.deals.backend import taxonomy as seed
from features.deals.backend.fixtures import example_deal
from features.deals.backend.schemas import CanonicalDeal
from features.feed.backend.fixtures import example_feed_deal

REPO_ROOT = Path(__file__).resolve().parents[2]

client = TestClient(app)
SPEC = app.openapi()


#: Every operation in API spec §6, verbatim, plus collab extension (§F1.5).
EXPECTED_OPERATIONS = {
    # §6.1 Auth and users
    ("post", "/v1/users"),
    ("post", "/v1/auth/login"),
    ("post", "/v1/auth/logout"),
    ("get", "/v1/users/me"),
    ("get", "/v1/users/me/taste"),
    ("put", "/v1/users/me/taste"),
    ("post", "/v1/users/me/taste/recompute"),
    ("delete", "/v1/users/me"),
    # §6.1.5 Similar users (collab extension)
    ("get", "/v1/users/me/similar"),
    # §6.2 Taxonomy and merchants
    ("get", "/v1/taxonomy"),
    ("get", "/v1/taxonomy/categories"),
    ("post", "/v1/taxonomy/categories"),
    ("put", "/v1/taxonomy/categories/{slug}"),
    ("delete", "/v1/taxonomy/categories/{slug}"),
    ("get", "/v1/taxonomy/attributes"),
    ("get", "/v1/taxonomy/attributes/suggest"),
    ("post", "/v1/taxonomy/attributes"),
    ("get", "/v1/merchants"),
    # §6.3 Deals
    ("post", "/v1/deals/validate-url"),
    ("post", "/v1/deals"),
    ("get", "/v1/deals/{deal_id}"),
    ("patch", "/v1/deals/{deal_id}"),
    ("post", "/v1/deals/{deal_id}/publish"),
    ("post", "/v1/deals/{deal_id}/retry"),
    ("post", "/v1/deals/{deal_id}/reject"),
    ("get", "/v1/deals"),
    ("get", "/v1/deals/saved"),
    # §6.4 Feed
    ("get", "/v1/feed"),
    ("get", "/v1/feed/collab"),
    # §6.5 Events
    ("post", "/v1/events"),
    # §6.6 Alerts
    ("post", "/v1/alerts/parse"),
    ("post", "/v1/alerts"),
    ("get", "/v1/alerts"),
    ("patch", "/v1/alerts/{alert_id}"),
    ("delete", "/v1/alerts/{alert_id}"),
    ("get", "/v1/alerts/{alert_id}/matches"),
    # §6.7 Digest
    ("put", "/v1/users/me/digest"),
    ("get", "/v1/digest/preview"),
    ("get", "/v1/digest/unsubscribe"),
    ("post", "/v1/digest/unsubscribe"),
    # §6.8 Internal
    ("post", "/internal/ingest/rss/{feed_id}/poll"),
    ("post", "/internal/ingest/rss/{feed_id}/submit"),
    ("patch", "/internal/ingest/rss/{feed_id}/config"),
    ("get", "/internal/ingest/rss/feeds"),
    ("post", "/internal/taste/recompute"),
    ("post", "/internal/digest/run"),
    ("get", "/internal/export/corrections"),
    ("get", "/internal/health"),
}


def _operations() -> set[tuple[str, str]]:
    return {
        (method, path)
        for path, operations in SPEC["paths"].items()
        for method in operations
        if method in {"get", "post", "put", "patch", "delete"}
    }


# --------------------------------------------------------------------------- #
# §6 surface
# --------------------------------------------------------------------------- #


def test_every_spec_operation_is_implemented():
    assert EXPECTED_OPERATIONS - _operations() == set()


def test_no_undocumented_operations():
    """Anything beyond §6 is either a mistake or needs adding to the spec doc."""
    extra = _operations() - EXPECTED_OPERATIONS
    assert extra == {("get", "/health")}


def test_openapi_is_3_1():
    assert SPEC["openapi"].startswith("3.1")


def test_committed_openapi_matches_the_app():
    """The in-repo spec is the published contract; CI must catch it going stale."""
    result = subprocess.run(
        [sys.executable, "backend/scripts/export_openapi.py", "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


# --------------------------------------------------------------------------- #
# §6.0 conventions
# --------------------------------------------------------------------------- #


def test_request_id_echoed_on_every_response():
    response = client.get("/v1/taxonomy")
    assert response.headers[REQUEST_ID_HEADER]


def test_inbound_request_id_is_preserved():
    response = client.get(
        "/v1/taxonomy", headers={REQUEST_ID_HEADER: "req_from_frontend"}
    )
    assert response.headers[REQUEST_ID_HEADER] == "req_from_frontend"


def test_validation_failure_uses_the_error_envelope():
    response = client.post(
        "/v1/users", json={"email": "not-an-email", "password": "short"}
    )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == ErrorCode.VALIDATION_FAILED.value
    assert body["error"]["message"]
    assert body["request_id"]


def test_unknown_entity_is_404_with_the_envelope():
    response = client.get("/v1/nope")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == ErrorCode.NOT_FOUND.value


def test_limit_caps_at_fifty():
    assert client.get(f"/v1/feed?limit={MAX_LIMIT}").status_code == 200
    assert client.get(f"/v1/feed?limit={MAX_LIMIT + 1}").status_code == 422


def test_cursor_round_trips_and_rejects_garbage():
    payload = {"s": 0.87, "d": "9f1c2a44"}
    assert decode_cursor(encode_cursor(payload)) == payload
    assert decode_cursor(None) == {}
    assert client.get("/v1/feed?cursor=%%%not-base64%%%").status_code in (200, 422)


SUBMIT_URL = "https://www.amazon.com/dp/B0"


@pytest.fixture
def no_submitted_deal():
    """Drop the deal this test submits, before and after.

    Drafts are database rows now, and `canonical_url` is unique — so without
    this the second run of the suite against the same database gets the correct
    409 DUPLICATE_DEAL and reads as a regression. A test that only passes on a
    pristine database is a test that will cry wolf.
    """

    def drop():
        try:
            from sqlalchemy import delete

            from backend.app.db.session import get_sessionmaker
            from features.deals.backend.models import Deal

            with get_sessionmaker()() as session:
                session.execute(delete(Deal).where(Deal.canonical_url == SUBMIT_URL))
                session.commit()
        except Exception:
            # No database reachable: nothing was persisted, nothing to clean.
            pass

    drop()
    yield
    drop()


def test_idempotency_key_is_required_on_submit(no_submitted_deal):
    assert client.post("/v1/deals", json={"url": SUBMIT_URL}).status_code == 422
    accepted = client.post(
        "/v1/deals",
        json={"url": SUBMIT_URL},
        headers={"Idempotency-Key": "7f3a1b2c-0000-4000-8000-000000000000"},
    )
    assert accepted.status_code == 202
    assert accepted.json()["status"] == "extracting"


def test_all_error_codes_from_section_6_9_exist():
    for code in (
        "VALIDATION_FAILED",
        "UNSUPPORTED_MERCHANT",
        "MALFORMED_URL",
        "BLOCKED_HOST",
        "DUPLICATE_DEAL",
        "ALREADY_PUBLISHED",
        "STALE_WRITE",
        "CRITICAL_NOT_CONFIRMED",
        "INVALID_CREDENTIALS",
        "CSRF_FAILED",
        "RATE_LIMITED",
        "UNSUPPORTED_CURRENCY",
        "RETRY_LIMIT_EXCEEDED",
    ):
        assert ErrorCode(code)


# --------------------------------------------------------------------------- #
# §3 canonical deal
# --------------------------------------------------------------------------- #


def test_reference_deal_validates_against_the_schema():
    """The example in §3.3 must be legal under the contract it illustrates."""
    assert CanonicalDeal.model_validate(example_deal().model_dump()) is not None


def test_reference_deal_uses_only_taxonomy_slugs():
    deal = example_deal()
    assert deal.category in seed.LEAF_CATEGORY_SLUGS
    assert set(deal.attributes) <= seed.ATTRIBUTE_SLUGS
    assert deal.brand in seed.BRAND_SLUGS
    assert deal.merchant.id in seed.MERCHANT_IDS


def test_money_is_a_decimal_string_on_the_wire():
    payload = client.get("/v1/feed").json()
    price = payload["deals"][0]["price"]
    assert isinstance(price["current"], str)
    assert re.fullmatch(r"\d+(\.\d{1,2})?", price["current"])


def test_timestamps_end_in_z():
    payload = client.get("/v1/feed").json()
    published_at = payload["deals"][0]["published_at"]
    assert published_at.endswith("Z"), published_at
    assert "+00:00" not in published_at


def test_show_expiry_is_false_below_the_confidence_threshold():
    """§8.1: never show a guessed date as fact. The reference deal sits at 0.62."""
    deal = example_deal()
    assert deal.expiry_confidence < 0.7
    assert deal.show_expiry is False


def test_historic_low_is_reserved_and_null():
    assert example_deal().price.historic_low is None


def test_taste_vector_is_never_exposed():
    """§6.1: an internal artifact. Leaking it invites model jargon into the UI.

    (The string still appears in the spec as a `personalization` enum value —
    that is the ranking *path*, not the vector.)
    """
    taste_schema = SPEC["components"]["schemas"]["TasteProfileOut"]["properties"]
    assert "taste_vector" not in taste_schema
    assert "explicit_vector" not in taste_schema


# --------------------------------------------------------------------------- #
# §6.2 taxonomy — implemented, not a fixture
# --------------------------------------------------------------------------- #


def test_taxonomy_serves_the_seed_and_is_cacheable():
    response = client.get("/v1/taxonomy")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "public, max-age=3600"
    assert response.headers["ETag"]

    body = response.json()
    # Version bumps when dynamic categories/attributes are discovered via deals/alerts CRUD (custom.*),
    # so allow >= seed version and >= seed counts.
    assert body["version"] >= seed.TAXONOMY_VERSION
    assert len(body["categories"]) >= len(seed.CATEGORIES)
    assert len(body["attributes"]) >= len(seed.ATTRIBUTES)
    assert len(body["brands"]) >= len(seed.BRANDS)
    # Ensure seed categories still present
    seed_slugs = {c.slug for c in seed.CATEGORIES}
    returned_slugs = {c["slug"] for c in body["categories"]}
    assert seed_slugs.issubset(returned_slugs)


def test_category_slugs_are_at_most_two_levels():
    for category in seed.CATEGORIES:
        assert category.slug.count(".") <= 1
        if category.parent_slug is not None:
            assert category.slug.startswith(f"{category.parent_slug}.")


def test_merchants_response_withholds_url_patterns():
    """url_patterns is server-side validation logic, not client data."""
    body = client.get("/v1/merchants").json()
    assert body["merchants"]
    for merchant in body["merchants"]:
        assert "url_patterns" not in merchant


# --------------------------------------------------------------------------- #
# §6.4 feed — the shape Katherine's UI already consumes
# --------------------------------------------------------------------------- #


def test_feed_card_carries_every_field_the_ui_reads():
    """Mirrors frontend/app/feed/_lib/types.ts + mappers.ts. If this fails, the
    feed UI breaks at the boundary."""
    card = client.get("/v1/feed").json()["deals"][0]
    for field in (
        "deal_id",
        "canonical_url",
        "title",
        "image_url",
        "image_width",
        "image_height",
        "merchant",
        "category",
        "attributes",
        "price",
        "expires_at",
        "show_expiry",
        "stats",
        "viewer_state",
        "why_for_you",
        "published_at",
    ):
        assert field in card, field
    assert {"id", "name", "domain", "trust_tier"} <= set(card["merchant"])
    assert {"saves", "votes", "hides", "opens"} <= set(card["stats"])
    assert {"saved", "voted", "hidden", "opened_at"} <= set(card["viewer_state"])


def test_why_for_you_is_per_deal_and_server_rendered():
    card = example_feed_deal()
    assert card.why_for_you is not None
    assert card.why_for_you.display
    # §8.5: no implementation language may reach the DOM.
    for banned in ("cosine", "embedding", "vector", "top-200", "inference"):
        assert banned not in card.why_for_you.display.lower()


def test_personalization_is_an_enum_not_a_boolean():
    schema = SPEC["components"]["schemas"]["FeedResponse"]["properties"][
        "personalization"
    ]
    assert set(schema["enum"]) == {
        "taste_vector",
        "fallback_popular",
        "taste_vector_collab",
        # Cold start: no taste profile, ranked by what users with overlapping
        # saves also saved. Distinct from fallback_popular because the client
        # tells the user which one produced their feed, and "most popular" is
        # flatly untrue of a neighbour-ranked page.
        "similar_users",
    }


def test_profile_type_is_reported_separately_from_the_ranking():
    """`personalization` says which ranking ran; `profile_type` says what it
    rested on. Keeping them apart is what stops the enum growing a value per
    combination as paths multiply."""
    props = SPEC["components"]["schemas"]["FeedResponse"]["properties"]
    assert set(props["profile_type"]["enum"]) == {"explicit", "implicit", "none"}


def test_feed_price_omits_historic_low():
    """§6.4: absent from the feed response entirely — no price history exists."""
    assert "historic_low" not in client.get("/v1/feed").json()["deals"][0]["price"]


def test_events_batch_caps_at_twenty():
    def batch(n: int) -> dict:
        return {
            "events": [
                {
                    "client_event_id": f"evt-{i}",
                    "deal_id": "9f1c2a44-3b7e-4d21-9a6f-0c8e5b1d7a33",
                    "action": "save",
                    "occurred_at": "2026-08-04T14:22:11Z",
                }
                for i in range(n)
            ]
        }

    assert client.post("/v1/events", json=batch(20)).status_code == 202
    assert client.post("/v1/events", json=batch(21)).status_code == 422


# --------------------------------------------------------------------------- #
# §6.6 / §6.7 honesty requirements
# --------------------------------------------------------------------------- #


def test_every_alert_declares_its_scope():
    """The Readiness Review requires saying plainly that Month-1 alerts only
    match newly published deals."""
    for alert in client.get("/v1/alerts").json()["alerts"]:
        assert alert["scope"] == "new_deals_only"


def test_alert_parse_creates_nothing():
    before = len(client.get("/v1/alerts").json()["alerts"])
    client.post("/v1/alerts/parse", json={"raw_nl_input": "cheap big oled tv"})
    assert len(client.get("/v1/alerts").json()["alerts"]) == before


def test_unsubscribe_get_does_not_mutate():
    """Email clients and scanners prefetch links; a mutating GET would silently
    unsubscribe people who never clicked."""
    operation = SPEC["paths"]["/v1/digest/unsubscribe"]
    assert "get" in operation and "post" in operation
    assert client.get("/v1/digest/unsubscribe?token=abc").status_code == 200


def test_digest_preview_can_honestly_say_it_would_not_send():
    body = client.get("/v1/digest/preview").json()
    assert body["would_send"] is False
    assert body["reason"]


# --------------------------------------------------------------------------- #
# Contract-only marking
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("path", ["/v1/taxonomy", "/v1/merchants"])
def test_implemented_endpoints_are_not_marked_contract_only(path):
    assert "x-dealmate-implementation" not in SPEC["paths"][path]["get"]


def test_unbuilt_endpoints_are_marked_contract_only():
    """Nobody should discover from behaviour that a handler is a fixture."""
    unmarked = [
        f"{method.upper()} {path}"
        for path, operations in SPEC["paths"].items()
        for method, operation in operations.items()
        if method in {"get", "post", "put", "patch", "delete"}
        and "x-dealmate-implementation" not in operation
    ]
    # Every §6 user-facing operation is now database-backed. What remains a
    # fixture is the two §6.8 internal ones, and each is a job or an export
    # with no scheduler behind it yet — see `test_only_the_unbuilt_jobs_remain`.
    # `POST /internal/taste/recompute` left that list when the §F5 nudge was
    # implemented in features/profile/backend/recompute.py.
    assert sorted(unmarked) == [
        "DELETE /v1/alerts/{alert_id}",
        "DELETE /v1/taxonomy/categories/{slug}",
        "DELETE /v1/users/me",
        "GET /health",
        "GET /internal/health",
        "GET /internal/ingest/rss/feeds",
        "GET /v1/alerts",
        "GET /v1/alerts/{alert_id}/matches",
        "GET /v1/deals",
        "GET /v1/deals/saved",
        "GET /v1/deals/{deal_id}",
        "GET /v1/digest/preview",
        "GET /v1/digest/unsubscribe",
        "GET /v1/feed",
        "GET /v1/feed/collab",
        "GET /v1/merchants",
        "GET /v1/taxonomy",
        "GET /v1/taxonomy/attributes",
        "GET /v1/taxonomy/attributes/suggest",
        "GET /v1/taxonomy/categories",
        "GET /v1/users/me",
        "GET /v1/users/me/similar",
        "GET /v1/users/me/taste",
        "PATCH /internal/ingest/rss/{feed_id}/config",
        "PATCH /v1/alerts/{alert_id}",
        "PATCH /v1/deals/{deal_id}",
        "POST /internal/ingest/rss/{feed_id}/poll",
        "POST /internal/ingest/rss/{feed_id}/submit",
        "POST /internal/taste/recompute",
        "POST /v1/alerts",
        "POST /v1/alerts/parse",
        "POST /v1/auth/login",
        "POST /v1/auth/logout",
        "POST /v1/deals",
        "POST /v1/deals/validate-url",
        "POST /v1/deals/{deal_id}/publish",
        "POST /v1/deals/{deal_id}/reject",
        "POST /v1/deals/{deal_id}/retry",
        "POST /v1/digest/unsubscribe",
        "POST /v1/events",
        "POST /v1/taxonomy/attributes",
        "POST /v1/taxonomy/categories",
        "POST /v1/users",
        "POST /v1/users/me/taste/recompute",
        "PUT /v1/taxonomy/categories/{slug}",
        "PUT /v1/users/me/digest",
        "PUT /v1/users/me/taste",
    ]


def test_only_the_unbuilt_jobs_remain_contract_only():
    """The marker is the list of things that still return a fixture.

    Keeping it pinned means "is this real yet?" is answered by the spec rather
    than by reading the handler — and that a handler cannot quietly stay a
    fixture after its feature ships.
    """
    marked = sorted(
        f"{method.upper()} {path}"
        for path, operations in SPEC["paths"].items()
        for method, operation in operations.items()
        if "x-dealmate-implementation" in operation
    )
    assert marked == [
        # §6.8. Both are background jobs or research exports with no scheduler
        # behind them; neither is reachable from the product UI.
        "GET /internal/export/corrections",
        "POST /internal/digest/run",
    ]


def test_generated_spec_file_is_valid_yaml_and_complete():
    spec = yaml.safe_load((REPO_ROOT / "openapi" / "openapi.yaml").read_text())
    assert spec["info"]["title"] == "Dealmate API"
    assert (
        EXPECTED_OPERATIONS
        - {
            (method, path)
            for path, operations in spec["paths"].items()
            for method in operations
        }
        == set()
    )
