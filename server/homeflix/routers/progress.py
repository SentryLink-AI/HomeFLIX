"""Watch progress endpoints."""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import progress
from .deps import get_conn

router = APIRouter(prefix="/api", tags=["progress"])


class ProgressReport(BaseModel):
    item_id: int
    position_s: float = Field(..., ge=0)
    duration_s: float = Field(..., ge=0)
    file_id: int | None = None
    watched: bool | None = Field(None, description="explicit mark watched/unwatched; omit for the 90% rule")


@router.post("/progress")
def post_progress(body: ProgressReport, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    try:
        return progress.record(conn, body.item_id, body.position_s, body.duration_s, body.file_id, body.watched)
    except progress.ProgressError as e:
        raise HTTPException(404 if "unknown" in str(e) else 422, str(e))


@router.get("/progress/{item_id}")
def get_progress(item_id: int, conn: sqlite3.Connection = Depends(get_conn)) -> dict:
    if conn.execute("SELECT 1 FROM items WHERE id = ?", (item_id,)).fetchone() is None:
        raise HTTPException(404, "item not found")
    return progress.get(conn, item_id)
