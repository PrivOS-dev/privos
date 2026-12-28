"""fsck: check a vault from the outside in, report everything wrong, repair only what is safe.

Checked: both header copies, the root pointer, every folder object (authenticated, strictly parsed), every file object (present, a
valid header, the size the folder says; with deep=True every chunk is decrypted and authenticated), objects shared by two entries,
objects nothing points to (orphans), stray files, leftover temporary files.

Repaired (repair=True): the second header copy, leftover temporary files, orphans (only when the whole tree could be read, because
an unreadable folder makes its subtree look like orphans, and those objects may be all that is left of it), and a damaged or
missing root pointer (rebuilt from the newest complete top-folder object). Nothing that is reachable is ever deleted.
"""
import os
import re
from collections import namedtuple

from . import format as fmt
from . import objects as O
from .errors import FormatError, IntegrityError
from .vault import Vault, _now_ns, _show

ERROR, WARNING, INFO = "error", "warning", "info"
Problem = namedtuple("Problem", "severity code where message")
_BUCKET = re.compile(r"^[0-9a-f]{2}$")
_OBJNAME = re.compile(r"^[0-9a-f]{30}$")


class FsckReport:
    def __init__(self):
        self.problems = []
        self.repaired = []
        self.objects_checked = 0
        self.bytes_verified = 0
        self.generation = None

    def add(self, severity, code, where, message):
        self.problems.append(Problem(severity, code, where, message))

    @property
    def errors(self):
        return [p for p in self.problems if p.severity == ERROR]

    @property
    def warnings(self):
        return [p for p in self.problems if p.severity == WARNING]

    @property
    def ok(self):
        return not self.errors

    def text(self):
        out = []
        for p in self.problems:
            out.append("%-7s %-18s %s: %s" % (p.severity.upper(), p.code, p.where, p.message))
        for r in self.repaired:
            out.append("REPAIRED %s" % r)
        out.append("checked %d objects, %d bytes verified; %d error(s), %d warning(s)"
                   % (self.objects_checked, self.bytes_verified, len(self.errors), len(self.warnings)))
        return "\n".join(out)


def _scan(v, root_id, deep, report):
    """Walk the tree below `root_id` and report. Returns (set of every object id reached, whether every folder could be read)."""
    reached = {root_id}
    complete = True
    stack = [((), root_id)]
    while stack:
        parts, dir_id = stack.pop()
        where = _show(parts)
        try:
            _, is_root, entries = v._read_dir_object(dir_id)
        except (IntegrityError, FormatError, OSError) as e:
            report.add(ERROR, "folder-unreadable", where, "%s (object %s)" % (e, dir_id.hex()))
            complete = False
            continue
        if is_root != (not parts):
            report.add(ERROR, "folder-flag", where, "a %s is marked as the %s" % (("subfolder", "top folder") if is_root else ("top folder", "subfolder")))
            complete = False
            continue
        report.objects_checked += 1
        for e in entries:
            p = parts + (e.name,)
            if e.id in reached:
                report.add(ERROR, "shared-object", _show(p), "object %s is referenced more than once" % e.id.hex())
                continue
            reached.add(e.id)
            if e.kind == fmt.KIND_DIR:
                stack.append((p, e.id))
                continue
            report.objects_checked += 1
            try:
                r = O.ObjectReader(v.fs, v.keys, e.id, v.chunk_log2, fmt.OBJ_FILE)
            except FileNotFoundError:
                report.add(ERROR, "file-missing", _show(p), "object %s is missing" % e.id.hex())
                continue
            except (IntegrityError, FormatError, OSError) as ex:
                report.add(ERROR, "file-damaged", _show(p), "%s (object %s)" % (ex, e.id.hex()))
                continue
            with r:
                if r.size != e.size:
                    report.add(ERROR, "size-mismatch", _show(p), "the folder says %d bytes, the object holds %d" % (e.size, r.size))
                elif deep:
                    try:
                        report.bytes_verified += r.verify()
                    except (IntegrityError, FormatError, OSError) as ex:
                        report.add(ERROR, "file-corrupt", _show(p), "%s (object %s)" % (ex, e.id.hex()))
    return reached, complete


