"""Build the public release: dist/HomeFlix-<version>/ and dist/HomeFlix-<version>.zip.

    python tools/make-release.py [--apk PATH] [--allow-debug-apk] [--worktree] [--blocklist FILE]

What it does:
  1. Exports the last *commit* with `git archive` (uncommitted changes and git history are not included),
     minus the paths in EXCLUDE. With --worktree it takes the files as they are on disk instead (tracked and
     new files, minus everything .gitignore excludes).
  2. Adds the TV app as HomeFlix-<version>.apk (default: tv-app/app/build/outputs/apk/release/app-release.apk).
     Refuses an APK signed with the Android debug key unless --allow-debug-apk.
  3. Scans every text file for secrets and personal data, and fails if anything matches:
     - the values in your local secret files (TMDB credentials, keystore passwords), read silently;
     - every line of tools/release-blocklist.txt (gitignored: put your e-mail, user names, home IPs,
       drive UUIDs, folder names there, one per line);
     - files that must never ship (keystores, config.yaml, credential files).
     Matches are reported by file and pattern number only, never by value.
  4. Zips the folder.
  5. Puts the files for a GitHub Release in dist/github-release/, under names that never change, so
     https://github.com/<owner>/<repo>/releases/latest/download/<name> always points at the newest one:
     HomeFlix.zip, HomeFlix.apk, install.ps1, install.sh and SHA256SUMS.txt.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
EXCLUDE = (
    "claude instructions.md",
    "docs/onn-baseline/",
    "docs/phase0-onn-recon.md",
    "tools/release-blocklist.txt",
)
NEVER_SHIP = re.compile(r"(\.keystore|\.jks|keystore\.properties|(^|/)config\.yaml|tmdb-credentials[^/]*|"
                        r"tmdb api key|\.env|id_rsa|id_ed25519|\.pem)$", re.I)
SECRET_FILES = [ROOT / "tmdb api key", ROOT / "server" / "tmdb-credentials.txt", ROOT / "tv-app" / "keystore.properties"]
BLOCKLIST = ROOT / "tools" / "release-blocklist.txt"
# Looks like a TMDB read token (a JWT) or a 32-hex TMDB API key next to the word "key".
GENERIC = [re.compile(r"eyJ[A-Za-z0-9_-]{30,}\.[A-Za-z0-9_-]{20,}"), re.compile(r"(?i)api[ _-]?key\s*[:=]\s*[0-9a-f]{32}")]


def version() -> str:
    m = re.search(r'__version__\s*=\s*"([^"]+)"', (ROOT / "server" / "homeflix" / "__init__.py").read_text())
    return m.group(1)


def secret_values() -> list[str]:
    vals = []
    for f in SECRET_FILES:
        if not f.is_file():
            continue
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"\s*[^:=#]+[:=]\s*(\S.*?)\s*$", line)
            if m and len(m.group(1)) >= 8 and not m.group(1).endswith((".keystore", ".jks")) and m.group(1) != "homeflix":
                vals.append(m.group(1))
    return vals


def blocklist() -> list[str]:
    if not BLOCKLIST.is_file():
        return []
    return [l.strip() for l in BLOCKLIST.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")]


def export_worktree(dest: Path) -> list[str]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         capture_output=True, check=True).stdout.decode("utf-8")
    names = []
    for name in sorted(set(filter(None, out.split("\0")))):
        src = ROOT / name
        if not src.is_file() or any(name == e or name.startswith(e) for e in EXCLUDE):
            continue
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        data = src.read_bytes()
        if name.endswith(".sh") or name.startswith("linux-setup/"):
            data = data.replace(b"\r\n", b"\n")   # what .gitattributes does on checkout
        target.write_bytes(data)
        names.append(name)
    return names


def export(dest: Path) -> list[str]:
    tar = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD"], capture_output=True, check=True).stdout
    names = []
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        for m in t.getmembers():
            if not m.isfile() or any(m.name == e or m.name.startswith(e) for e in EXCLUDE):
                continue
            out = dest / m.name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(t.extractfile(m).read())
            if m.mode & 0o111:
                out.chmod(0o755)
            names.append(m.name)
    return names


def apk_is_debug(apk: Path) -> bool | None:
    """True if signed with the Android debug key; None if it can't be checked."""
    sdk = Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "build-tools"
    tools = sorted(sdk.glob("*/apksigner.bat")) if sdk.is_dir() else []
    cmd = [str(tools[-1])] if tools else ([shutil.which("apksigner")] if shutil.which("apksigner") else None)
    if not cmd:
        return None
    r = subprocess.run(cmd + ["verify", "--print-certs", str(apk)], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"apksigner can't verify {apk}:\n{r.stderr}")
    return "CN=Android Debug" in r.stdout


