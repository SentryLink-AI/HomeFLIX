"""ffprobe wrapper: run it once per file and store a normalized summary.

Everything the playback decision needs lives in this summary, so play
requests never wait for ffprobe.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from pydantic import BaseModel

IMAGE_SUB_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub", "dvb_teletext"}

# ffprobe format_name (+ file extension) -> our container name
_CONTAINERS = {
    "matroska": "mkv",
    "webm": "webm",
    "mov": "mp4",
    "mp4": "mp4",
    "avi": "avi",
    "mpegts": "ts",
}


class VideoInfo(BaseModel):
    index: int
    codec: str
    profile: str | None = None
    level: int | None = None  # raw ffprobe value (H.264: x10, HEVC: x30)
    width: int = 0
    height: int = 0
    fps: float = 0.0
    bit_depth: int = 8
    pix_fmt: str | None = None
    hdr: str = "sdr"  # sdr | hdr10 | hlg | dolby_vision
    dovi_profile: int | None = None
    bitrate: int | None = None


class AudioInfo(BaseModel):
    index: int  # absolute stream index
    order: int  # n-th audio stream (0-based), what ExoPlayer/ffmpeg -map 0:a:N use
    codec: str
    profile: str | None = None  # e.g. "DTS-HD MA"
    channels: int = 2
    layout: str | None = None
    language: str | None = None
    title: str | None = None
    default: bool = False
    forced: bool = False


class SubtitleInfo(BaseModel):
    index: int
    order: int
    codec: str
    language: str | None = None
    title: str | None = None
    default: bool = False
    forced: bool = False
    is_image: bool = False


class MediaInfo(BaseModel):
    container: str
    format_name: str
    duration_s: float = 0.0
    bitrate: int | None = None
    size: int = 0
    video: VideoInfo | None = None
    audio: list[AudioInfo] = []
    subtitles: list[SubtitleInfo] = []


class ProbeError(RuntimeError):
    pass


def _int(v: Any) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _fps(s: dict) -> float:
    for key in ("avg_frame_rate", "r_frame_rate"):
        num, _, den = (s.get(key) or "0/0").partition("/")
        try:
            value = float(num) / float(den or 1)
        except (ValueError, ZeroDivisionError):
            continue
        if 0 < value < 1000:
            return round(value, 3)
    return 0.0


def _bit_depth(s: dict) -> int:
    raw = _int(s.get("bits_per_raw_sample"))
    if raw and raw >= 8:
        return raw
    pf = s.get("pix_fmt") or ""
    for depth in (16, 12, 10):
        if str(depth) in pf:
            return depth
    return 8


def _hdr(s: dict) -> tuple[str, int | None]:
    dovi = None
    for sd in s.get("side_data_list") or []:
        if "dv_profile" in sd:
            dovi = _int(sd.get("dv_profile"))
    if dovi is not None:
        return "dolby_vision", dovi
    transfer = s.get("color_transfer") or ""
    if transfer == "smpte2084":
        return "hdr10", None
    if transfer == "arib-std-b67":
        return "hlg", None
    return "sdr", None


def container_name(format_name: str, path: Path) -> str:
    ext = path.suffix.lower().lstrip(".")
    first = format_name.split(",")[0]
    if "matroska" in format_name:
        return "webm" if ext == "webm" else "mkv"
    if first == "mov":
        return "mov" if ext == "mov" else ("m4v" if ext == "m4v" else "mp4")
    return _CONTAINERS.get(first, first)


def _disp(s: dict, key: str) -> bool:
    return bool((s.get("disposition") or {}).get(key))


def normalize(raw: dict, path: Path) -> MediaInfo:
    """Turn raw ``ffprobe -show_streams -show_format`` JSON into MediaInfo."""
    fmt = raw.get("format") or {}
    streams = raw.get("streams") or []
    format_name = fmt.get("format_name") or ""
    info = MediaInfo(
        container=container_name(format_name, path),
        format_name=format_name,
        duration_s=float(fmt.get("duration") or 0.0),
        bitrate=_int(fmt.get("bit_rate")),
        size=_int(fmt.get("size")) or 0,
    )
    a_order = s_order = 0
    for s in streams:
        ctype, tags = s.get("codec_type"), s.get("tags") or {}
        lang = tags.get("language") or tags.get("LANGUAGE")
        lang = None if lang in (None, "und") else lang
        if ctype == "video" and info.video is None and not _disp(s, "attached_pic"):
            if s.get("codec_name") in ("mjpeg", "png", "bmp"):
                continue  # cover art
            hdr, dovi = _hdr(s)
            info.video = VideoInfo(
                index=s["index"],
                codec=s.get("codec_name") or "unknown",
                profile=s.get("profile"),
                level=_int(s.get("level")),
                width=_int(s.get("width")) or 0,
                height=_int(s.get("height")) or 0,
                fps=_fps(s),
                bit_depth=_bit_depth(s),
                pix_fmt=s.get("pix_fmt"),
                hdr=hdr,
                dovi_profile=dovi,
                bitrate=_int(s.get("bit_rate")) or _int(tags.get("BPS")),
            )
        elif ctype == "audio":
            info.audio.append(AudioInfo(
                index=s["index"], order=a_order, codec=s.get("codec_name") or "unknown",
                profile=s.get("profile"), channels=_int(s.get("channels")) or 2,
                layout=s.get("channel_layout"), language=lang, title=tags.get("title"),
                default=_disp(s, "default"), forced=_disp(s, "forced"),
            ))
            a_order += 1
        elif ctype == "subtitle":
            codec = s.get("codec_name") or "unknown"
            info.subtitles.append(SubtitleInfo(
                index=s["index"], order=s_order, codec=codec, language=lang, title=tags.get("title"),
                default=_disp(s, "default"), forced=_disp(s, "forced"),
                is_image=codec in IMAGE_SUB_CODECS,
            ))
            s_order += 1
    return info


def probe_file(path: Path, ffprobe: str = "ffprobe", timeout: float = 120) -> MediaInfo:
    """Run ffprobe on ``path`` (read-only) and return the normalized summary."""
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as e:
        raise ProbeError(f"ffprobe failed: {e}") from e
    if proc.returncode != 0 or not proc.stdout.strip():
        raise ProbeError((proc.stderr or "ffprobe returned no data").strip().splitlines()[-1][:300])
    try:
        raw = json.loads(proc.stdout)
    except ValueError as e:
        raise ProbeError(f"bad ffprobe JSON: {e}") from e
    info = normalize(raw, path)
    if info.video is None:
        raise ProbeError("no video stream")
    return info
