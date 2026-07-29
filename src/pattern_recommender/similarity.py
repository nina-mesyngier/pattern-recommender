"""Build pattern feature vectors and compute pattern-pattern cosine similarity.

Pipeline:
  1. fetch_pattern_features()  — pull metadata for a list of pattern IDs
  2. build_feature_matrix()    — one-hot / multi-hot encode into a numeric matrix
  3. compute_similarity()      — cosine similarity across all patterns
  4. top_similar_patterns()    — convenience look-up for a single pattern
"""

from __future__ import annotations

import time

import numpy as np
import pandas as pd
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import MultiLabelBinarizer

from pattern_recommender.auth import RavelryOAuth

_REQUEST_DELAY = 0.15  # seconds between single-pattern fetches
_DEFAULT_MIN_SCORE = 0.5  # only build features for patterns the user engaged with


# ---------------------------------------------------------------------------
# Step 1 — fetch pattern metadata
# ---------------------------------------------------------------------------

def fetch_pattern_features(client: RavelryOAuth, pattern_ids: list[int]) -> pd.DataFrame:
    """
    Fetch metadata for each pattern ID and return a flat DataFrame.

    Columns returned:
      pattern_id, name, craft, yarn_weight, difficulty,
      categories (list[str]), tags (list[str])
    """
    rows: list[dict] = []
    total = len(pattern_ids)
    for i, pid in enumerate(pattern_ids, 1):
        print(f"  Fetching pattern {i}/{total} (id={pid})...", end="\r")
        data = client.get(f"/patterns/{pid}.json")
        p = data.get("pattern", {})

        rows.append({
            "pattern_id": pid,
            "name": p.get("name", ""),
            # Craft: "Knitting", "Crochet", etc.
            "craft": p.get("craft", {}).get("name", "") if p.get("craft") else "",
            # Yarn weight: "Fingering", "Worsted", etc.
            "yarn_weight": (
                p.get("yarn_weight", {}).get("name", "")
                if p.get("yarn_weight") else ""
            ),
            # Difficulty averaged from user ratings (float 0–10 on Ravelry)
            "difficulty": p.get("difficulty_average") or 0.0,
            # Lists of category/tag names
            "categories": [c["name"] for c in p.get("pattern_categories", [])],
            "tags": [t["name"] for t in p.get("tags", [])],
        })
        time.sleep(_REQUEST_DELAY)

    print()  # newline after progress line
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Step 2 — feature matrix
# ---------------------------------------------------------------------------

def build_feature_matrix(features_df: pd.DataFrame) -> tuple[np.ndarray, list[str]]:
    """
    Encode pattern metadata into a numeric feature matrix.

    Encoding:
      - craft, yarn_weight  → one-hot (pd.get_dummies)
      - categories, tags    → multi-hot (MultiLabelBinarizer)
      - difficulty          → binned into 5 equal-width buckets, then one-hot

    Returns (matrix, feature_names).
    """
    df = features_df.reset_index(drop=True)

    # One-hot: craft and yarn weight
    onehot = pd.get_dummies(
        df[["craft", "yarn_weight"]],
        prefix=["craft", "weight"],
    ).astype(float)

    # Difficulty → 5 bins
    difficulty_binned = pd.cut(df["difficulty"], bins=5, labels=False).fillna(0)
    diff_dummies = pd.get_dummies(difficulty_binned.astype(int), prefix="difficulty").astype(float)

    # Multi-hot: categories
    mlb_cat = MultiLabelBinarizer()
    cat_matrix = mlb_cat.fit_transform(df["categories"])
    cat_df = pd.DataFrame(cat_matrix, columns=[f"cat_{c}" for c in mlb_cat.classes_], dtype=float)

    # Multi-hot: tags
    mlb_tag = MultiLabelBinarizer()
    tag_matrix = mlb_tag.fit_transform(df["tags"])
    tag_df = pd.DataFrame(tag_matrix, columns=[f"tag_{t}" for t in mlb_tag.classes_], dtype=float)

    full = pd.concat([onehot, diff_dummies, cat_df, tag_df], axis=1)
    return full.to_numpy(), list(full.columns)


