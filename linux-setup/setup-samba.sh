#!/bin/bash
# Optional: share the HomeFlix library as a Windows network folder (\\<server>\Media).
# Home network only, password required, no guest access, SMB2+ on port 445 only.
# Run as the same user that ran install.sh:   bash linux-setup/setup-samba.sh
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF="$HOME/homeflix/server/config.yaml"
[ -f "$CONF" ] || { echo "Run linux-setup/install.sh first."; exit 1; }

# The library folder is the first media_roots path in config.yaml.
LIBRARY_DIR="$(awk '/^media_roots:/{f=1;next} f&&/path:/{sub(/.*path: */,"");gsub(/"/,"");print;exit}' "$CONF")"
[ -d "$LIBRARY_DIR" ] || { echo "Library folder not found: $LIBRARY_DIR"; exit 1; }
SUBNET="${FORCE_SUBNET:-$(ip -o -4 route show scope link | awk '!/docker|br-|l4tbr|virbr/{print $1; exit}')}"
[ -n "$SUBNET" ] || { echo "Couldn't detect your home network. Re-run with FORCE_SUBNET=192.168.x.0/24."; exit 1; }
USER_NAME="$(id -un)"
echo "Share:   \\\\$(hostname -I | awk '{print $1}')\\Media  ->  $LIBRARY_DIR"
echo "Allowed: $SUBNET (your home network) only; login: $USER_NAME"
read -r -p "Continue? [y/N] " a; [[ "$a" =~ ^[Yy] ]] || exit 0

sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends samba >/dev/null
sudo cp -n /etc/samba/smb.conf /etc/samba/smb.conf.before-homeflix 2>/dev/null || true
sed -e "s|@SUBNET@|$SUBNET|" -e "s|@LIBRARY_DIR@|$LIBRARY_DIR|" -e "s|@USER@|$USER_NAME|g" \
    "$HERE/smb.conf.template" > /tmp/homeflix-smb.conf
testparm -s /tmp/homeflix-smb.conf >/dev/null 2>&1 || { echo "Samba config check failed"; testparm -s /tmp/homeflix-smb.conf; exit 1; }
sudo install -m 644 /tmp/homeflix-smb.conf /etc/samba/smb.conf
sudo systemctl disable --now nmbd >/dev/null 2>&1 || true
sudo systemctl enable smbd >/dev/null 2>&1
sudo systemctl restart smbd

echo
echo "Now choose the network-folder password for '$USER_NAME' (it's separate from the login password):"
sudo smbpasswd -a "$USER_NAME"
echo
echo "Done. In Windows File Explorer's address bar type:  \\\\$(hostname -I | awk '{print $1}')\\Media"
echo "and sign in as $USER_NAME with the password you just chose."
