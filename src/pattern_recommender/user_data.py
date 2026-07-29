"""Fetch and compile a user's pattern interactions from Ravelry.

Sources merged (priority order, highest wins per pattern):
  - Projects with rating  → explicit 1–5 stars, normalised to 0.2–1.0
  - Projects without rating → strong implicit positive (0.7 — they made it)
  - Library               → moderate implicit positive (0.5 — saved for later)
  - Favorites             → weak implicit positive (0.3 — liked but not made/saved)
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

import pandas as pd

from pattern_recommender.auth import RavelryOAuth

_SCORE_PROJECT_UNRATED = 0.7
_SCORE_IN_LIBRARY = 0.5
_SCORE_FAVORITED = 0.3
_RATING_TO_SCORE = {1: 0.2, 2: 0.4, 3: 0.6, 4: 0.8, 5: 1.0}

_PAGE_SIZE = 100
_REQUEST_DELAY = 0.2


@dataclass
class _Interaction:
    pattern_id: int
    in_project: bool = False
    in_library: bool = False
    favorited: bool = False
    rating: Optional[int] = None

    @property
    def score(self) -> float:
        if self.rating is not None:
            return _RATING_TO_SCORE[self.rating]
        if self.in_project:
            return _SCORE_PROJECT_UNRATED
        if self.in_library:
            return _SCORE_IN_LIBRARY
        if self.favorited:
            return _SCORE_FAVORITED
        return 0.0


class UserDataFetcher:
    """Retrieve and merge a Ravelry user's pattern interaction data."""

    def __init__(self, client: RavelryOAuth):
        self.client = client
        self._username: Optional[str] = None

    @property
    def username(self) -> str:
        if self._username is None:
            data = self.client.get("/current_user.json")
            self._username = data["user"]["username"]
        return self._username

    def _paginate(self, endpoint: str, result_key: str, params: dict) -> list[dict]:
        results: list[dict] = []
        page = 1
        while True:
            data = self.client.get(
                endpoint, params={**params, "page": page, "page_size": _PAGE_SIZE}
            )
            results.extend(data.get(result_key, []))
            last_page = data.get("paginator", {}).get("last_page", 1)
            if page >= last_page:
                break
            page += 1
            time.sleep(_REQUEST_DELAY)
        return results

    def _fetch_projects(self) -> dict[int, _Interaction]:
        """GET /people/:username/projects/list.json — all projects, rated or not."""
        items = self._paginate(
            f"/people/{self.username}/projects/list.json",
            "projects",
            {},
        )
        out: dict[int, _Interaction] = {}
        for item in items:
            pattern_id = item.get("pattern_id")
            if not pattern_id:
                continue
            rating = item.get("rating")
            out[pattern_id] = _Interaction(
                pattern_id=pattern_id,
                in_project=True,
                rating=int(rating) if rating is not None else None,
            )
        return out

    def _fetch_favorites(self) -> dict[int, _Interaction]:
        """GET /people/:username/favorites/list.json (type=pattern)"""
        items = self._paginate(
            f"/people/{self.username}/favorites/list.json",
            "favorites",
            {"type": "pattern"},
        )
        out: dict[int, _Interaction] = {}
        for item in items:
            pattern_id = item.get("favorited", {}).get("id")
            if pattern_id:
                out[pattern_id] = _Interaction(pattern_id=pattern_id, favorited=True)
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

    def compile(self) -> pd.DataFrame:
        """
        Fetch projects and library, merge by pattern, return a preference DataFrame.

        Columns:
          pattern_id   int
          in_project   bool
          in_library   bool
          rating       float   Explicit star rating (1–5), or NaN
          score        float   Normalised preference signal [0, 1]
        """
        print("Fetching projects...")
        projects = self._fetch_projects()
        print(f"  {len(projects)} projects")

        print("Fetching library...")
        library = self._fetch_library()
        print(f"  {len(library)} library patterns")

        print("Fetching favorites...")
        favorites = self._fetch_favorites()
        print(f"  {len(favorites)} favorited patterns")

        all_ids = projects.keys() | library.keys() | favorites.keys()
        merged: list[dict] = []
        for pid in all_ids:
            # Priority: project > library > favorite
            if pid in projects:
                interaction = projects[pid]
                interaction.in_library = pid in library
                interaction.favorited = pid in favorites
            elif pid in library:
                interaction = library[pid]
                interaction.favorited = pid in favorites
            else:
                interaction = favorites[pid]
            merged.append({
                "pattern_id": interaction.pattern_id,
                "in_project": interaction.in_project,
                "in_library": interaction.in_library,
                "favorited": interaction.favorited,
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
