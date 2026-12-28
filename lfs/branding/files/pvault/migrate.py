"""Moving a whole folder tree (typically an old vault, mounted as an ordinary folder) into a pvault, and optionally some of its
top-level entries into a plain "open" folder.

The rules, because this is the one operation that touches data nobody can recreate:

* The source is only ever read. Nothing is deleted, moved, renamed or written there; delete the old copy yourself, later, after you looked.
* Nothing at the destination is replaced when its content differs (it may have been changed on purpose since an earlier run); it is
  reported and the run counts as incomplete.
* Everything that cannot be stored (symbolic links, special files, names the vault cannot hold) is listed before the copy starts and
  again at the end, never dropped silently.
* Every file is verified by SHA-256 when it is copied, and a second, independent pass reads everything back from disk (the vault
  closed and opened again) and compares it with the source: names, sizes, modes, times and contents.
* A run can be repeated: what is already there with the same content is left alone, so an interrupted run is simply started again.
"""
import contextlib
import errno
import hashlib
import os
import shutil
import stat

from . import format as fmt
from . import transfer
from .errors import PVaultError

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
TMP_PREFIX = ".pvault-migrate-"
SPACE_MARGIN = 1.05                   # the vault is a little bigger than the plain data (tags, folder objects)
SPACE_EXTRA = 64 << 20
PLAIN_MTIME_TOLERANCE_NS = 2_000_000_000     # some file systems keep two-second times only


class Refused(PVaultError):
    """The migration was not started because of a problem the user has to fix first (nothing was changed)."""


def _shown(b):
    return os.fsdecode(b)


def _hash_file(f, block=1 << 20):
    h, n = hashlib.sha256(), 0
    while True:
        b = f.read(block)
        if not b:
            return h.digest(), n
        h.update(b)
        n += len(b)


# ---- looking at the source (read-only) ----------------------------------------------------------------------------------
class Top:
    """What one top-level entry of the source holds."""

    def __init__(self, name, is_dir):
        self.name, self.is_dir = name, is_dir
        self.files = self.dirs = self.bytes = 0
        self.problems = []


class Scan:
    def __init__(self, src):
        self.src = src
        self.top = {}                       # name -> Top
        self.problems = []                  # (path, reason): will not be stored
        self.notes = []                     # (path, text): stored, but worth knowing

    @property
    def files(self):
        return sum(t.files for t in self.top.values())

    @property
    def dirs(self):
        return sum(t.dirs for t in self.top.values())

    @property
    def bytes(self):
        return sum(t.bytes for t in self.top.values())


def scan_source(src):
    """Walk `src` without following links and describe it. Raises Refused if it is not a readable folder."""
    src = os.path.abspath(os.fsencode(src))
    try:
        if not stat.S_ISDIR(os.lstat(src).st_mode):
            raise Refused("the source %s is not a folder" % _shown(src))
        entries = sorted(os.listdir(src))
    except OSError as e:
        raise Refused("cannot read the source %s: %s" % (_shown(src), e.strerror)) from e
    sc = Scan(src)
    for name in entries:
        path = os.path.join(src, name)
        why = fmt.name_problem(name)
        try:
            st = os.lstat(path)
        except OSError as e:
            sc.problems.append((_shown(path), "cannot read: %s" % e.strerror))
            continue
        top = sc.top[name] = Top(name, stat.S_ISDIR(st.st_mode))
        if why:
            sc.problems.append((_shown(path), why))
            top.problems.append(why)
            continue
        _scan_entry(sc, top, path, st)
    return sc


def _scan_entry(sc, top, path, st):
    mode = st.st_mode
    if stat.S_ISDIR(mode):
        top.dirs += 1
        try:
            with os.scandir(path) as it:
                children = sorted(((e.name, e) for e in it), key=lambda x: x[0])
        except OSError as e:
            sc.problems.append((_shown(path), "cannot list: %s" % e.strerror))
            top.problems.append("cannot list")
            return
        for name, e in children:
            cpath = os.path.join(path, name)
            why = fmt.name_problem(name)
            if why:
                sc.problems.append((_shown(cpath), why))
                top.problems.append(why)
                continue
            try:
                cst = e.stat(follow_symlinks=False)
            except OSError as ex:
                sc.problems.append((_shown(cpath), "cannot read: %s" % ex.strerror))
                top.problems.append("cannot read")
                continue
            _scan_entry(sc, top, cpath, cst)
    elif stat.S_ISREG(mode):
        top.files += 1
        top.bytes += st.st_size
        if st.st_nlink > 1:
            sc.notes.append((_shown(path), "has %d hard links; stored as an independent copy" % st.st_nlink))
    elif stat.S_ISLNK(mode):
        sc.problems.append((_shown(path), "symbolic link (not stored)"))
        top.problems.append("symbolic link")
    else:
        sc.problems.append((_shown(path), "special file (not stored)"))
        top.problems.append("special file")


