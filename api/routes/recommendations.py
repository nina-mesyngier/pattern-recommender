from typing import Annotated

from fastapi import APIRouter, Depends, Query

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
):
    """
    Run the full recommendation pipeline and return ranked pattern IDs.
    Slow on first call — fetches metadata for every pattern the user has engaged with.
    Consider adding caching before exposing this to real users.
    """
    client = _client(session)
    prefs = UserDataFetcher(client).compile()
    sim = compute_similarity(prefs, client, min_score=min_score)
    scores = user_preference_weighted_similarity(sim, prefs)
    top = scores.head(limit)
    return {
        "username": session.username,
        "recommendations": [
            {"pattern_id": int(pid), "score": round(float(score), 4)}
            for pid, score in top.items()
        ],
    }
