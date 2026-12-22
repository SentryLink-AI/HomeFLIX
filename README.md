# HomeFlix

Your own Netflix-style app for the movies and series you already have, on your home network.

![HomeFlix home screen on a Google TV stick](docs/screenshots/home.jpg)

| Movie details | |
|---|---|
| ![Details page with resume, rating, cast and file info](docs/screenshots/details.jpg) | Pick a title to see its description, rating, cast and the file's video and audio format. Resume where you stopped, or start over. |

*Screenshots from a real setup: a Jetson Nano serving an onn. Google TV stick. Posters and descriptions come from TMDB.*

- **A media server** (Python) runs on a Windows PC, a Jetson Nano, a Raspberry Pi or any Linux computer.
  It scans your folders, fetches posters and descriptions from TMDB, and streams the files.
- **An Android TV app** (Kotlin, Compose for TV, Media3) runs on a Google TV / Android TV stick.
  It was built and tested on the onn. Full HD streaming stick, and should work on any Android TV 9 or newer.
  It shows Continue Watching, Recently Added, Movies and TV rows, search, seasons and episodes, subtitles,
  audio tracks, resume, and next-episode autoplay.

No accounts, no cloud, no ads, no tracking. Everything stays on your home network. Nothing is exposed
to the internet.

> HomeFlix is for media you own. It only **reads** your media folders and never renames, moves or
> deletes anything in them.

## What you need

| | |
|---|---|
| **A computer for the server** | Windows 10/11 PC, **or** Jetson Nano (2 GB or 4 GB), **or** Raspberry Pi 4/5, **or** any Debian/Ubuntu computer. It has to be on whenever you watch. |
| **Storage** | Your movie and series files: a folder on the PC, or a USB hard drive for the Nano or Pi. |
| **A TV device** | An Android TV / Google TV stick or box (Android 9+). For example the onn. 4K or Full HD stick, a Chromecast with Google TV, or a TV with Google TV built in. |
| **A free TMDB account** (optional, recommended) | Gives you posters, descriptions and cast. Without it HomeFlix still works, showing file names only. Sign up at https://www.themoviedb.org/signup and copy your **API Read Access Token** from https://www.themoviedb.org/settings/api. |
| **The same network** | The server and the TV must be on the same home network (Wi-Fi or Ethernet). A wired server is best. |

## Quick start

### 1. Install the server (one line)

**Windows 10/11:** open **PowerShell** (not as administrator) and paste:

```powershell
irm https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.ps1 | iex
```

**Jetson Nano, Raspberry Pi, Debian or Ubuntu:** plug in your media drive, then in a terminal (or over SSH):

```bash
curl -fsSL https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.sh | bash
```

The installer asks only a few questions: your media folder (Windows) or drive (Linux), and your TMDB token
(press Enter to skip it). It installs everything it needs, including Python and ffmpeg, and starts HomeFlix every
time the computer starts. Run the same line again later to update. Your settings and watch progress are kept.

