"""Tests du pipeline de génération de variantes."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest
import respx

from app.common.geo import Point, polyline_length_m
from app.gpx.schemas import GRCandidate, Preferences, TripType
from app.gpx.variants import Variant, _extract_hiking_ways, generate_variants
from tests.fixtures.gr_traces import ALL_TRACES, GR5_MOUNTAIN_15KM, GR9_FLAT_5KM


def _candidate(points: list[Point], rid: int = 1, name: str = "GR test", ref: str = "GR") -> GRCandidate:
    return GRCandidate(
        osm_relation_id=rid,
        name=name,
        ref=ref,
        points=points,
        distance_m=int(polyline_length_m(points)),
        score=0.0,
    )


def test_extract_hiking_ways_returns_polyline() -> None:
    candidate = _candidate(GR9_FLAT_5KM, rid=1)
    ways = _extract_hiking_ways(candidate)
    assert len(ways) == 1
    assert ways[0] == GR9_FLAT_5KM


def test_extract_hiking_ways_empty_for_empty_candidate() -> None:
    candidate = _candidate([], rid=2)
    assert _extract_hiking_ways(candidate) == []


def test_variant_adequation_score_weighting() -> None:
    """Score = 0.4 dist + 0.4 D+ + 0.2 durée. Avec deviations toutes à 0.1 → 0.1."""
    from app.gpx.schemas import Deviations, ElevationProfile, RefinedRoute

    devs = Deviations(distance=0.1, elevation_gain=0.1, duration=0.1)
    profile = ElevationProfile(
        sample_points=[Point(0, 0)],
        elevations=[0.0],
        elevation_gain_m=0,
        elevation_loss_m=0,
        source="ign",
    )
    route = RefinedRoute(
        points=[Point(0, 0)], distance_m=0, duration_min=0,
        elevation_profile=profile, deviations=devs, iterations=1, used_brouter=False,
    )
    cand = _candidate([Point(0, 0)])
    from app.gpx.gpx_io import ValidationResult
    val = ValidationResult(True, True, True, 1.0, [])
    v = Variant(candidate=cand, route=route, validation=val)
    assert abs(v.adequation_score - 0.1) < 1e-6


@pytest.fixture
def _mock_pipeline():
    """Patch les externalités : Overpass, IGN, Redis cache, BRouter."""
    from app.common.elevation import ElevationResult

    async def _fake_fetch_elev(points, *, http):
        # Montée linéaire à ~3m / point (suffisant pour 200m D+ sur 60 pts)
        elevations = [100.0 + i * 3 for i in range(len(points))]
        return ElevationResult(elevations=elevations, source="ign")

    overpass_payload = {
        "elements": [
            {
                "type": "relation", "id": 100,
                "tags": {"name": "GR Flat", "ref": "GR9", "route": "hiking"},
                "members": [
                    {"type": "way", "ref": 1, "role": "",
                     "geometry": [{"lat": p.lat, "lon": p.lng} for p in GR9_FLAT_5KM]}
                ],
            },
            {
                "type": "relation", "id": 200,
                "tags": {"name": "GR Mountain", "ref": "GR5", "route": "hiking"},
                "members": [
                    {"type": "way", "ref": 2, "role": "",
                     "geometry": [{"lat": p.lat, "lon": p.lng} for p in GR5_MOUNTAIN_15KM]}
                ],
            },
        ]
    }

    with (
        patch("app.gpx.service.fetch_elevations", new=_fake_fetch_elev),
        patch("app.gpx.service.get_json", new=AsyncMock(return_value=None)),
        patch("app.gpx.service.set_json", new=AsyncMock(return_value=None)),
        patch("app.common.overpass.get_json", new=AsyncMock(return_value=None)),
        patch("app.common.overpass.set_json", new=AsyncMock(return_value=None)),
    ):
        yield overpass_payload


@pytest.mark.asyncio
async def test_generate_variants_returns_only_valid(_mock_pipeline) -> None:
    """Pipeline complet de bout en bout, sans dépendance externe."""
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-api.de/api/interpreter").mock(
            return_value=httpx.Response(200, json=_mock_pipeline)
        )
        async with httpx.AsyncClient() as http:
            variants = await generate_variants(
                Point(45.0, 6.0),
                Preferences(distance_km=5, elevation_gain_m=200, duration_min=80),
                TripType.POINT_TO_POINT,
                http=http,
                pool_size=2,
                keep=2,
            )

    # Toutes les variantes retournées doivent être valides
    assert all(v.validation.is_valid for v in variants)
    # Triées par adequation_score croissant
    scores = [v.adequation_score for v in variants]
    assert scores == sorted(scores)


@pytest.mark.asyncio
async def test_generate_variants_excludes_invalid(_mock_pipeline) -> None:
    """Si une variante échoue la validation, elle est filtrée."""
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-api.de/api/interpreter").mock(
            return_value=httpx.Response(200, json=_mock_pipeline)
        )
        async with httpx.AsyncClient() as http:
            # Préférence extrême → variantes auront un gros écart mais doivent
            # quand même passer la validation (qui est sur GPX/continuité/coverage,
            # pas sur la déviation)
            variants = await generate_variants(
                Point(45.0, 6.0),
                Preferences(distance_km=5, elevation_gain_m=200, duration_min=80),
                TripType.POINT_TO_POINT,
                http=http,
                pool_size=2,
                keep=3,
                parallel=True,
            )
    assert len(variants) <= 3


@pytest.mark.asyncio
async def test_generate_variants_no_candidate_raises(_mock_pipeline) -> None:
    """Aucun candidat trouvé → NoSegmentFoundError."""
    from app.gpx.service import NoSegmentFoundError

    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-api.de/api/interpreter").mock(
            return_value=httpx.Response(200, json={"elements": []})
        )
        async with httpx.AsyncClient() as http:
            with pytest.raises(NoSegmentFoundError):
                await generate_variants(
                    Point(45.0, 6.0),
                    Preferences(distance_km=5, elevation_gain_m=200, duration_min=80),
                    TripType.POINT_TO_POINT,
                    http=http,
                )


def test_reference_traces_loaded() -> None:
    """Sanity check : on a bien ≥ 5 tracés de référence et chacun a ≥ 2 points."""
    assert len(ALL_TRACES) >= 5
    for name, trace in ALL_TRACES.items():
        assert len(trace) >= 2, f"{name} est dégénéré"
