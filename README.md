# Proxmox für Claude

Claude kann damit VMs und Container auf dem Proxmox ansehen und pflegen, aber nur mit einer festen Liste von Aktionen.
In diesem Repo stehen keine Passwörter und keine Schlüssel, die entstehen erst bei dir.

## Wie es zusammenhängt
Claude → Tailscale Funnel → Container `claude-zugang` (geheime Adresse, nur aus dem Netz von Anthropic) → SSH mit
eigenem Schlüssel → Türsteher `pve-claude` auf dem Proxmox. **Was erlaubt ist, entscheidet allein der Türsteher.**
Der Weg läuft nicht über Home Assistant und geht deshalb auch, wenn dort etwas hängt.

| Bereich | Erlaubt |
|---|---|
| Alle VMs und Container | ansehen, RAM, Kerne, Platte vergrößern, Autostart, Name, Startreihenfolge, starten, neu starten, Snapshot, Backup |
| Alle Container | Logs lesen, Debian und App aktualisieren (vorher immer ein Snapshot) |
| Neue und freigegebene Container | darin alles, herunterfahren, auf eigenen Snapshot zurücksetzen |
| Platten und Backups | Platten ansehen, eine **leere** Platte als Backup-Speicher einrichten, einen regelmäßigen Backup-Plan für alles anlegen |
| Nie | VMs, Container, Backups oder Platten löschen, die Aufbewahrung von Backups verkürzen, Befehle auf dem Proxmox, Netzwerk, Benutzer, Firewall |

Von seinen eigenen Snapshots behält Claude je VM oder Container die letzten 3, deine fasst er nicht an.

## Einrichten
1. Kostenloses Konto bei Tailscale anlegen.
2. In der **Proxmox-Shell**, der Befehl fragt zwischendurch per Link nach der Anmeldung bei Tailscale:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/Beeillees/proxmox-claude/main/host/install.sh | bash
   ```
3. Bei Tailscale unter **Machines** bei `claude-zugang` **Disable key expiry** wählen, sonst endet der Zugang nach
   einigen Monaten von selbst.
4. In Claude einen eigenen Konnektor mit der angezeigten Adresse anlegen, ohne Anmeldung.
   Die Adresse ist geheim wie ein Passwort, auch nicht in den Chat kopieren.

## In der Proxmox-Shell
| Befehl | Wirkung |
|---|---|
| `pve-claude aus` / `an` | Zugang sofort sperren / wieder öffnen |
| `pve-claude frei 102` | Claude darf in Container 102 alles |
| `pve-claude sperren 102` | Freigabe zurücknehmen |
| `pve-claude log` | was Claude zuletzt geändert hat |
| `pct exec NUMMER -- /usr/local/bin/claude-zugang-adresse` | Adresse für den Konnektor nochmal anzeigen |

## Pflege
Debian und Tailscale halten sich im Container selbst aktuell. Claude kann den Server im Container aktualisieren,
den **Türsteher aber nur du**, mit dem Befehl aus Schritt 2. Ein Update allein kann die Grenzen also nicht verschieben.

Neue geheime Adresse: im Container `rm /var/lib/claude-zugang/adresse && systemctl restart claude-zugang`, danach den
Konnektor in Claude neu anlegen.

Ganz entfernen: Container löschen, Zeile mit `pve-claude` aus `/root/.ssh/authorized_keys` löschen, dann
`rm -r /usr/local/sbin/pve-claude /etc/pve-claude /var/lib/pve-claude`.

## Entwicklung
```bash
pip install mcp==2.3.0 uvicorn requests pytest ruff && ruff check . && pytest    # braucht openssh-server
```
