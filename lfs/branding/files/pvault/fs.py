"""Everything pvault does to the folder it lives in goes through HostFS: the durability rules are in one place, and tests can
watch (or interrupt) every single step through the `observer` hook.

The rules: a file is written under tmp/, flushed to disk, and only then renamed into its place; a rename is made durable by
flushing the directory that holds it (sync_dirs) before anything that depends on it is done. Nothing is ever modified in place.
"""
import errno
import os
import stat
import threading

from . import crypto
from .errors import FormatError


def _rel_parts(rel):
    return [p for p in rel.split("/") if p]


class TmpFile:
    """A new file under tmp/. Written, flushed (fsync), closed, and then published (renamed) by HostFS.publish()."""

    def __init__(self, fs, rel, fd):
        self.fs, self.rel, self.fd, self.pos, self.synced = fs, rel, fd, 0, False

    def write(self, data):
        data = bytes(data)
        self.fs._ev("write", rel=self.rel, offset=self.pos, data=data)
        mv, off = memoryview(data), 0
        while off < len(data):
            off += os.write(self.fd, mv[off:])
        self.pos += len(data)
        self.synced = False

    def fsync(self):
        if not self.synced:
            self.fs._ev("fsync", rel=self.rel)
            os.fsync(self.fd)
            self.synced = True

    def read_at(self, offset, n):
        return os.pread(self.fd, n, offset)

    def write_at(self, offset, data):
        self.fs._ev("write", rel=self.rel, offset=offset, data=bytes(data))
        os.pwrite(self.fd, data, offset)
        self.synced = False

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def abort(self):
        self.close()
        try:
            os.unlink(self.fs.abspath(self.rel))
        except OSError:
            pass


class HostFS:
    def __init__(self, root, observer=None):
        self.root = os.path.abspath(root)
        self.observer = observer
        self._dirty = set()
        self._checked = set()
        self._lock = threading.RLock()

    # ---- helpers ----
    def _ev(self, kind, **kw):
        if self.observer is not None:
            self.observer(kind, **kw)

    def abspath(self, rel):
        return os.path.join(self.root, *_rel_parts(rel))

    def _ensure_dir(self, rel):
        """The directory exists, is a real directory and not a symlink (a vault folder may come from an untrusted place)."""
        with self._lock:
            self._ensure_dir_locked(rel)

    def _ensure_dir_locked(self, rel):
        if rel in self._checked:
            return
        p = self.abspath(rel)
        try:
            st = os.lstat(p)
        except FileNotFoundError:
            self._ev("mkdir", rel=rel)
            os.mkdir(p, 0o700)
            parent = "/".join(_rel_parts(rel)[:-1])
            self._dirty.add(parent)
            self._checked.add(rel)
            return
        if not stat.S_ISDIR(st.st_mode):
            raise FormatError("%s inside the vault is not a plain directory" % (rel or "."))
        self._checked.add(rel)

    # ---- reading ----
    def exists(self, rel):
        return os.path.lexists(self.abspath(rel))

    def read(self, rel, limit=1 << 20):
        fd = self.open_fd(rel)
        try:
            data = os.read(fd, limit + 1)
        finally:
            os.close(fd)
        if len(data) > limit:
            raise FormatError("%s is unexpectedly large" % rel)
        return data

    def open_fd(self, rel):
        """A read-only descriptor for a regular file (symlinks and special files are refused)."""
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(self.abspath(rel), flags)
        except OSError as e:
            if e.errno == errno.ELOOP:
                raise FormatError("%s is a symbolic link" % rel) from None
            raise
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise FormatError("%s is not a regular file" % rel)
        except BaseException:
            os.close(fd)
            raise
        return fd

    def size(self, rel):
        st = os.lstat(self.abspath(rel))
        if not stat.S_ISREG(st.st_mode):
            raise FormatError("%s is not a regular file" % rel)
        return st.st_size

    def listdir(self, rel):
        try:
            with os.scandir(self.abspath(rel)) as it:
                return sorted(e.name for e in it)
        except (FileNotFoundError, NotADirectoryError):
            return []

    # ---- writing ----
    def mkdir(self, rel):
        self._ensure_dir(rel)

    def create_tmp(self):
        with self._lock:
            self._ensure_dir("tmp")
            rel = "tmp/" + crypto.random_bytes(16).hex()
            self._ev("create", rel=rel)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
            return TmpFile(self, rel, os.open(self.abspath(rel), flags, 0o600))

    def touch(self, rel):
        """Create an empty file without any ceremony (the 'open' marker); no events, no flushing."""
        self._ensure_dir("/".join(_rel_parts(rel)[:-1]))
        fd = os.open(self.abspath(rel), os.O_WRONLY | os.O_CREAT | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0), 0o600)
        os.close(fd)

    def publish(self, tmp, rel, replace=False):
        """Flush `tmp` to disk and rename it to `rel`. The name only becomes durable at the next sync_dirs()."""
        tmp.fsync()
        tmp.close()
        parts = _rel_parts(rel)
        with self._lock:
            for i in range(1, len(parts)):
                self._ensure_dir("/".join(parts[:i]))
            if not replace and os.path.lexists(self.abspath(rel)):
                os.unlink(self.abspath(tmp.rel))
                raise FileExistsError(errno.EEXIST, "already exists", rel)
            self._ev("rename", src=tmp.rel, dst=rel)
            os.rename(self.abspath(tmp.rel), self.abspath(rel))
            self._dirty.add("/".join(parts[:-1]))

    def unlink(self, rel):
        self._ev("unlink", rel=rel)
        try:
            os.unlink(self.abspath(rel))
        except FileNotFoundError:
            pass

    def sync_dirs(self):
        """Make every rename and new directory since the last call durable."""
        with self._lock:
            todo, self._dirty = sorted(self._dirty, key=lambda d: -len(d)), set()
            self._sync(todo)

    def _sync(self, todo):
        for rel in todo:
            self._ev("fsync_dir", rel=rel)
            try:
                fd = os.open(self.abspath(rel), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0))
            except OSError:
                continue
            try:
                os.fsync(fd)
            except OSError as e:
                if e.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EBADF, errno.EROFS):      # some file systems cannot flush a directory
                    raise
            finally:
                os.close(fd)

    def write_atomic(self, rel, data):
        """Create or replace a small file so that a crash leaves either the old or the new content."""
        t = self.create_tmp()
        try:
            t.write(data)
            self.publish(t, rel, replace=True)
        except BaseException:
            t.abort()
            raise
        self.sync_dirs()

    def clean_tmp(self):
        for name in self.listdir("tmp"):
            self.unlink("tmp/" + name)
