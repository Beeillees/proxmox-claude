"""Start der App: Schlüssel, Verbindungstest, Weiterleitung in Home Assistant, MCP-Server."""
import asyncio
import logging
import os
import threading
import time

import ha_setup
import link
import server

log = logging.getLogger("proxmox")
RAW = "https://raw.githubusercontent.com/Beeillees/proxmox-claude/main/host/install.sh"


def connect() -> None:
    """Zeigt den Einrichtungsbefehl, bis der Proxmox antwortet."""
    shown = False
    while True:
        result = link.call("uebersicht")
        if "fehler" not in result:
            log.info("Verbunden mit dem Proxmox, %d VMs und Container", len(result["gaeste"]))
            return
        if not shown:
            line = "=" * 70
            log.warning("%s\nProxmox noch nicht verbunden: %s\nDiesen Befehl einmal in der Proxmox-Shell einfügen:\n\n"
                        "curl -fsSL %s | bash -s -- \"%s\" %s\n\n%s", line, result["fehler"], RAW, link.public_key(),
                        link.options().get("home_assistant", "192.168.178.107"), line)
            shown = True
        time.sleep(30)


if __name__ == "__main__":
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S")
    link.public_key()
    for job in (connect, ha_setup.run):
        threading.Thread(target=job, daemon=True, name=job.__module__).start()
    asyncio.run(server.serve())
