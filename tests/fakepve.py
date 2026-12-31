#!/usr/bin/env python3
"""Nachgemachte Proxmox-Programme: verhalten sich je nach Aufrufname wie pvesh, pct, qm, ..."""
import json
import os
import sys

root = os.environ["FAKE_PVE"]
state_file = os.path.join(root, "state.json")
name, a = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(state_file) as f:
    st = json.load(f)
with open(os.path.join(root, "calls.log"), "a") as f:
    f.write(json.dumps([name, *a]) + "\n")
GB = 2**30


def save():
    with open(state_file, "w") as f:
        json.dump(st, f)


def out(x):
    print(json.dumps(x) if not isinstance(x, str) else x)


def fail(msg):
    print(msg, file=sys.stderr if name == "pvesh" else sys.stdout)
    sys.exit(2)


if name == "pvesh" and a[0] in ("create", "set"):
    opts = dict(zip(a[2::2], a[3::2], strict=True))
    if a[1].endswith("/disks/directory"):
        disk = next(d for d in st["disks"] if d["devpath"] == opts["--device"])
        disk["used"] = "partitions"
        st["storage"].append({"storage": opts["--name"], "active": int(a[1].split("/")[2] == os.uname().nodename),
                              "content": "rootdir,images,backup",
                              "avail": 200 * GB})
    else:
        key = opts.get("--id") or a[1].rsplit("/", 1)[1]
        st["jobs"] = [j for j in st["jobs"] if j["id"] != key] + [
            {"id": key, "schedule": opts["--schedule"], "storage": opts["--storage"], "all": 1, "enabled": 1,
             "prune-backups": {"keep-last": opts["--prune-backups"].split("=")[1]}}]
    save()
elif name == "pvesh":
    p = a[1]
    parts = p.strip("/").split("/")
    if p == "/cluster/resources":
        out([{k: v for k, v in g.items() if k not in ("config", "snap", "pending")} for g in st["guests"].values()])
    elif p == "/nodes/localhost/status":
        out({"pveversion": "9", "cpuinfo": {"cpus": 6}, "cpu": 0.02, "uptime": 9999,
             "memory": {"used": 5 * GB, "total": 8 * GB}})
    elif p == "/nodes/localhost/storage":
        out(st["storage"])
    elif p == "/cluster/nextid":
        out(json.dumps(str(max(map(int, st["guests"])) + 1)))
    elif p == "/cluster/backup":
        out(st["jobs"])
    elif p == "/storage":
        out(st["storage"])
    elif p == "/nodes/localhost/disks/list":
        out(st["disks"])
    elif parts[-1] == "content":
        out([{"vmid": 100, "ctime": 1766900000, "size": 4 * GB}])
    else:
        g = st["guests"][parts[3]]
        tail = parts[4]
        if tail == "config":
            out(g["config"])
        elif tail == "pending":
            out(g["pending"])
        elif tail == "snapshot":
            out([{"name": s} for s in g["snap"]] + [{"name": "current"}])
        elif tail == "status":
            out({"status": g["status"]})
elif name in ("pct", "qm"):
    verb = a[0]
    if verb == "list":
        out("VMID Status Lock Name\n" + "\n".join(f"{k} {g['status']} {g['name']}" for k, g in st["guests"].items()
                                                   if g["type"] == "lxc"))
        sys.exit()
    if verb == "create":
        opts = dict(zip(a[3::2], a[4::2]))
        st["guests"][a[1]] = {"vmid": int(a[1]), "type": "lxc", "name": opts["--hostname"], "status": "running",
                              "maxmem": int(opts["--memory"]) * 2**20, "mem": 0,
                              "config": {"rootfs": "local-lvm:x"}, "snap": [], "pending": []}
        save()
        sys.exit()
    g = st["guests"][a[1]]
    if verb == "status":
        out(f"status: {g['status']}")
    elif verb == "set":
        for k, v in zip(a[2::2], a[3::2]):
            g["config"][k[2:]] = v
        save()
    elif verb == "resize":
        g["config"][a[2]] += a[3]
        save()
    elif verb in ("reboot", "start", "shutdown", "stop"):
        g["status"] = "stopped" if verb in ("shutdown", "stop") else "running"
        save()
    elif verb == "snapshot":
        if st.get("snapfail"):
            fail("snapshot feature is not available")
        g["snap"].append(a[2])
        save()
    elif verb == "delsnapshot":
        g["snap"].remove(a[2])
        save()
    elif verb == "rollback":
        g["status"] = "running"
        save()
    elif verb == "exec":
        cmd = a[a.index("--") + 1:]
        if cmd[:2] == ["test", "-x"]:
            sys.exit(0 if cmd[2] in ("/usr/bin/apt-get", "/usr/local/bin/hosec-update") else 1)
        if g["name"] == "claude-zugang":       # Installation: Befehle erkennen statt ausführen
            text = cmd[-1]
            if "known_hosts" in text:
                with open(os.path.join(root, "known_hosts.in"), "w") as f:
                    f.write(sys.stdin.read())
            elif "tar x" in text:
                sys.exit(0 if b"server/setup.sh" in sys.stdin.buffer.read() else 1)
            elif "id_ed25519.pub" in text:
                out("ssh-ed25519 AAAATEST")
            elif text == "/usr/local/bin/claude-zugang-adresse":
                out("https://geheim")
            sys.exit(0)
        if cmd[0] == "bash":
            os.execvp("bash", ["bash", *cmd[1:]])
        if cmd[0] == "hostname":
            out("192.168.178.90 fd00::1")
        elif "upgrade" in cmd:
            out("7 upgraded, 0 newly installed, 0 to remove")
        elif cmd[0] == "journalctl":
            out("log von innen, token=geheim123 123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
        elif cmd[0].endswith("hosec-update"):
            out("Fertig.")
elif name == "pveam":
    if a[0] == "available":
        out("system debian-13-standard_13.6-1_amd64.tar.zst\nsystem debian-13-standard_13.6-1_arm64.tar.zst")
elif name == "wipefs":
    out(st.get("signatures", {}).get(a[-1], ""))
elif name == "pvesm" and a[0] == "set":
    next(s for s in st["storage"] if s["storage"] == a[1])["content"] = a[3]
    save()
elif name == "pvesm":
    out("Name Type Status\nlocal-lvm lvmthin active 1")
elif name == "ip":
    out([{"addr_info": [{"local": "192.168.178.121", "prefixlen": 24}]}])
elif name == "journalctl":
    out("log vom proxmox")
