"""Copy whole folder trees into a vault and out again, checking every file by SHA-256. The migration from another vault (mounted as
an ordinary folder) is import_tree() with the old vault's mount point as the source: the source is only ever read.

Not stored: symbolic links and special files (they are reported, never silently dropped), and folder modification times (a folder's
time in the vault is "last changed", set when it is committed). File contents, names (any bytes), sizes, modes and times are kept.
"""
import errno
import hashlib
import os
import stat

from . import format as fmt
from .errors import VaultOSError

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


class TransferReport:
    def __init__(self):
        self.files = self.dirs = self.bytes = self.unchanged = self.verified = 0
        self.skipped = []              # (path, reason): not copied on purpose; the user has to know
        self.errors = []               # (path, message): something went wrong

    @property
    def complete(self):
        """True only if every single item was copied (or was already there) and nothing was skipped or failed."""
        return not self.skipped and not self.errors

    def summary(self):
        return ("%d file(s), %d folder(s), %d byte(s) copied; %d already present; %d verified; %d skipped; %d error(s)"
                % (self.files, self.dirs, self.bytes, self.unchanged, self.verified, len(self.skipped), len(self.errors)))


class _Hashing:
    def __init__(self, f):
        self.f, self.h, self.n = f, hashlib.sha256(), 0

    def read(self, n=-1):
        b = self.f.read(n)
        self.h.update(b)
        self.n += len(b)
        return b


def _hash_reader(r, block=1 << 20):
    h, n = hashlib.sha256(), 0
    while True:
        b = r.read(block)
        if not b:
            return h.digest(), n
        h.update(b)
        n += len(b)


def _vpath(base, name):
    return base.rstrip(b"/") + b"/" + name


def _shown(b):
    return os.fsdecode(b)


def _event(cb, kind, path, **kw):
    if cb:
        cb(kind, _shown(path), **kw)


def _copy_one(vault, src, vpath, st, rep, verify, skip_matching, cb, conflict="overwrite"):
    try:
        fd = os.open(src, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | _NOFOLLOW | getattr(os, "O_NONBLOCK", 0))
    except OSError as e:
        rep.errors.append((_shown(src), "cannot open: %s" % e.strerror))
        return
    with os.fdopen(fd, "rb") as f:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            rep.skipped.append((_shown(src), "not a regular file"))
            return
        if conflict == "skip" and vault.exists(vpath):
            # Never replace something that is already there: a file with the same content is left alone, a different one is reported
            # (it may have been changed on purpose since an earlier run).
            vs = vault.stat(vpath)
            if vs.is_file and vs.size == fst.st_size:
                src_hash, _ = _hash_reader(f)
                with vault.open_read(vpath) as r:
                    same = _hash_reader(r)[0] == src_hash
                if same:
                    rep.unchanged += 1
                    return
            rep.skipped.append((_shown(src), "already exists in the vault with different content; not replaced"))
            return
        if skip_matching and vault.exists(vpath):
            vs = vault.stat(vpath)
            if vs.is_file and vs.size == fst.st_size and vs.mtime_ns == fst.st_mtime_ns:
                src_hash, _ = _hash_reader(f)
                with vault.open_read(vpath) as r:
                    if _hash_reader(r)[0] == src_hash:
                        rep.unchanged += 1
                        return
                f.seek(0)
        try:
            hr = _Hashing(f)
            vault.put_stream(vpath, hr, mode=fst.st_mode & fmt.MAX_MODE, mtime_ns=fst.st_mtime_ns)
        except OSError as e:
            rep.errors.append((_shown(src), "copy failed: %s" % (e.strerror or e)))
            return
        after = os.fstat(fd)
        if (after.st_size, after.st_mtime_ns) != (fst.st_size, fst.st_mtime_ns) or hr.n != fst.st_size:
            rep.errors.append((_shown(src), "the source changed while it was copied"))
            vault.unlink(vpath)
            return
    if verify:
        with vault.open_read(vpath) as r:
            digest, n = _hash_reader(r)
        if digest != hr.h.digest() or n != hr.n:
            rep.errors.append((_shown(src), "verification failed: what is in the vault differs from the source"))
            vault.unlink(vpath)
            return
        rep.verified += 1
    rep.files += 1
    rep.bytes += hr.n
    _event(cb, "file", src, size=hr.n)


