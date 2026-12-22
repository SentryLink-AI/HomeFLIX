#!/bin/bash
# HomeFlix installer for Linux: Jetson Nano, Raspberry Pi, Debian and Ubuntu.
#
# One line, as your normal user (not root):
#     curl -fsSL https://raw.githubusercontent.com/SentryLink-AI/HomeFLIX/main/install.sh | bash
#
# It downloads the latest HomeFlix release to ~/homeflix/installer and runs linux-setup/install.sh,
# which installs ffmpeg, mounts your media drive (it asks first, and never formats anything),
# installs the server and starts it at boot. Running it again updates HomeFlix and keeps your
# settings, library and watch progress.
#
# Optional settings, e.g.  curl -fsSL ... | LIBRARY_DIR=/mnt/media/Movies bash
#   HOMEFLIX_ZIP=/path/or/url/HomeFlix.zip    install from a zip you already have
#   MEDIA_MOUNT, LIBRARY_DIR, SKIP_MOUNT, PORT  passed on to linux-setup/install.sh (see that file)
set -euo pipefail

main() {
  local repo="SentryLink-AI/HomeFLIX"
  local dest="$HOME/homeflix/installer"
  local tmp
  [ "$(id -u)" -ne 0 ] || { echo "Run this as your normal user (it uses sudo when needed), not as root or with sudo." >&2; exit 1; }
  command -v curl >/dev/null || { echo "curl is needed: sudo apt-get install -y curl" >&2; exit 1; }

  printf '\n\033[1;36mHomeFlix installer\033[0m\n\n'
  tmp="$(mktemp -d)"
  echo "Downloading HomeFlix..."
  if [ -n "${HOMEFLIX_ZIP:-}" ] && [ -f "$HOMEFLIX_ZIP" ]; then
    cp "$HOMEFLIX_ZIP" "$tmp/hf.zip"
  elif curl -fsSL -o "$tmp/hf.zip" "${HOMEFLIX_ZIP:-https://github.com/$repo/releases/latest/download/HomeFlix.zip}"; then
    echo "   got the latest release"
  else
    echo "   no release found, using the latest source from GitHub"
    curl -fsSL -o "$tmp/hf.zip" "https://github.com/$repo/archive/refs/heads/main.zip"
  fi

  mkdir -p "$tmp/x"
  if command -v unzip >/dev/null; then
    unzip -q "$tmp/hf.zip" -d "$tmp/x"
  elif command -v python3 >/dev/null; then
    python3 -m zipfile -e "$tmp/hf.zip" "$tmp/x"
  else
    sudo apt-get install -y -qq unzip >/dev/null && unzip -q "$tmp/hf.zip" -d "$tmp/x"
  fi
  local found
  found="$(find "$tmp/x" -path '*/linux-setup/install.sh' | head -n 1)"
  [ -n "$found" ] || { echo "The download doesn't look like a HomeFlix release." >&2; rm -rf "$tmp"; exit 1; }

  # Keep the installer files (Samba and firewall helpers live there too); replace an older copy.
  rm -rf "$dest"
  mkdir -p "$dest"
  cp -a "$(dirname "$(dirname "$found")")/." "$dest/"
  rm -rf "$tmp"
  echo "   files are in $dest"

  # Piped into bash, stdin is this script: give the installer the terminal for its questions.
  if [ -r /dev/tty ] && { : </dev/tty; } 2>/dev/null; then
    exec bash "$dest/linux-setup/install.sh" </dev/tty
  else
    exec bash "$dest/linux-setup/install.sh"
  fi
}

main "$@"
