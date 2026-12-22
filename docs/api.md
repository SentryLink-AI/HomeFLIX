# HomeFlix server API

Base URL: `http://<server>:8765`, LAN only, no authentication. All responses are JSON unless noted.
Image URLs in responses (`poster`, `backdrop`, `still`, cast `photo`) are server-relative paths like `/api/images/poster-abc.webp`.

Interactive docs (Swagger UI) are generated at `/docs` while the server is running.

## Library

### `GET /api/home`
The home screen: `{hero, rows}`. `hero` is the newest title that has a backdrop. `rows` is a list of `{id, title, items}`:

| row id | contents |
|---|---|
| `continue` | In-progress movies/episodes (≥ 30 s watched, < 90 %), plus the next episode after a finished one (`up_next: true`). Only present when non-empty. |
| `recent` | Movies and shows by newest file, 20 max |
| `movies`, `shows` | Everything, A–Z |
| `genre:<name>` | Up to 6 genre rows, most common genres first (≥ 2 titles each) |

Each item is a **card**:
```json
{"id": 11, "kind": "movie", "title": "Die Hard: With a Vengeance", "year": 1995,
 "poster": "/api/images/poster-….webp", "backdrop": "/api/images/backdrop-….webp",
 "rating": 7.3, "genres": ["Action","Thriller"], "overview": "…", "matched": true,
 "progress": {"position_s": 1800.0, "duration_s": 7680.0, "watched": false, "percent": 23.4, "updated_at": "…"},
 "added_at": "2025-…"}
```
Episode cards add `season`, `episode`, `still`, `show_id`, and in Continue Watching also `show_title` and `up_next`.

### `GET /api/movies?genre=` / `GET /api/shows?genre=`
Cards A–Z, optionally filtered by genre name.

### `GET /api/shows/{id}/seasons`
`[{"season": 1, "title": "Season 1", "episode_count": 20, "watched_count": 3}]`

### `GET /api/shows/{id}/seasons/{n}`
`{"show_id", "season", "episodes": [episode card + "runtime_min", "release_date"]}`. Returns 404 if the season doesn't exist.

### `GET /api/items/{id}`
Details for a movie, show or episode: the card fields plus `tagline`, `runtime_min`, `release_date`, `tmdb_id`, and `cast` (top 10 `{name, character, photo}`).

- **movie / episode**: `versions`, one entry per file, best first:
  ```json
  {"file_id": 12, "label": "1080p H.264 · AC3 5.1", "container": "mkv", "size": 3752863648,
   "duration_s": 7682.1, "bitrate": 3908000,
   "video": {"codec": "h264", "profile": "High", "width": 1920, "height": 816, "fps": 23.976, "bit_depth": 8, "hdr": "sdr"},
   "audio": [{"order": 0, "codec": "ac3", "profile": null, "channels": 6, "layout": "5.1(side)", "language": "eng", "title": null, "default": false}],
   "subtitles": [{"id": 14, "source": "embedded", "codec": "hdmv_pgs_subtitle", "language": "eng", "title": null,
                  "forced": false, "default": false, "is_image": true}]}
  ```
- **episode**: also `show` (card) and `next_episode_id`.
- **show**: `seasons` (as above) and `next_up` (an episode card: the in-progress episode, else the one after the last watched, else S1E1).

### `GET /api/search?q=`
`{"query", "results": [cards]}`. Matches titles (prefix, then substring, then all words) and cast names. `q` must be 1–100 characters.

## Playback

### `POST /api/playback/{fileId}`: decide for one specific version
### `POST /api/playback/item/{itemId}`: pick the best version, then decide

Request body:
```json
{
  "profile": {
    "device": "onn. Full HD Streaming Device",
    "video": [
      {"codec": "h264", "profiles": ["baseline","main","high"], "bit_depths": [8], "max_level": 4.2,
       "max_width": 1920, "max_height": 1088, "max_fps": 60},
      {"codec": "hevc", "profiles": ["main","main10"], "bit_depths": [8,10], "max_level": 4.1,
       "max_width": 1920, "max_height": 1088, "max_fps": 60}
    ],
    "audio_decode": ["aac","mp3","flac","opus","vorbis","ac3","eac3"],
    "audio_passthrough": ["ac3","eac3"],
    "containers": ["mkv","mp4","m4v","webm","ts","mov"],
    "hdr": ["hdr10","hlg"],
    "dolby_vision_profiles": [],
    "subtitle_embedded": ["subrip","ass","ssa","webvtt"],
    "max_width": 1920, "max_height": 1080,
    "max_bitrate": null,
    "strict_levels": false
  },
  "audio_order": null,
  "audio_language": null,
  "subtitle_id": null,
  "start_position_s": null
}
```
- Codec names are ffprobe names (`h264`, `hevc`, `vp9`, `av1`, `mpeg2video`, `aac`, `ac3`, `eac3`, `dts`, `truehd`, …). Profile names are normalized: H.264 `baseline/main/high/high10/high422/high444`; HEVC `main/main10/rext`; VP9 `0/1/2/3`; AV1 `main/high/professional`.
- `audio_order` is the n-th audio stream from `versions[].audio[].order`. If it's omitted, the server picks `audio_language`, then the default-flagged track, then the first track.
- `subtitle_id` comes from `versions[].subtitles[].id`.
- `start_position_s`: if omitted, playback resumes from saved progress (or 0 when the title is watched).