def import_tree(vault, src_dir, dst="/", *, verify=True, skip_matching=True, on_event=None, batch_bytes=256 << 20, batch_files=500,
                skip_top=(), conflict="overwrite"):
    """Copy the folder `src_dir` into the vault folder `dst`. Returns a TransferReport; the source is never changed.

    verify: read every file back out of the vault and compare its SHA-256 with what was read from the source.
    skip_matching: a file that is already in the vault with the same size, time and content is left alone (so a run can be repeated).
    skip_top: names of entries directly inside `src_dir` that are left out (they go somewhere else; not reported as skipped).
    conflict: "overwrite" replaces a file that is there already with different content; "skip" never does (it is reported instead).
    Files are committed in batches, so an interrupted run keeps what was finished.
    """
    if conflict not in ("overwrite", "skip"):
        raise ValueError("conflict must be 'overwrite' or 'skip'")
    skip_top = {os.fsencode(n) for n in skip_top}
    rep = TransferReport()
    src_dir = os.fsencode(src_dir)
    dst = os.fsencode(dst) if isinstance(dst, str) else bytes(dst)
    vault.mkdir(dst, parents=True, exist_ok=True)
    stack = [(src_dir, dst, True)]
    while stack:
        sdir, vdir, is_top = stack.pop()
        try:
            with os.scandir(sdir) as it:
                items = sorted(((e.name, e) for e in it if not (is_top and e.name in skip_top)), key=lambda x: x[0])
                infos = []
                for name, e in items:
                    try:
                        infos.append((name, os.path.join(sdir, name), e.stat(follow_symlinks=False)))
                    except OSError as ex:
                        rep.errors.append((_shown(os.path.join(sdir, name)), "cannot read: %s" % ex.strerror))
        except OSError as ex:
            rep.errors.append((_shown(sdir), "cannot list: %s" % ex.strerror))
            continue
        files = []
        for name, spath, st in infos:
            why = fmt.name_problem(name)
            if why:
                rep.skipped.append((_shown(spath), why))
            elif stat.S_ISDIR(st.st_mode):
                vp = _vpath(vdir, name)
                try:
                    vault.mkdir(vp, exist_ok=True, mode=st.st_mode & fmt.MAX_MODE)
                except VaultOSError as ex:
                    rep.errors.append((_shown(spath), "cannot create the folder: %s" % ex))
                    continue
                rep.dirs += 1
                stack.append((spath, vp, False))
            elif stat.S_ISREG(st.st_mode):
                files.append((name, spath, st))
            elif stat.S_ISLNK(st.st_mode):
                rep.skipped.append((_shown(spath), "symbolic link (not stored)"))
            else:
                rep.skipped.append((_shown(spath), "special file (not stored)"))
        i = 0
        while i < len(files):
            nbytes = nfiles = 0
            with vault.transaction():
                while i < len(files) and nbytes < batch_bytes and nfiles < batch_files:
                    name, spath, st = files[i]
                    _copy_one(vault, spath, _vpath(vdir, name), st, rep, verify, skip_matching, on_event, conflict)
                    nbytes += st.st_size
                    nfiles += 1
                    i += 1
    return rep


def export_tree(vault, dest_dir, src="/", *, verify=True, on_event=None):
    """Write the vault folder `src` out as ordinary files into `dest_dir` (new or empty). Returns a TransferReport."""
    rep = TransferReport()
    dest = os.fsencode(dest_dir)
    os.makedirs(dest, mode=0o700, exist_ok=True)
    if os.listdir(dest):
        raise VaultOSError(errno.EEXIST, "the destination is not empty", _shown(dest))
    dirs_done = []
    stack = [(src, dest)]
    while stack:
        vdir, ddir = stack.pop()
        dirs_done.append((ddir, vault.stat(vdir)))
        for de in vault.scandir(vdir):
            vp = (vdir.rstrip("/") + "/" + de.name)
            dp = os.path.join(ddir, os.fsencode(de.name))
            if de.stat.is_dir:
                try:
                    os.mkdir(dp, 0o700)
                except OSError as e:
                    rep.errors.append((vp, "cannot create the folder: %s" % e.strerror))
                    continue
                rep.dirs += 1
                stack.append((vp, dp))
                continue
            try:
                fd = os.open(dp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | getattr(os, "O_CLOEXEC", 0), 0o600)
            except OSError as e:
                rep.errors.append((vp, "cannot create the file: %s" % e.strerror))
                continue
            h, n = hashlib.sha256(), 0
            try:
                with os.fdopen(fd, "wb") as out, vault.open_read(vp) as r:
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        h.update(b)
                        n += len(b)
                        out.write(b)
                    out.flush()
                    os.fsync(out.fileno())
            except Exception as e:                              # a file that fails authentication must not look like a good export
                rep.errors.append((vp, "reading from the vault failed: %s" % e))
                continue
            os.utime(dp, ns=(de.stat.mtime_ns, de.stat.mtime_ns))
            os.chmod(dp, de.stat.mode)
            if verify:
                with open(dp, "rb") as back:
                    if _hash_reader(back) != (h.digest(), n):
                        rep.errors.append((vp, "verification failed: the written file differs"))
                        continue
                rep.verified += 1
            rep.files += 1
            rep.bytes += n
            _event(on_event, "file", dp, size=n)
    for ddir, st in reversed(dirs_done):                        # folder modes and times last, deepest first
        try:
            os.chmod(ddir, st.mode)
            os.utime(ddir, ns=(st.mtime_ns, st.mtime_ns))
        except OSError:
            pass
    return rep