# ---------------------------------------------------------------------------
# Step 3 — similarity matrix
# ---------------------------------------------------------------------------

def compute_similarity(
    preferences: pd.DataFrame,
    client: RavelryOAuth,
    min_score: float = _DEFAULT_MIN_SCORE,
) -> pd.DataFrame:
    """
    Build a pattern × pattern cosine similarity DataFrame for patterns
    the user engaged with (score >= min_score).

    Args:
        preferences: DataFrame from UserDataFetcher.compile()
        client:      authenticated RavelryOAuth instance
        min_score:   minimum preference score to include a pattern

    Returns:
        Square DataFrame (pattern_id index × pattern_id columns), values in [0, 1].
    """
    engaged = preferences[preferences["score"] >= min_score].copy()
    pattern_ids = engaged["pattern_id"].tolist()

    if not pattern_ids:
        raise ValueError(f"No patterns with score >= {min_score}")

    print(f"Fetching features for {len(pattern_ids)} patterns...")
    features_df = fetch_pattern_features(client, pattern_ids)

    print("Building feature matrix...")
    matrix, feature_names = build_feature_matrix(features_df)
    print(f"  Matrix shape: {matrix.shape[0]} patterns × {matrix.shape[1]} features")

    print("Computing cosine similarity...")
    sim = cosine_similarity(matrix)

    return pd.DataFrame(sim, index=pattern_ids, columns=pattern_ids)


# ---------------------------------------------------------------------------
# Step 4 — convenience look-up
# ---------------------------------------------------------------------------

def top_similar_patterns(
    similarity_df: pd.DataFrame,
    pattern_id: int,
    n: int = 10,
) -> pd.Series:
    """
    Return the n most similar patterns to pattern_id (excluding itself).

    Returns a Series: index = pattern_id, values = similarity score.
    """
    if pattern_id not in similarity_df.index:
        raise ValueError(f"pattern_id {pattern_id} not found in similarity matrix")
    return (
        similarity_df[pattern_id]
        .drop(index=pattern_id)
        .sort_values(ascending=False)
        .head(n)
    )


def user_preference_weighted_similarity(
    similarity_df: pd.DataFrame,
    preferences: pd.DataFrame,
    candidate_ids: list[int] | None = None,
) -> pd.Series:
    """
    Score candidate patterns by summing their similarity to each liked pattern,
    weighted by the user's preference score for that liked pattern.

    This produces a ranked list of patterns the user has NOT yet engaged with.

    Args:
        similarity_df:  output of compute_similarity()
        preferences:    output of UserDataFetcher.compile()
        candidate_ids:  patterns to score; defaults to all columns in similarity_df

    Returns:
        Series of weighted similarity scores, sorted descending.
    """
    liked = preferences[preferences["score"] > 0].set_index("pattern_id")["score"]
    # Only score patterns that are in the similarity matrix
    liked = liked[liked.index.isin(similarity_df.index)]

    candidates = pd.Index(candidate_ids) if candidate_ids else similarity_df.columns
    # Exclude patterns the user already knows about
    candidates = candidates.difference(liked.index)

    scores = pd.Series(0.0, index=candidates)
    for pid, weight in liked.items():
        if pid in similarity_df.index:
            col = similarity_df.loc[pid, candidates]
            scores += weight * col

    return scores.sort_values(ascending=False)


# ---------------------------------------------------------------------------
# Script entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from pattern_recommender.user_data import UserDataFetcher

    client = RavelryOAuth()
    client.authorize()

    fetcher = UserDataFetcher(client)
    preferences = fetcher.compile()

    sim_df = compute_similarity(preferences, client)

    # Show the top-10 most similar patterns to the user's highest-rated pattern
    top_pattern = preferences.iloc[0]["pattern_id"]
    similar = top_similar_patterns(sim_df, top_pattern, n=10)
    print(f"\nTop 10 patterns similar to pattern {top_pattern}:")
    print(similar.to_string())

    # Show candidate recommendations weighted by all user preferences
    recommendations = user_preference_weighted_similarity(sim_df, preferences)
    print(f"\nTop 10 recommended patterns (unseen, preference-weighted):")
    print(recommendations.head(10).to_string())
