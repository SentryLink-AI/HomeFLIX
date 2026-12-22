#!/bin/bash
# Installs the ntfs-3g deadlock workaround for NVIDIA Jetson kernels (see ntfs3g-canonical-fix.c).
#     sudo bash linux-setup/jetson-fuse-fix/install.sh            install (safe to re-run)
#     sudo bash linux-setup/jetson-fuse-fix/install.sh --remove   undo
# The original /bin/ntfs-3g is kept (dpkg-divert) as /bin/ntfs-3g.distrib, so apt updates still work.
# Takes effect the next time the drive is mounted (reboot, or umount + mount).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB=/usr/local/lib/homeflix/ntfs3g-canonical-fix.so
[ "$(id -u)" = 0 ] || { echo "Run with sudo."; exit 1; }

if [ "${1:-}" = "--remove" ]; then
  if dpkg-divert --list /bin/ntfs-3g | grep -q distrib; then
    rm -f /bin/ntfs-3g
    dpkg-divert --local --rename --remove /bin/ntfs-3g
  fi
  rm -f "$LIB"
  echo "Removed. Remount the drive (or reboot) to use the plain ntfs-3g again."
  exit 0
fi

command -v gcc >/dev/null || apt-get install -y -qq gcc libc6-dev >/dev/null
install -d /usr/local/lib/homeflix
gcc -O2 -Wall -shared -fPIC -o "$LIB.new" "$HERE/ntfs3g-canonical-fix.c" -ldl
mv "$LIB.new" "$LIB"

if ! dpkg-divert --list /bin/ntfs-3g | grep -q distrib; then
  dpkg-divert --local --rename --divert /bin/ntfs-3g.distrib --add /bin/ntfs-3g
fi
cat > /bin/ntfs-3g <<EOF
#!/bin/sh
# HomeFlix: ntfs-3g with the Jetson FUSE_CANONICAL_PATH deadlock workaround (linux-setup/jetson-fuse-fix).
LD_PRELOAD=$LIB exec /bin/ntfs-3g.distrib "\$@"
EOF
chmod 755 /bin/ntfs-3g
/bin/ntfs-3g --version 2>&1 | head -1
echo "Installed. It takes effect the next time the drive is mounted."
