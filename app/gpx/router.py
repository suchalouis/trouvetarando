"""Endpoints HTTP du domaine GPX (M-09 à M-11)."""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.geo import Point
from app.common.http import get_http_client
from app.core.db import get_session
from app.gpx.orchestrator import GenerationError, generate_and_persist
from app.gpx.schemas import GenerateRouteRequest, GenerateRouteResponse
from app.gpx.service import NoSegmentFoundError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/route", tags=["route"])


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