def scan(dest: Path, names: list[str]) -> list[str]:
    problems = []
    for n in names:
        if NEVER_SHIP.search(n):
            problems.append(f"{n}: this kind of file must never be published")
    patterns = [("secret", v) for v in secret_values()] + [("blocklist", b) for b in blocklist()]
    for f in sorted(dest.rglob("*")):
        if not f.is_file() or f.suffix.lower() in (".apk", ".jar", ".png", ".webp", ".jpg", ".ico"):
            continue
        try:
            text = f.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rel = f.relative_to(dest).as_posix()
        low = text.lower()
        for i, (kind, p) in enumerate(patterns, 1):
            if p.lower() in low:
                problems.append(f"{rel}: matches {kind} pattern #{i}")
        for g in GENERIC:
            if g.search(text):
                problems.append(f"{rel}: contains something that looks like a TMDB token or key")
    return problems


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apk", type=Path, default=ROOT / "tv-app/app/build/outputs/apk/release/app-release.apk")
    ap.add_argument("--allow-debug-apk", action="store_true")
    ap.add_argument("--worktree", action="store_true", help="release the files on disk, not the last commit")
    ap.add_argument("--blocklist", type=Path, help="personal strings to check for (default tools/release-blocklist.txt)")
    a = ap.parse_args()
    global BLOCKLIST
    if a.blocklist:
        BLOCKLIST = a.blocklist

    dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True).stdout.strip()
    if dirty and not a.worktree:
        print("Note: uncommitted changes are NOT included (the release is built from the last commit).")
    ver = version()
    name = f"HomeFlix-{ver}"
    dest = DIST / name
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    names = export_worktree(dest) if a.worktree else export(dest)

    if not a.apk.is_file():
        sys.exit(f"APK not found: {a.apk}\nBuild it first: cd tv-app; .\\gradlew.bat assembleRelease")
    debug = apk_is_debug(a.apk)
    if debug and not a.allow_debug_apk:
        sys.exit("The APK is signed with the Android debug key. Set up tv-app/keystore.properties "
                 "(docs/building-the-tv-app.md) and rebuild, or pass --allow-debug-apk.")
    if debug is None:
        print("Warning: apksigner not found, so the APK's signature wasn't checked.")
    shutil.copy2(a.apk, dest / f"{name}.apk")
    names.append(f"{name}.apk")

    n_secret, n_block = len(secret_values()), len(blocklist())
    print(f"Scanning {len(names)} files against {n_secret} local secret value(s) and {n_block} blocklist entr(y/ies)…")
    if n_block == 0:
        print("Warning: tools/release-blocklist.txt is missing or empty, so personal strings aren't checked.")
    problems = scan(dest, names)
    if problems:
        print("\nNOT RELEASED. Fix these first:")
        for p in problems:
            print("  " + p)
        sys.exit(1)

    zpath = DIST / f"{name}.zip"
    zpath.unlink(missing_ok=True)
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(dest.rglob("*")):
            if f.is_file():
                info = zipfile.ZipInfo.from_file(f, f"{name}/{f.relative_to(dest).as_posix()}")
                if f.suffix == ".sh":
                    info.external_attr = 0o100755 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, f.read_bytes())
    print(f"OK: {zpath}  ({zpath.stat().st_size / 1024**2:.1f} MB, {len(names)} files, no secrets or blocklisted strings found)")

    gh = DIST / "github-release"
    if gh.exists():
        shutil.rmtree(gh)
    gh.mkdir()
    shutil.copy2(zpath, gh / "HomeFlix.zip")
    shutil.copy2(dest / f"{name}.apk", gh / "HomeFlix.apk")
    for script in ("install.ps1", "install.sh"):
        if (dest / script).is_file():
            shutil.copy2(dest / script, gh / script)
    sums = "".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in sorted(gh.iterdir()))
    (gh / "SHA256SUMS.txt").write_text(sums, encoding="utf-8", newline="\n")
    print(f"GitHub Release files: {gh}")
    for f in sorted(gh.iterdir()):
        print(f"  {f.name:16} {f.stat().st_size / 1024**2:6.1f} MB")


if __name__ == "__main__":
    main()
