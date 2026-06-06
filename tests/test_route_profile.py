"""Tests M-11 : GET /api/v1/route/{id}/profile."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.common.http import get_http_client
from app.core.db import get_session
from app.main import app
from tests.test_route_generate import _FakeSession
from tests.test_route_read import _make_plan_with_route


@pytest.fixture
def fake_session() -> _FakeSession:
    return _FakeSession()


@pytest.fixture
def client(fake_session: _FakeSession):
    async def _override_session():
        yield fake_session

    fake_http = AsyncMock(spec=httpx.AsyncClient)

    async def _override_http():
        yield fake_http

    app.dependency_overrides[get_session] = _override_session
    app.dependency_overrides[get_http_client] = _override_http
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def test_get_profile_returns_samples(client, fake_session) -> None:
    plan, routes = _make_plan_with_route(num_routes=1)
    fake_session.added = [plan, *routes]

    resp = client.get(f"/api/v1/route/{plan.id}/profile")
    assert resp.status_code == 200
    body = resp.json()
    assert isinstance(body, list)
    assert len(body) == 5
    # Toutes les clés présentes
    for sample in body:
        assert set(sample.keys()) == {"lat", "lng", "alt", "distance_cumulee"}
    # Distance monotone
    distances = [s["distance_cumulee"] for s in body]
    assert distances == sorted(distances)
    # Cohérent avec la donnée stockée (M-05 → orchestrator)
    assert body[0]["alt"] == 100.0
    assert body[-1]["alt"] == 180.0


def test_get_profile_uses_preferred_route(client, fake_session) -> None:
    """Si plusieurs routes existent, on renvoie celle marquée préférée."""
    plan, routes = _make_plan_with_route(num_routes=3)
    # On modifie la profile de la 2e route pour vérifier qu'elle n'est PAS prise
    routes[1].elevation_profile = [
        {"lat": 0, "lng": 0, "alt": 999, "distance_cumulee": 0},
    ]
    fake_session.added = [plan, *routes]

    resp = client.get(f"/api/v1/route/{plan.id}/profile")
    assert resp.status_code == 200
    body = resp.json()
    # Doit renvoyer la profile de routes[0] (préférée), donc 5 samples (pas 1)
    assert len(body) == 5


def test_get_profile_unknown_plan_returns_404(client) -> None:
    resp = client.get(f"/api/v1/route/{uuid.uuid4()}/profile")
    assert resp.status_code == 404


def test_get_profile_plan_without_routes_returns_404(client, fake_session) -> None:
    plan, _ = _make_plan_with_route(num_routes=0)
    fake_session.added = [plan]

    resp = client.get(f"/api/v1/route/{plan.id}/profile")
    assert resp.status_code == 404
