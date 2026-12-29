#!/usr/bin/env python3
"""Tests of the helper behind the Apps window (lfs/branding/flatpak/privos_flatpak: perms, ops, catalog, backend).

    python3 -I tools/appstest.py --host           no VM and no real flatpak: a FAKE `flatpak` command stands in. It proves what is parsed, which
                                                  words are refused before they reach a command line, how a download is paused, resumed and
                                                  cancelled and that the JSON-lines protocol of `privos-flatpak backend` holds. It proves
                                                  NOTHING about flatpak itself.
    python3 -u -I tools/appstest.py IMG OUTDIR [--helper DIR]    VM: phase `apps` of tools/flatpaktest.py: the same helper against the REAL flatpak and a
                                                  signed repository that is built inside a test image (never the real privos.img), served
                                                  on 127.0.0.1 with no network access (what flatpak prints, sizes, progress, pause, update)

The results are lines PASS/FAIL; the exit code is the number of FAILs (0 = all good), printed as APPSTEST-EXIT=n.
"""
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.normpath(os.path.join(HERE, "..", "branding", "flatpak"))
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond)))
    print(("PASS  " if cond else "FAIL  ") + name + (("  [" + str(detail)[:200].replace("\n", " ") + "]") if detail != "" else ""), flush=True)
    return bool(cond)


# ------------------------------------------------------------------------------------------------ the fake flatpak
FAKE = r'''#!%(py)s -I
# a stand-in for `flatpak` (host test only): answers from FAKE_DIR/state.json, logs every call, pretends to download
import json, os, sys, time
D = os.environ["FAKE_DIR"]
st = json.load(open(os.path.join(D, "state.json")))
a = sys.argv[1:]
open(os.path.join(D, "calls.log"), "a").write(" ".join(a) + "\n")
cmd = a[0] if a else ""
flags = [x for x in a[1:] if x.startswith("-")]
pos = [x for x in a[1:] if not x.startswith("-")]
def out(s): sys.stdout.write(s); sys.stdout.flush()
def save(): json.dump(st, open(os.path.join(D, "state.json"), "w"))
if cmd == "list" and "--columns=ref,active" in flags:
    for e in st["apps" if "--app" in flags else "runtimes"]:
        out("\t".join([e["ref"], e.get("active", "a1")]) + "\n")
elif cmd == "list":
    for e in st["apps" if "--app" in flags else "runtimes"]:
        out("\t".join([e["id"], e["name"], e["version"], e["branch"], e["origin"], e["size"], e["ref"], "user"]) + "\n")
elif cmd == "remotes":
    for r in st["remotes"]:
        out("\t".join([r["name"], r["url"], r["options"], r["title"]]) + "\n")
elif cmd == "remote-ls":
    if st.get("offline"):
        sys.stderr.write("error: Unable to load summary from remote flathub: Could not connect\n"); sys.exit(1)
    for u in st["updates"]:
        out("\t".join([u["id"], u["ref"], u["origin"], u["download"], u["installed"], u["name"]]) + "\n")
elif cmd == "info" and "--show-metadata" in flags:
    out(st["metadata"][pos[-1]])
elif cmd == "info" and "--show-permissions" in flags:
    out(st["permissions"][pos[-1]])
elif cmd == "info":
    e = next((x for x in st["apps"] + st["runtimes"] if "/" + x["id"] + "/" in "/" + pos[-1] + "/"), None)
    if e is None:
        sys.stderr.write("error: %%s not installed\n" %% pos[-1]); sys.exit(1)
    out("          ID: %%s\n         Ref: %%s\n      Origin: %%s\n      Branch: %%s\n     Version: %%s\n   Installed: %%s\n     Runtime: org.fake.Platform/x86_64/1\n      Commit: abc123\n" %%
        (e["id"], pos[-1], e["origin"], e["branch"], e["version"], e["size"]))
elif cmd == "remote-info" and "--show-metadata" in flags:
    out(st.get("metadata_new", st["metadata"])[pos[-1].split("/")[1]])
elif cmd == "remote-info":
    out("          ID: x\n         Ref: %%s\n    Download: 41.8 MB\n   Installed: 118.0 MB\n     Runtime: org.fake.Platform/x86_64/1\n      Commit: def456\n" %% pos[-1])
elif cmd == "override":
    pass
elif cmd == "update" and "--noninteractive" in flags:
    for ref in pos:
        if "Fail" in ref:
            sys.stderr.write("Warning: Failed to update %%s\nerror: There were one or more errors\n" %% ref)
            continue
        for kind in ("apps", "runtimes"):
            for e in st[kind]:
                if ("app/" if kind == "apps" else "runtime/") + e["ref"] == ref:
                    e["active"] = "b2"
        st["updates"] = [u for u in st["updates"] if u["ref"] != ref]
    save()
    sys.exit(1 if any("Fail" in r for r in pos) else 0)
elif cmd in ("install", "update", "uninstall"):
    ref = pos[-1] if pos else ""
    if "Fail" in ref:
        out("error: Unable to connect to the remote: the connection was closed\n"); sys.exit(1)
    delay = float(os.environ.get("FAKE_DELAY", "0.02"))
    for i in range(1, 11):
        out("Installing 1/2… ███ %%3d%%%%  2.4 MB/s\r" %% (i * 10) + "\x1b]9;4;1;%%d\x1b\\\\" %% (i * 10))
        time.sleep(delay)
    out("\nDone\n")
    if cmd == "install":
        parts = ref.split("/")
        st["apps"].append({"id": parts[1], "name": parts[1].split(".")[-1], "version": "1.0", "branch": parts[3], "origin": pos[0], "size": "5.0 MB", "ref": "/".join(parts[1:])})
        save()
    elif cmd == "uninstall" and "--unused" not in flags:
        st["apps"] = [x for x in st["apps"] if "app/" + x["ref"] != ref]
        save()
else:
    sys.stderr.write("fake flatpak: unknown command %%s\n" %% cmd); sys.exit(2)
'''

