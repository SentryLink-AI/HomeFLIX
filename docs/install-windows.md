# Install the server on Windows 10/11

The PC has to be on (and not asleep) while you watch.

## The quick way (about 2 minutes)

1. Open **PowerShell**: Start menu → type `PowerShell` → open it (as your normal user, not as administrator).
2. Paste this line and press Enter:

   ```powershell
   irm https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.ps1 | iex
   ```

3. Answer the questions:

   | Question | Answer |
   |---|---|
   | Where are your movies and series? | Paste the folder, e.g. `D:\Movies`, or press Enter for your Videos folder. |
   | TMDB token | Paste it (nothing shows while you paste) and press Enter, or just press Enter to skip. You can add it later in the TV app. |
   | Windows asks for admin permission | Click **Yes**. It adds firewall rules that allow only devices on your home network. |

That's it. It installs Python and ffmpeg if you don't have them (with `winget`, a few minutes the first time),
installs HomeFlix into `%LOCALAPPDATA%\HomeFlix`, starts it, and starts it again every time you sign in.
At the end it prints something like `HomeFlix is running: http://192.168.1.20:8765`.

Prefer not to run a script from the internet? Download `HomeFlix.zip` from the
[Releases page](https://github.com/SentryLink-AI/HomeFLIX/releases/latest), extract it somewhere permanent (for example
`C:\HomeFlix`) and double-click **`install-windows.cmd`**. It does the same, from the files you downloaded.

**Updating:** run the same line again (or double-click `install-windows.cmd` in the new release). Your settings,
library and watch progress are kept.

Then go on with [section 4](#4-make-sure-the-tv-can-reach-it) and install the TV app.

---

## The manual way

Only needed if the quick way didn't work for you, or you want to see each step.

## 1. Install Python and ffmpeg

Open **PowerShell** (Start menu → type `PowerShell`) and run:

```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
```

Close PowerShell and open a new window, so it sees the new programs. Check:

```powershell
python --version     # Python 3.10 or newer
ffprobe -version     # should print a version, not "not recognized"
```

No `winget`? Download Python from https://www.python.org/downloads/windows/ (tick **Add python.exe to PATH**
in the installer) and ffmpeg from https://www.gyan.dev/ffmpeg/builds/ (`ffmpeg-release-essentials.zip`).
Extract ffmpeg to e.g. `C:\ffmpeg` and add `C:\ffmpeg\bin` to your PATH (Start → "Edit the system
environment variables" → Environment Variables → Path → New).

## 2. Get your TMDB token (optional, recommended)

1. Create a free account at https://www.themoviedb.org/signup and confirm your email.
2. Go to https://www.themoviedb.org/settings/api, request an API key (choose "Personal" use) and copy the
   **API Read Access Token** (the long one starting with `eyJ`).

Keep it private. You'll paste it into the installer (the input is hidden) or into the TV app later.

## 3. Run the installer

Extract the release zip somewhere permanent, for example `C:\HomeFlix`. In PowerShell:

```powershell
cd C:\HomeFlix
powershell -ExecutionPolicy Bypass -File windows-server\install-server.ps1
```

It asks you for:

| Question | Answer |
|---|---|
| Folder with your movies and series | e.g. `D:\Movies`. Movies and series can be mixed in one folder; see [adding-media.md](adding-media.md). You can add more folders later in the TV app. |
| TMDB token | paste it (nothing shows while you paste) and press Enter, or just press Enter to skip |
| Add firewall rules | **Y**. Windows asks for admin permission. The rules allow only devices on your local network. |
| Start automatically when you sign in | **Y** if this PC is your always-on server |

At the end it prints something like `HomeFlix is running: http://192.168.1.20:8765`.
Open that address in a browser on the PC: you should see `{"name": "HomeFlix (…)", "status": "ok", …}`.

The first scan runs in the background. With TMDB set, posters appear over the next minutes (about 1–2 s per title).

## 4. Make sure the TV can reach it

- **Network profile:** Windows only applies the rules on a **Private** network. Settings → Network & Internet →
  your Wi-Fi/Ethernet → Network profile type → **Private**. The installer warns you if yours is Public.
- **Sleep:** Settings → System → Power → set **Sleep** to *Never* while plugged in (at least on the PC that serves).
- **Stable address:** HomeFlix is found automatically (mDNS), so a changing IP is usually fine. If your router
  offers "DHCP reservation" / "static lease", giving the PC a fixed address makes it even more reliable.

## 5. Install the TV app

Follow [install-tv-app.md](install-tv-app.md).

## Everyday use

| To… | Do |
|---|---|
| Start by hand | double-click `windows-server\start-server.cmd` (a window opens; close it to stop) |
| Stop the background server | `powershell -ExecutionPolicy Bypass -File windows-server\stop-server.ps1` |
| Remove autostart | `…\stop-server.ps1 -RemoveAutostart` |
| See the log | `server\data\server.log` |
| Change settings | edit `server\config.yaml`, then stop and start |
| Add media | copy files into your media folder, then **Settings → Rescan library** on the TV (it also rescans every 6 hours) |

## Updating to a new version

Run the quick install line again. Or by hand: stop the server, extract the new release over the old folder (your `server\config.yaml`, `server\data\` and
`server\tmdb-credentials.txt` are kept, since the release doesn't contain them), and run `install-server.ps1`
again. Then install the new APK on the TV.

## Uninstall

`stop-server.ps1 -RemoveAutostart`. Remove the firewall rules **HomeFlix server (LAN)** and **HomeFlix discovery
(LAN)** in "Windows Defender Firewall with Advanced Security" (or
`Remove-NetFirewallRule -DisplayName 'HomeFlix*'` in an admin PowerShell), then delete the folder.
Your media folder is untouched. (Quick install: the folder is `%LOCALAPPDATA%\HomeFlix`.)
