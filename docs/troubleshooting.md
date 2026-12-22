# Troubleshooting

Start with one check: open `http://SERVER-IP:8765/api/health` in a browser on a phone or PC on the **same network**
as the TV.

- `{"status": "ok", …}`: the server is fine. The problem is between it and the TV, see **TV app** below.
- Nothing loads: the server isn't running or isn't reachable, see **Server**.

## Server

| Symptom | What to do |
|---|---|
| Linux: is it running? | `systemctl status homeflix`, and the log: `journalctl -u homeflix -n 100` |
| Linux: "media folder not found" or an empty library after a reboot | The drive isn't mounted: `findmnt /mnt/media`. Check the cable and power (use a powered hub), then `sudo mount /mnt/media` and `sudo systemctl restart homeflix`. |
| Linux: `mount` says "unclean file system" (NTFS) | The drive wasn't ejected properly on Windows. Plug it into Windows, eject it properly (turn off Fast Startup), then try again. Or `sudo ntfsfix /dev/sdX1` (fixes only basic problems). |
| Windows: works on the PC, not from the TV | Firewall: re-run the installer and answer Y at the firewall question, and make sure the network profile is **Private**. Or the PC went to sleep. |
| Windows: `install-server.ps1` can't find Python or ffprobe | Open a **new** PowerShell window after installing them. See [install-windows.md](install-windows.md) step 1. |
| Port 8765 already in use | Change `port:` in `config.yaml`, restart, and type the new address in the TV app. |
| No posters / "TMDB: not set" | Set the token in the TV app (**Settings → TMDB credentials**). If it says the token is rejected, copy the **API Read Access Token** (the long `eyJ…` one) again from https://www.themoviedb.org/settings/api. |
| A title has the wrong poster | See "Wrong match" in [adding-media.md](adding-media.md). |
| Scan is slow | The first scan probes every file and asks TMDB for each title, about 1–2 s per title. Later scans only look at new files. |
| `apt-get update` "could not be parsed" (Jetson) | Delete the file it names in `/var/lib/apt/lists/` and re-run. |
| Jetson: the drive freezes (copying, playback and `ls /mnt/media` all hang) | The JetPack 4 kernel's FUSE deadlock, see "Nano-specific notes" in [install-jetson-nano.md](install-jetson-nano.md). Re-run `bash linux-setup/install.sh` to install the fix, then reboot. |
| Firewall locked me out | Wait 5 minutes: the setup script's safety timer turns ufw off unless you confirmed. If you confirmed, use a keyboard and monitor on the server: `sudo ufw disable`. |

## TV app

| Symptom | What to do |
|---|---|
| "No server found" | Some routers (or "client isolation"/guest Wi-Fi) block discovery. In the app: **Settings** → type `SERVER-IP:8765` → **Save address**. TV and server must be on the same network, not a guest network. |
| "Server unreachable" after it worked | The server's IP probably changed. The app searches again by itself; if that fails, use **Find server automatically** in Settings or enter the new IP. A DHCP reservation on your router prevents this. |
| "Can't play this yet" | The file uses something your TV device can't decode, for example 4K on a Full HD stick, an unusual HEVC profile, or DTS audio. Transcoding isn't built yet. Another version of the movie (e.g. 1080p H.264) plays if you add it. |
| Stutters or keeps loading | Usually Wi-Fi. Put the server on Ethernet. The TV stick on 5 GHz Wi-Fi close to the router is enough for 1080p and most 4K. Check that nothing else is copying to the server at the same time. |
| No subtitles listed | Name them like the video (`Movie (2010).en.srt`), in the same folder, then **Rescan library**. |
| Install fails with "incompatible" / "App not installed" | Uninstall the old HomeFlix first (different signing key). See [install-tv-app.md](install-tv-app.md). |
| The app is slow the first minutes after installing | Android compiles apps in the background. Speed it up with `adb shell cmd package compile -m speed -f app.homeflix.tv`. |

## Logs to include when asking for help

- Linux: `journalctl -u homeflix -n 200 --no-pager`
- Windows: `server\data\server.log` (with autostart), or the text in the `start-server.cmd` window
- TV app: `adb logcat -d | findstr HomeFlix` (Windows) or `adb logcat -d | grep HomeFlix`

Look through logs before posting them. They shouldn't contain your TMDB token (HomeFlix never logs it), but they
do contain file names and local IP addresses.
