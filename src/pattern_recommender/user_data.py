"""Fetch and compile a user's pattern interactions from Ravelry.

Sources merged:
  - Favorites  → strong implicit positive (score 0.8 baseline)
  - Project ratings  → explicit 1–5 stars, normalised to 0.2–1.0
  - Library  → weak implicit positive (score 0.5 baseline)

A rating always wins over implicit signals; favoriting on top of a rating
gets a small additive boost (capped at 1.0).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from pattern_recommender.auth import RavelryOAuth

# Implicit preference scores (no explicit rating given)
_SCORE_FAVORITED = 0.8
_SCORE_IN_LIBRARY = 0.5
_RATING_TO_SCORE = {1: 0.2, 2: 0.4, 3: 0.6, 4: 0.8, 5: 1.0}
_FAVORITE_BOOST = 0.1  # added to a rated pattern that is also favorited

_PAGE_SIZE = 100
_REQUEST_DELAY = 0.2  # seconds between paginated requests


@dataclass
class _Interaction:
    pattern_id: int
    favorited: bool = False
    in_library: bool = False
    rating: Optional[int] = None

    @property
    def score(self) -> float:
        if self.rating is not None:
            base = _RATING_TO_SCORE[self.rating]
            return min(1.0, base + _FAVORITE_BOOST) if self.favorited else base
        if self.favorited:
            return _SCORE_FAVORITED
        if self.in_library:
            return _SCORE_IN_LIBRARY
        return 0.0


class UserDataFetcher:
    """Retrieve and merge a Ravelry user's pattern interaction data."""

    def __init__(self, client: RavelryOAuth):
        self.client = client
        self._username: Optional[str] = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @property
    def username(self) -> str:
        if self._username is None:
            data = self.client.get("/current_user.json")
            self._username = data["current_user"]["username"]
        return self._username

    def _paginate(self, endpoint: str, result_key: str, params: dict) -> list[dict]:
        """Collect every page of a paginated Ravelry endpoint."""
        results: list[dict] = []
        page = 1
        while True:
            data = self.client.get(endpoint, params={**params, "page": page, "page_size": _PAGE_SIZE})
            results.extend(data.get(result_key, []))
            last_page = data.get("paginator", {}).get("last_page", 1)
            if page >= last_page:
                break
            page += 1
            time.sleep(_REQUEST_DELAY)
        return results

    # ------------------------------------------------------------------
    # Individual data sources
    # ------------------------------------------------------------------

    def _fetch_favorites(self) -> dict[int, _Interaction]:
        """GET /people/:username/favorites/list.json (type=pattern)"""
        items = self._paginate(
            f"/people/{self.username}/favorites/list.json",
            "favorites",
            {"type": "pattern"},
        )
        out: dict[int, _Interaction] = {}
        for item in items:
            # The favorited object is the pattern; its id is the pattern id.
            pattern_id = item.get("favorited", {}).get("id")
            if pattern_id:
                out[pattern_id] = _Interaction(pattern_id=pattern_id, favorited=True)
        return out

    def _fetch_project_ratings(self) -> dict[int, _Interaction]:
        """GET /people/:username/projects/list.json — only keeps rated projects."""
        items = self._paginate(
            f"/people/{self.username}/projects/list.json",
            "projects",
            {},
        )
        out: dict[int, _Interaction] = {}
        for item in items:
            pattern_id = item.get("pattern_id")
            rating = item.get("rating")
            if pattern_id and rating is not None:
                out[pattern_id] = _Interaction(pattern_id=pattern_id, rating=int(rating))
        return out

    def _fetch_library(self) -> dict[int, _Interaction]:
        """GET /people/:username/library/search.json"""
        items = self._paginate(
            f"/people/{self.username}/library/search.json",
            "volumes",
            {},
        )
        out: dict[int, _Interaction] = {}
        for item in items:
            pattern_id = item.get("pattern", {}).get("id")
            if pattern_id:
                out[pattern_id] = _Interaction(pattern_id=pattern_id, in_library=True)
        return out

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def compile(self) -> pd.DataFrame:
        """
        Fetch all three sources and return a merged preference DataFrame.

        Columns:
          pattern_id  int       Ravelry pattern ID
          favorited   bool
          in_library  bool
          rating      float     Explicit star rating (1–5), or NaN
          score       float     Normalised preference signal [0, 1]
        """
        print("Fetching favorites...")
        favorites = self._fetch_favorites()
        print(f"  {len(favorites)} favorited patterns")

        print("Fetching project ratings...")
        ratings = self._fetch_project_ratings()
        print(f"  {len(ratings)} rated projects")

        print("Fetching library...")
        library = self._fetch_library()
        print(f"  {len(library)} library patterns")

        # Merge: one _Interaction per pattern, combining all signals
        all_ids = favorites.keys() | ratings.keys() | library.keys()
        merged: list[dict] = []
        for pid in all_ids:
            interaction = _Interaction(pattern_id=pid)
            if pid in library:
                interaction.in_library = True
            if pid in favorites:
                interaction.favorited = True
            if pid in ratings:
                interaction.rating = ratings[pid].rating
            merged.append({
                "pattern_id": interaction.pattern_id,
                "favorited": interaction.favorited,
                "in_library": interaction.in_library,
                "rating": interaction.rating,
                "score": interaction.score,
            })

        df = (
            pd.DataFrame(merged)
            .sort_values("score", ascending=False)
            .reset_index(drop=True)
        )
        print(f"\nCompiled {len(df)} unique patterns with preference scores.")
        return df


if __name__ == "__main__":
    client = RavelryOAuth()
    client.authorize()

    fetcher = UserDataFetcher(client)
    df = fetcher.compile()
    print(df.head(20).to_string())
    df.to_csv("user_preferences.csv", index=False)
    print("\nSaved to user_preferences.csv")
