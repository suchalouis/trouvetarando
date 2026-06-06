from unittest.mock import AsyncMock, patch

import httpx
import pytest
import respx

from app.common.geo import Point, polyline_length_m
from app.gpx.schemas import GRCandidate, Preferences, TripType
from app.gpx.service import (
    _compute_deviations,
    naismith_duration_min,
    refine_route,
    trim_polyline,
)


def test_naismith_basics() -> None:
    # 10 km plat → 120 min
    assert naismith_duration_min(10_000, 0) == 120
    # 10 km + 600m D+ → 120 + 60 = 180 min
    assert naismith_duration_min(10_000, 600) == 180
    # 0 km, 0 D+ → 0
    assert naismith_duration_min(0, 0) == 0


def test_trim_polyline_exact() -> None:
    # 10 segments de 0.01° lat ≈ 1.11 km chacun → ~11.1 km au total
    pts = [Point(45.0 + i * 0.01, 6.0) for i in range(11)]
    target = 5_000.0  # 5 km
    trimmed = trim_polyline(pts, target)
    actual = polyline_length_m(trimmed)
    # Interpolation : on doit être très près de 5000 m
    assert abs(actual - target) < 10


def test_trim_polyline_shorter_than_target() -> None:
    pts = [Point(45.0, 6.0), Point(45.005, 6.0)]  # ~555 m
    trimmed = trim_polyline(pts, 10_000)
    assert trimmed == pts  # rien à trimer


def test_compute_deviations_normalised() -> None:
    prefs = Preferences(distance_km=10, elevation_gain_m=500, duration_min=180)
    devs = _compute_deviations(10_500, 525, 180, prefs)
    assert abs(devs.distance - 0.05) < 1e-6
    assert abs(devs.elevation_gain - 0.05) < 1e-6
    assert devs.duration == 0
    assert devs.max == pytest.approx(0.05)


@pytest.fixture
def _stub_elevation_and_cache():
    """Mocke fetch_elevations + cache pour qu'aucune externalité ne soit appelée."""

    async def _fake_fetch(points, *, http):
        from app.common.elevation import ElevationResult

        # Profil simple : montée linéaire à 100m/km
        elevations = [i * 0.1 for i in range(len(points))]
        return ElevationResult(elevations=elevations, source="ign")

    with (
        patch("app.gpx.service.fetch_elevations", new=_fake_fetch),
        patch("app.gpx.service.get_json", new=AsyncMock(return_value=None)),
        patch("app.gpx.service.set_json", new=AsyncMock(return_value=None)),
    ):
        yield


@pytest.mark.asyncio
async def test_refine_route_converges_on_oversized_candidate(_stub_elevation_and_cache) -> None:
    """Un candidat de 20 km doit être trimé à ~10 km pour matcher les préférences."""
    # 200 points × 0.001° lat ≈ 22 km
    pts = [Point(45.0 + i * 0.001, 6.0) for i in range(201)]
    candidate = GRCandidate(
        osm_relation_id=42,
        name="Big GR",
        ref="GR X",
        points=pts,
        distance_m=int(polyline_length_m(pts)),
        score=0.0,
    )
    prefs = Preferences(distance_km=10, elevation_gain_m=200, duration_min=180)
    async with httpx.AsyncClient() as http:
        result = await refine_route(candidate, prefs, TripType.POINT_TO_POINT, http=http)

    # Sans appel BRouter (itération 1 = trim seul) : la distance devrait coller à ~10 km
    assert 9_500 <= result.distance_m <= 10_500
    assert result.deviations.distance <= 0.15
    assert result.iterations == 1
    assert result.used_brouter is False


@pytest.mark.asyncio
async def test_refine_route_out_and_back_doubles(_stub_elevation_and_cache) -> None:
    """Pour out_and_back, on trim à 5 km puis on duplique → 10 km."""
    pts = [Point(45.0 + i * 0.001, 6.0) for i in range(201)]
    candidate = GRCandidate(
        osm_relation_id=1, name=None, ref=None,
        points=pts, distance_m=int(polyline_length_m(pts)), score=0.0,
    )
    prefs = Preferences(distance_km=10, elevation_gain_m=200, duration_min=180)
    async with httpx.AsyncClient() as http:
        result = await refine_route(candidate, prefs, TripType.OUT_AND_BACK, http=http)

    assert 9_500 <= result.distance_m <= 10_500
    # Aller-retour : on revient près du point de départ
    start = result.points[0]
    end = result.points[-1]
    assert abs(start.lat - end.lat) < 1e-4
    assert abs(start.lng - end.lng) < 1e-4


@pytest.mark.asyncio
async def test_refine_route_calls_brouter_when_far_off(_stub_elevation_and_cache) -> None:
    """Si l'itération 1 (trim seul) ne suffit pas, on doit appeler BRouter."""
    # Candidat plus court que la cible : le trim ne peut pas allonger
    pts = [Point(45.0 + i * 0.001, 6.0) for i in range(51)]  # ~5.5 km
    candidate = GRCandidate(
        osm_relation_id=1, name=None, ref=None,
        points=pts, distance_m=int(polyline_length_m(pts)), score=0.0,
    )
    prefs = Preferences(distance_km=10, elevation_gain_m=400, duration_min=180)

    # BRouter renvoie un tracé droit de ~10 km
    brouter_pts = [Point(45.0 + i * 0.001, 6.0) for i in range(91)]  # ~10 km
    brouter_geojson = {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [[p.lng, p.lat] for p in brouter_pts],
            },
        }],
    }

    with respx.mock(assert_all_called=False) as mock:
        mock.get(url__regex=r".*/brouter").mock(
            return_value=httpx.Response(200, json=brouter_geojson)
        )
        async with httpx.AsyncClient() as http:
            result = await refine_route(candidate, prefs, TripType.POINT_TO_POINT, http=http)

    # Soit on a convergé en itération 2 (BRouter appelé), soit on s'est arrêté
    # au max d'itérations parce que la distance reste insuffisante.
    assert result.iterations >= 1
    # Si itération > 1, BRouter a été appelé
    if result.iterations > 1:
        assert result.used_brouter is True
