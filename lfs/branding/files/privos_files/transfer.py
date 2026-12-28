"""Copy and move between (and inside) the two areas.

What matters:
  * nothing is ever replaced: a name that is taken gets " (2)", " (3)", ... like in any file manager
  * anything that goes INTO the vault is read back out of it and compared (SHA-256) before the copy counts
  * a move removes an original only after the copy of it is complete, checked, and (for the vault) committed to disk
  * the vault is written in small batches (one commit for up to 48 files or 48 MiB), so many small files are not slow, and the
    vault is not locked for other requests for long
  * a job can be cancelled between two blocks; what was finished stays, nothing half-written is left
"""
from __future__ import annotations

import errno
import hashlib
import threading
import time

from .areas import Cancelled, FilesError, HashingReader, explain, unique_name

BATCH_FILES = 48
BATCH_BYTES = 48 << 20
RESERVE = 16 << 20


class Job:
    def __init__(self, job_id, emit):
        self.id = job_id
        self.emit = emit
        self.cancel = threading.Event()
        self.files = self.dirs = self.bytes = 0
        self.total_files = self.total_bytes = 0
        self.errors: list[dict] = []
        self.skipped: list[dict] = []
        self.names: list[str] = []
        self.removed = 0
        self._last = 0.0
        self._lock = threading.Lock()

    def check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled()

    def tick(self, n: int) -> None:
        self.bytes += n
        self.progress()

    def progress(self, name: str = "", force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last < 0.12:
            return
        self._last = now
        self.emit({"event": "progress", "job": self.id, "files": self.files, "bytes": self.bytes,
                   "total_files": self.total_files, "total_bytes": self.total_bytes, "name": name})

    def fail(self, path: str, e: BaseException) -> None:
        if isinstance(e, Cancelled):
            raise e
        fe = explain(e)
        self.errors.append({"path": path, "code": fe.code, "message": fe.message})

    def skip(self, path: str, reason: str) -> None:
        self.skipped.append({"path": path, "reason": reason})

    def report(self, cancelled: bool) -> dict:
        return {"files": self.files, "dirs": self.dirs, "bytes": self.bytes, "removed": self.removed, "names": self.names,
                "errors": self.errors, "skipped": self.skipped, "cancelled": cancelled}


class Batcher:
    """groups the changes of the destination into commits, and runs the removals of moved originals only after a commit"""

    def __init__(self, dst, job):
        self.dst, self.job = dst, job
        self.cm = None
        self.count = self.size = 0
        self.after: list = []

    def enter(self) -> None:
        if self.cm is None:
            self.cm = self.dst.batch()
            self.cm.__enter__()

    def note(self, nbytes: int) -> None:
        self.count += 1
        self.size += nbytes
        if self.count >= BATCH_FILES or self.size >= BATCH_BYTES:
            self.flush()

    def defer(self, fn, path: str) -> None:
        self.after.append((fn, path))

    def flush(self) -> None:
        cm, self.cm = self.cm, None
        todo, self.after = self.after, []
        self.count = self.size = 0
        if cm is not None:
            cm.__exit__(None, None, None)             # the commit; if it fails the originals stay where they are
        for fn, path in todo:
            try:
                fn()
                self.job.removed += 1
            except Exception as e:                    # noqa: BLE001
                fe = explain(e)
                self.job.errors.append({"path": path, "code": fe.code, "message": "copied, but the original could not be removed: " + fe.message})


def _sha(f, block=1 << 20):
    h, n = hashlib.sha256(), 0
    while True:
        b = f.read(block)
        if not b:
            return h.digest(), n
        h.update(b)
        n += len(b)


def _count(job, area, path, ent) -> None:
    job.check()
    if ent["link"] or ent["kind"] == "special":
        return
    if ent["kind"] == "dir":
        try:
            for c in area.scan(path):
                _count(job, area, area.join(path, c["name"]), c)
        except OSError:
            pass
        return
    job.total_files += 1
    job.total_bytes += ent["size"]


def _into_itself(area, spath: str, dst_dir: str) -> bool:
    return dst_dir == spath or dst_dir.startswith(spath.rstrip("/") + "/")


def run(job: Job, items, dst, dst_dir: str, move: bool) -> dict:
    """items: [(area, path)]; copies (or moves) every one into the folder dst_dir of the area dst"""
    if not dst.isdir(dst_dir):
        raise FilesError("notdir", "the destination is not a folder")
    plan = []
    for area, path in items:
        plan.append((area, path, area.stat(path)))
    batch = Batcher(dst, job)
    cancelled = False
    try:
        for area, path, ent in plan:
            _count(job, area, path, ent)
        copying = [p for p in plan if not (move and p[0] is dst)]
        if copying and job.total_bytes and dst.free(dst_dir if not dst.is_vault else "/") < job.total_bytes + RESERVE:
            raise FilesError("nospace", "not enough free space")
        job.progress(force=True)
        for src, spath, ent in plan:
            job.check()
            try:
                _one(job, batch, src, spath, ent, dst, dst_dir, move)
            except Cancelled:
                raise
            except Exception as e:                    # noqa: BLE001
                job.fail(spath, e)
    except Cancelled:
        cancelled = True
    finally:
        try:
            batch.flush()
        except Exception as e:                        # noqa: BLE001
            fe = explain(e)
            job.errors.append({"path": dst_dir, "code": fe.code, "message": "the last changes could not be saved: " + fe.message})
    job.progress(force=True)
    return job.report(cancelled)


def _one(job, batch, src, spath, ent, dst, dst_dir, move) -> None:
    is_dir = ent["kind"] == "dir" and not ent["link"]
    if is_dir and src is dst and _into_itself(src, spath, dst_dir):
        raise FilesError("invalid", "a folder cannot be copied into itself")
    if move and src is dst:
        if src.parent(spath) == dst_dir:
            return                                       # already there
        name = unique_name(dst, dst_dir, ent["name"], is_dir)
        try:
            dst.rename(spath, dst.join(dst_dir, name))
            job.names.append(name)
            job.files += 1
            return
        except OSError as e:
            if e.errno != errno.EXDEV:                   # another file system: copy, then remove
                raise
    name = unique_name(dst, dst_dir, ent["name"], is_dir)
    job.names.append(name)
    _copy(job, batch, src, spath, ent, dst, dst.join(dst_dir, name), move)


def _copy(job, batch, src, spath, ent, dst, dpath, move) -> bool:
    """returns True when this item and everything below it was copied completely"""
    job.check()
    if ent["link"]:
        if dst.is_vault or src.is_vault:
            job.skip(spath, "a symbolic link (the vault cannot hold one)")
            return False
        dst.make_symlink(src.symlink_target(spath), dpath)
        if move:
            batch.defer(lambda: src.remove(spath), spath)
        job.files += 1
        return True
    if ent["kind"] == "special":
        job.skip(spath, "not a regular file (a device, pipe or socket)")
        return False
    if ent["kind"] == "dir":
        batch.enter()
        dst.mkdir(dpath)
        job.dirs += 1
        complete = True
        for c in sorted(src.scan(spath), key=lambda e: e["name"]):
            job.check()
            try:
                complete &= _copy(job, batch, src, src.join(spath, c["name"]), c, dst, dst.join(dpath, c["name"]), move)
            except Cancelled:
                raise
            except Exception as e:                    # noqa: BLE001
                job.fail(src.join(spath, c["name"]), e)
                complete = False
        if move and complete:
            batch.defer(lambda: src.rmdir(spath), spath)
        return complete
    big = ent["size"] >= BATCH_BYTES                      # a big file is written outside a batch: the vault stays usable meanwhile
    if big:
        batch.flush()
    else:
        batch.enter()
    job.progress(ent["name"])
    with src.open_read(spath) as f:
        hr = HashingReader(f, hashlib.sha256(), job.cancel, job.tick)
        dst.write_stream(dpath, hr, mode=ent["mode"] & 0o777, mtime_ns=ent["mtime_ns"])
    try:
        now = src.stat(spath)
        if hr.n != ent["size"] or now["size"] != ent["size"] or now["mtime_ns"] != ent["mtime_ns"]:
            raise FilesError("changed", "the file changed while it was being copied")
        if dst.is_vault:                                  # read it back out of the vault and compare
            with dst.open_read(dpath) as r:
                digest, n = _sha(r)
            if digest != hr.h.digest() or n != hr.n:
                raise FilesError("verify", "what is in the vault differs from the original")
    except BaseException:
        try:
            dst.remove(dpath)
        except Exception:                                 # noqa: BLE001
            pass
        raise
    job.files += 1
    job.progress(ent["name"])
    if move:
        batch.defer(lambda: src.remove(spath), spath)
    if big:
        batch.flush()
    else:
        batch.note(ent["size"])
    return True
