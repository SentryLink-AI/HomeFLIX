"""Scanning, unmatched review, manual TMDB override, server info."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .. import __version__, db, library
from ..scanner import _is_under
from ..config import Config, MediaRoot, RootType, TmdbCredentials, save_media_roots, save_tmdb_credentials, tmdb_credentials_status
from ..scanner import Scanner
from ..tmdb import ATTRIBUTION, TmdbClient, TmdbError
from .deps import get_cfg, get_conn, get_scanner

router = APIRouter(prefix="/api", tags=["admin"])


@router.get("/health")
def health(cfg: Config = Depends(get_cfg), conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    counts = {r["kind"]: r["n"] for r in conn.execute("SELECT kind, COUNT(*) AS n FROM items GROUP BY kind")}
    return {"name": cfg.server_name, "version": __version__, "status": "ok", "items": counts}


@router.get("/about")
def about(cfg: Config = Depends(get_cfg)) -> dict:
    return {
        "name": cfg.server_name,
        "version": __version__,
        "tmdb_attribution": ATTRIBUTION,
        "tmdb_url": "https://www.themoviedb.org",
    }


@router.post("/scan", status_code=202)
def start_scan(refresh_metadata: bool = False, scanner: Scanner = Depends(get_scanner)) -> dict:
    started = scanner.start(refresh_metadata=refresh_metadata)
    return {"started": started, "status": scanner.status.as_dict()}


@router.get("/scan/status")
def scan_status(scanner: Scanner = Depends(get_scanner), conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    return {**scanner.status.as_dict(), "unreadable_files": library.unreadable_files(conn)}


@router.get("/unmatched")
def unmatched(conn: sqlite3.Connection = Depends(get_conn)) -> list[dict]:
    """Titles TMDB could not match; fix them with POST /api/items/{id}/tmdb."""
    return library.unmatched(conn)


class TmdbOverride(BaseModel):
    tmdb_id: int = Field(..., gt=0)


@router.post("/items/{item_id}/tmdb")
async def override_tmdb(item_id: int, body: TmdbOverride, scanner: Scanner = Depends(get_scanner)) -> dict:
    """Pin a movie/show to a TMDB id (e.g. from themoviedb.org/movie/<id>) and refetch metadata."""
    try:
        return await run_in_threadpool(scanner.set_tmdb_override, item_id, body.tmdb_id)
    except KeyError:
        raise HTTPException(404, "movie or show not found")
    except TmdbError as e:
        raise HTTPException(502, str(e))


class TmdbCredentialsUpdate(BaseModel):
    """Omit a field (or send null) to keep it; send "" to clear it."""
    api_key: str | None = Field(None, max_length=200)
    access_token: str | None = Field(None, max_length=2000)


@router.get("/settings/tmdb")
def tmdb_settings(cfg: Config = Depends(get_cfg)) -> dict:
    """Whether a TMDB key/token is configured. The values are never returned."""
    return tmdb_credentials_status(cfg.tmdb)


def _verify(creds: TmdbCredentials, cfg: Config) -> None:
    with TmdbClient(creds, cfg.tmdb.language, timeout=10.0) as client:
        client.check()


@router.put("/settings/tmdb")
async def update_tmdb_settings(body: TmdbCredentialsUpdate, cfg: Config = Depends(get_cfg)) -> dict:
    """Replace the TMDB credentials after checking each new value against TMDB.

    Write-only: the response reports only which credentials are set. Used from
    the TV app's Settings; takes effect at the next scan (no restart needed).
    """
    status = tmdb_credentials_status(cfg.tmdb)
    if not status["editable"]:
        raise HTTPException(409, "TMDB credentials come from environment variables on the server; change them there.")
    try:
        for creds in (TmdbCredentials(read_token=body.access_token or None),
                      TmdbCredentials(api_key=body.api_key or None)):
            if creds.usable:
                await run_in_threadpool(_verify, creds, cfg)
    except TmdbError as e:
        msg = "TMDB rejected that key or token." if "401" in str(e) else f"Could not check with TMDB: {e}"
        raise HTTPException(422, msg) from None
    await run_in_threadpool(save_tmdb_credentials, cfg.tmdb, read_token=body.access_token, api_key=body.api_key)
    return tmdb_credentials_status(cfg.tmdb)


class MediaRootIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=1000)
    type: RootType = RootType.auto


class MediaRootsUpdate(BaseModel):
    roots: list[MediaRootIn] = Field(..., max_length=20)


def _root_info(r: MediaRoot) -> dict:
    return {"path": str(r.path), "type": r.type.value, "reachable": Path(r.path).is_dir()}


@router.get("/settings/media")
def media_settings(cfg: Config = Depends(get_cfg)) -> dict:
    """The folders the server scans (read-only), and whether each is reachable now."""
    return {"roots": [_root_info(r) for r in cfg.media_roots]}


@router.put("/settings/media")
def update_media_settings(body: MediaRootsUpdate, cfg: Config = Depends(get_cfg),
                          scanner: Scanner = Depends(get_scanner)) -> dict:
    """Replace the media folders and start a rescan.

    Each folder must be an absolute path to a readable directory on the server
    (a local drive, a mounted share, or on Windows a UNC path like \\\\host\\share).
    The server only ever reads these folders. Saved in data/media_roots.json.
    """
    roots: list[MediaRoot] = []
    for r in body.roots:
        raw = r.path.strip().strip('"')
        p = Path(raw)
        if not (p.is_absolute() or raw.startswith(("\\\\", "//"))):
            raise HTTPException(422, f"Use a full path, e.g. D:/Movies or /mnt/media/Movies: {raw}")
        if not p.is_dir():
            raise HTTPException(422, f"Folder not found on the server: {raw}")
        try:
            os.listdir(p)
        except OSError as e:
            raise HTTPException(422, f"The server cannot read {raw}: {e.strerror or e}") from None
        if any(Path(x.path) == p for x in roots):
            continue
        roots.append(MediaRoot(path=p, type=r.type))
    save_media_roots(cfg, roots)
    # Titles from folders removed here disappear; their rows (and watch progress)
    # stay, so adding the folder back restores them on the next scan.
    with db.connect(cfg.db_path) as conn:
        for row in conn.execute("SELECT id, path FROM files WHERE present = 1").fetchall():
            if not any(_is_under(Path(row["path"]), r.path) for r in roots):
                conn.execute("UPDATE files SET present = 0 WHERE id = ?", (row["id"],))
        conn.commit()
    started = scanner.start(refresh_metadata=False)
    return {"roots": [_root_info(r) for r in roots], "scan_started": started}
