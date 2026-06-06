"""Tests d'instanciation des modèles SQLAlchemy (sans DB).

Ces tests ne valident pas la persistance — ils s'assurent simplement que les
définitions de classes sont chargeables et que les colonnes principales existent.
"""

import uuid
from datetime import UTC, datetime

from app.auth.models import User
from app.gpx.models import POI, GrSegmentCache, Plan, Route
from app.transport.models import TransportLeg


def test_user_model_attributes() -> None:
    assert User.__tablename__ == "users"
    # SQLAlchemy expose les colonnes via __table__.columns
    cols = {c.name for c in User.__table__.columns}
    assert {"id", "email", "password_hash", "display_name", "created_at", "updated_at"} <= cols


def test_plan_model_attributes() -> None:
    assert Plan.__tablename__ == "plans"
    cols = {c.name for c in Plan.__table__.columns}
    assert {"id", "user_id", "origin_point", "preferences", "trip_type",
            "status", "created_at", "ready_at", "expires_at"} <= cols


def test_route_model_attributes() -> None:
    assert Route.__tablename__ == "routes"
    cols = {c.name for c in Route.__table__.columns}
    assert {"id", "plan_id", "geometry", "elevation_profile", "distance_m",
            "elevation_gain_m", "elevation_loss_m", "duration_min",
            "validation_score", "gpx_url", "is_preferred", "created_at"} <= cols


def test_poi_model_attributes() -> None:
    assert POI.__tablename__ == "pois"
    cols = {c.name for c in POI.__table__.columns}
    assert {"id", "plan_id", "osm_id", "category", "name", "point",
            "distance_to_route_m", "attributes", "created_at"} <= cols


def test_gr_segment_cache_attributes() -> None:
    assert GrSegmentCache.__tablename__ == "gr_segments_cache"
    cols = {c.name for c in GrSegmentCache.__table__.columns}
    assert {"id", "query_hash", "bbox_geom", "segments",
            "retrieved_at", "expires_at"} <= cols


def test_transport_leg_attributes() -> None:
    assert TransportLeg.__tablename__ == "transport_legs"
    cols = {c.name for c in TransportLeg.__table__.columns}
    assert {"id", "plan_id", "direction", "mode", "origin_point",
            "destination_point", "departure_time", "arrival_time",
            "duration_min", "details", "created_at"} <= cols


def test_models_can_be_instantiated() -> None:
    """L'instanciation ne touche pas la DB ; on vérifie juste que les types
    Python pour les colonnes ne refusent rien d'évident."""
    user = User(
        id=uuid.uuid4(), email="x@y.fr", password_hash="hash",
        display_name="X",
    )
    assert user.email == "x@y.fr"

    plan = Plan(
        id=uuid.uuid4(), user_id=None,
        preferences={"distance_km": 10},
        trip_type="point_to_point", status="pending",
        expires_at=datetime.now(UTC),
    )
    assert plan.trip_type == "point_to_point"
    assert plan.status == "pending"


def test_foreign_keys_declared() -> None:
    plan_fk = next(iter(Route.__table__.columns["plan_id"].foreign_keys))
    assert plan_fk.column.table.name == "plans"
    user_fk = next(iter(Plan.__table__.columns["user_id"].foreign_keys))
    assert user_fk.column.table.name == "users"
