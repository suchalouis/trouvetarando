"""Service altimétrique : IGN BDAlti (primaire) + Open-Meteo (fallback SRTM).

L'API IGN data.geopf.fr est gratuite et sans clé depuis la migration Géoplateforme 2024.
Open-Meteo Elevation est basée sur Copernicus DEM (résolution ~90m), gratuite et sans clé.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

import httpx

from app.common.geo import Point
from app.core.config import settings

logger = logging.getLogger(__name__)


class ElevationError(RuntimeError):
    pass


@dataclass(frozen=True)
class ElevationResult:
    elevations: list[float]
    source: str  # "ign" | "open-meteo"


def _chunks(seq: list[Point], size: int) -> list[list[Point]]:
    return [seq[i : i + size] for i in range(0, len(seq), size)]


async def _fetch_ign_batch(batch: list[Point], http: httpx.AsyncClient) -> list[float]:
    lons = "|".join(f"{p.lng:.6f}" for p in batch)
    lats = "|".join(f"{p.lat:.6f}" for p in batch)
    params = {
        "lon": lons,
        "lat": lats,
        "resource": "ign_rge_alti_wld",
        "zonly": "true",
    }
    # 1 retry doux sur rate-limit (429) — pause respecte la limite ~5 req/s côté IGN
    for attempt in range(2):
        response = await http.get(
            settings.ign_alti_url, params=params, timeout=settings.ign_alti_timeout_s
        )
        if response.status_code != 429:
            break
        await asyncio.sleep(1.0)
    response.raise_for_status()
    data = response.json()
    return [float(z) for z in data["elevations"]]


async def _fetch_ign_all(points: list[Point], http: httpx.AsyncClient) -> list[float]:
    """Lance les batches IGN avec une concurrence limitée (sinon l'API rate-limite)."""
    batches = _chunks(points, settings.ign_alti_batch_size)
    semaphore = asyncio.Semaphore(2)

    async def _bounded(batch: list[Point]) -> list[float]:
        async with semaphore:
            return await _fetch_ign_batch(batch, http)

    results = await asyncio.gather(*(_bounded(b) for b in batches))
    return [z for batch_result in results for z in batch_result]


async def _fetch_open_meteo(points: list[Point], http: httpx.AsyncClient) -> list[float]:
    """Open-Meteo accepte jusqu'à 100 points par appel. On batch par 100."""
    elevations: list[float] = []
    for batch in _chunks(points, 100):
        lat_csv = ",".join(f"{p.lat:.5f}" for p in batch)
        lng_csv = ",".join(f"{p.lng:.5f}" for p in batch)
        response = await http.get(
            settings.elevation_fallback_url,
            params={"latitude": lat_csv, "longitude": lng_csv},
            timeout=10.0,
        )
        response.raise_for_status()
        data = response.json()
        elevations.extend(float(z) for z in data["elevation"])
    return elevations


async def fetch_elevations(
    points: list[Point], *, http: httpx.AsyncClient
) -> ElevationResult:
    """Récupère les altitudes en mètres pour chaque point.

    Tente IGN BDAlti d'abord (résolution 25m, France métropolitaine).
    Bascule sur Open-Meteo (Copernicus DEM, ~90m) en cas de timeout ou erreur réseau.
    """
    if not points:
        return ElevationResult(elevations=[], source="ign")

    try:
        elevations = await _fetch_ign_all(points, http)
        if len(elevations) != len(points):
            raise ElevationError(
                f"IGN renvoie {len(elevations)} altitudes pour {len(points)} points"
            )
        return ElevationResult(elevations=elevations, source="ign")
    except (httpx.TimeoutException, httpx.HTTPError, ElevationError, KeyError) as exc:
        logger.warning("IGN BDAlti indisponible (%s) — fallback Open-Meteo", exc)

    try:
        elevations = await _fetch_open_meteo(points, http)
        if len(elevations) != len(points):
            raise ElevationError(
                f"Open-Meteo renvoie {len(elevations)} altitudes pour {len(points)} points"
            )
        return ElevationResult(elevations=elevations, source="open-meteo")
    except (httpx.HTTPError, ElevationError, KeyError) as exc:
        raise ElevationError(f"Tous les fournisseurs d'altimétrie ont échoué : {exc}") from exc


def compute_d_plus_minus(elevations: list[float], threshold_m: float = 1.0) -> tuple[int, int]:
    """Calcule D+ et D- cumulés, en filtrant le bruit < threshold_m.

    Implémentation : on agrège les variations consécutives jusqu'à ce qu'elles
    dépassent le seuil, ce qui élimine les micro-oscillations du DEM.
    """
    if len(elevations) < 2:
        return 0, 0

    d_plus = 0.0
    d_minus = 0.0
    accum = 0.0
    for i in range(1, len(elevations)):
        delta = elevations[i] - elevations[i - 1]
        # On accumule tant qu'on garde le même sens
        if accum == 0.0 or (accum > 0 and delta > 0) or (accum < 0 and delta < 0):
            accum += delta
        else:
            # Changement de sens : on valide l'accumulé s'il dépasse le seuil
            if abs(accum) >= threshold_m:
                if accum > 0:
                    d_plus += accum
                else:
                    d_minus += -accum
            accum = delta
    # Dernier accumulé
    if abs(accum) >= threshold_m:
        if accum > 0:
            d_plus += accum
        else:
            d_minus += -accum
    return int(round(d_plus)), int(round(d_minus))
