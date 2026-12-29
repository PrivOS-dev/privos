"""What an app may do: Flatpak permissions (the app's own list plus the user's overrides) in a form the window can show.

The keys are the ones of the metadata file of an app:
    [Context]  shared= sockets= devices= features= filesystems= persistent=   (lists separated by ;)
    [Session Bus Policy] / [System Bus Policy]   name=talk|own|see|none
    [Environment]  NAME=value
An override (flatpak override --user) uses the same format; an entry that starts with ! takes that permission away.
"""
import configparser
import io
import os

from . import core

LEVELS = ("low", "medium", "high", "critical")

# (group, value) -> (id for the window's text, level). Everything else of a known group is shown as "other" at "medium".
KNOWN = {
    ("shared", "network"): ("network", "medium"),
    ("shared", "ipc"): ("ipc", "low"),
    ("sockets", "x11"): ("x11", "low"),                     # (PrivOS has no X11 server; an app that knows nothing else: see describe)
    ("sockets", "fallback-x11"): ("x11-fallback", "low"),
    ("sockets", "wayland"): ("wayland", "low"),
    ("sockets", "pulseaudio"): ("audio", "medium"),
    ("sockets", "session-bus"): ("session-bus", "critical"),
    ("sockets", "system-bus"): ("system-bus", "critical"),
    ("sockets", "ssh-auth"): ("ssh-auth", "critical"),
    ("sockets", "gpg-agent"): ("gpg-agent", "critical"),
    ("sockets", "cups"): ("print", "low"),
    ("sockets", "pcsc"): ("smartcard", "medium"),
    ("sockets", "inherit-wayland-socket"): ("wayland", "low"),
    ("devices", "dri"): ("gpu", "low"),
    ("devices", "all"): ("devices-all", "high"),
    ("devices", "kvm"): ("kvm", "medium"),
    ("devices", "shm"): ("shm", "low"),
    ("devices", "input"): ("input", "medium"),
    ("devices", "usb"): ("usb", "high"),
    ("features", "devel"): ("devel", "high"),
    ("features", "multiarch"): ("multiarch", "low"),
    ("features", "bluetooth"): ("bluetooth", "medium"),
    ("features", "canbus"): ("canbus", "medium"),
    ("features", "per-app-dev-shm"): ("shm", "low"),
}
FILESYSTEMS = {
    "host": ("fs-host", "critical"), "home": ("fs-home", "critical"), "host-os": ("fs-host-os", "high"),
    "host-etc": ("fs-host-etc", "high"), "host-root": ("fs-host", "critical"),
}
# the sockets and files with which the desktop itself is run: whoever has one of them sees the whole screen, answers questions for you or starts programs
DESKTOP = tuple("xdg-run/" + x for x in ("hypr", "wayland-", "bus", "dbus", "systemd", "quickshell", "privos"))
# where it is written what the desktop starts, or what an app may do: whoever may change something there starts programs, too, a little later
STARTS = ("xdg-config", "xdg-data", "~/.local")
STARTS_IN = ("xdg-config/hypr", "xdg-config/kitty", "xdg-config/privos", "xdg-data/dbus-1", "xdg-data/flatpak", "~/.bash", "~/.profile", "~/.local/bin")
XDG = ("xdg-desktop", "xdg-documents", "xdg-download", "xdg-music", "xdg-pictures", "xdg-public-share", "xdg-templates", "xdg-videos")
BUS_ESCAPE = {"org.freedesktop.Flatpak": ("escape", "critical"), "org.freedesktop.secrets": ("secrets", "high"),
              "org.freedesktop.impl.portal.PermissionStore": ("permission-store", "medium")}
OV_KIND = {"shared": "share", "sockets": "socket", "devices": "device", "features": "feature"}     # group of the file -> flatpak override kind
BUS_QUIET = ("org.freedesktop.Notifications", "org.freedesktop.portal.", "org.freedesktop.FileManager1")


def parse(text):
    """Keyfile text -> {"context": {key: [items]}, "session": {name: policy}, "system": {...}, "env": {...}}."""
    cp = configparser.RawConfigParser(strict=False, interpolation=None, delimiters=("=",))
    cp.optionxform = str
    try:
        cp.read_file(io.StringIO(text or ""))
    except configparser.Error:
        raise core.Error("the permission list could not be read") from None
    def items(sec):
        return dict(cp.items(sec)) if cp.has_section(sec) else {}
    ctx = {k: [x for x in v.split(";") if x] for k, v in items("Context").items()}
    return {"context": ctx, "session": items("Session Bus Policy"), "system": items("System Bus Policy"),
            "env": items("Environment")}


