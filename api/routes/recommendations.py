import random
import time as _time
from typing import Annotated

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from sklearn.metrics.pairwise import cosine_similarity

import api.cache as cache
from api.cache import get_pattern, set_pattern
from api.deps import require_session
from api.session import SessionData
from pattern_recommender.auth import RavelryOAuth
from pattern_recommender.similarity import build_feature_matrix, fetch_pattern_features
from pattern_recommender.user_data import UserDataFetcher

router = APIRouter()

_MAX_CANDIDATES = 25
_POOL_MIN = 80       # fill the pool when fewer than this many entries exist
_POOL_PAGES = 2      # pages × 100 patterns fetched per fill (= 200 patterns)


def _client(session: SessionData) -> RavelryOAuth:
    client = RavelryOAuth()
    client.access_token = session.access_token
    client.refresh_token = session.refresh_token
    return client


def _fill_pool(client: RavelryOAuth, craft: str) -> None:
    """Fetch popular patterns for a craft and store lightweight entries in the pool."""
    print(f"Building {craft} pattern pool...")
    ids: list[int] = []
    for page in range(1, _POOL_PAGES + 1):
        try:
            data = client.get(
                "/patterns/search.json",
                params={"craft": craft, "sort": "popularity", "page": page, "page_size": 100},
            )
        except Exception:
            break
        for p in data.get("patterns", []):
            pid = p.get("id")
            if not pid:
                continue
            yarn_raw = p.get("yarn_weight")
            yarn_weight = yarn_raw.get("name", "") if isinstance(yarn_raw, dict) else ""
            cache.set_pool_entry(pid, {
                "id": pid,
                "name": p.get("name") or f"Pattern #{pid}",
                "permalink": p.get("permalink") or "",
                "yarn_weight": yarn_weight,
                "free": bool(p.get("free")),
            })
            ids.append(pid)
        if len(data.get("patterns", [])) < 100:
            break
        _time.sleep(0.1)
    cache.add_to_pool(craft, ids)
    print(f"  Pool: {len(ids)} {craft} patterns cached.")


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

    resolved_craft = craft.lower() if craft else "knitting"
    candidate_ids: list[int] = []
    search_meta: dict[int, dict] = {}

    # ── Try pool first (skipped when a category filter is set) ─────────────
    if not category:
        if cache.get_pool_size(resolved_craft) < _POOL_MIN:
            _fill_pool(client, resolved_craft)

        pool_ids = cache.get_pool_ids(resolved_craft) - seen_ids
        pool_entries = cache.get_pool_entries(pool_ids)

        filtered = [
            e for e in pool_entries
            if (not weight or e.get("yarn_weight", "").lower() == weight.lower())
            and (not free or e.get("free"))
        ]

        if len(filtered) >= _MAX_CANDIDATES:
            sample = random.sample(filtered, _MAX_CANDIDATES)
            candidate_ids = [e["id"] for e in sample]
            search_meta = {
                e["id"]: {"name": e["name"], "permalink": e["permalink"]}
                for e in sample
            }
            print(f"Serving {len(candidate_ids)} candidates from pool ({len(filtered)} matched filters).")

    # ── Ravelry search fallback (category filter or pool too small) ─────────
    if not candidate_ids:
        fetch_size = _MAX_CANDIDATES * (4 if free == "1" else 2)
        params: dict = {"page_size": fetch_size, "sort": "popularity", "craft": resolved_craft}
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

        new_pool_ids: list[int] = []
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
                # Cache pool entry so this pattern is available for future pool lookups
                yarn_raw = p.get("yarn_weight")
                yarn_weight = yarn_raw.get("name", "") if isinstance(yarn_raw, dict) else ""
                cache.set_pool_entry(pid, {
                    "id": pid,
                    "name": search_meta[pid]["name"],
                    "permalink": search_meta[pid]["permalink"],
                    "yarn_weight": yarn_weight,
                    "free": bool(p.get("free")),
                })
                new_pool_ids.append(pid)
            if len(candidate_ids) >= _MAX_CANDIDATES:
                break

        if new_pool_ids:
            cache.add_to_pool(resolved_craft, new_pool_ids)

    if not candidate_ids:
        raise HTTPException(
            status_code=422,
            detail="No patterns found for those filters — try a different combination.",
        )

    # ── Fetch full metadata for candidates and liked patterns ───────────────
    print(f"Fetching full metadata for {len(candidate_ids)} candidates...")
    candidate_df = fetch_pattern_features(
        client, candidate_ids, cache_get=get_pattern, cache_set=set_pattern
    )

    if not candidate_df.empty:
        candidate_df["name"] = candidate_df["pattern_id"].map(
            lambda pid: search_meta.get(pid, {}).get("name", f"Pattern #{pid}")
        )
        candidate_df["permalink"] = candidate_df["pattern_id"].map(
            lambda pid: search_meta.get(pid, {}).get("permalink", "")
        )

    if candidate_df.empty:
        raise HTTPException(status_code=422, detail="No pattern details could be fetched — try again later.")

    # ── Cosine similarity against liked patterns ────────────────────────────
    scores = np.zeros(len(candidate_df))

    if liked_ids:
        liked_df = fetch_pattern_features(
            client, liked_ids, cache_get=get_pattern, cache_set=set_pattern
        )
        if not liked_df.empty:
            all_features = pd.concat([liked_df, candidate_df], ignore_index=True)
            matrix, _ = build_feature_matrix(all_features)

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
