"""Read-side queries that build the JSON the TV app consumes."""
from __future__ import annotations

import sqlite3
from collections import Counter
from typing import Any

from . import db
from .naming import normalize
from .probe import MediaInfo

WATCHED_FRACTION = 0.90
MIN_RESUME_S = 30.0

# Items that have at least one playable file (directly, or via an episode).
VISIBLE_MOVIE = "EXISTS (SELECT 1 FROM files f WHERE f.item_id = i.id AND f.present = 1 AND f.probe_ok = 1)"
VISIBLE_SHOW = """EXISTS (SELECT 1 FROM items e JOIN files f ON f.item_id = e.id
                  WHERE e.parent_id = i.id AND f.present = 1 AND f.probe_ok = 1)"""
VISIBLE = f"((i.kind = 'movie' AND {VISIBLE_MOVIE}) OR (i.kind = 'show' AND {VISIBLE_SHOW}))"
# Newest file under an item (for "Recently Added").
LATEST_FILE = """COALESCE(
    (SELECT MAX(f.added_at) FROM files f WHERE f.item_id = i.id AND f.present = 1),
    (SELECT MAX(f.added_at) FROM items e JOIN files f ON f.item_id = e.id WHERE e.parent_id = i.id AND f.present = 1))"""


def image_url(name: str | None) -> str | None:
    return f"/api/images/{name}" if name else None


def _progress(conn: sqlite3.Connection, item_ids: list[int]) -> dict[int, dict]:
    if not item_ids:
        return {}
    q = f"SELECT * FROM progress WHERE item_id IN ({','.join('?' * len(item_ids))})"
    return {r["item_id"]: progress_json(r) for r in conn.execute(q, item_ids)}


