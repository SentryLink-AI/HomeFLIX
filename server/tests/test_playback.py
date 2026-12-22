"""Table-driven tests for the playback decision against the onn profile."""
import pytest

from homeflix.playback import ClientProfile, Mode, SubtitleChoice, VideoCodecCaps, choose_version, decide
from tests.conftest import media, onn_profile

D, R, T = Mode.direct, Mode.remux, Mode.transcode

# (case id, media kwargs, expected mode, expected audio action)
CASES = [
    ("h264 high 1080p aac", dict(), D, "copy"),
    ("h264 high 1080p ac3 5.1", dict(audio=[("ac3", 6)]), D, "copy"),
    ("h264 eac3 atmos", dict(audio=[("eac3", 8)]), D, "copy"),
    ("hevc main10 1080p", dict(vcodec="hevc", profile="Main 10", bit_depth=10), D, "copy"),
    ("hevc main10 letterboxed", dict(vcodec="hevc", profile="Main 10", bit_depth=10, height=800), D, "copy"),
    ("hevc 1920x1088 coded", dict(vcodec="hevc", profile="Main", height=1088), D, "copy"),
    ("vp9 profile 2 hdr10", dict(vcodec="vp9", profile="Profile 2", bit_depth=10, hdr="hdr10"), D, "copy"),
    ("av1 10-bit", dict(vcodec="av1", profile="Main", bit_depth=10), D, "copy"),
    ("hevc hdr10", dict(vcodec="hevc", profile="Main 10", bit_depth=10, hdr="hdr10"), D, "copy"),
    ("flac audio", dict(audio=[("flac", 2)]), D, "copy"),
    ("opus audio", dict(audio=[("opus", 2)]), D, "copy"),
    # Remux: video fine, audio or container not
    ("dts 5.1 -> ac3", dict(audio=[("dts", 6)]), R, "transcode"),
    ("truehd 7.1 -> ac3", dict(audio=[("truehd", 8)]), R, "transcode"),
    ("dts stereo -> aac", dict(audio=[("dts", 2)]), R, "transcode"),
    ("avi container", dict(container="avi"), R, "copy"),
    # Full transcode: video unsupported or too big
    ("4k hevc 10-bit", dict(vcodec="hevc", profile="Main 10", width=3840, height=2160, bit_depth=10), T, "copy"),
    ("4k hevc + dts", dict(vcodec="hevc", profile="Main 10", width=3840, height=2160, audio=[("dts", 6)]), T, "transcode"),
    ("1440p h264", dict(width=2560, height=1440), T, "copy"),
    ("h264 hi10p", dict(profile="High 10", bit_depth=10), T, "copy"),
    ("h264 4:2:2", dict(profile="High 4:2:2"), T, "copy"),
    ("hevc rext", dict(vcodec="hevc", profile="Rext", bit_depth=12), T, "copy"),
    ("1080p120", dict(fps=120.0), T, "copy"),
    ("vc1 (not in profile)", dict(vcodec="vc1", profile="Advanced"), T, "copy"),
    ("dolby vision p5", dict(vcodec="hevc", profile="Main 10", bit_depth=10, hdr="dolby_vision", dovi=5), T, "copy"),
    # DV profile 8 has an HDR10 base layer -> direct with a note
    ("dolby vision p8", dict(vcodec="hevc", profile="Main 10", bit_depth=10, hdr="dolby_vision", dovi=8), D, "copy"),
    # Level above spec at supported resolution: soft (note only)
    ("hevc level 5.1 at 1080p", dict(vcodec="hevc", profile="Main 10", bit_depth=10, level=153), D, "copy"),
]


@pytest.mark.parametrize("case, kw, mode, audio_action", CASES, ids=[c[0] for c in CASES])
def test_decision_table(case, kw, mode, audio_action):
    d = decide(media(**kw), onn_profile())
    assert d.mode is mode, d.reasons
    assert d.audio.action == audio_action
    if mode is not D:
        assert d.reasons, "non-direct decisions must explain why"


def test_dts_surround_targets_ac3_and_stereo_targets_aac(onn):
    assert decide(media(audio=[("dts", 6)]), onn).audio.target_codec == "ac3"
    assert decide(media(audio=[("dts", 2)]), onn).audio.target_codec == "aac"


def test_no_surround_client_gets_aac(onn):
    onn.audio_passthrough, onn.audio_decode = [], ["aac"]
    d = decide(media(audio=[("dts", 6)]), onn)
    assert d.audio.target_codec == "aac" and d.audio.target_channels == 2


