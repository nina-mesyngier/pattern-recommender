"""Pattern recommendation via cosine similarity.

Pipeline:
  1. fetch_pattern_features()   — full metadata for the user's liked patterns
  2. fetch_candidate_patterns() — Ravelry search for unseen patterns to rank
  3. build_feature_matrix()     — one-hot / multi-hot numeric encoding
  4. compute_similarity()       — candidates × liked cosine similarity matrix
  5. user_preference_weighted_similarity() — weighted score per candidate
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
import requests
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import MultiLabelBinarizer

from pattern_recommender.auth import RavelryOAuth

_REQUEST_DELAY = 0.05
_DEFAULT_MIN_SCORE = 0.5
_N_CANDIDATES = 100


# ---------------------------------------------------------------------------
# Shared parser
# ---------------------------------------------------------------------------

def _parse_pattern(p: dict) -> dict:
    """Normalise a pattern dict from either the search or individual endpoint."""
    yarn_raw = p.get("yarn_weight")
    if isinstance(yarn_raw, dict):
        yarn_weight = yarn_raw.get("name", "")
    else:
        yarn_weight = p.get("yarn_weight_description") or ""

    return {
        "pattern_id": p.get("id"),
        "name": p.get("name", ""),
        "craft": p.get("craft", {}).get("name", "") if p.get("craft") else "",
        "yarn_weight": yarn_weight,
        "difficulty": p.get("difficulty_average") or 0.0,
        "categories": [c["name"] for c in p.get("pattern_categories", [])],
        "tags": [t["name"] for t in p.get("tags", [])],
    }


# ---------------------------------------------------------------------------
# Step 1 — fetch liked-pattern metadata
# ---------------------------------------------------------------------------

def fetch_pattern_features(
    client: RavelryOAuth,
    pattern_ids: list[int],
    cache_get=None,
    cache_set=None,
) -> pd.DataFrame:
    """Fetch full metadata for each pattern ID, using cache when available."""
    rows: list[dict] = []
    skipped = 0
    fetched = 0
    total = len(pattern_ids)
    for i, pid in enumerate(pattern_ids, 1):
        # Try cache first
        if cache_get:
            cached = cache_get(pid)
            if cached:
                rows.append(cached)
                continue

        print(f"  Fetching pattern {i}/{total} (id={pid})...", end="\r")
        try:
            data = client.get(f"/patterns/{pid}.json")
        except requests.exceptions.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                skipped += 1
                continue
            raise
        row = _parse_pattern(data.get("pattern", {}))
        row["pattern_id"] = pid
        if cache_set:
            cache_set(pid, row)
        rows.append(row)
        fetched += 1
        time.sleep(_REQUEST_DELAY)

    if fetched or skipped:
        print()
    if skipped:
        print(f"  Skipped {skipped} unavailable pattern(s).")
    cached_count = total - fetched - skipped
    if cached_count:
        print(f"  {cached_count}/{total} patterns served from cache.")
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Step 2 — fetch candidate patterns from Ravelry search
# ---------------------------------------------------------------------------

def fetch_candidate_patterns(
    client: RavelryOAuth,
    liked_df: pd.DataFrame,
    exclude_ids: set[int],
    n: int = _N_CANDIDATES,
    craft: str = "",
    weight: str = "",
    category: str = "",
) -> pd.DataFrame:
    """Search Ravelry for popular unseen patterns using the user's chosen filters."""
    params: dict = {"page_size": min(n, 100), "sort": "popularity"}

    # User-provided filter takes priority; fall back to inferring from liked patterns
    resolved_craft = craft.lower() if craft else ""
    if not resolved_craft and not liked_df.empty:
        counts = liked_df["craft"].value_counts()
        if not counts.empty and counts.index[0]:
            resolved_craft = counts.index[0].lower()

    if resolved_craft:
        params["craft"] = resolved_craft
    if weight:
        params["weight"] = weight.lower()
    if category:
        params["pc"] = category.lower()

    print(f"Searching Ravelry (craft={resolved_craft or 'any'}, weight={weight or 'any'}, category={category or 'any'})...")
    rows: list[dict] = []
    seen = set(exclude_ids)
    try:
        data = client.get("/patterns/search.json", params=params)
        for p in data.get("patterns", []):
            pid = p.get("id")
            if pid and pid not in seen:
                seen.add(pid)
                row = _parse_pattern(p)
                row["pattern_id"] = pid
                rows.append(row)
    except Exception as exc:
        print(f"  Search failed: {exc}")

    print(f"  Found {len(rows)} candidate patterns.")
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Step 3 — feature matrix
# ---------------------------------------------------------------------------

