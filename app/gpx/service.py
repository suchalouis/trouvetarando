"""Sélection du tronçon GR optimal via Overpass + profil altimétrique IGN."""

from __future__ import annotations

import hashlib
from typing import Any

import httpx

from app.common.cache import get_json, set_json
from app.common.elevation import compute_d_plus_minus, fetch_elevations
from app.common.geo import Point, bbox_around, polyline_length_m
from app.common.overpass import fetch_hiking_relations
from app.core.config import settings
from app.gpx.schemas import ElevationProfile, GRCandidate, Preferences, TripType

BBOX_RADIUS_KM = 50.0


class NoSegmentFoundError(RuntimeError):
    """Aucune relation hiking exploitable dans la bbox."""


def _target_distance_km(prefs: Preferences, trip_type: TripType) -> float:
    if trip_type == TripType.OUT_AND_BACK:
        return prefs.distance_km / 2
    return prefs.distance_km


def _build_polyline(relation: dict[str, Any]) -> list[Point]:
    """Concatène les géométries des ways membres dans l'ordre Overpass."""
    points: list[Point] = []
    for member in relation.get("members", []):
        if member.get("type") != "way":
            continue
        for node in member.get("geometry", []) or []:
            points.append(Point(lat=node["lat"], lng=node["lon"]))
    return points


def _score(distance_m: int, target_km: float) -> float:
    """Score normalisé sur la distance (M-04 partiel — D+ et durée arrivent en M-05/M-06)."""
    target_m = target_km * 1000
    return abs(distance_m - target_m) / target_m


def _make_candidate(relation: dict[str, Any], target_km: float) -> GRCandidate | None:
    points = _build_polyline(relation)
    if len(points) < 2:
        return None
    distance_m = int(polyline_length_m(points))
    if distance_m < 500:  # ignore relations dégénérées
        return None
    tags = relation.get("tags", {}) or {}
    return GRCandidate(
        osm_relation_id=relation["id"],
        name=tags.get("name"),
        ref=tags.get("ref"),
        points=points,
        distance_m=distance_m,
        score=_score(distance_m, target_km),
    )


async def select_gr_segment(
    origin: Point,
    preferences: Preferences,
    trip_type: TripType,
    *,
    http: httpx.AsyncClient,
) -> GRCandidate:
    """Renvoie le tronçon GR au meilleur score dans la bbox ±50km autour de l'origine."""
    bbox = bbox_around(origin, BBOX_RADIUS_KM)
    raw = await fetch_hiking_relations(bbox, http=http)

    target_km = _target_distance_km(preferences, trip_type)
    candidates: list[GRCandidate] = []
    for element in raw.get("elements", []):
        if element.get("type") != "relation":
            continue
        candidate = _make_candidate(element, target_km)
        if candidate is not None:
            candidates.append(candidate)

    if not candidates:
        raise NoSegmentFoundError(
            f"Aucun tronçon hiking trouvé dans {BBOX_RADIUS_KM} km de {origin}"
        )

    candidates.sort(key=lambda c: c.score)
    return candidates[0]


def _profile_cache_key(points: list[Point]) -> str:
    payload = "|".join(f"{p.lat:.5f},{p.lng:.5f}" for p in points)
    return f"elevation:{hashlib.sha256(payload.encode()).hexdigest()[:24]}"


async def compute_elevation_profile(
    points: list[Point], *, http: httpx.AsyncClient
) -> ElevationProfile:
    """Calcule le profil altimétrique d'une polyligne (IGN, fallback Open-Meteo).

    Cache Redis 24h sur le hash des points (à 5 décimales ≈ 1m).
    """
    cache_key = _profile_cache_key(points)
    cached = await get_json(cache_key)
    if cached is not None:
        return ElevationProfile(**cached)

    result = await fetch_elevations(points, http=http)
    d_plus, d_minus = compute_d_plus_minus(result.elevations)
    profile = ElevationProfile(
        elevations=result.elevations,
        elevation_gain_m=d_plus,
        elevation_loss_m=d_minus,
        source=result.source,
    )
    await set_json(cache_key, profile.model_dump(), ttl_s=settings.elevation_cache_ttl_s)
    return profile
