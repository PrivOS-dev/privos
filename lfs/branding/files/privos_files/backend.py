"""The helper of the Files window. JSON lines on stdin and stdout, one object per line.

    request   {"id": 7, "cmd": "list", "area": "open", "path": "/home/user"}
    reply     {"id": 7, "ok": true, "data": {...}}      or      {"id": 7, "ok": false, "code": "notfound", "error": "No such file"}
    events    {"event": "ready", "protocol": 1}   {"event": "progress", "job": 7, ...}

area is "open" (ordinary folders, real paths) or "vault" (paths inside the vault, starting at "/"). Everything that needs the vault
answers code "locked" until `unlock` (or `create`) worked. The key lives only in this process; `lock` and EOF on stdin end it.
The helper never writes a log, never opens a network connection and never puts a password or a name into an error text.
"""
from __future__ import annotations

import concurrent.futures
import io
import json
import os
import pathlib
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading

from . import NAME, PROTOCOL, VERSION, config, transfer
from .areas import FilesError, OpenArea, VaultArea, check_name, explain, unique_name
from .keep import MAX_CSV, Keep, clean, make_password, one_code, read_codes
from .kinds import Wanted
from .qr import about, encode

MAX_LINE = 8 << 20
MAX_ENTRIES = 20000
MAX_TEXT = 64 << 10
MAX_IMAGE = 48 << 20
MAX_OPEN = 4 << 30
SEARCH_SCAN = 300000
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".svg"}
SAFE_EXT = set("abcdefghijklmnopqrstuvwxyz0123456789.")


def public(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if k != "mtime_ns"}


