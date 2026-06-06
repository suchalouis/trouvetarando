from unittest.mock import AsyncMock, patch

import httpx
import pytest
import respx

from app.common.geo import Point
from app.gpx.schemas import Preferences, TripType
from app.gpx.service import NoSegmentFoundError, select_gr_segment


def _way(points: list[tuple[float, float]]) -> dict:
    return {
        "type": "way",
        "ref": 1,
        "role": "",
        "geometry": [{"lat": lat, "lon": lng} for lat, lng in points],
    }


def _relation(rid: int, name: str, ref: str, ways: list[list[tuple[float, float]]]) -> dict:
    return {
        "type": "relation",
        "id": rid,
        "tags": {"name": name, "ref": ref, "route": "hiking"},
        "members": [_way(pts) for pts in ways],
    }


# Une polyline d'environ 0.01° lat ≈ 1.11 km par segment
def _gen_polyline(start_lat: float, lng: float, n_segments: int) -> list[tuple[float, float]]:
    return [(start_lat + i * 0.01, lng) for i in range(n_segments + 1)]


@pytest.fixture
def _disable_cache():
    """Patch redis cache pour qu'il soit toujours miss et silencieux à l'écriture."""
    with (
        patch("app.common.overpass.get_json", new=AsyncMock(return_value=None)),
        patch("app.common.overpass.set_json", new=AsyncMock(return_value=None)),
    ):
        yield


@pytest.mark.asyncio
async def test_select_gr_segment_picks_closest_distance(_disable_cache) -> None:
    """Trois candidats : 5, 10 et 20 km. Préférence 10 km → doit choisir le second."""
    short = _gen_polyline(45.0, 6.0, 5)    # ~5.55 km
    target = _gen_polyline(45.0, 6.1, 9)   # ~10 km
    long_ = _gen_polyline(45.0, 6.2, 18)   # ~20 km

    overpass_response = {
        "elements": [
            _relation(1, "GR5", "GR 5", [short]),
            _relation(2, "GR Target", "GR T", [target]),
            _relation(3, "GR Long", "GR L", [long_]),
        ]
    }

    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-api.de/api/interpreter").mock(
            return_value=httpx.Response(200, json=overpass_response)
        )
        async with httpx.AsyncClient() as http:
            result = await select_gr_segment(
                Point(45.0, 6.0),
                Preferences(distance_km=10, elevation_gain_m=400, duration_min=180),
                TripType.POINT_TO_POINT,
                http=http,
            )

    assert result.osm_relation_id == 2
    assert result.ref == "GR T"
    assert 9_000 < result.distance_m < 11_000


@pytest.mark.asyncio
async def test_select_gr_segment_out_and_back_uses_half(_disable_cache) -> None:
    """Pour un out_and_back de 10 km, on cherche un tronçon de ~5 km."""
    short = _gen_polyline(45.0, 6.0, 5)    # ~5.55 km
    target = _gen_polyline(45.0, 6.1, 9)   # ~10 km

    overpass_response = {
        "elements": [
            _relation(1, "Short", "S", [short]),
            _relation(2, "Long", "L", [target]),
        ]
    }

    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-api.de/api/interpreter").mock(
            return_value=httpx.Response(200, json=overpass_response)
        )
        async with httpx.AsyncClient() as http:
            result = await select_gr_segment(
                Point(45.0, 6.0),
                Preferences(distance_km=10, elevation_gain_m=400, duration_min=180),
                TripType.OUT_AND_BACK,
                http=http,
            )

    assert result.osm_relation_id == 1  # ~5.5km est plus proche de 5 (target/2) que 10


@pytest.mark.asyncio
async def test_select_gr_segment_no_results_raises(_disable_cache) -> None:
    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-api.de/api/interpreter").mock(
            return_value=httpx.Response(200, json={"elements": []})
        )
        async with httpx.AsyncClient() as http:
            with pytest.raises(NoSegmentFoundError):
                await select_gr_segment(
                    Point(45.0, 6.0),
                    Preferences(distance_km=10, elevation_gain_m=400, duration_min=180),
                    TripType.POINT_TO_POINT,
                    http=http,
                )


@pytest.mark.asyncio
async def test_select_gr_segment_ignores_degenerate(_disable_cache) -> None:
    """Une relation trop courte (< 500m) doit être ignorée."""
    too_short = _gen_polyline(45.0, 6.0, 0)  # 1 seul point
    real = _gen_polyline(45.0, 6.1, 9)

    overpass_response = {
        "elements": [
            _relation(1, "Bad", "B", [too_short]),
            _relation(2, "Good", "G", [real]),
        ]
    }

    with respx.mock(assert_all_called=False) as mock:
        mock.post("https://overpass-api.de/api/interpreter").mock(
            return_value=httpx.Response(200, json=overpass_response)
        )
        async with httpx.AsyncClient() as http:
            result = await select_gr_segment(
                Point(45.0, 6.0),
                Preferences(distance_km=10, elevation_gain_m=400, duration_min=180),
                TripType.POINT_TO_POINT,
                http=http,
            )
    assert result.osm_relation_id == 2
