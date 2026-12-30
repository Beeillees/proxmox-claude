# Proxmox für Claude

Claude kann damit VMs und Container auf dem Proxmox ansehen und pflegen, aber nur mit einer festen Liste von Aktionen.
In diesem Repo stehen keine Passwörter und keine Schlüssel, die entstehen erst bei dir.

## Wie es zusammenhängt
Claude → geheime Adresse in Home Assistant (nur aus dem Netz von Anthropic) → App „Proxmox für Claude“ → SSH mit
eigenem Schlüssel → Türsteher `pve-claude` auf dem Proxmox. **Was erlaubt ist, entscheidet allein der Türsteher.**

| Bereich | Erlaubt |
|---|---|
| Alle VMs und Container | ansehen, RAM, Kerne, Platte vergrößern, Autostart, Name, Startreihenfolge, starten, neu starten, Snapshot, Backup |
| Alle Container | Logs lesen, Debian und App aktualisieren (vorher immer ein Snapshot) |
| Neue und freigegebene Container | darin alles, herunterfahren, auf eigenen Snapshot zurücksetzen |
| Nie | VMs, Container oder Backups löschen, Befehle auf dem Proxmox, Netzwerk, Benutzer, Firewall |

Von seinen eigenen Snapshots behält Claude je VM oder Container die letzten 3, deine fasst er nicht an.

## Einrichten
1. In Home Assistant dieses Repo im App-Store hinzufügen, „Proxmox für Claude“ installieren und starten.
2. Im Protokoll der App steht ein Befehl (`curl … | bash …`). Einmal in der **Proxmox-Shell** einfügen.
3. Home Assistant einmal komplett neu starten. Danach steht im Protokoll die Adresse für Claude.
4. In Claude unter Konnektoren einen eigenen Konnektor mit dieser Adresse anlegen, Anmeldung: keine.
   Die Adresse ist geheim wie ein Passwort, auch nicht in den Chat kopieren.

## In der Proxmox-Shell
| Befehl | Wirkung |
|---|---|
| `pve-claude aus` / `an` | Zugang sofort sperren / wieder öffnen |
| `pve-claude frei 102` | Claude darf in Container 102 alles |
| `pve-claude sperren 102` | Freigabe zurücknehmen |
| `pve-claude log` | was Claude zuletzt geändert hat |

Den Türsteher aktualisiert nur, wer den Befehl aus Schritt 2 nochmal ausführt. Ein Update der App allein kann die
Grenzen also nicht verschieben. Ganz entfernen: Zeile mit `pve-claude` aus `/root/.ssh/authorized_keys` löschen,
dann `rm -r /usr/local/sbin/pve-claude /etc/pve-claude /var/lib/pve-claude`.

## Entwicklung
```bash
pip install mcp==2.3.0 uvicorn requests pytest ruff && ruff check . && pytest    # braucht openssh-server
```
