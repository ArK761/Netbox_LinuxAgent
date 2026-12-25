#!/usr/bin/env bash
# Installer of netbox-linux-agent (systemd service).
#   curl -fsSL https://raw.githubusercontent.com/ArK761/Netbox_LinuxAgent/<version>/agent/install.sh | sudo bash -s -- --url <NetBox agent address>
#   then approve the server in NetBox
#   uninstall: sudo bash install.sh --uninstall         (keeps /etc/netbox-linux-agent.conf)
# It deletes only its own named files, never a directory with content.
set -eu
REPO="https://raw.githubusercontent.com/ArK761/Netbox_LinuxAgent"
REF="0.4.3" MODE=install SETS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --ref) REF="$2"; shift 2 ;;
    --url) SETS+=(--set-url "$2"); shift 2 ;;
    --allow-http) SETS+=(--set ALLOW_HTTP yes); shift ;;
    --uninstall) MODE=uninstall; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
BIN=/usr/local/sbin/netbox-linux-agent
UNIT=/etc/systemd/system/netbox-linux-agent.service

if [ "$MODE" = uninstall ]; then
  systemctl disable --now netbox-linux-agent 2>/dev/null || true
  rm -f /usr/local/sbin/netbox-linux-agent /usr/local/sbin/netbox-linux-agent.old /etc/systemd/system/netbox-linux-agent.service
  systemctl daemon-reload || true
  echo "netbox-linux-agent removed (/etc/netbox-linux-agent.conf and /var/lib/netbox-linux-agent kept)"; exit 0
fi

command -v systemctl >/dev/null || { echo "systemd is required" >&2; exit 1; }
command -v python3 >/dev/null || { echo "python3 is missing, install it first (apt-get install -y python3)" >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 6))' || { echo "python 3.6+ is required" >&2; exit 1; }

here="$(cd "$(dirname "${BASH_SOURCE[0]:-/nonexistent/x}")" 2>/dev/null && pwd || echo /nonexistent)"
get() {  # get <file> <destination> <mode>: from the checkout next to this script, else from GitHub
  if [ -f "$here/../$1" ]; then install -m "$3" "$here/../$1" "$2.new"; else curl -fsSL "$REPO/$REF/$1" -o "$2.new"; chmod "$3" "$2.new"; fi
}
get netbox_linux_agent/agent_dist/netbox-linux-agent "$BIN" 755
get agent/netbox-linux-agent.service "$UNIT" 644
python3 "$BIN.new" --version >/dev/null
mv -f "$BIN.new" "$BIN"
mv -f "$UNIT.new" "$UNIT"
systemctl daemon-reload
systemctl enable netbox-linux-agent >/dev/null 2>&1
echo "netbox-linux-agent $("$BIN" --version) installed"
if [ ${#SETS[@]} -gt 0 ]; then "$BIN" "${SETS[@]}" >/dev/null; fi
if ! grep -q '^NETBOX_URL="..*"' /etc/netbox-linux-agent.conf 2>/dev/null; then
  echo "Now set the address from NetBox: sudo netbox-linux-agent --set-url <address>"; exit 0
fi
systemctl restart netbox-linux-agent
out="$("$BIN" --check 2>&1 || true)"
case "$out" in
  *"not reachable"*|*"plain http"*|*"answered 404"*|*"before the request"*|*"answered 5"*) echo "PROBLEM: $out" >&2; exit 1 ;;
  *"not approved"*) echo "Now approve this server in NetBox: Linux Agent -> Servers" ;;
  *) echo "connected to NetBox" ;;
esac
