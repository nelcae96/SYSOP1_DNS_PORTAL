#!/bin/bash
set -euo pipefail
[[ $EUID == 0 ]] || { echo 'Run with sudo'; exit 1; }

# Read the entire function before removing the directory containing this script.
uninstall() {
  if [[ -f /etc/systemd/system/sysop1-dns.service ]] || systemctl cat sysop1-dns.service >/dev/null 2>&1; then
    systemctl disable --now sysop1-dns.service
  fi
  rm -f /etc/systemd/system/sysop1-dns.service
  systemctl daemon-reload
  cd /
  rm -rf -- /opt/sysop1-dns /etc/sysop1-dns
  echo 'SYSOP1 DNS Portal removed. Pi-hole and its DNS records are unchanged.'
}

echo 'This removes the portal, student CSV and stored API credentials.'
read -r -p 'Continue? [y/N] ' answer
case "$answer" in
  y|Y|yes|YES) uninstall ;;
  *) echo 'Cancelled.' ;;
esac
