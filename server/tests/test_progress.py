"""Watch progress: 90% rule, sticky watched flag, continue watching, next up."""
import pytest


def _item(client, kind: str, title_part: str) -> dict:
    items = client.get("/api/movies" if kind == "movie" else "/api/shows").json()
    return next(i for i in items if title_part.lower() in i["title"].lower())


def _episodes(client, show_id: int) -> list[dict]:
    return client.get(f"/api/shows/{show_id}/seasons/1").json()["episodes"]


def test_default_progress_is_empty(client):
    m = _item(client, "movie", "inception")
    p = client.get(f"/api/progress/{m['id']}").json()
    assert p["position_s"] == 0 and p["watched"] is False


@pytest.mark.parametrize("pos, watched", [(0, False), (600, False), (5399, False), (5400, True), (5999, True), (6000, True)])
def test_watched_threshold(client, pos, watched):
    m = _item(client, "movie", "inception")
    r = client.post("/api/progress", json={"item_id": m["id"], "position_s": pos, "duration_s": 6000})
    assert r.status_code == 200
    assert r.json()["watched"] is watched


def test_watched_is_sticky_but_can_be_cleared(client):
    m = _item(client, "movie", "inception")
    client.post("/api/progress", json={"item_id": m["id"], "position_s": 5900, "duration_s": 6000})
    # Rewatching from the start keeps it watched
    r = client.post("/api/progress", json={"item_id": m["id"], "position_s": 100, "duration_s": 6000}).json()
    assert r["watched"] is True and r["position_s"] == 100
    # Explicit "mark unwatched"
    r = client.post("/api/progress", json={"item_id": m["id"], "position_s": 5900, "duration_s": 6000, "watched": False}).json()
    assert r["watched"] is False and r["position_s"] == 0


def test_position_clamped_to_duration(client):
    m = _item(client, "movie", "inception")
    r = client.post("/api/progress", json={"item_id": m["id"], "position_s": 9000, "duration_s": 6000}).json()
    assert r["position_s"] == 6000


@pytest.mark.parametrize("body, code", [
    ({"item_id": 99999, "position_s": 1, "duration_s": 2}, 404),
    ({"item_id": 1, "position_s": -1, "duration_s": 2}, 422),
])
def test_bad_reports(client, body, code):
    assert client.post("/api/progress", json=body).status_code == code


def test_show_level_progress_rejected(client):
    s = _item(client, "show", "moving")
    assert client.post("/api/progress", json={"item_id": s["id"], "position_s": 1, "duration_s": 2}).status_code == 422


def test_continue_watching_and_resume(client, onn):
    m = _item(client, "movie", "inception")
    client.post("/api/progress", json={"item_id": m["id"], "position_s": 1200, "duration_s": 6000})
    rows = {r["id"]: r for r in client.get("/api/home").json()["rows"]}
    assert m["id"] in [i["id"] for i in rows["continue"]["items"]]
    # Playback resumes from saved position when no start is given
    play = client.post(f"/api/playback/item/{m['id']}", json={"profile": onn.model_dump()}).json()
    assert play["start_position_s"] == 1200
    # ...and from 0 once watched
    client.post("/api/progress", json={"item_id": m["id"], "position_s": 5800, "duration_s": 6000})
    play = client.post(f"/api/playback/item/{m['id']}", json={"profile": onn.model_dump()}).json()
    assert play["start_position_s"] == 0
    rows = {r["id"]: r for r in client.get("/api/home").json()["rows"]}
    assert "continue" not in rows or m["id"] not in [i["id"] for i in rows["continue"]["items"]]


def test_next_episode_up_next(client):
    show = _item(client, "show", "moving")
    e1, e2 = _episodes(client, show["id"])[:2]
    client.post("/api/progress", json={"item_id": e1["id"], "position_s": 2900, "duration_s": 3000})
    cont = next(r for r in client.get("/api/home").json()["rows"] if r["id"] == "continue")["items"]
    assert cont[0]["id"] == e2["id"] and cont[0]["up_next"] is True
    details = client.get(f"/api/items/{show['id']}").json()
    assert details["next_up"]["id"] == e2["id"]
    assert details["seasons"][0]["watched_count"] == 1
