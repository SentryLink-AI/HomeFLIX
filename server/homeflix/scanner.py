"""Library scanner: walk media roots, ffprobe new/changed files, group them into
items, and fetch TMDB metadata for items that don't have it yet.

The scanner only reads the media roots. It never writes, renames or deletes there.
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import db
from .config import Config, MediaRoot, RootType, load_tmdb_credentials
from .images import ensure_image
from .naming import ParsedName, is_video, parse_media_path, sidecar_subtitles, sort_title
from .probe import MediaInfo, ProbeError, probe_file
from .tmdb import TmdbClient, TmdbError, top_cast

log = logging.getLogger(__name__)

TEXT_SUB_EXT_CODEC = {".srt": "subrip", ".vtt": "webvtt", ".ass": "ass", ".ssa": "ssa"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ts_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds")


@dataclass
class ScanStatus:
    state: str = "idle"  # idle | running
    phase: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    files_seen: int = 0
    files_probed: int = 0
    files_new: int = 0
    files_missing: int = 0
    files_pending: int = 0  # still being copied; picked up by a follow-up scan
    items_matched: int = 0
    unreadable: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    duration_s: float | None = None

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Found:
    path: Path
    root: MediaRoot
    size: int
    mtime: float
    siblings: list[Path]


class Scanner:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.status = ScanStatus()
        self._lock = threading.Lock()
        self._pending: set[str] = set()
        self._retry: threading.Timer | None = None

    # ------------------------------------------------------------------ API

    def start(self, refresh_metadata: bool = False) -> bool:
        """Start a scan in a background thread. False if one is already running."""
        if not self._lock.acquire(blocking=False):
            return False
        t = threading.Thread(target=self._run_locked, args=(refresh_metadata,), name="scanner", daemon=True)
        t.start()
        return True

    def run(self, refresh_metadata: bool = False) -> ScanStatus:
        """Run a scan in the calling thread (used by tests and the CLI)."""
        with self._lock:
            self._run(refresh_metadata)
        return self.status

    def _run_locked(self, refresh_metadata: bool) -> None:
        try:
            self._run(refresh_metadata)
        finally:
            self._lock.release()
        self._schedule_retry()

    def _schedule_retry(self) -> None:
        """Files that were still being copied get scanned again once they have settled."""
        if not self._pending or (self._retry and self._retry.is_alive()):
            return
        delay = max(10, self.cfg.scan.settle_seconds) + 5
        log.info("%d file(s) still being copied; scanning again in %ds", len(self._pending), delay)
        self._retry = threading.Timer(delay, self.start)
        self._retry.daemon = True
        self._retry.start()

    # -------------------------------------------------------------- the scan

    def _run(self, refresh_metadata: bool) -> None:
        t0 = time.monotonic()
        self.status = ScanStatus(state="running", started_at=now_iso())
        self._pending = set()
        try:
            self.status.phase = "discovering"
            found, reachable_roots = self._discover()
            self.status.files_seen = len(found)
            self.status.phase = "probing"
            self._index_files(found, reachable_roots)
            if self.cfg.tmdb.enabled:
                self.status.phase = "metadata"
                self._fetch_metadata(refresh_metadata)
        except Exception as e:  # keep the server alive; report the error
            log.exception("scan failed")
            self.status.errors.append(f"{type(e).__name__}: {e}")
        finally:
            self.status.state = "idle"
            self.status.phase = "done"
            self.status.finished_at = now_iso()
            self.status.duration_s = round(time.monotonic() - t0, 1)
            log.info("scan finished in %.1fs: %s", self.status.duration_s,
                     {k: v for k, v in self.status.as_dict().items() if k in ("files_seen", "files_probed", "files_new", "files_missing", "files_pending", "items_matched")})

    def _discover(self) -> tuple[list[Found], list[Path]]:
        found: list[Found] = []
        reachable: list[Path] = []
        for root in self.cfg.media_roots:
            base = Path(root.path)
            if not base.is_dir():
                msg = f"media root not reachable: {base}"
                log.warning(msg)
                self.status.errors.append(msg)
                continue
            reachable.append(base)

            def onerror(err: OSError) -> None:
                self.status.unreadable.append({"path": str(err.filename), "error": err.strerror or str(err)})
                log.warning("cannot read %s: %s", err.filename, err.strerror)

            for dirpath, dirnames, filenames in os.walk(base, onerror=onerror):
                dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and d.lower() not in ("$recycle.bin", "system volume information"))
                dpath = Path(dirpath)
                siblings = [dpath / f for f in filenames]
                for sub in ("Subs", "Subtitles", "subs"):
                    sd = dpath / sub
                    if sub in dirnames or sd.is_dir():
                        try:
                            siblings += [sd / f for f in os.listdir(sd)]
                        except OSError:
                            pass
                for name in sorted(filenames):
                    p = dpath / name
                    if not is_video(p):
                        continue
                    try:
                        st = p.stat()
                    except OSError as e:
                        self.status.unreadable.append({"path": str(p), "error": e.strerror or str(e)})
                        log.warning("unreadable file %s: %s", p, e.strerror or e)
                        continue
                    if self._still_copying(st.st_mtime):
                        self._pending.add(str(p))
                        continue
                    found.append(Found(p, root, st.st_size, st.st_mtime, siblings))
        self.status.files_pending = len(self._pending)
        return found, reachable

    def _index_files(self, found: list[Found], reachable_roots: list[Path]) -> None:
        with db.connect(self.cfg.db_path) as conn:
            existing = {r["path"]: r for r in conn.execute("SELECT id, path, size, mtime, probe_ok, item_id FROM files")}
            to_probe = [f for f in found if not (
                (row := existing.get(str(f.path))) and row["size"] == f.size
                and abs(row["mtime"] - f.mtime) < 1e-3 and row["probe_ok"]
            )]

        probed: dict[str, MediaInfo | Exception] = {}
        unsettled: set[str] = set()
        if to_probe:
            with ThreadPoolExecutor(max_workers=max(1, self.cfg.scan.probe_workers)) as pool:
                for f, result in zip(to_probe, pool.map(self._safe_probe, to_probe)):
                    if result is None:  # changed since discovery: still being copied
                        unsettled.add(str(f.path))
                        continue
                    probed[str(f.path)] = result
                    self.status.files_probed += 1
        if unsettled:
            self._pending |= unsettled
            self.status.files_pending = len(self._pending)
            found = [f for f in found if str(f.path) not in unsettled]

        seen: set[str] = set()
        with db.connect(self.cfg.db_path) as conn:
            for f in found:
                key = str(f.path)
                seen.add(key)
                row = existing.get(key)
                if key in probed:
                    file_id = self._upsert_file(conn, f, probed[key], row)
                    if row is None:
                        self.status.files_new += 1
                else:
                    file_id = row["id"]
                    conn.execute("UPDATE files SET present = 1 WHERE id = ?", (file_id,))
                info_row = conn.execute("SELECT probe_json, item_id FROM files WHERE id = ?", (file_id,)).fetchone()
                media = MediaInfo.model_validate_json(info_row["probe_json"]) if info_row["probe_json"] else None
                self._sync_subtitles(conn, file_id, f, media)
                if info_row["item_id"] is None or key in probed:
                    self._assign_item(conn, file_id, f)
            # Files under a reachable root that weren't seen are gone (moved/deleted
            # by the user). Mark them missing but keep rows so progress survives.
            for path, row in existing.items():
                if path in seen or path in self._pending:
                    continue
                if any(_is_under(Path(path), r) for r in reachable_roots):
                    conn.execute("UPDATE files SET present = 0 WHERE id = ?", (row["id"],))
                    self.status.files_missing += 1

    def _still_copying(self, mtime: float) -> bool:
        return time.time() - mtime < self.cfg.scan.settle_seconds

    def _safe_probe(self, f: Found) -> MediaInfo | Exception | None:
        """Probe one file. None means it changed since discovery (still being copied)."""
        try:
            st = f.path.stat()
            if st.st_size != f.size or st.st_mtime != f.mtime or self._still_copying(st.st_mtime):
                return None
            return probe_file(f.path, self.cfg.ffprobe)
        except (ProbeError, OSError) as e:
            log.warning("probe failed for %s: %s", f.path, e)
            return e

    def _upsert_file(self, conn: sqlite3.Connection, f: Found, result: MediaInfo | Exception, row) -> int:
        now = now_iso()
        ok = isinstance(result, MediaInfo)
        values = {
            "size": f.size, "mtime": f.mtime, "present": 1, "probe_ok": int(ok),
            "probe_error": None if ok else str(result)[:500],
            "probe_json": result.model_dump_json() if ok else None,
            "container": result.container if ok else None,
            "vcodec": result.video.codec if ok and result.video else None,
            "width": result.video.width if ok and result.video else None,
            "height": result.video.height if ok and result.video else None,
            "duration_s": result.duration_s if ok else None,
            "bitrate": result.bitrate if ok else None,
            "updated_at": now,
        }
        if not ok:
            self.status.unreadable.append({"path": str(f.path), "error": str(result)[:300]})
        if row is None:
            cols = ["path", "added_at", *values]
            # First sighting: use the file's mtime so "Recently Added" is meaningful on the first scan.
            params = [str(f.path), min(now, ts_iso(f.mtime)), *values.values()]
            cur = conn.execute(f"INSERT INTO files ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", params)
            return int(cur.lastrowid)
        sets = ", ".join(f"{k} = ?" for k in values)
        conn.execute(f"UPDATE files SET {sets} WHERE id = ?", [*values.values(), row["id"]])
        return int(row["id"])

    def _sync_subtitles(self, conn: sqlite3.Connection, file_id: int, f: Found, media: MediaInfo | None) -> None:
        wanted: list[tuple] = []
        for sub_path, lang, forced in sidecar_subtitles(f.path, f.siblings):
            codec = TEXT_SUB_EXT_CODEC.get(sub_path.suffix.lower(), "subrip")
            wanted.append(("sidecar", str(sub_path), -1, codec, lang, None, int(forced), 0, 0))
        for s in (media.subtitles if media else []):
            wanted.append(("embedded", "", s.index, s.codec, s.language, s.title, int(s.forced), int(s.default), int(s.is_image)))
        keys = {(w[0], w[1], w[2]) for w in wanted}
        for r in conn.execute("SELECT id, source, path, stream_index FROM subtitles WHERE file_id = ?", (file_id,)).fetchall():
            if (r["source"], r["path"], r["stream_index"]) not in keys:
                conn.execute("DELETE FROM subtitles WHERE id = ?", (r["id"],))
        for w in wanted:
            conn.execute(
                """INSERT INTO subtitles (file_id, source, path, stream_index, codec, language, title, forced, is_default, is_image)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT (file_id, source, path, stream_index) DO UPDATE SET
                     codec=excluded.codec, language=excluded.language, title=excluded.title,
                     forced=excluded.forced, is_default=excluded.is_default, is_image=excluded.is_image""",
                (file_id, *w),
            )

    # ---------------------------------------------------------- item grouping

    def _assign_item(self, conn: sqlite3.Connection, file_id: int, f: Found) -> None:
        root = Path(f.root.path)
        parsed = parse_media_path(f.path, root, f.root.type)
        if parsed is None:
            # No usable title: create a placeholder movie from the file name for manual matching.
            parsed = ParsedName(kind="movie", title=f.path.stem)
        if parsed.kind == "movie":
            item_id = self._get_or_create(conn, "movie", parsed.match_key, parsed.title, parsed.year)
        else:
            show_id = self._get_or_create(conn, "show", parsed.match_key, parsed.title, parsed.year)
            item_id = self._get_or_create(
                conn, "episode", parsed.episode_key, parsed.episode_title or f"Episode {parsed.episode}",
                None, parent_id=show_id, season=parsed.season, episode=parsed.episode,
            )
        conn.execute("UPDATE files SET item_id = ? WHERE id = ?", (item_id, file_id))

    @staticmethod
    def _get_or_create(conn, kind, match_key, title, year, parent_id=None, season=None, episode=None) -> int:
        row = conn.execute("SELECT id FROM items WHERE kind = ? AND match_key = ?", (kind, match_key)).fetchone()
        if row:
            return int(row["id"])
        # A key that was merged into another item (same TMDB id) goes to that item.
        alias = conn.execute("SELECT item_id FROM items_alias WHERE kind = ? AND match_key = ?", (kind, match_key)).fetchone()
        if alias:
            return int(alias["item_id"])
        cur = conn.execute(
            """INSERT INTO items (kind, parent_id, match_key, title, sort_title, year, season, episode, added_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (kind, parent_id, match_key, title, sort_title(title), year, season, episode, now_iso()),
        )
        return int(cur.lastrowid)

    # ----------------------------------------------------------- metadata

    def _fetch_metadata(self, refresh: bool) -> None:
        creds = load_tmdb_credentials(self.cfg.tmdb)
        if not creds.usable:
            self.status.errors.append("TMDB credentials not configured; skipping metadata")
            return
        image_dir = self.cfg.image_dir
        with TmdbClient(creds, self.cfg.tmdb.language) as client, db.connect(self.cfg.db_path) as conn:
            where = "" if refresh else "AND metadata_at IS NULL"
            items = conn.execute(f"SELECT * FROM items WHERE kind IN ('movie','show') {where} ORDER BY id").fetchall()
            for it in items:
                try:
                    if it["kind"] == "movie":
                        self._match_movie(conn, client, it, image_dir)
                    else:
                        self._match_show(conn, client, it, image_dir)
                    conn.commit()
                except TmdbError as e:
                    self.status.errors.append(f"{it['title']}: {e}")
                    if "credentials" in str(e):
                        return
            # Episodes still lacking metadata whose show is matched (new episodes of known shows).
            shows = conn.execute(
                """SELECT DISTINCT s.* FROM items s JOIN items e ON e.parent_id = s.id
                   WHERE s.kind = 'show' AND s.matched = 1 AND e.metadata_at IS NULL"""
            ).fetchall()
            for s in shows:
                try:
                    self._episode_metadata(conn, client, s, image_dir)
                    conn.commit()
                except TmdbError as e:
                    self.status.errors.append(f"{s['title']} episodes: {e}")

    def _match_movie(self, conn, client: TmdbClient, it, image_dir: Path) -> None:
        tmdb_id = it["tmdb_id"] if it["tmdb_locked"] else None
        if tmdb_id is None:
            hit = client.search_movie(it["title"], it["year"])
            if hit is None and ":" in it["title"]:
                hit = client.search_movie(it["title"].split(":")[0], it["year"])
            if hit is None:
                conn.execute("UPDATE items SET matched = 0, metadata_at = ? WHERE id = ?", (now_iso(), it["id"]))
                return
            tmdb_id = hit["id"]
        target = self._merge_into_existing(conn, it["id"], "movie", tmdb_id)
        d = client.movie(tmdb_id)
        self._store_details(conn, target, client, image_dir, tmdb_id,
                            title=d.get("title") or it["title"], year=_year(d.get("release_date")),
                            overview=d.get("overview"), tagline=d.get("tagline"), runtime=d.get("runtime"),
                            rating=d.get("vote_average"), release_date=d.get("release_date"),
                            genres=[g["name"] for g in d.get("genres") or []],
                            cast=top_cast(d.get("credits")), poster=d.get("poster_path"), backdrop=d.get("backdrop_path"))

    def _match_show(self, conn, client: TmdbClient, it, image_dir: Path) -> None:
        tmdb_id = it["tmdb_id"] if it["tmdb_locked"] else None
        if tmdb_id is None:
            hit = client.search_tv(it["title"], it["year"])
            if hit is None:
                conn.execute("UPDATE items SET matched = 0, metadata_at = ? WHERE id = ?", (now_iso(), it["id"]))
                return
            tmdb_id = hit["id"]
        target = self._merge_into_existing(conn, it["id"], "show", tmdb_id)
        d = client.tv(tmdb_id)
        runtimes = d.get("episode_run_time") or []
        self._store_details(conn, target, client, image_dir, tmdb_id,
                            title=d.get("name") or it["title"], year=_year(d.get("first_air_date")),
                            overview=d.get("overview"), tagline=d.get("tagline"),
                            runtime=runtimes[0] if runtimes else None, rating=d.get("vote_average"),
                            release_date=d.get("first_air_date"), genres=[g["name"] for g in d.get("genres") or []],
                            cast=top_cast(d.get("credits")), poster=d.get("poster_path"), backdrop=d.get("backdrop_path"))
        show = conn.execute("SELECT * FROM items WHERE id = ?", (target,)).fetchone()
        self._episode_metadata(conn, client, show, image_dir)

    def _episode_metadata(self, conn, client: TmdbClient, show, image_dir: Path) -> None:
        seasons = [r["season"] for r in conn.execute(
            "SELECT DISTINCT season FROM items WHERE parent_id = ? AND kind = 'episode'", (show["id"],))]
        for season in seasons:
            try:
                data = client.season(show["tmdb_id"], season)
            except TmdbError as e:
                log.info("no TMDB season %s for %s: %s", season, show["title"], e)
                continue
            by_number = {e.get("episode_number"): e for e in data.get("episodes") or []}
            for ep in conn.execute("SELECT * FROM items WHERE parent_id = ? AND season = ?", (show["id"], season)).fetchall():
                e = by_number.get(ep["episode"])
                if e is None:
                    conn.execute("UPDATE items SET metadata_at = ? WHERE id = ?", (now_iso(), ep["id"]))
                    continue
                still = ensure_image(client, image_dir, "still", e.get("still_path"))
                conn.execute(
                    """UPDATE items SET title = ?, sort_title = ?, overview = ?, runtime_min = ?, rating = ?,
                       release_date = ?, still = ?, tmdb_id = ?, matched = 1, metadata_at = ? WHERE id = ?""",
                    (e.get("name") or ep["title"], sort_title(e.get("name") or ep["title"]), e.get("overview"),
                     e.get("runtime"), e.get("vote_average"), e.get("air_date"), still, e.get("id"), now_iso(), ep["id"]),
                )

    def _store_details(self, conn, item_id: int, client: TmdbClient, image_dir: Path, tmdb_id: int, *, title, year,
                       overview, tagline, runtime, rating, release_date, genres, cast, poster, backdrop) -> None:
        for c in cast:
            c["photo"] = ensure_image(client, image_dir, "person", c.pop("profile_path", None))
        conn.execute(
            """UPDATE items SET tmdb_id = ?, matched = 1, title = ?, sort_title = ?, year = COALESCE(?, year),
               overview = ?, tagline = ?, runtime_min = ?, rating = ?, release_date = ?, genres = ?, cast_json = ?,
               poster = ?, backdrop = ?, metadata_at = ? WHERE id = ?""",
            (tmdb_id, title, sort_title(title), year, overview, tagline or None, runtime, rating, release_date,
             db.jdumps(genres), db.jdumps(cast), ensure_image(client, image_dir, "poster", poster),
             ensure_image(client, image_dir, "backdrop", backdrop), now_iso(), item_id),
        )
        self.status.items_matched += 1

    def _merge_into_existing(self, conn, item_id: int, kind: str, tmdb_id: int) -> int:
        """If another item already has this TMDB id, move our files/episodes there.

        Returns the id of the surviving item. This is how two versions of a
        movie (e.g. x265 and x264 releases) end up as one title.
        """
        other = conn.execute(
            "SELECT id FROM items WHERE kind = ? AND tmdb_id = ? AND id != ? AND matched = 1",
            (kind, tmdb_id, item_id),
        ).fetchone()
        if other is None:
            conn.execute("UPDATE items SET tmdb_id = ? WHERE id = ?", (tmdb_id, item_id))
            return item_id
        keep = int(other["id"])
        if kind == "movie":
            conn.execute("UPDATE files SET item_id = ? WHERE item_id = ?", (keep, item_id))
            _move_progress(conn, item_id, keep)
        else:
            for ep in conn.execute("SELECT * FROM items WHERE parent_id = ?", (item_id,)).fetchall():
                twin = conn.execute(
                    "SELECT id FROM items WHERE parent_id = ? AND season = ? AND episode = ?",
                    (keep, ep["season"], ep["episode"]),
                ).fetchone()
                if twin:
                    conn.execute("UPDATE files SET item_id = ? WHERE item_id = ?", (twin["id"], ep["id"]))
                    _move_progress(conn, ep["id"], twin["id"])
                    conn.execute("DELETE FROM items WHERE id = ?", (ep["id"],))
                    conn.execute("INSERT OR IGNORE INTO items_alias (kind, match_key, item_id) VALUES ('episode', ?, ?)",
                                 (ep["match_key"], twin["id"]))
                else:
                    conn.execute("UPDATE items SET parent_id = ? WHERE id = ?", (keep, ep["id"]))
        # Remember the merged key so future scans of these files land on `keep`.
        old_key = conn.execute("SELECT match_key FROM items WHERE id = ?", (item_id,)).fetchone()["match_key"]
        conn.execute("DELETE FROM items WHERE id = ?", (item_id,))
        conn.execute(
            "INSERT OR IGNORE INTO items_alias (kind, match_key, item_id) VALUES (?, ?, ?)", (kind, old_key, keep)
        )
        return keep

    # ------------------------------------------------------- manual override

    def set_tmdb_override(self, item_id: int, tmdb_id: int) -> dict:
        """Pin an item to a TMDB id and fetch its metadata now."""
        creds = load_tmdb_credentials(self.cfg.tmdb)
        with TmdbClient(creds, self.cfg.tmdb.language) as client, db.connect(self.cfg.db_path) as conn:
            it = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
            if it is None or it["kind"] not in ("movie", "show"):
                raise KeyError(item_id)
            conn.execute("UPDATE items SET tmdb_id = ?, tmdb_locked = 1 WHERE id = ?", (tmdb_id, item_id))
            it = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
            if it["kind"] == "movie":
                self._match_movie(conn, client, it, self.cfg.image_dir)
            else:
                self._match_show(conn, client, it, self.cfg.image_dir)
            row = conn.execute(
                "SELECT id, title, year, tmdb_id, matched FROM items WHERE kind = ? AND tmdb_id = ?", (it["kind"], tmdb_id)
            ).fetchone()
            return dict(row)


def _move_progress(conn, src: int, dst: int) -> None:
    if conn.execute("SELECT 1 FROM progress WHERE item_id = ?", (dst,)).fetchone():
        conn.execute("DELETE FROM progress WHERE item_id = ?", (src,))
    else:
        conn.execute("UPDATE progress SET item_id = ? WHERE item_id = ?", (dst, src))


def _is_under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _year(date: str | None) -> int | None:
    try:
        return int((date or "")[:4]) or None
    except ValueError:
        return None
