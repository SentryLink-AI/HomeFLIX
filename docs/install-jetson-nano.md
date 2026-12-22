# Install the server on a Jetson Nano

Works on the Jetson Nano **2GB** and **4GB** Developer Kits with NVIDIA's standard SD card image
(JetPack 4.6.x, Ubuntu 18.04). Tested on a Nano 2GB with JetPack 4.6.1 and a 1 TB USB hard drive (NTFS):
it direct-played 1080p files to the TV with the Nano about 90% idle.

## What you need

- Jetson Nano with JetPack already flashed and set up (user name, password, network). If you're starting
  from scratch, follow NVIDIA's "Getting Started" guide for your kit, then come back here.
- A **good power supply**: the 2GB kit needs a 5 V / 3 A USB-C supply; the 4GB kit is best on a 5 V / 4 A barrel
  supply (with the J48 jumper). Undervoltage causes random freezes, especially with a hard drive attached.
- A USB hard drive or SSD with your media. NTFS, exFAT and ext4 all work. **A 2.5" drive powered from the Nano can
  brown out the board: a powered USB hub or a drive with its own power supply is safer.**
- **Ethernet** is strongly recommended. The Nano's Wi-Fi works for one stream but is slow for copying media.

## 1. Connect to the Nano

From your PC, open PowerShell (Windows) or a terminal (Mac/Linux):

```bash
ssh YOURUSER@NANO-IP
```

Find `NANO-IP` in your router's list of devices, or try `ssh YOURUSER@HOSTNAME.local` (the host name you chose
during setup). Type your password when asked: it's typed into the terminal, not shown.

## 2. Plug in the media drive and install (one command)

In the SSH session on the Nano:

```bash
curl -fsSL https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.sh | bash
```

It downloads the latest release to `~/homeflix/installer` and runs the installer. You answer three things:
the drive (press **Enter** if it suggests the right one), **y** to mount it, and your TMDB token (or **Enter** to
skip). That's it.

<details>
<summary>Prefer not to pipe a script from the internet? Install from the release zip instead.</summary>

Download `HomeFlix.zip` from the [Releases page](https://github.com/SentryLink-AI/HomeFLIX/releases/latest), then from
your PC:

```powershell
scp HomeFlix.zip YOURUSER@NANO-IP:~/
```

and on the Nano:

```bash
unzip HomeFlix.zip && cd HomeFlix-*/
bash linux-setup/install.sh
```
</details>

## 3. What the installer does

Step by step (it asks before anything that touches your drive):

1. **Packages:** installs `ffmpeg`, `avahi-daemon` (so the TV can find the Nano by itself) and `curl`.
2. **Media drive:** lists your drives, for example:
   ```
   NAME          SIZE FSTYPE LABEL   UUID                  MOUNTPOINT
   sda           931G
   └─sda1        931G ntfs   Media   0123456789ABCDEF      /media/you/Media
   mmcblk0      59.5G
   └─mmcblk0p1  59.2G ext4           …                     /
   ```
   If there's only one external drive, it suggests it (press Enter). Otherwise type the partition name (here
   `sda1`) and confirm. It's added to `/etc/fstab` by UUID with `nofail`, so it's
   mounted at `/mnt/media` at every boot, and the Nano still boots if the drive is unplugged. A backup of the old
   file is kept as `/etc/fstab.before-homeflix`. **It never formats anything.**
3. **Python:** Ubuntu 18.04 ships Python 3.6, which is too old. The installer downloads a private Python 3.12
   with `uv` into your home folder. The system Python is left exactly as it is (JetPack tools need it).
4. **Server:** installed into `~/homeflix/server`, config written to `~/homeflix/server/config.yaml`.
   On a 2 GB Nano it probes one file at a time to save RAM.
5. **TMDB token:** paste it (hidden input) or press Enter to set it later in the TV app.
6. **Service:** `homeflix.service` starts at boot, waits for the drive, and runs with your media folder
   **read-only**. The memory cap is half of RAM.

When it finishes it prints `HomeFlix is running: http://NANO-IP:8765`.

**Where things are:**

| | |
|---|---|
| Your library (put media here) | `/mnt/media/Media`, or the whole drive (see below) |
| Database, posters cache | `~/homeflix/data` (small; on the SD card so the server keeps answering even if the drive stalls) |
| Config | `~/homeflix/server/config.yaml` |
| TMDB token | `~/homeflix/secrets/tmdb-credentials.txt` (readable only by you) |

