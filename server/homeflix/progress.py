"""Watch progress: position/duration per item; >= 90% counts as watched."""
from __future__ import annotations

import sqlite3

from .library import WATCHED_FRACTION, progress_json
from .scanner import now_iso


class ProgressError(ValueError):
    pass


def is_watched(position_s: float, duration_s: float) -> bool:
    return duration_s > 0 and position_s / duration_s >= WATCHED_FRACTION


def record(
    conn: sqlite3.Connection,
    item_id: int,
    position_s: float,
    duration_s: float,
    file_id: int | None = None,
    watched: bool | None = None,
) -> dict:
    """Save a progress report.

    ``watched`` overrides the 90% rule (mark watched / unwatched). Otherwise a
    title that was already watched stays watched while it is rewatched.
    """
    it = conn.execute("SELECT kind FROM items WHERE id = ?", (item_id,)).fetchone()
    if it is None:
        raise ProgressError("unknown item")
    if it["kind"] == "show":
        raise ProgressError("progress is tracked per episode, not per show")
    if position_s < 0 or duration_s < 0:
        raise ProgressError("position and duration must be >= 0")
    if duration_s > 0:
        position_s = min(position_s, duration_s)
    prev = conn.execute("SELECT watched FROM progress WHERE item_id = ?", (item_id,)).fetchone()
    if watched is None:
        flag = is_watched(position_s, duration_s) or bool(prev and prev["watched"])
    else:
        flag = watched
        if watched is False and is_watched(position_s, duration_s):
            position_s = 0.0  # "mark unwatched" starts over
    conn.execute(
        """INSERT INTO progress (item_id, file_id, position_s, duration_s, watched, updated_at)
           VALUES (?,?,?,?,?,?)
           ON CONFLICT (item_id) DO UPDATE SET file_id = COALESCE(excluded.file_id, progress.file_id),
             position_s = excluded.position_s, duration_s = excluded.duration_s,
             watched = excluded.watched, updated_at = excluded.updated_at""",
        (item_id, file_id, position_s, duration_s, int(flag), now_iso()),
    )
    return get(conn, item_id)


def get(conn: sqlite3.Connection, item_id: int) -> dict:
    row = conn.execute("SELECT * FROM progress WHERE item_id = ?", (item_id,)).fetchone()
    return {"item_id": item_id, **(progress_json(row) or {"position_s": 0.0, "duration_s": 0.0, "watched": False, "percent": 0.0, "updated_at": None})}
