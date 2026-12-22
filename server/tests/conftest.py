"""Shared fixtures: an onn-like client profile, fake media, a test app."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homeflix import scanner as scanner_mod
from homeflix.config import Config, MediaRoot, RootType, ScanConfig, TmdbConfig
from homeflix.main import create_app
from homeflix.playback import ClientProfile, VideoCodecCaps
from homeflix.probe import AudioInfo, MediaInfo, SubtitleInfo, VideoInfo


def onn_profile() -> ClientProfile:
    """Capabilities measured on the onn Full HD stick (docs/phase0-onn-recon.md)."""
    hd = dict(max_width=1920, max_height=1088, max_fps=60)
    return ClientProfile(
        device="onn. Full HD Streaming Device",
        video=[
            VideoCodecCaps(codec="h264", profiles=["baseline", "main", "high"], bit_depths=[8], max_level=4.2, **hd),
            VideoCodecCaps(codec="hevc", profiles=["main", "main10"], bit_depths=[8, 10], max_level=4.1, **hd),
            VideoCodecCaps(codec="vp9", profiles=["0", "2"], bit_depths=[8, 10], **hd),
            VideoCodecCaps(codec="av1", profiles=["main"], bit_depths=[8, 10], **hd),
            VideoCodecCaps(codec="mpeg2video", **hd),
        ],
        audio_decode=["aac", "mp3", "flac", "opus", "vorbis", "ac3", "eac3"],
        audio_passthrough=["ac3", "eac3"],
        hdr=["hdr10", "hlg"],
        subtitle_embedded=["subrip", "ass", "ssa", "webvtt"],
        max_width=1920,
        max_height=1080,
    )


def media(
    vcodec: str = "h264",
    profile: str = "High",
    width: int = 1920,
    height: int = 1080,
    bit_depth: int = 8,
    fps: float = 23.976,
    level: int | None = None,
    hdr: str = "sdr",
    dovi: int | None = None,
    audio: list[tuple[str, int]] | None = None,
    subs: list[str] | None = None,
    container: str = "mkv",
    duration: float = 6000.0,
) -> MediaInfo:
    """Build a MediaInfo like probe.normalize() would."""
    audio = audio if audio is not None else [("aac", 2)]
    subs = subs or []
    idx = 1
    a_list = []
    for n, (codec, ch) in enumerate(audio):
        a_list.append(AudioInfo(index=idx, order=n, codec=codec, channels=ch, default=(n == 0)))
        idx += 1
    s_list = []
    for n, codec in enumerate(subs):
        s_list.append(SubtitleInfo(index=idx, order=n, codec=codec,
                                   is_image=codec in ("hdmv_pgs_subtitle", "dvd_subtitle")))
        idx += 1
    return MediaInfo(
        container=container, format_name="matroska,webm" if container == "mkv" else container,
        duration_s=duration, bitrate=5_000_000, size=1000,
        video=VideoInfo(index=0, codec=vcodec, profile=profile, level=level, width=width, height=height,
                        fps=fps, bit_depth=bit_depth, hdr=hdr, dovi_profile=dovi),
        audio=a_list, subtitles=s_list,
    )


@pytest.fixture
def onn() -> ClientProfile:
    return onn_profile()


@pytest.fixture
def library_dir(tmp_path: Path) -> Path:
    """A small fake library. File contents are just bytes; ffprobe is faked."""
    root = tmp_path / "media"
    files = {
        "Inception (2010)/Inception (2010).mkv": 4096,
        "Inception (2010)/Inception (2010).en.srt": None,
        "Angel.Has.Fallen.2019.1080p.AMZN.WEBRip.AAC.5.1.x265-ALiEN.mkv": 2048,
        "Angel.Has.Fallen.[2019].[Bolly4u.org] WEB-DL Dual Audio ORG 1080p 1.7GB.mkv": 1024,
        "series/Moving S01 1080p x265 [Pahe.in]/Moving.S01E01.1080p.WEB-DL.x265.6CH-Pahe.in.mkv": 1500,
        "series/Moving S01 1080p x265 [Pahe.in]/Moving.S01E02.1080p.WEB-DL.x265.6CH-Pahe.in.mkv": 1500,
        "Movie.Name.2010.1080p.BluRay.x264-sample.mkv": 100,
        ".hidden.mkv": 100,
        "Some.Movie.2020.mkv.partial": 100,
    }
    for rel, size in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix == ".srt":
            p.write_text("1\n00:00:01,000 --> 00:00:02,500\nHello\n\n2\n00:00:03,000 --> 00:00:04,000\nWorld\n", encoding="utf-8")
        else:
            p.write_bytes(bytes(range(256)) * (size // 256) + bytes(size % 256))
    return root


@pytest.fixture
def fake_probe(monkeypatch):
    """Replace ffprobe: 'x265' names -> HEVC 10-bit, otherwise H.264. Counts calls."""
    calls: list[Path] = []

    def probe(path: Path, ffprobe: str = "ffprobe", timeout: float = 120) -> MediaInfo:
        calls.append(path)
        name = path.name.lower()
        if "x265" in name:
            return media("hevc", "Main 10", 1920, 800, 10, audio=[("aac", 6)])
        return media("h264", "High", 1920, 1080, 8, audio=[("ac3", 6), ("aac", 2)], subs=["subrip", "hdmv_pgs_subtitle"])

    monkeypatch.setattr(scanner_mod, "probe_file", probe)
    return calls


@pytest.fixture
def cfg(tmp_path: Path, library_dir: Path) -> Config:
    return Config(
        media_roots=[MediaRoot(path=library_dir, type=RootType.auto)],
        data_dir=tmp_path / "data",
        tmdb=TmdbConfig(enabled=False),
        scan=ScanConfig(on_startup=False, interval_minutes=0, probe_workers=1, settle_seconds=0),
        mdns=False,
    )


@pytest.fixture
def client(cfg: Config, fake_probe) -> TestClient:
    app = create_app(cfg, background=False)
    with TestClient(app) as c:
        app.state.scanner.run()
        yield c
