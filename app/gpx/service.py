"""Sélection du tronçon GR optimal via Overpass + profil altimétrique IGN + refinement BRouter."""

from __future__ import annotations

import hashlib
import logging
from typing import Any

import httpx

from app.common.brouter import BRouterError, compute_hiking_route
from app.common.cache import get_json, set_json
from app.common.elevation import compute_d_plus_minus, fetch_elevations
from app.common.geo import Point, bbox_around, downsample_polyline, haversine_m, polyline_length_m
from app.common.overpass import fetch_hiking_relations
from app.core.config import settings
from app.gpx.schemas import (
    Deviations,
    ElevationProfile,
    GRCandidate,
    Preferences,
    RefinedRoute,
    TripType,
)

logger = logging.getLogger(__name__)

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


async def select_gr_candidates(
    origin: Point,
    preferences: Preferences,
    trip_type: TripType,
    *,
    http: httpx.AsyncClient,
    top_n: int = 5,
) -> list[GRCandidate]:
    """Renvoie les `top_n` meilleurs candidats GR triés par score (distance).

    Les candidats partagent la même bbox ±50 km autour de l'origine.
    """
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
    return candidates[:top_n]


async def select_gr_segment(
    origin: Point,
    preferences: Preferences,
    trip_type: TripType,
    *,
    http: httpx.AsyncClient,
) -> GRCandidate:
    """Renvoie le tronçon GR au meilleur score (compatibilité M-04)."""
    candidates = await select_gr_candidates(origin, preferences, trip_type, http=http, top_n=1)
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
    # Downsample à ~100m pour limiter la charge API (et le profil ainsi rendu est
    # plus que suffisant pour l'affichage ou le calcul de D+).
    sample_points = downsample_polyline(points, target_spacing_m=100.0)
    cache_key = _profile_cache_key(sample_points)
    cached = await get_json(cache_key)
    if cached is not None:
        return ElevationProfile(**cached)

    result = await fetch_elevations(sample_points, http=http)
    d_plus, d_minus = compute_d_plus_minus(result.elevations)
    profile = ElevationProfile(
        sample_points=sample_points,
        elevations=result.elevations,
        elevation_gain_m=d_plus,
        elevation_loss_m=d_minus,
        source=result.source,
    )
    await set_json(cache_key, profile.model_dump(), ttl_s=settings.elevation_cache_ttl_s)
    return profile


# ─────────────────────────────────────────────────────────────────────────────
# M-06 — Naismith + ajustement BRouter
# ─────────────────────────────────────────────────────────────────────────────


def naismith_duration_min(distance_m: int, elevation_gain_m: int) -> int:
    """Estime la durée d'une randonnée selon Naismith.

    Règle classique : 5 km/h sur le plat (12 min/km) + 10 min par 100m de D+.
    """
    return int(round(12 * (distance_m / 1000) + elevation_gain_m / 10))


def trim_polyline(points: list[Point], target_distance_m: float) -> list[Point]:
    """Coupe la polyligne pour qu'elle atteigne (au plus près) la distance cible.

    Interpole le dernier segment pour matcher la cible exactement.
    Si la polyligne est plus courte que la cible, renvoie l'intégralité.
    """
    if len(points) < 2 or target_distance_m <= 0:
        return points

    cumulative = 0.0
    for i in range(1, len(points)):
        seg = haversine_m(points[i - 1], points[i])
        if cumulative + seg >= target_distance_m:
            ratio = (target_distance_m - cumulative) / seg if seg > 0 else 0.0
            interp = Point(
                lat=points[i - 1].lat + (points[i].lat - points[i - 1].lat) * ratio,
                lng=points[i - 1].lng + (points[i].lng - points[i - 1].lng) * ratio,
            )
            return [*points[:i], interp]
        cumulative += seg
    return points


def _target_distance_m(preferences: Preferences, trip_type: TripType) -> float:
    target_km = preferences.distance_km
    if trip_type == TripType.OUT_AND_BACK:
        target_km /= 2
    return target_km * 1000