Prefer not to pipe a script from the internet? Download `HomeFlix.zip` from
[Releases](https://github.com/SentryLink-AI/HomeFLIX/releases/latest), extract it, and double-click
`install-windows.cmd` (Windows) or run `bash linux-setup/install.sh` (Linux). Step-by-step guides:
[Windows](docs/install-windows.md) · [Jetson Nano](docs/install-jetson-nano.md) ·
[Raspberry Pi / Debian / Ubuntu](docs/install-raspberry-pi.md).

### 2. Install the TV app

On the TV: install **Downloader** from the Play Store, allow it to install apps
(Settings → Apps → Security & restrictions → Unknown sources), open Downloader and type the code:

```
9743278
```

(Or the full address: `https://github.com/SentryLink-AI/HomeFLIX/releases/latest/download/HomeFlix.apk`)

Press **Install**, then open **HomeFlix**. It finds the server by itself. Details, and installing with `adb`:
[docs/install-tv-app.md](docs/install-tv-app.md).

### 3. Add your movies and series

Copy them into your media folder. Names like `Movie Name (2010).mkv` and `Show Name/Season 1/Show Name S01E01.mkv`
work best: [docs/adding-media.md](docs/adding-media.md). New files show up after the next scan
(**Settings → Rescan library** on the TV).

Problems? See [docs/troubleshooting.md](docs/troubleshooting.md).

## What's in the release

Each [release](https://github.com/SentryLink-AI/HomeFLIX/releases/latest) has `HomeFlix.zip` (everything below),
`HomeFlix.apk` (the TV app), the two one-line installers and `SHA256SUMS.txt`.

```
HomeFlix-<version>/
  install.ps1, install.sh  the one-line installers (also work from this folder)
  install-windows.cmd      double-click to install on Windows
  HomeFlix-<version>.apk   the TV app, ready to install
  server/                  the media server (Python, FastAPI)
  windows-server/          Windows installer and start/stop scripts
  linux-setup/             installer for Jetson Nano / Raspberry Pi / Debian / Ubuntu, plus Samba and firewall helpers
  windows-transfer/        optional Windows dashboard for copying media to a Nano or Pi over the network
  tv-app/                  source code of the TV app (only needed if you want to build it yourself)
  docs/                    guides and the API reference
```

## Using the TV app

- **Home:** Continue Watching, Recently Added, Movies and TV rows. **Search** and **Settings** are at the top right.
- **Player:** OK pauses or plays and shows the controls. Left and Right jump 10 seconds back or forward.
  Up and Down open the controls (Audio, Subtitles, Subtitle size). Back closes menus, then the player.
  Your position is saved, so a title resumes where you stopped.
- **Episodes:** when one ends, the next starts after a 10-second countdown (**Cancel** stops it).
- **Settings** (all on the TV):
  - **Server**: find the server automatically, or type its address (for example `192.168.1.50:8765`). **Rescan library** looks for new files.
  - **Media folders**: the folders the server reads. Add, remove, or set each folder's type (Auto, Movies or TV shows).
  - **TMDB credentials**: set or replace your TMDB token or API key. They are checked with TMDB first, then stored on
    the server. The app only ever sees "set" or "not set".
  - **Subtitle size**, and **About** (version and TMDB attribution).

## Limitations (please read)

- **No transcoding yet.** HomeFlix plays files the TV device can decode itself ("direct play"). On most sticks that
  covers H.264 and HEVC (H.265) video up to the device's resolution, with AAC, AC-3, E-AC-3 or MP3 audio. Files the
  device can't decode show **"Can't play this yet"**. Examples: 4K files on a Full HD stick, some HEVC 10-bit files,
  and DTS audio on devices without DTS. The server already knows what each device supports. Converting on the fly is
  planned but not built.
- **One household, no user profiles, no logins.** Anyone on your home network can open the server's address.
  Don't run it on a network you share with strangers. The optional firewall script limits it to your own subnet.
- **Tested on:** Windows 10, and a Jetson Nano 2GB (JetPack 4.6.1 / Ubuntu 18.04) with a USB hard drive, streaming to
  an onn. Full HD Google TV stick. The Raspberry Pi path uses the same generic Linux installer but **hasn't been
  tested on real Pi hardware** yet. Reports are welcome.

## Security and privacy

- The server listens on your home network only. Don't forward port 8765 (or anything else) on your router.
- Your TMDB token lives in one file on the server (`tmdb-credentials.txt`, readable only by you). It's never logged
  and never sent to the TV app.
- On Linux the server runs as a locked-down systemd service: your media folder is read-only for it, and it can only
  write to its own data folder.
- The TV app talks to the server over plain HTTP on your LAN. That's fine at home, but it's one more reason not to
  expose it to the internet.

## For developers

- Run the server from source (Windows):
  ```powershell
  cd server
  py -3.12 -m venv .venv
  .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
  copy config.example.yaml config.yaml   # then edit media_roots
  .\.venv\Scripts\python.exe -m homeflix --config config.yaml
  .\.venv\Scripts\python.exe -m pytest   # tests
  ```
- API reference: [docs/api.md](docs/api.md). Swagger UI: `http://SERVER:8765/docs`.
- Build the TV app yourself: [docs/building-the-tv-app.md](docs/building-the-tv-app.md).
- Make a release: `python tools/make-release.py --apk path\to\app-release.apk` (see the script header). It
  writes `dist/HomeFlix-<version>.zip` and, in `dist/github-release/`, the files to attach to a GitHub Release.
- Optional: tidy up an onn stick (remove bloat, a cleaner home screen, ad-blocking DNS):
  [docs/onn-cleanup.md](docs/onn-cleanup.md).

## Credits and license

- MIT License, see [LICENSE](LICENSE). Copyright (c) 2026 jukomol.
- Built with FastAPI, Uvicorn, guessit, zeroconf, ffmpeg, Jetpack Compose for TV, AndroidX Media3, Coil and OkHttp.
- Metadata and images: **This product uses the TMDB API but is not endorsed or certified by TMDB.**
  TMDB's terms apply to the metadata: https://www.themoviedb.org/api-terms-of-use

Not affiliated with Netflix, Google, Walmart/onn., NVIDIA or Raspberry Pi Ltd. Names are used only to describe
compatibility.
