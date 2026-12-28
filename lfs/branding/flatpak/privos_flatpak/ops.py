"""Looking at and changing the user installation: the lists, the sizes, the permissions, and the jobs (install, update, remove)
that run flatpak on a terminal of its own so that its progress bar can be read.

Everything goes through the `flatpak` command line (the same version that the user types), always with --user.
"""
import fcntl
import os
import re
import signal
import struct
import subprocess
import termios
import threading
import time

from . import core, perms
from .core import Error

UNITS = {"bytes": 1, "byte": 1, "B": 1, "kB": 1000, "KB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3, "TB": 1000 ** 4}
SIZE_RE = re.compile(r"^\s*([0-9]+(?:[.,][0-9]+)?)\s*([A-Za-z]+)\s*$")
REF_RE = re.compile(r"^(app|runtime)/[A-Za-z0-9_][A-Za-z0-9_.-]*/[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+$")
ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,200}$")
REMOTE_RE = core.NAME_RE
APP_ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")
ENV = {"LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "LANGUAGE": "", "TERM": "xterm-256color", "NO_COLOR": ""}


def parse_size(text):
    """'8.8 MB' -> 8800000 (flatpak prints decimal units); None when it is not a size."""
    m = SIZE_RE.match(text or "")
    if not m or m.group(2) not in UNITS:
        return None
    return int(float(m.group(1).replace(",", ".")) * UNITS[m.group(2)])


def human(n):
    for unit, size in (("GB", 1000 ** 3), ("MB", 1000 ** 2), ("kB", 1000)):
        if n >= size:
            return "%.1f %s" % (n / size, unit)
    return "%d B" % n


def check_ref(ref):
    if not REF_RE.match(ref or ""):
        raise Error("%r is not a Flatpak reference (app/ID/arch/branch)" % ref)
    return ref


def check_id(app_id):
    if not ID_RE.match(app_id or ""):
        raise Error("%r is not an application id" % app_id)
    return app_id


def _fp(*args, timeout=120):
    env = dict(os.environ, LC_ALL="C.UTF-8", LANGUAGE="")
    try:
        p = subprocess.run([core.FLATPAK, *args], capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        raise Error("flatpak is not installed") from None
    except subprocess.TimeoutExpired:
        raise Error("flatpak did not answer in time") from None
    if p.returncode != 0:
        raise Error(core._first_line(p.stderr) or "flatpak failed (exit %d)" % p.returncode)
    return p.stdout


def installed():
    """Apps and runtimes of the user installation (`flatpak list` prints the ref without app/ or runtime/: two calls tell them apart)."""
    cols = "application,name,version,branch,origin,size,ref,options"
    out = []
    for kind in ("app", "runtime"):
        for line in _fp("list", "--user", "--" + kind, "--columns=" + cols).splitlines():
            f = line.split("\t")
            if len(f) < 7 or not f[0]:
                continue
            out.append({"id": f[0], "name": f[1] or f[0], "version": f[2], "branch": f[3], "remote": f[4],
                        "size": parse_size(f[5]) or 0, "ref": kind + "/" + f[6], "kind": kind,
                        "options": f[7] if len(f) > 7 else ""})
    return out


def exported_icon(app_id):
    """The icon file Flatpak exported for an installed app (exports/share/icons/hicolor/<size>/apps/<id>.png, the biggest up to 256 px,
    else the .svg), or "" when there is none. The Apps window shows this file itself and never asks the icon theme of the desktop for
    an app: the theme answers once and the shell remembers the answer until the next login, so a "no" given while the app was not
    finished yet would stay (measured: the launcher showed a missing-icon square for such an app)."""
    if not APP_ID_RE.match(app_id or ""):
        return ""
    base = os.path.join(core.installation_dir(), "exports", "share", "icons", "hicolor")
    try:
        names = os.listdir(base)
    except OSError:
        return ""
    best, best_size = "", 0
    for d in names:
        m = re.fullmatch(r"(\d+)x\1", d)
        path = os.path.join(base, d, "apps", app_id + ".png")
        if m and 16 <= int(m.group(1)) <= 256 and int(m.group(1)) > best_size and os.path.isfile(path):
            best, best_size = path, int(m.group(1))
    if best:
        return best
    svg = os.path.join(base, "scalable", "apps", app_id + ".svg")
    return svg if os.path.isfile(svg) else ""


def _keyvalues(text):
    d = {}
    for line in text.splitlines():
        k, sep, v = line.partition(":")
        if sep and k.strip() and not line.startswith("["):
            d[k.strip().lower()] = v.strip()
    return d


def info(ref):
    """`flatpak info`: what is installed (sizes, commit, runtime, remote)."""
    d = _keyvalues(_fp("info", "--user", check_ref(ref)))
    return {"id": d.get("id", ""), "ref": d.get("ref", ref), "origin": d.get("origin", ""), "branch": d.get("branch", ""),
            "version": d.get("version", ""), "license": d.get("license", ""),
            "installed_size": parse_size(d.get("installed") or d.get("installed size") or "") or 0,
            "runtime": d.get("runtime", ""), "commit": d.get("commit", ""), "date": d.get("date", "")}


def remote_info(remote, ref):
    """`flatpak remote-info` (asks the remote: needs the network; Tor makes it slow): sizes, runtime, commit."""
    if not REMOTE_RE.match(remote or ""):
        raise Error("%r is not a remote name" % remote)
    d = _keyvalues(_fp("remote-info", "--user", remote, check_ref(ref), timeout=300))
    return {"ref": d.get("ref", ref), "download_size": parse_size(d.get("download") or d.get("download size") or "") or 0,
            "installed_size": parse_size(d.get("installed") or d.get("installed size") or "") or 0, "runtime": d.get("runtime", ""),
            "commit": d.get("commit", ""), "date": d.get("date", "")}


def remote_metadata(remote, ref):
    if not REMOTE_RE.match(remote or ""):
        raise Error("%r is not a remote name" % remote)
    return _fp("remote-info", "--user", "--show-metadata", remote, check_ref(ref), timeout=300)


def permissions(app_id):
    """The permissions of an INSTALLED app: what it asks for, what it gets now (with the user's changes), and the changes."""
    check_id(app_id)
    own = perms.parse(_fp("info", "--user", "--show-metadata", app_id))
    eff = perms.parse(_fp("info", "--user", "--show-permissions", app_id))
    ovr = perms.load_override(app_id)
    return {"own": perms.describe(own), "effective": perms.describe(eff), "override": ovr["context"] | {
        "session": ovr["session"], "system": ovr["system"]}, "worst": perms.worst(perms.describe(eff))}


def permissions_of_metadata(text):
    """The permissions an app NOT yet installed asks for (from the remote's metadata)."""
    d = perms.describe(perms.parse(text))
    return {"own": d, "effective": d, "override": {}, "worst": perms.worst(d)}


def set_override(app_id, change):
    """Change what an app may do: change = {"share": {"network": False}, "filesystem": {"home": True}, ...}."""
    _fp("override", "--user", *perms.override_args(change), check_id(app_id))


def reset_override(app_id):
    _fp("override", "--user", "--reset", check_id(app_id))


def updates():
    """Refs with an update on their remotes (asks the remotes: needs the network). Every remote is asked on its own, so that one that
    cannot be reached does not hide what the others have: returns (updates, errors) with errors = [(remote, what flatpak said)].
    Raises Error when no remote could be asked at all."""
    out, errors = [], []
    names = [r["name"] for r in core.remotes()]
    for name in names:
        try:
            text = _fp("remote-ls", "--user", "--updates", "--columns=application,ref,origin,download-size,installed-size,name", name, timeout=600)
        except Error as e:
            errors.append((name, str(e).strip()))
            continue
        for line in text.splitlines():
            f = line.split("\t")
            if len(f) >= 5 and REF_RE.match(f[1]):
                out.append({"id": f[0], "ref": f[1], "remote": f[2], "download_size": parse_size(f[3]) or 0,
                            "installed_size": parse_size(f[4]) or 0, "name": f[5] if len(f) > 5 else f[0]})
    if errors and len(errors) == len(names):
        raise Error(errors[0][1] if len(errors) == 1 else "; ".join("%s: %s" % e for e in errors))
    return out, errors


# ---------------------------------------------------------------- jobs: flatpak on a terminal of its own

OSC = re.compile(rb"\x1b\]9;4;(\d);?(\d*)\x1b\\")
ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x1b]*\x1b\\|\x1b[()][A-Z0-9]")
SPEED = re.compile(r"(\d+(?:\.\d+)?)\s*(bytes|kB|MB|GB)/s")
ITEM = re.compile(r"(Installing|Updating|Uninstalling|Downloading)\W*\s*(\d+)/(\d+)")
# the table flatpak prints first: " 2.  io.mpv.Mpv   stable   i   flathub   < 65.1 MB" (or "... MB (partial)")
ROW = re.compile(r"^\s*(\d+)\.\s+(?:\[[^\]]*\]\s+)?([A-Za-z0-9_][A-Za-z0-9_.-]+)\s")
ROW_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(bytes|kB|MB|GB)(?:\s*\(partial\))?\s*$")
UNIT = {"bytes": 1, "kB": 1e3, "MB": 1e6, "GB": 1e9}


def make_argv(kind, remote=None, ref=None, refs=None, delete_data=False):
    """The flatpak command line for a job; everything is checked here, nothing from the window reaches a shell."""
    if kind == "install":
        if not REMOTE_RE.match(remote or ""):
            raise Error("%r is not a remote name" % remote)
        return [core.FLATPAK, "install", "--user", "-y", remote, check_ref(ref)]
    if kind == "update":
        return [core.FLATPAK, "update", "--user", "-y", *[check_ref(r) for r in (refs or [])]]
    if kind == "uninstall":
        return [core.FLATPAK, "uninstall", "--user", "-y", *(["--delete-data"] if delete_data else []), check_ref(ref)]
    if kind == "unused":
        return [core.FLATPAK, "uninstall", "--user", "--unused", "-y"]
    if kind == "catalog":
        if not REMOTE_RE.match(remote or ""):
            raise Error("%r is not a remote name" % remote)
        return [core.FLATPAK, "update", "--user", "--appstream", remote]
    raise Error("unknown job kind %r" % kind)


class Job:
    """One flatpak run. States: queued, running, paused, done, failed, cancelled.
    Pause stops the process (what was fetched stays in the repository's staging folder) and Resume starts it again: flatpak
    carries on with what it can reuse (docs/FLATPAK.md says how much that is)."""

    def __init__(self, jid, kind, title, argv, ref="", remote=""):
        self.id, self.kind, self.title, self.argv, self.ref, self.remote = jid, kind, title, argv, ref, remote
        self.state, self.percent, self.speed, self.line, self.error = "queued", 0, "", "", ""
        self.item = (0, 0)
        self._rows = {}             # number in flatpak's table -> (name, bytes to load)
        self.started = self.finished = 0.0
        self.attempts = 0
        self._proc = None
        self._stop = None           # None, "pause" or "cancel": what the user asked for
        self._lock = threading.Lock()

    def snapshot(self):
        return {"id": self.id, "kind": self.kind, "title": self.title, "ref": self.ref, "remote": self.remote, "state": self.state,
                "percent": self.percent, "speed": self.speed, "line": self.line, "error": self.error, "item": list(self.item),
                "attempts": self.attempts, "started": self.started, "finished": self.finished}

    def feed(self, raw, tail):
        """One piece of flatpak's output (between two line ends)."""
        text = ANSI.sub(b"", raw).decode("utf-8", "replace").strip()
        if text:
            row = ROW.match(text)
            if row:
                size = ROW_SIZE.search(text)
                self._rows[int(row.group(1))] = (row.group(2), float(size.group(1)) * UNIT[size.group(2)] if size else 0.0)
            elif not SPEED.search(text) and not ITEM.search(text):
                self.line = text[:160]
            tail.append(text)
            del tail[:-12]
        self.progress(raw)

    def progress(self, raw):
        """The numbers in a piece of output; the last piece of what was read may be unfinished, its numbers count already."""
        text = ANSI.sub(b"", raw).decode("utf-8", "replace")
        sp, it = SPEED.search(text), ITEM.search(text)
        if sp:
            self.speed = "%s %s/s" % sp.groups()
        if it:
            self.item = (int(it.group(2)), int(it.group(3)))
            self.line = self._rows.get(self.item[0], (text.strip()[:160],))[0]      # what is loaded right now, not the line of the table that came last
        for m in OSC.finditer(raw):
            if m.group(1) == b"1" and m.group(2):
                self.percent = self.overall(min(100, int(m.group(2))))

    def overall(self, percent):
        """flatpak counts every piece from 0 to 100: make one number of it, by what the pieces weigh"""
        i, n = self.item
        weights = [self._rows.get(k, ("", 0.0))[1] for k in range(1, n + 1)]
        if n < 2 or not 1 <= i <= n or not sum(weights):
            return percent
        mean = sum(weights) / len([w for w in weights if w])
        weights = [w or mean for w in weights]
        return int((sum(weights[:i - 1]) + weights[i - 1] * percent / 100.0) * 100 / sum(weights))

    def run(self, emit):
        """Runs flatpak to its end (call from a thread); emit(snapshot) is called when something changes."""
        master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        env = dict(os.environ, **ENV)
        env.pop("NO_COLOR", None)
        with self._lock:
            self._stop = None
            self.attempts += 1
            self.state, self.error, self.started = "running", "", time.time()
            try:
                self._proc = subprocess.Popen(self.argv, stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True,
                                              close_fds=True)
            except OSError as e:
                os.close(master)
                os.close(slave)
                self.state, self.error, self.finished = "failed", str(e), time.time()
                emit(self.snapshot())
                return
        os.close(slave)
        emit(self.snapshot())
        tail, last_emit, buf = [], 0.0, b""
        self._rows, self.item = {}, (0, 0)
        while True:
            try:
                data = os.read(master, 4096)
            except OSError:
                break
            if not data:
                break
            buf += data
            parts = re.split(rb"[\r\n]+", buf)
            buf = parts.pop()
            for raw in parts:
                self.feed(raw, tail)
            self.progress(buf)
            if time.time() - last_emit > 0.25:
                last_emit = time.time()
                emit(self.snapshot())
        os.close(master)
        rc = self._proc.wait()
        with self._lock:
            self.finished = time.time()
            if self._stop == "pause":
                self.state = "paused"
            elif self._stop == "cancel":
                self.state = "cancelled"
            elif rc == 0:
                self.state, self.percent, self.speed = "done", 100, ""
            else:
                self.state = "failed"
                errs = [t for t in tail if t.lower().startswith("error")]
                self.error = (errs[-1] if errs else (tail[-1] if tail else "flatpak failed (exit %d)" % rc))[:300]
        emit(self.snapshot())

    def stop(self, why):
        """Ask the running flatpak to end: why = 'pause' or 'cancel'."""
        with self._lock:
            self._stop = why
            p = self._proc
        if p is not None and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except OSError:
                pass