STATE = {
    "remotes": [{"name": "flathub", "url": "https://dl.flathub.org/repo/", "options": "", "title": "Flathub"}],
    "apps": [{"id": "org.fake.Edit", "name": "Edit", "version": "1.0", "branch": "stable", "origin": "flathub", "size": "12.3 MB", "ref": "org.fake.Edit/x86_64/stable"}],
    "runtimes": [{"id": "org.fake.Platform", "name": "Fake Platform", "version": "", "branch": "1", "origin": "flathub", "size": "1.2 GB", "ref": "org.fake.Platform/x86_64/1"}],
    "updates": [{"id": "org.fake.Edit", "ref": "app/org.fake.Edit/x86_64/stable", "origin": "flathub", "download": "3.2 MB", "installed": "12.5 MB", "name": "Edit"}],
    "metadata": {
        "org.fake.Edit": "[Application]\nname=org.fake.Edit\nruntime=org.fake.Platform/x86_64/1\n\n[Context]\nshared=network;ipc;\nsockets=x11;wayland;pulseaudio;\n"
                         "devices=dri;\nfilesystems=xdg-documents;home:ro;\n\n[Session Bus Policy]\norg.freedesktop.Flatpak=talk\n",
        "org.fake.New": "[Application]\nname=org.fake.New\n\n[Context]\nsockets=wayland;\ndevices=dri;\n",
    },
    "permissions": {
        "org.fake.Edit": "[Context]\nshared=network;ipc;\nsockets=wayland;pulseaudio;\ndevices=dri;\nfilesystems=xdg-documents;home:ro;\n\n"
                         "[Session Bus Policy]\norg.freedesktop.Flatpak=talk\n",
    },
}

APPSTREAM = """<?xml version="1.0" encoding="UTF-8"?>
<components version="0.16" origin="flathub">
 <component type="desktop-application"><id>org.fake.Edit.desktop</id><name>Edit</name><name xml:lang="de">Bearbeiten</name>
  <summary>A small text editor</summary><summary xml:lang="de">Ein kleiner Texteditor</summary>
  <developer_name>Fake Studio</developer_name><project_license>MIT</project_license>
  <description><p>Writes text.</p><ul><li>one</li><li>two</li></ul></description>
  <categories><category>Utility</category><category>TextEditor</category></categories><keywords><keyword>notes</keyword></keywords>
  <icon type="cached" width="64" height="64">org.fake.Edit.png</icon>
  <bundle type="flatpak" runtime="org.fake.Platform/x86_64/1">app/org.fake.Edit/x86_64/stable</bundle>
  <custom><value key="flathub::verification::verified">true</value><value key="flathub::verification::website">fake.invalid</value></custom>
  <releases><release version="1.0" date="2026-12-01"/></releases></component>
 <component type="desktop-application"><id>org.fake.Paint</id><name>Paint</name><summary>Draw pictures</summary>
  <categories><category>Graphics</category></categories><bundle type="flatpak">app/org.fake.Paint/x86_64/stable</bundle></component>
 <component type="desktop-application"><id>org.fake.Sound</id><name>Sound Thing</name><summary>Mix sound</summary>
  <categories><category>AudioVideo</category><category>Audio</category></categories><bundle type="flatpak">app/org.fake.Sound/x86_64/stable</bundle>
  <custom><value key="flathub::verification::verified">false</value></custom></component>
 <component type="runtime"><id>org.fake.Platform</id><name>Fake Platform</name><summary>not an app</summary></component>
</components>
"""


