"""Shared FastAPI dependencies."""
from __future__ import annotations

import sqlite3
from typing import Iterator

from fastapi import Request

from .. import db
from ..config import Config
from ..scanner import Scanner


def get_cfg(request: Request) -> Config:
    return request.app.state.cfg


def get_scanner(request: Request) -> Scanner:
    return request.app.state.scanner


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    with db.connect(request.app.state.cfg.db_path) as conn:
        yield conn
