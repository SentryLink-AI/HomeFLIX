# Install the server on a Raspberry Pi

> **Status:** the installer is the same generic Linux script that's tested on a Jetson Nano (Ubuntu 18.04). The
> Raspberry Pi steps below follow Raspberry Pi OS conventions, but **this path hasn't been tested on real Pi
> hardware yet**. If something doesn't work, please open an issue with the output.

## What you need

- **Raspberry Pi 4 or 5** (2 GB RAM or more). A Pi 3 may work for small libraries but is slow on scanning.
- **Raspberry Pi OS (64-bit), Bookworm or newer**. "Lite" (no desktop) is ideal for a server.
- The **official power supply** (Pi 4: 5 V / 3 A USB-C; Pi 5: 5 V / 5 A USB-C).
- A USB hard drive or SSD with your media, in a **USB 3 (blue) port**. 2.5" hard drives often need more power
  than the Pi can give: use a drive with its own power supply or a powered USB hub.
- Ethernet recommended.

## 1. Flash the SD card

1. Install **Raspberry Pi Imager** (https://www.raspberrypi.com/software/) on your PC.
2. Choose your Pi model → **Raspberry Pi OS Lite (64-bit)** → your SD card.
3. Click **Edit settings** (the gear): set a **host name** (e.g. `homeflix`), a **user name and password**, your
   Wi-Fi if you won't use Ethernet, and on the **Services** tab tick **Enable SSH** (password authentication).
4. Write, put the card in the Pi, connect Ethernet and power. Wait 2 minutes.

## 2. Connect to the Pi

```bash
ssh YOURUSER@homeflix.local
```

(Use the host name you set. If `.local` doesn't resolve, find the Pi's IP in your router.) Then update it once:

```bash
sudo apt update && sudo apt full-upgrade -y && sudo reboot
```

## 3. Plug in the media drive and install (one command)

In the SSH session on the Pi:

```bash
curl -fsSL https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.sh | bash
```

It downloads the latest release to `~/homeflix/installer` and runs the installer. You answer three things:
the drive (press **Enter** if it suggests the right one), **y** to mount it, and your TMDB token (or **Enter** to
skip).

<details>
<summary>Prefer not to pipe a script from the internet? Install from the release zip instead.</summary>

Download `HomeFlix.zip` from the [Releases page](https://github.com/SentryLink-AI/HomeFLIX/releases/latest), copy it
to the Pi (`scp HomeFlix.zip YOURUSER@homeflix.local:~/`), then on the Pi:

```bash
unzip HomeFlix.zip && cd HomeFlix-*/
bash linux-setup/install.sh
```
</details>

## 4. What the installer does

The installer:

1. installs `ffmpeg`, `avahi-daemon` (automatic discovery by the TV) and `curl`;
2. shows your drives (`lsblk`) and suggests the external one if there's only one (press Enter); otherwise type
   the partition with your media, e.g. `sda1`, and confirm. It's mounted at
   `/mnt/media` at every boot, by UUID with `nofail`, and the old `/etc/fstab` is backed up. **It never formats
   anything.** If the drive was auto-mounted elsewhere, it moves it to `/mnt/media`;
3. uses the system Python (3.11 on Bookworm) in a private virtual environment under `~/homeflix/server`;
4. writes `~/homeflix/server/config.yaml`;
5. asks for your TMDB token (hidden input, or press Enter to set it later in the TV app);
6. installs and starts `homeflix.service` (starts at boot, media folder read-only for the server).

It ends with `HomeFlix is running: http://PI-IP:8765`.

| | |
|---|---|
| Your library (put media here) | `/mnt/media/Media`, or the whole drive if it has no `Media` folder but already holds files |
| Database, posters cache | `~/homeflix/data` |
| Config | `~/homeflix/server/config.yaml` |
| TMDB token | `~/homeflix/secrets/tmdb-credentials.txt` |

Options go before `bash`: `curl -fsSL https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.sh | LIBRARY_DIR=/mnt/media/Movies bash` uses one folder on
the drive. `SKIP_MOUNT=1 LIBRARY_DIR=/home/you/media` uses a folder on the SD card (testing only).

**Updating:** run the same one-line command again. Your config, library and watch progress are kept.

## 5. Optional: network folder and firewall

```bash
cd ~/homeflix/installer              # or the release folder, if you installed from the zip
bash linux-setup/setup-samba.sh      # \\PI-IP\Media from Windows
sudo smbpasswd -a $USER              # set the share password (typed here, in the terminal)
bash linux-setup/setup-firewall.sh   # LAN-only firewall (recommended)
```

The firewall script has a 5-minute safety timer: open a **new** SSH session to check you still get in, then type
`yes` in the first one. On the Pi's kernel no IPv6 adjustment should be needed. The script only patches
`before6.rules` when the kernel lacks the modules.

## 6. Install the TV app

Follow [install-tv-app.md](install-tv-app.md).

## Everyday use, updating, uninstalling

Same as on the Jetson Nano: see the "Everyday use", "Updating" and "Uninstall" sections of
[install-jetson-nano.md](install-jetson-nano.md). In short:

```bash
journalctl -u homeflix -f            # log
sudo systemctl restart homeflix      # after editing config.yaml
sudo shutdown -h now                 # before unplugging the drive or power
```

## Pi-specific notes

- **Throttling:** `vcgencmd get_throttled` should print `throttled=0x0`. Anything else means undervoltage or heat:
  use the official supply, and a case with a fan or heatsink.
- **Performance:** direct play costs the Pi almost nothing, since it only sends the file. Scanning a big library
  with TMDB takes a while the first time (about 1–2 s per title).