def _compute_deviations(
    distance_m: int, elevation_gain_m: int, duration_min: int, preferences: Preferences
) -> Deviations:
    return Deviations(
        distance=abs(distance_m / 1000 - preferences.distance_km) / preferences.distance_km,
        elevation_gain=(
            abs(elevation_gain_m - preferences.elevation_gain_m)
            / max(1, preferences.elevation_gain_m)
        ),
        duration=abs(duration_min - preferences.duration_min) / preferences.duration_min,
    )


def _select_brouter_waypoints(polyline: list[Point], max_waypoints: int = 5) -> list[Point]:
    """Sélectionne quelques waypoints le long de la polyligne pour guider BRouter
    (sans le forcer à suivre tous les points)."""
    if len(polyline) <= max_waypoints:
        return polyline
    step = (len(polyline) - 1) / (max_waypoints - 1)
    return [polyline[int(round(i * step))] for i in range(max_waypoints)]


def _close_loop_if_out_and_back(points: list[Point], trip_type: TripType) -> list[Point]:
    if trip_type != TripType.OUT_AND_BACK:
        return points
    # On retourne sur ses pas (sans dupliquer le pivot)
    return points + list(reversed(points[:-1]))


async def refine_route(
    candidate: GRCandidate,
    preferences: Preferences,
    trip_type: TripType,
    *,
    http: httpx.AsyncClient,
) -> RefinedRoute:
    """Ajuste un candidat GR pour qu'il colle aux préférences (distance, D+, durée).

    Algorithme (≤ 3 itérations) :
    1. Trim la polyligne brute pour matcher la distance cible.
    2. Calcule le profil altimétrique et les écarts.
    3. Si max(écarts) > 15%, on appelle BRouter avec quelques waypoints clés
       du tracé trim → tracé optimisé pour le profil hiking-mountain.
    4. À chaque itération, on réajuste la distance cible en fonction de l'écart
       observé pour converger (target *= prefs / observed).

    Retourne le **meilleur** tracé rencontré (min sum(deviations)).
    """
    target_m = _target_distance_m(preferences, trip_type)
    best: RefinedRoute | None = None

    for iteration in range(1, settings.refinement_max_iterations + 1):
        # 1. Trim
        trimmed = trim_polyline(candidate.points, target_m)
        if len(trimmed) < 2:
            break

        # 2. Optionnel : BRouter pour optimiser le tracé hiking
        used_brouter = False
        if iteration > 1:
            try:
                waypoints = _select_brouter_waypoints(trimmed, max_waypoints=5)
                trimmed = await compute_hiking_route(waypoints, http=http)
                used_brouter = True
            except BRouterError as exc:
                logger.warning("BRouter indisponible à l'itération %d : %s", iteration, exc)

        # 3. Construire le tracé final (aller-retour si nécessaire)
        full_route = _close_loop_if_out_and_back(trimmed, trip_type)
        if len(full_route) < 2:
            break

        # 4. Recompute distance + élévation + durée
        distance_m = int(polyline_length_m(full_route))
        profile = await compute_elevation_profile(full_route, http=http)
        duration_min = naismith_duration_min(distance_m, profile.elevation_gain_m)
        deviations = _compute_deviations(distance_m, profile.elevation_gain_m, duration_min, preferences)

        candidate_route = RefinedRoute(
            points=full_route,
            distance_m=distance_m,
            duration_min=duration_min,
            elevation_profile=profile,
            deviations=deviations,
            iterations=iteration,
            used_brouter=used_brouter,
        )

        if best is None or deviations.max < best.deviations.max:
            best = candidate_route

        # 5. Convergé : on arrête
        if deviations.max <= settings.refinement_tolerance:
            return best

        # 6. Ajustement de la cible : scale = prefs / observed
        observed_km = distance_m / 1000
        if trip_type == TripType.OUT_AND_BACK:
            observed_half = observed_km / 2
            scale = (preferences.distance_km / 2) / observed_half if observed_half > 0 else 1.0
        else:
            scale = preferences.distance_km / observed_km if observed_km > 0 else 1.0
        target_m *= scale

    if best is None:
        # Devrait être impossible si le candidat n'est pas dégénéré
        raise RuntimeError("refine_route n'a produit aucun tracé exploitable")
    return best
