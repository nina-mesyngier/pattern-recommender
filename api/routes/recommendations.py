from typing import Annotated

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from sklearn.metrics.pairwise import cosine_similarity

import api.cache as cache
from api.deps import require_session
from api.session import SessionData
from pattern_recommender.auth import RavelryOAuth
from pattern_recommender.similarity import build_feature_matrix, fetch_pattern_features
from pattern_recommender.user_data import UserDataFetcher

router = APIRouter()

_MAX_CANDIDATES = 25  # fetched individually for real metadata



def _client(session: SessionData) -> RavelryOAuth:
    client = RavelryOAuth()
    client.access_token = session.access_token
    client.refresh_token = session.refresh_token
    return client


@router.get("/preferences")
def preferences(session: Annotated[SessionData, Depends(require_session)]):
    df = UserDataFetcher(_client(session)).compile()
    return {"username": session.username, "preferences": df.to_dict(orient="records")}


@router.get("/recommendations")
def recommendations(
    session: Annotated[SessionData, Depends(require_session)],
    limit: int = Query(20, ge=1, le=100),
    refresh: bool = Query(False),
    craft: str = Query("", description="knitting or crochet"),
    weight: str = Query("", description="Yarn weight slug, e.g. worsted"),
    category: str = Query("", description="Ravelry category permalink, e.g. socks"),
    free: str = Query("", description="Pass '1' to restrict to free patterns"),
):
    """
    Search Ravelry with the user's filters, fetch full metadata for the top
    candidates, compute cosine similarity against the user's liked patterns,
    and return sorted by match percentage.
    """
    cache_key = f"{session.username}:{craft}:{weight}:{category}:{free}"

    if not refresh:
        cached = cache.get(cache_key)
        if cached:
            return cached

    client = _client(session)

    # ── User preference data ────────────────────────────────────────────────
    try:
        prefs = UserDataFetcher(client).compile()
    except Exception:
        prefs = pd.DataFrame()

    seen_ids: set[int] = set(prefs["pattern_id"].tolist()) if not prefs.empty else set()
    liked_ids: list[int] = (
        prefs[prefs["score"] >= 0.5]["pattern_id"].tolist()
        if not prefs.empty else []
    )

    # ── Search Ravelry for candidate IDs ───────────────────────────────────
    pool_size = _MAX_CANDIDATES * 4 if free == "1" else _MAX_CANDIDATES * 2
    params: dict = {"page_size": pool_size, "sort": "popularity"}
    if craft:
        params["craft"] = craft.lower()
    if weight:
        params["weight"] = weight.lower()
    if category:
        params["pc"] = category.lower()
    if free == "1":
        params["free"] = 1

    try:
        data = client.get("/patterns/search.json", params=params)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ravelry search failed: {exc}")

    # Collect candidate IDs and names from the search response.
    # When free-only is requested, also filter client-side on the `free` field
    # returned by Ravelry, since the search param alone is not always reliable.
    search_meta: dict[int, dict] = {}
    candidate_ids: list[int] = []
    for p in data.get("patterns", []):
        pid = p.get("id")
        if pid and pid not in seen_ids:
            if free == "1" and not p.get("free"):
                continue
            candidate_ids.append(pid)
            search_meta[pid] = {
                "name": p.get("name") or f"Pattern #{pid}",
                "permalink": p.get("permalink") or "",
            }
        if len(candidate_ids) >= _MAX_CANDIDATES:
            break

    if not candidate_ids:
        raise HTTPException(
            status_code=422,
            detail="No patterns found for those filters — try a different combination.",
        )

    # ── Fetch full metadata for candidates and liked patterns ───────────────
    print(f"Fetching details for {len(candidate_ids)} candidates...")
    candidate_df = fetch_pattern_features(client, candidate_ids)

    # Restore names/permalinks from the faster search response
    if not candidate_df.empty:
        candidate_df["name"] = candidate_df["pattern_id"].map(
            lambda pid: search_meta.get(pid, {}).get("name", f"Pattern #{pid}")
        )
        candidate_df["permalink"] = candidate_df["pattern_id"].map(
            lambda pid: search_meta.get(pid, {}).get("permalink", "")
        )

    if candidate_df.empty:
        raise HTTPException(
            status_code=422,
            detail="No pattern details could be fetched — try again later.",
        )

    # ── Cosine similarity against liked patterns ────────────────────────────
    scores = np.zeros(len(candidate_df))

    if liked_ids:
        liked_df = fetch_pattern_features(client, liked_ids)

        if not liked_df.empty:
            all_features = pd.concat([liked_df, candidate_df], ignore_index=True)
            matrix, kept_cols = build_feature_matrix(all_features)

            liked_matrix = matrix[: len(liked_df)]
            candidate_matrix = matrix[len(liked_df):]

            pref_scores = prefs.set_index("pattern_id")["score"]
            weights = np.array(
                [pref_scores.get(pid, 0.5) for pid in liked_df["pattern_id"]]
            )
            weights = weights / weights.sum()

            sim = cosine_similarity(candidate_matrix, liked_matrix)
            scores = sim @ weights
            lo, hi = scores.min(), scores.max()
            if hi > lo:
                scores = (scores - lo) / (hi - lo)
            elif hi > 0:
                scores = scores / hi

    candidate_df["score"] = scores
    candidate_df = candidate_df.sort_values("score", ascending=False)

    result = {
        "username": session.username,
        "cached": False,
        "recommendations": [
            {
                "pattern_id": int(row["pattern_id"]),
                "name": row["name"],
                "permalink": row["permalink"],
                "score": round(float(row["score"]), 4),
            }
            for _, row in candidate_df.head(limit).iterrows()
        ],
    }

    cache.set(cache_key, {**result, "cached": True})
    return result
