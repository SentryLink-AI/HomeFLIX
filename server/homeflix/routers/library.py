"""Browsing endpoints: home rows, lists, details, seasons, search."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query

from .. import library
from .deps import get_conn

router = APIRouter(prefix="/api", tags=["library"])


@router.get("/home")
def home(conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """Rows: Continue Watching, Recently Added, Movies, TV Shows, genre rows."""
    return library.home(conn)


@router.get("/movies")
def movies(genre: str | None = None, conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    return library.list_items(conn, "movie", genre)


@router.get("/shows")
def shows(genre: str | None = None, conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    return library.list_items(conn, "show", genre)


def _show_or_404(conn: sqlite3.Connection, show_id: int) -> None:
    row = conn.execute("SELECT kind FROM items WHERE id = ?", (show_id,)).fetchone()
    if row is None or row["kind"] != "show":
        raise HTTPException(404, "show not found")


@router.get("/shows/{show_id}/seasons")
def show_seasons(show_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    _show_or_404(conn, show_id)
    return library.seasons(conn, show_id)


@router.get("/shows/{show_id}/seasons/{season}")
def season(show_id: int, season: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    _show_or_404(conn, show_id)
    episodes = library.season_episodes(conn, show_id, season)
    if not episodes:
        raise HTTPException(404, "season not found")
    return {"show_id": show_id, "season": season, "episodes": episodes}


@router.get("/items/{item_id}")
def item(item_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    d = library.item_details(conn, item_id)
    if d is None:
        raise HTTPException(404, "item not found")
    return d


@router.get("/search")
def search(q: str = Query(..., min_length=1, max_length=100), conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return {"query": q, "results": library.search(conn, q)}
