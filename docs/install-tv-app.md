# Install the TV app on an Android TV / Google TV stick

HomeFlix isn't in the Play Store, so you install the APK yourself ("sideloading"). Written for the onn. Google TV
sticks; Chromecast with Google TV, other Google TV devices and Android TV boxes work the same way (menu names may
differ slightly).

The app is `HomeFlix.apk` on the [Releases page](https://github.com/SentryLink-AI/HomeFLIX/releases/latest). This link
always gets the newest version:

```
https://github.com/SentryLink-AI/HomeFLIX/releases/latest/download/HomeFlix.apk
```

(It's also in the release zip, as `HomeFlix-<version>.apk`.)

Pick **one** of the two methods: **A** needs nothing but the TV and a phone or PC browser, **B** uses `adb` from a
PC (handy if you'll update often).

---

## Method A: no PC tools (the Downloader app)

1. **Install Downloader:** on the TV, open the Play Store, search for **Downloader** (by AFTVnews) and install it.
2. **Allow it to install apps:** Settings → Apps → Security & restrictions → **Unknown sources** → turn on
   **Downloader**. (On some devices: Settings → Privacy → Security & restrictions.)
3. **Get the APK to the TV**, one of:
   - **With the Downloader code (easiest).** In Downloader, type **`9743278`** in the box and press **Go**.
   - **Straight from GitHub.** In Downloader, type this address in the box and press **Go**:
     `https://github.com/SentryLink-AI/HomeFLIX/releases/latest/download/HomeFlix.apk`
     Typing with the remote is slow: the **Google TV app on your phone** has a keyboard for the TV (tap the
     remote icon, then the keyboard icon), so you can paste the address there.
   - **From your PC on the same network.** In the release folder on the PC, run `python -m http.server 8000` and type
     `http://PC-IP:8000/HomeFlix-0.2.0.apk` in Downloader. Press Ctrl+C on the PC afterwards. Windows may ask to allow
     Python through the firewall: allow it on **Private** networks only.
   - **From your phone.** Install **Send Files to TV** (Play Store) on the phone and the TV, send the APK, then
     open it on the TV with Downloader's file browser or any file manager. (Allow that app under Unknown sources
     too.)
4. When the download finishes, press **Install**.
5. Open **HomeFlix** from the Apps list (on Google TV: Home → Apps → see all).

## Method B: from a PC with adb

### 1. Install adb on the PC

- **Windows:** download Google's **SDK Platform-Tools** (https://developer.android.com/tools/releases/platform-tools),
  extract it (e.g. to `C:\platform-tools`), and open PowerShell there. Or: `winget install Google.PlatformTools`.
- **Mac:** `brew install android-platform-tools`. **Linux:** `sudo apt install adb`.

### 2. Turn on developer options on the TV

1. Settings → **System → About** → scroll to **Android TV OS build** and press OK on it **7 times** until it says
   "You are now a developer".
2. Back to Settings → **System → Developer options** → turn on **USB debugging**.

### 3. Connect over the network

The TV and the PC must be on the same network. On Android TV 11 and newer (all current Google TV sticks), use
**Wireless debugging**:

1. Settings → System → Developer options → **Wireless debugging** → turn on → **Pair device with pairing code**.
   The TV shows an IP, a port and a 6-digit code.
2. On the PC (use the numbers from the TV):
   ```powershell
   adb pair 192.168.1.40:41235          # then type the 6-digit code when asked
   adb connect 192.168.1.40:39457       # the port shown on the main Wireless debugging screen (not the pairing port)
   adb devices                          # should list the TV as "device"
   ```
   If the TV asks "Allow debugging?", tick **Always allow from this computer** and press **Allow**.

Older Android TV devices (9/10) without Wireless debugging: turn on **Network debugging** / **ADB debugging** and run
`adb connect TV-IP:5555`.

### 4. Install

```powershell
adb install -r HomeFlix.apk
```

`Success` means it's installed. Optional: make the first start faster by compiling the app ahead of time:

```powershell
adb shell cmd package compile -m speed -f app.homeflix.tv
```

**Updating later:** run the same `adb install -r` with the new APK. Your settings and watch progress (stored on the
server) are kept.

**Security:** when you're done, turn **Wireless debugging** (or USB debugging) **off** again. Anyone on your network
could otherwise try to connect to it.

---

## First start

1. Open **HomeFlix**. It looks for the server on your network by itself (mDNS) and opens the home screen when it
   finds it.
2. If you see **No server found** (some routers block discovery), press **Settings**, type the server's address
   in the Server box, e.g. `192.168.1.50:8765` (the installers print it at the end), and press **Save address**.
   **Find server automatically** on the same screen searches again.
3. No posters yet? Open **Settings → TMDB credentials** and paste your TMDB token (use the on-screen keyboard, or the
   Google TV app on your phone to type).

If the server's IP changes later (after a router restart, say), the app finds it again by itself the next time it
can't reach the old address.

## Optional: put HomeFlix on the home screen

On Google TV: Home → **Apps** row → long-press **OK** on HomeFlix (or the "Add app" tile) → **Move** to the front.

## Troubleshooting

| Problem | Fix |
|---|---|
| `adb pair` fails | The pairing code and port expire when you leave the pairing screen. Keep it open and pair again. |
| `INSTALL_FAILED_UPDATE_INCOMPATIBLE` | An older HomeFlix signed with a different key is installed (for example one you built yourself). Uninstall it first: `adb uninstall app.homeflix.tv` (watch progress is on the server, so nothing is lost), then install again. |
| "App not installed" in Downloader | Same cause as above: uninstall the old HomeFlix in Settings → Apps first. Or the download is incomplete: download again. |
| "Find server automatically" finds nothing | Check that the server is running (open `http://SERVER-IP:8765/api/health` in a browser on the same network), then enter the address by hand. See [troubleshooting.md](troubleshooting.md). |
| Video says "Can't play this yet" | The stick can't decode this file directly, and transcoding isn't built yet. See the Limitations section in the README. |
