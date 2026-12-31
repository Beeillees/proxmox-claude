import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import time
from importlib.machinery import SourceFileLoader

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE = os.path.join(ROOT, "host", "pve-claude")
GB = 2**30
APP = os.path.join(ROOT, "server")
sys.path.insert(0, APP)


def guest(nr, name, kind, mem=512, **config):
    return {"vmid": nr, "name": name, "type": kind, "status": "running", "maxcpu": 2, "cpu": 0.01, "uptime": 7200,
            "mem": mem // 4 * 2**20, "maxmem": mem * 2**20, "disk": GB, "maxdisk": 16 * GB, "snap": [], "pending": [],
            "config": {"memory": mem, **config}}


@pytest.fixture
def pve(tmp_path, monkeypatch):
    """Nachgemachter Proxmox mit Home Assistant (100, VM), AdGuard (101) und hosec (102)."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for n in ("pvesh", "pct", "qm", "pveam", "pvesm", "ip", "vzdump", "journalctl", "wipefs"):
        (bindir / n).symlink_to(os.path.join(ROOT, "tests", "fakepve.py"))
    os.chmod(os.path.join(ROOT, "tests", "fakepve.py"), 0o755)
    state = {"guests": {"100": guest(100, "homeassistant", "qemu", 3072, scsi0="local-lvm:vm-100", ide2="x,media=cdrom",
                                     boot="order=ide2;scsi0"),
                        "101": guest(101, "adguard", "lxc", rootfs="local-lvm:vm-101"),
                        "102": guest(102, "hosec", "lxc", rootfs="local-lvm:vm-102", cores=2)},
             "storage": [{"storage": "local", "active": 1, "content": "backup,vztmpl", "avail": 50 * GB},
                         {"storage": "local-lvm", "active": 1, "content": "rootdir,images", "avail": 100 * GB}],
             "jobs": [],
             "disks": [{"devpath": "/dev/nvme0n1", "model": "System", "size": 238 * GB, "used": "BIOS boot"},
                       {"devpath": "/dev/nvme0n1p3", "parent": "/dev/nvme0n1", "used": "LVM"},
                       {"devpath": "/dev/sda", "model": "Samsung SSD 850 EVO 250GB", "size": 232 * GB},
                       {"devpath": "/dev/sdb", "model": "Alt", "size": 100 * GB},
                       {"devpath": "/dev/sdb1", "parent": "/dev/sdb", "used": "ext4"}]}
    (tmp_path / "state.json").write_text(json.dumps(state))
    for k, v in {"PVE_CLAUDE_TEST": "1", "PVE_CLAUDE_TEST_ROOT": str(tmp_path / "root"), "FAKE_PVE": str(tmp_path),
                 "PATH": f"{bindir}:{os.environ['PATH']}"}.items():
        monkeypatch.setenv(k, v)

    class Pve:
        root = tmp_path

        @staticmethod
        def raw(text):
            p = subprocess.run([GATE, "--rpc"], input=text, capture_output=True, text=True, timeout=60)
            assert p.returncode == 0, p.stderr
            return json.loads(p.stdout)

        def call(self, tool, **args):
            return self.raw(json.dumps({"tool": tool, "args": args}))

        def do(self, tool, **args):
            """Änderung, die klappen muss."""
            job = self.call(tool, **args)["ergebnis"]
            assert job["status"] == "fertig", job
            return job["ergebnis"]

        def refused(self, tool, **args):
            """Änderung, die abgelehnt werden muss, ohne dass ein änderndes Programm lief."""
            before = self.state()
            answer = self.call(tool, **args)
            message = answer.get("fehler") or answer["ergebnis"].get("fehler")
            assert message, answer
            assert self.state() == before
            return message

        @staticmethod
        def admin(*args):
            return subprocess.run([GATE, *args], capture_output=True, text=True)

        def state(self):
            return json.loads((tmp_path / "state.json").read_text())

        def calls(self):
            return [json.loads(x) for x in (tmp_path / "calls.log").read_text().splitlines()]
    return Pve()


def test_overview_and_details(pve):
    o = pve.call("uebersicht")["ergebnis"]
    assert [g["name"] for g in o["gaeste"]] == ["homeassistant", "adguard", "hosec"]
    assert o["proxmox"]["ram_max_gb"] == 8.0 and not any(g["frei_fuer_claude"] for g in o["gaeste"])
    assert pve.call("details", nr=102)["ergebnis"]["einstellungen"]["cores"] == 2
    assert pve.call("backups")["ergebnis"]["backups"][0]["nr"] == 100


def test_logs_hide_secrets(pve):
    lines = pve.call("protokoll", nr=102, dienst="hosec")["ergebnis"]["zeilen"]
    assert "geheim123" not in lines and "AAAAAAAA" not in lines
    assert "geschützt" not in lines
    assert pve.call("protokoll")["ergebnis"]["zeilen"].startswith("log vom proxmox")
    for bad in ("--file=/etc/shadow", "a b", "-f"):
        assert "fehler" in pve.call("protokoll", dienst=bad)


def test_settings_for_every_guest(pve):
    r = pve.do("einstellen", nr=100, ram_mb=4096, kerne=3, startreihenfolge=1, startpause_s=30)
    assert r["geaendert"]["memory"] == {"vorher": 3072, "jetzt": "4096"}
    assert r["geaendert"]["startup"]["jetzt"] == "order=1,up=30"
    r = pve.do("einstellen", nr=100, platte_plus_gb=10)
    assert r["geaendert"]["scsi0"]["jetzt"].endswith("+10G")      # nicht das CD-Laufwerk
    r = pve.do("einstellen", nr=102, ram_mb=1024, platte_plus_gb=4, autostart=False)
    assert ["pct", "resize", "102", "rootfs", "+4G"] in pve.calls()


def test_settings_limits(pve):
    assert "abstürzen" in pve.refused("einstellen", nr=102, ram_mb=130)
    assert "erlaubt" in pve.refused("einstellen", nr=102, ram_mb=64000)
    assert "erlaubt" in pve.refused("einstellen", nr=102, kerne=7)
    assert "frei" in pve.refused("einstellen", nr=102, platte_plus_gb=95)
    assert "erlaubt" in pve.refused("einstellen", nr=102, platte_plus_gb=-5)
    assert "nichts" in pve.refused("einstellen", nr=102)
    assert "Format" in pve.refused("einstellen", nr=102, name="x --delete rootfs")
    assert "Containern" in pve.refused("einstellen", nr=100, swap_mb=100)
    assert "Falsche Angaben" in pve.refused("einstellen", nr=102, net0="bridge=evil")


def test_overbooking_is_only_a_warning(pve):
    r = pve.do("einstellen", nr=102, ram_mb=5000)
    assert "vergeben" in r["hinweise"][0]


def test_protected_guests(pve):
    assert "geschützt" in pve.refused("strom", nr=101, aktion="herunterfahren")
    assert "pve-claude frei 102" in pve.refused("ausfuehren", nr=102, befehl="id")
    assert "geschützt" in pve.refused("zuruecksetzen", nr=102, snapshot="claude-20261230-060000")
    assert "Containern" in pve.refused("ausfuehren", nr=100, befehl="id")
    assert pve.do("strom", nr=101, aktion="neustart")["status"] == "running"


@pytest.mark.parametrize("request_text", [
    "", "[]", "kaputt", '{"tool": 5}', '{"tool": "uebersicht", "args": []}', '{"tool": "loeschen", "args": {"nr": 100}}',
    '{"tool": "save_config", "args": {"data": {}}}', '{"tool": "run", "args": {}}', '{"tool": "__class__"}',
    '{"tool": "details", "args": {"nr": "100; reboot"}}', '{"tool": "details", "args": {"nr": 999}}',
    '{"tool": "auftrag", "args": {"id": "../../etc/x"}}'])
def test_nonsense_is_refused(pve, request_text):
    before = pve.state()
    assert "fehler" in pve.raw(request_text)
    assert pve.state() == before


def test_nothing_can_delete_or_touch_host():
    source = open(GATE).read()
    for forbidden in ("destroy", "shell=True", "os.system", "pveum", "/firewall", '"restore"', "qmrestore", '"delete"', "mkfs", "sgdisk",
                      "wipedisk", "--cleanup", "prune-backups\", \"delete"):
        assert forbidden not in source, forbidden
    # Am Proxmox selbst darf genau das geändert werden und sonst nichts
    assert set(re.findall(r'run\("pvesh", (.+?),', source)) == {'"create"', '"set"'}
    assert re.findall(r'run\("pvesh", "\w+", (f?"[^"]+")', source) == [
        'f"/nodes/{os.uname().nodename}/disks/directory"', 'f"/cluster/backup/{PLAN}"', '"/cluster/backup"']
    assert re.findall(r'run\("pvesm", ([^)]+)\)', source) == ['"set", name, "--content", "backup"']
    assert re.findall(r'run\("wipefs", ([^)]+)\)', source) == ['"--no-act", "--noheadings", platte']


def test_update_takes_snapshot_first(pve):
    r = pve.do("aktualisieren", nr=102)
    assert r["snapshot"].startswith("claude-") and r["debian"] == "7 Pakete aktualisiert" and r["app"] == "Fertig."
    order = [c[1] if c[1] != "exec" else c[-1] for c in pve.calls() if c[0] == "pct"]
    assert order.index("snapshot") < order.index("update") < order.index("upgrade")
    assert "app" not in pve.do("aktualisieren", nr=101)
    assert "kein eigenes" in pve.refused("aktualisieren", nr=101, teil="app")


def test_no_snapshot_no_update(pve):
    state = pve.state() | {"snapfail": True}
    (pve.root / "state.json").write_text(json.dumps(state))
    assert "nichts geändert" in pve.refused("aktualisieren", nr=102)
    assert not any("upgrade" in c for c in pve.calls())


def test_only_own_old_snapshots_are_pruned(pve):
    state = pve.state()
    state["guests"]["102"]["snap"] = ["von-bruno", *[f"claude-2026122{n}-120000" for n in range(4)]]
    (pve.root / "state.json").write_text(json.dumps(state))
    pve.do("snapshot", nr=102)
    left = pve.state()["guests"]["102"]["snap"]
    assert "von-bruno" in left and len(left) == 4


def test_create_and_work_in_own_container(pve):
    r = pve.do("container_anlegen", name="waechter", ram_mb=256)
    assert r == {"nr": 103, "name": "waechter", "ip": "192.168.178.90"}
    create = next(c for c in pve.calls() if c[:2] == ["pct", "create"])
    assert create[3].endswith("_amd64.tar.zst") and create[create.index("--unprivileged") + 1] == "1"
    r = pve.do("ausfuehren", nr=103, befehl="cat; echo $((40+2)); exit 3", eingabe="hallo ")
    assert r == {"rueckgabe": 3, "ausgabe": "hallo 42\n"}
    assert "gibt es schon" in pve.refused("container_anlegen", name="waechter")
    snap = pve.do("snapshot", nr=103)["snapshot"]
    assert pve.do("zuruecksetzen", nr=103, snapshot=snap) == {"zurueck_auf": snap}
    assert pve.do("strom", nr=103, aktion="herunterfahren")["status"] == "stopped"


def test_new_files_are_readable_for_services(pve):
    pve.do("container_anlegen", name="x")
    assert pve.do("ausfuehren", nr=103, befehl="umask")["ausgabe"].strip() == "0022"


def test_only_empty_disks_become_storage(pve):
    empty = {d["platte"]: d["leer"] for d in pve.call("platten")["ergebnis"]["platten"]}
    assert empty == {"/dev/nvme0n1": False, "/dev/sda": True, "/dev/sdb": False}
    for disk in ("/dev/nvme0n1", "/dev/sdb"):
        assert "nicht leer" in pve.refused("speicher_anlegen", platte=disk)
    for disk in ("/dev/sda1", "/dev/sdz", "sda", "/dev/sda --force", "/dev/../dev/sda", None):
        pve.refused("speicher_anlegen", platte=disk)
    assert "schon" in pve.refused("speicher_anlegen", platte="/dev/sda", name="local")
    assert pve.do("speicher_anlegen", platte="/dev/sda")["frei_gb"] == 200
    assert pve.state()["storage"][-1]["content"] == "backup"
    assert "nicht leer" in pve.refused("speicher_anlegen", platte="/dev/sda", name="nochmal")
    changed = [c for c in pve.calls() if c[0] in ("pvesh", "wipefs") and c[1] != "get"]
    assert all("--no-act" in c for c in changed if c[0] == "wipefs")


def test_disk_with_leftover_filesystem_is_refused(pve):
    state = pve.state()
    state["signatures"] = {"/dev/sda": "sda 0x438 ext4"}
    (pve.root / "state.json").write_text(json.dumps(state))
    assert "nicht leer" in pve.refused("speicher_anlegen", platte="/dev/sda")


def test_backup_plan(pve):
    assert pve.do("backup_plan", speicher="local")["auftraege"][0]["schedule"] == "sun 03:00"
    assert pve.do("backup_plan", speicher="local", zeitplan="mon,thu 02:30", behalten=6)["auftraege"][0]["id"]
    assert len(pve.state()["jobs"]) == 1
    assert "Weniger" in pve.refused("backup_plan", speicher="local", behalten=4)
    for bad in ({"speicher": "local-lvm"}, {"speicher": "local", "zeitplan": "sun 25:00"}, {"speicher": ["local"]},
                {"speicher": "local", "zeitplan": "*/1"}, {"speicher": "local", "behalten": 0}):
        pve.refused("backup_plan", **bad)


def test_brunos_own_backup_plan_is_untouched(pve):
    state = pve.state()
    state["jobs"] = [{"id": "b1", "schedule": "sat 01:00", "all": 1}]
    (pve.root / "state.json").write_text(json.dumps(state))
    assert "Bruno" in pve.refused("backup_plan", speicher="local")


def test_backup_keeps_old_ones(pve):
    assert pve.do("backup", nr=100) == {"speicher": "local"}
    call = next(c for c in pve.calls() if c[0] == "vzdump")
    assert call[call.index("--remove") + 1] == "0"


def test_switch_off_and_release(pve):
    assert "an" in pve.admin("status").stdout
    pve.admin("aus")
    assert "abgeschaltet" in pve.call("uebersicht")["fehler"]
    pve.admin("an")
    assert pve.admin("frei", "100").returncode != 0         # VMs lassen sich nicht freigeben
    pve.admin("frei", "102")
    assert pve.do("ausfuehren", nr=102, befehl="echo ok")["ausgabe"] == "ok\n"
    pve.admin("sperren", "102")
    assert "geschützt" in pve.refused("ausfuehren", nr=102, befehl="echo ok")
    (pve.root / "root/etc/pve-claude/config.json").write_text("kaputt")
    assert "abgeschaltet" in pve.call("uebersicht")["fehler"]


def test_audit_log(pve):
    pve.do("einstellen", nr=102, kerne=1)
    pve.refused("strom", nr=101, aktion="herunterfahren")
    lines = "\n".join(pve.call("verlauf")["ergebnis"]["zeilen"])
    assert 'einstellen {"nr": 102, "kerne": 1}' in lines and "fehler strom" in lines


def test_parallel_jobs_and_background(pve):
    pve.do("container_anlegen", name="x")
    source = open(GATE).read().replace("WAIT = 45", "WAIT = 1")
    fast = pve.root / "gate"
    fast.write_text(source)
    fast.chmod(0o755)
    ask = lambda tool, **a: json.loads(subprocess.run([fast, "--rpc"], input=json.dumps({"tool": tool, "args": a}),
                                                      capture_output=True, text=True).stdout)["ergebnis"]
    job = ask("ausfuehren", nr=103, befehl="sleep 4; echo spaet")
    assert job["status"] == "läuft" and "hinweis" in job
    assert "anderer Auftrag" in ask("snapshot", nr=103)["fehler"]
    time.sleep(4)
    assert ask("auftrag", id=job["id"])["ergebnis"]["ausgabe"] == "spaet\n"


def load(path, name):
    spec = importlib.util.spec_from_loader(name, SourceFileLoader(name, path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_only_anthropic_addresses(monkeypatch):
    import guard
    for ip in ("160.79.106.35", "153.61.210.1", "2607:6bc0::10", "::ffff:160.79.104.1"):
        assert guard.from_anthropic(ip), ip
    for ip in ("160.79.112.1", "8.8.8.8", "192.168.178.72", "", "x", "2001:db8::1"):
        assert not guard.from_anthropic(ip), ip


def test_tools_match_gatekeeper():
    """Jedes Werkzeug für Claude gibt es auch beim Türsteher, mit denselben Angaben."""
    import inspect
    gate = load(GATE, "gate")
    source = open(os.path.join(APP, "server.py")).read()
    tools = re.findall(r"@server\.tool.*?\nasync def (\w+)\(", source)
    assert set(tools) == {*gate.READ, *gate.WRITE}
    import server
    for name in tools:
        assert (list(inspect.signature(getattr(server, name)).parameters)
                == list(inspect.signature({**gate.READ, **gate.WRITE}[name]).parameters)), name


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_whole_chain(pve, tmp_path):
    """MCP-Client -> MCP-Server -> echtes SSH mit festem Befehl -> Türsteher."""
    data = tmp_path / "data"
    data.mkdir()
    (data / "proxmox").write_text("127.0.0.1\n")
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(data / "id_ed25519")], check=True)
    ssh_port, mcp_port = free_port(), free_port()
    env = dict(os.environ, CLAUDE_ZUGANG_DATA=str(data), PROXMOX_SSH_PORT=str(ssh_port), MCP_PORT=str(mcp_port))
    app = subprocess.Popen([sys.executable, "server.py"], cwd=APP, env=env)
    key = " ".join((data / "id_ed25519.pub").read_text().split()[:2])
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(tmp_path / "host")], check=True)
    hostkey = (tmp_path / "host.pub").read_text()
    (data / "known_hosts").write_text(f"[127.0.0.1]:{ssh_port} {hostkey}")
    passed = " ".join(f"{k}={os.environ[k]}" for k in ("PVE_CLAUDE_TEST", "PVE_CLAUDE_TEST_ROOT", "FAKE_PVE", "PATH"))
    auth = tmp_path / "auth"
    auth.write_text(f'restrict,from="127.0.0.1",command="env {passed} {GATE} --rpc" {key} pve-claude\n')
    auth.chmod(0o600)
    (tmp_path / "sshd_config").write_text(
        f"Port {ssh_port}\nListenAddress 127.0.0.1\nHostKey {tmp_path}/host\nAuthorizedKeysFile {auth}\n"
        f"StrictModes no\nPidFile {tmp_path}/pid\nPermitRootLogin prohibit-password\n")
    os.makedirs("/run/sshd", exist_ok=True)
    sshd = subprocess.Popen(["/usr/sbin/sshd", "-D", "-f", str(tmp_path / "sshd_config")], stderr=subprocess.DEVNULL)
    try:
        until(lambda: socket.socket().connect_ex(("127.0.0.1", mcp_port)) == 0)
        until(lambda: socket.socket().connect_ex(("127.0.0.1", ssh_port)) == 0)
        import requests

        base = f"http://127.0.0.1:{mcp_port}"
        secret = (data / "adresse").read_text()
        assert len(secret) > 40 and (data / "adresse").stat().st_mode & 0o777 == 0o600

        def post(method, params=None, path=f"/{secret}/mcp", sender="160.79.106.35"):
            return requests.post(base + path, timeout=60, headers={
                "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18",
                "X-Forwarded-For": sender, "Host": "claude-zugang.example.ts.net"},
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})

        def mcp(method, params):
            return post(method, params).json()["result"]
        # Vor der ersten Anfrage von Anthropic: nur die geheime Adresse zählt
        for path in ("/", "/mcp", "/x/mcp", f"/{secret}", f"/{secret}/mcp/"):
            assert post("tools/list", path=path).status_code == 404, path
        assert post("tools/list", sender="8.8.8.8").status_code == 200
        assert post("tools/list").status_code == 200
        # Danach kommt nur noch Anthropic durch, auch mit erfundenem Absender
        for sender in ("8.8.8.8", "", "160.79.106.35, 8.8.8.8"):
            assert post("tools/list", sender=sender).status_code == 403, sender
        assert requests.get(base + f"/{secret}/mcp", headers={"X-Forwarded-For": "160.79.106.35"},
                            timeout=5).status_code == 405
        assert len(mcp("tools/list", {})["tools"]) == 17
        tool = lambda name, **a: json.loads(mcp("tools/call", {"name": name, "arguments": a})["content"][0]["text"])
        assert len(tool("uebersicht")["gaeste"]) == 3
        assert tool("einstellen", nr=100, ram_mb=4096)["status"] == "fertig"
        assert "geschützt" in tool("ausfuehren", nr=102, befehl="id")["fehler"]
        # Mit dem Schlüssel direkt am Türsteher vorbei: geht nicht
        ssh = ["ssh", "-i", str(data / "id_ed25519"), "-p", str(ssh_port), "-o", "BatchMode=yes",
                "-o", f"UserKnownHostsFile={data}/known_hosts"]
        p = subprocess.run([*ssh, "root@127.0.0.1", "cat /etc/shadow"], input="", capture_output=True, text=True)
        assert "nicht verstanden" in p.stdout and "root:" not in p.stdout
        p = subprocess.run([*ssh, "-N", "-o", "ExitOnForwardFailure=yes", "-R", f"{free_port()}:127.0.0.1:22",
                            "root@127.0.0.1"], capture_output=True, text=True, timeout=20)
        assert p.returncode != 0
    finally:
        app.terminate()
        sshd.terminate()
        app.wait()
        sshd.wait()


def until(check, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        if check():
            return
        time.sleep(0.1)
    raise AssertionError("Zeit abgelaufen")


def test_installer(pve, tmp_path):
    """Installation mit nachgemachtem Proxmox, zweimal hintereinander."""
    with open(os.path.join(ROOT, "host/install.sh")) as f:
        script = f.read()
    for old, new in (("/root/.ssh", f"{tmp_path}/ssh"), ("/etc/logrotate.d", str(tmp_path)),
                     ("/usr/local/sbin/pve-claude\n", f"{tmp_path}/gate\n"), ("/usr/local/sbin/pve-claude status", f"{GATE} status"),
                     ("/etc/ssh/ssh_host_ed25519_key.pub", f"{tmp_path}/hostkey.pub")):
        assert old in script, old
        script = script.replace(old, new)
    (tmp_path / "hostkey.pub").write_text("ssh-ed25519 HOSTKEY root@pve\n")
    archive = tmp_path / "repo.tgz"
    subprocess.run(["tar", "czf", archive, "--exclude=.git", "-C", os.path.dirname(ROOT), os.path.basename(ROOT)], check=True)
    env = dict(os.environ, PVE_CLAUDE_ARCHIVE=f"file://{archive}")
    (tmp_path / "ssh").mkdir()
    (tmp_path / "ssh/authorized_keys").write_text("ssh-rsa BRUNO bruno@pc\n")
    for _ in range(2):
        r = subprocess.run(["bash"], input=script, capture_output=True, text=True, env=env)     # wie curl | bash
        assert r.returncode == 0, r.stderr + r.stdout
        assert "https://geheim" in r.stdout and "Zugang für Claude: an" in r.stdout
    lines = (tmp_path / "ssh/authorized_keys").read_text().splitlines()
    assert lines == ["ssh-rsa BRUNO bruno@pc",
                     'restrict,from="192.168.178.0/24",command="/usr/local/sbin/pve-claude --rpc" '
                     "ssh-ed25519 AAAATEST pve-claude"]
    creates = [c for c in pve.calls() if c[:2] == ["pct", "create"]]
    assert len(creates) == 1 and creates[0][3].endswith("amd64.tar.zst")
    assert (tmp_path / "known_hosts.in").read_text() == "192.168.178.121 ssh-ed25519 HOSTKEY\n"
    assert os.access(tmp_path / "gate", os.X_OK)