# ---- the plan ----------------------------------------------------------------------------------------------------------
class Plan:
    def __init__(self, scan, vault_path, open_dir, open_names):
        self.scan = scan
        self.vault_path = vault_path
        self.open_dir = open_dir
        self.open_names = open_names                  # bytes names, in source order
        self.blockers = []                            # reasons nothing may be started
        self.free = {}                                # human readable lines about free space

    @property
    def vault_names(self):
        return [n for n in sorted(self.scan.top) if n not in set(self.open_names)]

    def area_totals(self):
        v = [self.scan.top[n] for n in self.vault_names]
        o = [self.scan.top[n] for n in self.open_names]
        return ((sum(t.files for t in v), sum(t.dirs for t in v), sum(t.bytes for t in v)),
                (sum(t.files for t in o), sum(t.dirs for t in o), sum(t.bytes for t in o)))

    def text(self):
        (vf, vd, vb), (of, od, ob) = self.area_totals()
        lines = ["Source:       %s" % _shown(self.scan.src),
                 "Into the vault (encrypted): %d file(s), %d folder(s), %s" % (vf, vd, human(vb))]
        if self.open_dir:
            lines.append("Into the open folder %s (NOT encrypted): %d file(s), %d folder(s), %s%s"
                         % (self.open_dir, of, od, human(ob), "" if self.open_names else " - nothing selected"))
            for n in self.open_names:
                lines.append("    %s" % _shown(n))
        for k, v in self.free.items():
            lines.append("%s: %s" % (k, v))
        if self.scan.problems:
            lines.append("")
            lines.append("%d item(s) cannot be stored and will NOT be copied (they stay in the source):" % len(self.scan.problems))
            for p, why in self.scan.problems[:50]:
                lines.append("    %s  [%s]" % (p, why))
            if len(self.scan.problems) > 50:
                lines.append("    ... and %d more" % (len(self.scan.problems) - 50))
        if self.scan.notes:
            lines.append("")
            lines.append("%d note(s):" % len(self.scan.notes))
            for p, why in self.scan.notes[:20]:
                lines.append("    %s  [%s]" % (p, why))
        for b in self.blockers:
            lines.append("")
            lines.append("CANNOT START: " + b)
        return "\n".join(lines)


