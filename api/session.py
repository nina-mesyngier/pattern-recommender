"""In-memory session store. Replace with Redis or a database for multi-process deployments."""

import secrets
from dataclasses import dataclass
from typing import Optional

@dataclass
class SessionData:
    access_token: str
    refresh_token: Optional[str]
    username: str

_store: dict[str, SessionData] = {}


def create(access_token: str, refresh_token: Optional[str], username: str) -> str:
    sid = secrets.token_urlsafe(32)
    _store[sid] = SessionData(
        access_token=access_token,
        refresh_token=refresh_token,
        username=username,
    )
    return sid


def get(sid: str) -> Optional[SessionData]:
    return _store.get(sid)


def delete(sid: str) -> None:
    _store.pop(sid, None)
