from unittest.mock import AsyncMock, patch

import httpx
import pytest
import respx

from app.common.elevation import compute_d_plus_minus, fetch_elevations
from app.common.geo import Point


def test_compute_d_plus_minus_simple() -> None:
    # 100 → 200 → 150 → 250 : D+ = 100 + 100 = 200, D- = 50
    elevations = [100.0, 200.0, 150.0, 250.0]
    d_plus, d_minus = compute_d_plus_minus(elevations)
    assert d_plus == 200
    assert d_minus == 50


def test_compute_d_plus_minus_threshold_filters_noise() -> None:
    # Une montée régulière de 0 à 100 + micro-oscillations < 1m
    elevations = [0.0, 0.3, 10.0, 9.7, 20.0, 19.8, 100.0]
    d_plus, d_minus = compute_d_plus_minus(elevations, threshold_m=1.0)
    # Les oscillations < 1m sont absorbées dans la tendance dominante
    assert 95 <= d_plus <= 105
    assert d_minus <= 5


def test_compute_d_plus_minus_flat() -> None:
    assert compute_d_plus_minus([100.0, 100.0, 100.0]) == (0, 0)


def test_compute_d_plus_minus_empty() -> None:
    assert compute_d_plus_minus([]) == (0, 0)
    assert compute_d_plus_minus([100.0]) == (0, 0)


@pytest.mark.asyncio
async def test_fetch_elevations_ign_success() -> None:
    points = [Point(45.0, 6.0), Point(45.01, 6.0), Point(45.02, 6.0)]
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json").mock(
            return_value=httpx.Response(200, json={"elevations": [100.0, 150.0, 200.0]})
        )
        async with httpx.AsyncClient() as http:
            result = await fetch_elevations(points, http=http)
    assert result.source == "ign"
    assert result.elevations == [100.0, 150.0, 200.0]


@pytest.mark.asyncio
async def test_fetch_elevations_falls_back_to_open_meteo_on_ign_timeout() -> None:
    points = [Point(45.0, 6.0), Point(45.01, 6.0)]
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json").mock(
            side_effect=httpx.ReadTimeout("simulated timeout")
        )
        mock.get("https://api.open-meteo.com/v1/elevation").mock(
            return_value=httpx.Response(200, json={"elevation": [100.0, 150.0]})
        )
        async with httpx.AsyncClient() as http:
            result = await fetch_elevations(points, http=http)
    assert result.source == "open-meteo"
    assert result.elevations == [100.0, 150.0]


@pytest.mark.asyncio
async def test_fetch_elevations_falls_back_on_ign_5xx() -> None:
    points = [Point(45.0, 6.0)]
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json").mock(
            return_value=httpx.Response(500, text="server error")
        )
        mock.get("https://api.open-meteo.com/v1/elevation").mock(
            return_value=httpx.Response(200, json={"elevation": [123.4]})
        )
        async with httpx.AsyncClient() as http:
            result = await fetch_elevations(points, http=http)
    assert result.source == "open-meteo"
    assert result.elevations == [123.4]


@pytest.mark.asyncio
async def test_compute_profile_uses_cache() -> None:
    from app.gpx.service import compute_elevation_profile

    points = [Point(45.0, 6.0), Point(45.01, 6.0)]
    cached = {
        "sample_points": [{"lat": 45.0, "lng": 6.0}, {"lat": 45.01, "lng": 6.0}],
        "elevations": [100.0, 150.0],
        "elevation_gain_m": 50,
        "elevation_loss_m": 0,
        "source": "ign",
    }
    with (
        patch("app.gpx.service.get_json", new=AsyncMock(return_value=cached)),
        patch("app.gpx.service.set_json", new=AsyncMock(return_value=None)) as set_mock,
        respx.mock(assert_all_called=False),
    ):
        async with httpx.AsyncClient() as http:
            profile = await compute_elevation_profile(points, http=http)
    assert profile.elevation_gain_m == 50
    assert profile.elevations == [100.0, 150.0]
    # Pas d'appel à set_json puisqu'on a hit le cache
    set_mock.assert_not_awaited()
