"""Minimal TMDB v3 client (search, details, seasons, images).

Credentials: the v4 read-access token is sent as a Bearer header; the v3 key,
if that is all we have, as a query parameter. httpx's request logging is
silenced in ``main`` so neither ends up in logs.
"""
from __future__ import annotations

import difflib
import logging
import time
from typing import Any

import httpx

from .config import TmdbCredentials
from .naming import normalize

log = logging.getLogger(__name__)

API = "https://api.themoviedb.org/3"
IMAGES = "https://image.tmdb.org/t/p"
ATTRIBUTION = "This product uses the TMDB API but is not endorsed or certified by TMDB."


class TmdbError(RuntimeError):
    pass


class TmdbClient:
    """Synchronous client; used from the scanner thread."""

    def __init__(self, creds: TmdbCredentials, language: str = "en-US", timeout: float = 15.0):
        if not creds.usable:
            raise TmdbError("no TMDB credentials configured")
        headers = {"Accept": "application/json", "User-Agent": "HomeFlix/0.1 (personal media server)"}
        self._params: dict[str, str] = {"language": language}
        if creds.read_token:
            headers["Authorization"] = f"Bearer {creds.read_token}"
        else:
            self._params["api_key"] = creds.api_key or ""
        self._http = httpx.Client(headers=headers, timeout=timeout, follow_redirects=True)

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "TmdbClient":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------------ raw

    def _get(self, path: str, **params: Any) -> dict:
        query = {**self._params, **{k: v for k, v in params.items() if v is not None}}
        for attempt in range(4):
            try:
                r = self._http.get(API + path, params=query)
            except httpx.HTTPError as e:
                if attempt == 3:
                    raise TmdbError(f"TMDB request failed: {type(e).__name__}") from None
                time.sleep(1 + attempt)
                continue
            if r.status_code == 429:
                time.sleep(float(r.headers.get("Retry-After", "2")))
                continue
            if r.status_code == 401:
                raise TmdbError("TMDB rejected the credentials (401)")
            if r.status_code == 404:
                raise TmdbError(f"TMDB: not found ({path})")
            if r.status_code >= 400:
                raise TmdbError(f"TMDB HTTP {r.status_code} for {path}")
            return r.json()
        raise TmdbError("TMDB rate limit: giving up")

    def check(self) -> bool:
        """True when the credentials work (cheap call)."""
        self._get("/configuration")
        return True

    def download_image(self, path: str, size: str) -> bytes:
        r = self._http.get(f"{IMAGES}/{size}{path}")
        r.raise_for_status()
        return r.content

    # -------------------------------------------------------------- search

    @staticmethod
    def _score(query: str, year: int | None, cand_titles: list[str], cand_year: int | None, popularity: float) -> float:
        q = normalize(query)
        sim = max((difflib.SequenceMatcher(None, q, normalize(t)).ratio() for t in cand_titles if t), default=0.0)
        score = sim
        if year and cand_year:
            score += 0.3 if year == cand_year else (0.1 if abs(year - cand_year) == 1 else -0.3)
        return score + min(popularity, 100) / 2000  # tiny popularity tie-break

    def search_movie(self, title: str, year: int | None) -> dict | None:
        """Best movie match or None. Tries with year, then without."""
        results: list[dict] = []
        if year:
            results = self._get("/search/movie", query=title, year=year).get("results", [])
        if not results:
            results = self._get("/search/movie", query=title).get("results", [])
        return self._best(results, title, year, ("title", "original_title"), "release_date")

    def search_tv(self, title: str, year: int | None = None) -> dict | None:
        results: list[dict] = []
        if year:
            results = self._get("/search/tv", query=title, first_air_date_year=year).get("results", [])
        if not results:
            results = self._get("/search/tv", query=title).get("results", [])
        return self._best(results, title, year, ("name", "original_name"), "first_air_date")

    def _best(self, results: list[dict], title: str, year: int | None, title_keys: tuple[str, str], date_key: str) -> dict | None:
        best, best_score = None, 0.0
        for r in results[:10]:
            cy = _year(r.get(date_key))
            s = self._score(title, year, [r.get(k) or "" for k in title_keys], cy, float(r.get("popularity") or 0))
            if s > best_score:
                best, best_score = r, s
        # Require a reasonable title match; otherwise leave it for manual review.
        return best if best is not None and best_score >= 0.75 else None

    # ------------------------------------------------------------- details

    def movie(self, tmdb_id: int) -> dict:
        return self._get(f"/movie/{tmdb_id}", append_to_response="credits")

    def tv(self, tmdb_id: int) -> dict:
        return self._get(f"/tv/{tmdb_id}", append_to_response="credits")

    def season(self, tmdb_id: int, season: int) -> dict:
        return self._get(f"/tv/{tmdb_id}/season/{season}")


def _year(date: str | None) -> int | None:
    try:
        return int((date or "")[:4]) or None
    except ValueError:
        return None


def top_cast(credits: dict | None, n: int = 10) -> list[dict]:
    cast = sorted((credits or {}).get("cast") or [], key=lambda c: c.get("order", 999))[:n]
    return [{"name": c.get("name"), "character": c.get("character"), "profile_path": c.get("profile_path")} for c in cast]
