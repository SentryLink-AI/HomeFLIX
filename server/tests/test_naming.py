"""Filename parsing on ugly real-world names."""
from pathlib import Path

import pytest

from homeflix.config import RootType
from homeflix.naming import clean_name, is_ignored, is_video, normalize, parse_media_path, sidecar_subtitles

M = "movie"
E = "episode"


@pytest.mark.parametrize(
    "rel, kind, title, year, season, episode",
    [
        ("Movies/Inception (2010)/Inception (2010).mkv", M, "Inception", 2010, None, None),
        ("Movie.Name.2010.1080p.BluRay.x264.mkv", M, "Movie Name", 2010, None, None),
        ("Angel.Has.Fallen.2019.1080p.AMZN.WEBRip.AAC.5.1.x265-ALiEN.mkv", M, "Angel Has Fallen", 2019, None, None),
        ("Angel.Has.Fallen.[2019].[Bolly4u.org] WEB-DL Dual Audio ORG 1080p 1.7GB.mkv", M, "Angel Has Fallen", 2019, None, None),
        ("Copy of Borbaad.2025.[FreeDriveMovie.org]1080p.Chorki.WEB-DL.AAC2.0.mkv", M, "Borbaad", 2025, None, None),
        ("Court.State.vs.A.Nobody.2025.1080p.NF.WEB-DL.DUAL.DDP5.1.H.264-TBD.mkv", M, "Court State vs A Nobody", 2025, None, None),
        ("Die Hard - With a Vengeance 1995 1080p BluRay x264 DD5.1-Pahe.in.mkv", M, "Die Hard: With a Vengeance", 1995, None, None),
        ("Die Hard 2 1990 1080p BluRay x264 DD5.1-Pahe.in.mkv", M, "Die Hard 2", 1990, None, None),
        ("Kesari Chapter 2 (2025) Hindi HDTC 1080p x264 AAC CineVood.mkv", M, "Kesari Chapter 2", 2025, None, None),
        ("Saiyaara.2025.4K-2160p.10Bit.SDR.NF.Hindi.WEB-DL.DDP5.1.x265-HDHub4u.Ms.mkv", M, "Saiyaara", 2025, None, None),
        ("The.Accountant.2.1080p.WebRip.Repack.Read.Note.X264.COLLECTiVE.mkv", M, "The Accountant 2", None, None, None),
        ("Shows/Breaking Bad/Season 01/Breaking Bad - S01E01.mkv", E, "Breaking Bad", None, 1, 1),
        ("series/Moving S01 1080p x265 [Pahe.in]/Moving.S01E07.1080p.WEB-DL.x265.6CH-Pahe.in.mkv", E, "Moving", None, 1, 7),
        ("The.Bads.of.Bollywood.S01E03.1080p.HEVC.x265-MeGusta.mkv", E, "The Bads of Bollywood", None, 1, 3),
        # guessit returns the country separately; TMDB search works better without it.
        ("Shows/The Office (US)/Season 2/The.Office.US.S02E10.720p.mkv", E, "The Office", None, 2, 10),
        ("show.name.s03e12.hdtv.x264-lol.mp4", E, "show name", None, 3, 12),
    ],
)
def test_parse(rel, kind, title, year, season, episode):
    p = parse_media_path(Path("/m") / rel, Path("/m"))
    assert p is not None
    assert (p.kind, p.year, p.season, p.episode) == (kind, year, season, episode)
    assert normalize(p.title) == normalize(title)


def test_shows_root_uses_show_folder():
    root = Path("/media/Shows")
    p = parse_media_path(root / "Breaking Bad" / "Season 02" / "S02E05.mkv", root, RootType.shows)
    assert p is not None and p.kind == E and normalize(p.title) == "breaking bad" and (p.season, p.episode) == (2, 5)


def test_movies_root_forces_movie():
    root = Path("/media/Movies")
    p = parse_media_path(root / "Se7en (1995)" / "Se7en.1995.1080p.mkv", root, RootType.movies)
    assert p is not None and p.kind == M and p.year == 1995


def test_versions_share_match_key():
    a = parse_media_path(Path("/m/Angel.Has.Fallen.2019.1080p.AMZN.WEBRip.AAC.5.1.x265-ALiEN.mkv"), Path("/m"))
    b = parse_media_path(Path("/m/Angel.Has.Fallen.[2019].[Bolly4u.org] WEB-DL Dual Audio ORG 1080p 1.7GB.mkv"), Path("/m"))
    assert a.match_key == b.match_key


@pytest.mark.parametrize("name, ignored", [
    ("Movie.2010.sample.mkv", True),
    ("sample.mkv", True),
    ("Movie.2010-SAMPLE.mkv", True),
    (".hidden.mkv", True),
    ("movie.mkv.partial", True),
    ("Samples of Life (2015).mkv", False),
    ("Movie.2010.mkv", False),
])
def test_ignored(name, ignored):
    assert is_ignored(Path("/m") / name) is ignored


def test_is_video():
    assert is_video(Path("/m/a.MKV")) and is_video(Path("/m/a.m4v")) and not is_video(Path("/m/a.srt"))


def test_clean_name():
    assert clean_name("Copy of Borbaad.2025.[FreeDriveMovie.org]1080p.mkv") == "Borbaad.2025. 1080p.mkv"
    assert clean_name("www.1TamilMV.com - Movie (2020).mkv") == "Movie (2020).mkv"


def test_sidecars():
    v = Path("/m/Inception (2010).mkv")
    sibs = [v, Path("/m/Inception (2010).en.srt"), Path("/m/Inception (2010).eng.forced.srt"),
            Path("/m/Inception (2010).srt"), Path("/m/Other.srt")]
    got = {(p.name, lang, forced) for p, lang, forced in sidecar_subtitles(v, sibs)}
    assert ("Inception (2010).en.srt", "en", False) in got
    assert ("Inception (2010).eng.forced.srt", "en", True) in got
    assert ("Inception (2010).srt", None, False) in got
    # Single video in the folder -> unrelated .srt is also taken
    assert any(name == "Other.srt" for name, _, _ in got)
