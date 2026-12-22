"""Subtitle delivery: everything text-based is served as WebVTT.

Sidecar SRT is converted in Python; ASS/SSA and embedded text tracks go through
ffmpeg (reading the media file only) and are cached in the data directory.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

_TIMING = re.compile(r"(\d{1,2}:\d{2}:\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2})[,.](\d{1,3})")


class SubtitleError(RuntimeError):
    pass


def decode_text(data: bytes) -> str:
    """Subtitle files come in all encodings; try the likely ones in order."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def srt_to_vtt(srt: str) -> str:
    """Convert SubRip to WebVTT: header + '.' millisecond separators."""
    text = srt.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")

    def fix(m: re.Match) -> str:
        def ts(hms: str, ms: str) -> str:
            h, mi, s = hms.split(":")
            return f"{int(h):02d}:{mi}:{s}.{ms.ljust(3, '0')[:3]}"
        return f"{ts(m.group(1), m.group(2))} --> {ts(m.group(3), m.group(4))}"

    body = _TIMING.sub(fix, text).strip()
    return "WEBVTT\n\n" + body + "\n"


def _ffmpeg_to_vtt(ffmpeg: str, src: Path, map_spec: str | None, timeout: float) -> str:
    cmd = [ffmpeg, "-v", "error", "-nostdin", "-i", str(src)]
    if map_spec:
        cmd += ["-map", map_spec]
    cmd += ["-f", "webvtt", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        raise SubtitleError(f"ffmpeg failed: {type(e).__name__}") from e
    if proc.returncode != 0:
        raise SubtitleError(proc.stderr.decode(errors="replace").strip().splitlines()[-1:][0][:300] if proc.stderr else "ffmpeg failed")
    return proc.stdout.decode("utf-8", errors="replace")


def sidecar_vtt(path: Path, codec: str, ffmpeg: str) -> str:
    if codec == "webvtt":
        return decode_text(path.read_bytes())
    if codec == "subrip":
        return srt_to_vtt(decode_text(path.read_bytes()))
    return _ffmpeg_to_vtt(ffmpeg, path, None, timeout=60)


def embedded_vtt(media_path: Path, stream_index: int, mtime: float, ffmpeg: str, cache_dir: Path) -> str:
    """Extract one embedded text track as WebVTT (cached; the first call reads the whole file)."""
    key = hashlib.sha1(f"{media_path}|{stream_index}|{mtime}".encode()).hexdigest()[:20]
    cached = cache_dir / f"{key}.vtt"
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    vtt = _ffmpeg_to_vtt(ffmpeg, media_path, f"0:{stream_index}", timeout=600)
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = cached.with_suffix(".tmp")
    tmp.write_text(vtt, encoding="utf-8")
    tmp.replace(cached)
    return vtt
