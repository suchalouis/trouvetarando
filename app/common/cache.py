"""Cache Redis async léger pour les résultats d'APIs externes."""

from __future__ import annotations

import json
from typing import Any

import redis.asyncio as redis

from app.core.config import settings


def _client() -> redis.Redis:
    return redis.from_url(settings.redis_url, decode_responses=True)


async def get_json(key: str) -> Any | None:
    client = _client()
    try:
        raw = await client.get(key)
        return json.loads(raw) if raw else None
    finally:
        await client.aclose()


async def set_json(key: str, value: Any, ttl_s: int) -> None:
    client = _client()
    try:
        await client.set(key, json.dumps(value), ex=ttl_s)
    finally:
        await client.aclose()
