"""Subtitles (as WebVTT) and cached images."""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool

from ..config import Config
from ..subtitles import SubtitleError, embedded_vtt, sidecar_vtt
from .deps import get_cfg, get_conn

router = APIRouter(prefix="/api", tags=["media"])

_IMAGE_NAME = re.compile(r"^[a-z]+-[\w-]{1,80}\.webp$")


@router.get("/subtitles/{sub_id}")
async def subtitle(sub_id: int, conn: sqlite3.Connection = Depends(get_conn), cfg: Config = Depends(get_cfg)) -> Response:
    """Any text subtitle as WebVTT. Image subtitles (PGS/VobSub) return 415."""
    s = conn.execute(
        "SELECT s.*, f.path AS media_path, f.mtime FROM subtitles s JOIN files f ON f.id = s.file_id WHERE s.id = ?",
        (sub_id,),
    ).fetchone()
    if s is None:
        raise HTTPException(404, "subtitle not found")
    if s["is_image"]:
        raise HTTPException(415, f"{s['codec']} is an image subtitle; it can only be burned in during a transcode")
    try:
        if s["source"] == "sidecar":
            vtt = await run_in_threadpool(sidecar_vtt, Path(s["path"]), s["codec"], cfg.ffmpeg)
        else:
            vtt = await run_in_threadpool(
                embedded_vtt, Path(s["media_path"]), s["stream_index"], s["mtime"], cfg.ffmpeg, cfg.subtitle_cache_dir
            )
    except (SubtitleError, OSError) as e:
        raise HTTPException(500, f"subtitle conversion failed: {e}")
    return Response(vtt, media_type="text/vtt; charset=utf-8", headers={"Cache-Control": "max-age=3600"})


@router.get("/images/{name}")
def image(name: str, cfg: Config = Depends(get_cfg)) -> FileResponse:
    if not _IMAGE_NAME.match(name):
        raise HTTPException(404, "not found")
    path = cfg.image_dir / name
    if not path.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "public, max-age=2592000, immutable"})
