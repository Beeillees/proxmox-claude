"""Pförtner am Eingang: nur die geheime Adresse, und nur aus dem Netz von Anthropic.

Tailscale nennt den Absender in X-Forwarded-For. Der Filter schaltet sich selbst scharf, sobald zum ersten Mal eine
Anfrage nachweislich von Anthropic kam. So sperrt er niemanden aus, falls Tailscale die Adresse einmal nicht nennt.
"""
import hmac
import logging
import os
import secrets
import time
from ipaddress import ip_address, ip_network

from link import DATA

log = logging.getLogger("proxmox.eingang")
SECRET_FILE = DATA / "adresse"
ARMED = DATA / "nur_anthropic"
# https://platform.claude.com/docs/en/api/ip-addresses (Stand 30.12.2026)
ANTHROPIC = [ip_network(n) for n in ("160.79.104.0/21", "153.61.208.0/20", "2607:6bc0::/48")]


def secret_path() -> str:
    if not SECRET_FILE.exists():
        fd = os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_urlsafe(32))
    return f"/{SECRET_FILE.read_text().strip()}/mcp"


def from_anthropic(address: str) -> bool:
    try:
        ip = ip_address(address.strip())
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return any(ip.version == n.version and ip in n for n in ANTHROPIC)


class Guard:
    """ASGI-Schicht vor dem MCP-Server."""
    def __init__(self, app, path: str, target: str):
        self.app, self.path, self.target = app, path.encode(), target
        self.warned = 0.0

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return None
        if not hmac.compare_digest(scope["path"].encode(), self.path):
            return await self.answer(send, 404)
        headers = {k.decode("latin-1"): v.decode("latin-1") for k, v in scope["headers"]}
        # der letzte Eintrag stammt von Tailscale selbst, alles davor kann der Absender erfinden
        sender = headers.get("x-forwarded-for", "").rsplit(",", 1)[-1].strip()
        if from_anthropic(sender):
            if not ARMED.exists():
                ARMED.touch(mode=0o600)
                log.info("Filter scharf: ab jetzt nur noch Anfragen von Anthropic")
        elif ARMED.exists():
            self.warn("Abgewiesen, nicht von Anthropic: %s", sender)
            return await self.answer(send, 403)
        else:
            self.warn("Absender ist keine Adresse von Anthropic (%s), Filter noch nicht scharf", sender)
        if scope["method"] != "POST":       # GET würde einen Dauerstrom öffnen, den wir nicht brauchen
            return await self.answer(send, 405)
        return await self.app({**scope, "path": self.target, "raw_path": self.target.encode()}, receive, send)

    def warn(self, message, sender):
        if time.monotonic() - self.warned > 10 or not self.warned:
            self.warned = time.monotonic()
            log.warning(message, sender or "unbekannt")

    @staticmethod
    async def answer(send, status):
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-length", b"0")]})
        await send({"type": "http.response.body", "body": b""})
