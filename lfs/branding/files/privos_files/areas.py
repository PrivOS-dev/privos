"""The two areas of the Files window behind one small interface: the open area (ordinary folders) and the vault (pvault).

Paths are always absolute strings. In the open area they are real paths; in the vault they start at the root of the vault ("/").
Names that are not valid UTF-8 travel as str with surrogate escapes (os.fsdecode) and come back unchanged.
"""
from __future__ import annotations

import contextlib
import errno
import os
import posixpath
import secrets
import shutil
import stat

MAX_NAME = 255


class FilesError(Exception):
    """what the window shows: `code` is translated there, `message` is the English fallback"""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


class Cancelled(Exception):
    pass


_ERRNO = {errno.ENOENT: "notfound", errno.EEXIST: "exists", errno.ENOTDIR: "notdir", errno.EISDIR: "isdir",
          errno.EACCES: "denied", errno.EPERM: "denied", errno.ENOSPC: "nospace", errno.EROFS: "readonly",
          errno.ENOTEMPTY: "notempty", errno.ENAMETOOLONG: "invalid", errno.EINVAL: "invalid", errno.ELOOP: "invalid",
          errno.EXDEV: "xdev", errno.EFBIG: "toolarge", errno.EBUSY: "busy", errno.EDQUOT: "nospace"}


def explain(e: BaseException) -> FilesError:
    """any exception -> what the window needs (a code it can translate, and the English text)"""
    if isinstance(e, FilesError):
        return e
    if isinstance(e, Cancelled):
        return FilesError("cancelled", "cancelled")
    try:
        import pvault
    except ImportError:
        pvault = None
    if pvault is not None:
        if isinstance(e, pvault.WrongPasswordError):
            return FilesError("wrongpassword", "wrong password")
        if isinstance(e, pvault.VaultBusyError):
            return FilesError("busy", "the vault is open in another program")
        if isinstance(e, (pvault.IntegrityError, pvault.FormatError)):
            return FilesError("damaged", "the vault is damaged or was changed: %s" % e)
        if isinstance(e, pvault.CryptoUnavailable):
            return FilesError("crypto", "no encryption library was found on this computer")
        if isinstance(e, pvault.VaultClosedError):
            return FilesError("locked", "the vault is locked")
    if isinstance(e, OSError) and e.errno in _ERRNO:
        return FilesError(_ERRNO[e.errno], os.strerror(e.errno))
    if isinstance(e, MemoryError):
        return FilesError("nospace", "out of memory")
    return FilesError("error", "%s" % (type(e).__name__,))      # never the text of an unknown error: it may hold a path or a name


def check_name(name) -> str:
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\0" in name:
        raise FilesError("invalid", "that name is not allowed")
    if len(os.fsencode(name)) > MAX_NAME:
        raise FilesError("invalid", "that name is too long")
    return name


def is_bad_name(name: str) -> bool:
    try:
        name.encode("utf-8")
        return False
    except UnicodeEncodeError:
        return True


def unique_name(area, directory: str, name: str, is_dir: bool, given=()) -> str:
    """name, or "name (2).ext" when something of that name is there already (or is in given)"""
    if name not in given and not area.exists(area.join(directory, name)):
        return name
    stem, ext = (name, "") if is_dir else os.path.splitext(name)
    for i in range(2, 1000):
        cand = "%s (%d)%s" % (stem, i, ext)
        if len(os.fsencode(cand)) <= MAX_NAME and cand not in given and not area.exists(area.join(directory, cand)):
            return cand
    raise FilesError("exists", "too many items with that name")


class HashingReader:
    """wraps a binary file: counts and hashes what passes through, and stops when the job is cancelled"""

    def __init__(self, f, hasher, cancel=None, tick=None):
        self.f, self.h, self.cancel, self.tick, self.n = f, hasher, cancel, tick, 0

    def read(self, n=-1):
        if self.cancel is not None and self.cancel.is_set():
            raise Cancelled()
        b = self.f.read(n)
        if b:
            self.h.update(b)
            self.n += len(b)
            if self.tick:
                self.tick(len(b))
        return b


