"""Konstanten der Weiterleitung."""

from ipaddress import ip_address, ip_network
from pathlib import Path

DOMAIN = "proxmox_claude_proxy"

# Die App schreibt Webhook-ID und Ziel-Adresse in diese Datei.
SETTINGS_FILE = Path(__file__).parent / "settings.json"

FORWARD_REQUEST_HEADERS = ("content-type", "accept", "last-event-id")
FORWARD_RESPONSE_HEADERS = ("content-type",)
FORWARD_PREFIX = "mcp-"

# Von hier kommen Anfragen von Claude: https://platform.claude.com/docs/en/api/ip-addresses (Stand 30.12.2026)
ANTHROPIC = [ip_network(n) for n in ("160.79.104.0/21", "153.61.208.0/20", "2607:6bc0::/48")]


def pick_headers(headers, names) -> dict:
    return {k: v for k, v in headers.items()
            if k.lower() in names or k.lower().startswith(FORWARD_PREFIX)}


def from_anthropic(remote) -> bool:
    try:
        ip = ip_address(remote or "")
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return any(ip.version == n.version and ip in n for n in ANTHROPIC)
