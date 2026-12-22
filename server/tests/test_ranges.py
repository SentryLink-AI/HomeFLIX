"""HTTP Range: parser unit tests + the /api/stream endpoint."""
import pytest

from homeflix.ranges import RangeNotSatisfiable, parse_range

SIZE = 1000


@pytest.mark.parametrize("header, expected", [
    (None, None),
    ("", None),
    ("bytes=0-", (0, 999)),
    ("bytes=0-0", (0, 0)),
    ("bytes=100-199", (100, 199)),
    ("bytes=500-", (500, 999)),
    ("bytes=900-5000", (900, 999)),  # end clamped to EOF
    ("bytes=-100", (900, 999)),  # suffix
    ("bytes=-5000", (0, 999)),  # suffix longer than file
    ("bytes=999-", (999, 999)),
    ("bytes = 10 - 20", (10, 20)),
    ("bytes=0-9,20-29", (0, 9)),  # multi-range: first only
])
def test_parse_ok(header, expected):
    assert parse_range(header, SIZE) == expected


@pytest.mark.parametrize("header", [
    "bytes=1000-",  # start at EOF
    "bytes=2000-3000",
    "bytes=200-100",  # end before start
    "bytes=-0",
    "bytes=-",
    "items=0-10",
    "bytes=abc-",
    "garbage",
])
def test_parse_unsatisfiable(header):
    with pytest.raises(RangeNotSatisfiable):
        parse_range(header, SIZE)


def _file(client, name_part: str) -> tuple[int, bytes]:
    from pathlib import Path
    import sqlite3
    db = client.app.state.cfg.db_path
    with sqlite3.connect(db) as c:
        fid, path = c.execute("SELECT id, path FROM files WHERE path LIKE ?", (f"%{name_part}%",)).fetchone()
    return fid, Path(path).read_bytes()


def test_stream_full(client):
    fid, data = _file(client, "Inception")
    r = client.get(f"/api/stream/{fid}")
    assert r.status_code == 200
    assert r.headers["accept-ranges"] == "bytes"
    assert r.headers["content-type"] == "video/x-matroska"
    assert int(r.headers["content-length"]) == len(data)
    assert r.content == data


@pytest.mark.parametrize("rng, sl", [
    ("bytes=0-99", slice(0, 100)),  # start
    ("bytes=1000-1999", slice(1000, 2000)),  # middle
    ("bytes=-256", slice(-256, None)),  # tail
    ("bytes=4000-", slice(4000, None)),  # open-ended near the end
])
def test_stream_ranges(client, rng, sl):
    fid, data = _file(client, "Inception")
    r = client.get(f"/api/stream/{fid}", headers={"Range": rng})
    assert r.status_code == 206
    expected = data[sl]
    assert r.content == expected
    start = len(data) + sl.start if sl.start is not None and sl.start < 0 else (sl.start or 0)
    assert r.headers["content-range"] == f"bytes {start}-{start + len(expected) - 1}/{len(data)}"
    assert int(r.headers["content-length"]) == len(expected)


def test_stream_invalid_range_416(client):
    fid, data = _file(client, "Inception")
    r = client.get(f"/api/stream/{fid}", headers={"Range": f"bytes={len(data) + 10}-"})
    assert r.status_code == 416
    assert r.headers["content-range"] == f"bytes */{len(data)}"


def test_stream_head(client):
    fid, data = _file(client, "Inception")
    r = client.head(f"/api/stream/{fid}", headers={"Range": "bytes=10-19"})
    assert r.status_code == 206
    assert r.headers["content-length"] == "10"
    assert r.content == b""


def test_stream_unknown_file(client):
    assert client.get("/api/stream/99999").status_code == 404
