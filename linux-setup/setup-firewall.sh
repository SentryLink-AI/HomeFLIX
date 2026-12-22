#!/bin/bash
# Recommended: a LAN-only firewall (ufw). Allows your home network to reach SSH (22),
# HomeFlix (8765), Samba (445) and mDNS; blocks everything else coming in (IPv4 and IPv6).
#     bash linux-setup/setup-firewall.sh
# Safety net: if something goes wrong and you lose access, ufw turns itself off after 5 minutes
# unless you confirm at the end.
set -euo pipefail
PORT="$(awk '/^port:/{print $2}' "$HOME/homeflix/server/config.yaml" 2>/dev/null || true)"; PORT="${PORT:-8765}"
SUBNET="${FORCE_SUBNET:-$(ip -o -4 route show scope link | awk '!/docker|br-|l4tbr|virbr/{print $1; exit}')}"
[ -n "$SUBNET" ] || { echo "Couldn't detect your home network. Re-run with FORCE_SUBNET=192.168.x.0/24."; exit 1; }
echo "Home network: $SUBNET   (allowed: SSH 22, HomeFlix $PORT, Samba 445, mDNS 5353/udp)"
read -r -p "Enable the firewall? [y/N] " a; [[ "$a" =~ ^[Yy] ]] || exit 0

sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq ufw >/dev/null

# Jetson Nano (and other older kernels) lack the IPv6 'rt'/'hl' netfilter matches that ufw's
# default IPv6 rules use; without this patch ufw's IPv6 rules fail to load.
hl_supported() {
  sudo modprobe -q ip6t_hl 2>/dev/null && return 0
  if [ -r /proc/config.gz ]; then zcat /proc/config.gz | grep -q '^CONFIG_IP6_NF_MATCH_HL=y'; return; fi
  return 0  # can't tell: assume a normal kernel
}
if ! hl_supported; then
  echo "Kernel lacks ip6t_hl/ip6t_rt: adapting /etc/ufw/before6.rules (original kept as before6.rules.orig)"
  sudo cp -n /etc/ufw/before6.rules /etc/ufw/before6.rules.orig
  sudo sed -i -e '/-m rt --rt-type 0 -j DROP/s/^/# (kernel lacks ip6t_rt) /' -e 's/ -m hl --hl-eq [0-9]*//' /etc/ufw/before6.rules
fi

sudo ufw --force reset >/dev/null
sudo ufw default deny incoming >/dev/null
sudo ufw default allow outgoing >/dev/null
for p in 22 "$PORT" 445; do sudo ufw allow from "$SUBNET" to any port "$p" proto tcp comment "HomeFlix LAN" >/dev/null; done
sudo ufw allow from "$SUBNET" to any port 5353 proto udp comment "mDNS" >/dev/null
sudo ufw allow from fe80::/10 to any port 5353 proto udp comment "mDNS (IPv6 link-local)" >/dev/null

sudo systemd-run --unit=homeflix-ufw-safety --on-active=300 /usr/sbin/ufw disable >/dev/null 2>&1 || true
sudo ufw --force enable
sudo ufw status verbose | head -20
echo
echo "Check NOW from another device that you can still reach this machine"
echo "(SSH, and the TV app or http://<this-ip>:$PORT/api/health)."
read -r -p "Everything still works? Type yes to keep the firewall: " a
if [ "$a" = "yes" ]; then
  sudo systemctl stop homeflix-ufw-safety.timer 2>/dev/null || true
  echo "Firewall kept and enabled at boot."
else
  sudo ufw disable; sudo systemctl stop homeflix-ufw-safety.timer 2>/dev/null || true
  echo "Firewall turned off again; nothing else changed."
fi
