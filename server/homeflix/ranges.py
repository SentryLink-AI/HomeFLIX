"""HTTP Range support for direct play (RFC 9110 single byte ranges)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterator

CHUNK = 256 * 1024

_RANGE = re.compile(r"^\s*bytes\s*=\s*(\d*)\s*-\s*(\d*)\s*$", re.I)


class RangeNotSatisfiable(Exception):
    """Maps to HTTP 416 with ``Content-Range: bytes */<size>``."""


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Return the inclusive (start, end) to serve, or None for the whole file.

    Supports ``bytes=a-b``, ``bytes=a-`` and ``bytes=-n`` (last n bytes). For a
    multi-range request only the first range is served, which RFC 9110 allows.
    Anything malformed or unsatisfiable raises RangeNotSatisfiable.
    """
    if header is None or header.strip() == "":
        return None
    first = header.split(",")[0]
    m = _RANGE.match(first)
    if not m or (m.group(1) == "" and m.group(2) == ""):
        raise RangeNotSatisfiable(header)
    start_s, end_s = m.group(1), m.group(2)
    if size <= 0:
        raise RangeNotSatisfiable(header)
    if start_s == "":  # suffix range: last N bytes
        length = int(end_s)
        if length == 0:
            raise RangeNotSatisfiable(header)
        return max(0, size - length), size - 1
    start = int(start_s)
    end = int(end_s) if end_s else size - 1
    if start >= size or end < start:
        raise RangeNotSatisfiable(header)
    return start, min(end, size - 1)


def iter_file(path: Path, start: int, end: int, chunk: int = CHUNK) -> Iterator[bytes]:
    """Yield bytes ``start..end`` (inclusive) of ``path``. Opens read-only."""
    remaining = end - start + 1
    with open(path, "rb") as f:
        f.seek(start)
        while remaining > 0:
            data = f.read(min(chunk, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


MIME_TYPES = {
    ".mkv": "video/x-matroska",
    ".mp4": "video/mp4",
    ".m4v": "video/x-m4v",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
    ".ts": "video/mp2t",
}
