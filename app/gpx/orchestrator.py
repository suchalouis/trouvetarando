"""Orchestration M-09 : génère un plan, persiste Plan + Route(s) en base.

Mode synchrone pour le MVP : la requête HTTP attend la fin de la génération.
La bascule asynchrone (Celery) est prévue en R-01.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from geoalchemy2.elements import WKTElement
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.geo import Point, polyline_length_m
from app.gpx.models import Plan, Route
from app.gpx.schemas import Preferences, TripType
from app.gpx.variants import Variant, generate_variants

logger = logging.getLogger(__name__)

PLAN_TTL_DAYS = 30
"""Durée de vie d'un plan en base avant purge (R-04)."""


class GenerationError(RuntimeError):
    """Aucune variante valide n'a pu être produite."""


def _linestring_wkt(points: list[Point]) -> str:
    """Construit un WKT LINESTRING SRID=4326."""
    coords = ", ".join(f"{p.lng} {p.lat}" for p in points)
    return f"SRID=4326;LINESTRING({coords})"


def _point_wkt(p: Point) -> str:
    return f"SRID=4326;POINT({p.lng} {p.lat})"


def _build_elevation_payload(variant: Variant) -> list[dict[str, float]]:
    """Profil persisté : [{lat, lng, alt, distance_cumulee}], aligné sur sample_points.

    Format identique à la sortie attendue par M-11, donc pas de transformation
    nécessaire à la lecture.
    """
    samples = variant.route.elevation_profile.sample_points
    elevations = variant.route.elevation_profile.elevations
    out: list[dict[str, float]] = []
    cumul = 0.0
    for i, p in enumerate(samples):
        if i > 0:
            cumul += polyline_length_m([samples[i - 1], p])
        alt = elevations[i] if i < len(elevations) else 0.0
        out.append(
            {
                "lat": float(p.lat),
                "lng": float(p.lng),
                "alt": float(alt),
                "distance_cumulee": round(cumul, 1),
            }
        )
    return out


def _validation_score(variant: Variant) -> float:
    """Score combiné : adequation (40%) + couverture hiking (60%)."""
    return round(0.6 * variant.validation.hiking_coverage_ratio
                 + 0.4 * (1.0 - min(1.0, variant.adequation_score)), 3)


async def generate_and_persist(
    *,
    session: AsyncSession,
    http: httpx.AsyncClient,
    origin: Point,
    preferences: Preferences,
    trip_type: TripType,
    user_id: uuid.UUID | None = None,
    pool_size: int = 5,
    keep: int = 3,
) -> Plan:
    """Génère des variantes, persiste un Plan + Route(s), renvoie le Plan."""
    plan_id = uuid.uuid4()
    now = datetime.now(UTC)
    expires_at = now + timedelta(days=PLAN_TTL_DAYS)

    variants = await generate_variants(
        origin,
        preferences,
        trip_type,
        http=http,
        pool_size=pool_size,
        keep=keep,
    )
    if not variants:
        raise GenerationError("Aucune variante valide produite pour ces préférences.")

    plan = Plan(
        id=plan_id,
        user_id=user_id,
        origin_point=WKTElement(_point_wkt(origin), srid=4326, extended=True),
        preferences=preferences.model_dump(),
        trip_type=trip_type.value,
        status="ready",
        ready_at=now,
        expires_at=expires_at,
    )
    session.add(plan)

    for idx, variant in enumerate(variants):
        route = Route(
            id=uuid.uuid4(),
            plan_id=plan_id,
            geometry=WKTElement(
                _linestring_wkt(variant.route.points), srid=4326, extended=True
            ),
            elevation_profile=_build_elevation_payload(variant),
            distance_m=variant.route.distance_m,
            elevation_gain_m=variant.route.elevation_profile.elevation_gain_m,
            elevation_loss_m=variant.route.elevation_profile.elevation_loss_m,
            duration_min=variant.route.duration_min,
            validation_score=_validation_score(variant),
            gpx_url=None,
            is_preferred=(idx == 0),
        )
        session.add(route)

    await session.commit()
    logger.info(
        "Plan %s persisté (%d variantes, origin=%.4f,%.4f, trip=%s)",
        plan_id, len(variants), origin.lat, origin.lng, trip_type.value,
    )
    return plan
