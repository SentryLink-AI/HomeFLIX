#!/bin/bash
# HomeFlix server installer for Linux: Jetson Nano (JetPack 4.x / Ubuntu 18.04),
# Raspberry Pi OS (Bookworm, 64-bit recommended), Ubuntu/Debian.
#
# Run it as the normal user that should own HomeFlix (not as root), from the release folder:
#     bash linux-setup/install.sh
#
# What it does (safe to re-run; it asks before changing anything about your drive):
#   1. installs ffmpeg, avahi (mDNS) and the right filesystem driver with apt
#   2. optionally mounts your media drive at /mnt/media by UUID with "nofail"
#      (it NEVER formats or repartitions anything)
#   3. installs the server into ~/homeflix/server with its own Python virtual environment
#      (system Python if it's 3.10+, otherwise a private Python 3.12 via uv; system Python is untouched)
#   4. writes ~/homeflix/server/config.yaml and a systemd service that starts at boot,
#      with your media folder read-only for the server process
#
# Options (environment variables):
#   MEDIA_MOUNT=/mnt/media      where the drive gets mounted
#   LIBRARY_DIR=<mount>/Media   folder HomeFlix reads (movies and series, any layout); if the drive has no
#                               Media folder but already holds files, the whole drive is used
#   SKIP_MOUNT=1                don't touch fstab; use LIBRARY_DIR as-is (already mounted / on the SD card)
#   PORT=8765                   HTTP port
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$HERE/../server"
HF_USER="$(id -un)"
HF_GROUP="$(id -gn)"
HF_UID="$(id -u)"
HF_GID="$(id -g)"
APP="$HOME/homeflix"
MEDIA_MOUNT="${MEDIA_MOUNT:-/mnt/media}"
LIBRARY_DIR_GIVEN="${LIBRARY_DIR:+1}"
LIBRARY_DIR="${LIBRARY_DIR:-$MEDIA_MOUNT/Media}"
# Database and poster cache stay on the system disk: if the media drive ever stalls, the server
# (and the TV app's menus) keep working. They're small (tens of MB).
DATA_DIR="${DATA_DIR:-$HOME/homeflix/data}"
PORT="${PORT:-8765}"

say()  { printf '\n\033[1;33m== %s\033[0m\n' "$*"; }
ok()   { printf '   \033[32m✔\033[0m %s\n' "$*"; }
warn() { printf '   \033[33m!\033[0m %s\n' "$*"; }
die()  { printf '\n\033[31mError:\033[0m %s\n' "$*" >&2; exit 1; }
ask()  { local a; read -r -p "   $1 [y/N] " a; [[ "$a" =~ ^[Yy] ]]; }

[ "$HF_UID" -ne 0 ] || die "Run this as your normal user (it uses sudo when needed), not as root."
[ -f "$SRC/pyproject.toml" ] || die "Can't find the server folder next to linux-setup/. Run it from the extracted release."
sudo -v || die "This user needs sudo rights."

# ------------------------------------------------------------------ system
say "System"
MODEL="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo "generic Linux")"
. /etc/os-release
ok "$MODEL · $PRETTY_NAME · $(uname -m)"
[ -f /etc/nv_tegra_release ] && ok "JetPack: $(head -1 /etc/nv_tegra_release | cut -c1-60)"
MEM_MB=$(awk '/MemTotal/{print int($2/1024)}' /proc/meminfo)
ok "RAM: ${MEM_MB} MB"

say "Packages (apt)"
export DEBIAN_FRONTEND=noninteractive
if ! sudo apt-get update -qq; then
  warn "apt-get update reported errors. If it mentions a list file that 'could not be parsed',"
  warn "delete that file in /var/lib/apt/lists/ and re-run this script."
fi
PKGS="ffmpeg avahi-daemon curl ca-certificates"
sudo apt-get install -y -qq $PKGS >/dev/null
ok "ffmpeg $(ffprobe -version 2>/dev/null | head -1 | awk '{print $3}'), avahi, curl"

# ------------------------------------------------------------------ media drive
say "Media drive"
if [ "${SKIP_MOUNT:-0}" = "1" ]; then
  ok "SKIP_MOUNT=1: using $LIBRARY_DIR as it is"
