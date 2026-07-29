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

_REQUEST_DELAY = 0.15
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

def fetch_pattern_features(client: RavelryOAuth, pattern_ids: list[int]) -> pd.DataFrame:
    """Fetch full metadata for each pattern ID, skipping any that return 404."""
    rows: list[dict] = []
    skipped = 0
    total = len(pattern_ids)
    for i, pid in enumerate(pattern_ids, 1):
        print(f"  Fetching liked pattern {i}/{total} (id={pid})...", end="\r")
        try:
            data = client.get(f"/patterns/{pid}.json")
        except requests.exceptions.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                skipped += 1
                continue
            raise
        row = _parse_pattern(data.get("pattern", {}))
        row["pattern_id"] = pid
        rows.append(row)
        time.sleep(_REQUEST_DELAY)

    print()
    if skipped:
        print(f"  Skipped {skipped} unavailable pattern(s).")
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Step 2 — fetch candidate patterns from Ravelry search
# ---------------------------------------------------------------------------

def fetch_candidate_patterns(
    client: RavelryOAuth,
    liked_df: pd.DataFrame,
    exclude_ids: set[int],
    n: int = _N_CANDIDATES,
) -> pd.DataFrame:
    """Search Ravelry for popular unseen patterns to use as recommendation candidates."""
    craft = ""
    if not liked_df.empty:
        counts = liked_df["craft"].value_counts()
        if not counts.empty and counts.index[0]:
            craft = counts.index[0].lower()

    rows: list[dict] = []
    seen = set(exclude_ids)
    params: dict = {"page_size": min(n, 100), "sort": "popularity"}
    if craft:
        params["craft"] = craft

    print(f"Searching Ravelry for candidates (craft={craft or 'any'})...")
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
    return full.to_numpy(), list(full.columns)


# ---------------------------------------------------------------------------
# Step 4 — similarity (candidates × liked)
# ---------------------------------------------------------------------------

def compute_similarity(
    preferences: pd.DataFrame,
    client: RavelryOAuth,
    min_score: float = _DEFAULT_MIN_SCORE,
    n_candidates: int = _N_CANDIDATES,
) -> pd.DataFrame:
    """
    Return a DataFrame of cosine similarities.

    Rows   = candidate patterns (unseen by the user, sourced from Ravelry search)
    Columns = the user's liked patterns
    """
    engaged = preferences[preferences["score"] >= min_score].copy()
    liked_ids = engaged["pattern_id"].tolist()

    if not liked_ids:
        raise ValueError(f"No patterns with score >= {min_score}")

    print(f"Fetching features for {len(liked_ids)} liked patterns...")
    liked_df = fetch_pattern_features(client, liked_ids)

    if liked_df.empty:
        raise ValueError("No pattern metadata could be fetched (all returned 404).")

    candidate_df = fetch_candidate_patterns(
        client, liked_df, exclude_ids=set(liked_ids), n=n_candidates
    )

    if candidate_df.empty:
        raise ValueError("No candidate patterns found from Ravelry search.")

    # Build a single feature matrix so columns are consistent across both sets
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
    )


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
