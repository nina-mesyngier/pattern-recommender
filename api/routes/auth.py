import os
from typing import Annotated, Optional

from fastapi import APIRouter, Cookie, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

import api.cache as cache
import api.session as store
from pattern_recommender.auth import RavelryOAuth

router = APIRouter()

# Pending OAuth clients keyed by state token — removed after use.
# For a personal single-user app this is fine; a multi-user deployment
# would store state in Redis or a database instead.
_pending: dict[str, RavelryOAuth] = {}


@router.get("/login")
def login():
    """Redirect the browser to Ravelry's OAuth authorisation page."""
    client = RavelryOAuth()
    auth_url = client.get_authorization_url()
    _pending[client._state] = client
    return RedirectResponse(auth_url)


class ExchangeRequest(BaseModel):
    code: str
    state: str


@router.post("/exchange")
def exchange(body: ExchangeRequest):
    """
    Called server-side by the Next.js /api/auth/callback route handler.
    Exchanges the authorisation code for tokens and returns a session ID.
    """
    client = _pending.pop(body.state, None)
    if client is None:
        raise HTTPException(status_code=400, detail="Invalid or expired state parameter")

    tokens = client.exchange_code_for_token(body.code, body.state)
    user_data = client.get("/current_user.json")
    username = user_data["current_user"]["username"]

    session_id = store.create(
        access_token=tokens["access_token"],
        refresh_token=tokens.get("refresh_token"),
        username=username,
    )
    return {"session_id": session_id, "username": username}


@router.get("/me")
def me(session_id: Annotated[Optional[str], Cookie()] = None):
    if not session_id:
        return {"user": None}
    data = store.get(session_id)
    return {"user": {"username": data.username} if data else None}


@router.post("/logout")
def logout(session_id: Annotated[Optional[str], Cookie()] = None):
    if session_id:
        session = store.get(session_id)
        if session:
            cache.invalidate(session.username)
        store.delete(session_id)
    return {"ok": True}
