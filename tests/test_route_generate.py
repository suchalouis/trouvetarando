"""Tests M-09 : POST /api/v1/route/generate."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.common.geo import Point
from app.common.http import get_http_client
from app.core.db import get_session
from app.gpx.gpx_io import ValidationResult
from app.gpx.orchestrator import (
    _build_elevation_payload,
    _linestring_wkt,
    _point_wkt,
    _validation_score,
)
from app.gpx.schemas import (
    Deviations,
    ElevationProfile,
    GRCandidate,
    Preferences,
    RefinedRoute,
    TripType,
)
from app.gpx.service import NoSegmentFoundError
from app.gpx.variants import Variant
from app.main import app


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────


def _make_variant(distance_m: int = 5000, gain: int = 200, score_dev: float = 0.05) -> Variant:
    pts = [Point(45.0 + i * 0.0001, 6.0) for i in range(10)]
    profile = ElevationProfile(
        sample_points=pts,
        elevations=[100.0 + i * 2 for i in range(len(pts))],
        elevation_gain_m=gain,
        elevation_loss_m=0,
        source="ign",
    )
    devs = Deviations(distance=score_dev, elevation_gain=score_dev, duration=score_dev)
    route = RefinedRoute(
        points=pts, distance_m=distance_m, duration_min=80,
        elevation_profile=profile, deviations=devs, iterations=1, used_brouter=False,
    )
    cand = GRCandidate(
        osm_relation_id=42, name="GR Test", ref="GR42", points=pts,
        distance_m=distance_m, score=score_dev,
    )
    validation = ValidationResult(True, True, True, 0.92, [])
    return Variant(candidate=cand, route=route, validation=validation)


class _FakeSession:
    """Substitut minimal d'AsyncSession qui mémorise les objets ajoutés.

    Supporte également `get(model, id)` et `execute(select())` pour les tests
    de lecture (M-10) en s'appuyant sur les objets ajoutés.
    """

    def __init__(self) -> None:
        self.added: list[object] = []
        self.committed = False

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def commit(self) -> None:
        self.committed = True

    async def get(self, model, key):
        for obj in self.added:
            if isinstance(obj, model) and getattr(obj, "id", None) == key:
                return obj
        return None

    async def execute(self, stmt):
        # On suppose un select(Route).where(plan_id==X) pour M-10.
        from app.gpx.models import Route
        results = [obj for obj in self.added if isinstance(obj, Route)]

        class _Scalars:
            def __init__(self, items):
                self._items = items

            def all(self):
                return self._items

        class _Result:
            def __init__(self, items):
                self._items = items

            def scalars(self):
                return _Scalars(self._items)

        return _Result(results)


@pytest.fixture
def fake_session() -> _FakeSession:
    return _FakeSession()


@pytest.fixture
def client_with_overrides(fake_session: _FakeSession):
    """TestClient avec dépendances FastAPI overridées (DB + httpx)."""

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


# ─────────────────────────────────────────────────────────────────────────────
# Tests d'endpoint
# ─────────────────────────────────────────────────────────────────────────────


def test_generate_route_success(client_with_overrides, fake_session) -> None:
    variant = _make_variant()
    async def _fake_gen(*a, **kw):
        return [variant]

    with patch("app.gpx.orchestrator.generate_variants", new=_fake_gen):
        resp = client_with_overrides.post(
            "/api/v1/route/generate",
            json={
                "origin": {"lat": 45.0, "lng": 6.0},
                "preferences": {"distance_km": 5, "elevation_gain_m": 200, "duration_min": 80},
                "trip_type": "point_to_point",
            },
        )

    assert resp.status_code == 201
    body = resp.json()
    assert "plan_id" in body
    uuid.UUID(body["plan_id"])  # parse-able
    assert body["status"] == "ready"
    datetime.fromisoformat(body["estimated_ready_at"].replace("Z", "+00:00"))
    # Plan + 1 route persistés
    assert fake_session.committed
    assert len(fake_session.added) == 2


def test_generate_route_multiple_variants(client_with_overrides, fake_session) -> None:
    variants = [_make_variant(score_dev=0.05), _make_variant(score_dev=0.1), _make_variant(score_dev=0.2)]
    async def _fake_gen(*a, **kw):
        return variants

    with patch("app.gpx.orchestrator.generate_variants", new=_fake_gen):
        resp = client_with_overrides.post(
            "/api/v1/route/generate",
            json={
                "origin": {"lat": 45.0, "lng": 6.0},
                "preferences": {"distance_km": 5, "elevation_gain_m": 200, "duration_min": 80},
                "trip_type": "loop",
            },
        )
    assert resp.status_code == 201
    # 1 plan + 3 routes
    assert len(fake_session.added) == 4


def test_generate_route_no_segment_returns_404(client_with_overrides) -> None:
    async def _fake_gen(*a, **kw):
        raise NoSegmentFoundError("Aucun tronçon dans 50 km")

    with patch("app.gpx.orchestrator.generate_variants", new=_fake_gen):
        resp = client_with_overrides.post(
            "/api/v1/route/generate",
            json={
                "origin": {"lat": 45.0, "lng": 6.0},
                "preferences": {"distance_km": 5, "elevation_gain_m": 200, "duration_min": 80},
                "trip_type": "point_to_point",
            },
        )
    assert resp.status_code == 404
    assert "tronçon" in resp.json()["detail"]


def test_generate_route_no_valid_variant_returns_422(client_with_overrides) -> None:
    async def _fake_gen(*a, **kw):
        return []  # pas de variante valide

    with patch("app.gpx.orchestrator.generate_variants", new=_fake_gen):
        resp = client_with_overrides.post(
            "/api/v1/route/generate",
            json={
                "origin": {"lat": 45.0, "lng": 6.0},
                "preferences": {"distance_km": 5, "elevation_gain_m": 200, "duration_min": 80},
                "trip_type": "point_to_point",
            },
        )
    assert resp.status_code == 422
    assert "variante" in resp.json()["detail"].lower()


def test_generate_route_validation_errors() -> None:
    """Pydantic refuse les payloads malformés."""
    client = TestClient(app)
    # lat hors borne
    r1 = client.post("/api/v1/route/generate", json={
        "origin": {"lat": 91, "lng": 6.0},
        "preferences": {"distance_km": 5, "elevation_gain_m": 200, "duration_min": 80},
        "trip_type": "point_to_point",
    })
    assert r1.status_code == 422
    # distance_km négatif
    r2 = client.post("/api/v1/route/generate", json={
        "origin": {"lat": 45, "lng": 6.0},
        "preferences": {"distance_km": -1, "elevation_gain_m": 200, "duration_min": 80},
        "trip_type": "point_to_point",
    })
    assert r2.status_code == 422
    # trip_type inconnu
    r3 = client.post("/api/v1/route/generate", json={
        "origin": {"lat": 45, "lng": 6.0},
        "preferences": {"distance_km": 5, "elevation_gain_m": 200, "duration_min": 80},
        "trip_type": "skydive",
    })
    assert r3.status_code == 422


# ─────────────────────────────────────────────────────────────────────────────
# Tests des helpers de l'orchestrator
# ─────────────────────────────────────────────────────────────────────────────


def test_linestring_wkt_format() -> None:
    pts = [Point(45.0, 6.0), Point(45.001, 6.001)]
    wkt = _linestring_wkt(pts)
    assert wkt.startswith("SRID=4326;LINESTRING(")
    # WKT = "lng lat" (et non "lat lng" !)
    assert "6.0 45.0" in wkt
    assert "6.001 45.001" in wkt


def test_point_wkt_format() -> None:
    wkt = _point_wkt(Point(45.5, 6.5))
    assert wkt == "SRID=4326;POINT(6.5 45.5)"


def test_build_elevation_payload_shape() -> None:
    variant = _make_variant()
    payload = _build_elevation_payload(variant)
    assert len(payload) == len(variant.route.elevation_profile.sample_points)
    # 1er point a distance_cumulee = 0
    assert payload[0]["distance_cumulee"] == 0.0
    # distance monotone croissante
    for i in range(1, len(payload)):
        assert payload[i]["distance_cumulee"] >= payload[i - 1]["distance_cumulee"]
    # Clés requises pour M-11
    for row in payload:
        assert set(row.keys()) == {"lat", "lng", "alt", "distance_cumulee"}


def test_validation_score_bounded() -> None:
    variant = _make_variant(score_dev=0.05)
    score = _validation_score(variant)
    assert 0.0 <= score <= 1.0


def test_validation_score_high_when_good() -> None:
    good = _make_variant(score_dev=0.0)
    good.validation = ValidationResult(True, True, True, 1.0, [])
    bad = _make_variant(score_dev=1.0)
    bad.validation = ValidationResult(True, True, True, 0.5, [])
    assert _validation_score(good) > _validation_score(bad)
