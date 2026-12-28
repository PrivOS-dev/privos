"""`privos-flatpak auto`: once a day the apps get their updates without anybody asking (docs/UPDATE.md, "The browser and the apps"). The shell of the desktop
starts it now and then; it knows by itself whether it is time.

An update that wants to do more than the app may do now is not installed. It waits in the Apps window, where one can see what it wants."""
import contextlib
import fcntl
import json
import os
import subprocess
import time

from . import core, ops, perms
from .core import Error

SWITCH = "/run/privos/zenup.json"           # one switch for the browser and the apps (Settings > Updates); /usr/lib/privos/zenup keeps it
DAY, HOUR = 86400, 3600
# what an app may talk to is mostly the tray, the file manager or a password store that PrivOS does not have: new names there are not worth stopping an update for
QUIET = ("bus-talk", "system-bus-name")


def state_file():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "privos", "app-updates.json")


def read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            o = json.load(fh)
        return o if isinstance(o, dict) else {}
    except (OSError, ValueError):
        return {}


def write(path, o):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path + ".new", "w", encoding="utf-8") as fh:
        json.dump(o, fh, ensure_ascii=False)
    os.replace(path + ".new", path)


def due(st, now):
    """about once a day; after a failure an hour later, then two, four ... up to twelve"""
    at = st.get("at") if isinstance(st.get("at"), int) and st["at"] <= now + HOUR else 0
    fails = st.get("fails") if isinstance(st.get("fails"), int) else 0
    return now - at >= (HOUR * min(12, 1 << min(8, fails - 1)) if fails else DAY - HOUR)


def more(own, new, override):
    """what the new version may do and the installed one may not -> permissions as the window shows them"""
    had = {(p["id"], p["arg"]): p for p in perms.describe(own)}
    out = []
    for p in perms.describe(perms.merge(new, override)):
        q = had.get((p["id"], p["arg"]))
        if p["level"] == "low" or p["id"] in QUIET or (q and (p["mode"] == q["mode"] or q["mode"] in ("rw", "create", "own"))):
            continue
        out.append({k: p[k] for k in ("id", "level", "arg", "mode")})
    return out


def commits():
    """{ref: commit} of what is installed"""
    out = {}
    for kind in ("app", "runtime"):
        for line in ops._fp("list", "--user", "--" + kind, "--columns=ref,active").splitlines():
            f = line.split("\t")
            if len(f) == 2:
                out[kind + "/" + f[0]] = f[1]
    return out


def round_(st):
    """look and update -> (names of the updated apps, names of those that wait since now, did everything work?)"""
    ups, errors = ops.updates()
    names = {x["ref"]: x["name"] for x in ops.installed()}
    held, go = [], []
    for u in ups:
        if u["ref"].startswith("app/"):
            try:
                extra = more(perms.parse(ops._fp("info", "--user", "--show-metadata", u["id"])), perms.parse(ops.remote_metadata(u["remote"], u["ref"])), perms.load_override(u["id"]))
            except Error as e:
                errors.append((u["remote"], str(e)))
                continue
            if extra:
                held.append({"id": u["id"], "ref": u["ref"], "name": names.get(u["ref"], u["name"]), "more": extra})
                continue
        go.append(u["ref"])
    before = commits()
    if go:
        p = subprocess.run([core.FLATPAK, "update", "--user", "-y", "--noninteractive", *map(ops.check_ref, go)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE, text=True, env=dict(os.environ, LC_ALL="C.UTF-8", LANGUAGE=""))
        if p.returncode:
            errors.append(("", core._first_line(p.stderr) or "flatpak failed (exit %d)" % p.returncode))
    after = commits()
    new = [r for r in after if r in before and after[r] != before[r]]
    apps = sorted({names.get(r, r.split("/")[1]) for r in new if r.startswith("app/")}, key=str.lower)
    was = {h.get("id") for h in st.get("held") or [] if isinstance(h, dict)}
    st.update(ok=int(time.time()), held=held, error="; ".join(("%s: %s" % e).lstrip(": ") for e in errors)[:300])
    if new:
        st.update(names=apps, others=len(new) - len([r for r in new if r.startswith("app/")]), updated=int(time.time()))
    return apps, [h["name"] for h in held if h["id"] not in was], not errors


def main(now=False):
    path = state_file()
    if core.is_guest() or not now and read(SWITCH).get("auto") is not True:
        return 0
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path + ".lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        st = read(path)
        if not now and not due(st, int(time.time())):
            return 0
        st["at"] = int(time.time())
        with contextlib.suppress(Error):
            if not core.remotes():                          # nothing was ever installed from anywhere
                st.update(ok=st["at"], fails=0, error="", held=[])
                write(path, st)
                return 0
        try:
            apps, held, well = round_(st)
        except Error as e:
            apps, held, well = [], [], False
            st["error"] = str(e)[:300]
        st["fails"] = 0 if well else (st["fails"] if isinstance(st.get("fails"), int) else 0) + 1
        write(path, st)
        print(json.dumps({"updated": apps, "held": held}, ensure_ascii=False))
    return 0
