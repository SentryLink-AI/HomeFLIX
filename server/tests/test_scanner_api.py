"""Scanner behaviour and API smoke tests (ffprobe faked, TMDB disabled)."""
import sqlite3
from pathlib import Path

from homeflix.scanner import Scanner
from homeflix.subtitles import srt_to_vtt


def _db(client) -> sqlite3.Connection:
    c = sqlite3.connect(client.app.state.cfg.db_path)
    c.row_factory = sqlite3.Row
    return c


def test_scan_finds_expected_files(client):
    with _db(client) as c:
        paths = [Path(r["path"]).name for r in c.execute("SELECT path FROM files")]
    assert len(paths) == 5  # sample, hidden, .partial ignored
    assert not any("sample" in p.lower() or p.startswith(".") for p in paths)


def test_versions_grouped_under_one_title(client):
    movies = client.get("/api/movies").json()
    angel = [m for m in movies if "angel" in m["title"].lower()]
    assert len(angel) == 1
    details = client.get(f"/api/items/{angel[0]['id']}").json()
    assert len(details["versions"]) == 2


def test_show_and_episodes(client):
    shows = client.get("/api/shows").json()
    assert [s["title"] for s in shows] == ["Moving"]
    seasons = client.get(f"/api/shows/{shows[0]['id']}/seasons").json()
    assert seasons == [{"season": 1, "title": "Season 1", "episode_count": 2, "watched_count": 0}]
    eps = client.get(f"/api/shows/{shows[0]['id']}/seasons/1").json()["episodes"]
    assert [e["episode"] for e in eps] == [1, 2]
    assert client.get(f"/api/shows/{shows[0]['id']}/seasons/9").status_code == 404


def test_incremental_rescan_does_not_reprobe(client, fake_probe):
    n = len(fake_probe)
    client.app.state.scanner.run()
    assert len(fake_probe) == n
    # Touching one file (size change) reprobes only that file
    cfg = client.app.state.cfg
    target = next(Path(cfg.media_roots[0].path).rglob("Inception (2010).mkv"))
    with open(target, "ab") as f:  # test fixture file, not real media
        f.write(b"x")
    client.app.state.scanner.run()
    assert fake_probe[n:] == [target]


def test_removed_file_marked_missing_and_unreachable_root_ignored(client, fake_probe, tmp_path):
    cfg = client.app.state.cfg
    target = next(Path(cfg.media_roots[0].path).rglob("Moving.S01E02*.mkv"))
    target.unlink()  # test fixture file
    client.app.state.scanner.run()
    show = client.get("/api/shows").json()[0]
    assert len(client.get(f"/api/shows/{show['id']}/seasons/1").json()["episodes"]) == 1
    # A root that is not reachable (drive unplugged) must not mark everything missing
    cfg.media_roots[0].path = tmp_path / "unplugged"
    st = client.app.state.scanner.run()
    assert any("not reachable" in e for e in st.errors)
    assert len(client.get("/api/movies").json()) == 2


def test_sidecar_and_embedded_subtitles(client):
    m = next(m for m in client.get("/api/movies").json() if m["title"].startswith("Inception"))
    v = client.get(f"/api/items/{m['id']}").json()["versions"][0]
    by_source = {(s["source"], s["codec"]): s for s in v["subtitles"]}
    side = by_source[("sidecar", "subrip")]
    assert side["language"] == "en"
    r = client.get(f"/api/subtitles/{side['id']}")
    assert r.status_code == 200 and r.text.startswith("WEBVTT")
    assert "00:00:01.000 --> 00:00:02.500" in r.text
    pgs = by_source[("embedded", "hdmv_pgs_subtitle")]
    assert pgs["is_image"] is True
    assert client.get(f"/api/subtitles/{pgs['id']}").status_code == 415


def test_playback_endpoint_modes(client, onn):
    m = next(m for m in client.get("/api/movies").json() if m["title"].startswith("Inception"))
    v = client.get(f"/api/items/{m['id']}").json()["versions"][0]
    fid = v["file_id"]
    r = client.post(f"/api/playback/{fid}", json={"profile": onn.model_dump()}).json()
    assert r["mode"] == "direct" and r["available"] and r["url"] == f"/api/stream/{fid}"
    pgs = next(s for s in v["subtitles"] if s["is_image"])
    r = client.post(f"/api/playback/{fid}", json={"profile": onn.model_dump(), "subtitle_id": pgs["id"]}).json()
    assert r["mode"] == "transcode" and r["available"] is False and "burned in" in r["reason"]
    side = next(s for s in v["subtitles"] if s["source"] == "sidecar")
    r = client.post(f"/api/playback/{fid}", json={"profile": onn.model_dump(), "subtitle_id": side["id"]}).json()
    assert r["mode"] == "direct" and r["subtitle"]["url"] == f"/api/subtitles/{side['id']}"


def test_search(client):
    res = client.get("/api/search", params={"q": "angel fallen"}).json()["results"]
    assert [r["title"] for r in res] == ["Angel Has Fallen"]
    assert client.get("/api/search", params={"q": "MOV"}).json()["results"][0]["title"] == "Moving"
    assert client.get("/api/search", params={"q": ""}).status_code == 422


def test_home_rows(client):
    home = client.get("/api/home").json()
    ids = [r["id"] for r in home["rows"]]
    assert ids[:3] == ["recent", "movies", "shows"]


def test_misc_endpoints(client):
    assert client.get("/api/health").json()["status"] == "ok"
    assert "TMDB" in client.get("/api/about").json()["tmdb_attribution"]
    assert client.get("/api/scan/status").json()["state"] == "idle"
    assert len(client.get("/api/unmatched").json()) == 3  # TMDB disabled in tests: nothing matched
    assert client.get("/api/items/99999").status_code == 404
    assert client.get("/api/images/../../etc.webp").status_code == 404
    r = client.post("/api/scan")
    assert r.status_code == 202


def test_srt_to_vtt_edge_cases():
    vtt = srt_to_vtt("\ufeff1\r\n0:00:01,5 --> 0:00:02,25\r\nHi\r\n")
    assert vtt.startswith("WEBVTT\n\n")
    assert "00:00:01.500 --> 00:00:02.250" in vtt


def test_file_still_being_copied_is_not_opened_and_not_marked_missing(client, fake_probe):
    """A file changed within settle_seconds is skipped (never probed) and keeps its row."""
    import os
    import time

    cfg = client.app.state.cfg
    cfg.scan.settle_seconds = 120
    root = Path(cfg.media_roots[0].path)
    old = time.time() - 600
    for f in root.rglob("*"):
        if f.is_file():
            os.utime(f, (old, old))
    client.app.state.scanner.run()  # everything settled: nothing pending
    new = root / "Arrival (2016).mkv"
    new.write_bytes(b"\0" * 1024)  # test fixture file, "being copied" right now
    existing = next(root.rglob("Inception (2010).mkv"))
    with open(existing, "ab") as f:  # an existing title being overwritten right now
        f.write(b"x")
    n = len(fake_probe)
    st = client.app.state.scanner.run()
    assert fake_probe[n:] == []
    assert st.files_pending == 2 and st.files_missing == 0
    assert any(m["title"].startswith("Inception") for m in client.get("/api/movies").json())
    # Once it has settled, the next scan picks it up.
    os.utime(new, (old, old))
    os.utime(existing, (old, old))
    st = client.app.state.scanner.run()
    assert set(fake_probe[n:]) == {new, existing} and st.files_pending == 0
