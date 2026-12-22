"""HomeFlix Transfer: a small local dashboard for copying movies and series to a HomeFlix server
(Jetson Nano, Raspberry Pi or any Linux box) over SSH.

Runs on the Windows PC, serves a page on http://127.0.0.1:8770 (this PC only), and copies
files over SSH with the key set in Connection settings (default %USERPROFILE%\\.ssh\\homeflix).

Safety:
- Local files are only ever read. Nothing on the server is deleted or overwritten in place:
  each file goes to "<name>.part" and is renamed only once its size matches.
- Refuses to copy if the server's media drive isn't mounted (so nothing lands on the SD card)
  or if the drive doesn't have enough free space.
- The page needs a per-run token and a localhost Host header, so other websites can't drive it.

Standard library only (Python 3.10+). Start with:  pythonw homeflix_transfer.py
"""
from __future__ import annotations

import http.server
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import string
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass, field, fields
from pathlib import Path

PORT = 8770
APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / "HomeFlixTransfer"
CONFIG_FILE = APP_DIR / "config.json"
TOKEN_FILE = APP_DIR / "token"
LOG_FILE = APP_DIR / "log.txt"
UI_FILE = Path(__file__).with_name("ui.html")

MEDIA_EXT = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".m2ts", ".webm", ".wmv", ".mpg", ".mpeg",
             ".srt", ".ass", ".ssa", ".vtt", ".sub", ".idx", ".sup"}
CHUNK = 1024 * 1024
FREE_MARGIN = 1 * 1024**3  # keep 1 GB free on the drive
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

DEFAULT_CONFIG = {
    "host": "",                    # e.g. homeflix.local (mDNS name) or 192.168.1.50
    "last_ip": "",                 # last address that worked; used if the name can't be resolved
    "user": "",                    # Linux user on the server
    "key": str(Path.home() / ".ssh" / "homeflix"),
    "mount": "/mnt/media",         # the media drive's mount point (copies refuse if it isn't mounted)
    "remote_root": "/mnt/media/Media",  # the HomeFlix library folder on that drive
    "server_port": 8765,
    "share": "Media",              # Samba share name, shown in the help box
    "sources": [str(Path.home() / "Videos")],
    "auto_rescan": True,
}


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n"
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


# ---------------------------------------------------------------- config

class Config:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.data = dict(DEFAULT_CONFIG)
        if CONFIG_FILE.exists():
            try:
                self.data.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
            except (OSError, ValueError) as e:
                log(f"config unreadable, using defaults: {e}")

    def __getitem__(self, k):
        return self.data[k]

    def update(self, **kw) -> None:
        with self.lock:
            self.data.update(kw)
            APP_DIR.mkdir(parents=True, exist_ok=True)
            tmp = CONFIG_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(tmp, CONFIG_FILE)


cfg = Config()


# ---------------------------------------------------------------- server access

def ssh_exe() -> str:
    return shutil.which("ssh") or r"C:\Windows\System32\OpenSSH\ssh.exe"


def resolve_host() -> str:
    """IP of the server: try the configured name first, else the last address that worked."""
    host = cfg["host"]
    if not host:
        raise RuntimeError("Not set up yet: open Connection settings.")
    try:
        ip = socket.getaddrinfo(host, 22, socket.AF_INET)[0][4][0]
        if ip != cfg["last_ip"]:
            cfg.update(last_ip=ip)
        return ip
    except OSError:
        return cfg["last_ip"] or host


def ssh_cmd(remote: str, ip: str | None = None) -> list[str]:
    return [ssh_exe(), "-i", cfg["key"], "-o", "BatchMode=yes", "-o", "ConnectTimeout=6",
            "-o", f"HostKeyAlias=homeflix-{cfg['host']}", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ServerAliveInterval=15", "-o", "Compression=no",
            "-c", "aes128-gcm@openssh.com,chacha20-poly1305@openssh.com",
            f"{cfg['user']}@{ip or resolve_host()}", remote]


def ssh_run(remote: str, timeout: float = 20) -> subprocess.CompletedProcess:
    return subprocess.run(ssh_cmd(remote), capture_output=True, text=True, timeout=timeout,
                          creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)


def q(s: str) -> str:
    return shlex.quote(s)


