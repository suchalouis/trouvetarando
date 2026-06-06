"""Schemas Pydantic du domaine GPX."""

from __future__ import annotations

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