def human(n):
    n = float(n)
    for unit in ("bytes", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return ("%d %s" % (n, unit)) if unit == "bytes" else ("%.1f %s" % (n, unit))
        n /= 1024


def _inside(child, parent):
    child, parent = os.path.realpath(child), os.path.realpath(parent)
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def _existing_parent(path):
    path = os.path.abspath(path)
    while not os.path.exists(path):
        path = os.path.dirname(path)
    return path


def make_plan(scan, vault_path, open_dir=None, open_names=()):
    """Decide what goes where and check everything that can be checked before the first byte is written."""
    open_names = [os.fsencode(n) for n in open_names]
    plan = Plan(scan, os.path.abspath(vault_path), os.path.abspath(open_dir) if open_dir else None, [])
    src = _shown(scan.src)
    if open_names and not open_dir:
        plan.blockers.append("--open needs --open-dir (the folder that receives the plain files)")
    seen = set()
    for n in open_names:
        if n not in scan.top:
            plan.blockers.append("%s is not an entry of the source's top level" % _shown(n))
        elif n not in seen:
            plan.open_names.append(n)
            seen.add(n)
    if _inside(plan.vault_path, src):
        plan.blockers.append("the vault folder is inside the source; it would be copied into itself")
    if _inside(src, plan.vault_path):
        plan.blockers.append("the source is inside the vault folder")
    if plan.open_dir:
        if _inside(plan.open_dir, src):
            plan.blockers.append("the open folder is inside the source; it would be copied into itself")
        if _inside(src, plan.open_dir):
            plan.blockers.append("the source is inside the open folder")
        if _inside(plan.open_dir, plan.vault_path) or _inside(plan.vault_path, plan.open_dir):
            plan.blockers.append("the open folder and the vault folder must be separate")
    (_, _, vb), (_, _, ob) = plan.area_totals()
    need_v = int(vb * SPACE_MARGIN) + SPACE_EXTRA
    where_v = _existing_parent(plan.vault_path)
    free_v = shutil.disk_usage(where_v).free
    plan.free["Space for the vault"] = "%s needed, %s free" % (human(need_v), human(free_v))
    if plan.open_dir and plan.open_names:
        where_o = _existing_parent(plan.open_dir)
        free_o = shutil.disk_usage(where_o).free
        plan.free["Space for the open folder"] = "%s needed, %s free" % (human(ob), human(free_o))
        if os.stat(where_v).st_dev == os.stat(where_o).st_dev:
            if need_v + ob > min(free_v, free_o):
                plan.blockers.append("not enough free space for both (%s needed, %s free)" % (human(need_v + ob), human(free_v)))
        elif ob > free_o:
            plan.blockers.append("not enough free space for the open folder")
    if "not enough free space for both" not in " ".join(plan.blockers) and need_v > free_v:
        plan.blockers.append("not enough free space for the vault")
    return plan


# ---- copying -----------------------------------------------------------------------------------------------------------
def copy_to_vault(vault, plan, *, verify=True, on_event=None):
    """Copy everything that is not meant for the open folder into the vault. Never replaces a file that differs."""
    return transfer.import_tree(vault, plan.scan.src, "/", verify=verify, on_event=on_event, skip_top=plan.open_names, conflict="skip")


def copy_to_open_folder(plan, *, verify=True, on_event=None):
    """Copy the selected top-level entries as plain files into the open folder."""
    rep = transfer.TransferReport()
    if not plan.open_names:
        return rep
    os.makedirs(plan.open_dir, exist_ok=True)
    fix_modes = []
    dst_root = os.fsencode(plan.open_dir)
    for name in plan.open_names:
        spath, dpath = os.path.join(plan.scan.src, name), os.path.join(dst_root, name)
        st = os.lstat(spath)
        if stat.S_ISDIR(st.st_mode):
            _plain_dir(spath, dpath, st, rep, verify, on_event, fix_modes)
        else:
            _plain_file(spath, dpath, st, rep, verify, on_event)
    for path, mode in reversed(fix_modes):          # folder modes last, so read-only folders could be filled first
        try:
            os.chmod(path, mode)
        except OSError as e:
            rep.errors.append((_shown(path), "cannot set the folder mode: %s" % e.strerror))
    return rep


def _plain_dir(spath, dpath, st, rep, verify, cb, fix_modes):
    try:
        dst_st = os.lstat(dpath)
    except FileNotFoundError:
        dst_st = None
    except OSError as e:
        rep.errors.append((_shown(spath), "cannot look at the destination: %s" % e.strerror))
        return
    if dst_st is None:
        try:
            os.mkdir(dpath, 0o700)
        except OSError as e:
            rep.errors.append((_shown(spath), "cannot create the folder: %s" % e.strerror))
            return
        fix_modes.append((dpath, st.st_mode & 0o7777))
    elif not stat.S_ISDIR(dst_st.st_mode):
        rep.skipped.append((_shown(spath), "a file is in the way at the destination; not replaced"))
        return
    rep.dirs += 1
    try:
        with os.scandir(spath) as it:
            items = sorted(((e.name, e) for e in it), key=lambda x: x[0])
    except OSError as e:
        rep.errors.append((_shown(spath), "cannot list: %s" % e.strerror))
        return
    for name, e in items:
        cpath, cdst = os.path.join(spath, name), os.path.join(dpath, name)
        why = fmt.name_problem(name)
        if why:
            rep.skipped.append((_shown(cpath), why))
            continue
        try:
            cst = e.stat(follow_symlinks=False)
        except OSError as ex:
            rep.errors.append((_shown(cpath), "cannot read: %s" % ex.strerror))
            continue
        if stat.S_ISDIR(cst.st_mode):
            _plain_dir(cpath, cdst, cst, rep, verify, cb, fix_modes)
        elif stat.S_ISREG(cst.st_mode):
            _plain_file(cpath, cdst, cst, rep, verify, cb)
        elif stat.S_ISLNK(cst.st_mode):
            rep.skipped.append((_shown(cpath), "symbolic link (not stored)"))
        else:
            rep.skipped.append((_shown(cpath), "special file (not stored)"))


def _plain_file(spath, dpath, st, rep, verify, cb):
    try:
        fd = os.open(spath, os.O_RDONLY | _CLOEXEC | _NOFOLLOW | _NONBLOCK)
    except OSError as e:
        rep.errors.append((_shown(spath), "cannot open: %s" % e.strerror))
        return
    with os.fdopen(fd, "rb") as f:
        fst = os.fstat(fd)
        if not stat.S_ISREG(fst.st_mode):
            rep.skipped.append((_shown(spath), "not a regular file"))
            return
        try:
            dst_st = os.lstat(dpath)
        except FileNotFoundError:
            dst_st = None
        except OSError as e:
            rep.errors.append((_shown(spath), "cannot look at the destination: %s" % e.strerror))
            return
        if dst_st is not None:
            if stat.S_ISREG(dst_st.st_mode) and dst_st.st_size == fst.st_size:
                src_hash, _ = _hash_file(f)
                with open(dpath, "rb") as g:
                    same = _hash_file(g)[0] == src_hash
                if same:
                    rep.unchanged += 1
                    return
            rep.skipped.append((_shown(spath), "already exists in the open folder with different content; not replaced"))
            return
        tmp = os.path.join(os.path.dirname(dpath), os.fsencode(TMP_PREFIX) + os.urandom(6).hex().encode() + b".tmp")
        h, n = hashlib.sha256(), 0
        try:
            out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _CLOEXEC, 0o600)
            try:
                while True:
                    b = f.read(1 << 20)
                    if not b:
                        break
                    h.update(b)
                    n += len(b)
                    view = memoryview(b)
                    while view:
                        view = view[os.write(out, view):]
                os.fsync(out)
                after = os.fstat(fd)
                if (after.st_size, after.st_mtime_ns) != (fst.st_size, fst.st_mtime_ns) or n != fst.st_size:
                    raise OSError(errno.EBUSY, "the source changed while it was copied")
                os.utime(out, ns=(fst.st_atime_ns, fst.st_mtime_ns))
                os.chmod(tmp, fst.st_mode & 0o7777)
            finally:
                os.close(out)
            os.replace(tmp, dpath)
            _fsync_dir(os.path.dirname(dpath))
            if verify:
                with open(dpath, "rb") as g:
                    digest, m = _hash_file(g)
                if digest != h.digest() or m != n:
                    os.unlink(dpath)
                    raise OSError(errno.EIO, "verification failed: what was written differs from the source")
                rep.verified += 1
        except OSError as e:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            rep.errors.append((_shown(spath), "copy failed: %s" % (e.strerror or e)))
            return
    rep.files += 1
    rep.bytes += n
    if cb:
        cb("file", _shown(spath), size=n)


