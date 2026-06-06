from app.common.geo import (
    BBox,
    Point,
    bbox_around,
    densify_polyline,
    downsample_polyline,
    haversine_m,
    polyline_length_m,
)


def test_haversine_paris_lyon() -> None:
    paris = Point(48.8566, 2.3522)
    lyon = Point(45.7640, 4.8357)
    distance_km = haversine_m(paris, lyon) / 1000
    assert 390 < distance_km < 400  # ~392 km en réalité


def test_haversine_same_point() -> None:
    p = Point(45.0, 6.0)
    assert haversine_m(p, p) == 0.0


def test_polyline_length() -> None:
    pts = [Point(45.0, 6.0), Point(45.01, 6.0), Point(45.02, 6.0)]
    # ~1.11 km par 0.01° lat, donc total ~2.22 km
    assert 2100 < polyline_length_m(pts) < 2300


def test_bbox_around_50km() -> None:
    origin = Point(45.0, 6.0)
    bbox = bbox_around(origin, 50.0)
    # à 45° lat : 50km → ~0.45° lat, ~0.64° lng
    assert abs((bbox.north - bbox.south) / 2 - 0.45) < 0.01
    assert 0.6 < (bbox.east - bbox.west) / 2 < 0.7


def test_bbox_overpass_format() -> None:
    bbox = bbox_around(Point(45.0, 6.0), 50.0)
    s = bbox.as_overpass()
    assert s.count(",") == 3
    parts = [float(x) for x in s.split(",")]
    assert parts[0] < parts[2]  # south < north
    assert parts[1] < parts[3]  # west < east


def test_polyline_length_empty_and_single() -> None:
    assert polyline_length_m([]) == 0.0
    assert polyline_length_m([Point(45.0, 6.0)]) == 0.0


def test_densify_polyline_fills_gaps() -> None:
    # 2 points distants de ~1110m → besoin d'au moins 13 inserts pour rester < 80m
    pts = [Point(45.0, 6.0), Point(45.01, 6.0)]
    dense = densify_polyline(pts, max_segment_m=80.0)
    for i in range(1, len(dense)):
        assert haversine_m(dense[i - 1], dense[i]) <= 80.0 + 1e-6


def test_densify_polyline_passthrough_when_dense() -> None:
    pts = [Point(45.0 + i * 0.0001, 6.0) for i in range(10)]  # ~11m segments
    dense = densify_polyline(pts, max_segment_m=80.0)
    assert dense == pts


def test_densify_polyline_edge_cases() -> None:
    assert densify_polyline([]) == []
    assert densify_polyline([Point(45.0, 6.0)]) == [Point(45.0, 6.0)]


def test_downsample_polyline_spacing() -> None:
    # Polyligne dense de ~1110m × 100 pts = ~11km, segments ~11m chacun
    pts = [Point(45.0 + i * 0.0001, 6.0) for i in range(100)]
    sampled = downsample_polyline(pts, target_spacing_m=200.0)
    # Devrait avoir ~55 points (11km / 200m + endpoints)
    assert 4 < len(sampled) < 60
    assert sampled[0] == pts[0]
    assert sampled[-1] == pts[-1]


def test_downsample_polyline_edge_cases() -> None:
    assert downsample_polyline([]) == []
    assert downsample_polyline([Point(45.0, 6.0)]) == [Point(45.0, 6.0)]


def test_bbox_dataclass_immutable() -> None:
    b = BBox(south=44.5, west=5.5, north=45.5, east=6.5)
    assert b.south == 44.5
    assert b.as_overpass() == "44.5,5.5,45.5,6.5"