def build_feature_matrix(features_df: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    """Encode pattern metadata into a numeric feature matrix."""
    df = features_df.reset_index(drop=True)

    onehot = pd.get_dummies(
        df[["craft", "yarn_weight"]], prefix=["craft", "weight"]
    ).astype(float)

    try:
        difficulty_binned = pd.cut(df["difficulty"], bins=5, labels=False).fillna(0)
    except ValueError:
        difficulty_binned = pd.Series(0, index=df.index)
    diff_dummies = pd.get_dummies(
        difficulty_binned.astype(int), prefix="difficulty"
    ).astype(float)

    mlb_cat = MultiLabelBinarizer()
    cat_df = pd.DataFrame(
        mlb_cat.fit_transform(df["categories"]),
        columns=[f"cat_{c}" for c in mlb_cat.classes_],
        dtype=float,
    )

    mlb_tag = MultiLabelBinarizer()
    tag_df = pd.DataFrame(
        mlb_tag.fit_transform(df["tags"]),
        columns=[f"tag_{t}" for t in mlb_tag.classes_],
        dtype=float,
    )

    full = pd.concat([onehot, diff_dummies, cat_df, tag_df], axis=1)
    matrix = full.to_numpy()
    # Keeping constant columns (e.g. craft_Knitting) is intentional: they
    # give every candidate a shared non-zero baseline with liked patterns,
    # which prevents non-matching candidates from getting a zero vector and
    # a binary 100% / 0% score split after normalisation.
    return matrix, list(full.columns)


# ---------------------------------------------------------------------------
# Step 4 — similarity (candidates × liked)
# ---------------------------------------------------------------------------

def compute_similarity(
    preferences: pd.DataFrame,
    client: RavelryOAuth,
    min_score: float = _DEFAULT_MIN_SCORE,
    n_candidates: int = _N_CANDIDATES,
    craft: str = "",
    weight: str = "",
    category: str = "",
) -> pd.DataFrame:
    """
    Return a DataFrame of cosine similarities.

    Rows    = candidate patterns (unseen, sourced from Ravelry search)
    Columns = the user's liked patterns

    If the user has no liked patterns the candidates are returned with uniform
    scores so they can still be ranked by Ravelry's popularity sort.
    """
    engaged = preferences[preferences["score"] >= min_score].copy()
    liked_ids = engaged["pattern_id"].tolist()

    liked_df = pd.DataFrame()
    if liked_ids:
        print(f"Fetching features for {len(liked_ids)} liked patterns...")
        liked_df = fetch_pattern_features(client, liked_ids)

    candidate_df = fetch_candidate_patterns(
        client, liked_df, exclude_ids=set(liked_ids),
        n=n_candidates, craft=craft, weight=weight, category=category,
    )

    if candidate_df.empty:
        raise ValueError(
            "No patterns found for those filters. Try a different craft or yarn weight."
        )

    name_map: dict[int, str] = dict(
        zip(candidate_df["pattern_id"].tolist(), candidate_df["name"].tolist())
    )

    if liked_df.empty:
        # No preference data — return candidates with equal scores (popularity order)
        scores = pd.Series(1.0, index=candidate_df["pattern_id"].tolist())
        return scores.to_frame(name="__unweighted__"), name_map

    # Build a single feature matrix so all columns are consistent
    all_features = pd.concat([liked_df, candidate_df], ignore_index=True)
    matrix, _ = build_feature_matrix(all_features)

    n_liked = len(liked_df)
    liked_matrix = matrix[:n_liked]
    candidate_matrix = matrix[n_liked:]

    print("Computing cosine similarity...")
    sim = cosine_similarity(candidate_matrix, liked_matrix)  # shape: n_candidates × n_liked

    return pd.DataFrame(
        sim,
        index=candidate_df["pattern_id"].tolist(),
        columns=liked_df["pattern_id"].tolist(),
    ), name_map


# ---------------------------------------------------------------------------
# Step 5 — rank candidates
# ---------------------------------------------------------------------------

def user_preference_weighted_similarity(
    similarity_df: pd.DataFrame,
    preferences: pd.DataFrame,
) -> pd.Series:
    """
    Score each candidate pattern (row) by the dot product of its similarity
    vector with the user's preference scores for their liked patterns (columns).

    Returns a Series sorted descending.
    """
    # No-preference fallback: compute_similarity returns a single-column frame
    if "__unweighted__" in similarity_df.columns:
        return similarity_df["__unweighted__"].sort_values(ascending=False)

    liked = preferences[preferences["score"] > 0].set_index("pattern_id")["score"]
    liked = liked[liked.index.isin(similarity_df.columns)]

    if liked.empty:
        raise ValueError("No liked patterns found in similarity matrix.")

    scores = similarity_df[liked.index].dot(liked)
    return scores.sort_values(ascending=False)


# ---------------------------------------------------------------------------
# Script entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from pattern_recommender.user_data import UserDataFetcher

    client = RavelryOAuth()
    client.authorize()

    preferences = UserDataFetcher(client).compile()
    sim_df = compute_similarity(preferences, client)
    recommendations = user_preference_weighted_similarity(sim_df, preferences)

    print("\nTop 10 recommended patterns:")
    print(recommendations.head(10).to_string())