Response:
```json
{"mode": "direct", "available": true, "url": "/api/stream/12", "file_id": 12, "item_id": 11,
 "reason": "Direct play: container, video and audio are all supported.", "notes": [],
 "video_action": "copy",
 "audio": {"order": 0, "codec": "ac3", "channels": 6, "language": "eng", "action": "copy", "target_codec": null, "target_channels": null},
 "subtitle": {"id": null, "delivery": "none", "codec": null, "stream_order": null, "url": null},
 "start_position_s": 0.0, "duration_s": 7682.1, "container": "mkv"}
```

| `mode` | When |
|---|---|
| `direct` | Container, video (codec, profile, bit depth, resolution, fps, HDR) and the chosen audio are all supported. |
| `remux` | Video is fine, but the audio (e.g. DTS/TrueHD → `audio.target_codec` `ac3` for surround or `aac`) or the container isn't. |
| `transcode` | Video is unsupported or above the client's limits (e.g. 4K), Dolby Vision profile 5, or image subtitles that must be burned in. |

`subtitle.delivery`: `none`; `embedded` (the client renders track `stream_order` from the file itself); `sidecar` (fetch `subtitle.url`, WebVTT); `burn_in` (forces `transcode`).

Video levels above `max_level` produce only a note unless `strict_levels` is true, because Android decoders usually handle 1080p content flagged with a higher level.

**Phase 1:** only `direct` is `available`. For `remux`/`transcode` the response has `available: false`, `url: null`, and `reason` explains why. The Transcoder arrives in Phase 4.

### `GET|HEAD /api/stream/{fileId}`
The original file, read-only, with HTTP Range support:
- No `Range` header: `200` with the whole file.
- `Range: bytes=a-b`, `bytes=a-`, `bytes=-n`: `206` with `Content-Range`. For multiple ranges, only the first is served.
- Unsatisfiable or malformed ranges: `416` with `Content-Range: bytes */<size>`.
- `503` if the drive is unreachable.

### `GET /api/subtitles/{subId}`
Any text subtitle as `text/vtt`. Sidecar SRT is converted directly. ASS/SSA and embedded text tracks are converted with ffmpeg and cached (the first request for an embedded track reads through the file, a few seconds). Image subtitles (PGS/VobSub) return `415`.

### `GET /api/images/{name}`
Cached WebP artwork: posters 300 px wide, backdrops ≤ 1280 px, episode stills 400 px, cast photos 160 px. Long-lived cache headers.

## Progress

### `POST /api/progress`
```json
{"item_id": 11, "position_s": 1800, "duration_s": 7680, "file_id": 12, "watched": null}
```
At ≥ 90 % the title counts as watched. Once watched, it stays watched while being rewatched, unless `"watched": false` is sent explicitly ("mark unwatched", which also resets the position). Send `"watched": true` to mark it watched. Progress is per movie or episode; posting it for a show returns `422`. An unknown item returns `404`.

### `GET /api/progress/{itemId}`
`{"item_id", "position_s", "duration_s", "watched", "percent", "updated_at"}`. Zeroes if the item has never been played.

## Admin

| Endpoint | Purpose |
|---|---|
| `POST /api/scan?refresh_metadata=false` | Start a scan in the background (`202`). Incremental: only new or changed files (size/mtime) are probed. `refresh_metadata=true` refetches TMDB for everything. |
| `GET /api/scan/status` | `state`, `phase`, counters, `unreadable` (files that couldn't be read), `errors`. |
| `GET /api/unmatched` | Titles TMDB couldn't match: `[{id, kind, parsed_title, year, sample_path}]`. |
| `POST /api/items/{id}/tmdb` `{"tmdb_id": 562}` | Pin a movie/show to a TMDB id (the number in `themoviedb.org/movie/<id>` or `/tv/<id>`) and refetch its metadata. It won't be auto-rematched later. |
| `GET /api/health` | `{name, version, status, items: {movie, show, episode}}` |
| `GET /api/about` | Server name, version, TMDB attribution text (shown on the app's About screen). |

## Settings (used by the TV app's Settings screen)

### `GET /api/settings/tmdb`
`{"access_token_set", "api_key_set", "source": "file"|"env"|"none", "editable"}`. The key and token are never returned.

### `PUT /api/settings/tmdb`
Body `{"api_key"?, "access_token"?}`. Omitted/null keeps the current value, `""` clears it. Each new value is checked against TMDB first (`422` if rejected, nothing saved). Written to the gitignored credentials file; used from the next scan. `409` when the credentials come from environment variables.

### `GET /api/settings/media`
`{"roots": [{"path", "type": "auto"|"movies"|"shows", "reachable"}]}`.

### `PUT /api/settings/media`
Body `{"roots": [{"path", "type"}]}` replaces the media folders. Each must be an absolute, readable directory on the server (local drive, mounted share, or a Windows UNC path), else `422`. Saved to `data/media_roots.json`, which overrides `media_roots` in config.yaml; starts a rescan. Titles under a removed folder are hidden (rows and watch progress kept). The server only ever reads these folders.

## Discovery

The server advertises `_homeflix._tcp` over mDNS (TXT: `version`, `api=/api`).
