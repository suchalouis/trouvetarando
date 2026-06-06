"""Client Overpass API + cache Redis."""

from __future__ import annotations

import hashlib
from typing import Any

import httpx

from app.common.cache import get_json, set_json
from app.common.geo import BBox
from app.core.config import settings


class OverpassError(RuntimeError):
    pass


def _hiking_query(bbox: BBox) -> str:
    """OQL Overpass : relations route=hiking dans la bbox, avec géométrie."""
    return (
        f"[out:json][timeout:{settings.overpass_timeout_s}];"
        f'(relation["route"="hiking"]({bbox.as_overpass()}););'
        "out geom;"
    )


def _cache_key(bbox: BBox) -> str:
    payload = f"hiking|{bbox.south:.4f}|{bbox.west:.4f}|{bbox.north:.4f}|{bbox.east:.4f}"
    return f"overpass:{hashlib.sha256(payload.encode()).hexdigest()[:16]}"


async def fetch_hiking_relations(bbox: BBox, *, http: httpx.AsyncClient) -> dict[str, Any]:
    """Fetch les relations hiking dans la bbox. Cache Redis 24h."""
    key = _cache_key(bbox)
    cached = await get_json(key)
    if cached is not None:
        return cached

    query = _hiking_query(bbox)
    response = await http.post(
        settings.overpass_url,
        data={"data": query},
        headers={"User-Agent": settings.overpass_user_agent},
        timeout=settings.overpass_timeout_s + 5,
    )
    if response.status_code != 200:
        raise OverpassError(f"Overpass HTTP {response.status_code}: {response.text[:200]}")

    data = response.json()
    await set_json(key, data, ttl_s=settings.overpass_cache_ttl_s)
    return data
