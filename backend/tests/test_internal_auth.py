"""The §6.8 internal surface is gated on a shared secret.

These endpoints were reachable from the internet with nothing but a tag calling
them "not public", and the deployed build serves /internal/ingest/* through
CloudFront. That was tolerable while every one of them returned a fixture. It
stopped being tolerable when /internal/taste/recompute started doing real work:
`{"force": true}` re-embeds every taste profile in the database, so an open
endpoint is a one-request amplification against the whole user table.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.core.security import INTERNAL_TOKEN_HEADER
from backend.app.main import app

TOKEN = "test-internal-token"

#: One per internal router, so a router added without the guard is caught here
#: rather than in production.
INTERNAL_ENDPOINTS = [
    ("post", "/internal/taste/recompute"),
    ("post", "/internal/digest/run"),
    ("get", "/internal/export/corrections"),
]


@pytest.fixture
def client():
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def token_set(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_TOKEN", TOKEN)


@pytest.mark.parametrize("method,path", INTERNAL_ENDPOINTS)
def test_internal_endpoints_reject_a_missing_token(client, token_set, method, path):
    assert getattr(client, method)(path).status_code == 403


@pytest.mark.parametrize("method,path", INTERNAL_ENDPOINTS)
def test_internal_endpoints_reject_a_wrong_token(client, token_set, method, path):
    response = getattr(client, method)(path, headers={INTERNAL_TOKEN_HEADER: "nope"})
    assert response.status_code == 403


@pytest.mark.parametrize("method,path", INTERNAL_ENDPOINTS)
def test_internal_endpoints_accept_the_configured_token(client, token_set, method, path):
    response = getattr(client, method)(path, headers={INTERNAL_TOKEN_HEADER: TOKEN})
    assert response.status_code != 403


def test_the_surface_is_closed_when_no_token_is_configured(client, monkeypatch):
    """Fails closed. Treating "unconfigured" as "open" is exactly how this
    surface came to be publicly reachable in the first place."""
    monkeypatch.delenv("INTERNAL_API_TOKEN", raising=False)
    response = client.post(
        "/internal/taste/recompute", headers={INTERNAL_TOKEN_HEADER: TOKEN}
    )
    assert response.status_code == 403
    assert "INTERNAL_API_TOKEN" in response.json()["error"]["message"]


def test_the_public_health_check_is_not_gated(client, token_set):
    """/internal/health is what a load balancer polls; gating it would take the
    service out of rotation rather than secure anything."""
    assert client.get("/internal/health").status_code == 200
    assert client.get("/health").status_code == 200


def test_the_product_surface_is_untouched_by_the_guard(client, token_set):
    """The guard is scoped to the internal routers — a regression that applied
    it globally would lock every user out."""
    assert client.get("/v1/taxonomy").status_code == 200
    assert client.get("/v1/feed").status_code == 200
