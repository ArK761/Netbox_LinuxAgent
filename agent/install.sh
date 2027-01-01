#!/usr/bin/env bash
# Installer of netbox-linux-agent (systemd service).
#   curl -fsSL https://raw.githubusercontent.com/ArK761/Netbox_LinuxAgent/<version>/agent/install.sh | sudo bash -s -- --url <NetBox agent address>
#   then approve the server in NetBox
#   uninstall: sudo bash install.sh --uninstall         (keeps /etc/netbox-linux-agent.conf)
# It puts here only a small script that tells NetBox the name of this server and waits. The whole agent comes from NetBox
# after somebody approved the server there, its fingerprint is checked and it takes the place of the script.
# It deletes only its own named files, never a directory with content.
set -eu
MODE=install URL="" HTTP=no
while [ $# -gt 0 ]; do
  case "$1" in
    --url) URL="${2%/}/"; shift 2 ;;
    --allow-http) HTTP=yes; shift ;;
    --uninstall) MODE=uninstall; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done
[ "$(id -u)" = 0 ] || { echo "run as root (sudo)" >&2; exit 1; }
BIN=/usr/local/sbin/netbox-linux-agent
UNIT=/etc/systemd/system/netbox-linux-agent.service
CONF=/etc/netbox-linux-agent.conf
STATE=/run/netbox-linux-agent.state

if [ "$MODE" = uninstall ]; then
  systemctl disable --now netbox-linux-agent 2>/dev/null || true
  rm -f /usr/local/sbin/netbox-linux-agent /usr/local/sbin/netbox-linux-agent.old /etc/systemd/system/netbox-linux-agent.service
  [ ! -f /etc/motd.d/netbox-linux-agent ] || : >/etc/motd.d/netbox-linux-agent  # the notice after a login
  nobody=/etc/ssh/sshd_config.d/00-netbox-linux-agent-nobody.conf
  if [ -s "$nobody" ]; then  # a list of the accounts nobody would keep any more
    : >"$nobody"; systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || true
  fi
  systemctl daemon-reload || true
  [ ! -f /etc/ssh/sshd_config.d/00-netbox-linux-agent.conf ] || echo "kept: /etc/ssh/sshd_config.d/00-netbox-linux-agent.conf (root over SSH)"
  [ ! -f /etc/ssh/sshd_config.d/00-netbox-ssh.conf ] || echo "kept: /etc/ssh/sshd_config.d/00-netbox-ssh.conf and the block in /etc/pam.d/sshd (persons with a code from the phone cannot log in without the agent file, root can)"
  echo "netbox-linux-agent removed (/etc/netbox-linux-agent.conf and /var/lib/netbox-linux-agent kept)"; exit 0
fi