Drive already full of movies? If it has no `Media` folder, HomeFlix simply reads the whole drive. To use one
folder instead (say `/mnt/media/Movies`), add it in the TV app (**Settings → Media folders**), or install with
`curl -fsSL https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.sh | LIBRARY_DIR=/mnt/media/Movies bash`.

## 4. Optional: a network folder (Samba)

To copy media from Windows with File Explorer:

```bash
cd ~/homeflix/installer              # or the release folder, if you installed from the zip
bash linux-setup/setup-samba.sh
sudo smbpasswd -a $USER      # choose a password for the share (you type it here, in the terminal)
```

Then on Windows: File Explorer → address bar → `\\NANO-IP\Media`. The share only accepts your home network.

Or use the **HomeFlix Transfer** dashboard on Windows (`windows-transfer/README.md`): it shows what's already
on the Nano, copies over SSH, resumes interrupted copies and refuses to copy if the drive isn't mounted.

## 5. Recommended: LAN-only firewall

```bash
cd ~/homeflix/installer              # or the release folder
bash linux-setup/setup-firewall.sh
```

It allows SSH (22), HomeFlix (8765), Samba (445) and device discovery (mDNS) **from your home network only**, and
blocks everything else coming in. The Nano's kernel lacks two IPv6 firewall modules that ufw's defaults use; the
script detects this and adapts `/etc/ufw/before6.rules` (original kept as `before6.rules.orig`).

Safety net: the firewall turns itself off after 5 minutes unless you open a **new** SSH session to check that you
still get in, then type `yes` in the first one.

## 6. Install the TV app

Follow [install-tv-app.md](install-tv-app.md).

## Everyday use

```bash
journalctl -u homeflix -f            # live log (Ctrl+C to leave)
sudo systemctl restart homeflix      # after editing config.yaml
systemctl status homeflix            # is it running?
sudo shutdown -h now                 # before unplugging power or the drive
```

**Moving the drive to Windows and back:** `sudo shutdown -h now` (or `sudo systemctl stop homeflix && sudo umount
/mnt/media`) before you unplug it. On Windows, always **eject** it before unplugging, and turn off Windows *Fast
Startup* if you use NTFS. Otherwise Linux may refuse to mount it ("unclean file system").

## Nano-specific notes

- **NTFS drive freezing under load (fixed automatically):** JetPack 4's kernel carries an Android FUSE patch
  (`FUSE_CANONICAL_PATH`). `ntfs-3g` doesn't support that request, and the kernel then looks up a path in an
  uninitialized buffer. Now and then that lands on the drive itself and deadlocks the driver: copying, playing and
  scanning all freeze until a reboot. It's most likely under heavy use, like copying over the network while
  watching. The installer detects a Jetson with an NTFS drive and installs a small fix from
  `linux-setup/jetson-fuse-fix/`: a preload library that answers that request safely. It's reversible with
  `sudo bash ~/homeflix/installer/linux-setup/jetson-fuse-fix/install.sh --remove`. Check that it's active with
  `pgrep -af ntfs-3g.distrib`. **exFAT** drives (`exfat-fuse`) have the same kernel problem and no fix here, so use
  NTFS or ext4 on a Jetson.

- **"Could not be parsed" during `apt-get update`:** a list file in `/var/lib/apt/lists/` is corrupt (common
  after a power cut). Delete the file it names and run the installer again.
- **SD card wear:** only the small database and poster cache (tens of MB) are written to the SD card. Your media
  stays on the drive.
- **Don't upgrade Ubuntu** (`do-release-upgrade`) on a Jetson: JetPack 4 only supports 18.04. Normal
  `sudo apt upgrade` is fine.
- **Changing the password:** `passwd`. Also consider switching SSH to key-only login once you have a key set up
  (`windows-transfer/README.md` shows how to create one).
- **Hardware video encoding (NVENC/NVDEC)** isn't used: HomeFlix doesn't transcode yet.

## Updating

Run the same command again:

```bash
curl -fsSL https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.sh | bash
```

It keeps your config, database and token, and asks nothing about the drive if `/mnt/media` is already mounted.
(Installed from the zip? Copy the new release over and run `bash linux-setup/install.sh` again.)

## Uninstall

```bash
sudo bash ~/homeflix/installer/linux-setup/jetson-fuse-fix/install.sh --remove   # only if it was installed
sudo systemctl disable --now homeflix
sudo rm /etc/systemd/system/homeflix.service && sudo systemctl daemon-reload
rm -rf ~/homeflix                            # the server, config, token, database and posters cache (NOT your media)
```

To undo the mount, restore `/etc/fstab.before-homeflix`. To turn off the firewall, run `sudo ufw disable`.
