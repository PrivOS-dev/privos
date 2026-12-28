"""The back end of the PrivOS Apps window: one process that speaks JSON lines on stdin/stdout.

    request   {"id": 7, "cmd": "search", "q": "calc", "lang": "de"}      ("id" is the number of the request; an application is "app")
    answer    {"id": 7, "ok": true, "data": [...]}   or   {"id": 7, "ok": false, "error": "text for the user"}
    event     {"event": "job", "job": {...}}          (a download or update changed)

Everything goes through privos_flatpak.core / catalog / ops, which only ever touch the user installation and check every name
before it reaches a command line. Another back end (privos-pkg) can answer the same commands later.
"""
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import catalog, core, ops, perms
from .core import Error

VERSION = 1


class Queue:
    """The download queue: jobs run one after the other (flatpak locks the installation anyway)."""

    def __init__(self, emit):
        self.emit = emit
        self.jobs = {}
        self.order = []
        self.next_id = 1
        self.cv = threading.Condition()
        threading.Thread(target=self._worker, daemon=True).start()

    def add(self, kind, title, **kw):
        argv = ops.make_argv(kind, **kw)
        with self.cv:
            jid = self.next_id
            self.next_id += 1
            refs = kw.get("refs") or []
            job = ops.Job(jid, kind, title or kind, argv, ref=kw.get("ref") or (refs[0] if len(refs) == 1 else ""), remote=kw.get("remote") or "")
            self.jobs[jid] = job
            self.order.append(jid)
            self.cv.notify()
        self.emit(job.snapshot())
        return job.snapshot()

    def _worker(self):
        while True:
            with self.cv:
                job = next((self.jobs[i] for i in self.order if self.jobs[i].state == "queued"), None)
                if job is None:
                    self.cv.wait()
                    continue
                job.state = "starting"
            job.run(self.emit)

    def control(self, jid, action):
        with self.cv:
            job = self.jobs.get(jid)
            if job is None:
                raise Error("there is no such download")
            st = job.state
            if action == "pause":
                if st == "queued":
                    job.state = "paused"
                elif st in ("running", "starting"):
                    job.stop("pause")
                    return job.snapshot()
            elif action == "resume" and st == "paused":
                job.state = "queued"
            elif action == "retry" and st in ("failed", "cancelled"):
                job.state, job.error, job.percent = "queued", "", 0
            elif action == "cancel":
                if st in ("queued", "paused", "failed"):
                    job.state = "cancelled"
                elif st in ("running", "starting"):
                    job.stop("cancel")
                    return job.snapshot()
            elif action == "remove" and st in ("done", "failed", "cancelled"):
                self.order.remove(jid)
                del self.jobs[jid]
                return {"id": jid, "removed": True}
            self.cv.notify()
            snap = job.snapshot()
        self.emit(snap)
        return snap

    def snapshot(self):
        with self.cv:
            return [self.jobs[i].snapshot() for i in self.order]

    def stop_all(self):
        with self.cv:
            for job in self.jobs.values():
                if job.state in ("running", "starting"):
                    job.stop("pause")


