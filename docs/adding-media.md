# Adding movies and series

HomeFlix only **reads** your media folders. It never renames, moves or deletes anything in them.

## Naming

HomeFlix recognizes most names on its own, but these layouts work best:

```
Media/
  Inception (2010)/Inception (2010).mkv
  Inception (2010)/Inception (2010).en.srt
  Dune (2021).mkv
  Breaking Bad/Season 01/Breaking Bad - S01E01.mkv
  Breaking Bad/Season 01/Breaking Bad - S01E01.en.srt
```

- **Movies:** `Title (Year)`. The year is what tells *Dune (1984)* and *Dune (2021)* apart. A folder per movie is
  optional.
- **Episodes:** the file name must contain `SxxEyy` (`S01E01`, `s1e1`). Double episodes (`S01E01E02`) are listed as their first episode. A
  `Season 01` folder is optional but helps.
- **Movies and series can share one folder**: with the default folder type **Auto**, a name with `SxxEyy` is an
  episode and anything else is a movie.
- **Subtitles:** next to the video, named like the video, optionally with a language and `forced`:
  `Movie (2010).en.srt`, `Movie (2010).eng.forced.srt`. A `Subs/` folder next to the video also works.
  Formats: `.srt`, `.vtt`, `.ass`, `.ssa`. Text subtitles inside `.mkv` files are found too; picture-based ones (PGS/VobSub from Blu-ray/DVD rips) aren't supported yet.
- **Containers:** `.mkv`, `.mp4`, `.m4v`, `.avi`, `.mov`, `.webm`, `.ts`.

**Messy names are fine.** Release names such as `Movie.Name.2010.1080p.BluRay.x264-GROUP.mkv`, `Copy of …`,
`[site.org]` tags and season packs like `Show S01 1080p [Group]/Show.S01E01….mkv` are handled.

- **Several versions** of the same movie (say 4K and 1080p) are grouped under one title. When you press Play,
  the server picks the version the TV can play directly.
- **Ignored:** files with `sample` in the name, hidden files (`.name`), and unfinished downloads (`.part`,
  `.partial`, `.crdownload`).
- **Wrong match?** `GET http://SERVER:8765/api/unmatched` lists titles TMDB couldn't find. Fix one with
  `POST /api/items/<id>/tmdb` and the body `{"tmdb_id": <number from the themoviedb.org URL>}`. The Swagger UI at
  `http://SERVER:8765/docs` lets you do that from a browser. See [api.md](api.md).

## Folder types

In the TV app (**Settings → Media folders**) or in `config.yaml` (`media_roots`), each folder has a type:

| Type | Meaning |
|---|---|
| **Auto** (default) | decides per file: `SxxEyy` = episode, anything else = movie |
| **Movies** | everything is a movie |
| **TV shows** | everything is an episode; the show name comes from the folder above `Season NN` |

Folders you add in the TV app are saved on the server (`data/media_roots.json`) and take precedence over
`config.yaml`.

## Getting files onto the server

After adding files, press **Settings → Rescan library** on the TV. The server also rescans on its own every 6 hours
and at startup. New titles appear within a minute; posters follow as TMDB answers.

### Server on Windows

Copy the files into your media folder with File Explorer. Done.

### Server on a Jetson Nano or Raspberry Pi

Pick whichever suits you:

1. **HomeFlix Transfer dashboard (Windows):** shows what's already on the server, copies over SSH with progress,
   resumes interrupted copies, and won't copy if the drive isn't mounted. Setup: `windows-transfer/README.md`.
2. **Network folder (Samba):** run `bash linux-setup/setup-samba.sh` on the server once, then open `\\SERVER-IP\Media`
   in File Explorer and copy as usual. Mac: Finder → Go → Connect to Server → `smb://SERVER-IP/Media`.
3. **Plug the drive into your PC.** Fastest for big libraries:
   1. On the server: `sudo shutdown -h now`, wait until the light stops blinking, unplug the drive.
   2. Copy the files into the `Media` folder on the drive.
   3. On Windows, **eject** the drive (tray icon → Eject) before unplugging it. With NTFS, also turn off Windows
      *Fast Startup* (Control Panel → Power Options → Choose what the power buttons do), or Linux may refuse to
      mount the drive.
   4. Plug it back into the server and power it on. It's mounted automatically.
4. **`scp` / `rsync`** from any computer: `scp -r "Movie (2020)" YOURUSER@SERVER-IP:/mnt/media/Media/`.

## Storage tips

- Keep the library on the media drive, not the SD card.
- Leave some free space (at least a few GB). The transfer dashboard keeps 1 GB free.
- exFAT and NTFS work, but ext4 is the most robust on Linux if the drive never needs to go back to Windows.
  Converting means formatting, so only do it on an empty drive, and only if you know what you're doing.