def _list_objects(fs, report):
    """-> {object id: relative path} for everything in d/ that looks like an object; stray names are reported."""
    found = {}
    for bucket in fs.listdir(fmt.OBJECT_DIR):
        if not _BUCKET.match(bucket):
            report.add(WARNING, "stray-file", "d/" + bucket, "not an object folder")
            continue
        for name in fs.listdir("d/" + bucket):
            if _OBJNAME.match(name):
                found[bytes.fromhex(bucket + name)] = "d/%s/%s" % (bucket, name)
            else:
                report.add(WARNING, "stray-file", "d/%s/%s" % (bucket, name), "not an object")
    return found


def _rebuild_root(v, report):
    """Find the newest top-folder object whose tree is complete, and write a root pointer for it. True on success."""
    cands = []
    for obj_id, rel in _list_objects(v.fs, FsckReport()).items():
        try:
            fd = v.fs.open_fd(rel)
            try:
                hdr = os.pread(fd, fmt.OBJ_HDR_LEN, 0)
            finally:
                os.close(fd)
            otype, _, _ = fmt.parse_obj_header(hdr)
            if otype != fmt.OBJ_DIR:
                continue
            gen, is_root, _ = v._read_dir_object(obj_id)
        except (IntegrityError, FormatError, OSError):
            continue
        if is_root:
            cands.append((gen, obj_id))
    for gen, obj_id in sorted(cands, reverse=True):
        probe = FsckReport()
        _, complete = _scan(v, obj_id, False, probe)
        if complete and probe.ok:
            now = _now_ns()
            tmp = O.prepare_root(v.fs, v.keys, obj_id, gen, now)
            v.fs.sync_dirs()
            v.fs.publish(tmp, fmt.ROOT_FILE, replace=True)
            v.fs.sync_dirs()
            report.repaired.append("root pointer rebuilt from top folder %s (generation %d)" % (obj_id.hex(), gen))
            return True
    return False


def fsck(path, password=None, *, recovery_key=None, deep=True, repair=False, observer=None):
    """Check (and with repair=True fix what is safe). Returns an FsckReport; raises only for a wrong password or a busy vault."""
    report = FsckReport()
    try:                                                      # the headers as they are, before opening for writing repairs them
        found, errs = Vault(path, readonly=True)._read_headers()
    except FormatError as e:
        report.add(ERROR, "header", fmt.HEADER_FILE, str(e))
        found, errs = [], []
    for e in errs:
        report.add(WARNING, "header-copy", "header", e)
    if len(found) == 2 and found[0][1].raw != found[1][1].raw:
        report.add(WARNING, "header-copy", "header", "the two header copies differ")
    v = Vault.open(path, password, recovery_key=recovery_key, readonly=not repair, observer=observer, auto_gc=False, _no_root=True)
    try:
        if repair and any(p.code == "header-copy" for p in report.problems):
            report.problems = [p for p in report.problems if p.code != "header-copy"]
            report.repaired.append("header copies made identical")
        # root pointer
        root_ok = True
        try:
            v._load_root()
        except (IntegrityError, FormatError, OSError) as e:
            root_ok = False
            report.add(ERROR, "root", fmt.ROOT_FILE, "%s" % e)
            if repair and _rebuild_root(v, report):
                v._load_root()
                root_ok = True
                report.problems = [p for p in report.problems if p.code != "root"]
        if root_ok:
            report.generation = v.generation
            reached, complete = _scan(v, v.root_id, deep, report)
            objs = _list_objects(v.fs, report)
            orphans = [oid for oid in objs if oid not in reached]
            for oid in orphans:
                report.add(WARNING, "orphan", objs[oid], "nothing points to this object (left by an interrupted change)")
            tmp_left = [n for n in v.fs.listdir(fmt.TMP_DIR) if "tmp/" + n != fmt.OPEN_MARKER]
            for n in tmp_left:
                report.add(INFO, "tmp-file", "tmp/" + n, "temporary file left behind")
            if repair:
                if complete and report.ok:
                    for oid in orphans:
                        v.fs.unlink(objs[oid])
                        report.repaired.append("removed orphan %s" % objs[oid])
                    report.problems = [p for p in report.problems if p.code != "orphan"]
                elif orphans:
                    report.add(INFO, "orphans-kept", "d", "orphans were kept because the tree has errors (they may be part of it)")
                for n in tmp_left:
                    v.fs.unlink("tmp/" + n)
                report.problems = [p for p in report.problems if p.code != "tmp-file"]
                if tmp_left:
                    report.repaired.append("removed %d temporary file(s)" % len(tmp_left))
                v.fs.sync_dirs()
        return report
    finally:
        v.close()
