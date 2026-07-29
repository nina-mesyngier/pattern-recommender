"""Redis-backed cache for the recommendations pipeline.

The expensive work — fetching every engaged pattern's metadata from Ravelry
and computing the similarity matrix — is cached per user for 24 hours.
Pass ?refresh=true to any endpoint to bypass the cache and recompute.
"""

import json
from typing import Any, Optional

from api.redis_client import get_client

_RECS_TTL = 60 * 60 * 24  # 24 hours


def _key(username: str) -> str:
    return f"recs:{username}"


def get(username: str) -> Optional[dict[str, Any]]:
    data = get_client().get(_key(username))
    return json.loads(data) if data else None


def set(username: str, payload: dict[str, Any]) -> None:
    get_client().setex(_key(username), _RECS_TTL, json.dumps(payload))


def invalidate(username: str) -> None:
    get_client().delete(_key(username))
