"""Verbindung zum Türsteher auf dem Proxmox: ein SSH-Aufruf je Anfrage, JSON hin und zurück."""
import json
import logging
import os
import subprocess
from pathlib import Path

log = logging.getLogger("proxmox")
DATA = Path(os.environ.get("CLAUDE_ZUGANG_DATA", "/var/lib/claude-zugang"))
PORT = os.environ.get("PROXMOX_SSH_PORT", "22")


def call(tool: str, **args) -> dict:
    """Ergebnis des Türstehers oder {'fehler': ...}."""
    host = (DATA / "proxmox").read_text().strip()
    request = json.dumps({"tool": tool, "args": {k: v for k, v in args.items() if v is not None}})
    # known_hosts legt die Installation an: es muss genau dieser Proxmox sein
    cmd = ["ssh", "-T", "-i", str(DATA / "id_ed25519"), "-p", PORT, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
           "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={DATA / 'known_hosts'}",
           "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10", "-o", "LogLevel=ERROR", f"root@{host}"]
    try:
        p = subprocess.run(cmd, input=request, capture_output=True, text=True, timeout=100, check=False)
    except subprocess.TimeoutExpired:
        return {"fehler": "Der Proxmox antwortet nicht rechtzeitig. Mit verlauf() prüfen, ob der Auftrag lief."}
    try:
        answer = json.loads(p.stdout)
    except ValueError:
        reason = p.stderr.strip()[-300:] or "leere Antwort"
        log.warning("Proxmox: %s", reason)
        return {"fehler": f"Keine Verbindung zum Proxmox: {reason}"}
    return {"fehler": answer["fehler"]} if "fehler" in answer else answer["ergebnis"]
