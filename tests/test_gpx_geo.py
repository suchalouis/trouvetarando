from app.common.geo import Point, bbox_around, haversine_m, polyline_length_m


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
