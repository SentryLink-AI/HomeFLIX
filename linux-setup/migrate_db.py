"""Make a copy of a HomeFlix database with media paths rewritten for another machine.

Keeps item ids, so watch progress, TMDB matches and cached images carry over.
The source database is opened read-only; only the output file is written.

    python migrate_db.py SRC.sqlite3 OUT.sqlite3 --from "G:\\Movie" --to /mnt/media/Movie
"""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


def rewrite(path: str | None, src: str, dst: str) -> str | None:
    """Map one stored path from the old root to the new one (None/'' unchanged)."""
    if not path:
        return path
    norm = path.replace("\\", "/")
    s = src.replace("\\", "/").rstrip("/")
    if norm.lower() == s.lower() or norm.lower().startswith(s.lower() + "/"):
        return dst.rstrip("/") + norm[len(s):]
    return path


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("src")
    ap.add_argument("out")
    ap.add_argument("--from", dest="src_root", required=True)
    ap.add_argument("--to", dest="dst_root", required=True)
    a = ap.parse_args()

    out = Path(a.out)
    if out.exists():
        out.unlink()
    src = sqlite3.connect(f"file:{Path(a.src).as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(out)
    src.backup(dst)  # consistent snapshot even while the old server runs
    src.close()

    n = 0
    for table in ("files", "subtitles"):
        rows = dst.execute(f"SELECT id, path FROM {table}").fetchall()
        for row_id, path in rows:
            new = rewrite(path, a.src_root, a.dst_root)
            if new != path:
                dst.execute(f"UPDATE {table} SET path=? WHERE id=?", (new, row_id))
                n += 1
    # The copy script sets whole-second mtimes on the Nano; match them so the
    # scanner keeps the existing probe results instead of re-probing every file.
    dst.execute("UPDATE files SET mtime = CAST(mtime AS INTEGER)")
    dst.commit()
    dst.execute("VACUUM")
    dst.close()
    print(f"rewrote {n} paths -> {out}")


if __name__ == "__main__":
    main()
