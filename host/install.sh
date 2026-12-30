#!/bin/bash
# Richtet den Türsteher auf dem Proxmox ein. Nochmal ausführen aktualisiert ihn.
# Aufruf: install.sh "ssh-ed25519 AAAA..." ADRESSE_VON_HOME_ASSISTANT
set -euo pipefail
KEY="${1:-}"; FROM="${2:-}"
SRC="${PVE_CLAUDE_SRC:-https://raw.githubusercontent.com/Beeillees/proxmox-claude/main/host/pve-claude}"
[ "$(id -u)" = 0 ] || { echo "Bitte als root in der Proxmox-Shell ausführen."; exit 1; }
command -v pct >/dev/null || { echo "Das ist kein Proxmox."; exit 1; }
[[ "$KEY" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+$ ]] || { echo "Der Schlüssel fehlt oder ist unvollständig."; exit 1; }
[[ "$FROM" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "Die Adresse von Home Assistant fehlt."; exit 1; }

TMP=$(mktemp); trap 'rm -f "$TMP"' EXIT
curl -fsSL "$SRC" -o "$TMP"
python3 -I -m py_compile "$TMP" 2>/dev/null || { echo "Download unvollständig, nichts geändert."; exit 1; }
install -m 755 "$TMP" /usr/local/sbin/pve-claude

# Der Schlüssel darf nur von Home Assistant aus und nur dieses eine Programm starten
install -d -m 700 /root/.ssh
AUTH=/root/.ssh/authorized_keys
touch "$AUTH"
REST=$(grep -v ' pve-claude$' "$AUTH" || true)
{ [ -z "$REST" ] || printf '%s\n' "$REST"
  printf 'restrict,from="%s",command="/usr/local/sbin/pve-claude --rpc" %s pve-claude\n' "$FROM" "$KEY"; } >"$TMP"
cat "$TMP" >"$AUTH"

cat >/etc/logrotate.d/pve-claude <<'EOF'
/var/log/pve-claude.log {
    monthly
    rotate 12
    missingok
    notifempty
    create 0600 root root
}
EOF
echo
/usr/local/sbin/pve-claude status
echo "Fertig. Abschalten geht jederzeit mit: pve-claude aus"
