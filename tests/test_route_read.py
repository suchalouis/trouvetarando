"""Tests M-10 : GET /api/v1/route/{id} et GET /api/v1/route/{id}/gpx."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient
from geoalchemy2.elements import WKTElement
from lxml import etree

from app.common.http import get_http_client
from app.core.db import get_session
from app.gpx.models import Plan, Route
from app.main import app
from tests.test_route_generate import _FakeSession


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


def _make_plan_with_route(num_routes: int = 1) -> tuple[Plan, list[Route]]:
    """Crée un Plan + N Routes prêts à insérer dans _FakeSession."""
    plan_id = uuid.uuid4()
    now = datetime.now(UTC)
    plan = Plan(
        id=plan_id,
        user_id=None,
        origin_point=WKTElement("SRID=4326;POINT(6.0 45.0)", srid=4326, extended=True),
        preferences={"distance_km": 10.0, "elevation_gain_m": 300, "duration_min": 180},
        trip_type="loop",
        status="ready",
        ready_at=now,
        expires_at=now + timedelta(days=30),
    )
    # SQLAlchemy ne définit `created_at` qu'à la persistance (server_default).
    # Pour les tests, on l'assigne manuellement.
    plan.created_at = now

    routes: list[Route] = []
    for i in range(num_routes):
        # 5 points fictifs avec altitudes croissantes
        wkt = "SRID=4326;LINESTRING(6.0 45.0, 6.001 45.001, 6.002 45.002, 6.003 45.003, 6.004 45.004)"
        elevation_profile = [
            {"lat": 45.0 + j * 0.001, "lng": 6.0 + j * 0.001, "alt": 100.0 + j * 20,
             "distance_cumulee": j * 130.0}
            for j in range(5)
        ]
        route = Route(
            id=uuid.uuid4(),
            plan_id=plan_id,
            geometry=WKTElement(wkt, srid=4326, extended=True),
            elevation_profile=elevation_profile,
            distance_m=520 + i * 10,
            elevation_gain_m=80,
            elevation_loss_m=0,
            duration_min=15,
            validation_score=0.9 - i * 0.05,
            gpx_url=None,
            is_preferred=(i == 0),
        )
        routes.append(route)
    return plan, routes


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/v1/route/{id}
# ─────────────────────────────────────────────────────────────────────────────


def test_get_route_returns_plan_with_routes(client, fake_session) -> None:
    plan, routes = _make_plan_with_route(num_routes=2)
    fake_session.added = [plan, *routes]

    resp = client.get(f"/api/v1/route/{plan.id}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["plan_id"] == str(plan.id)
    assert body["status"] == "ready"
    assert body["trip_type"] == "loop"
    assert body["preferences"] == {"distance_km": 10.0, "elevation_gain_m": 300, "duration_min": 180}
    assert body["origin"] == {"lat": 45.0, "lng": 6.0}
    assert len(body["routes"]) == 2
    # Ordre : préférée d'abord
    assert body["routes"][0]["is_preferred"] is True
    assert body["routes"][1]["is_preferred"] is False
    # Le profil altimétrique est bien présent avec les bonnes clés
    sample = body["routes"][0]["elevation_profile"][0]
    assert set(sample.keys()) == {"lat", "lng", "alt", "distance_cumulee"}
    # Les points du tracé reflètent la LINESTRING stockée
    assert len(body["routes"][0]["points"]) == 5
    assert body["routes"][0]["points"][0] == {"lat": 45.0, "lng": 6.0}


def test_get_route_unknown_returns_404(client) -> None:
    resp = client.get(f"/api/v1/route/{uuid.uuid4()}")
    assert resp.status_code == 404
    assert "introuvable" in resp.json()["detail"]


def test_get_route_invalid_uuid_returns_422(client) -> None:
    resp = client.get("/api/v1/route/not-a-uuid")
    assert resp.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/v1/route/{id}/gpx
# ─────────────────────────────────────────────────────────────────────────────


def test_get_route_gpx_returns_valid_xml(client, fake_session) -> None:
    plan, routes = _make_plan_with_route(num_routes=1)
    fake_session.added = [plan, *routes]

    resp = client.get(f"/api/v1/route/{plan.id}/gpx")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/gpx+xml")
    assert f'route-{plan.id}.gpx' in resp.headers["content-disposition"]
    # Vérification : c'est bien du XML parseable et c'est un GPX
    doc = etree.fromstring(resp.content)
    assert doc.tag.endswith("gpx")
    # Doit contenir au moins un trkpt avec ele
    nsmap = {"g": "http://www.topografix.com/GPX/1/1"}
    trkpts = doc.findall(".//g:trkpt", nsmap)
    assert len(trkpts) >= 5
    eles = doc.findall(".//g:ele", nsmap)
    assert len(eles) == len(trkpts)


def test_get_route_gpx_validates_against_xsd(client, fake_session) -> None:
    """Le GPX renvoyé doit être conforme au schéma 1.1."""
    from app.gpx.gpx_io import validate_gpx_xsd

    plan, routes = _make_plan_with_route(num_routes=1)
    fake_session.added = [plan, *routes]

    resp = client.get(f"/api/v1/route/{plan.id}/gpx")
    ok, errors = validate_gpx_xsd(resp.text)
    assert ok, f"XSD errors: {errors}"


def test_get_route_gpx_unknown_plan_returns_404(client) -> None:
    resp = client.get(f"/api/v1/route/{uuid.uuid4()}/gpx")
    assert resp.status_code == 404


def test_get_route_gpx_plan_without_routes_returns_404(client, fake_session) -> None:
    plan, _ = _make_plan_with_route(num_routes=0)
    fake_session.added = [plan]

    resp = client.get(f"/api/v1/route/{plan.id}/gpx")
    assert resp.status_code == 404
    assert "Aucune route" in resp.json()["detail"]
