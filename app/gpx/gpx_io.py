"""Génération et validation de fichiers GPX 1.1."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import gpxpy
import gpxpy.gpx
from lxml import etree

from app.common.geo import Point, haversine_m

GPX_XSD_PATH = Path(__file__).parent / "schemas_xsd" / "gpx_1_1.xsd"

CONTINUITY_MAX_GAP_M = 100.0
HIKING_COVERAGE_THRESHOLD = 0.70  # 70% du tracé doit être proche d'un way hiking
HIKING_BUFFER_M = 30.0  # tolérance autour des ways hiking


@dataclass(frozen=True)
class ValidationResult:
    is_valid: bool
    xsd_ok: bool
    continuity_ok: bool
    hiking_coverage_ratio: float
    errors: list[str]


_xsd_schema: etree.XMLSchema | None = None


def _get_schema() -> etree.XMLSchema:
    global _xsd_schema
    if _xsd_schema is None:
        _xsd_schema = etree.XMLSchema(etree.parse(str(GPX_XSD_PATH)))
    return _xsd_schema


def build_gpx(
    points: list[Point],
    elevations: list[float] | None = None,
    *,
    name: str = "trouvetarando",
    description: str | None = None,
) -> str:
    """Construit un fichier GPX 1.1 conforme au schéma officiel."""
    gpx = gpxpy.gpx.GPX()
    gpx.creator = "trouvetarando/0.1"
    gpx.name = name
    if description:
        gpx.description = description
    gpx.time = datetime.now(UTC)

    track = gpxpy.gpx.GPXTrack(name=name)
    gpx.tracks.append(track)
    segment = gpxpy.gpx.GPXTrackSegment()
    track.segments.append(segment)

    if elevations is not None and len(elevations) != len(points):
        elevations = None

    for i, p in enumerate(points):
        elevation = elevations[i] if elevations is not None else None
        segment.points.append(
            gpxpy.gpx.GPXTrackPoint(latitude=p.lat, longitude=p.lng, elevation=elevation)
        )

    return gpx.to_xml(version="1.1")


def validate_gpx_xsd(xml_str: str) -> tuple[bool, list[str]]:
    """Vérifie la conformité du XML contre le schéma GPX 1.1."""
    try:
        doc = etree.fromstring(xml_str.encode("utf-8"))
    except etree.XMLSyntaxError as exc:
        return False, [f"XMLSyntaxError: {exc}"]
    schema = _get_schema()
    if schema.validate(doc):
        return True, []
    return False, [str(err) for err in schema.error_log]


def check_continuity(points: list[Point], max_gap_m: float = CONTINUITY_MAX_GAP_M) -> tuple[bool, list[str]]:
    """Vérifie qu'aucun écart entre points consécutifs ne dépasse `max_gap_m`."""
    errors: list[str] = []
    for i in range(1, len(points)):
        gap = haversine_m(points[i - 1], points[i])
        if gap > max_gap_m:
            errors.append(f"gap of {gap:.0f}m at index {i} (max {max_gap_m:.0f}m)")
    return len(errors) == 0, errors


def _approx_distance_m_lat_lng(lat: float) -> tuple[float, float]:
    """Renvoie (mètres par degré lat, mètres par degré lng) à la latitude donnée."""
    import math

    lat_rad = math.radians(lat)
    m_per_lat = 111_132.0
    m_per_lng = 111_320.0 * math.cos(lat_rad)
    return m_per_lat, max(m_per_lng, 1.0)


def hiking_coverage_ratio(
    route_points: list[Point],
    hiking_ways: list[list[Point]],
    *,
    buffer_m: float = HIKING_BUFFER_M,
) -> float:
    """Proportion (0..1) des points du tracé situés à moins de `buffer_m` d'un way hiking.

    Implémentation : on construit un buffer Shapely autour des ways (en utilisant
    une projection approximative équirectangulaire à la latitude moyenne du tracé).
    """
    if not route_points or not hiking_ways:
        return 0.0

    from shapely.geometry import LineString, MultiLineString
    from shapely.geometry import Point as ShapelyPoint
    from shapely.ops import unary_union

    mid_lat = sum(p.lat for p in route_points) / len(route_points)
    m_per_lat, m_per_lng = _approx_distance_m_lat_lng(mid_lat)

    def project(p: Point) -> tuple[float, float]:
        return (p.lng * m_per_lng, p.lat * m_per_lat)

    lines: list[LineString] = []
    for way in hiking_ways:
        if len(way) < 2:
            continue
        lines.append(LineString([project(p) for p in way]))
    if not lines:
        return 0.0

    union = unary_union(lines if len(lines) > 1 else lines[0])
    if isinstance(union, LineString | MultiLineString):
        buffer = union.buffer(buffer_m)
    else:
        return 0.0

    inside = sum(1 for p in route_points if buffer.contains(ShapelyPoint(*project(p))))
    return inside / len(route_points)


def validate_route(
    points: list[Point],
    elevations: list[float] | None,
    hiking_ways: list[list[Point]],
    *,
    name: str = "trouvetarando",
) -> ValidationResult:
    """Validation complète : XSD GPX 1.1 + continuité < 100m + couverture hiking ≥ 70%."""
    errors: list[str] = []

    # 1. Génération + XSD
    gpx_xml = build_gpx(points, elevations, name=name)
    xsd_ok, xsd_errs = validate_gpx_xsd(gpx_xml)
    errors.extend(f"xsd: {e}" for e in xsd_errs)

    # 2. Continuité
    cont_ok, cont_errs = check_continuity(points)
    errors.extend(f"continuity: {e}" for e in cont_errs)

    # 3. Couverture hiking
    coverage = hiking_coverage_ratio(points, hiking_ways)
    coverage_ok = coverage >= HIKING_COVERAGE_THRESHOLD
    if not coverage_ok:
        errors.append(
            f"hiking_coverage: {coverage * 100:.0f}% < {HIKING_COVERAGE_THRESHOLD * 100:.0f}%"
        )

    return ValidationResult(
        is_valid=xsd_ok and cont_ok and coverage_ok,
        xsd_ok=xsd_ok,
        continuity_ok=cont_ok,
        hiking_coverage_ratio=coverage,
        errors=errors,
    )
