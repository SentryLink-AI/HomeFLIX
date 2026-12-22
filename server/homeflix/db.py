"""SQLite storage: library index, ffprobe cache, watch progress.

One connection per call site (``connect()``); WAL mode lets the API read while
the scanner writes.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

-- Every browsable thing: a movie, a show, or an episode (parent_id = show).
CREATE TABLE IF NOT EXISTS items (
    id            INTEGER PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('movie','show','episode')),
    parent_id     INTEGER REFERENCES items(id) ON DELETE CASCADE,
    match_key     TEXT NOT NULL,           -- normalized title/year or show+SxxEyy
    title         TEXT NOT NULL,
    sort_title    TEXT NOT NULL,
    year          INTEGER,
    season        INTEGER,
    episode       INTEGER,
    tmdb_id       INTEGER,
    tmdb_locked   INTEGER NOT NULL DEFAULT 0,  -- 1 = manual override, never auto-rematch
    matched       INTEGER NOT NULL DEFAULT 0,  -- 1 = TMDB metadata found
    overview      TEXT,
    tagline       TEXT,
    runtime_min   INTEGER,
    rating        REAL,
    release_date  TEXT,
    genres        TEXT NOT NULL DEFAULT '[]',  -- JSON list of names
    cast_json     TEXT NOT NULL DEFAULT '[]',  -- JSON list of {name, character, photo}
    poster        TEXT,                        -- cached image file name
    backdrop      TEXT,
    still         TEXT,
    metadata_at   TEXT,                        -- when TMDB was last fetched
    added_at      TEXT NOT NULL,
    UNIQUE (kind, match_key)
);
CREATE INDEX IF NOT EXISTS ix_items_parent ON items(parent_id);

-- Parsed keys that were merged into another item (same TMDB id).
CREATE TABLE IF NOT EXISTS items_alias (
    kind       TEXT NOT NULL,
    match_key  TEXT NOT NULL,
    item_id    INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    PRIMARY KEY (kind, match_key)
);
CREATE INDEX IF NOT EXISTS ix_items_tmdb ON items(kind, tmdb_id);

-- A media file on disk (one item can have several versions).
CREATE TABLE IF NOT EXISTS files (
    id           INTEGER PRIMARY KEY,
    item_id      INTEGER REFERENCES items(id) ON DELETE SET NULL,
    path         TEXT NOT NULL UNIQUE,
    size         INTEGER NOT NULL,
    mtime        REAL NOT NULL,
    present      INTEGER NOT NULL DEFAULT 1,
    probe_ok     INTEGER NOT NULL DEFAULT 0,
    probe_error  TEXT,
    probe_json   TEXT,                -- normalized MediaInfo (see probe.py)
    container    TEXT,
    vcodec       TEXT,
    width        INTEGER,
    height       INTEGER,
    duration_s   REAL,
    bitrate      INTEGER,
    added_at     TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_files_item ON files(item_id);

-- Subtitle tracks: sidecar files and embedded streams.
CREATE TABLE IF NOT EXISTS subtitles (
    id            INTEGER PRIMARY KEY,
    file_id       INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    source        TEXT NOT NULL CHECK (source IN ('sidecar','embedded')),
    path          TEXT,              -- sidecar file
    stream_index  INTEGER,           -- embedded: absolute ffprobe stream index
    codec         TEXT NOT NULL,     -- subrip, ass, webvtt, hdmv_pgs_subtitle, ...
    language      TEXT,
    title         TEXT,
    forced        INTEGER NOT NULL DEFAULT 0,
    is_default    INTEGER NOT NULL DEFAULT 0,
    is_image      INTEGER NOT NULL DEFAULT 0,
    UNIQUE (file_id, source, path, stream_index)
);

CREATE TABLE IF NOT EXISTS progress (
    item_id     INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    file_id     INTEGER,
    position_s  REAL NOT NULL,
    duration_s  REAL NOT NULL,
    watched     INTEGER NOT NULL DEFAULT 0,
    updated_at  TEXT NOT NULL
);
"""

_init_lock = threading.Lock()


def _configure(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def init_db(path: Path) -> None:
    """Create the database and schema if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _init_lock, sqlite3.connect(path) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
        )


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """Open a connection; commits on success, rolls back on error."""
    # check_same_thread=False: FastAPI may create the per-request connection in a
    # worker thread and use it on the event loop; it is never shared between requests.
    conn = _configure(sqlite3.connect(path, timeout=10, check_same_thread=False))
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def jloads(value: str | None, default: Any = None) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except ValueError:
        return default


def jdumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
