#!/usr/bin/env bash
# Installer of netbox-linux-agent (systemd service). NetBox shows the ready command after you add a server.
#   sudo bash install.sh --url https://<netbox>/api/plugins/linux-agent/agent/ [--ref 0.1.0] [--key KEY] [--insecure] [--ca FILE] [--allow-http] [--read-only]
#   sudo bash install.sh --uninstall [--purge]
set -eu
REPO="https://raw.githubusercontent.com/ArK761/Netbox_LinuxAgent"
REF="main" URL="" KEY="" MODE=install PURGE=0 SETS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --url) URL="$2"; shift 2 ;;
    --key) KEY="$2"; shift 2 ;;
    --ref) REF="$2"; shift 2 ;;
    --ca) SETS+=(--set CA_FILE "$2"); shift 2 ;;
    --insecure) SETS+=(--set INSECURE yes); shift ;;
    --allow-http) SETS+=(--set ALLOW_HTTP yes); shift ;;
    --read-only) SETS+=(--set ALLOW_UPDATES no); shift ;;
    --uninstall) MODE=uninstall; shift ;;
    --purge) PURGE=1; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
BIN=/usr/local/sbin/netbox-linux-agent
UNIT=/etc/systemd/system/netbox-linux-agent.service

if [ "$MODE" = uninstall ]; then
  systemctl disable --now netbox-linux-agent 2>/dev/null || true
  rm -f "$BIN" "$UNIT"; systemctl daemon-reload || true
  if [ "$PURGE" = 1 ]; then rm -rf /etc/netbox-linux-agent.conf /var/lib/netbox-linux-agent; fi
  echo "netbox-linux-agent removed"; exit 0
fi

command -v systemctl >/dev/null || { echo "systemd is required" >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 is missing, install it first" >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 6))' || { echo "python 3.6+ is required" >&2; exit 1; }

here="$(cd "$(dirname "${BASH_SOURCE[0]:-/nonexistent/x}")" 2>/dev/null && pwd || echo /nonexistent)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
get() {  # from the checkout next to this script, else from GitHub
  if [ -f "$here/../$1" ]; then cp "$here/../$1" "$tmp/$2"; else curl -fsSL "$REPO/$REF/$1" -o "$tmp/$2"; fi
}
get netbox_linux_agent/agent_dist/netbox-linux-agent agent
get agent/netbox-linux-agent.service unit
python3 "$tmp/agent" --version >/dev/null
install -m 755 "$tmp/agent" "$BIN"
install -m 644 "$tmp/unit" "$UNIT"
if [ -n "$URL" ]; then SETS+=(--set NETBOX_URL "$URL"); fi
if [ -z "$KEY" ] && [ -n "$URL" ] && [ -r /dev/tty ]; then
  read -r -s -p "Key of this server (from NetBox, Enter = keep): " KEY </dev/tty || true; echo
fi
if [ -n "$KEY" ]; then SETS+=(--set KEY "$KEY"); fi
if [ ${#SETS[@]} -gt 0 ]; then "$BIN" "${SETS[@]}" >/dev/null; fi
systemctl daemon-reload
systemctl enable netbox-linux-agent >/dev/null 2>&1
systemctl restart netbox-linux-agent
echo "netbox-linux-agent $("$BIN" --version) installed. Log: journalctl -u netbox-linux-agent"