class Backend:
    def __init__(self, out):
        self.out = out
        self.wlock = threading.Lock()
        self.open_area = OpenArea()
        self.vault = None
        self.vault_area = None
        self.kept = None                              # the logins, codes and notes in the vault
        self.scanned: list = []                       # 2FA codes that were read from the screen and are not in the vault yet
        self.state_lock = threading.RLock()
        self.jobs: dict = {}
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix="files")
        self.writer = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="writer")
        self.clips: list = []
        self.tmp = None
        self.quit = False
        self.cleaned = False

    # ------------------------------------------------------------------------------------------------------------- plumbing
    def emit(self, obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=True, separators=(",", ":")) + "\n"
        with self.wlock:
            try:
                self.out.write(line)
                self.out.flush()
            except (OSError, ValueError):
                self.quit = True                      # the window is gone

    # what changes the lists and notes in the vault: one after the other, in the order it was asked for, and all of it before the vault closes
    IN_ORDER = {"login_save", "login_delete", "login_import", "code_add", "code_rename", "code_delete", "note_save", "note_new", "note_rename", "note_delete"}

    def handle(self, line: str) -> None:
        try:
            req = json.loads(line)
        except ValueError:
            self.emit({"event": "error", "error": "not JSON"})
            return
        if not isinstance(req, dict):
            self.emit({"event": "error", "error": "not an object"})
            return
        rid, cmd = req.get("id"), req.get("cmd")
        fn = getattr(self, "cmd_" + cmd, None) if isinstance(cmd, str) and cmd.isidentifier() else None
        if fn is None:
            self.emit({"id": rid, "ok": False, "code": "invalid", "error": "unknown command"})
            return
        if cmd in ("lock", "shutdown", "cancel", "hello"):
            self.run(rid, fn, req)
        else:
            (self.writer if cmd in self.IN_ORDER else self.pool).submit(self.run, rid, fn, req)

    def run(self, rid, fn, req) -> None:
        try:
            data = fn(req)
        except BaseException as e:                    # noqa: BLE001
            fe = explain(e)
            self.emit({"id": rid, "ok": False, "code": fe.code, "error": fe.message})
            return
        finally:
            for secret in ("password", "recovery_key", "login", "text"):
                req.pop(secret, None)
        self.emit({"id": rid, "ok": True, "data": data if data is not None else {}})

    def area(self, name):
        if name == "open":
            return self.open_area
        if name == "vault":
            a = self.vault_area
            if a is None:
                raise FilesError("locked", "the vault is locked")
            return a
        raise FilesError("invalid", "unknown area")

    def target(self, req, key="path"):
        a = self.area(req.get("area"))
        return a, a.norm(req.get(key))

    def protected(self, area, path: str, removing: bool = False) -> bool:
        """the folder of the vault (or, when something is removed or moved away, a folder that holds it): changing it from the open
        area would damage the vault"""
        if area is not self.open_area:
            return False
        vp = os.path.realpath(config.vault_path())
        rp = os.path.realpath(path)
        if rp == vp or rp.startswith(vp.rstrip("/") + "/"):
            return True
        return removing and vp.startswith(rp.rstrip("/") + "/")

    def vault_state(self) -> dict:
        p = config.vault_path()
        if self.vault is not None:
            state = "open"
        else:
            state = "locked" if os.path.exists(os.path.join(p, "pvault.hdr")) else "none"
        return {"state": state, "path": p}

    # ------------------------------------------------------------------------------------------------------------- state
    def cmd_hello(self, req):
        try:
            import pvault  # noqa: F401
            lib = True
        except ImportError:
            lib = False
        return {"protocol": PROTOCOL, "version": VERSION, "name": NAME, "home": config.home(), "library": lib, "vault": self.vault_state()}

    def cmd_places(self, req):
        h = config.home()
        folders = [{"id": i, "path": p} for i, p in config.standard_dirs()]
        return {"home": h, "folders": folders, "vault": self.vault_state()}

    def cmd_devices(self, req):
        exe = shutil.which("lsblk")
        if not exe:
            return {"devices": []}
        out = None
        for cols in ("NAME,LABEL,SIZE,RM,HOTPLUG,TYPE,FSTYPE,MOUNTPOINTS,MODEL", "NAME,LABEL,SIZE,RM,HOTPLUG,TYPE,FSTYPE,MOUNTPOINT,MODEL"):
            try:
                r = subprocess.run([exe, "-J", "-b", "-o", cols], capture_output=True, timeout=4, check=False)
            except (OSError, subprocess.SubprocessError):
                return {"devices": []}
            if r.returncode == 0:
                try:
                    out = json.loads(r.stdout.decode("utf-8", "replace"))
                    break
                except ValueError:
                    return {"devices": []}
        if out is None:
            return {"devices": []}
        devs = []

        def yes(v):
            return v is True or v in (1, "1", "true")

        def walk(nodes, parent_model=""):
            for n in nodes or []:
                kids = n.get("children")
                if n.get("type") in ("part", "disk") and (yes(n.get("rm")) or yes(n.get("hotplug"))) and n.get("fstype"):
                    mps = n.get("mountpoints") or ([n["mountpoint"]] if n.get("mountpoint") else [])
                    mps = [m for m in mps if m]
                    devs.append({"name": n.get("label") or n.get("model") or parent_model or n.get("name", ""), "device": n.get("name", ""),
                                 "size": int(n.get("size") or 0), "fstype": n.get("fstype", ""), "mounted": bool(mps),
                                 "path": mps[0] if mps else ""})
                walk(kids, (n.get("model") or parent_model or "").strip())

        walk(out.get("blockdevices"))
        return {"devices": devs}

    # ------------------------------------------------------------------------------------------------------------- the vault
    def cmd_unlock(self, req):
        pw, rk = req.get("password"), req.get("recovery_key")
        if not (isinstance(pw, str) and pw) and not (isinstance(rk, str) and rk):
            raise FilesError("invalid", "a password is needed")
        with self.state_lock:
            if self.vault is not None:
                return {"warnings": []}
            path = config.vault_path()
            if not os.path.exists(os.path.join(path, "pvault.hdr")):
                raise FilesError("novault", "there is no vault yet")
            import pvault
            v = pvault.Vault.open(path, password=pw if isinstance(pw, str) and pw else None,
                                  recovery_key=rk if isinstance(rk, str) and rk else None)
            self.vault, self.vault_area, self.kept = v, VaultArea(v), Keep(v)
            return {"warnings": [str(w) for w in v.warnings]}

    def cmd_create(self, req):
        pw = req.get("password")
        if not isinstance(pw, str) or len(pw) < config.MIN_PASSWORD:
            raise FilesError("short", "the password needs at least %d characters" % config.MIN_PASSWORD)
        with self.state_lock:
            if self.vault is not None:
                raise FilesError("exists", "the vault is open already")
            path = config.vault_path()
            if os.path.lexists(path) and (not os.path.isdir(path) or os.listdir(path)):
                raise FilesError("exists", "there is something at the place of the vault already")
            os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
            import pvault
            v = pvault.Vault.create(path, pw, recovery=bool(req.get("recovery", True)))
            self.vault, self.vault_area, self.kept = v, VaultArea(v), Keep(v)
            key, v.new_recovery_key = v.new_recovery_key, None
            return {"recovery_key": key}

    def cmd_lock(self, req):
        self.close_all()
        self.quit = True
        return {}

    cmd_shutdown = cmd_lock

    def cmd_cancel(self, req):
        job = self.jobs.get(req.get("target"))
        if job is not None:
            job.cancel.set()
        return {"found": job is not None}

    def close_all(self) -> None:
        """cancel what runs, close the vault (the key leaves this process), wipe the plain copies in memory"""
        for job in list(self.jobs.values()):
            job.cancel.set()
        self.writer.shutdown(wait=True)               # (a note that was typed a moment ago is still saved)
        self.pool.shutdown(wait=True, cancel_futures=True)
        with self.state_lock:
            v, self.vault, self.vault_area, self.kept, self.scanned = self.vault, None, None, None, []
            if v is not None:
                try:
                    v.close()
                except Exception:                     # noqa: BLE001
                    pass
        self.wipe_tmp()
        self.cleaned = True

    # ------------------------------------------------------------------------------------------------------------- passwords, 2FA codes, notes
    def keep(self) -> Keep:
        k = self.kept
        if k is None:
            raise FilesError("locked", "the vault is locked")
        return k

    def cmd_logins(self, req):
        return {"logins": self.keep().logins()}

    def cmd_login(self, req):
        """one login. Its password (and the ones before) only when it is asked for: to be shown, or to be changed"""
        d = self.keep().login(req.get("login"))
        d["has"] = d["password"] != ""
        if req.get("plain") is not True:
            del d["password"]
            d["old"] = [{"until": o["until"]} for o in d["old"]]
        return d

    def cmd_login_save(self, req):
        return self.keep().save_login(req.get("login"))

    def cmd_login_delete(self, req):
        self.keep().delete("logins", req.get("login"))

    def cmd_login_import(self, req):
        k, p = self.keep(), self.open_area.norm(req.get("path"))
        with self.open_area.open_read(p, follow=True) as f:
            raw = f.read(MAX_CSV + 1)
        if len(raw) > MAX_CSV:
            raise FilesError("toolarge", "the file is too large")
        return k.import_logins(raw)

    def cmd_password(self, req):
        n = req.get("length")
        return {"password": make_password(min(128, max(8, n if isinstance(n, int) else 20)), req.get("symbols") is not False, req.get("similar") is True)}

    def cmd_codes(self, req):
        return {"codes": self.keep().codes()}

    def cmd_code_add(self, req):
        """a code that was read from the screen (`scan`, a number), a link otpauth://, or the key as a website shows it"""
        k, n, text = self.keep(), req.get("scan"), req.get("text")
        if isinstance(n, int):
            if not 0 <= n < len(self.scanned):
                raise FilesError("notfound", "it is not there any more")
            return k.add_codes(self.scanned[n])
        if isinstance(text, str) and "://" in text:
            return k.add_codes(read_codes(text))
        if not clean(req.get("issuer"), 200).strip() and not clean(req.get("name"), 300).strip():
            raise FilesError("notitle", "it needs a name")
        return k.add_codes([one_code(req.get("issuer"), req.get("name"), text)])

    def cmd_code_rename(self, req):
        self.keep().rename_code(req.get("code"), req.get("issuer"), req.get("name"))

    def cmd_code_delete(self, req):
        self.keep().delete("codes", req.get("code"))

    def cmd_code_qr(self, req):
        return {"rows": encode(self.keep().code_uri(req.get("code")))}

    def cmd_scan(self, req):
        """the QR codes that the screens show now. The key of a 2FA code stays here: the window gets only its name and a number for it"""
        names = req.get("screens")
        names = [s for s in names if isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,60}", s)][:16] if isinstance(names, list) else []
        seen, found, scanned = set(), [], []
        for name in names or [None]:
            try:
                shot = subprocess.run(["grim", "-t", "ppm"] + (["-o", name] if name else []) + ["-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=20)
                read = subprocess.run(["privos-qr"], input=shot.stdout, stdout=subprocess.PIPE, timeout=30)
            except (OSError, subprocess.TimeoutExpired):
                raise FilesError("noscreen", "the screen cannot be read") from None
            if shot.returncode or read.returncode:
                raise FilesError("noscreen", "the screen cannot be read")
            for line in read.stdout.decode("utf-8", "replace").splitlines():
                text = json.loads(line)["text"]
                if text not in seen:
                    seen.add(text)
                    what, codes = about(text)
                    if codes:
                        what["scan"] = len(scanned)
                        scanned.append(codes)
                    found.append(what)
        self.scanned = scanned
        return {"found": found}

    def cmd_copy(self, req):
        """into the clipboard, without a detour through the window. What is secret is gone from there after half a minute, if nothing else took its place"""
        what, secret = req.get("what"), True
        if "login" in req:
            text, secret = self.keep().keys_for(req["login"], what if what in ("user", "password", "code") else "", False), what != "user"
        elif "code" in req:
            text = self.keep().code_now(req["code"])
        else:
            text, secret = clean(req.get("text"), 100000, lines=True), req.get("secret") is True
        cmd = ["wl-copy", "--type", "text/plain"]
        env = dict(os.environ, TMPDIR=os.environ.get("XDG_RUNTIME_DIR") or "/tmp")
        self.clips = [p for p in self.clips if p.poll() is None]
        try:
            if not secret:
                code = subprocess.run(cmd, input=text.encode("utf-8"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, timeout=10).returncode
            else:
                # (a session of its own: it also goes away in time when the vault is locked before that)
                p = subprocess.Popen(["timeout", "30", *cmd, "--foreground", "--sensitive"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     env=env, start_new_session=True)
                self.clips.append(p)
                p.stdin.write(text.encode("utf-8"))
                p.stdin.close()
                try:
                    code = p.wait(timeout=0.3)
                except subprocess.TimeoutExpired:
                    code = 0
        except (OSError, subprocess.TimeoutExpired):
            code = 1
        if code:
            raise FilesError("nocopy", "it could not be copied")
        return {"secret": secret}

    def cmd_type(self, req):
        """types a login into the window in front: a small program does it, and gets the text through a pipe. The shell has seen to it that the
        right window is in front"""
        text = self.keep().keys_for(req.get("login"), req.get("what"), req.get("enter") is True)
        try:
            r = subprocess.run(["privos-type"], input=text.encode("utf-8"), stdout=subprocess.DEVNULL, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            raise FilesError("notype", "it could not be typed") from None
        if r.returncode:
            raise FilesError("notype", "it could not be typed")

    def cmd_notes(self, req):
        q = req.get("query")
        return {"notes": self.keep().notes(q if isinstance(q, str) else "")}

    def cmd_note(self, req):
        return self.keep().note(req.get("path"))

    def cmd_note_save(self, req):
        self.keep().save_note(req.get("path"), req.get("text"))

    def cmd_note_new(self, req):
        return self.keep().new_note(req.get("name"))

    def cmd_note_rename(self, req):
        return self.keep().rename_note(req.get("path"), req.get("name"))

    def cmd_note_delete(self, req):
        self.keep().delete_note(req.get("path"))

    # ------------------------------------------------------------------------------------------------------------- browsing
    def wanted(self, req):
        """rules: when an app asks for a file, only the kinds it wants (no rules at all: everything; an empty list: folders only)"""
        rules = req.get("rules")
        if not isinstance(rules, list):
            return lambda e: True
        w = Wanted(rules)
        return lambda e: e["kind"] == "dir" or w.fits(e["name"])

    def cmd_list(self, req):
        a, p = self.target(req)
        if a.stat(p)["kind"] != "dir":
            raise FilesError("notdir", "not a folder")
        entries = list(filter(self.wanted(req), a.scan(p)))
        return {"path": p, "entries": [public(e) for e in entries[:MAX_ENTRIES]], "truncated": len(entries) > MAX_ENTRIES}

    def cmd_stat(self, req):
        a, p = self.target(req)
        return {"path": p, "entry": public(a.stat(p))}

    def cmd_fresh(self, req):
        """names for new files -> their paths in this folder; a name that is taken gets a number"""
        a, p = self.target(req)
        if a.stat(p)["kind"] != "dir":
            raise FilesError("notdir", "not a folder")
        names = []
        for name in req.get("names") or []:
            names.append(unique_name(a, p, check_name(name), False, names))
        return {"paths": [a.join(p, n) for n in names]}

    def cmd_mkdir(self, req):
        a, parent = self.target(req)
        name = check_name(req.get("name"))
        if self.protected(a, parent):
            raise FilesError("protected", "this is the folder of the vault")
        a.mkdir(a.join(parent, name))
        return {"name": name}

    def cmd_rename(self, req):
        a, p = self.target(req)
        name = check_name(req.get("name"))
        if p == "/":
            raise FilesError("invalid", "that cannot be renamed")
        if self.protected(a, p, removing=True):
            raise FilesError("protected", "this is the folder of the vault")
        if name != a.basename(p):
            a.rename(p, a.join(a.parent(p), name))
        return {"name": name}

    def cmd_delete(self, req):
        a = self.area(req.get("area"))
        paths = [a.norm(p) for p in req.get("paths") or []]
        removed, errors = 0, []
        home = os.path.realpath(config.home())
        with a.batch():
            for p in paths:
                try:
                    if p == "/" or (a is self.open_area and os.path.realpath(p) == home):
                        raise FilesError("invalid", "that cannot be removed")
                    if self.protected(a, p, removing=True):
                        raise FilesError("protected", "this is the folder of the vault")
                    a.remove(p)
                    removed += 1
                except Exception as e:                # noqa: BLE001
                    fe = explain(e)
                    errors.append({"path": p, "code": fe.code, "message": fe.message})
        return {"removed": removed, "errors": errors}

    def cmd_transfer(self, req):
        rid = req.get("id")
        src_items = req.get("items")
        if not isinstance(src_items, list) or not src_items:
            raise FilesError("invalid", "nothing to copy")
        items = []
        for it in src_items:
            a = self.area(it.get("area"))
            items.append((a, a.norm(it.get("path"))))
        d = req.get("dest") or {}
        dst = self.area(d.get("area"))
        dst_dir = dst.norm(d.get("path"))
        move = bool(req.get("move"))
        if self.protected(dst, dst_dir):
            raise FilesError("protected", "this is the folder of the vault")
        if move:
            for a, p in items:
                if self.protected(a, p, removing=True):
                    raise FilesError("protected", "this is the folder of the vault")
        job = transfer.Job(rid, self.emit)
        self.jobs[rid] = job
        try:
            return transfer.run(job, items, dst, dst_dir, move)
        finally:
            self.jobs.pop(rid, None)

    def cmd_search(self, req):
        a, p = self.target(req)
        q = str(req.get("query") or "").casefold()
        if not q:
            return {"results": [], "truncated": False, "scanned": 0}
        limit = max(1, min(int(req.get("limit") or 300), 2000))
        fits = self.wanted(req)
        job = transfer.Job(req.get("id"), self.emit)
        self.jobs[req.get("id")] = job
        results, scanned, stack = [], 0, [p]
        try:
            while stack and len(results) < limit and scanned < SEARCH_SCAN:
                job.check()
                d = stack.pop()
                try:
                    entries = a.scan(d)
                except Exception:                     # noqa: BLE001
                    continue
                for e in sorted(entries, key=lambda e: e["name"], reverse=True):
                    scanned += 1
                    full = a.join(d, e["name"])
                    if q in e["name"].casefold() and fits(e):
                        results.append(dict(public(e), path=full, dir=d))
                        if len(results) >= limit:
                            break
                    if e["kind"] == "dir" and not e["link"]:
                        stack.append(full)
            return {"results": results, "truncated": bool(stack) or scanned >= SEARCH_SCAN, "scanned": scanned}
        except Exception as e:                        # noqa: BLE001
            if explain(e).code == "cancelled":
                return {"results": results, "truncated": True, "scanned": scanned, "cancelled": True}
            raise
        finally:
            self.jobs.pop(req.get("id"), None)

    # ------------------------------------------------------------------------------------------------------------- viewing
    def tmpdir(self) -> str:
        if self.tmp is None:
            base = config.runtime_dir()
            if base is None:
                raise FilesError("notmp", "there is no private place in memory for a plain copy")
            self.clean_stale(base)
            self.tmp = os.path.join(base, str(os.getpid()))
            os.makedirs(self.tmp, mode=0o700, exist_ok=True)
        return self.tmp

    @staticmethod
    def clean_stale(base: str) -> None:
        """plain copies left by a helper that was killed (not asked to end)"""
        try:
            names = os.listdir(base)
        except OSError:
            return
        for n in names:
            if n.isdigit() and int(n) != os.getpid():
                try:
                    os.kill(int(n), 0)
                except ProcessLookupError:
                    shutil.rmtree(os.path.join(base, n), ignore_errors=True)
                except OSError:
                    pass

    def wipe_tmp(self) -> None:
        t, self.tmp = self.tmp, None
        if t:
            shutil.rmtree(t, ignore_errors=True)

    def export_temp(self, a, p: str, name: str, limit: int) -> str:
        """a plain copy of a vault file in the private folder in memory; returns its path"""
        ent = a.stat(p)
        if ent["size"] > limit:
            raise FilesError("toolarge", "the file is too large")
        d = os.path.join(self.tmpdir(), secrets.token_hex(6))
        os.mkdir(d, 0o700)
        dest = os.path.join(d, name)
        with a.open_read(p) as r, open(dest, "xb") as out:
            os.fchmod(out.fileno(), 0o600)
            shutil.copyfileobj(r, out, 1 << 20)
        return dest

    def cmd_preview(self, req):
        a, p = self.target(req)
        ent = a.stat(p)
        if ent["kind"] != "file":
            return {"kind": "none", "size": 0}
        size = ent["size"]
        ext = os.path.splitext(p)[1].lower()
        if ext in IMAGE_EXT:
            if size > MAX_IMAGE:
                return {"kind": "toolarge", "size": size}
            if not a.is_vault:
                return {"kind": "image", "path": p, "size": size}
            safe = "".join(c for c in ext if c in SAFE_EXT)
            return {"kind": "image", "path": self.export_temp(a, p, "picture" + safe, MAX_IMAGE), "size": size}
        with a.open_read(p, follow=True) as f:
            head = f.read(MAX_TEXT)
        if b"\0" in head[:8192]:
            return {"kind": "binary", "size": size}
        text = head.decode("utf-8", "replace")
        if text.count("�") > max(8, len(text) // 10):
            return {"kind": "binary", "size": size}
        return {"kind": "text", "text": text, "truncated": size > len(head), "size": size}

    # How the system's own programs open a file of the VAULT, so that they leave nothing about it on the disk: Zen in a private window (no
    # history, no session, no thumbnail), vim without its swap file, its history (~/.viminfo) and its undo file. And read-only: the program
    # has a copy, and what it writes there would be gone when the vault is locked.
    QUIET = {
        "zen-open.desktop": lambda p: ["zen", "--private-window", pathlib.Path(p).as_uri()],
        "zen.desktop": lambda p: ["zen", "--private-window", pathlib.Path(p).as_uri()],
        "vim.desktop": lambda p: ["xdg-terminal-exec", "vim", "-R", "-n", "-i", "NONE", "--cmd", "set noundofile nobackup", "--", p],
    }

    def default_app(self, gio, path):
        """the desktop entry `gio open` would start for this file, "" if there is none (asked from gio itself, so that both always agree)"""
        def ask(*args):
            try:
                r = subprocess.run([gio, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=6,
                                   env=dict(os.environ, LC_ALL="C"))
            except (OSError, subprocess.TimeoutExpired):
                return ""
            return r.stdout.decode("utf-8", "replace")
        kind = re.findall(r"^\s*standard::content-type: ([\w!#$&^.+-]+/[\w!#$&^.+-]+)$", ask("info", "-a", "standard::content-type", path), re.M)
        app = re.findall(r"^Default application for .*: (\S+\.desktop)$", ask("mime", kind[-1]), re.M) if kind else []
        return app[-1] if app else ""

    def cmd_open(self, req):
        """open a file with the program the system has for it (a vault file is copied in plain form into memory first)"""
        a, p = self.target(req)
        ent = a.stat(p)
        if ent["kind"] != "file":
            raise FilesError("invalid", "only files can be opened")
        gio = shutil.which("gio")
        if not gio:
            raise FilesError("noopener", "this computer has no program to open files with")
        path = p if not a.is_vault else self.export_temp(a, p, check_name(a.basename(p)), MAX_OPEN)
        if a.is_vault:
            os.chmod(path, 0o400)                          # a program that wants to save there says so: what it wrote would be gone with the copy
        env = {k: v for k, v in os.environ.items() if k not in ("PRIVOS_FILES_VAULT",)}
        app = self.default_app(gio, path)
        quiet = self.QUIET.get(app) if a.is_vault else None
        # (gio starts an app from Flathub through Flatpak, and that hands it this one file, by way of the place for chosen files: stage2/97-portal.sh)
        cmd = quiet(path) if quiet else [gio, "open", path]
        answer = {"started": True, "plain_copy": a.is_vault, "traces": a.is_vault and not quiet}
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True, env=env)
        except OSError:
            raise FilesError("noopener", "the program for this kind of file does not start")
        try:
            code = proc.wait(timeout=0.5 if quiet else 6)      # gio ends when the program has started; the others are the program
        except subprocess.TimeoutExpired:
            threading.Thread(target=proc.wait, daemon=True).start()
            return answer
        if code != 0:
            raise FilesError("noopener", "no program is set up for this kind of file")
        return answer


def serve(stdin=None, stdout=None) -> int:
    """the main loop of `privos-files backend`"""
    inp = stdin or io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace", newline="\n")
    if stdout is None:
        out = os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n")
        os.dup2(2, 1)                                  # a stray print() goes to stderr and can never break the protocol
    else:
        out = stdout
    be = Backend(out)

    def stop(*_):
        t = threading.Timer(10.0, lambda: os._exit(0))       # never hang on the way out
        t.daemon = True
        t.start()
        try:
            be.close_all()
        finally:
            os._exit(0)

    if stdout is None:
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, stop)
    be.emit({"event": "ready", "protocol": PROTOCOL})
    try:
        while not be.quit:
            line = inp.readline(MAX_LINE + 1)
            if not line:
                break
            if len(line) > MAX_LINE:
                be.emit({"event": "error", "error": "line too long"})
                while line and not line.endswith("\n"):
                    line = inp.readline(MAX_LINE)
                continue
            if line.strip():
                be.handle(line)
    finally:
        if not be.cleaned:
            be.close_all()
    return 0