def merge(base, override):
    """The effective permissions: the app's own list with the user's override applied (! removes, anything else adds)."""
    out = {"context": {k: list(v) for k, v in base["context"].items()}, "session": dict(base["session"]),
           "system": dict(base["system"]), "env": dict(base["env"])}
    for k, vals in override["context"].items():
        cur = out["context"].setdefault(k, [])
        for v in vals:
            if v.startswith("!"):
                cur[:] = [x for x in cur if x != v[1:] and x.split(":")[0] != v[1:].split(":")[0]]
            elif v not in cur:
                cur.append(v)
    for sec in ("session", "system", "env"):
        for k, v in override[sec].items():
            if v in ("none", "") and sec != "env":
                out[sec].pop(k, None)
            else:
                out[sec][k] = v
    return out


def fs_item(raw):
    """One filesystems entry -> (id, level, arg, mode); mode is rw (default), ro or create."""
    neg = raw.startswith("!")
    raw = raw[1:] if neg else raw
    path, _, mode = raw.partition(":")
    mode = mode or "rw"
    if path in FILESYSTEMS:
        pid, level = FILESYSTEMS[path]
        return pid, level if mode != "ro" else ("high" if level == "critical" else "medium"), path, mode
    head = path.split("/")[0]
    if head in XDG:
        return "fs-xdg", "medium" if mode == "ro" else "high", path, mode
    if path == "xdg-run" or path.startswith(DESKTOP) or path == "/run" or path.startswith("/run/"):
        return "escape", "critical", path, mode
    place = path.rstrip("/")
    for long, short in (("~/.config", "xdg-config"), ("~/.local/share", "xdg-data")):
        if place == long or place.startswith(long + "/"):
            place = short + place[len(long):]
    if mode != "ro" and (place in STARTS or place.startswith(STARTS_IN)):
        return "escape", "critical", path, mode
    if path.startswith("xdg-run/pipewire-"):                # the socket of the sound server: more than a file
        return "pipewire", "medium", path, mode
    if path.startswith(("~/", "/")) or path == "~":
        return "fs-path", "medium" if mode == "ro" else "high", path, mode
    return "fs-other", "medium", path, mode


def describe(eff):
    """Effective permissions -> a list of {id, level, arg, mode} the window turns into sentences, worst first."""
    out = []
    wayland = {"wayland", "inherit-wayland-socket"} & set(eff["context"].get("sockets", []))
    for group in ("shared", "sockets", "devices", "features"):
        for v in eff["context"].get(group, []):
            if v.startswith("!"):
                continue
            pid, level = KNOWN.get((group, v), ("other-" + group, "medium"))
            only = pid in ("x11", "x11-fallback") and not wayland        # it has no window in PrivOS, so it will hardly start
            if only:
                pid, level = "x11", "medium"
            out.append({"id": pid, "level": level, "arg": v if pid.startswith("other") else "", "mode": "only" if only else "", "ov": [OV_KIND[group], v]})
    for raw in eff["context"].get("filesystems", []):
        if raw.startswith("!"):
            continue
        pid, level, arg, mode = fs_item(raw)
        out.append({"id": pid, "level": level, "arg": arg, "mode": mode, "ov": ["filesystem", arg]})
    for name, policy in sorted(eff["session"].items()):
        if policy in ("none", "see"):
            continue
        if name in BUS_ESCAPE:
            pid, level = BUS_ESCAPE[name]
        elif name.startswith(BUS_QUIET):
            continue
        else:
            pid, level = "bus-talk", "medium"
        out.append({"id": pid, "level": level, "arg": name, "mode": policy, "ov": ["talk", name]})
    for name, policy in sorted(eff["system"].items()):
        if policy not in ("none", "see"):
            out.append({"id": "system-bus-name", "level": "medium", "arg": name, "mode": policy, "ov": ["system-talk", name]})
    # one entry per (id, arg): "wayland" can come twice
    seen, uniq = set(), []
    for p in out:
        key = (p["id"], p["arg"])
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    uniq.sort(key=lambda p: (-LEVELS.index(p["level"]), p["id"], p["arg"]))
    return uniq


def worst(perms):
    return max((LEVELS.index(p["level"]) for p in perms), default=0)


def load_override(app_id, install=None):
    path = os.path.join(install or core.installation_dir(), "overrides", app_id)
    try:
        with open(path, encoding="utf-8") as fh:
            return parse(fh.read())
    except OSError:
        return parse("")


def override_args(change):
    """{"share": {"network": True}, "socket": {...}, "device": {...}, "filesystem": {"xdg-download:ro": True, "home": False}}
    -> arguments for flatpak override: True adds (--share=network), False takes away (--unshare=network, --nofilesystem=home)."""
    args = []
    for kind, plus, minus in (("share", "--share=", "--unshare="), ("socket", "--socket=", "--nosocket="),
                              ("device", "--device=", "--nodevice="), ("feature", "--allow=", "--disallow="),
                              ("filesystem", "--filesystem=", "--nofilesystem="), ("talk", "--talk-name=", "--no-talk-name="),
                              ("system-talk", "--system-talk-name=", "--system-no-talk-name=")):
        for name, on in sorted((change.get(kind) or {}).items()):
            if not name or name.startswith("-") or any(c in name for c in " \t\n=;"):
                raise core.Error("%r is not a permission name" % name)
            args.append((plus if on else minus) + name)
    return args