# ----------------------------------------------------------------------------------------------------------------- the open area
class OpenArea:
    name = "open"
    is_vault = False

    def norm(self, path) -> str:
        if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
            raise FilesError("invalid", "a full path is needed")
        return "/" + os.path.normpath(path).lstrip("/") if path != "/" else "/"

    def join(self, d: str, n: str) -> str:
        return posixpath.join(d, n)

    def parent(self, p: str) -> str:
        return posixpath.dirname(p) or "/"

    def basename(self, p: str) -> str:
        return posixpath.basename(p)

    @staticmethod
    def _entry(name: str, st, is_dir: bool, link: bool) -> dict:
        kind = "dir" if is_dir else "file" if stat.S_ISREG(st.st_mode) or link else "special"
        return {"name": name, "kind": kind, "size": 0 if is_dir else st.st_size, "mtime": st.st_mtime, "mtime_ns": st.st_mtime_ns,
                "mode": st.st_mode & 0o7777, "link": link, "bad": is_bad_name(name)}

    def stat(self, path: str) -> dict:
        st = os.lstat(path)
        link = stat.S_ISLNK(st.st_mode)
        is_dir = stat.S_ISDIR(st.st_mode)
        if link:
            try:
                st2 = os.stat(path)
                st, is_dir = st2, stat.S_ISDIR(st2.st_mode)
            except OSError:
                pass                                  # a link to nowhere: shown as a file
        return self._entry(self.basename(path) or "/", st, is_dir, link)

    def scan(self, path: str) -> list[dict]:
        out = []
        with os.scandir(path) as it:
            for e in it:
                try:
                    out.append(self.stat(e.path))
                except OSError:
                    out.append({"name": e.name, "kind": "file", "size": 0, "mtime": 0, "mtime_ns": 0, "mode": 0, "link": False,
                                "bad": is_bad_name(e.name)})
        return out

    def exists(self, path: str) -> bool:
        return os.path.lexists(path)

    def isdir(self, path: str) -> bool:
        return os.path.isdir(path)

    def mkdir(self, path: str) -> None:
        os.mkdir(path, 0o777)

    def rename(self, src: str, dst: str) -> None:
        if self.exists(dst):
            raise FilesError("exists", "something of that name is there already")
        os.rename(src, dst)

    def remove(self, path: str) -> None:
        st = os.lstat(path)
        if stat.S_ISDIR(st.st_mode):
            shutil.rmtree(path)
        else:
            os.unlink(path)

    def rmdir(self, path: str) -> None:
        os.rmdir(path)

    def open_read(self, path: str, follow: bool = False):
        flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK | (0 if follow else os.O_NOFOLLOW)
        fd = os.open(path, flags)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise FilesError("invalid", "not a regular file")
            return os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise

    def write_stream(self, path: str, fileobj, mode: int | None = None, mtime_ns: int | None = None, block: int = 1 << 20) -> int:
        """write a new file next to its place, then put it there; never replaces something that exists"""
        d = self.parent(path)
        tmp = self.join(d, ".privos-files-%s.part" % secrets.token_hex(6))
        total = 0
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                while True:
                    b = fileobj.read(block)
                    if not b:
                        break
                    out.write(b)
                    total += len(b)
                out.flush()
                os.fsync(out.fileno())
            os.chmod(tmp, (mode if mode is not None else 0o644) & 0o777 or 0o600)
            if mtime_ns is not None:
                os.utime(tmp, ns=(mtime_ns, mtime_ns))
            try:
                os.link(tmp, path)                    # fails if something is there: nothing is replaced
                os.unlink(tmp)
            except OSError as e:
                if e.errno == errno.EEXIST:
                    raise
                if self.exists(path):                 # a file system without hard links (FAT): the best we can do
                    raise FilesError("exists", "something of that name is there already")
                os.rename(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return total

    def symlink_target(self, path: str) -> str:
        return os.readlink(path)

    def make_symlink(self, target: str, path: str) -> None:
        os.symlink(target, path)

    def free(self, path: str) -> int:
        p = path
        while not os.path.isdir(p) and p != "/":
            p = self.parent(p)
        return shutil.disk_usage(p).free

    def batch(self):
        return contextlib.nullcontext()


# ----------------------------------------------------------------------------------------------------------------------- the vault
class VaultArea:
    name = "vault"
    is_vault = True

    def __init__(self, vault):
        self.v = vault

    def norm(self, path) -> str:
        if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
            raise FilesError("invalid", "a full path is needed")
        p = posixpath.normpath(path)
        return "/" + p.lstrip("/") if p != "/" else "/"

    def join(self, d: str, n: str) -> str:
        return posixpath.join(d, n)

    def parent(self, p: str) -> str:
        return posixpath.dirname(p) or "/"

    def basename(self, p: str) -> str:
        return posixpath.basename(p)

    @staticmethod
    def _entry(name: str, st) -> dict:
        return {"name": name, "kind": "dir" if st.is_dir else "file", "size": 0 if st.is_dir else st.size,
                "mtime": st.mtime_ns / 1e9, "mtime_ns": st.mtime_ns, "mode": st.mode & 0o7777, "link": False, "bad": is_bad_name(name)}

    def stat(self, path: str) -> dict:
        return self._entry(self.basename(path) or "/", self.v.stat(path))

    def scan(self, path: str) -> list[dict]:
        return [self._entry(e.name, e.stat) for e in self.v.scandir(path)]

    def exists(self, path: str) -> bool:
        return self.v.exists(path)

    def isdir(self, path: str) -> bool:
        return self.v.isdir(path)

    def mkdir(self, path: str) -> None:
        self.v.mkdir(path)

    def rename(self, src: str, dst: str) -> None:
        if self.exists(dst):
            raise FilesError("exists", "something of that name is there already")
        self.v.rename(src, dst)

    def remove(self, path: str) -> None:
        if self.v.isdir(path):
            self.v.rmtree(path)
        else:
            self.v.unlink(path)

    def rmdir(self, path: str) -> None:
        self.v.rmdir(path)

    def open_read(self, path: str, follow: bool = False):
        return self.v.open_read(path)

    def write_stream(self, path: str, fileobj, mode: int | None = None, mtime_ns: int | None = None, block: int = 1 << 20) -> int:
        return self.v.put_stream(path, fileobj, mode=mode, mtime_ns=mtime_ns, overwrite=False, block=block)

    def free(self, path: str) -> int:
        return shutil.disk_usage(self.v.path).free

    def batch(self):
        return self.v.transaction()