command -v systemctl >/dev/null || { echo "systemd is required" >&2; exit 1; }
command -v curl >/dev/null || { echo "curl is required" >&2; exit 1; }
[ -z "$URL" ] || [[ "$URL" =~ ^https?://[][A-Za-z0-9:/._~%-]+/$ ]] || { echo "bad address: $URL" >&2; exit 2; }

cat >"$UNIT.new" <<'SERVICE'
[Unit]
Description=NetBox Linux agent (inventory and package updates)
# not network-online.target: after a boot it may take two minutes, the agent tries on its own
After=network.target

[Service]
Type=simple
ExecStart=/usr/local/sbin/netbox-linux-agent
Restart=always
RestartSec=30
# a restart of the agent must never kill a running apt / dnf
KillMode=process

[Install]
WantedBy=multi-user.target
SERVICE
chmod 644 "$UNIT.new"
mv -f "$UNIT.new" "$UNIT"
systemctl daemon-reload

if [ -f "$BIN" ] && head -n 1 "$BIN" | grep -q python && "$BIN" --version >/dev/null 2>&1; then  # the whole agent is here and works
  [ "$HTTP" = no ] || "$BIN" --set ALLOW_HTTP yes >/dev/null
  [ -z "$URL" ] || "$BIN" --set-url "$URL" >/dev/null
  systemctl enable netbox-linux-agent >/dev/null 2>&1 || true
  systemctl restart netbox-linux-agent
  echo "netbox-linux-agent $("$BIN" --version) is already here. A newer one is offered by NetBox: Linux Agent -> Servers"
  exit 0
fi

umask 077
touch "$CONF"; chmod 600 "$CONF"
have() { grep -q "^$1=\"..*\"" "$CONF"; }
save() {  # save <name> <value>: only characters checked above
  if grep -q "^$1=" "$CONF"; then sed -i "s|^$1=.*|$1=\"$2\"|" "$CONF"; else printf '%s="%s"\n' "$1" "$2" >>"$CONF"; fi
}
[ -z "$URL" ] || save NETBOX_URL "$URL"
[ "$HTTP" = no ] || save ALLOW_HTTP yes
have NETBOX_URL || { echo "the address is missing: --url <address from NetBox>" >&2; exit 2; }
have KEY || save KEY "$(head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n')"  # only a temporary name until NetBox gives a token

cat >"$BIN.new" <<'STARTER'
#!/usr/bin/env bash
# netbox-linux-agent, the first part: tells NetBox the name and the system of this server and waits for the approval there.
# Then it downloads the whole agent from NetBox, checks its fingerprint and lets it take this place. It reads and does nothing else.
set -u
[ $# = 0 ] || exit 1  # sshd or sudo of an agent that was here before: nobody passes until the whole agent is back
umask 077
CONF=/etc/netbox-linux-agent.conf BIN=/usr/local/sbin/netbox-linux-agent STATE=/run/netbox-linux-agent.state LIB=/var/lib/netbox-linux-agent
conf() { sed -n "s/^$1=\"\(.*\)\"\$/\1/p" "$CONF" | tail -n 1; }
say() { [ "$*" = "${said:-}" ] || echo "$*"; said="$*"; echo "$*" >"$STATE"; }
clean() { LC_ALL=C tr -cd 'A-Za-z0-9 ._()/+-' | cut -c 1-150; }
URL="$(conf NETBOX_URL)" PROBLEM=""
case "$URL" in https://*) proto==https ;; *) proto==http; [ "$(conf ALLOW_HTTP)" = yes ] || { say "PROBLEM: plain http is refused"; sleep 60; exit 1; } ;; esac
MACHINE=""
[ ! -s /etc/machine-id ] || MACHINE="$(printf 'netbox-linux-agent:%s' "$(tr -d ' \n' </etc/machine-id)" | sha256sum | cut -c 1-32)"
WORK=/run/netbox-linux-agent; mkdir -p "$WORK"; chmod 700 "$WORK"

ask() {  # ask <path> <key> <file for the answer>, prints the code. The key goes through stdin: arguments can be seen by everybody here
  printf 'header = "Authorization: Token %s"\nheader = "X-Agent-Machine: %s"\n' "$2" "$MACHINE" |
    curl -q -K - -sS --noproxy '*' --proto "$proto" --max-time 60 --max-filesize 5242880 -H 'Content-Type: application/json' \
      --data "{\"hostname\": \"$(uname -n | clean | tr -d ' ')\", \"os\": \"$(. /etc/os-release 2>/dev/null; printf %s "${PRETTY_NAME:-}" | clean)\", \"problem\": \"$PROBLEM\"}" \
      -o "$3" -w '%{http_code}' "$URL$1" 2>"$WORK/error"
}
value() { sed -n "s/.*\"$1\": *\"\([A-Za-z0-9_ -]*\)\".*/\1/p" "$WORK/answer" | head -n 1; }
save_key() { local t; t="$(mktemp "$CONF.XXXXXX")" && sed "s/^KEY=.*/KEY=\"$1\"/" "$CONF" >"$t" && mv -f "$t" "$CONF"; }

whole() {  # the server is approved: whole <fingerprint>
  local new
  if ! command -v python3 >/dev/null; then
    say "installing python3"
    if command -v apt-get >/dev/null; then { apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove python3 ca-certificates; } </dev/null >/dev/null 2>&1
    elif command -v dnf >/dev/null; then dnf install -y python3 </dev/null >/dev/null 2>&1; fi
  fi
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 6))' 2>/dev/null || { PROBLEM="python 3.6 or newer cannot be installed here"; return 1; }
  new="$(value token)"
  [ -z "$new" ] || save_key "$new" || { PROBLEM="the configuration cannot be written"; return 1; }
  [ "$(ask self/ "$(conf KEY)" "$BIN.new")" = 200 ] || { PROBLEM="the agent could not be downloaded from NetBox"; return 1; }
  [ "$(sha256sum <"$BIN.new" | cut -c 1-64)" = "$1" ] || { PROBLEM="the downloaded agent has a wrong fingerprint"; return 1; }
  chmod 700 "$BIN.new"
  "$BIN.new" --check >/dev/null 2>"$WORK/error" || { PROBLEM="the agent does not work here - $(tail -n 1 "$WORK/error" | clean)"; return 1; }
  [ ! -f "$LIB/guard.json" ] || : >"$LIB/guard.json"  # the agent here before had another fingerprint
  mv -f "$BIN.new" "$BIN"
}

while :; do
  code="$(ask enroll/ "$(conf KEY)" "$WORK/answer")" pause=60
  sum="$(value sha256)" reason="$(value reason)"
  if [ "$code" != 200 ]; then
    if [ "$code" = 000 ]; then  # the reason is the first line of curl, the rest is only advice
      why="$(head -n 1 "$WORK/error" | tr -cd '[:print:]' | cut -c 1-200)"
      case "$why" in "curl: (60)"*) say "PROBLEM: this server does not trust the certificate of NetBox: $why" ;; *) say "PROBLEM: NetBox is not reachable: $why" ;; esac
    else say "PROBLEM: NetBox answered $code, is the plugin there and new enough?"; fi
  elif [ "${#sum}" = 64 ]; then
    if whole "$sum"; then say "the whole agent is here"; exec "$BIN"; fi
    say "PROBLEM: $PROBLEM"
  elif [ "$reason" = pending ]; then pause=15; say "Now approve this server in NetBox: Linux Agent -> Servers"
  elif [ "$reason" = machine ]; then  # a copied disk: this machine asks for its own token
    save_key "$(head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n')"; pause=1
  else say "NetBox does not take this server: ${reason:-unknown reason}"; fi
  sleep "$pause"
done
STARTER
bash -n "$BIN.new"
chmod 700 "$BIN.new"
mv -f "$BIN.new" "$BIN"
: >"$STATE"
systemctl enable netbox-linux-agent >/dev/null 2>&1
systemctl restart netbox-linux-agent
for _ in $(seq 1 20); do [ -s "$STATE" ] && break; sleep 1; done
cat "$STATE"
case "$(cat "$STATE")" in PROBLEM*) exit 1 ;; esac
