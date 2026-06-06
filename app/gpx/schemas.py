"""Schemas Pydantic du domaine GPX."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.common.geo import Point


class TripType(StrEnum):
    LOOP = "loop"
    OUT_AND_BACK = "out_and_back"
    POINT_TO_POINT = "point_to_point"


class Preferences(BaseModel):
    distance_km: float = Field(gt=0, le=200)
    elevation_gain_m: int = Field(ge=0, le=10_000)
    duration_min: int = Field(gt=0, le=24 * 60)


class GRCandidate(BaseModel):
    osm_relation_id: int
    name: str | None
    ref: str | None
    points: list[Point]
    distance_m: int
    score: float

    model_config = {"arbitrary_types_allowed": True}


class ElevationProfile(BaseModel):
    """Profil altimétrique d'un tronçon.

    On échantillonne la polyligne à ~100 m pour limiter la charge API ; les
    altitudes (`elevations`) sont alignées 1-à-1 sur `sample_points`.
    """
    sample_points: list[Point]
    elevations: list[float]  # mètres, même longueur que sample_points
    elevation_gain_m: int  # D+ cumulé
    elevation_loss_m: int  # D- cumulé
    source: str  # "ign" | "open-meteo"

    model_config = {"arbitrary_types_allowed": True}


class Deviations(BaseModel):
    """Écarts normalisés (en %) entre le tracé final et les préférences."""
    distance: float
    elevation_gain: float
    duration: float

    @property
    def max(self) -> float:
        return max(self.distance, self.elevation_gain, self.duration)


class RefinedRoute(BaseModel):
    """Tracé final après ajustement BRouter + recomputation altimétrique."""
    points: list[Point]
    distance_m: int
    duration_min: int  # Naismith
    elevation_profile: ElevationProfile
    deviations: Deviations
    iterations: int  # nombre d'itérations effectives
    used_brouter: bool

    model_config = {"arbitrary_types_allowed": True}


# ─────────────────────────────────────────────────────────────────────────────
# API schemas (M-09 / M-10 / M-11)
# ─────────────────────────────────────────────────────────────────────────────


class OriginPayload(BaseModel):
    """Origine d'une demande de génération."""
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class GenerateRouteRequest(BaseModel):
    """Body de `POST /api/v1/route/generate`."""
    origin: OriginPayload
    preferences: Preferences
    trip_type: TripType


class GenerateRouteResponse(BaseModel):
    """Réponse de `POST /api/v1/route/generate`."""
    plan_id: uuid.UUID
    status: str
    estimated_ready_at: datetime


class ElevationSample(BaseModel):
    """Un point du profil altimétrique persisté."""
    lat: float
    lng: float
    alt: float
    distance_cumulee: float


class RouteDetail(BaseModel):
    """Une variante de tracé pour `GET /api/v1/route/{id}`."""
    id: uuid.UUID
    points: list[OriginPayload]  # liste de {lat, lng}
    distance_m: int
    elevation_gain_m: int
    elevation_loss_m: int
    duration_min: int
    validation_score: float
    is_preferred: bool
    elevation_profile: list[ElevationSample]


class PlanDetail(BaseModel):
    """Plan complet renvoyé par `GET /api/v1/route/{id}`."""
    plan_id: uuid.UUID
    status: str
    trip_type: TripType
    preferences: Preferences
    origin: OriginPayload
    created_at: datetime
    ready_at: datetime | None
    expires_at: datetime
    routes: list[RouteDetail]