def _fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


# ---- the second, independent check ----------------------------------------------------------------------------------------
class VerifyReport:
    def __init__(self):
        self.files = self.dirs = self.bytes = 0
        self.missing = []              # (path, what)
        self.different = []            # (path, what)
        self.extra = []                # paths at the destination that the source does not have (information only)

    @property
    def ok(self):
        return not self.missing and not self.different

    def summary(self):
        return "%d file(s), %d folder(s), %d byte(s) compared; %d missing; %d different; %d extra at the destination" % (
            self.files, self.dirs, self.bytes, len(self.missing), len(self.different), len(self.extra))


class _VaultSide:
    def __init__(self, vault, prefix=b"/"):
        self.v, self.prefix = vault, prefix

    def path(self, rel):
        return self.prefix.rstrip(b"/") + b"/" + rel if rel else self.prefix

    def info(self, rel):
        try:
            s = self.v.stat(self.path(rel))
        except OSError:
            return None
        return ("dir" if s.is_dir else "file", s.size, s.mtime_ns, s.mode)

    def open(self, rel):
        return self.v.open_read(self.path(rel))

    def listdir(self, rel):
        return [e.name.encode("utf-8", "surrogateescape") if isinstance(e.name, str) else e.name for e in self.v.scandir(self.path(rel))]

    exact_mtime = True


