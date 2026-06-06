"""Helpers géographiques : haversine, bbox calculation."""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_RADIUS_M = 6_371_008.8  # WGS84 mean radius


@dataclass(frozen=True)
class Point:
    lat: float
    lng: float


@dataclass(frozen=True)
class BBox:
    """Bbox géographique (south, west, north, east)."""
    south: float
    west: float
    north: float
    east: float

    def as_overpass(self) -> str:
        """Format Overpass : (south,west,north,east)."""
        return f"{self.south},{self.west},{self.north},{self.east}"


def haversine_m(a: Point, b: Point) -> float:
    """Distance haversine en mètres entre deux points lat/lng."""
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat = lat2 - lat1
    dlng = math.radians(b.lng - a.lng)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def polyline_length_m(points: list[Point]) -> float:
    """Longueur totale d'une polyligne en mètres."""
    if len(points) < 2:
        return 0.0
    return sum(haversine_m(points[i], points[i + 1]) for i in range(len(points) - 1))


def downsample_polyline(points: list[Point], target_spacing_m: float = 100.0) -> list[Point]:
    """Réduit la polyligne à un point tous les ~target_spacing_m mètres.

    Garde toujours le premier et le dernier point.
    """
    if len(points) < 2:
        return list(points)
    result = [points[0]]
    cumulative = 0.0
    last_kept = 0.0
    for i in range(1, len(points)):
        seg = haversine_m(points[i - 1], points[i])
        cumulative += seg
        if cumulative - last_kept >= target_spacing_m:
            result.append(points[i])
            last_kept = cumulative
    if result[-1] is not points[-1]:
        result.append(points[-1])
    return result


def bbox_around(origin: Point, radius_km: float) -> BBox:
    """Bbox carrée d'environ ±radius_km autour d'un point lat/lng."""
    dlat = radius_km / 111.0  # 1° lat ≈ 111 km
    cos_lat = max(math.cos(math.radians(origin.lat)), 0.01)
    dlng = radius_km / (111.0 * cos_lat)
    return BBox(
        south=origin.lat - dlat,
        west=origin.lng - dlng,
        north=origin.lat + dlat,
        east=origin.lng + dlng,
    )
