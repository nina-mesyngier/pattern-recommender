from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

import api.cache as cache
from api.deps import require_session
from api.session import SessionData
from pattern_recommender.auth import RavelryOAuth
from pattern_recommender.similarity import (
    compute_similarity,
    user_preference_weighted_similarity,
)
from pattern_recommender.user_data import UserDataFetcher

router = APIRouter()


def _client(session: SessionData) -> RavelryOAuth:
    client = RavelryOAuth()
    client.access_token = session.access_token
    client.refresh_token = session.refresh_token
    return client


@router.get("/preferences")
def preferences(session: Annotated[SessionData, Depends(require_session)]):
    """Return the user's compiled preference scores. Fast — no pattern metadata fetching."""
    df = UserDataFetcher(_client(session)).compile()
    return {"username": session.username, "preferences": df.to_dict(orient="records")}


@router.get("/recommendations")
def recommendations(
    session: Annotated[SessionData, Depends(require_session)],
    limit: int = Query(20, ge=1, le=100),
    min_score: float = Query(0.5, ge=0.0, le=1.0),
    refresh: bool = Query(False, description="Bypass the cache and recompute"),
):
    """
    Return ranked pattern recommendations for the logged-in user.

    Results are cached in Redis for 24 hours. Pass ?refresh=true to force
    a recompute (e.g. after the user has favourited new patterns).
    """
    if not refresh:
        cached = cache.get(session.username)
        if cached:
            return cached

    client = _client(session)
    try:
        prefs = UserDataFetcher(client).compile()
        if prefs.empty:
            raise HTTPException(
                status_code=422,
                detail="No pattern interactions found. Add favorites, rate a project, or save patterns to your library on Ravelry first.",
            )
        sim = compute_similarity(prefs, client, min_score=min_score)
        scores = user_preference_weighted_similarity(sim, prefs)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    top = scores.head(limit)

    result = {
        "username": session.username,
        "cached": False,
        "recommendations": [
            {"pattern_id": int(pid), "score": round(float(score), 4)}
            for pid, score in top.items()
        ],
    }

    cache.set(session.username, {**result, "cached": True})
    return result