class Sink:
    """What the back end writes (one JSON line per write call)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.answers, self.events = {}, []

    def write(self, text):
        for line in text.splitlines():
            if not line.strip():
                continue
            o = json.loads(line)
            with self.lock:
                if "event" in o:
                    self.events.append(o)
                else:
                    self.answers[o["id"]] = o
        return len(text)

    def flush(self):
        pass

    def job_states(self, jid):
        with self.lock:
            return [e["job"] for e in self.events if e.get("event") == "job" and e["job"]["id"] == jid]


def wait(cond, timeout=20.0, step=0.02):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False


def host():
    work = tempfile.mkdtemp(prefix="appstest-")
    fake = os.path.join(work, "flatpak")
    with open(fake, "w") as fh:
        fh.write(FAKE % {"py": sys.executable})
    os.chmod(fake, 0o755)
    state_dir = os.path.join(work, "fake")
    os.makedirs(state_dir)
    json.dump(STATE, open(os.path.join(state_dir, "state.json"), "w"))
    os.environ.update(FAKE_DIR=state_dir, FLATPAK_USER_DIR=os.path.join(work, "inst"), XDG_CACHE_HOME=os.path.join(work, "cache"),
                      PRIVOS_FLATPAK_BIN=fake, HOME=work)
    sys.path.insert(0, PKG)
    from privos_flatpak import backend, catalog, core, ops, perms          # after the environment: some of it is read at import
    core.FLATPAK = fake

    def calls():
        try:
            return open(os.path.join(state_dir, "calls.log")).read().splitlines()
        except OSError:
            return []

    # ---------------------------------------------------------------- sizes and names
    check("parse_size reads what flatpak prints", ops.parse_size("8.8 MB") == 8_800_000 and ops.parse_size("1,5 GB") == 1_500_000_000
          and ops.parse_size("512 bytes") == 512 and ops.parse_size("garbage") is None, [ops.parse_size(x) for x in ("8.8 MB", "1,5 GB", "garbage")])
    check("human() prints decimal units like flatpak", ops.human(8_800_000) == "8.8 MB" and ops.human(2_000) == "2.0 kB", [ops.human(8_800_000), ops.human(2_000)])
    bad_refs = ["--system", "app/x/../y/z", "app/a b/x86_64/stable", "", "app/org.x/x86_64/stable\n--user", "app/org.x/x86_64/", "runtime//x86_64/1",
                "app/-org.x/x86_64/stable", "../etc/passwd", "app/org.x/x86_64/stable;rm"]
    refused = 0
    for r in bad_refs:
        try:
            ops.check_ref(r)
        except core.Error:
            refused += 1
    check("check_ref refuses option-like, path-like and shell-like references", refused == len(bad_refs), "%d of %d refused" % (refused, len(bad_refs)))
    check("check_ref accepts normal references",
          ops.check_ref("app/org.gnome.Calculator/x86_64/stable") and ops.check_ref("runtime/org.freedesktop.Platform/x86_64/24.08"))
    ids_bad = 0
    for i in ("--system", "a b", "", "x;y", "../x", "-x"):
        try:
            ops.check_id(i)
        except core.Error:
            ids_bad += 1
    check("check_id refuses what is not an application id", ids_bad == 6, ids_bad)

    # ---------------------------------------------------------------- command lines of the jobs
    argvs = {
        "install": ops.make_argv("install", remote="flathub", ref="app/org.fake.New/x86_64/stable"),
        "update": ops.make_argv("update", refs=["app/org.fake.Edit/x86_64/stable"]),
        "update-all": ops.make_argv("update"),
        "uninstall": ops.make_argv("uninstall", ref="app/org.fake.Edit/x86_64/stable", delete_data=True),
        "unused": ops.make_argv("unused"),
        "catalog": ops.make_argv("catalog", remote="flathub"),
    }
    check("every job runs flatpak on the USER installation, never --system, never through a shell",
          all(v[0] == fake and "--user" in v and "--system" not in v and "--installation" not in "".join(v) and not any(c in "".join(v[1:]) for c in ";|&$`")
              for v in argvs.values()), {k: " ".join(v[1:]) for k, v in argvs.items()})
    check("delete-data only when asked for", "--delete-data" in argvs["uninstall"] and "--delete-data" not in ops.make_argv("uninstall", ref="app/org.fake.Edit/x86_64/stable"))
    errs = 0
    for kw in ({"kind": "install", "remote": "--evil", "ref": "app/org.fake.New/x86_64/stable"}, {"kind": "install", "remote": "flathub", "ref": "--system"},
               {"kind": "update", "refs": ["app/org.fake.Edit/x86_64/stable", "-y"]}, {"kind": "uninstall", "ref": "x"}, {"kind": "rm -rf"},
               {"kind": "catalog", "remote": "a b"}):
        try:
            ops.make_argv(**kw)
        except core.Error:
            errs += 1
    check("make_argv refuses a bad remote, reference or kind", errs == 6, errs)

    # ---------------------------------------------------------------- permissions
    meta = perms.parse(STATE["metadata"]["org.fake.Edit"])
    items = perms.describe(meta)
    ids = [i["id"] for i in items]
    check("the permission list is sorted worst first and has the right levels",
          items[0]["level"] == "critical" and perms.worst(items) == 3 and dict((i["id"], i["level"]) for i in items).get("escape") == "critical"
          and dict((i["id"], i["level"]) for i in items).get("x11") == "low" and dict((i["id"], i["level"]) for i in items).get("gpu") == "low",
          ids)
    x11 = [[(i["id"], i["level"], i["mode"]) for i in perms.describe(perms.parse("[Context]\nsockets=%s;\n" % s)) if i["id"].startswith("x11")]
           for s in ("x11", "fallback-x11", "x11;wayland", "wayland;fallback-x11")]
    check("an app that knows only X11 is told apart: PrivOS has none, so it has no window here",
          x11 == [[("x11", "medium", "only")], [("x11", "medium", "only")], [("x11", "low", "")], [("x11-fallback", "low", "")]], x11)
    fs = {i["id"]: i for i in items}
    check("a folder permission says which folder and whether it may change it", fs.get("fs-home", {}).get("mode") == "ro" and fs.get("fs-xdg", {}).get("arg") == "xdg-documents",
          [(i["id"], i.get("arg"), i.get("mode")) for i in items if i["id"].startswith("fs")])
    pm = ops.permissions("org.fake.Edit")
    check("permissions(): what the app asks for and what it gets now are told apart",
          "x11" in [p["id"] for p in pm["own"]] and "x11" not in [p["id"] for p in pm["effective"]] and "network" in [p["id"] for p in pm["effective"]] and pm["worst"] == 3,
          {"own": [p["id"] for p in pm["own"]], "effective": [p["id"] for p in pm["effective"]]})
    check("override_args: true adds, false takes away", perms.override_args({"share": {"network": False}, "socket": {"x11": False}, "filesystem": {"xdg-download:ro": True}})
          == ["--unshare=network", "--nosocket=x11", "--filesystem=xdg-download:ro"], perms.override_args({"share": {"network": False}, "filesystem": {"xdg-download:ro": True}}))
    bad = 0
    for ch in ({"share": {"--system": True}}, {"filesystem": {"a b": True}}, {"talk": {"x=y": True}}, {"socket": {"": True}}, {"device": {"all;rm": False}}):
        try:
            perms.override_args(ch)
        except core.Error:
            bad += 1
    check("override_args refuses names that could be read as options", bad == 5, bad)

    # ---------------------------------------------------------------- lists from flatpak
    inst = ops.installed()
    check("installed(): apps and runtimes are told apart and sizes are numbers",
          [(e["id"], e["kind"]) for e in inst] == [("org.fake.Edit", "app"), ("org.fake.Platform", "runtime")] and inst[0]["size"] == 12_300_000 and inst[0]["ref"] == "app/org.fake.Edit/x86_64/stable"
          and inst[1]["ref"] == "runtime/org.fake.Platform/x86_64/1", [(e["id"], e["kind"], e["size"], e["ref"]) for e in inst])
    ri = ops.remote_info("flathub", "app/org.fake.New/x86_64/stable")
    check("remote_info(): download and installed size are read", ri["download_size"] == 41_800_000 and ri["installed_size"] == 118_000_000 and ri["runtime"].startswith("org.fake.Platform"), ri)
    ii = ops.info("app/org.fake.Edit/x86_64/stable")
    check("info(): the installed size is read", ii["installed_size"] == 12_300_000 and ii["origin"] == "flathub", ii)
    ups, errs = ops.updates()
    check("updates(): sizes are numbers and the ref is checked", len(ups) == 1 and errs == [] and ups[0]["download_size"] == 3_200_000 and ups[0]["ref"] == "app/org.fake.Edit/x86_64/stable", ups)
    check("permissions of an app that is not installed come from its metadata", ops.permissions_of_metadata(STATE["metadata"]["org.fake.New"])["worst"] == 0)

    # ---------------------------------------------------------------- updates without asking (privos-flatpak auto)
    from privos_flatpak import auto
    import contextlib
    import io
    T = 1800000000
    check("auto: once a day; after a failure an hour later, then two, four ... up to twelve", [auto.due(s, T) for s in ({}, {"at": T - 3600}, {"at": T - 24 * 3600}, {"at": T - 3600, "fails": 1},
          {"at": T - 3600, "fails": 2}, {"at": T - 7200, "fails": 2}, {"at": T - 11 * 3600, "fails": 40}, {"at": T - 12 * 3600, "fails": 40}, {"at": T + 10 ** 9})] ==
          [True, False, True, True, False, True, False, True, True])
    own = "[Context]\nshared=ipc;\nsockets=wayland;\nfilesystems=xdg-download:ro;\n"
    nothing = perms.parse("")
    asks = {"nothing new": (own, []), "the network": (own.replace("ipc;", "ipc;network;"), ["network"]), "a folder that it may only read now": (own.replace("download:ro", "download"), ["fs-xdg"]),
            "all your files": (own.replace("xdg-download:ro;", "xdg-download:ro;home;"), ["fs-home"]), "the graphics card and a tray": (own + "devices=dri;\n[Session Bus Policy]\norg.kde.StatusNotifierWatcher=talk\n", []),
            "programs outside the sandbox": (own + "[Session Bus Policy]\norg.freedesktop.Flatpak=talk\n", ["escape"]),
            "the window manager's own socket": (own.replace("xdg-download:ro;", "xdg-download:ro;xdg-run/hypr:ro;"), ["escape"]), "less than before": ("[Context]\nshared=ipc;\n", []),
            "the sockets of the computer": (own.replace("xdg-download:ro;", "xdg-download:ro;/run/privos;"), ["escape"]),
            "the settings of the desktop, to change them": (own.replace("xdg-download:ro;", "xdg-download:ro;~/.config;"), ["escape"]),
            "... only to read them": (own.replace("xdg-download:ro;", "xdg-download:ro;xdg-config/hypr:ro;"), ["fs-other"]),
            "what other apps may do": (own.replace("xdg-download:ro;", "xdg-download:ro;xdg-data/flatpak/overrides:create;"), ["escape"]),
            "a folder for its settings": (own.replace("xdg-download:ro;", "xdg-download:ro;~/.config/chat:create;"), ["fs-path"]),
            "something nobody knows": (own + "devices=laser;\n", ["other-devices"]),
            "the sound system itself, as Discord does": (own.replace("xdg-download:ro;", "xdg-download:ro;xdg-run/pipewire-0;"), ["pipewire"])}
    got = {k: [p["id"] for p in auto.more(perms.parse(own), perms.parse(v[0]), nothing)] for k, v in asks.items()}
    check("auto: what a new version wants more than the one that is here", got == {k: v[1] for k, v in asks.items()}, got)
    taken = perms.parse("[Context]\nshared=!network;\n")
    check("auto: what you have taken away from an app stays away, so it is no reason to wait", auto.more(perms.parse(own), perms.parse(own.replace("ipc;", "ipc;network;")), taken) == [])

    os.environ["XDG_STATE_HOME"] = os.path.join(work, "state")
    switch = os.path.join(work, "zenup.json")
    auto.SWITCH, core.is_guest = switch, lambda: False
    spath = os.path.join(state_dir, "state.json")

    def world(**more):
        st = json.loads(json.dumps(STATE))
        st["apps"] += [dict(st["apps"][0], id="org.fake.Talk", name="Talk", ref="org.fake.Talk/x86_64/stable")]
        st["metadata"]["org.fake.Talk"] = own
        st["metadata_new"] = dict(st["metadata"])
        st["updates"] += [{"id": "org.fake.Talk", "ref": "app/org.fake.Talk/x86_64/stable", "origin": "flathub", "download": "9 MB", "installed": "30 MB", "name": "Talk"},
                          {"id": "org.fake.Platform", "ref": "runtime/org.fake.Platform/x86_64/1", "origin": "flathub", "download": "9 MB", "installed": "30 MB", "name": "Fake Platform"}]
        st.update(more)
        json.dump(st, open(spath, "w"))
        with contextlib.suppress(OSError):
            os.unlink(auto.state_file())
        open(os.path.join(state_dir, "calls.log"), "w").close()

    def go(now=False):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = auto.main(now)
        return code, json.loads(out.getvalue() or "null"), auto.read(auto.state_file())
    world()
    check("auto: no switch, or it is off: nothing is asked", go() == (0, None, {}) and not calls(), calls())
    json.dump({"auto": False}, open(switch, "w"))
    check("... off", go() == (0, None, {}) and not calls(), calls())
    json.dump({"auto": True}, open(switch, "w"))
    code, said, st = go()
    check("auto: everything that is new is installed, by name", code == 0 and said == {"updated": ["Edit", "Talk"], "held": []} and st["names"] == ["Edit", "Talk"] and st["others"] == 1 and st["fails"] == 0 and not st["error"] and
          any(c == "update --user -y --noninteractive app/org.fake.Edit/x86_64/stable app/org.fake.Talk/x86_64/stable runtime/org.fake.Platform/x86_64/1" for c in calls()), (said, st, calls()[-3:]))
    n = len(calls())
    check("... and then not again on the same day", go()[1] is None and len(calls()) == n)
    code, said, st = go(now=True)
    check("... except when somebody asks for it: nothing new, and what was updated last is still known", said == {"updated": [], "held": []} and st["names"] == ["Edit", "Talk"], (said, st))
    world()
    st0 = json.load(open(spath))
    st0["metadata_new"]["org.fake.Talk"] = own.replace("ipc;", "ipc;network;")
    json.dump(st0, open(spath, "w"))
    code, said, st = go()
    check("auto: an app whose new version wants more waits; the others get theirs", said == {"updated": ["Edit"], "held": ["Talk"]} and [(h["id"], [p["id"] for p in h["more"]]) for h in st["held"]] == [("org.fake.Talk", ["network"])] and
          not any("org.fake.Talk" in c for c in calls() if c.startswith("update")), (said, st, calls()[-2:]))
    code, said, st = go(now=True)
    check("... it is said once", said == {"updated": [], "held": []} and len(st["held"]) == 1, (said, st))
    world(offline=True)
    code, said, st = go()
    check("auto: no connection: said, and another try in an hour", said == {"updated": [], "held": []} and st["fails"] == 1 and "Could not connect" in st["error"] and auto.due(st, st["at"] + 3600) and not auto.due(st, st["at"] + 3000), (said, st))
    world(remotes=[])
    code, said, st = go()
    check("auto: no app was ever installed: nobody is asked", said is None and st["fails"] == 0 and not [c for c in calls() if c.startswith(("remote-ls", "update"))], calls())
    core.is_guest = lambda: True
    world()
    check("auto: not in the Private session", go(now=True) == (0, None, {}) and not calls(), calls())
    json.dump(STATE, open(spath, "w"))

    # ---------------------------------------------------------------- the catalog
    cdir = catalog.catalog_dir("flathub")
    os.makedirs(cdir)
    with gzip.open(os.path.join(cdir, "appstream.xml.gz"), "wt") as fh:
        fh.write(APPSTREAM)
    os.makedirs(os.path.join(cdir, "icons", "64x64"))
    open(os.path.join(cdir, "icons", "64x64", "org.fake.Edit.png"), "wb").write(b"\x89PNG fake")
    apps = catalog.load("flathub", "en")
    byid = {a["id"]: a for a in apps}
    check("the catalog keeps apps and drops runtimes and the .desktop suffix", sorted(byid) == ["org.fake.Edit", "org.fake.Paint", "org.fake.Sound"], sorted(byid))
    check("verification is true, false or unknown (never guessed)", (byid["org.fake.Edit"]["verified"], byid["org.fake.Sound"]["verified"], byid["org.fake.Paint"]["verified"]) == (True, False, None),
          [byid[i]["verified"] for i in sorted(byid)])
    check("the catalog reads developer, licence, version, runtime, categories",
          byid["org.fake.Edit"]["developer"] == "Fake Studio" and byid["org.fake.Edit"]["license"] == "MIT" and byid["org.fake.Edit"]["version"] == "1.0"
          and byid["org.fake.Edit"]["runtime"] == "org.fake.Platform/x86_64/1" and "Utility" in byid["org.fake.Edit"]["categories"])
    de = {a["id"]: a for a in catalog.load("flathub", "de")}
    check("the catalog speaks German when asked", de["org.fake.Edit"]["name"] == "Bearbeiten" and de["org.fake.Edit"]["summary"] == "Ein kleiner Texteditor" and byid["org.fake.Edit"]["name"] == "Edit")
    check("search by word, by category, and the empty search", [a["id"] for a in catalog.search(apps, "text")] == ["org.fake.Edit"]
          and [a["id"] for a in catalog.search(apps, "", "Graphics")] == ["org.fake.Paint"] and len(catalog.search(apps, "")) == 3 and catalog.search(apps, "zzzz") == [],
          [a["id"] for a in catalog.search(apps, "text")])
    cats = dict((c[0], c[1]) for c in catalog.categories(apps))
    check("categories are counted from the catalog", cats.get("Utility") == 1 and cats.get("Graphics") == 1 and cats.get("AudioVideo") == 1, cats)
    check("the second load comes from the cache and is the same", catalog.load("flathub", "en") == apps and os.path.isdir(os.path.join(os.environ["XDG_CACHE_HOME"], "privos-apps")))

    # ---------------------------------------------------------------- jobs (ops.Job against the fake)
    snaps = []
    os.environ["FAKE_DELAY"] = "0.01"
    # what the real flatpak 1.18 wrote while it loaded two pieces from Flathub (27 December 2026, shortened)
    j, tail, seen = ops.Job(0, "install", "mpv", []), [], []
    for raw in (b"\x1b[1m        ID                                    Branch         Op      Remote       Download\x1b[22m",
                b" 1.     org.freedesktop.Platform.codecs-extra  26.08-extra    i       flathub      < 15.8\xc2\xa0MB",
                b" 2.     io.mpv.Mpv                             stable         i       flathub      < 65.1\xc2\xa0MB (partial)", b"",
                b"\x1b[?25l\x1b[6n", b"Installing 1/2\xe2\x80\xa6 \x1b[2m \x1b[22m   0%  0 bytes/s\x1b]9;4;1;0\x1b\\\x1b[6n",
                b"Installing 1/2\xe2\x80\xa6 \x1b[2m##\x1b[22m 100%  2.2\xc2\xa0MB/s  00:01\x1b]9;4;1;100\x1b\\\x1b[6n",
                b"Installing 2/2\xe2\x80\xa6 \x1b[2m \x1b[22m  50%  1.2\xc2\xa0MB/s  00:20\x1b]9;4;1;50\x1b\\\x1b[6n"):
        j.feed(raw, tail)
        seen.append((j.item, j.percent, j.line, j.speed))
    check("the real progress of flatpak: the piece that is loaded now and one number for all pieces",
          seen[5][:3] == ((1, 2), 0, "org.freedesktop.Platform.codecs-extra") and seen[6][1] == 19 and seen[7] == ((2, 2), 59, "io.mpv.Mpv", "1.2 MB/s"), seen[5:])
    job = ops.Job(1, "install", "New", ops.make_argv("install", remote="flathub", ref="app/org.fake.New/x86_64/stable"), ref="app/org.fake.New/x86_64/stable", remote="flathub")
    job.run(snaps.append)
    states = [s["state"] for s in snaps]
    check("a job runs to done, with percent, speed and item counter read from flatpak's terminal output",
          job.state == "done" and job.percent == 100 and any(0 < s["percent"] < 100 for s in snaps) and "2.4 MB/s" in [s["speed"] for s in snaps] and (1, 2) == job.item,
          {"states": sorted(set(states)), "percents": sorted(set(s["percent"] for s in snaps))[:6], "item": job.item})
    check("the install was really asked for (remote and reference passed on)", any(c.startswith("install --user -y flathub app/org.fake.New/x86_64/stable") for c in calls()), calls()[-2:])
    snaps = []
    job = ops.Job(2, "install", "Fail", ops.make_argv("install", remote="flathub", ref="app/org.fake.Fail/x86_64/stable"))
    job.run(snaps.append)
    check("a failing flatpak ends as failed, with its own error line", job.state == "failed" and job.error.startswith("error: Unable to connect"), job.error)
    os.environ["FAKE_DELAY"] = "0.3"
    job = ops.Job(3, "install", "Slow", ops.make_argv("install", remote="flathub", ref="app/org.fake.Slow/x86_64/stable"))
    th = threading.Thread(target=job.run, args=(lambda s: None,), daemon=True)
    th.start()
    wait(lambda: job.percent >= 20, 10)
    job.stop("pause")
    th.join(10)
    check("pause stops flatpak half way (state paused, not failed, not done)", job.state == "paused" and 0 < job.percent < 100, (job.state, job.percent))
    th = threading.Thread(target=job.run, args=(lambda s: None,), daemon=True)
    th.start()
    th.join(30)
    check("resume runs it again to the end (second attempt)", job.state == "done" and job.attempts == 2, (job.state, job.attempts))
    job = ops.Job(4, "install", "Cancel", ops.make_argv("install", remote="flathub", ref="app/org.fake.Cancel/x86_64/stable"))
    th = threading.Thread(target=job.run, args=(lambda s: None,), daemon=True)
    th.start()
    wait(lambda: job.percent >= 20, 10)
    job.stop("cancel")
    th.join(10)
    check("cancel ends the job as cancelled", job.state == "cancelled" and not any("org.fake.Cancel" in a["id"] for a in ops.installed()), job.state)
    os.environ["FAKE_DELAY"] = "0.02"

    # ---------------------------------------------------------------- the JSON-lines protocol
    sink = Sink()
    srv = backend.Server(sink)
    n = [0]

    def ask(cmd, **kw):
        n[0] += 1
        srv.handle(json.dumps(dict(kw, id=n[0], cmd=cmd)))
        return sink.answers[n[0]]

    a = ask("hello")
    check("hello answers with the protocol version", a["ok"] and a["data"]["version"] == 1, a)
    a = ask("no-such-command")
    check("an unknown command is an error, not a crash", not a["ok"] and "unknown" in a["error"], a)
    srv.handle("this is not json")
    check("garbage on the line is answered and the helper goes on", ask("hello")["ok"])
    a = ask("perms", app="org.fake.Edit")
    check("an application is passed as `app`: the request number `id` does not get in its way", a["ok"] and a["data"]["worst"] == 3, a.get("error"))
    a = ask("perms", app="--system")
    check("a bad application id is refused with a sentence", not a["ok"] and "application id" in a["error"], a)
    a = ask("job_start", kind="install", remote="flathub", ref="--system", title="x")
    check("a bad reference is refused before any process starts", not a["ok"] and "reference" in a["error"], a)
    a = ask("job_start", kind="install", remote="x;touch /tmp/pwned", ref="app/org.fake.New/x86_64/stable", title="x")
    check("a bad remote name is refused", not a["ok"] and "remote" in a["error"], a)
    check("... and none of the refused words reached flatpak", not any("--system" in c or "pwned" in c for c in calls()), [c for c in calls() if "system" in c or "pwned" in c])
    a = ask("remotes")
    check("remotes lists the remote with its key list", a["ok"] and a["data"][0]["name"] == "flathub" and a["data"][0]["keys"] == [], a)
    a = ask("installed")
    kinds = dict((e["id"], e["kind"]) for e in a["data"]) if a["ok"] else {}
    check("installed lists apps and runtimes", kinds.get("org.fake.Edit") == "app" and kinds.get("org.fake.Platform") == "runtime", kinds)
    icons = dict((e["id"], e.get("icon", "")) for e in a["data"]) if a["ok"] else {}
    check("installed: an app gets the icon of its source's catalog, a runtime gets none",
          icons.get("org.fake.Edit", "").endswith("/icons/64x64/org.fake.Edit.png") and icons.get("org.fake.Platform", "") == "", icons)
    # an app that no catalog knows gets the icon file Flatpak exported for it: the window never asks the icon theme of the desktop
    exports = os.path.join(core.installation_dir(), "exports")
    hi = os.path.join(exports, "share", "icons", "hicolor")
    for size in ("48x48", "128x128", "512x512"):
        os.makedirs(os.path.join(hi, size, "apps"))
        open(os.path.join(hi, size, "apps", "org.fake.Plain.png"), "wb").write(b"x")
    os.makedirs(os.path.join(hi, "scalable", "apps"))
    open(os.path.join(hi, "scalable", "apps", "org.fake.Vector.svg"), "wb").write(b"<svg/>")
    real_inst = ops.installed
    try:
        check("exported_icon(): the biggest png up to 256 px, else the svg, else nothing; a bad id is refused",
              ops.exported_icon("org.fake.Plain").endswith("/128x128/apps/org.fake.Plain.png") and ops.exported_icon("org.fake.Vector").endswith("/scalable/apps/org.fake.Vector.svg")
              and ops.exported_icon("org.fake.None") == "" and ops.exported_icon("../../etc/passwd") == "" and ops.exported_icon("") == "")
        ops.installed = lambda: real_inst() + [{"id": "org.fake.Plain", "name": "Plain", "version": "", "branch": "stable", "remote": "flathub", "size": 1,
                                                "ref": "app/org.fake.Plain/x86_64/stable", "kind": "app", "options": ""}]
        a = ask("installed")
        icons2 = dict((e["id"], e.get("icon", "")) for e in a["data"]) if a["ok"] else {}
        check("installed: an app that is in no catalog gets its exported icon file, an app of the catalog keeps the catalog's",
              icons2.get("org.fake.Plain", "").endswith("/128x128/apps/org.fake.Plain.png") and icons2.get("org.fake.Edit", "").endswith("/icons/64x64/org.fake.Edit.png"), icons2)
    finally:
        ops.installed = real_inst
        shutil.rmtree(exports, ignore_errors=True)
    a = ask("catalog", lang="en")
    check("catalog: count, categories, have", a["ok"] and a["data"]["count"] == 3 and a["data"]["have"] is True, a["data"] if a["ok"] else a)
    a = ask("search", q="sound", lang="en")
    check("search finds the app and answers with the short form", a["ok"] and [x["id"] for x in a["data"]] == ["org.fake.Sound"] and "description" not in a["data"][0], a)
    a = ask("app", app="org.fake.Edit", lang="en")
    check("app: the long form, with `installed` set from flatpak's list", a["ok"] and a["data"]["installed"] is True and a["data"]["description"].startswith("Writes text"), a.get("error"))
    a = ask("app", app="org.fake.Nothing", lang="en")
    check("app: not in the catalog is an error", not a["ok"] and "catalog" in a["error"], a)
    a = ask("app_remote", remote="flathub", ref="app/org.fake.New/x86_64/stable")
    check("app_remote: sizes and the permissions of an app that is not installed", a["ok"] and a["data"]["download_size"] == 41_800_000 and a["data"]["permissions"]["worst"] == 0, a.get("error"))
    a = ask("updates")
    check("updates over the protocol", a["ok"] and len(a["data"]["updates"]) == 1 and a["data"]["errors"] == [], a)
    # a source that cannot be asked does not hide what the others have, and a lone source that fails is an error
    real_fp, real_remotes = ops._fp, core.remotes
    def broken_fp(*args, **kw):
        if args[:1] == ("remote-ls",) and "broken" in args:
            raise ops.Error("error: Unable to load summary from remote broken: Could not resolve hostname")
        return real_fp(*args, **kw)
    try:
        ops._fp = broken_fp
        core.remotes = lambda: [{"name": "flathub", "url": "", "options": "", "title": ""}, {"name": "broken", "url": "", "options": "", "title": ""}]
        ups2, errs2 = ops.updates()
        check("updates(): one source that cannot be asked is named, and the other still answers",
              len(ups2) == 1 and len(errs2) == 1 and errs2[0][0] == "broken" and "resolve" in errs2[0][1], (ups2, errs2))
        a = ask("updates")
        check("... over the protocol as a list of sentences", a["ok"] and len(a["data"]["updates"]) == 1 and len(a["data"]["errors"]) == 1 and a["data"]["errors"][0].startswith("broken: "), a)
        core.remotes = lambda: [{"name": "broken", "url": "", "options": "", "title": ""}]
        try:
            ops.updates()
            check("updates(): when every source fails it is an error", False)
        except ops.Error as e:
            check("updates(): when every source fails it is an error", "resolve" in str(e), str(e))
    finally:
        ops._fp, core.remotes = real_fp, real_remotes
    a = ask("override", app="org.fake.Edit", change={"share": {"network": False}})
    check("override reaches flatpak as --unshare (and `--user`)", a["ok"] and any(c.startswith("override --user --unshare=network org.fake.Edit") for c in calls()), calls()[-1:])
    a = ask("override", app="org.fake.Edit", change={"share": {"--system": True}})
    check("an override with a name like an option is refused", not a["ok"] and "permission name" in a["error"], a)
    a = ask("override_reset", app="org.fake.Edit")
    check("override_reset asks flatpak to --reset", a["ok"] and any(c.startswith("override --user --reset org.fake.Edit") for c in calls()))

    # the queue: install, pause, resume, cancel, retry, remove
    os.environ["FAKE_DELAY"] = "0.02"
    a = ask("job_start", kind="install", remote="flathub", ref="app/org.fake.Queue/x86_64/stable", title="Queue")
    jid = a["data"]["id"]
    check("job_start answers with the new job", a["ok"] and a["data"]["state"] in ("queued", "starting", "running") and a["data"]["title"] == "Queue", a)
    check("the job runs to done and says so in events", wait(lambda: any(j["state"] == "done" for j in sink.job_states(jid))),
          sorted(set(j["state"] for j in sink.job_states(jid))))
    check("... after which flatpak lists the app", any(e["id"] == "org.fake.Queue" for e in ask("installed")["data"]))
    os.environ["FAKE_DELAY"] = "0.3"
    jid = ask("job_start", kind="install", remote="flathub", ref="app/org.fake.Queue2/x86_64/stable", title="Queue2")["data"]["id"]
    jid2 = ask("job_start", kind="install", remote="flathub", ref="app/org.fake.Queue3/x86_64/stable", title="Queue3")["data"]["id"]
    wait(lambda: any(j["state"] == "running" and j["percent"] >= 20 for j in sink.job_states(jid)), 10)
    check("the second download waits for the first (one at a time)", sink.job_states(jid2)[-1]["state"] == "queued", sink.job_states(jid2)[-1]["state"])
    ask("job", job=jid, action="pause")
    check("pause: the job is paused", wait(lambda: sink.job_states(jid)[-1]["state"] == "paused", 10), sink.job_states(jid)[-1]["state"])
    check("... and the next one starts in its place", wait(lambda: sink.job_states(jid2)[-1]["state"] in ("starting", "running"), 10), sink.job_states(jid2)[-1]["state"])
    ask("job", job=jid2, action="cancel")
    check("cancel: the job is cancelled", wait(lambda: sink.job_states(jid2)[-1]["state"] == "cancelled", 10), sink.job_states(jid2)[-1]["state"])
    os.environ["FAKE_DELAY"] = "0.02"
    ask("job", job=jid, action="resume")
    check("resume: the paused job finishes (second attempt)", wait(lambda: sink.job_states(jid)[-1]["state"] == "done", 20) and sink.job_states(jid)[-1]["attempts"] == 2,
          (sink.job_states(jid)[-1]["state"], sink.job_states(jid)[-1]["attempts"]))
    ask("job", job=jid2, action="retry")
    check("retry: a cancelled job can be run again", wait(lambda: sink.job_states(jid2)[-1]["state"] == "done", 20), sink.job_states(jid2)[-1]["state"])
    a = ask("job", job=jid2, action="remove")
    check("remove takes a finished job out of the list", a["ok"] and a["data"].get("removed") is True and all(j["id"] != jid2 for j in ask("jobs")["data"]), a)
    a = ask("job", job=99999, action="pause")
    check("a job that does not exist is an error", not a["ok"] and "no such download" in a["error"], a)

    # ---------------------------------------------------------------- the real process, the real pipes
    env = dict(os.environ, PYTHONPATH="")
    code = "import sys; sys.path.insert(0, %r); from privos_flatpak.cli import main; sys.exit(main(['backend']))" % PKG
    p = subprocess.Popen([sys.executable, "-I", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
    first = p.stdout.readline()
    p.stdin.write(json.dumps({"id": 1, "cmd": "hello"}) + "\n")
    p.stdin.flush()
    second = p.stdout.readline()
    p.stdin.close()
    try:
        rc = p.wait(10)
    except subprocess.TimeoutExpired:
        p.kill()
        rc = "hung"
    check("`privos-flatpak backend` says ready, answers, and ends when its input closes",
          json.loads(first).get("event") == "ready" and json.loads(second).get("ok") is True and rc == 0, (first.strip(), second.strip(), rc))
    return 0


def vm(img, out, extra=()):
    return subprocess.call([sys.executable, "-u", "-I", os.path.join(HERE, "flatpaktest.py"), img, out, "apps"] + list(extra))


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--host":
        host()
        bad = [n for n, ok in RESULTS if not ok]
        print("\n%d checks, %d failed%s" % (len(RESULTS), len(bad), (": " + "; ".join(bad)) if bad else ""))
        print("APPSTEST-EXIT=%d" % len(bad))
        return min(len(bad), 1)
    if len(sys.argv) >= 3:
        rc = vm(sys.argv[1], sys.argv[2], sys.argv[3:])        # e.g. --helper DIR
        print("APPSTEST-VM-EXIT=%d" % rc)
        return min(rc, 1)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