class Server:
    def __init__(self, out):
        self.out = out
        self.wlock = threading.Lock()
        self.queue = Queue(lambda snap: self.send({"event": "job", "job": snap}))
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.catalogs = {}

    def send(self, obj):
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        with self.wlock:
            self.out.write(line + "\n")
            self.out.flush()

    # ---------------------------------------------------------------- commands
    def _catalog(self, remote, lang):
        """The apps of one remote, kept in memory while the catalog file stays the same (a search per key press must not read a
        few megabytes of JSON each time; catalog.load keeps the parsed file on disk for the next start)."""
        path = os.path.join(catalog.catalog_dir(remote), "appstream.xml.gz")
        try:
            st = os.stat(path)
        except OSError:
            self.catalogs.pop((remote, lang), None)
            return []
        key = (st.st_mtime_ns, st.st_size, os.path.realpath(path))
        hit = self.catalogs.get((remote, lang))
        if hit is not None and hit[0] == key:
            return hit[1]
        apps = catalog.load(remote, lang)
        self.catalogs[(remote, lang)] = (key, apps)
        return apps

    def apps(self, req):
        lang = req.get("lang") or "en"
        out = []
        remotes = [r["name"] for r in core.remotes()]
        if req.get("remote"):
            remotes = [r for r in remotes if r == req["remote"]]
        for r in remotes:
            out.extend(self._catalog(r, lang))
        return out

    def c_hello(self, req):
        return {"version": VERSION, "pid": __import__("os").getpid()}

    def c_status(self, req):
        return core.status()

    def c_setup(self, req):
        return core.setup()

    def c_catalog(self, req):
        apps = self.apps(req)
        return {"count": len(apps), "categories": catalog.categories(apps), "have": bool(apps)}

    def c_search(self, req):
        return catalog.search(self.apps(req), req.get("q") or "", req.get("category") or None, min(int(req.get("limit") or 80), 300))

    def c_app(self, req):
        a = catalog.find(self.apps(req), req.get("app") or "")
        if a is None:
            raise Error("this app is not in the catalog")
        inst = {x["id"]: x for x in ops.installed()}.get(a["id"])
        d = dict(a)
        d["installed"] = bool(inst)
        d["installed_version"] = inst["version"] if inst else ""
        return d

    def c_app_remote(self, req):
        """Sizes and permissions of an app that is not installed (asks the remote: slow, goes through Tor)."""
        remote, ref = req.get("remote") or "", req.get("ref") or ""
        info = ops.remote_info(remote, ref)
        info["permissions"] = ops.permissions_of_metadata(ops.remote_metadata(remote, ref))
        rt = info["runtime"]
        info["runtime_installed"] = any(x["kind"] == "runtime" and "runtime/" + x["id"] + "/" in x["ref"] + "/" and x["ref"] == "runtime/" + rt
                                        for x in ops.installed()) if rt else True
        return info

    def c_installed(self, req):
        """The installed apps and runtimes. An app gets the icon its source's catalog has for it, else the icon file Flatpak exported for
        it (the window shows files and does not ask the icon theme of the desktop: see ops.exported_icon)."""
        out = ops.installed()
        lang = req.get("lang") or "en"
        icons = {}
        for remote in {e.get("remote") for e in out if e.get("kind") == "app" and e.get("remote")}:
            try:
                icons[remote] = {a["id"]: a.get("icon") for a in self._catalog(remote, lang) if a.get("icon")}
            except Exception:
                icons[remote] = {}
        for e in out:
            if e.get("kind") != "app":
                continue
            icon = icons.get(e.get("remote"), {}).get(e.get("id")) or ops.exported_icon(e.get("id"))
            if icon:
                e["icon"] = icon
        return out

    def c_info(self, req):
        return ops.info(req.get("ref") or "")

    def c_perms(self, req):
        return ops.permissions(req.get("app") or "")

    def c_override(self, req):
        ops.set_override(req.get("app") or "", req.get("change") or {})
        return ops.permissions(req.get("app") or "")

    def c_override_reset(self, req):
        ops.reset_override(req.get("app") or "")
        return ops.permissions(req.get("app") or "")

    def c_updates(self, req):
        """{"updates": [...], "errors": ["remote: what flatpak said", ...]}: a remote that cannot be asked is named, the others still answer."""
        ups, errors = ops.updates()
        return {"updates": ups, "errors": ["%s: %s" % e for e in errors]}

    def c_job_start(self, req):
        kind = req.get("kind") or ""
        kw = {k: req.get(k) for k in ("remote", "ref", "refs", "delete_data") if k in req}
        return self.queue.add(kind, req.get("title") or "", **kw)

    def c_job(self, req):
        return self.queue.control(int(req.get("job") or 0), req.get("action") or "")

    def c_jobs(self, req):
        return self.queue.snapshot()

    def c_remotes(self, req):
        out = []
        for r in core.remotes():
            r["keys"] = [{"fingerprint": k["fingerprint"], "uid": k["uid"], "valid_until": k["valid_until"]}
                         for k in core.remote_keys(r["name"])]
            out.append(r)
        return out

    def c_add_remote(self, req):
        repo, keys = core.add_remote(req.get("name") or "", req.get("file") or "", [f.replace(" ", "").upper() for f in req.get("fingerprints") or []],
                                     req.get("title") or None)
        return {"url": repo["url"], "keys": [k["fingerprint"] for k in keys]}

    def c_remove_remote(self, req):
        name = req.get("name") or ""
        if not core.NAME_RE.match(name):
            raise Error("%r is not a remote name" % name)
        core.flatpak("remote-delete", "--user", name)
        return True

    def c_key_info(self, req):
        repo = core.read_repo_file(req.get("file") or "")
        if repo["key"] is None:
            raise Error("the file carries no key")
        return {"title": repo["title"], "url": repo["url"], "keys": core.key_info(repo["key"]), "gpg_verify": repo["gpg_verify"]}

    def handle(self, line):
        try:
            req = json.loads(line)
            rid = req.get("id")
            fn = getattr(self, "c_" + str(req.get("cmd") or "").replace("-", "_"), None)
            if not callable(fn):
                raise Error("unknown command")
            self.send({"id": rid, "ok": True, "data": fn(req)})
        except Error as e:
            self.send({"id": locals().get("rid"), "ok": False, "error": str(e)})
        except Exception as e:      # a bug here must not stop the window's helper: it says so and goes on
            self.send({"id": locals().get("rid"), "ok": False, "error": "internal error: %s: %s" % (type(e).__name__, e)})

    def serve(self, inp):
        self.send({"event": "ready", "version": VERSION})
        for line in inp:
            line = line.strip()
            if line:
                self.pool.submit(self.handle, line)
        self.queue.stop_all()
        time.sleep(0.3)


def main():
    Server(sys.stdout).serve(sys.stdin)
    return 0
