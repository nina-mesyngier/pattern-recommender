from __future__ import annotations

"""Redis-backed cache for the recommendations pipeline.

Three namespaces:
  recs:{key}          — computed recommendation lists, 24-hour TTL
  pattern:{id}        — full Ravelry metadata per pattern, 7-day TTL
  pool:{craft}        — SET of pattern IDs for that craft, 7-day TTL
  pool_entry:{id}     — lightweight search-level metadata used for pool
                        filtering (craft, yarn_weight, free), 7-day TTL
"""

import json
from typing import Any, Optional

from api.redis_client import get_client

_RECS_TTL    = 60 * 60 * 24        # 24 hours
_PATTERN_TTL = 60 * 60 * 24 * 7    # 7 days
_POOL_TTL    = 60 * 60 * 24 * 7    # 7 days


# ── Recommendation results ────────────────────────────────────────────────────

def get(key: str) -> Optional[dict[str, Any]]:
    data = get_client().get(f"recs:{key}")
    return json.loads(data) if data else None


def set(key: str, payload: dict[str, Any]) -> None:
    get_client().setex(f"recs:{key}", _RECS_TTL, json.dumps(payload))


def invalidate(key: str) -> None:
    get_client().delete(f"recs:{key}")


# ── Full pattern metadata (categories, tags, difficulty) ─────────────────────

def get_pattern(pattern_id: int) -> Optional[dict]:
    data = get_client().get(f"pattern:{pattern_id}")
    return json.loads(data) if data else None


def set_pattern(pattern_id: int, metadata: dict) -> None:
    get_client().setex(f"pattern:{pattern_id}", _PATTERN_TTL, json.dumps(metadata))


# ── Pattern pool ──────────────────────────────────────────────────────────────

def get_pool_size(craft: str) -> int:
    return get_client().scard(f"pool:{craft}")


def add_to_pool(craft: str, pattern_ids: list[int]) -> None:
    if pattern_ids:
        get_client().sadd(f"pool:{craft}", *pattern_ids)
        get_client().expire(f"pool:{craft}", _POOL_TTL)


def get_pool_ids(craft: str) -> set[int]:
    return {int(x) for x in get_client().smembers(f"pool:{craft}")}


def set_pool_entry(pattern_id: int, entry: dict) -> None:
    get_client().setex(f"pool_entry:{pattern_id}", _POOL_TTL, json.dumps(entry))


def get_pool_entries(pattern_ids: set[int]) -> list[dict]:
    """Bulk-fetch pool entries in a single Redis pipeline round-trip."""
    if not pattern_ids:
        return []
    ids = list(pattern_ids)
    pipe = get_client().pipeline()
    for pid in ids:
        pipe.get(f"pool_entry:{pid}")
    return [json.loads(r) for r in pipe.execute() if r is not None]
