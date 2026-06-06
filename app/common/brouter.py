"""Client BRouter (self-hosted) pour le routage pédestre optimisé GR."""

from __future__ import annotations

import httpx

from app.common.geo import Point
from app.core.config import settings


class BRouterError(RuntimeError):
    pass


async def compute_hiking_route(
    waypoints: list[Point],
    *,
    http: httpx.AsyncClient,
    profile: str | None = None,
) -> list[Point]:
    """Demande à BRouter un tracé hiking-optimal passant par les waypoints fournis.

    Renvoie la polyligne complète (lat/lng) du tracé optimisé.
    """
    if len(waypoints) < 2:
        raise ValueError("BRouter exige au moins 2 waypoints")

    lonlats = "|".join(f"{p.lng:.6f},{p.lat:.6f}" for p in waypoints)
    url = f"{settings.brouter_url.rstrip('/')}/brouter"
    response = await http.get(
        url,
        params={
            "lonlats": lonlats,
            "profile": profile or settings.brouter_profile,
            "alternativeidx": "0",
            "format": "geojson",
        },
        timeout=settings.brouter_timeout_s,
    )
    if response.status_code != 200:
        raise BRouterError(f"BRouter HTTP {response.status_code}: {response.text[:200]}")

    data = response.json()
    try:
        coords = data["features"][0]["geometry"]["coordinates"]
    except (KeyError, IndexError) as exc:
        raise BRouterError(f"Réponse BRouter inattendue : {data!r}") from exc

    return [Point(lat=c[1], lng=c[0]) for c in coords]
