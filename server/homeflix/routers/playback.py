"""Playback decision and direct-play streaming."""
from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..playback import ClientProfile, Decision, Mode, SubtitleChoice, choose_version, decide
from ..probe import MediaInfo
from ..ranges import MIME_TYPES, RangeNotSatisfiable, iter_file, parse_range
from .deps import get_conn

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["playback"])


class PlaybackRequest(BaseModel):
    profile: ClientProfile
    audio_order: int | None = Field(None, description="n-th audio stream; default track if omitted")
    audio_language: str | None = Field(None, description="preferred audio language when audio_order is omitted")
    subtitle_id: int | None = Field(None, description="subtitle id from item details; none if omitted")
    start_position_s: float | None = Field(None, description="omit to resume from saved progress")


def _subtitle_choice(conn: sqlite3.Connection, file_id: int, sub_id: int | None) -> SubtitleChoice | None:
    if sub_id is None:
        return None
    s = conn.execute("SELECT * FROM subtitles WHERE id = ?", (sub_id,)).fetchone()
    if s is None or s["file_id"] != file_id:
        raise HTTPException(404, "subtitle not found for this file")
    order = None
    if s["source"] == "embedded":
        media = _media(conn, file_id)
        order = next((x.order for x in media.subtitles if x.index == s["stream_index"]), None)
    return SubtitleChoice(id=s["id"], source=s["source"], codec=s["codec"], is_image=bool(s["is_image"]), stream_order=order)


def _file_row(conn: sqlite3.Connection, file_id: int) -> sqlite3.Row:
    f = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
    if f is None or not f["present"]:
        raise HTTPException(404, "file not found")
    if not f["probe_ok"]:
        raise HTTPException(422, f"file could not be read: {f['probe_error']}")
    return f


def _media(conn: sqlite3.Connection, file_id: int) -> MediaInfo:
    return MediaInfo.model_validate_json(_file_row(conn, file_id)["probe_json"])


def _response(conn: sqlite3.Connection, file_id: int, d: Decision, req: PlaybackRequest) -> dict:
    f = _file_row(conn, file_id)
    start = req.start_position_s
    if start is None and f["item_id"] is not None:
        p = conn.execute("SELECT position_s, watched FROM progress WHERE item_id = ?", (f["item_id"],)).fetchone()
        start = 0.0 if p is None or p["watched"] else p["position_s"]
    available = d.mode is Mode.direct  # remux/transcode arrive with the Transcoder (Phase 4)
    url = f"/api/stream/{file_id}" if available else None
    sub = d.subtitle.model_dump()
    sub["url"] = f"/api/subtitles/{d.subtitle.id}" if d.subtitle.delivery == "sidecar" else None
    log.info("play file=%s mode=%s reason=%s", file_id, d.mode.value, d.reason)
    return {
        "mode": d.mode.value,
        "available": available,
        "url": url,
        "file_id": file_id,
        "item_id": f["item_id"],
        "reason": d.reason if available else d.reason + " (remux/transcode is not available on this server yet)",
        "notes": d.notes,
        "video_action": d.video_action,
        "audio": d.audio.model_dump(),
        "subtitle": sub,
        "start_position_s": start or 0.0,
        "duration_s": f["duration_s"],
        "container": f["container"],
    }


@router.post("/playback/{file_id}")
def playback_file(file_id: int, req: PlaybackRequest, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """Decide how to play one specific file (version)."""
    media = _media(conn, file_id)
    d = decide(media, req.profile, req.audio_order, _subtitle_choice(conn, file_id, req.subtitle_id), req.audio_language)
    return _response(conn, file_id, d, req)


@router.post("/playback/item/{item_id}")
def playback_item(item_id: int, req: PlaybackRequest, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    """Pick the best version of a movie/episode for this client, then decide."""
    files = conn.execute(
        "SELECT id, probe_json FROM files WHERE item_id = ? AND present = 1 AND probe_ok = 1", (item_id,)
    ).fetchall()
    if not files:
        raise HTTPException(404, "no playable file for this item")
    if req.subtitle_id is not None:
        sub_file = conn.execute("SELECT file_id FROM subtitles WHERE id = ?", (req.subtitle_id,)).fetchone()
        if sub_file is None:
            raise HTTPException(404, "subtitle not found")
        files = [f for f in files if f["id"] == sub_file["file_id"]] or files
    candidates = [(f["id"], MediaInfo.model_validate_json(f["probe_json"])) for f in files]
    file_id, _ = choose_version(candidates, req.profile, audio_order=req.audio_order, audio_language=req.audio_language)
    media = dict(candidates)[file_id]
    d = decide(media, req.profile, req.audio_order, _subtitle_choice(conn, file_id, req.subtitle_id), req.audio_language)
    return _response(conn, file_id, d, req)


@router.api_route("/stream/{file_id}", methods=["GET", "HEAD"])
def stream(file_id: int, request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    """Direct play: the original file with HTTP Range support (read-only)."""
    f = conn.execute("SELECT path, present FROM files WHERE id = ?", (file_id,)).fetchone()
    if f is None or not f["present"]:
        raise HTTPException(404, "file not found")
    path = Path(f["path"])
    try:
        size = path.stat().st_size
    except OSError:
        raise HTTPException(503, "media file is not reachable (drive disconnected?)")
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Type": MIME_TYPES.get(path.suffix.lower(), "application/octet-stream"),
        "Cache-Control": "no-store",
    }
    try:
        rng = parse_range(request.headers.get("range"), size)
    except RangeNotSatisfiable:
        return Response(status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"})
    if rng is None:
        start, end, status = 0, size - 1, 200
    else:
        (start, end), status = rng, 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(end - start + 1 if size else 0)
    if request.method == "HEAD":
        return Response(status_code=status, headers=headers)
    return StreamingResponse(iter_file(path, start, end), status_code=status, headers=headers)
