"""Playback decision: direct play -> remux -> full transcode.

Pure functions only (no I/O): given a file's ffprobe summary, the client's
capability profile, and the chosen audio/subtitle tracks, decide how to serve it.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field

from .probe import AudioInfo, MediaInfo, VideoInfo


class Mode(str, Enum):
    direct = "direct"
    remux = "remux"  # video copied; container and/or audio converted
    transcode = "transcode"  # video re-encoded

    @property
    def rank(self) -> int:
        return {"direct": 0, "remux": 1, "transcode": 2}[self.value]


# ---------------------------------------------------------------- client profile


class VideoCodecCaps(BaseModel):
    """What the client can decode for one codec (from Android MediaCodecList)."""

    codec: str  # ffprobe names: h264, hevc, vp9, av1, mpeg2video, mpeg4, vc1
    profiles: list[str] = Field(default_factory=list)  # normalized (see normalize_profile); empty = any
    max_width: int = 1920
    max_height: int = 1088
    max_fps: float = 60.0
    bit_depths: list[int] = Field(default_factory=lambda: [8])
    max_level: float | None = None  # e.g. 4.1; only enforced if ClientProfile.strict_levels
    hardware: bool = True


class ClientProfile(BaseModel):
    """Device capability profile the TV app sends with every play request."""

    device: str | None = None
    video: list[VideoCodecCaps] = Field(default_factory=list)
    audio_decode: list[str] = Field(default_factory=list)  # ffprobe codec names
    audio_passthrough: list[str] = Field(default_factory=list)  # e.g. ac3, eac3 over HDMI
    containers: list[str] = Field(default_factory=lambda: ["mkv", "mp4", "m4v", "webm", "ts", "mov"])
    hdr: list[str] = Field(default_factory=list)  # hdr10, hlg, hdr10plus
    dolby_vision_profiles: list[int] = Field(default_factory=list)
    subtitle_embedded: list[str] = Field(default_factory=lambda: ["subrip", "ass", "ssa", "webvtt", "mov_text"])
    max_width: int = 1920
    max_height: int = 1080
    max_bitrate: int | None = None  # bits/s; None = no network cap
    strict_levels: bool = False

    def caps_for(self, codec: str) -> VideoCodecCaps | None:
        return next((c for c in self.video if c.codec == codec), None)


# ------------------------------------------------------------------- selections


class SubtitleChoice(BaseModel):
    """A subtitle track the user picked (from the DB)."""

    id: int
    source: str  # sidecar | embedded
    codec: str
    is_image: bool = False
    stream_order: int | None = None  # n-th subtitle stream inside the file (embedded)


class AudioPlan(BaseModel):
    order: int | None
    codec: str | None
    channels: int | None = None
    language: str | None = None
    action: str = "copy"  # copy | transcode | none
    target_codec: str | None = None
    target_channels: int | None = None


class SubtitlePlan(BaseModel):
    id: int | None = None
    delivery: str = "none"  # none | embedded | sidecar | burn_in
    codec: str | None = None
    stream_order: int | None = None


class Decision(BaseModel):
    mode: Mode
    reasons: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    video_action: str = "copy"  # copy | transcode
    container_ok: bool = True
    audio: AudioPlan
    subtitle: SubtitlePlan = Field(default_factory=SubtitlePlan)

    @property
    def reason(self) -> str:
        if self.mode is Mode.direct:
            return "Direct play: container, video and audio are all supported."
        return "; ".join(self.reasons)


# --------------------------------------------------------------------- helpers

_H264_PROFILES = {
    "constrained baseline": "baseline", "baseline": "baseline", "main": "main", "extended": "extended",
    "high": "high", "high 10": "high10", "high 10 intra": "high10", "high 4:2:2": "high422",
    "high 4:2:2 intra": "high422", "high 4:4:4 predictive": "high444", "high 4:4:4 intra": "high444",
    "constrained high": "high", "progressive high": "high",
}
_HEVC_PROFILES = {"main": "main", "main 10": "main10", "main still picture": "mainstill", "rext": "rext"}
_AV1_PROFILES = {"main": "main", "high": "high", "professional": "professional"}


def normalize_profile(codec: str, profile: str | None) -> str | None:
    """Map ffprobe profile strings to the short names the client profile uses."""
    if not profile:
        return None
    p = profile.strip().lower()
    if codec == "h264":
        return _H264_PROFILES.get(p, p)
    if codec == "hevc":
        return _HEVC_PROFILES.get(p, p)
    if codec == "vp9":
        return p.replace("profile", "").strip()  # "Profile 2" -> "2"
    if codec == "av1":
        return _AV1_PROFILES.get(p, p)
    return p


def level_value(codec: str, raw: int | None) -> float | None:
    """ffprobe stores H.264 level x10 and HEVC level x30."""
    if raw is None or raw <= 0:
        return None
    if codec == "h264":
        return raw / 10
    if codec == "hevc":
        return raw / 30
    return None


def pick_audio(media: MediaInfo, requested_order: int | None, language: str | None = None) -> AudioInfo | None:
    """Requested track, else preferred language, else default-flagged, else the first."""
    if not media.audio:
        return None
    if requested_order is not None:
        for a in media.audio:
            if a.order == requested_order:
                return a
    if language:
        lang = language.lower()
        for a in media.audio:
            if (a.language or "").lower().startswith(lang[:2]):
                return a
    return next((a for a in media.audio if a.default), media.audio[0])


def _video_problems(v: VideoInfo, client: ClientProfile, notes: list[str]) -> list[str]:
    problems: list[str] = []
    caps = client.caps_for(v.codec)
    if caps is None:
        return [f"video codec {v.codec} not supported by the client"]
    # The display max (1920x1080) gets 8 px of slack so 1088-line coded frames pass.
    max_w = min(caps.max_width, client.max_width)
    max_h = min(caps.max_height, client.max_height + 8)
    if v.width > max_w or v.height > max_h:
        problems.append(f"resolution {v.width}x{v.height} above client max {max_w}x{min(max_h, client.max_height)}")
    if v.fps and v.fps > caps.max_fps + 0.5:
        problems.append(f"{v.fps:g} fps above client max {caps.max_fps:g}")
    prof = normalize_profile(v.codec, v.profile)
    if caps.profiles and prof and prof not in caps.profiles:
        problems.append(f"{v.codec} profile {v.profile} not supported")
    if v.bit_depth not in caps.bit_depths:
        problems.append(f"{v.codec} {v.bit_depth}-bit not supported")
    lvl = level_value(v.codec, v.level)
    if caps.max_level and lvl and lvl > caps.max_level + 1e-6:
        msg = f"{v.codec} level {lvl:g} above client max {caps.max_level:g}"
        if client.strict_levels:
            problems.append(msg)
        elif not problems:  # only worth a note when it is the sole concern
            notes.append(msg + " (resolution and frame rate are within limits, trying direct play)")
    if v.hdr == "dolby_vision":
        if v.dovi_profile in client.dolby_vision_profiles:
            pass
        elif v.dovi_profile == 5:
            problems.append("Dolby Vision profile 5 has no HDR10/SDR fallback layer")
        else:
            notes.append(f"Dolby Vision profile {v.dovi_profile}: plays the HDR10/SDR base layer")
    elif v.hdr in ("hdr10", "hlg") and v.hdr not in client.hdr:
        problems.append(f"{v.hdr.upper()} video but the client display reports no {v.hdr.upper()} support")
    if client.max_bitrate and v.bitrate and v.bitrate > client.max_bitrate:
        problems.append(f"video bitrate {v.bitrate / 1e6:.1f} Mbps above client limit {client.max_bitrate / 1e6:.1f} Mbps")
    return problems


def _audio_plan(a: AudioInfo | None, client: ClientProfile) -> AudioPlan:
    if a is None:
        return AudioPlan(order=None, codec=None, action="none")
    plan = AudioPlan(order=a.order, codec=a.codec, channels=a.channels, language=a.language)
    if a.codec in client.audio_decode or a.codec in client.audio_passthrough:
        return plan
    plan.action = "transcode"
    surround_ok = "ac3" in client.audio_passthrough or "ac3" in client.audio_decode
    if a.channels > 2 and surround_ok:
        plan.target_codec, plan.target_channels = "ac3", min(a.channels, 6)
    else:
        plan.target_codec, plan.target_channels = "aac", min(a.channels, 2)
    return plan


def decide(
    media: MediaInfo,
    client: ClientProfile,
    audio_order: int | None = None,
    subtitle: SubtitleChoice | None = None,
    audio_language: str | None = None,
) -> Decision:
    """Pick direct / remux / transcode for one file and the chosen tracks."""
    notes: list[str] = []
    reasons: list[str] = []
    if media.video is None:
        raise ValueError("file has no video stream")

    video_problems = _video_problems(media.video, client, notes)
    audio = _audio_plan(pick_audio(media, audio_order, audio_language), client)
    container_ok = media.container in client.containers

    if video_problems:
        mode = Mode.transcode
        reasons += video_problems
    elif audio.action == "transcode" or not container_ok:
        mode = Mode.remux
        if not container_ok:
            reasons.append(f"container {media.container} not supported by the client")
    else:
        mode = Mode.direct
    if audio.action == "transcode":
        reasons.append(f"audio {audio.codec} not playable by the client; converting to {audio.target_codec}")

    sub_plan = SubtitlePlan()
    if subtitle is not None:
        sub_plan = SubtitlePlan(id=subtitle.id, codec=subtitle.codec, stream_order=subtitle.stream_order)
        embedded_ok = subtitle.source == "embedded" and subtitle.codec in client.subtitle_embedded
        if mode is Mode.direct and embedded_ok:
            sub_plan.delivery = "embedded"  # client renders the track from the file itself
        elif not subtitle.is_image:
            sub_plan.delivery = "sidecar"  # text: served as WebVTT, never forces a transcode
        else:
            sub_plan.delivery = "burn_in"
            if mode is not Mode.transcode:
                reasons.append(f"image subtitles ({subtitle.codec}) must be burned in")
            mode = Mode.transcode

    return Decision(
        mode=mode,
        reasons=reasons,
        notes=notes,
        video_action="transcode" if mode is Mode.transcode else "copy",
        container_ok=container_ok,
        audio=audio,
        subtitle=sub_plan,
    )


def choose_version(candidates: list[tuple[int, MediaInfo]], client: ClientProfile, **kwargs) -> tuple[int, Decision]:
    """Among several versions of one title, prefer direct > remux > transcode,
    then the highest resolution the mode allows, then the higher bitrate."""
    if not candidates:
        raise ValueError("no versions")
    scored = []
    for file_id, media in candidates:
        d = decide(media, client, **kwargs)
        v = media.video
        pixels = (v.width * v.height) if v else 0
        # For transcodes, pixels above 1080p bring no benefit and cost speed.
        if d.mode is Mode.transcode:
            pixels = -pixels
        scored.append(((d.mode.rank, -pixels, -(media.bitrate or 0)), file_id, d))
    scored.sort(key=lambda t: t[0])
    _, file_id, decision = scored[0]
    return file_id, decision
