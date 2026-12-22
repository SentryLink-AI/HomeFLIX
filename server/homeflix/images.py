"""Image cache: fetch TMDB artwork once, resize, store as WebP.

The TV app only ever downloads these small files, never TMDB originals.
"""
from __future__ import annotations

import io
import logging
from pathlib import Path

from PIL import Image

from .tmdb import TmdbClient

log = logging.getLogger(__name__)

# kind -> (TMDB source size, output width, WebP quality)
SPECS: dict[str, tuple[str, int, int]] = {
    "poster": ("w500", 300, 80),
    "backdrop": ("w1280", 1280, 78),
    "still": ("w300", 400, 78),
    "person": ("w185", 160, 78),
}


def cache_name(kind: str, tmdb_path: str) -> str:
    """'/abc123.jpg' -> 'poster-abc123.webp' (shared by all items using it)."""
    return f"{kind}-{Path(tmdb_path).stem}.webp"


def resize_to_webp(data: bytes, width: int, quality: int) -> bytes:
    with Image.open(io.BytesIO(data)) as im:
        im = im.convert("RGB")
        if im.width > width:
            height = round(im.height * width / im.width)
            im = im.resize((width, height), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        im.save(out, "WEBP", quality=quality, method=4)
        return out.getvalue()


def ensure_image(client: TmdbClient, image_dir: Path, kind: str, tmdb_path: str | None) -> str | None:
    """Download + resize if not cached; return the cached file name or None."""
    if not tmdb_path:
        return None
    name = cache_name(kind, tmdb_path)
    target = image_dir / name
    if target.exists():
        return name
    size, width, quality = SPECS[kind]
    try:
        data = client.download_image(tmdb_path, size)
        webp = resize_to_webp(data, width, quality)
    except Exception as e:  # network or decode errors: just skip the image
        log.warning("image %s %s failed: %s", kind, tmdb_path, type(e).__name__)
        return None
    image_dir.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(webp)
    tmp.replace(target)
    return name
