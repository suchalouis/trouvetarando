"""Fixtures de tracés GR de référence (synthétiques mais réalistes).

5 tracés couvrant différents profils :
1. GR9 — sentier court de plaine (5km, plat)
2. GR5 — moyenne montagne (15km, D+ 600m)
3. GR20 — haute montagne (10km, D+ 1200m)
4. GR65 — long parcours (25km, D+ 300m)
5. GR brisé — avec un trou (test de densification)
"""

from __future__ import annotations

from app.common.geo import Point


def _polyline(start: Point, dlat: float, dlng: float, n: int) -> list[Point]:
    return [Point(start.lat + i * dlat, start.lng + i * dlng) for i in range(n + 1)]


GR9_FLAT_5KM = _polyline(Point(45.0, 6.0), 0.0004, 0.0, 110)  # ~5km
GR5_MOUNTAIN_15KM = _polyline(Point(45.5, 6.5), 0.0003, 0.0001, 450)  # ~15km
GR20_HIGH_10KM = _polyline(Point(42.5, 9.0), 0.0001, 0.0001, 700)  # ~10km
GR65_LONG_25KM = _polyline(Point(43.5, 1.5), 0.0002, 0.0001, 1150)  # ~25km


def _broken_polyline() -> list[Point]:
    """Tracé avec un trou de ~200m au milieu, simulant un member OSM mal joint."""
    a = _polyline(Point(44.0, 4.0), 0.0001, 0.0, 80)
    # Saut soudain de ~200m
    b_start = Point(a[-1].lat + 0.0018, a[-1].lng)
    b = _polyline(b_start, 0.0001, 0.0, 80)
    return [*a, *b]


GR_BROKEN = _broken_polyline()


ALL_TRACES = {
    "GR9_FLAT_5KM": GR9_FLAT_5KM,
    "GR5_MOUNTAIN_15KM": GR5_MOUNTAIN_15KM,
    "GR20_HIGH_10KM": GR20_HIGH_10KM,
    "GR65_LONG_25KM": GR65_LONG_25KM,
    "GR_BROKEN": GR_BROKEN,
}