class _PlainSide:
    def __init__(self, root):
        self.root = os.fsencode(root)

    def path(self, rel):
        return os.path.join(self.root, rel) if rel else self.root

    def info(self, rel):
        try:
            s = os.lstat(self.path(rel))
        except OSError:
            return None
        return ("dir" if stat.S_ISDIR(s.st_mode) else "file" if stat.S_ISREG(s.st_mode) else "other", s.st_size, s.st_mtime_ns,
                s.st_mode & 0o7777)

    def open(self, rel):
        return open(self.path(rel), "rb")

    def listdir(self, rel):
        return [n for n in os.listdir(self.path(rel)) if not n.startswith(os.fsencode(TMP_PREFIX))]

    exact_mtime = False


def verify_against_source(side, src, names, rep=None, *, check_extra=True):
    """Compare the entries `names` of `src` (a plain folder) with their copies on `side`."""
    rep = rep or VerifyReport()
    expected_dirs = {b"": set(names)} if check_extra else {}
    for name in names:
        _verify_entry(side, os.path.join(src, name), name, rep, expected_dirs)
    if check_extra:
        for rel, children in expected_dirs.items():
            try:
                present = set(side.listdir(rel))
            except OSError:
                continue
            for extra in sorted(present - children):
                rep.extra.append(_shown(side.path(rel + b"/" + extra if rel else extra)))
    return rep


def _verify_entry(side, spath, rel, rep, expected_dirs):
    try:
        st = os.lstat(spath)
    except OSError as e:
        rep.different.append((_shown(spath), "cannot read the source: %s" % e.strerror))
        return
    if fmt.name_problem(os.path.basename(spath)):
        return                                                  # was reported as not storable
    if stat.S_ISDIR(st.st_mode):
        info = side.info(rel)
        if info is None:
            rep.missing.append((_shown(rel), "folder is missing"))
            return
        if info[0] != "dir":
            rep.different.append((_shown(rel), "should be a folder"))
            return
        rep.dirs += 1
        if (info[3] & 0o7777) != (st.st_mode & fmt.MAX_MODE):
            rep.different.append((_shown(rel), "folder mode %o instead of %o" % (info[3] & 0o7777, st.st_mode & fmt.MAX_MODE)))
        try:
            children = sorted(os.listdir(spath))
        except OSError as e:
            rep.different.append((_shown(spath), "cannot list the source: %s" % e.strerror))
            return
        kept = {c for c in children if not fmt.name_problem(c) and _storable(os.path.join(spath, c))}
        expected_dirs[rel] = kept
        for c in children:
            if c in kept:
                _verify_entry(side, os.path.join(spath, c), rel + b"/" + c, rep, expected_dirs)
    elif stat.S_ISREG(st.st_mode):
        info = side.info(rel)
        if info is None:
            rep.missing.append((_shown(rel), "file is missing"))
            return
        if info[0] != "file":
            rep.different.append((_shown(rel), "should be a file"))
            return
        if info[1] != st.st_size:
            rep.different.append((_shown(rel), "size %d instead of %d" % (info[1], st.st_size)))
            return
        if side.exact_mtime:
            if info[2] != st.st_mtime_ns:
                rep.different.append((_shown(rel), "modification time differs"))
        elif abs(info[2] - st.st_mtime_ns) > PLAIN_MTIME_TOLERANCE_NS:
            rep.different.append((_shown(rel), "modification time differs"))
        if (info[3] & 0o7777) != (st.st_mode & fmt.MAX_MODE):
            rep.different.append((_shown(rel), "mode %o instead of %o" % (info[3] & 0o7777, st.st_mode & fmt.MAX_MODE)))
        try:
            with open(spath, "rb") as f:
                want, n = _hash_file(f)
            with side.open(rel) as g:
                got, m = _hash_file(g)
        except OSError as e:
            rep.different.append((_shown(rel), "cannot read for comparing: %s" % (e.strerror or e)))
            return
        except PVaultError as e:
            rep.different.append((_shown(rel), "damaged in the vault: %s" % e))
            return
        if want != got or n != m:
            rep.different.append((_shown(rel), "content differs"))
            return
        rep.files += 1
        rep.bytes += n


def _storable(path):
    try:
        mode = os.lstat(path).st_mode
    except OSError:
        return False
    return stat.S_ISDIR(mode) or stat.S_ISREG(mode)


def verify_vault(vault, plan):
    return verify_against_source(_VaultSide(vault), plan.scan.src, [n for n in plan.vault_names if _storable(os.path.join(plan.scan.src, n))])


def verify_open_folder(plan):
    if not plan.open_names:
        return VerifyReport()
    return verify_against_source(_PlainSide(plan.open_dir), plan.scan.src, plan.open_names, check_extra=False)
