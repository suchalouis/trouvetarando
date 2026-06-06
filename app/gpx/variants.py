"""Génération de variantes : on raffine plusieurs candidats GR et on classe
par score d'adéquation, en gardant uniquement celles qui passent la validation."""

from __future__ import annotations

import asyncio
import logging

import httpx

from app.common.geo import Point, densify_polyline
from app.gpx.gpx_io import ValidationResult, validate_route
from app.gpx.schemas import GRCandidate, Preferences, RefinedRoute, TripType
from app.gpx.service import refine_route, select_gr_candidates

logger = logging.getLogger(__name__)


class Variant:
    """Tracé final raffiné + validation."""

    def __init__(
        self,
        candidate: GRCandidate,
        route: RefinedRoute,
        validation: ValidationResult,
    ) -> None:
        self.candidate = candidate
        self.route = route
        self.validation = validation

    @property
    def adequation_score(self) -> float:
        """Score composite : moyenne pondérée des écarts (plus bas = meilleur)."""
        d = self.route.deviations
        return 0.4 * d.distance + 0.4 * d.elevation_gain + 0.2 * d.duration


def _extract_hiking_ways(candidate: GRCandidate) -> list[list[Point]]:
    """Pour la validation hiking_coverage, on utilise les points du candidat
    comme une seule "voie hiking" (vu qu'on les a déjà décomposés)."""
    return [candidate.points] if candidate.points else []


async def _build_variant(
    candidate: GRCandidate,
    preferences: Preferences,
    trip_type: TripType,
    *,
    http: httpx.AsyncClient,
) -> Variant | None:
    try:
        route = await refine_route(candidate, preferences, trip_type, http=http)
    except Exception as exc:
        logger.warning("Raffinement échoué pour candidate=%s : %s", candidate.osm_relation_id, exc)
        return None

    hiking_ways = _extract_hiking_ways(candidate)
    # Densification : la donnée OSM a souvent des trous ponctuels entre members.
    # On interpole linéairement pour garantir continuité < 100m sans masquer
    # les segments réellement isolés (hiking_coverage les détectera).
    dense_points = densify_polyline(route.points, max_segment_m=80.0)
    validation = validate_route(
        dense_points,
        None,
        hiking_ways,
        name=candidate.name or candidate.ref or f"variant-{candidate.osm_relation_id}",
    )
    return Variant(candidate=candidate, route=route, validation=validation)


async def generate_variants(
    origin: Point,
    preferences: Preferences,
    trip_type: TripType,
    *,
    http: httpx.AsyncClient,
    pool_size: int = 5,
    keep: int = 3,
    parallel: bool = False,
) -> list[Variant]:
    """Pipeline complet : sélection des candidats → refinement → validation → classement.

    - Récupère `pool_size` candidats GR depuis Overpass
    - Raffine chacun (refine_route) — séquentiel par défaut pour ne pas saturer
      les APIs externes (IGN, Open-Meteo). Passer `parallel=True` lorsque le
      cache Redis est chaud ou en CI avec des doubles mockés.
    - Valide chacun (XSD + continuité + couverture hiking)
    - Garde uniquement les variantes valides, triées par adequation_score
    - Renvoie au plus `keep` variantes
    """
    candidates = await select_gr_candidates(
        origin, preferences, trip_type, http=http, top_n=pool_size
    )
    coros = [_build_variant(c, preferences, trip_type, http=http) for c in candidates]
    if parallel:
        variants: list[Variant | None] = await asyncio.gather(*coros)
    else:
        variants = []
        for coro in coros:
            variants.append(await coro)

    valid_variants = [v for v in variants if v is not None and v.validation.is_valid]
    valid_variants.sort(key=lambda v: v.adequation_score)
    return valid_variants[:keep]
