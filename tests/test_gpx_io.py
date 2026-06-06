from app.common.geo import Point
from app.gpx.gpx_io import (
    build_gpx,
    check_continuity,
    hiking_coverage_ratio,
    validate_gpx_xsd,
    validate_route,
)


def test_build_gpx_valid_xml() -> None:
    pts = [Point(45.0, 6.0), Point(45.001, 6.001), Point(45.002, 6.002)]
    xml = build_gpx(pts, elevations=[100.0, 110.0, 120.0])
    assert xml.startswith("<?xml")
    # GPX 1.1 root element
    assert 'version="1.1"' in xml
    assert "<trkpt" in xml
    assert "<ele>" in xml


def test_validate_gpx_xsd_passes_for_built_gpx() -> None:
    pts = [Point(45.0, 6.0), Point(45.001, 6.001), Point(45.002, 6.002)]
    xml = build_gpx(pts, elevations=[100.0, 110.0, 120.0])
    ok, errs = validate_gpx_xsd(xml)
    assert ok, f"erreurs XSD : {errs}"


def test_validate_gpx_xsd_rejects_invalid() -> None:
    ok, errs = validate_gpx_xsd("<not_gpx><foo/></not_gpx>")
    assert not ok
    assert errs


def test_continuity_passes_for_dense_polyline() -> None:
    # 0.001° lat ≈ 111m, donc pile à la limite
    pts = [Point(45.0 + i * 0.0008, 6.0) for i in range(10)]  # ~88m entre points
    ok, errs = check_continuity(pts, max_gap_m=100)
    assert ok
    assert errs == []


def test_continuity_fails_when_gap_too_large() -> None:
    pts = [Point(45.0, 6.0), Point(45.01, 6.0), Point(45.011, 6.0)]  # gap ~1110m
    ok, errs = check_continuity(pts, max_gap_m=100)
    assert not ok
    assert len(errs) >= 1


def test_hiking_coverage_100_when_route_equals_way() -> None:
    pts = [Point(45.0 + i * 0.0001, 6.0) for i in range(50)]
    coverage = hiking_coverage_ratio(pts, [pts])
    assert coverage == 1.0


def test_hiking_coverage_low_when_far_from_way() -> None:
    way = [Point(45.0, 6.0), Point(45.01, 6.0)]
    # route à ~1km à l'est du way → bien hors buffer 30m
    far_route = [Point(45.0 + i * 0.0001, 6.01) for i in range(20)]
    coverage = hiking_coverage_ratio(far_route, [way])
    assert coverage < 0.2


def test_validate_route_passes_for_valid_data() -> None:
    pts = [Point(45.0 + i * 0.0005, 6.0) for i in range(30)]  # ~55m entre points
    elevs = [100.0 + i * 2 for i in range(30)]
    result = validate_route(pts, elevs, [pts])
    assert result.xsd_ok
    assert result.continuity_ok
    assert result.hiking_coverage_ratio == 1.0
    assert result.is_valid
    assert result.errors == []
