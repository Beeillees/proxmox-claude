#!/bin/bash
# Richtet den Zugang für Claude ein: Türsteher auf dem Proxmox und Container claude-zugang.
# In der Proxmox-Shell:
#   curl -fsSL https://raw.githubusercontent.com/Beeillees/proxmox-claude/main/host/install.sh | bash
# Nochmal ausführen aktualisiert beides und macht weiter, wo es zuletzt aufgehört hat.
set -euo pipefail

main() {
    NAME=claude-zugang
    ARCHIVE="${PVE_CLAUDE_ARCHIVE:-https://codeload.github.com/Beeillees/proxmox-claude/tar.gz/refs/heads/main}"
    [ "$(id -u)" = 0 ] || { echo "Bitte als root in der Proxmox-Shell ausführen."; exit 1; }
    command -v pct >/dev/null || { echo "Das ist kein Proxmox."; exit 1; }
    TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
    curl -fsSL "$ARCHIVE" | tar xz -C "$TMP" --strip-components=1

    echo "1/4 Türsteher auf dem Proxmox"
    install -m 755 "$TMP/host/pve-claude" /usr/local/sbin/pve-claude
    cat >/etc/logrotate.d/pve-claude <<'EOF'
/var/log/pve-claude.log {
    monthly
    rotate 12
    missingok
    notifempty
    create 0600 root root
}
EOF

    CT=$(pct list | awk -v n="$NAME" '$NF==n{print $1}')
    if [ -z "$CT" ]; then
        echo "2/4 Container anlegen"
        CT=$(pvesh get /cluster/nextid | tr -d '"')
        STORE=$(pvesm status -content rootdir | awk 'NR>1 && $3=="active"{print $1; exit}')
        pveam update >/dev/null || true
        TPL=$(pveam available --section system | awk '/debian-13-standard.*amd64/{print $2}' | tail -1)
        [ -n "$STORE" ] && [ -n "$TPL" ] || { echo "Kein Speicher oder keine Debian-Vorlage gefunden."; exit 1; }
        pveam download local "$TPL" >/dev/null
        pct create "$CT" "local:vztmpl/$TPL" --hostname "$NAME" --unprivileged 1 --features nesting=1 \
            --cores 1 --memory 256 --swap 256 --rootfs "$STORE:4" --timezone host --onboot 1 \
            --net0 name=eth0,bridge=vmbr0,ip=dhcp --description "Zugang für Claude, siehe pve-claude" >/dev/null
    else
        echo "2/4 Container $CT ist schon da"
    fi
    pct status "$CT" | grep -q running || pct start "$CT"
    in_ct 'for i in $(seq 30); do getent hosts deb.debian.org >/dev/null && exit; sleep 1; done; echo "Kein Internet im Container."; exit 1'

    echo "3/4 Server einrichten, das dauert ein, zwei Minuten"
    tar c -C "$TMP" server | pct exec "$CT" -- bash -c 'rm -rf /root/server && tar x -C /root --no-same-owner'
    in_ct 'bash /root/server/setup.sh && rm -rf /root/server'

    # Beide Seiten bekannt machen: der Schlüssel darf nur aus dem Heimnetz und nur den Türsteher starten
    read -r HOST NET < <(python3 -c '
import ipaddress, json, subprocess
a = json.loads(subprocess.check_output(["ip", "-j", "-4", "addr", "show", "vmbr0"]))[0]["addr_info"][0]
i = ipaddress.ip_interface(a["local"] + "/" + str(a["prefixlen"]))
print(i.ip, i.network)')
    KEY=$(in_ct 'cut -d" " -f1,2 /var/lib/claude-zugang/id_ed25519.pub')
    [[ "$KEY" =~ ^ssh-ed25519\ [A-Za-z0-9+/=]+$ ]] || { echo "Schlüssel nicht lesbar."; exit 1; }
    printf '%s\n' "$HOST" | pct exec "$CT" -- bash -c 'cat > /var/lib/claude-zugang/proxmox'
    printf '%s %s\n' "$HOST" "$(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)" |
        pct exec "$CT" -- bash -c 'cat > /var/lib/claude-zugang/known_hosts; chown claude: /var/lib/claude-zugang/*'
    install -d -m 700 /root/.ssh
    AUTH=/root/.ssh/authorized_keys
    touch "$AUTH"
    REST=$(grep -v ' pve-claude$' "$AUTH" || true)
    { [ -z "$REST" ] || printf '%s\n' "$REST"
      printf 'restrict,from="%s",command="/usr/local/sbin/pve-claude --rpc" %s pve-claude\n' "$NET" "$KEY"
    } >"$TMP/auth"
    cat "$TMP/auth" >"$AUTH"
    in_ct 'cd /opt/claude-zugang && runuser -u claude -- venv/bin/python -B -c "
import link, sys
r = link.call(\"uebersicht\")
sys.exit(r.get(\"fehler\"))"'
    echo "    Verbindung zum Türsteher klappt"

    echo "4/4 Tailscale"
    if ! in_ct 'tailscale status >/dev/null 2>&1'; then
        echo "    Öffne gleich den Link und melde dich an. Hier geht es danach von selbst weiter."
        in_ct "tailscale up --hostname=$NAME --accept-dns=false"
    fi
    echo "    Falls jetzt noch ein Link kommt: öffnen und Funnel erlauben."
    in_ct 'tailscale funnel --bg 8098'
    echo
    /usr/local/sbin/pve-claude status
    echo
    echo "Fertig. Das ist die geheime Adresse für den Konnektor in Claude. Bitte nicht in den Chat kopieren:"
    echo
    in_ct /usr/local/bin/claude-zugang-adresse
    echo
    echo "Nochmal anzeigen: pct exec $CT -- /usr/local/bin/claude-zugang-adresse     Zugang abschalten: pve-claude aus"
}

in_ct() { pct exec "$CT" -- bash -c "$1" </dev/null; }

main "$@"
