"""Redis-backed session store.

Sessions survive server restarts and work across multiple API processes.
Each session expires automatically after SESSION_TTL seconds.
"""

import json
import secrets
from dataclasses import dataclass
from typing import Optional

from api.redis_client import get_client

_SESSION_TTL = 60 * 60 * 24 * 7  # 1 week


@dataclass
class SessionData:
    access_token: str
    refresh_token: Optional[str]
    username: str


def _key(sid: str) -> str:
    return f"session:{sid}"


def create(access_token: str, refresh_token: Optional[str], username: str) -> str:
    sid = secrets.token_urlsafe(32)
    get_client().setex(
        _key(sid),
        _SESSION_TTL,
        json.dumps({
            "access_token": access_token,
            "refresh_token": refresh_token,
            "username": username,
        }),
    )
    return sid


def get(sid: str) -> Optional[SessionData]:
    data = get_client().get(_key(sid))
    if data is None:
        return None
    return SessionData(**json.loads(data))


def delete(sid: str) -> None:
    get_client().delete(_key(sid))