def progress_json(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    return {
        "position_s": r["position_s"],
        "duration_s": r["duration_s"],
        "watched": bool(r["watched"]),
        "percent": round(100 * r["position_s"] / r["duration_s"], 1) if r["duration_s"] else 0.0,
        "updated_at": r["updated_at"],
    }


def summary(r: sqlite3.Row, progress: dict | None = None, added_at: str | None = None) -> dict[str, Any]:
    """Compact card data for rows and grids."""
    out = {
        "id": r["id"],
        "kind": r["kind"],
        "title": r["title"],
        "year": r["year"],
        "poster": image_url(r["poster"]),
        "backdrop": image_url(r["backdrop"]),
        "rating": round(r["rating"], 1) if r["rating"] else None,
        "genres": db.jloads(r["genres"], []),
        "overview": r["overview"],
        "matched": bool(r["matched"]),
        "progress": progress,
    }
    if added_at:
        out["added_at"] = added_at
    if r["kind"] == "episode":
        out.update(season=r["season"], episode=r["episode"], still=image_url(r["still"]), show_id=r["parent_id"])
    return out


def _rows_with_progress(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict]:
    prog = _progress(conn, [r["id"] for r in rows])
    return [summary(r, prog.get(r["id"]), r["added"] if "added" in r.keys() else None) for r in rows]


def list_items(conn: sqlite3.Connection, kind: str, genre: str | None = None) -> list[dict]:
    rows = conn.execute(
        f"SELECT i.*, {LATEST_FILE} AS added FROM items i WHERE i.kind = ? AND {VISIBLE} ORDER BY i.sort_title", (kind,)
    ).fetchall()
    out = _rows_with_progress(conn, rows)
    if genre:
        out = [o for o in out if genre in o["genres"]]
    return out


def continue_watching(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    """In-progress items, plus the next episode after a finished one."""
    rows = conn.execute(
        """SELECT p.*, i.kind, i.parent_id, i.season, i.episode FROM progress p JOIN items i ON i.id = p.item_id
           ORDER BY p.updated_at DESC LIMIT 200"""
    ).fetchall()
    out: list[dict] = []
    seen_shows: set[int] = set()
    for p in rows:
        if len(out) >= limit:
            break
        if p["kind"] == "episode":
            if p["parent_id"] in seen_shows:
                continue  # only the most recent activity per show
            seen_shows.add(p["parent_id"])
            if p["watched"]:
                nxt = next_episode(conn, p["parent_id"], p["season"], p["episode"])
                if nxt is not None:
                    out.append(_episode_card(conn, nxt, up_next=True))
                continue
        if p["watched"] or p["position_s"] < MIN_RESUME_S:
            continue
        item = conn.execute(f"SELECT i.* FROM items i WHERE i.id = ?", (p["item_id"],)).fetchone()
        if item is None or not _has_file(conn, item["id"]):
            continue
        out.append(_episode_card(conn, item) if item["kind"] == "episode" else summary(item, progress_json(p)))
    return out


def _has_file(conn, item_id: int) -> bool:
    return conn.execute("SELECT 1 FROM files WHERE item_id = ? AND present = 1 AND probe_ok = 1", (item_id,)).fetchone() is not None


def _episode_card(conn: sqlite3.Connection, ep: sqlite3.Row, up_next: bool = False) -> dict:
    show = conn.execute("SELECT * FROM items WHERE id = ?", (ep["parent_id"],)).fetchone()
    card = summary(ep, _progress(conn, [ep["id"]]).get(ep["id"]))
    card.update(
        show_title=show["title"] if show else None,
        poster=image_url(show["poster"]) if show else None,
        backdrop=image_url(show["backdrop"]) if show else None,
        up_next=up_next,
    )
    return card


def next_episode(conn: sqlite3.Connection, show_id: int, season: int, episode: int) -> sqlite3.Row | None:
    return conn.execute(
        f"""SELECT i.* FROM items i WHERE i.parent_id = ? AND i.kind = 'episode' AND {VISIBLE_MOVIE}
            AND (i.season > ? OR (i.season = ? AND i.episode > ?))
            ORDER BY i.season, i.episode LIMIT 1""",
        (show_id, season, season, episode),
    ).fetchone()


def home(conn: sqlite3.Connection, max_genre_rows: int = 6) -> dict:
    movies = list_items(conn, "movie")
    shows = list_items(conn, "show")
    recent = sorted(movies + shows, key=lambda x: x.get("added_at") or "", reverse=True)[:20]
    rows: list[dict] = []
    cw = continue_watching(conn)
    if cw:
        rows.append({"id": "continue", "title": "Continue Watching", "items": cw})
    if recent:
        rows.append({"id": "recent", "title": "Recently Added", "items": recent})
    if movies:
        rows.append({"id": "movies", "title": "Movies", "items": movies})
    if shows:
        rows.append({"id": "shows", "title": "TV Shows", "items": shows})
    counts = Counter(g for x in movies + shows for g in x["genres"])
    min_items = 2 if len(movies) + len(shows) < 100 else 5
    for genre, n in counts.most_common():
        if len([r for r in rows if r["id"].startswith("genre:")]) >= max_genre_rows or n < min_items:
            break
        items = [x for x in movies + shows if genre in x["genres"]]
        rows.append({"id": f"genre:{genre}", "title": genre, "items": items})
    hero = next((x for x in recent if x.get("backdrop")), None)
    return {"hero": hero, "rows": rows}


# --------------------------------------------------------------------- details


def _version_label(media: MediaInfo) -> str:
    v = media.video
    parts = []
    if v:
        # Classify by width: letterboxed 1920x800 is still "1080p".
        res = ("4K" if v.width >= 3200 else "1440p" if v.width >= 2400 else "1080p" if v.width >= 1700
               else "720p" if v.width >= 1200 else f"{v.height}p")
        codec = {"h264": "H.264", "hevc": "HEVC", "av1": "AV1", "vp9": "VP9"}.get(v.codec, v.codec.upper())
        parts.append(f"{res} {codec}" + (f" {v.bit_depth}-bit" if v.bit_depth > 8 else ""))
        if v.hdr != "sdr":
            parts.append({"hdr10": "HDR10", "hlg": "HLG", "dolby_vision": "Dolby Vision"}[v.hdr])
    if media.audio:
        a = next((x for x in media.audio if x.default), media.audio[0])
        ch = {1: "1.0", 2: "2.0", 6: "5.1", 8: "7.1"}.get(a.channels, f"{a.channels}ch")
        parts.append(f"{a.codec.upper().replace('EAC3', 'E-AC3')} {ch}")
    return " · ".join(parts)


def file_versions(conn: sqlite3.Connection, item_id: int) -> list[dict]:
    out = []
    files = conn.execute(
        "SELECT * FROM files WHERE item_id = ? AND present = 1 AND probe_ok = 1 ORDER BY height DESC, bitrate DESC", (item_id,)
    ).fetchall()
    for f in files:
        media = MediaInfo.model_validate_json(f["probe_json"])
        subs = conn.execute("SELECT * FROM subtitles WHERE file_id = ? ORDER BY source DESC, id", (f["id"],)).fetchall()
        v = media.video
        out.append({
            "file_id": f["id"],
            "label": _version_label(media),
            "container": media.container,
            "size": f["size"],
            "duration_s": media.duration_s,
            "bitrate": media.bitrate,
            "video": v.model_dump(include={"codec", "profile", "width", "height", "fps", "bit_depth", "hdr"}) if v else None,
            "audio": [a.model_dump(include={"order", "codec", "profile", "channels", "layout", "language", "title", "default"}) for a in media.audio],
            "subtitles": [{
                "id": s["id"], "source": s["source"], "codec": s["codec"], "language": s["language"],
                "title": s["title"], "forced": bool(s["forced"]), "default": bool(s["is_default"]),
                "is_image": bool(s["is_image"]),
            } for s in subs],
        })
    return out


def item_details(conn: sqlite3.Connection, item_id: int) -> dict | None:
    it = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if it is None:
        return None
    prog = _progress(conn, [item_id]).get(item_id)
    d = summary(it, prog)
    d.update(
        tagline=it["tagline"],
        runtime_min=it["runtime_min"],
        release_date=it["release_date"],
        tmdb_id=it["tmdb_id"],
        cast=[{**c, "photo": image_url(c.get("photo"))} for c in db.jloads(it["cast_json"], [])][:10],
    )
    if it["kind"] in ("movie", "episode"):
        d["versions"] = file_versions(conn, item_id)
    if it["kind"] == "episode":
        show = conn.execute("SELECT * FROM items WHERE id = ?", (it["parent_id"],)).fetchone()
        d["show"] = summary(show) if show else None
        nxt = next_episode(conn, it["parent_id"], it["season"], it["episode"])
        d["next_episode_id"] = nxt["id"] if nxt else None
        if show and not d["backdrop"]:
            d["backdrop"] = image_url(show["backdrop"])
    if it["kind"] == "show":
        d["seasons"] = seasons(conn, item_id)
        d["next_up"] = show_next_up(conn, item_id)
    return d


def seasons(conn: sqlite3.Connection, show_id: int) -> list[dict]:
    rows = conn.execute(
        f"""SELECT i.season, COUNT(*) AS episodes,
                   SUM(CASE WHEN p.watched = 1 THEN 1 ELSE 0 END) AS watched
            FROM items i LEFT JOIN progress p ON p.item_id = i.id
            WHERE i.parent_id = ? AND i.kind = 'episode' AND {VISIBLE_MOVIE}
            GROUP BY i.season ORDER BY i.season""",
        (show_id,),
    ).fetchall()
    return [{"season": r["season"], "title": f"Season {r['season']}", "episode_count": r["episodes"],
             "watched_count": r["watched"] or 0} for r in rows]


def season_episodes(conn: sqlite3.Connection, show_id: int, season: int) -> list[dict]:
    rows = conn.execute(
        f"""SELECT i.* FROM items i WHERE i.parent_id = ? AND i.season = ? AND i.kind = 'episode' AND {VISIBLE_MOVIE}
            ORDER BY i.episode""",
        (show_id, season),
    ).fetchall()
    prog = _progress(conn, [r["id"] for r in rows])
    out = []
    for r in rows:
        card = summary(r, prog.get(r["id"]))
        card["runtime_min"] = r["runtime_min"]
        card["release_date"] = r["release_date"]
        dur = conn.execute("SELECT MAX(duration_s) AS d FROM files WHERE item_id = ? AND present = 1", (r["id"],)).fetchone()["d"]
        if not card["runtime_min"] and dur:
            card["runtime_min"] = round(dur / 60)
        out.append(card)
    return out


def show_next_up(conn: sqlite3.Connection, show_id: int) -> dict | None:
    """Episode to play from the show page: in-progress, else after the last watched, else S1E1."""
    last = conn.execute(
        """SELECT i.*, p.watched, p.position_s FROM progress p JOIN items i ON i.id = p.item_id
           WHERE i.parent_id = ? ORDER BY p.updated_at DESC LIMIT 1""",
        (show_id,),
    ).fetchone()
    if last is not None:
        if not last["watched"] and last["position_s"] >= MIN_RESUME_S:
            ep = last
        else:
            ep = next_episode(conn, show_id, last["season"], last["episode"]) or last
    else:
        ep = next_episode(conn, show_id, -1, -1)
    if ep is None:
        return None
    return summary(conn.execute("SELECT * FROM items WHERE id = ?", (ep["id"],)).fetchone(), _progress(conn, [ep["id"]]).get(ep["id"]))


def search(conn: sqlite3.Connection, q: str, limit: int = 50) -> list[dict]:
    """Match titles (and cast names) by normalized substring, titles first."""
    nq = normalize(q)
    if not nq:
        return []
    rows = conn.execute(f"SELECT i.* FROM items i WHERE i.kind IN ('movie','show') AND {VISIBLE}").fetchall()
    scored = []
    for r in rows:
        title = normalize(r["title"])
        if title.startswith(nq):
            score = 0
        elif nq in title:
            score = 1
        elif all(w in title for w in nq.split()):
            score = 2
        elif any(nq in normalize(c.get("name") or "") for c in db.jloads(r["cast_json"], [])):
            score = 3
        else:
            continue
        scored.append((score, r["sort_title"], r))
    scored.sort(key=lambda t: (t[0], t[1]))
    rows = [t[2] for t in scored[:limit]]
    prog = _progress(conn, [r["id"] for r in rows])
    return [summary(r, prog.get(r["id"])) for r in rows]


def unmatched(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        f"""SELECT i.*, (SELECT f.path FROM files f WHERE f.item_id = i.id
                         OR f.item_id IN (SELECT e.id FROM items e WHERE e.parent_id = i.id) LIMIT 1) AS sample_path
            FROM items i WHERE i.kind IN ('movie','show') AND i.matched = 0 AND {VISIBLE} ORDER BY i.sort_title"""
    ).fetchall()
    return [{"id": r["id"], "kind": r["kind"], "parsed_title": r["title"], "year": r["year"], "sample_path": r["sample_path"]} for r in rows]


def unreadable_files(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT id, path, probe_error FROM files WHERE present = 1 AND probe_ok = 0").fetchall()
    return [dict(r) for r in rows]
