"""Settings endpoints: write-only TMDB credentials, media folders."""
import json
import sqlite3

import pytest

from homeflix.config import load_tmdb_credentials
from homeflix.tmdb import TmdbClient, TmdbError

FAKE_TOKEN = "eyJ-test-token-not-real"
FAKE_KEY = "0123456789abcdef-not-real"


@pytest.fixture
def creds_file(client, tmp_path, monkeypatch):
    monkeypatch.delenv("HOMEFLIX_TMDB_TOKEN", raising=False)
    monkeypatch.delenv("HOMEFLIX_TMDB_KEY", raising=False)
    path = tmp_path / "tmdb key"
    client.app.state.cfg.tmdb.credentials_file = path
    return path


def test_tmdb_status_never_returns_values(client, creds_file, monkeypatch):
    monkeypatch.setattr(TmdbClient, "check", lambda self: True)
    r = client.put("/api/settings/tmdb", json={"access_token": FAKE_TOKEN, "api_key": FAKE_KEY})
    assert r.status_code == 200, r.text
    assert r.json() == {"access_token_set": True, "api_key_set": True, "source": "file", "editable": True}
    assert FAKE_TOKEN not in r.text and FAKE_KEY not in client.get("/api/settings/tmdb").text
    creds = load_tmdb_credentials(client.app.state.cfg.tmdb)
    assert (creds.read_token, creds.api_key) == (FAKE_TOKEN, FAKE_KEY)


def test_tmdb_partial_update_keeps_other_value_and_empty_clears(client, creds_file, monkeypatch):
    monkeypatch.setattr(TmdbClient, "check", lambda self: True)
    client.put("/api/settings/tmdb", json={"access_token": FAKE_TOKEN, "api_key": FAKE_KEY})
    client.put("/api/settings/tmdb", json={"api_key": "other-key"})
    creds = load_tmdb_credentials(client.app.state.cfg.tmdb)
    assert (creds.read_token, creds.api_key) == (FAKE_TOKEN, "other-key")
    r = client.put("/api/settings/tmdb", json={"api_key": ""})
    assert r.json()["api_key_set"] is False and r.json()["access_token_set"] is True


def test_tmdb_rejected_credentials_are_not_saved(client, creds_file, monkeypatch):
    def bad(self):
        raise TmdbError("TMDB rejected the credentials (401)")
    monkeypatch.setattr(TmdbClient, "check", bad)
    r = client.put("/api/settings/tmdb", json={"api_key": FAKE_KEY})
    assert r.status_code == 422 and FAKE_KEY not in r.text
    assert not creds_file.exists()


def test_tmdb_env_credentials_are_not_editable(client, creds_file, monkeypatch):
    monkeypatch.setenv("HOMEFLIX_TMDB_KEY", FAKE_KEY)
    assert client.get("/api/settings/tmdb").json()["source"] == "env"
    assert client.put("/api/settings/tmdb", json={"api_key": "x"}).status_code == 409


def test_media_roots_change_and_removed_folder_hides_titles(client, tmp_path):
    cfg = client.app.state.cfg
    old = str(cfg.media_roots[0].path)
    assert client.get("/api/settings/media").json()["roots"][0]["reachable"] is True
    assert client.put("/api/settings/media", json={"roots": [{"path": str(tmp_path / "nope")}]}).status_code == 422
    assert client.put("/api/settings/media", json={"roots": [{"path": "relative/dir"}]}).status_code == 422

    empty = tmp_path / "other"
    empty.mkdir()
    r = client.put("/api/settings/media", json={"roots": [{"path": str(empty), "type": "movies"}]})
    assert r.status_code == 200, r.text
    assert [x["path"] for x in r.json()["roots"]] == [str(empty)]
    assert json.loads(cfg.media_roots_file.read_text())[0]["type"] == "movies"
    client.app.state.scanner.run()
    with sqlite3.connect(cfg.db_path) as c:
        assert c.execute("SELECT COUNT(*) FROM files WHERE present = 1").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 5  # rows (and progress) kept
    assert client.get("/api/movies").json() == []

    client.put("/api/settings/media", json={"roots": [{"path": old}]})
    client.app.state.scanner.run()
    assert len(client.get("/api/movies").json()) > 0
