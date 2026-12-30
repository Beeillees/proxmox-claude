"""Verbindung zum Türsteher auf dem Proxmox: ein SSH-Aufruf je Anfrage, JSON hin und zurück."""
import json
import logging
import os
import subprocess
from pathlib import Path

log = logging.getLogger("proxmox")
DATA = Path(os.environ.get("DATA_DIR", "/data"))
KEY = DATA / "id_ed25519"
KNOWN = DATA / "known_hosts"
PORT = os.environ.get("PROXMOX_SSH_PORT", "22")


def options() -> dict:
    try:
        return json.loads((DATA / "options.json").read_text())
    except (OSError, ValueError):
        return {}


def public_key() -> str:
    if not KEY.exists():
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(KEY)], check=True)
    return " ".join((DATA / "id_ed25519.pub").read_text().split()[:2])


def call(tool: str, **args) -> dict:
    """Ergebnis des Türstehers oder {'fehler': ...}."""
    host = options().get("proxmox", "192.168.178.121")
    request = json.dumps({"tool": tool, "args": {k: v for k, v in args.items() if v is not None}})
    cmd = ["ssh", "-T", "-i", str(KEY), "-p", PORT, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
           # beim ersten Mal merken, danach muss es derselbe Rechner sein
           "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={KNOWN}",
           "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10", "-o", "LogLevel=ERROR", f"root@{host}"]
    try:
        p = subprocess.run(cmd, input=request, capture_output=True, text=True, timeout=100, check=False)
    except subprocess.TimeoutExpired:
        return {"fehler": "Der Proxmox antwortet nicht rechtzeitig. Mit verlauf() prüfen, ob der Auftrag lief."}
    try:
        answer = json.loads(p.stdout)
    except ValueError:
        reason = p.stderr.strip()[-300:]
        log.warning("Proxmox: %s", reason or "leere Antwort")
        if "Permission denied" in reason:
            return {"fehler": "Der Proxmox kennt den Schlüssel noch nicht. Bruno muss den Einrichtungsbefehl aus dem "
                              "Protokoll der App in der Proxmox-Shell ausführen."}
        return {"fehler": f"Keine Verbindung zum Proxmox: {reason or 'leere Antwort'}"}
    if "fehler" in answer:
        return {"fehler": answer["fehler"]}
    return answer["ergebnis"]