def http_json(method: str, path: str, timeout: float = 4):
    url = f"http://{resolve_host()}:{cfg['server_port']}{path}"
    req = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode() or "null")


def safe_rel(rel: str) -> str:
    """Normalize a destination path under remote_root; refuse anything that could escape it."""
    rel = rel.replace("\\", "/").strip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"bad path: {rel!r}")
    bad = set('<>:"|?*')
    if any(c in bad or ord(c) < 32 for p in parts for c in p):
        raise ValueError(f"name not allowed on the NTFS drive: {rel!r}")
    return "/".join(parts)


class Remote:
    """Cached view of what's on the server."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.files: dict[str, int] = {}
        self.listed_at = 0.0
        self.status: dict = {}
        self.status_at = 0.0

    def refresh_files(self, max_age: float = 0) -> dict[str, int]:
        if time.time() - self.listed_at <= max_age:
            return self.files
        root = cfg["remote_root"]
        r = ssh_run(f"mountpoint -q {q(cfg['mount'])} || exit 3; mkdir -p {q(root)} && cd {q(root)} && "
                    r"find . -type f -printf '%s\t%P\n'", timeout=60)
        if r.returncode == 3:
            raise RuntimeError(f"The server's media drive isn't mounted at {cfg['mount']}.")
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or "Can't list files on the server.")
        files = {}
        for line in r.stdout.splitlines():
            size, _, rel = line.partition("\t")
            if rel:
                files[rel] = int(size)
        with self.lock:
            self.files, self.listed_at = files, time.time()
        return files

    def mark(self, rel: str, size: int | None) -> None:
        with self.lock:
            if size is None:
                self.files.pop(rel, None)
            else:
                self.files[rel] = size

    def refresh_status(self, max_age: float = 8) -> dict:
        if time.time() - self.status_at <= max_age:
            return self.status
        if not (cfg["host"] and cfg["user"]):
            return {"configured": False, "online": False, "error": "Not set up yet"}
        try:
            ip = resolve_host()
        except RuntimeError as e:
            return {"configured": False, "online": False, "error": str(e)}
        st: dict = {"configured": True, "host": cfg["host"], "ip": ip, "online": False, "drive": None, "server": None,
                    "scan": None, "error": None}
        try:
            r = ssh_run(f"df -B1 --output=size,avail {q(cfg['mount'])} | tail -1; "
                        f"mountpoint -q {q(cfg['mount'])} && echo MOUNTED || echo NOT_MOUNTED", timeout=12)
            if r.returncode == 0:
                st["online"] = True
                lines = r.stdout.split()
                mounted = "MOUNTED" in lines
                if mounted and len(lines) >= 2:
                    st["drive"] = {"mounted": True, "size": int(lines[0]), "free": int(lines[1])}
                else:
                    st["drive"] = {"mounted": False}
            else:
                st["error"] = (r.stderr.strip().splitlines() or ["SSH failed"])[-1]
        except subprocess.TimeoutExpired:
            st["error"] = "The server didn't answer (is it on?)"
        try:
            st["server"] = http_json("GET", "/api/health")
            st["scan"] = http_json("GET", "/api/scan/status")
        except Exception:
            pass
        with self.lock:
            self.status, self.status_at = st, time.time()
        return st


remote = Remote()


# ---------------------------------------------------------------- transfers

@dataclass
class Job:
    id: int
    rel: str                       # destination, relative to remote_root
    size: int
    src: str | None = None         # local file (None for browser uploads)
    mtime: float = 0.0
    state: str = "queued"          # queued, sending, done, skipped, failed, canceled
    done: int = 0
    error: str | None = None
    started: float | None = None
    finished: float | None = None
    resumed_from: int = 0
    _cancel: bool = field(default=False, repr=False)
    _proc: subprocess.Popen | None = field(default=None, repr=False)

    def public(self) -> dict:
        d = {f.name: getattr(self, f.name) for f in fields(self) if not f.name.startswith("_")}
        d["name"] = self.rel.rsplit("/", 1)[-1]
        elapsed = ((self.finished or time.time()) - self.started) if self.started else 0
        sent = self.done - self.resumed_from
        d["speed"] = sent / elapsed if elapsed > 0.5 else 0
        return d


class Transfers:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.jobs: list[Job] = []
        self.next_id = 1
        self.wake = threading.Event()
        self.batch_success = 0
        threading.Thread(target=self._worker, daemon=True).start()

    def add(self, rel: str, size: int, src: str | None = None, mtime: float = 0, state="queued") -> Job:
        with self.lock:
            j = Job(self.next_id, rel, size, src, mtime, state=state)
            self.next_id += 1
            self.jobs.append(j)
        self.wake.set()
        return j

    def active(self) -> bool:
        return any(j.state in ("queued", "sending") for j in self.jobs)

    def cancel(self, job_id: int | None) -> None:
        with self.lock:
            for j in self.jobs:
                if (job_id is None or j.id == job_id) and j.state in ("queued", "sending"):
                    j._cancel = True
                    if j.state == "queued":
                        j.state = "canceled"
                    if j._proc:
                        try:
                            j._proc.kill()
                        except OSError:
                            pass

    def clear_finished(self) -> None:
        with self.lock:
            self.jobs = [j for j in self.jobs if j.state in ("queued", "sending")]

    # -- worker: one file at a time (Wi-Fi doesn't get faster with parallel copies)
    def _worker(self) -> None:
        while True:
            self.wake.wait()
            self.wake.clear()
            while True:
                with self.lock:
                    job = next((j for j in self.jobs if j.state == "queued" and j.src), None)
                if not job:
                    break
                self._send_file(job)
            self._maybe_rescan()

    def _maybe_rescan(self) -> None:
        if self.batch_success and not self.active() and cfg["auto_rescan"]:
            self.batch_success = 0
            try:
                http_json("POST", "/api/scan")
                log("rescan requested")
            except Exception as e:
                log(f"rescan failed: {e}")
            remote.status_at = 0

    def _preflight(self, job: Job) -> tuple[str, int] | None:
        """Check mount, free space and what's already there. Returns (ip, resume_offset) or None if done."""
        ip = resolve_host()
        root, rel = cfg["remote_root"], job.rel
        dest = f"{root}/{rel}"
        r = subprocess.run(ssh_cmd(
            f"mountpoint -q {q(cfg['mount'])} || exit 3; "
            f"df -B1 --output=avail {q(cfg['mount'])} | tail -1; "
            f"stat -c %s {q(dest)} 2>/dev/null || echo -; stat -c %s {q(dest + '.part')} 2>/dev/null || echo -", ip),
            capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        if r.returncode == 3:
            raise RuntimeError("The server's media drive isn't mounted, so nothing was copied.")
        if r.returncode != 0:
            raise RuntimeError((r.stderr.strip().splitlines() or ["Can't reach the server"])[-1])
        free, have, part = (r.stdout.split() + ["-", "-", "-"])[:3]
        if have != "-" and int(have) == job.size:
            return None
        if have != "-":
            raise RuntimeError("A different file with this name is already on the server. Rename one of them.")
        offset = int(part) if part != "-" and job.src and 0 < int(part) < job.size else 0
        if int(free) - FREE_MARGIN < job.size - offset:
            raise RuntimeError(f"Not enough space on the server's drive ({int(free) / 1024**3:.1f} GB free).")
        return ip, offset

    def _send_file(self, job: Job) -> None:
        job.state, job.started, job.error = "sending", time.time(), None
        try:
            t0 = time.time()
            pre = self._preflight(job)
            if time.time() - t0 > 3:
                log(f"slow preflight ({time.time() - t0:.1f}s) for {job.rel}")
            if pre is None:
                job.state, job.done, job.finished = "skipped", job.size, time.time()
                remote.mark(job.rel, job.size)
                return
            ip, offset = pre
            if not os.path.isfile(job.src) or os.path.getsize(job.src) != job.size:
                raise RuntimeError("The file on this PC changed or disappeared.")
            with open(job.src, "rb") as f:
                f.seek(offset)
                job.done = job.resumed_from = offset
                self._stream(job, ip, f.read, append=offset > 0)
            if not job._cancel:
                self._finish(job, ip)
        except Exception as e:  # report every failure on the page, never crash the worker
            self._fail(job, e)

    def receive_upload(self, job: Job, read, length: int) -> None:
        """Browser drag-and-drop: stream the request body straight to the server."""
        job.state, job.started = "sending", time.time()
        try:
            pre = self._preflight(job)
            if pre is None:
                job.state, job.done, job.finished = "skipped", job.size, time.time()
                remaining = length
                while remaining > 0:  # drain the body so the browser gets a clean response
                    chunk = read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                return
            ip, _ = pre
            left = [length]

            def limited(n: int) -> bytes:
                if left[0] <= 0:
                    return b""
                b = read(min(n, left[0]))
                left[0] -= len(b)
                return b

            self._stream(job, ip, limited, append=False)
            if job.done != job.size:
                raise RuntimeError("The upload from the browser stopped early.")
            if not job._cancel:
                self._finish(job, ip)
        except Exception as e:
            self._fail(job, e)

    def _stream(self, job: Job, ip: str, read, append: bool) -> None:
        dest = f"{cfg['remote_root']}/{job.rel}"
        part = dest + ".part"
        redirect = ">>" if append else ">"
        # Read an exact byte count on the server instead of waiting for end-of-input: Windows'
        # ssh.exe doesn't always pass EOF on when started without a console (pythonw), which
        # left copies hanging after the last byte.
        count = job.size - job.done
        cmd = (f"mountpoint -q {q(cfg['mount'])} || exit 3; mkdir -p {q(os.path.dirname(dest))} && "
               f"head -c {count} {redirect} {q(part)}")
        proc = subprocess.Popen(ssh_cmd(cmd, ip), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        job._proc = proc
        try:
            while not job._cancel:
                chunk = read(CHUNK)
                if not chunk:
                    break
                proc.stdin.write(chunk)
                job.done += len(chunk)
            proc.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        rc = proc.wait()
        err = proc.stderr.read().decode(errors="replace").strip()
        job._proc = None
        if job._cancel:
            job.state, job.finished = "canceled", time.time()
            log(f"canceled {job.rel} (partial copy kept as .part; it resumes next time)")
            return
        if rc == 3:
            raise RuntimeError("The server's media drive isn't mounted, so nothing was copied.")
        if rc != 0:
            raise RuntimeError(err.splitlines()[-1] if err else f"Copy failed (ssh exit {rc}).")

    def _finish(self, job: Job, ip: str) -> None:
        dest = f"{cfg['remote_root']}/{job.rel}"
        touch = f" && touch -d @{int(job.mtime)} {q(dest)}" if job.mtime else ""
        r = subprocess.run(ssh_cmd(
            f"s=$(stat -c %s {q(dest + '.part')}) && [ \"$s\" = {job.size} ] && mv -n {q(dest + '.part')} {q(dest)}"
            f"{touch} && echo OK || echo \"SIZE $s\"", ip),
            capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        if "OK" not in r.stdout:
            raise RuntimeError(f"Size check failed on the server ({r.stdout.strip() or r.stderr.strip()}).")
        job.state, job.finished, job.done = "done", time.time(), job.size
        remote.mark(job.rel, job.size)
        remote.mark(job.rel + ".part", None)
        remote.status_at = 0
        self.batch_success += 1
        log(f"sent {job.rel} ({job.size} bytes) in {job.finished - job.started:.0f}s")

    def _fail(self, job: Job, e: Exception) -> None:
        if job.state == "canceled":
            return
        job.state, job.error, job.finished = "failed", str(e), time.time()
        log(f"failed {job.rel}: {e}")


transfers = Transfers()


# ---------------------------------------------------------------- local files

def scan_local(root: str) -> dict:
    base = Path(root)
    if not base.is_dir():
        raise RuntimeError(f"Folder not found: {root}")
    have = remote.refresh_files(max_age=20)
    queued = {j.rel: j.state for j in transfers.jobs if j.state in ("queued", "sending")}

    def status(rel: str, size: int) -> str:
        if rel in queued:
            return queued[rel]
        if have.get(rel) == size:
            return "on_nano"
        if rel in have:
            return "conflict"
        if rel + ".part" in have:
            return "partial"
        return "missing"

    def file_entry(p: Path) -> dict:
        rel = p.relative_to(base).as_posix()
        try:
            st = p.stat()
        except OSError as e:  # e.g. a damaged file on the PC's disk: show it, don't hide the folder
            log(f"unreadable {p}: {e}")
            return {"rel": rel, "name": p.name, "size": 0, "mtime": 0, "status": "unreadable",
                    "error": getattr(e, "strerror", None) or str(e)}
        return {"rel": rel, "name": p.name, "size": st.st_size, "mtime": st.st_mtime, "status": status(rel, st.st_size)}

    # One group per folder that directly holds media (so each season/show is its own row);
    # files sitting in the chosen folder itself are listed one by one.
    groups: dict[str, list[dict]] = {}
    loose: list[dict] = []
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted((d for d in dirnames if not d.startswith(("$", "."))
                              and d != "System Volume Information"), key=str.lower)
        media = [fn for fn in sorted(filenames, key=str.lower) if Path(fn).suffix.lower() in MEDIA_EXT]
        if not media:
            continue
        here = Path(dirpath)
        entries_here = [file_entry(here / fn) for fn in media]
        if here == base:
            loose.extend(entries_here)
        else:
            groups[here.relative_to(base).as_posix()] = entries_here

    entries = [{"name": name, "kind": "dir", "files": files, "size": sum(f["size"] for f in files)}
               for name, files in sorted(groups.items(), key=lambda kv: kv[0].lower())]
    entries += [{"name": f["name"], "kind": "file", "files": [f], "size": f["size"]} for f in loose]
    return {"root": str(base), "entries": entries}


def list_dirs(path: str) -> dict:
    if not path:
        drives = [f"{d}:/" for d in string.ascii_uppercase if os.path.exists(f"{d}:/")]
        return {"path": "", "parent": None, "dirs": drives}
    p = Path(path)
    if not p.is_dir():
        raise RuntimeError(f"Folder not found: {path}")
    dirs = []
    try:
        for c in sorted(p.iterdir(), key=lambda c: c.name.lower()):
            if c.is_dir() and not c.name.startswith(("$", ".")) and c.name != "System Volume Information":
                dirs.append(c.as_posix())
    except PermissionError:
        pass
    parent = None if p.parent == p else p.parent.as_posix()
    if parent is None:
        parent = ""
    return {"path": p.as_posix(), "parent": parent, "dirs": dirs}


SERIES_RE = re.compile(r"^(?P<show>.+?)[ ._-]+S(?P<s>\d{1,2})[ ._-]*E\d{1,3}", re.I)


def dest_for_dropped(name: str) -> str:
    """Dropped files: episodes go to series/<Show> S01/, everything else to the movie folder."""
    m = SERIES_RE.match(name)
    if m:
        show = re.sub(r"[._]+", " ", m.group("show")).strip()
        return safe_rel(f"series/{show} S{int(m.group('s')):02d}/{name}")
    return safe_rel(name)


# ---------------------------------------------------------------- HTTP

TOKEN = secrets.token_urlsafe(24)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "HomeFlixTransfer/1.0"

    def log_message(self, fmt, *args):  # quiet console
        pass

    # -- helpers
    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def _auth(self) -> bool:
        if not self._host_ok() or not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            self._send(403, {"error": "forbidden"})
            return False
        return True

    def _send(self, code: int, obj, ctype="application/json") -> None:
        body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}") if n else {}

    def _try(self, fn) -> None:
        try:
            self._send(200, fn())
        except Exception as e:
            self._send(400, {"error": str(e)})

    # -- routes
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(u.query)
        if u.path == "/":
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            html = UI_FILE.read_text(encoding="utf-8").replace("__TOKEN__", TOKEN)
            return self._send(200, html.encode(), "text/html; charset=utf-8")
        if not self._auth():
            return
        if u.path == "/api/status":
            return self._try(lambda: {**remote.refresh_status(), "config": cfg.data, "busy": transfers.active()})
        if u.path == "/api/local":
            return self._try(lambda: scan_local(qs.get("root", [cfg["sources"][0]])[0]))
        if u.path == "/api/dirs":
            return self._try(lambda: list_dirs(qs.get("path", [""])[0]))
        if u.path == "/api/jobs":
            return self._try(lambda: [j.public() for j in transfers.jobs])
        self._send(404, {"error": "not found"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if not self._auth():
            return
        if u.path == "/api/send":
            return self._try(lambda: self._queue(self._body()))
        if u.path == "/api/cancel":
            return self._try(lambda: transfers.cancel(self._body().get("id")) or {"ok": True})
        if u.path == "/api/clear":
            return self._try(lambda: transfers.clear_finished() or {"ok": True})
        if u.path == "/api/rescan":
            return self._try(lambda: (http_json("POST", "/api/scan"), setattr(remote, "status_at", 0))[0])
        if u.path == "/api/sources":
            return self._try(lambda: self._sources(self._body()))
        if u.path == "/api/settings":
            return self._try(lambda: self._settings(self._body()))
        if u.path == "/api/refresh":
            return self._try(lambda: (remote.refresh_files(), setattr(remote, "status_at", 0)) and {"ok": True})
        if u.path == "/api/quit":
            self._send(200, {"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        self._send(404, {"error": "not found"})

    def do_PUT(self):
        u = urllib.parse.urlparse(self.path)
        if u.path != "/api/upload" or not self._auth():
            return None if u.path == "/api/upload" else self._send(404, {"error": "not found"})
        qs = urllib.parse.parse_qs(u.query)
        try:
            name = qs["name"][0]
            length = int(self.headers.get("Content-Length") or -1)
            if length < 0:
                raise ValueError("missing Content-Length")
            rel = dest_for_dropped(Path(name).name)
            mtime = float(qs.get("mtime", ["0"])[0]) / 1000
        except Exception as e:
            return self._send(400, {"error": str(e)})
        job = transfers.add(rel, length, None, mtime, state="sending")
        transfers.receive_upload(job, self.rfile.read, length)
        transfers._maybe_rescan()
        self._send(200 if job.state in ("done", "skipped") else 500, job.public())

    def _queue(self, body: dict) -> dict:
        root = Path(body["root"])
        added = 0
        busy = {j.rel for j in transfers.jobs if j.state in ("queued", "sending")}
        for rel in body.get("files", []):
            rel = safe_rel(rel)
            p = root / rel
            if rel in busy or not p.is_file():
                continue
            st = p.stat()
            transfers.add(rel, st.st_size, str(p), st.st_mtime)
            added += 1
        return {"queued": added}

    def _sources(self, body: dict) -> dict:
        root = body.get("root", "").strip()
        if body.get("remove"):
            srcs = [s for s in cfg["sources"] if s != root] or list(DEFAULT_CONFIG["sources"])
        else:
            if not Path(root).is_dir():
                raise RuntimeError(f"Folder not found: {root}")
            root = Path(root).as_posix()
            srcs = [root] + [s for s in cfg["sources"] if s != root]
        cfg.update(sources=srcs[:8])
        return {"sources": cfg["sources"]}

    def _settings(self, body: dict) -> dict:
        new = {k: body[k] for k in ("host", "user", "key", "mount", "remote_root", "share") if k in body}
        new = {k: str(v).strip() for k, v in new.items()}
        if "host" in new and not re.fullmatch(r"[A-Za-z0-9.\-]{1,253}|[0-9A-Fa-f:.]{2,45}", new["host"]):
            raise ValueError("Server: a name like homeflix.local or an address like 192.168.1.50")
        if "user" in new and not re.fullmatch(r"[a-z_][a-z0-9_.-]{0,31}", new["user"]):
            raise ValueError("User: the Linux user name on the server (lower case)")
        for k in ("mount", "remote_root"):
            if k in new and not re.fullmatch(r"/[^\0'\"`$\\]*", new[k]):
                raise ValueError(f"{k}: an absolute Linux path such as /mnt/media")
        mount = new.get("mount", cfg["mount"]).rstrip("/") or "/"
        root = new.get("remote_root", cfg["remote_root"]).rstrip("/")
        if not (root == mount or root.startswith(mount.rstrip("/") + "/")):
            raise ValueError("The library folder must be on the media drive (inside the mount point).")
        if "server_port" in body:
            new["server_port"] = int(body["server_port"])
        if "auto_rescan" in body:
            new["auto_rescan"] = bool(body["auto_rescan"])
        if "host" in new and new["host"] != cfg["host"]:
            new["last_ip"] = ""
        cfg.update(**new)
        remote.status_at = 0
        remote.listed_at = 0
        return cfg.data


def main() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        # Already running: just open the existing window.
        try:
            webbrowser.open(f"http://127.0.0.1:{PORT}/")
        finally:
            return
    httpd.daemon_threads = True
    TOKEN_FILE.write_text(TOKEN, encoding="utf-8")
    log(f"started on http://127.0.0.1:{PORT}/")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.6, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}/")).start()
    try:
        httpd.serve_forever()
    finally:
        transfers.cancel(None)
        log("stopped")


if __name__ == "__main__":
    main()