elif mountpoint -q "$MEDIA_MOUNT"; then
  ok "$MEDIA_MOUNT is already mounted ($(findmnt -n -o SOURCE,FSTYPE "$MEDIA_MOUNT"))"
else
  echo "   Drives and partitions on this machine:"
  lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINT | sed 's/^/     /'
  echo
  # Suggest the partition when there is exactly one with a usable filesystem outside the system disk.
  ROOT_DISK="$(lsblk -no PKNAME "$(findmnt -n -o SOURCE /)" 2>/dev/null | head -n 1 || true)"
  SUGGEST="$(lsblk -brno NAME,TYPE,SIZE,FSTYPE,PKNAME,MOUNTPOINT 2>/dev/null | awk -v rd="$ROOT_DISK" \
    '$2=="part" && $3>2e9 && $4 ~ /^(ntfs|exfat|vfat|ext4|ext3|xfs|btrfs)$/ && $5!=rd && $6 !~ /^(\/|\/boot.*|\[SWAP\])$/ {print $1}')"
  [ "$(printf '%s\n' "$SUGGEST" | grep -c .)" = "1" ] || SUGGEST=""
  echo "   Type the NAME of the partition that holds (or will hold) your media, e.g. sda1."
  if [ -n "$SUGGEST" ]; then
    echo "   Press Enter for $SUGGEST (the only external drive found), or type 'none' to skip mounting."
    read -r -p "   Partition [$SUGGEST]: " PART
    PART="${PART:-$SUGGEST}"
    [ "$PART" != "none" ] || PART=""
  else
    echo "   Leave it empty to skip mounting (then media lives in $LIBRARY_DIR on the system disk)."
    read -r -p "   Partition: " PART
  fi
  if [ -n "$PART" ]; then
    DEV="/dev/${PART#/dev/}"
    [ -b "$DEV" ] || die "$DEV is not a block device."
    UUID="$(sudo blkid -s UUID -o value "$DEV" || true)"
    FSTYPE="$(sudo blkid -s TYPE -o value "$DEV" || true)"
    [ -n "$UUID" ] && [ -n "$FSTYPE" ] || die "$DEV has no filesystem. Format it yourself first (this script never formats)."
    case "$FSTYPE" in
      ntfs)  sudo apt-get install -y -qq ntfs-3g >/dev/null
             OPTS="uid=$HF_UID,gid=$HF_GID,dmask=022,fmask=133,windows_names,big_writes,noatime,nofail,x-systemd.device-timeout=15s"; FSDRV=ntfs-3g ;;
      exfat) sudo apt-get install -y -qq exfat-fuse >/dev/null 2>&1 || sudo apt-get install -y -qq exfatprogs >/dev/null 2>&1 || true
             OPTS="uid=$HF_UID,gid=$HF_GID,dmask=022,fmask=133,noatime,nofail,x-systemd.device-timeout=15s"; FSDRV=exfat
             [ -f /etc/nv_tegra_release ] && warn "exFAT on a Jetson can freeze under heavy use (kernel FUSE bug); NTFS or ext4 is safer. See docs/install-jetson-nano.md." ;;
      vfat)  OPTS="uid=$HF_UID,gid=$HF_GID,dmask=022,fmask=133,nofail,x-systemd.device-timeout=15s"; FSDRV=vfat ;;
      ext4|ext3|xfs|btrfs) OPTS="defaults,noatime,nofail,x-systemd.device-timeout=15s"; FSDRV="$FSTYPE" ;;
      *) die "Filesystem '$FSTYPE' isn't supported by this script. Use ext4, NTFS or exFAT." ;;
    esac
    echo "   $DEV  UUID=$UUID  ($FSTYPE)  ->  $MEDIA_MOUNT"
    ask "Mount it at $MEDIA_MOUNT now and at every boot (adds a line to /etc/fstab; a backup is kept)?" || die "Stopped; nothing was changed."
    sudo cp -n /etc/fstab /etc/fstab.before-homeflix
    if ! grep -q "UUID=$UUID" /etc/fstab; then
      echo "UUID=$UUID  $MEDIA_MOUNT  $FSDRV  $OPTS  0  0" | sudo tee -a /etc/fstab >/dev/null
    fi
    sudo mkdir -p "$MEDIA_MOUNT"
    # Desktop systems may have auto-mounted it elsewhere; free it first.
    for m in $(findmnt -n -o TARGET "$DEV" 2>/dev/null); do sudo umount "$m" || true; done
    sudo systemctl daemon-reload 2>/dev/null || true
    sudo mount "$MEDIA_MOUNT" || die "Mount failed. If it's NTFS from Windows, eject it properly in Windows (or turn off Fast Startup) and try again."
    ok "mounted ($(findmnt -n -o SOURCE,FSTYPE "$MEDIA_MOUNT")); the system still boots if the drive is unplugged (nofail)"
    if [[ "$FSTYPE" =~ ^(ext4|ext3|xfs|btrfs)$ ]]; then sudo chown "$HF_USER:$HF_GROUP" "$MEDIA_MOUNT"; fi
  else
    warn "no drive selected"
    if ! mountpoint -q "$MEDIA_MOUNT"; then
      LIBRARY_DIR="${LIBRARY_DIR/#$MEDIA_MOUNT/$HOME/media}"
      warn "media folder: $LIBRARY_DIR (on the system disk; fine for testing, use a drive for real use)"
    fi
  fi
