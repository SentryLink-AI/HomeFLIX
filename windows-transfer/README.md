# HomeFlix Transfer (Windows)

A small dashboard on your Windows PC for copying movies and series to a HomeFlix server running on
Linux (Jetson Nano, Raspberry Pi, any Debian/Ubuntu box). You only need it if the server is a separate
computer. If HomeFlix runs on the same Windows PC, put files straight into your media folder.

It opens in your browser at `http://127.0.0.1:8770` and runs in the background, with no console window.
Press **Quit** on the page to stop it.

## One-time setup

1. **Python 3.10 or newer** on the PC (https://www.python.org/downloads/windows/).
2. **An SSH key that can log in to the server.** In PowerShell:

   ```powershell
   ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\homeflix" -N '""'
   type "$env:USERPROFILE\.ssh\homeflix.pub" | ssh YOURUSER@SERVER-IP "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
   ```

   Replace `YOURUSER` and `SERVER-IP`. You type the server password once, in the terminal, for this
   command only. After that, check that `ssh -i "$env:USERPROFILE\.ssh\homeflix" YOURUSER@SERVER-IP`
   logs in without asking for a password.
3. **Shortcuts:**
   `powershell -ExecutionPolicy Bypass -File windows-transfer\install-shortcut.ps1`
   adds **HomeFlix Transfer** to the Desktop and the Start menu.
4. Start it. On first run it opens **Connection settings**:

   | Field | What to enter |
   |---|---|
   | Server | `homeflix.local`-style name (try `HOSTNAME.local`) or the server's IP |
   | User | your Linux user on the server |
   | SSH key | the key from step 2 (default `%USERPROFILE%\.ssh\homeflix`) |
   | Media drive | the drive's mount point (`/mnt/media` if you used `linux-setup/install.sh`) |
   | Library folder | the folder HomeFlix scans (`/mnt/media/Media` by default) |
   | HomeFlix port | `8765` unless you changed it |
   | Samba share | `Media` (only used for the help text) |

## What it does

- **Header:** whether the server is online, free space on its drive, and what's in the HomeFlix library.
- **On this PC:** a folder on your PC compared with the server, one row per movie or season folder:
  **On server**, **Not on server**, **Partly copied**, **Different file** or **Unreadable**. Tick what
  you want and press **Send to server**. **Choose folder…** adds another folder and remembers it.
- **Drop zone:** drag files from File Explorer. Episodes (names with `S01E02`) go into
  `series/<Show> S01/`; everything else goes into the library folder.
- **Transfers:** progress, speed and time left per file; cancel one or all. A canceled or interrupted
  copy resumes where it stopped.
- When a batch finishes, it asks HomeFlix to rescan, so new titles show up on the TV within a minute.

Copies keep the folder layout of the source folder, under the library folder on the server.

## Safety

- Files on your PC are only read, never changed or deleted. Nothing on the server is deleted or
  overwritten: each copy is written as `<name>.part` and renamed only once its size matches.
- It refuses to copy if the media drive isn't mounted (so nothing fills up the SD card) or if the
  drive doesn't have enough free space.
- The page listens on 127.0.0.1 only and needs a per-run token, so other devices and websites can't
  use it.
- Settings and log: `%APPDATA%\HomeFlixTransfer\config.json` and `log.txt`.

## The other way: a network folder (Samba)

If you ran `linux-setup/setup-samba.sh` on the server, type `\\SERVER-IP\Media` in File Explorer's
address bar and sign in with your server user name and Samba password. Tick "Remember my credentials".
You can also right-click **This PC → Map network drive…** to give it a drive letter. After copying,
press **Rescan library** (here or in the TV app's Settings).