def test_level_strict_mode_forces_transcode(onn):
    onn.strict_levels = True
    assert decide(media(vcodec="hevc", profile="Main 10", bit_depth=10, level=153), onn).mode is T


def test_hdr_without_display_support_transcodes(onn):
    onn.hdr = []
    assert decide(media(vcodec="hevc", profile="Main 10", bit_depth=10, hdr="hdr10"), onn).mode is T


def test_bitrate_cap(onn):
    m = media()
    m.video.bitrate = 40_000_000
    onn.max_bitrate = 20_000_000
    assert decide(m, onn).mode is T


# ---------------------------------------------------------------- tracks


def test_selected_audio_track(onn):
    m = media(audio=[("aac", 2), ("dts", 6)])
    assert decide(m, onn, audio_order=0).mode is D
    assert decide(m, onn, audio_order=1).mode is R


def test_default_audio_is_used_when_none_requested(onn):
    m = media(audio=[("dts", 6), ("aac", 2)])  # first track flagged default
    assert decide(m, onn).mode is R


def test_audio_language_preference(onn):
    m = media(audio=[("dts", 6), ("aac", 2)])
    m.audio[1].language = "hin"
    assert decide(m, onn, audio_language="hi").audio.order == 1


SUB_CASES = [
    # (sub source, codec, is_image, base media kwargs, expected mode, expected delivery)
    ("sidecar", "subrip", False, dict(), D, "sidecar"),
    ("sidecar", "ass", False, dict(), D, "sidecar"),
    ("embedded", "subrip", False, dict(), D, "embedded"),
    ("embedded", "ass", False, dict(), D, "embedded"),
    ("embedded", "hdmv_pgs_subtitle", True, dict(), T, "burn_in"),
    ("embedded", "dvd_subtitle", True, dict(), T, "burn_in"),
    # When remuxing, embedded text subs come as a sidecar instead
    ("embedded", "subrip", False, dict(audio=[("dts", 6)]), R, "sidecar"),
    # Text subs never force a transcode, even with a 4K source it stays a transcode for video reasons only
    ("sidecar", "subrip", False, dict(vcodec="hevc", profile="Main 10", width=3840, height=2160), T, "sidecar"),
]


@pytest.mark.parametrize("source, codec, is_image, kw, mode, delivery", SUB_CASES)
def test_subtitle_decisions(source, codec, is_image, kw, mode, delivery, onn):
    sub = SubtitleChoice(id=1, source=source, codec=codec, is_image=is_image, stream_order=0 if source == "embedded" else None)
    d = decide(media(**kw), onn, subtitle=sub)
    assert d.mode is mode and d.subtitle.delivery == delivery


def test_client_that_renders_pgs_direct_plays(onn):
    onn.subtitle_embedded.append("hdmv_pgs_subtitle")
    sub = SubtitleChoice(id=1, source="embedded", codec="hdmv_pgs_subtitle", is_image=True, stream_order=0)
    d = decide(media(), onn, subtitle=sub)
    assert d.mode is D and d.subtitle.delivery == "embedded"


# -------------------------------------------------------------- versions


def test_choose_version_prefers_direct_play(onn):
    uhd = media(vcodec="hevc", profile="Main 10", width=3840, height=2160, bit_depth=10)
    hd = media(vcodec="h264", profile="High")
    fid, d = choose_version([(1, uhd), (2, hd)], onn)
    assert fid == 2 and d.mode is D


def test_choose_version_prefers_higher_quality_among_direct(onn):
    sd = media(width=1280, height=720)
    hd = media()
    assert choose_version([(1, sd), (2, hd)], onn)[0] == 2


def test_choose_version_4k_client_takes_4k(onn):
    four_k = ClientProfile(
        video=[VideoCodecCaps(codec="hevc", profiles=["main10"], bit_depths=[10], max_width=3840, max_height=2176)],
        audio_decode=["aac"], max_width=3840, max_height=2160,
    )
    uhd = media(vcodec="hevc", profile="Main 10", width=3840, height=2160, bit_depth=10)
    hd = media(vcodec="hevc", profile="Main 10", bit_depth=10)
    assert choose_version([(1, hd), (2, uhd)], four_k)[0] == 2


def test_unknown_codec_in_empty_profile_transcodes():
    assert decide(media(), ClientProfile()).mode is T