fi
# Jetson (L4T) kernels carry an Android FUSE patch that can deadlock ntfs-3g under load (the whole drive
# freezes). Install the workaround (linux-setup/jetson-fuse-fix) and remount so it takes effect.
if [ -f /etc/nv_tegra_release ] && [ "$(findmnt -n -o FSTYPE "$MEDIA_MOUNT" 2>/dev/null)" = "fuseblk" ] \
   && [ "$(findmnt -n -o SOURCE "$MEDIA_MOUNT" | xargs -r sudo blkid -s TYPE -o value)" = "ntfs" ]; then
  sudo bash "$HERE/jetson-fuse-fix/install.sh" >/dev/null
  if ! pgrep -f ntfs-3g.distrib >/dev/null; then
    sudo systemctl stop homeflix smbd 2>/dev/null || true
    sudo umount "$MEDIA_MOUNT" && sudo mount "$MEDIA_MOUNT" || die "Remount failed; reboot and run this script again."
  fi
  ok "Jetson NTFS deadlock workaround active"
fi
# A drive that already holds movies but has no Media folder: use the whole drive (read-only for HomeFlix).
if [ -z "$LIBRARY_DIR_GIVEN" ] && [ "${SKIP_MOUNT:-0}" != "1" ] && mountpoint -q "$MEDIA_MOUNT" && [ ! -d "$LIBRARY_DIR" ] \
   && [ -n "$(ls -A "$MEDIA_MOUNT" 2>/dev/null | grep -vE '^(System Volume Information|\$RECYCLE\.BIN|lost\+found|homeflix-data)$' || true)" ]; then
  LIBRARY_DIR="$MEDIA_MOUNT"
  ok "the drive already has files and no Media folder, so HomeFlix will read the whole drive"
fi
for d in "$LIBRARY_DIR" "$DATA_DIR"; do
  if [ ! -d "$d" ]; then mkdir -p "$d" 2>/dev/null || sudo install -d -o "$HF_USER" -g "$HF_GROUP" "$d"; fi
done
[ -w "$DATA_DIR" ] || die "$DATA_DIR isn't writable by $HF_USER."
ok "library: $LIBRARY_DIR"
ok "data (database, posters): $DATA_DIR"

# ------------------------------------------------------------------ python
say "Python"
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then PY="$(command -v "$c")"; break; fi
done
mkdir -p "$APP/server"
# Copy the server code (keeps an existing .venv, config.yaml and data).
rm -rf "$APP/server/homeflix"
tar -C "$SRC" --exclude=.venv --exclude=data --exclude=config.yaml --exclude=__pycache__ -cf - . | tar -C "$APP/server" -xf -
cd "$APP/server"
if [ -n "$PY" ]; then
  ok "using system $("$PY" --version) ($PY)"
  "$PY" -m venv --help >/dev/null 2>&1 && "$PY" -c 'import ensurepip' 2>/dev/null || sudo apt-get install -y -qq python3-venv >/dev/null
  [ -x .venv/bin/python ] || "$PY" -m venv .venv
  .venv/bin/python -m pip install -q --upgrade pip
  .venv/bin/python -m pip install -q .
