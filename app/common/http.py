"""Client HTTP partagé pour les dépendances FastAPI."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx

_DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)


async def get_http_client() -> AsyncIterator[httpx.AsyncClient]:
    """Dépendance FastAPI qui fournit un AsyncClient httpx scoped à la requête."""
    async with httpx.AsyncClient(timeout=_DEFAULT_TIMEOUT) as client:
        yield client
