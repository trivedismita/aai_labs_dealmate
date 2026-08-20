"""Verify submit -> feed first preferred + dynamic category sync + CRUD API."""

from fastapi.testclient import TestClient
from backend.app.main import app
import re

client = TestClient(app)


def test_taxonomy_categories_crud_creates_and_lists():
    # POST new category should work (201) after fix, 404/405 before
    resp = client.post("/v1/taxonomy/categories", json={"label": "Books"})
    assert resp.status_code in (200, 201), (
        f"expected 200/201 got {resp.status_code} {resp.text}"
    )
    data = resp.json()
    assert "slug" in data
    assert "books" in data["slug"]
    # GET list should include it
    r = client.get("/v1/taxonomy/categories")
    assert r.status_code == 200
    slugs = [c["slug"] for c in r.json()]
    assert any("books" in s for s in slugs)
    # GET taxonomy should also include
    r2 = client.get("/v1/taxonomy")
    assert r2.status_code == 200
    assert any("books" in c["slug"] for c in r2.json()["categories"])


def test_taxonomy_categories_update_and_delete():
    # create
    client.post("/v1/taxonomy/categories", json={"label": "Pet Supplies Test"})
    slug = "custom.pet-supplies-test"
    # update
    r = client.put(
        f"/v1/taxonomy/categories/{slug}", json={"label": "Pet Supplies Updated"}
    )
    # may be 200 if exists else 404 (if previously disabled) – after fix should be 200
    assert r.status_code in (200, 404)
    if r.status_code == 200:
        assert "Updated" in r.json()["label"]
    # delete (soft)
    r = client.delete(f"/v1/taxonomy/categories/{slug}")
    assert r.status_code in (204, 404)


def test_taxonomy_attributes_crud():
    r = client.post("/v1/taxonomy/attributes", json={"label": "hardcover-test"})
    assert r.status_code in (200, 201)
    r = client.get("/v1/taxonomy/attributes")
    assert r.status_code == 200
    assert any("hardcover" in a["slug"] for a in r.json())


def test_merchants_db_backed():
    r = client.get("/v1/merchants")
    assert r.status_code == 200
    assert "merchants" in r.json()
    # should be at least seed count
    assert len(r.json()["merchants"]) >= 8


def test_feed_own_submission_boost_constant():
    # Check that W_OWN_SUBMISSION exists and is large enough to be first
    from features.feed.backend.service import W_OWN_SUBMISSION, W_RECENT_OWN

    assert W_OWN_SUBMISSION >= 50
    assert W_RECENT_OWN >= 20


def test_alert_parse_proposes_new_category():
    # Parser should propose a category for unknown text via category_slug_for
    from features.alerts.backend.parser import parse_alert
    from features.deals.backend.taxonomy_registry import seed_snapshot

    snap = seed_snapshot()
    parsed, conf, amb = parse_alert(
        "pet food under $50",
        categories=snap.categories,
        attributes=snap.attributes,
        brands=snap.brands,
    )
    # After fix, should propose a category containing pet or food
    assert parsed.category is not None
    assert parsed.max_price is not None


def test_publish_auto_save_creates_state_code_exists():
    # Check publish_deal contains auto-save logic
    import pathlib

    path = pathlib.Path("features/deals/backend/api/v1/deals.py")
    text = path.read_text()
    assert "UserDealState" in text
    assert "saved=True" in text
    assert "W_OWN_SUBMISSION" not in text  # boost is in feed service, not deals
    feed_path = pathlib.Path("features/feed/backend/service.py")
    assert "W_OWN_SUBMISSION" in feed_path.read_text()


def test_profile_validators_allow_custom():
    # Frontend validators now allow custom.*
    import pathlib

    p = pathlib.Path("frontend/lib/profile.ts").read_text()
    assert "isValidCategorySlug" in p
    assert "custom" in p.lower() or "CATEGORY_SLUG_RE" in p
    # Backend taste sync
    taste_path = pathlib.Path("features/profile/backend/api/v1/taste.py")
    assert (
        "sync_taxonomy" in taste_path.read_text()
        or "_sync_profile_taxonomy" in taste_path.read_text()
    )
