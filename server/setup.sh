#!/bin/bash
# Läuft im Container claude-zugang. Nochmal ausführen aktualisiert ihn.
set -euo pipefail
umask 022
APP=/opt/claude-zugang
DATA=/var/lib/claude-zugang
cd "$(dirname "$0")"
export DEBIAN_FRONTEND=noninteractive

if ! command -v tailscale >/dev/null || ! dpkg -s python3-venv unattended-upgrades >/dev/null 2>&1; then
    apt-get update -qq
    apt-get install -y -qq --no-install-recommends python3-venv openssh-client curl ca-certificates unattended-upgrades \
        >/dev/null
    curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg \
        -o /usr/share/keyrings/tailscale-archive-keyring.gpg
    curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.tailscale-keyring.list \
        -o /etc/apt/sources.list.d/tailscale.list
    apt-get update -qq
    apt-get install -y -qq --no-install-recommends tailscale >/dev/null
    apt-get clean
fi
# Tailscale ohne eigenes Netzwerkgerät: braucht im Container keine Sonderrechte
if ! grep -q userspace-networking /etc/default/tailscaled; then
    sed -i 's/^FLAGS=.*/FLAGS="--tun=userspace-networking"/' /etc/default/tailscaled
    systemctl restart tailscaled
fi
# Debian und Tailscale halten sich selbst aktuell, der Container startet dabei nie neu
cat >/etc/apt/apt.conf.d/20auto-upgrades <<'EOF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
APT::Periodic::AutocleanInterval "7";
Unattended-Upgrade::Origins-Pattern:: "site=pkgs.tailscale.com";
Unattended-Upgrade::Automatic-Reboot "false";
EOF
systemctl enable -q --now apt-daily.timer apt-daily-upgrade.timer

id claude >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin claude
install -d -m 700 -o claude -g claude "$DATA"
[ -f "$DATA/id_ed25519" ] || runuser -u claude -- ssh-keygen -q -t ed25519 -N "" -C "" -f "$DATA/id_ed25519"
[ -x "$APP/venv/bin/python" ] || python3 -m venv "$APP/venv"
"$APP/venv/bin/pip" install -q --no-cache-dir --disable-pip-version-check -r requirements.txt
install -m 644 -- *.py "$APP/"

cat >/etc/systemd/system/claude-zugang.service <<EOF
[Unit]
Description=Zugang für Claude zum Proxmox
After=network-online.target
Wants=network-online.target

[Service]
User=claude
WorkingDirectory=$APP
Environment=PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 MALLOC_ARENA_MAX=2
ExecStart=$APP/venv/bin/python $APP/server.py
Restart=always
RestartSec=3
NoNewPrivileges=yes
CapabilityBoundingSet=

[Install]
WantedBy=multi-user.target
EOF
cat >/usr/local/bin/claude-zugang-update <<'EOF'
#!/bin/bash
set -euo pipefail
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
curl -fsSL https://codeload.github.com/Beeillees/proxmox-claude/tar.gz/refs/heads/main | tar xz -C "$TMP" --strip-components=1
bash "$TMP/server/setup.sh"
EOF
cat >/usr/local/bin/claude-zugang-adresse <<'EOF'
#!/bin/bash
set -euo pipefail
NAME=$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
echo "https://$NAME/$(cat /var/lib/claude-zugang/adresse)/mcp"
EOF
chmod 755 /usr/local/bin/claude-zugang-update /usr/local/bin/claude-zugang-adresse
systemctl daemon-reload
systemctl enable -q claude-zugang
systemctl restart claude-zugang
echo "Server im Container ist eingerichtet."
