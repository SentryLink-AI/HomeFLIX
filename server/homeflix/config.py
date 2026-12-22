"""Configuration loading (``config.yaml``) and TMDB credential lookup."""
from __future__ import annotations

import json
import os
import shutil
from enum import Enum
from pathlib import Path

import yaml
from pydantic import BaseModel, Field


class RootType(str, Enum):
    """What a media root contains. ``auto`` decides per file from its name."""

    auto = "auto"
    movies = "movies"
    shows = "shows"


class MediaRoot(BaseModel):
    path: Path
    type: RootType = RootType.auto


class TmdbConfig(BaseModel):
    # File holding the token/key; never logged. Env vars take precedence.
    credentials_file: Path | None = None
    language: str = "en-US"
    enabled: bool = True


class ScanConfig(BaseModel):
    on_startup: bool = True
    interval_minutes: int = 360  # 0 disables the periodic scan
    probe_workers: int = 2
    # A file changed less than this many seconds ago is treated as still being copied: it isn't
    # opened (reading a half-written file over a network share can stall slow filesystems such as
    # NTFS on Linux), and a follow-up scan picks it up once it has settled.
    settle_seconds: int = 120


class Config(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8765
    media_roots: list[MediaRoot] = Field(default_factory=list)
    data_dir: Path = Path("data")  # SQLite DB, image cache, subtitle cache
    temp_dir: Path | None = None  # transcode segments; defaults to data_dir/transcode-tmp
    max_transcodes: int = 1
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"
    mdns: bool = True
    server_name: str = "HomeFlix"
    tmdb: TmdbConfig = Field(default_factory=TmdbConfig)
    scan: ScanConfig = Field(default_factory=ScanConfig)

    @property
    def media_roots_file(self) -> Path:
        """Media folders set from the app; when present it overrides ``media_roots``."""
        return self.data_dir / "media_roots.json"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "homeflix.sqlite3"

    @property
    def image_dir(self) -> Path:
        return self.data_dir / "images"

    @property
    def subtitle_cache_dir(self) -> Path:
        return self.data_dir / "subtitles"

    @property
    def transcode_dir(self) -> Path:
        return self.temp_dir or (self.data_dir / "transcode-tmp")

    def resolve_tools(self) -> None:
        """Replace bare tool names by absolute paths when found on PATH."""
        self.ffmpeg = shutil.which(self.ffmpeg) or self.ffmpeg
        self.ffprobe = shutil.which(self.ffprobe) or self.ffprobe


def load_config(path: Path | str | None = None) -> Config:
    """Load ``config.yaml``; relative paths in it are resolved against its folder."""
    path = Path(path or os.environ.get("HOMEFLIX_CONFIG", "config.yaml"))
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    cfg = Config.model_validate(raw or {})
    base = path.resolve().parent
    if not cfg.data_dir.is_absolute():
        cfg.data_dir = base / cfg.data_dir
    if cfg.temp_dir is not None and not cfg.temp_dir.is_absolute():
        cfg.temp_dir = base / cfg.temp_dir
    if cfg.tmdb.credentials_file and not cfg.tmdb.credentials_file.is_absolute():
        cfg.tmdb.credentials_file = base / cfg.tmdb.credentials_file
    if cfg.media_roots_file.exists():
        raw_roots = json.loads(cfg.media_roots_file.read_text(encoding="utf-8"))
        cfg.media_roots = [MediaRoot.model_validate(r) for r in raw_roots]
    cfg.resolve_tools()
    return cfg


def save_media_roots(cfg: Config, roots: list[MediaRoot]) -> None:
    """Persist media folders to ``data/media_roots.json`` (config.yaml is left untouched)."""
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    data = [{"path": str(r.path), "type": r.type.value} for r in roots]
    tmp = cfg.media_roots_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, cfg.media_roots_file)
    cfg.media_roots = roots


class TmdbCredentials(BaseModel):
    read_token: str | None = None  # v4 "API Read Access Token" (Bearer)
    api_key: str | None = None  # v3 key (query parameter)

    @property
    def usable(self) -> bool:
        return bool(self.read_token or self.api_key)

    def __repr__(self) -> str:  # never leak secrets into logs
        return f"TmdbCredentials(read_token={'set' if self.read_token else None}, api_key={'set' if self.api_key else None})"

    __str__ = __repr__


def load_tmdb_credentials(cfg: TmdbConfig) -> TmdbCredentials:
    """Read TMDB credentials from env vars, else from the credentials file.

    Env: ``HOMEFLIX_TMDB_TOKEN`` (read access token), ``HOMEFLIX_TMDB_KEY`` (v3 key).
    File: lines like ``api access token: <token>`` / ``api key: <key>``, or a single bare value.
    """
    creds = TmdbCredentials(
        read_token=os.environ.get("HOMEFLIX_TMDB_TOKEN") or None,
        api_key=os.environ.get("HOMEFLIX_TMDB_KEY") or None,
    )
    if creds.usable or not cfg.credentials_file or not cfg.credentials_file.exists():
        return creds
    for line in cfg.credentials_file.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        label, sep, value = line.partition(":")
        value = (value if sep else label).strip().strip('"').strip("'")
        label = label.lower() if sep else ""
        if not value:
            continue
        if "token" in label or value.startswith("eyJ"):
            creds.read_token = value
        elif "key" in label or not label:
            creds.api_key = value
    return creds


def tmdb_credentials_status(cfg: TmdbConfig) -> dict:
    """Which credentials are configured and where from. Never includes the values."""
    env = bool(os.environ.get("HOMEFLIX_TMDB_TOKEN") or os.environ.get("HOMEFLIX_TMDB_KEY"))
    creds = load_tmdb_credentials(cfg)
    return {
        "access_token_set": bool(creds.read_token),
        "api_key_set": bool(creds.api_key),
        "source": "env" if env else ("file" if creds.usable else "none"),
        "editable": not env and cfg.credentials_file is not None,
    }


def save_tmdb_credentials(cfg: TmdbConfig, *, read_token: str | None, api_key: str | None) -> None:
    """Write the credentials file. ``None`` keeps the stored value, ``""`` clears it.

    Written atomically (temp file + replace) in the same ``label: value`` format the
    loader reads. The values are never logged.
    """
    if cfg.credentials_file is None:
        raise ValueError("no tmdb.credentials_file configured")
    current = load_tmdb_credentials(TmdbConfig(credentials_file=cfg.credentials_file)) \
        if cfg.credentials_file.exists() else TmdbCredentials()
    token = current.read_token if read_token is None else (read_token.strip() or None)
    key = current.api_key if api_key is None else (api_key.strip() or None)
    lines = []
    if key:
        lines.append(f"api key: {key}")
    if token:
        lines.append(f"api access token: {token}")
    tmp = cfg.credentials_file.with_name(cfg.credentials_file.name + ".tmp")
    tmp.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    os.replace(tmp, cfg.credentials_file)