else
  ok "system Python is older than 3.10: installing a private Python 3.12 with uv (system Python stays as it is)"
  [ -x "$HOME/.local/bin/uv" ] || curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh >/dev/null
  "$HOME/.local/bin/uv" python install 3.12 >/dev/null
  [ -x .venv/bin/python ] || "$HOME/.local/bin/uv" venv -q -p 3.12 .venv
  "$HOME/.local/bin/uv" pip install -q -p .venv/bin/python .
fi
.venv/bin/python -c "import homeflix, fastapi; print('   \033[32m✔\033[0m HomeFlix', homeflix.__version__, 'installed')"

# ------------------------------------------------------------------ config
say "Configuration"
install -d -m 700 "$APP/secrets"
CREDS="$APP/secrets/tmdb-credentials.txt"
WORKERS=$([ "$MEM_MB" -lt 3000 ] && echo 1 || echo 2)
if [ ! -f config.yaml ]; then
  sed -e "s|@LIBRARY_DIR@|$LIBRARY_DIR|" -e "s|@DATA_DIR@|$DATA_DIR|" -e "s|@CREDS@|$CREDS|" \
      -e "s|@PORT@|$PORT|" -e "s|@WORKERS@|$WORKERS|" -e "s|@NAME@|HomeFlix ($(hostname))|" \
      "$HERE/config.template.yaml" > config.yaml
  ok "wrote $APP/server/config.yaml"
else
  ok "kept your existing config.yaml"
fi
if [ ! -s "$CREDS" ]; then
  echo
  echo "   Posters and descriptions come from TMDB (free account: https://www.themoviedb.org/settings/api)."
  echo "   Paste your TMDB 'API Read Access Token' now (input is hidden), or press Enter to skip"
  echo "   and set it later in the TV app (Settings → TMDB credentials)."
  read -r -s -p "   Token: " TOKEN; echo
  if [ -n "$TOKEN" ]; then (umask 077; printf 'api access token: %s\n' "$TOKEN" > "$CREDS"); ok "saved (chmod 600)"; else touch "$CREDS"; chmod 600 "$CREDS"; warn "skipped"; fi
  unset TOKEN
fi

# ------------------------------------------------------------------ service
say "Service"
MEMMAX=$(( MEM_MB / 2 ))M
if [ "${SKIP_MOUNT:-0}" != "1" ] && mountpoint -q "$MEDIA_MOUNT"; then MOUNT_FOR="$MEDIA_MOUNT"; else MOUNT_FOR=""; fi
sed -e "s|@USER@|$HF_USER|g" -e "s|@GROUP@|$HF_GROUP|g" -e "s|@APP@|$APP|g" \
    -e "s|@LIBRARY_DIR@|$LIBRARY_DIR|g" -e "s|@DATA_DIR@|$DATA_DIR|g" -e "s|@MEMMAX@|$MEMMAX|g" \
    -e "s|@MOUNT@|$MOUNT_FOR|g" \
    "$HERE/homeflix.service.template" > /tmp/homeflix.service
# Without a separate media mount there's nothing to wait for.
[ -n "$MOUNT_FOR" ] || sed -i '/^RequiresMountsFor=/d' /tmp/homeflix.service
sudo install -m 644 /tmp/homeflix.service /etc/systemd/system/homeflix.service
sudo systemctl daemon-reload
sudo systemctl enable homeflix >/dev/null 2>&1
sudo systemctl restart homeflix
sudo systemctl enable --now avahi-daemon >/dev/null 2>&1 || true
for i in $(seq 1 20); do curl -fs "http://127.0.0.1:$PORT/api/health" >/dev/null && break; sleep 1; done
if curl -fs "http://127.0.0.1:$PORT/api/health" >/dev/null; then
  IP="$(hostname -I | awk '{print $1}')"
  ok "HomeFlix is running: http://$IP:$PORT  (also http://$(hostname).local:$PORT)"
else
  die "The service didn't start. See: journalctl -u homeflix -n 50"
fi

cat <<EOF

Done. Next steps:
  • Put movies and series into: $LIBRARY_DIR   (see docs/adding-media.md)
  • Install the TV app (docs/install-tv-app.md); it finds this server by itself
  • Optional: network folder   -> bash $HERE/setup-samba.sh
  • Recommended: LAN-only firewall -> bash $HERE/setup-firewall.sh
  • Logs: journalctl -u homeflix -f      Restart: sudo systemctl restart homeflix
EOF
