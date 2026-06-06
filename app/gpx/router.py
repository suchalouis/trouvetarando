"""Endpoints HTTP du domaine GPX (M-09 à M-11)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response, status
from geoalchemy2.shape import to_shape
from shapely.geometry import LineString
from shapely.geometry import Point as ShapelyPoint
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.geo import Point
from app.common.http import get_http_client
from app.core.db import get_session
from app.gpx.gpx_io import build_gpx
from app.gpx.models import Plan, Route
from app.gpx.orchestrator import GenerationError, generate_and_persist
from app.gpx.schemas import (
    ElevationSample,
    GenerateRouteRequest,
    GenerateRouteResponse,
    OriginPayload,
    PlanDetail,
    Preferences,
    RouteDetail,
    TripType,
)
from app.gpx.service import NoSegmentFoundError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/route", tags=["route"])


# ─────────────────────────────────────────────────────────────────────────────
# Helpers de désérialisation des géométries
# ─────────────────────────────────────────────────────────────────────────────


def _shape_to_origin(geom: Any) -> OriginPayload:
    """WKBElement POINT → OriginPayload(lat, lng)."""
    p: ShapelyPoint = to_shape(geom)
    return OriginPayload(lat=p.y, lng=p.x)


def _shape_to_points(geom: Any) -> list[Point]:
    """WKBElement LINESTRING → list[Point]."""
    line: LineString = to_shape(geom)
    return [Point(lat=lat, lng=lng) for lng, lat in line.coords]


def _route_to_detail(route: Route) -> RouteDetail:
    pts = _shape_to_points(route.geometry)
    samples = [ElevationSample(**row) for row in route.elevation_profile]
    return RouteDetail(
        id=route.id,
        points=[OriginPayload(lat=p.lat, lng=p.lng) for p in pts],
        distance_m=route.distance_m,
        elevation_gain_m=route.elevation_gain_m,
        elevation_loss_m=route.elevation_loss_m,
        duration_min=route.duration_min,
        validation_score=route.validation_score,
        is_preferred=route.is_preferred,
        elevation_profile=samples,
    )


async def _load_plan(session: AsyncSession, plan_id: uuid.UUID) -> Plan:
    plan = await session.get(Plan, plan_id)
    if plan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"Plan {plan_id} introuvable"
        )
    return plan


async def _load_routes(session: AsyncSession, plan_id: uuid.UUID) -> list[Route]:
    stmt = (
        select(Route)
        .where(Route.plan_id == plan_id)
        .order_by(Route.is_preferred.desc(), Route.validation_score.desc())
    )
    res = await session.execute(stmt)
    return list(res.scalars().all())


@router.post(
    "/generate",
    response_model=GenerateRouteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Génère un plan de randonnée (sync, MVP).",
)
async def generate_route(
    payload: GenerateRouteRequest,
    session: AsyncSession = Depends(get_session),
    http: httpx.AsyncClient = Depends(get_http_client),
) -> GenerateRouteResponse:
    """Pipeline complet : sélection de candidats GR → raffinement → persistance.

    MVP : traitement synchrone (le client attend la fin de la génération).
    R-01 basculera vers une exécution Celery asynchrone.
    """
    origin = Point(lat=payload.origin.lat, lng=payload.origin.lng)

    try:
        plan = await generate_and_persist(
            session=session,
            http=http,
            origin=origin,
            preferences=payload.preferences,
            trip_type=payload.trip_type,
        )
    except NoSegmentFoundError as exc:
        logger.info("No segment found: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except GenerationError as exc:
        logger.warning("Generation failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    assert plan.ready_at is not None  # status="ready" garantit ready_at != None
    return GenerateRouteResponse(
        plan_id=plan.id,
        status=plan.status,
        estimated_ready_at=plan.ready_at,
    )


# ─────────────────────────────────────────────────────────────────────────────
# M-10 — Lecture du plan complet + téléchargement GPX
# ─────────────────────────────────────────────────────────────────────────────


@router.get(
    "/{plan_id}",
    response_model=PlanDetail,
    summary="Récupère un plan complet (toutes variantes + profils).",
)
async def get_route(
    plan_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> PlanDetail:
    plan = await _load_plan(session, plan_id)
    routes = await _load_routes(session, plan_id)

    return PlanDetail(
        plan_id=plan.id,
        status=plan.status,
        trip_type=TripType(plan.trip_type),
        preferences=Preferences(**plan.preferences),
        origin=_shape_to_origin(plan.origin_point),
        created_at=plan.created_at,
        ready_at=plan.ready_at,
        expires_at=plan.expires_at,
        routes=[_route_to_detail(r) for r in routes],
    )


@router.get(
    "/{plan_id}/gpx",
    response_class=Response,
    summary="Télécharge le fichier GPX 1.1 de la variante préférée.",
    responses={200: {"content": {"application/gpx+xml": {}}}},
)
async def get_route_gpx(
    plan_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> Response:
    plan = await _load_plan(session, plan_id)
    routes = await _load_routes(session, plan_id)
    if not routes:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Aucune route pour le plan {plan_id}",
        )

    route = routes[0]  # ordonné par is_preferred desc, score desc

    # Le profil échantillonné (~100m) porte les coordonnées + altitudes alignées,
    # ce qui suffit largement pour un GPX hiking (Garmin BaseCamp, Komoot).
    # Cf. M-09 : `_build_elevation_payload` aligne lat/lng/alt sur sample_points.
    if route.elevation_profile:
        pts = [Point(lat=row["lat"], lng=row["lng"]) for row in route.elevation_profile]
        elevations = [float(row["alt"]) for row in route.elevation_profile]
    else:
        pts = _shape_to_points(route.geometry)
        elevations = None

    xml = build_gpx(
        pts,
        elevations,
        name=f"trouvetarando-{plan.id}",
        description=f"trip_type={plan.trip_type}, distance={route.distance_m}m",
    )
    return Response(
        content=xml,
        media_type="application/gpx+xml",
        headers={
            "Content-Disposition": f'attachment; filename="route-{plan.id}.gpx"',
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
# M-11 — Profil altimétrique de la variante préférée
# ─────────────────────────────────────────────────────────────────────────────


@router.get(
    "/{plan_id}/profile",
    response_model=list[ElevationSample],
    summary="Profil altimétrique de la variante préférée.",
)
async def get_route_profile(
    plan_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
) -> list[ElevationSample]:
    await _load_plan(session, plan_id)  # 404 si plan inexistant
    routes = await _load_routes(session, plan_id)
    if not routes:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Aucune route pour le plan {plan_id}",
        )
    route = routes[0]  # variant préférée
    return [ElevationSample(**row) for row in route.elevation_profile]
