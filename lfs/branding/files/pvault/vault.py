"""The vault: folders and files stored as encrypted objects, changed only by atomic commits.

A change writes new objects (the new file, and a new copy of every folder on the way up to the top), then replaces one small
pointer file (`root`) in a single rename. Until that rename is durable the vault is exactly the old state; afterwards exactly the
new one. See FORMAT.md for the byte layouts and DESIGN.md for what is and is not protected.
"""
import contextlib
import errno
import fcntl
import hashlib
import os
import re
import shutil
import threading
import time
import weakref
from collections import namedtuple

from . import crypto
from . import format as fmt
from . import keys as K
from . import objects as O
from .errors import (FormatError, IntegrityError, PVaultError, ReadOnlyError, VaultBusyError, VaultClosedError, VaultOSError,
                     WrongPasswordError, eexist, einval, eisdir, enoent, enotdir, enotempty)
from .fs import HostFS

_now_ns = time.time_ns                       # tests replace this to get byte-for-byte reproducible vaults
MAX_DEPTH = 1024
PLACEHOLDER_ID = b"\0" * fmt.ID_LEN          # the id of a folder that has not been written yet (never reaches the disk)
DEFAULT_FILE_MODE = 0o600
DEFAULT_DIR_MODE = 0o700
_BUCKET = re.compile(r"^[0-9a-f]{2}$")
_OBJNAME = re.compile(r"^[0-9a-f]{30}$")


class Stat(namedtuple("Stat", "kind size mtime_ns mode id")):
    __slots__ = ()

    @property
    def is_dir(self):
        return self.kind == fmt.KIND_DIR

    @property
    def is_file(self):
        return self.kind == fmt.KIND_FILE


DirEntry = namedtuple("DirEntry", "name stat")
GcReport = namedtuple("GcReport", "removed_objects kept_objects removed_tmp strays")


def _to_bytes(path):
    return path.encode("utf-8", "surrogateescape") if isinstance(path, str) else bytes(path)


def _show(parts):
    return "/" + "/".join(p.decode("utf-8", "replace") for p in parts)


def _name_str(name):
    return name.decode("utf-8", "surrogateescape")


def split_path(path):
    """'/a/b/c' -> [b'a', b'b', b'c']. Empty parts are ignored; '.' and '..' and illegal names raise VaultOSError."""
    parts = [p for p in _to_bytes(path).split(b"/") if p]
    if len(parts) > MAX_DEPTH:
        raise VaultOSError(errno.ENAMETOOLONG, "path is too deep")
    for p in parts:
        if p in (b".", b".."):
            raise einval("'.' and '..' are not allowed in vault paths")
        why = fmt.name_problem(p)
        if why:
            raise VaultOSError(errno.ENAMETOOLONG if len(p) > fmt.MAX_NAME_LEN else errno.EINVAL, why)
    return parts


class _Node:
    """A folder in memory. `id` is the object it was read from (None: never written); `dirty` means it has to be rewritten."""
    __slots__ = ("id", "entries", "children", "parent", "name", "dirty")

    def __init__(self, obj_id, entries, parent, name, dirty=False):
        self.id, self.entries, self.parent, self.name, self.dirty = obj_id, entries, parent, name, dirty
        self.children = {}


class FileWriter:
    """Streams a new file into the vault. The file appears, and is committed, at close(); abort() or an exception leaves no trace."""

    def __init__(self, vault, parts, mode, mtime_ns, overwrite):
        self._v, self._parts, self._mode, self._mtime, self._overwrite = vault, parts, mode, mtime_ns, overwrite
        self.closed = False
        self._w = O.ObjectWriter(vault.fs, vault.keys, vault.chunk_log2, fmt.OBJ_FILE)

    def write(self, data):
        if self.closed:
            raise ValueError("the file is already closed")
        self._w.write(data)
        return len(data)

    def close(self):
        if self.closed:
            return
        self.closed = True
        v = self._v
        try:
            with v._mut():
                obj_id, size = self._w.finish()
                v._new_objects.add(obj_id)
                try:
                    v._attach_file(self._parts, obj_id, size, self._mode, self._mtime, self._overwrite)
                except BaseException:
                    v._drop_new(obj_id)
                    raise
        except BaseException:
            self._w.abort()
            raise

    def abort(self):
        if not self.closed:
            self.closed = True
            self._w.abort()

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if et is not None:
            self.abort()
        else:
            self.close()
        return False


class StagedWriter:
    """Streams the content of one file into an object that is not in the tree yet (see Vault.staged_writer)."""

    def __init__(self, vault):
        self._v = vault
        self._w = O.ObjectWriter(vault.fs, vault.keys, vault.chunk_log2, fmt.OBJ_FILE)
        self.closed = False

    @property
    def size(self):
        return self._w.size

    def write(self, data):
        if self.closed:
            raise ValueError("the writer is already finished")
        self._w.write(data)
        return len(data)

    def finish(self):
        """Seal and publish the object. Returns (object id, size). The object is staged until attach_object() or discard_object()."""
        if self.closed:
            raise ValueError("the writer is already finished")
        self.closed = True
        v = self._v
        try:
            with v._lock:
                v._check_writable()
                obj_id, size = self._w.finish()
                v._staged[obj_id] = size
        except BaseException:
            self._w.abort()
            raise
        return obj_id, size

    def abort(self):
        if not self.closed:
            self.closed = True
            self._w.abort()

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        self.abort()
        return False


def _file_digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.digest()


def _fsync_dir(path):
    """Make the entries of a folder durable (best effort: some file systems refuse to fsync a folder)."""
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


class Vault:
    """An open, unlocked vault. Use Vault.create() or Vault.open(); close() it (or use `with`) to lock it again."""

    def __init__(self, path, readonly=False, observer=None, state_dir=None):
        self.path = os.path.abspath(path)
        self.readonly = readonly
        self.fs = HostFS(self.path, observer)
        self.state_dir = state_dir
        self.warnings = []
        self.new_recovery_key = None          # set by create(recovery=True): shown once, never stored
        self.keys = None
        self.vault_id = None
        self.chunk_log2 = None
        self.root_id = None
        self.generation = 0
        self._commit_ns = 0
        self._header = None
        self._root = None
        self._lock_fd = None
        self._lock = threading.RLock()
        self._closed = False
        self._poisoned = False
        self._txn = 0
        self._modified = False
        self._new_objects = set()
        self._staged = {}                                       # object id -> size: finished objects that are not in the tree yet
        self._garbage = set()
        self._snap_holds = 0                                    # running snapshots: old objects must stay until they are done
        self._snap_lock = threading.Lock()                      # held by snapshot_to for its whole run; close() waits for it
        self._held_garbage = set()
        self._readers = weakref.WeakSet()
        self._marker = False
        self._max_kdf_kib = 1 << 40

    # ================================================================================================================
    # creating and opening
    # ================================================================================================================
    @classmethod
    def create(cls, path, password, *, kdf=None, weak_kdf=False, chunk_log2=fmt.CHUNK_LOG2_DEFAULT, recovery=False,
               observer=None, state_dir=None):
        """Make a new vault in an empty (or not yet existing) folder and return it, open for writing.

        `kdf` is a keys.KdfParams; costs below keys.MIN_KDF need weak_kdf=True (tests use that; real vaults should not).
        With recovery=True a recovery key is made and left in `.new_recovery_key`; it is shown once and never stored.
        """
        kdf = kdf or K.suggest_kdf()
        K.check_kdf(kdf, weak_kdf)
        if not fmt.CHUNK_LOG2_MIN <= chunk_log2 <= fmt.CHUNK_LOG2_MAX:
            raise ValueError("chunk size out of range")
        path = os.path.abspath(path)
        os.makedirs(path, mode=0o700, exist_ok=True)
        if os.listdir(path):
            raise eexist(path)
        self = cls(path, False, observer, state_dir)
        try:
            self._acquire_lock()
            mk = crypto.random_bytes(fmt.KEY_LEN)
            self.vault_id = crypto.random_bytes(fmt.ID_LEN)
            self.chunk_log2 = chunk_log2
            self.keys = K.KeyRing(mk, self.vault_id)
            slots = [K.make_password_slot(mk, password, kdf, self.vault_id, chunk_log2)]
            if recovery:
                rk = K.new_recovery_key()
                slots.append(K.make_recovery_slot(mk, rk, self.vault_id, chunk_log2))
                self.new_recovery_key = K.format_recovery_key(rk)
            self.fs.mkdir("d")
            self.fs.mkdir("tmp")
            now = _now_ns()
            root_id = self._write_object(fmt.OBJ_DIR, fmt.encode_dir([], 1, True))
            self.fs.sync_dirs()
            t = O.prepare_root(self.fs, self.keys, root_id, 1, now)
            self.fs.publish(t, fmt.ROOT_FILE, replace=True)
            self.fs.sync_dirs()
            self._write_header(slots)                      # last: a folder without pvault.hdr is not a vault yet
            self.root_id, self.generation, self._commit_ns = root_id, 1, now
            self._root = _Node(root_id, {}, None, b"")
            self._start_session()
            self._note_generation()
        except BaseException:
            self._abandon_creation()
            raise
        return self

    def _abandon_creation(self):
        """A failed create() removes what it made (the folder was empty before)."""
        try:
            self._release_lock()
            for name in (fmt.HEADER_FILE, fmt.HEADER_BACKUP, fmt.ROOT_FILE, fmt.LOCK_FILE):
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(self.path, name))
            for sub in (fmt.TMP_DIR, fmt.OBJECT_DIR):
                base = os.path.join(self.path, sub)
                if os.path.isdir(base) and not os.path.islink(base):
                    for dp, dns, fns in os.walk(base, topdown=False):
                        for fn in fns:
                            os.unlink(os.path.join(dp, fn))
                        for dn in dns:
                            os.rmdir(os.path.join(dp, dn))
                    os.rmdir(base)
        except OSError:
            pass
        finally:
            self._wipe()

    @classmethod
    def open(cls, path, password=None, *, recovery_key=None, readonly=False, observer=None, state_dir=None, auto_gc=True,
             max_kdf_memory_kib=None, _no_root=False):
        """Open and unlock an existing vault with its password, or with its recovery key (text as shown at creation).

        A vault that asks for more key-derivation memory than `max_kdf_memory_kib` (default: three quarters of this computer's RAM) is refused
        before anything is allocated, so a hostile folder cannot make the machine run out of memory.
        _no_root is for fsck only: unlock without loading the root pointer, so a damaged one can be examined and rebuilt.
        """
        if password is None and recovery_key is None:
            raise ValueError("a password or a recovery key is needed")
        self = cls(path, readonly, observer, state_dir)
        self._max_kdf_kib = max_kdf_memory_kib if max_kdf_memory_kib is not None else K.mem_total_kib() * 3 // 4
        try:
            self._acquire_lock()
            found, errs = self._unlock(password, recovery_key)
            if not _no_root:
                self._load_root()
            if not readonly:
                self._heal_header(found)
                unclean = self.fs.exists(fmt.OPEN_MARKER)
                self.fs.clean_tmp()
                self._start_session()
                if unclean and auto_gc and not _no_root:
                    self.warnings.append("the vault was not closed properly last time; unreferenced objects were removed")
                    self.gc()
            if not _no_root:
                self._check_generation()
        except BaseException:
            self._release_lock()
            self._wipe()
            raise
        return self

    def _acquire_lock(self):
        flag = fcntl.LOCK_SH if self.readonly else fcntl.LOCK_EX
        p = self.fs.abspath(fmt.LOCK_FILE)
        try:
            fd = os.open(p, (os.O_RDONLY if self.readonly else os.O_RDWR | os.O_CREAT) | getattr(os, "O_CLOEXEC", 0)
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except FileNotFoundError:
            if not self.readonly:
                raise
            try:
                fd = os.open(p, os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0), 0o600)
            except OSError:
                self.warnings.append("the vault folder is read-only and has no lock file: it is not protected against a writer")
                return
        try:
            fcntl.flock(fd, flag | fcntl.LOCK_NB)
        except OSError as e:
            os.close(fd)
            if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                raise VaultBusyError("the vault is in use by another process") from None
            raise
        self._lock_fd = fd

    def _release_lock(self):
        if self._lock_fd is not None:
            fd, self._lock_fd = self._lock_fd, None
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _start_session(self):
        """Writer only: remember that this session has not ended cleanly yet (the marker is removed again by close())."""
        self.fs.touch(fmt.OPEN_MARKER)
        self._marker = True

    # ---- header and keys ----
    def _read_headers(self):
        found, errs = [], []
        for name in (fmt.HEADER_FILE, fmt.HEADER_BACKUP):
            try:
                found.append((name, fmt.parse_header(self.fs.read(name, 4096))))
            except FileNotFoundError:
                errs.append("%s: missing" % name)
            except FormatError as e:
                errs.append("%s: %s" % (name, e))
        if not found:
            raise FormatError("not a pvault (%s)" % "; ".join(errs))
        found.sort(key=lambda c: -c[1].hdr_gen)           # newest first; the primary stays first on a tie
        return found, errs

    def _unlock(self, password, recovery_key):
        found, errs = self._read_headers()
        rk = None
        if recovery_key is not None:
            try:
                rk = K.parse_recovery_key(recovery_key) if isinstance(recovery_key, str) else bytes(recovery_key)
            except ValueError as e:
                raise WrongPasswordError(str(e)) from None
        keks, mac_failed, too_big = {}, False, 0
        for name, h in found:
            for slot in h.slots:
                if password is not None and slot.type == fmt.SLOT_PASSWORD:
                    if slot.m_kib > self._max_kdf_kib:
                        too_big = slot.m_kib
                        continue
                    ck = (slot.salt, slot.m_kib, slot.t, slot.p)
                    if ck not in keks:
                        keks[ck] = K.password_kek(password, slot)
                    kek = keks[ck]
                elif rk is not None and slot.type == fmt.SLOT_RECOVERY:
                    kek = K.recovery_kek(rk, slot.salt)
                else:
                    continue
                mk = K.unwrap(slot, kek, h.vault_id, h.chunk_log2)
                if mk is None:
                    continue
                ring = K.KeyRing(mk, h.vault_id)
                if not crypto.constant_time_equal(ring.header_mac(fmt.header_body(h.raw)), h.mac):
                    mac_failed = True
                    continue
                self.keys, self._header = ring, h
                self.vault_id, self.chunk_log2 = h.vault_id, h.chunk_log2
                return found, errs
        if mac_failed:
            raise IntegrityError("the vault header was modified")
        if too_big:
            raise FormatError("this vault asks for %d MiB of memory to check a password, more than this computer allows (%d MiB)"
                              % (too_big // 1024, self._max_kdf_kib // 1024))
        raise WrongPasswordError("wrong password or recovery key (or the vault header is damaged)")

    def _heal_header(self, found):
        """Make both header files agree. A newer, authentic header (left by an interrupted password change) wins."""
        best = self._header
        for name, h in found:
            if h is self._header:
                continue
            ok = crypto.constant_time_equal(self.keys.header_mac(fmt.header_body(h.raw)), h.mac)
            if ok and h.hdr_gen > best.hdr_gen:
                best = h
                self.warnings.append("an interrupted password or key change was completed")
        have = {name: h.raw for name, h in found}
        for name in (fmt.HEADER_BACKUP, fmt.HEADER_FILE):
            if have.get(name) != best.raw:
                self.fs.write_atomic(name, best.raw)
        self._header = best

    def _write_header(self, slots):
        gen = self._header.hdr_gen + 1 if self._header else 1
        body = fmt.encode_fixed(self.vault_id, self.chunk_log2, len(slots), gen) + b"".join(fmt.encode_slot(s) for s in slots)
        raw = body + self.keys.header_mac(body)
        self.fs.write_atomic(fmt.HEADER_BACKUP, raw)           # the backup first: a crash in between leaves two valid headers
        self.fs.write_atomic(fmt.HEADER_FILE, raw)
        self._header = fmt.parse_header(raw)

    def _load_root(self):
        root_id, gen, commit_ns = O.read_root(self.fs, self.keys)
        g, is_root, entries = self._read_dir_object(root_id)
        if not is_root or g != gen:
            raise IntegrityError("the root pointer and the top folder do not belong together")
        self.root_id, self.generation, self._commit_ns = root_id, gen, commit_ns
        self._root = _Node(root_id, {e.name: e for e in entries}, None, b"")

    # ---- rollback hint: the highest generation this computer has seen ----
    def _state_file(self):
        return os.path.join(self.state_dir, self.vault_id.hex() + ".gen") if self.state_dir else None

    def _check_generation(self):
        p = self._state_file()
        if not p:
            return
        try:
            with open(p) as f:
                seen = int(f.read().strip())
        except (OSError, ValueError):
            seen = 0
        if self.generation < seen:
            self.warnings.append("the vault is older than the last time it was opened here (generation %d, seen %d): "
                                 "it may have been restored from an old copy" % (self.generation, seen))
        elif not self.readonly:
            self._note_generation()

    def _note_generation(self):
        p = self._state_file()
        if not p:
            return
        try:
            os.makedirs(self.state_dir, mode=0o700, exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w") as f:
                f.write("%d\n" % self.generation)
            os.replace(tmp, p)
        except OSError:
            pass

    # ================================================================================================================
    # state checks, transactions, commit
    # ================================================================================================================
    def _check_open(self):
        if self._closed:
            raise VaultClosedError("the vault is closed")
        if self._poisoned:
            raise PVaultError("a commit failed half-way; close the vault and open it again")

    def _check_writable(self):
        self._check_open()
        if self.readonly:
            raise ReadOnlyError("the vault was opened read-only")

    def _require_clean(self):
        if self._txn or self._modified:
            raise PVaultError("this needs a vault without uncommitted changes")

    @contextlib.contextmanager
    def _mut(self):
        """Wraps one change: checks, then commits at the end (unless inside transaction()) or rolls back on any error."""
        with self._lock:
            self._check_writable()
            try:
                yield
            except BaseException:
                if self._txn == 0:
                    self._rollback()
                raise
            else:
                if self._txn == 0:
                    self._commit()

    @contextlib.contextmanager
    def transaction(self):
        """Group changes into one commit. An exception rolls all of them back; nothing is visible on disk before the end."""
        with self._lock:
            self._check_writable()
            self._txn += 1
            try:
                yield self
            except BaseException:
                self._txn -= 1
                if self._txn == 0:
                    self._rollback()
                raise
            else:
                self._txn -= 1
                if self._txn == 0:
                    self._commit()

    def _touch(self, node):
        self._modified = True
        while node is not None and not node.dirty:
            node.dirty = True
            node = node.parent

    def _write_object(self, otype, data):
        w = O.ObjectWriter(self.fs, self.keys, self.chunk_log2, otype)
        try:
            w.write(data)
            obj_id, _ = w.finish()
        except BaseException:
            w.abort()
            raise
        return obj_id

    def _drop_new(self, obj_id):
        self._new_objects.discard(obj_id)
        with contextlib.suppress(OSError):
            self.fs.unlink(fmt.object_rel(obj_id))

    def _rollback(self):
        """Forget every uncommitted change: delete the new objects, reload the committed tree."""
        for obj_id in list(self._new_objects):
            with contextlib.suppress(OSError):
                self.fs.unlink(fmt.object_rel(obj_id))
        self._new_objects.clear()
        self._garbage.clear()
        was = self._modified
        self._modified = False
        if was:
            self._load_root()

    def _commit(self):
        if not self._modified:
            return
        now = _now_ns()
        gen = self.generation + 1
        try:
            order, stack = [], [self._root]
            while stack:
                n = stack.pop()
                order.append(n)
                stack.extend(c for c in n.children.values() if c.dirty)
            new_root = None
            for n in reversed(order):                         # every folder after all the folders below it
                new_id = self._write_object(fmt.OBJ_DIR, fmt.encode_dir(n.entries.values(), gen, n.parent is None))
                self._new_objects.add(new_id)
                if n.id is not None:
                    self._garbage.add(n.id)
                n.id, n.dirty = new_id, False
                if n.parent is None:
                    new_root = new_id
                else:
                    p = n.parent
                    p.entries[n.name] = p.entries[n.name]._replace(id=new_id, mtime_ns=now)
            self.fs.sync_dirs()                               # barrier 1: the new objects are durable before anything points to them
            tmp = O.prepare_root(self.fs, self.keys, new_root, gen, now)
        except BaseException:
            self._rollback_failed_commit()
            raise
        try:
            self.fs.publish(tmp, fmt.ROOT_FILE, replace=True)
            self.fs.sync_dirs()                               # barrier 2: from here on the new state is the vault
        except BaseException:
            self._poisoned = True                             # the rename may or may not have happened: reopen to find out
            raise
        self.root_id, self.generation, self._commit_ns = new_root, gen, now
        self._modified = False
        self._new_objects.clear()
        if self._snap_holds:
            self._held_garbage |= self._garbage               # a snapshot still reads the old state: they go when it is finished
        else:
            for obj_id in self._garbage:                      # only now is the old state expendable
                with contextlib.suppress(OSError):
                    self.fs.unlink(fmt.object_rel(obj_id))
        self._garbage.clear()
        self._note_generation()

    def _rollback_failed_commit(self):
        for obj_id in list(self._new_objects):
            with contextlib.suppress(OSError):
                self.fs.unlink(fmt.object_rel(obj_id))
        self._new_objects.clear()
        self._garbage.clear()
        self._modified = False
        try:
            self._load_root()
        except BaseException:
            self._poisoned = True

    # ================================================================================================================
    # reading the tree
    # ================================================================================================================
    def _read_dir_object(self, obj_id):
        try:
            with O.ObjectReader(self.fs, self.keys, obj_id, self.chunk_log2, fmt.OBJ_DIR) as r:
                body = b"".join(r.iter_chunks())
        except FileNotFoundError:
            raise IntegrityError("folder object %s is missing" % obj_id.hex()) from None
        return fmt.decode_dir(body)

    def _child(self, node, name):
        ch = node.children.get(name)
        if ch is None:
            e = node.entries[name]
            _, is_root, entries = self._read_dir_object(e.id)
            if is_root:
                raise IntegrityError("a subfolder is marked as the top folder")
            ch = _Node(e.id, {x.name: x for x in entries}, node, name)
            node.children[name] = ch
        return ch

    def _dir_node(self, parts):
        node = self._root
        for i, name in enumerate(parts):
            e = node.entries.get(name)
            if e is None:
                raise enoent(_show(parts[:i + 1]))
            if e.kind != fmt.KIND_DIR:
                raise enotdir(_show(parts[:i + 1]))
            node = self._child(node, name)
        return node

    def _lookup(self, parts):
        """(folder node holding the last part, its name, its entry or None). `parts` must not be empty."""
        parent = self._dir_node(parts[:-1])
        return parent, parts[-1], parent.entries.get(parts[-1])

    def _stat_of(self, e):
        return Stat(e.kind, e.size, e.mtime_ns, e.mode, e.id)

    def stat(self, path):
        with self._lock:
            self._check_open()
            parts = split_path(path)
            if not parts:
                return Stat(fmt.KIND_DIR, 0, self._commit_ns, DEFAULT_DIR_MODE, self.root_id)
            _, _, e = self._lookup(parts)
            if e is None:
                raise enoent(_show(parts))
            return self._stat_of(e)

    def exists(self, path):
        try:
            self.stat(path)
            return True
        except VaultOSError as e:
            if e.errno in (errno.ENOENT, errno.ENOTDIR):
                return False
            raise

    def isdir(self, path):
        try:
            return self.stat(path).is_dir
        except VaultOSError:
            return False

    def isfile(self, path):
        try:
            return self.stat(path).is_file
        except VaultOSError:
            return False

    def listdir(self, path="/"):
        with self._lock:
            self._check_open()
            parts = split_path(path)
            if parts:
                _, _, e = self._lookup(parts)
                if e is None:
                    raise enoent(_show(parts))
                if e.kind != fmt.KIND_DIR:
                    raise enotdir(_show(parts))
            return [_name_str(n) for n in sorted(self._dir_node(parts).entries)]

    def scandir(self, path="/"):
        with self._lock:
            self._check_open()
            parts = split_path(path)
            node = self._dir_node(parts)
            return [DirEntry(_name_str(n), self._stat_of(node.entries[n])) for n in sorted(node.entries)]

    def walk(self, path="/"):
        """Like os.walk, top-down: yields (folder path, [subfolder names], [file names])."""
        stack = [split_path(path)]
        while stack:
            cur = stack.pop()
            with self._lock:
                self._check_open()
                node = self._dir_node(cur)
                names = sorted(node.entries)
                dirs = [n for n in names if node.entries[n].kind == fmt.KIND_DIR]
                files = [n for n in names if node.entries[n].kind == fmt.KIND_FILE]
            yield _show(cur), [_name_str(d) for d in dirs], [_name_str(f) for f in files]
            for d in reversed(dirs):
                stack.append(cur + [d])

    def open_read(self, path):
        """A file-like, seekable reader (also has read_at(offset, n) and size). Every chunk is verified before it is returned."""
        with self._lock:
            self._check_open()
            parts = split_path(path)
            if not parts:
                raise eisdir("/")
            _, _, e = self._lookup(parts)
            if e is None:
                raise enoent(_show(parts))
            if e.kind != fmt.KIND_FILE:
                raise eisdir(_show(parts))
            try:
                r = O.ObjectReader(self.fs, self.keys, e.id, self.chunk_log2, fmt.OBJ_FILE)
            except FileNotFoundError:
                raise IntegrityError("file object %s is missing" % e.id.hex()) from None
            if r.size != e.size:
                r.close()
                raise IntegrityError("the size in the folder does not match the file object")
            self._readers.add(r)
            return r

    def read_file(self, path, limit=None):
        with self.open_read(path) as r:
            if limit is not None and r.size > limit:
                raise VaultOSError(errno.EFBIG, "file is larger than the limit", path)
            return r.read()

    def iter_entries(self):
        """Every entry of the *committed* tree, read from disk: yields (path parts tuple, Entry). Detects folder loops."""
        with self._lock:
            self._check_open()
            seen = {self.root_id}
            stack = [((), self.root_id)]
        while stack:
            parts, dir_id = stack.pop()
            _, _, entries = self._read_dir_object(dir_id)
            for e in entries:
                p = parts + (e.name,)
                yield p, e
                if e.kind == fmt.KIND_DIR:
                    if e.id in seen:
                        raise IntegrityError("a folder is referenced twice (loop or sharing)")
                    seen.add(e.id)
                    stack.append((p, e.id))

    # ================================================================================================================
    # changing the tree
    # ================================================================================================================
    def _attach_file(self, parts, obj_id, size, mode, mtime_ns, overwrite):
        if not parts:
            raise eisdir("/")
        parent, name, old = self._lookup(parts)
        if old is not None:
            if old.kind == fmt.KIND_DIR:
                raise eisdir(_show(parts))
            if not overwrite:
                raise eexist(_show(parts))
            self._garbage.add(old.id)
        parent.entries[name] = fmt.Entry(name, fmt.KIND_FILE, obj_id, size, _now_ns() if mtime_ns is None else mtime_ns,
                                         DEFAULT_FILE_MODE if mode is None else mode)
        self._touch(parent)

    def create_writer(self, path, *, mode=None, mtime_ns=None, overwrite=True):
        """A FileWriter for `path` (use it as a context manager). The parent folder must exist."""
        with self._lock:
            self._check_writable()
            parts = split_path(path)
            if not parts:
                raise eisdir("/")
            _, _, old = self._lookup(parts)
            if old is not None and (old.kind == fmt.KIND_DIR or not overwrite):
                raise eisdir(_show(parts)) if old.kind == fmt.KIND_DIR else eexist(_show(parts))
            if mode is not None and not 0 <= mode <= fmt.MAX_MODE:
                raise einval("bad mode")
            return FileWriter(self, parts, mode, mtime_ns, overwrite)

    def write_file(self, path, data, *, mode=None, mtime_ns=None, overwrite=True):
        with self.create_writer(path, mode=mode, mtime_ns=mtime_ns, overwrite=overwrite) as w:
            w.write(data)

    def put_stream(self, path, fileobj, *, mode=None, mtime_ns=None, overwrite=True, block=1 << 20):
        """Copy a binary file object into the vault. Returns the number of bytes."""
        total = 0
        with self.create_writer(path, mode=mode, mtime_ns=mtime_ns, overwrite=overwrite) as w:
            while True:
                b = fileobj.read(block)
                if not b:
                    break
                w.write(b)
                total += len(b)
        return total

    # ---- file objects built outside the tree (the FUSE adapter keeps the content of open files in them) ----
    def staged_writer(self):
        """A StagedWriter: streams the content of a file into a new object that is not in the tree yet. Its finish() returns (id, size);
        the object then belongs to this vault in the 'staged' state: attach_object() puts it into the tree, discard_object() removes
        it, close() removes what is left, and after a crash the next gc() does."""
        with self._lock:
            self._check_writable()
            return StagedWriter(self)

    def open_object(self, obj_id):
        """A reader (seekable, with read_at and size) for a file object by id, staged or in the tree. Raises IntegrityError if there is none."""
        with self._lock:
            self._check_open()
            try:
                r = O.ObjectReader(self.fs, self.keys, obj_id, self.chunk_log2, fmt.OBJ_FILE)
            except FileNotFoundError:
                raise IntegrityError("file object %s is missing" % obj_id.hex()) from None
            self._readers.add(r)
            return r

    def attach_object(self, path, obj_id, *, mode=None, mtime_ns=None, overwrite=True):
        """Make a staged object the content of the file `path` (replacing a file that is there): one commit, like write_file.

        On success the object is part of the tree. On any error it stays staged: the caller can try again or discard_object() it."""
        with self._mut():
            size = self._staged.get(obj_id)
            if size is None:
                raise PVaultError("not a staged object, or it was attached or discarded already")
            if mode is not None and not 0 <= mode <= fmt.MAX_MODE:
                raise einval("bad mode")
            self._attach_file(split_path(path), obj_id, size, mode, mtime_ns, overwrite)
            if self._txn:                                      # inside transaction(): a rollback must remove the object again
                self._new_objects.add(obj_id)
                del self._staged[obj_id]
        self._staged.pop(obj_id, None)                         # outside a transaction the commit has happened by now

    def discard_object(self, obj_id):
        """Remove a staged object that is not wanted any more. Unknown ids (and ones in the tree) are ignored."""
        with self._lock:
            if obj_id in self._staged:
                del self._staged[obj_id]
                with contextlib.suppress(OSError):
                    self.fs.unlink(fmt.object_rel(obj_id))

    def mkdir(self, path, *, parents=False, mode=None, exist_ok=False):
        with self._mut():
            parts = split_path(path)
            if not parts:
                if exist_ok or parents:
                    return
                raise eexist("/")
            if mode is not None and not 0 <= mode <= fmt.MAX_MODE:
                raise einval("bad mode")
            node = self._root
            for i, name in enumerate(parts):
                e = node.entries.get(name)
                last = i == len(parts) - 1
                if e is not None:
                    if e.kind != fmt.KIND_DIR:
                        raise eexist(_show(parts[:i + 1])) if last else enotdir(_show(parts[:i + 1]))
                    if last and not (exist_ok or parents):
                        raise eexist(_show(parts))
                    node = self._child(node, name)
                    continue
                if not last and not parents:
                    raise enoent(_show(parts[:i + 1]))
                node.entries[name] = fmt.Entry(name, fmt.KIND_DIR, PLACEHOLDER_ID, 0, _now_ns(),
                                               DEFAULT_DIR_MODE if mode is None else mode)
                ch = _Node(None, {}, node, name, dirty=True)
                node.children[name] = ch
                self._touch(node)
                node = ch

    def unlink(self, path):
        with self._mut():
            parts = split_path(path)
            if not parts:
                raise eisdir("/")
            parent, name, e = self._lookup(parts)
            if e is None:
                raise enoent(_show(parts))
            if e.kind == fmt.KIND_DIR:
                raise eisdir(_show(parts))
            del parent.entries[name]
            self._garbage.add(e.id)
            self._touch(parent)

    def rmdir(self, path):
        with self._mut():
            parts = split_path(path)
            if not parts:
                raise einval("cannot remove the top folder")
            parent, name, e = self._lookup(parts)
            if e is None:
                raise enoent(_show(parts))
            if e.kind != fmt.KIND_DIR:
                raise enotdir(_show(parts))
            ch = self._child(parent, name)
            if ch.entries:
                raise enotempty(_show(parts))
            del parent.entries[name]
            del parent.children[name]
            if ch.id is not None:
                self._garbage.add(ch.id)
            self._touch(parent)

    def rmtree(self, path):
        """Remove a folder and everything in it (one commit). Files are never removed by this: use unlink() for a file."""
        with self._mut():
            parts = split_path(path)
            if not parts:
                raise einval("cannot remove the top folder")
            parent, name, e = self._lookup(parts)
            if e is None:
                raise enoent(_show(parts))
            if e.kind != fmt.KIND_DIR:
                raise enotdir(_show(parts))
            stack = [self._child(parent, name)]
            while stack:
                node = stack.pop()
                if node.id is not None:
                    self._garbage.add(node.id)
                for ename, ent in node.entries.items():
                    if ent.kind == fmt.KIND_DIR:
                        stack.append(self._child(node, ename))
                    else:
                        self._garbage.add(ent.id)
            del parent.entries[name]
            parent.children.pop(name, None)
            self._touch(parent)

    def rename(self, src, dst):
        """Move or rename a file or folder (POSIX rules: a file replaces a file, a folder replaces only an empty folder)."""
        with self._mut():
            sp, dp = split_path(src), split_path(dst)
            if not sp or not dp:
                raise einval("cannot move the top folder")
            sparent, sname, se = self._lookup(sp)
            if se is None:
                raise enoent(_show(sp))
            dparent, dname, de = self._lookup(dp)
            if sparent is dparent and sname == dname:
                return
            if se.kind == fmt.KIND_DIR and len(dp) > len(sp) and dp[:len(sp)] == sp:
                raise einval("cannot move a folder into itself", _show(dp))
            if len(sp) > len(dp) and sp[:len(dp)] == dp:
                raise enotempty(_show(dp))                      # the target is a folder that contains the source (Linux says ENOTEMPTY)
            moved = None
            if se.kind == fmt.KIND_DIR:
                moved = self._child(sparent, sname)
            if de is not None:
                if se.kind == fmt.KIND_FILE and de.kind == fmt.KIND_DIR:
                    raise eisdir(_show(dp))
                if se.kind == fmt.KIND_DIR and de.kind == fmt.KIND_FILE:
                    raise enotdir(_show(dp))
                if de.kind == fmt.KIND_DIR:
                    victim = self._child(dparent, dname)
                    if victim.entries:
                        raise enotempty(_show(dp))
                    dparent.children.pop(dname, None)
                    if victim.id is not None:
                        self._garbage.add(victim.id)
                else:
                    self._garbage.add(de.id)
            del sparent.entries[sname]
            sparent.children.pop(sname, None)
            dparent.entries[dname] = se._replace(name=dname)
            if moved is not None:
                moved.parent, moved.name = dparent, dname
                dparent.children[dname] = moved
            self._touch(sparent)
            self._touch(dparent)

    def set_attr(self, path, *, mode=None, mtime_ns=None):
        with self._mut():
            parts = split_path(path)
            if not parts:
                raise einval("the top folder has no attributes")
            parent, name, e = self._lookup(parts)
            if e is None:
                raise enoent(_show(parts))
            if mode is not None and not 0 <= mode <= fmt.MAX_MODE:
                raise einval("bad mode")
            parent.entries[name] = e._replace(mode=e.mode if mode is None else mode, mtime_ns=e.mtime_ns if mtime_ns is None else mtime_ns)
            self._touch(parent)

    # ================================================================================================================
    # keys: password, recovery key
    # ================================================================================================================
    @property
    def has_recovery(self):
        return any(s.type == fmt.SLOT_RECOVERY for s in self._header.slots)

    def change_password(self, new_password, *, kdf=None, weak_kdf=False):
        """Re-wrap the master key under a new password. The data is not touched (and the master key stays the same)."""
        with self._lock:
            self._check_writable()
            self._require_clean()
            kdf = kdf or K.suggest_kdf()
            K.check_kdf(kdf, weak_kdf)
            slot = K.make_password_slot(self.keys.master_key, new_password, kdf, self.vault_id, self.chunk_log2)
            slots = list(self._header.slots)
            for i, s in enumerate(slots):
                if s.type == fmt.SLOT_PASSWORD:
                    slots[i] = slot
                    break
            else:
                slots.append(slot)
            self._write_header(slots)

    def add_recovery(self):
        """Make (or replace) the recovery key. Returns its text; it is not stored anywhere."""
        with self._lock:
            self._check_writable()
            self._require_clean()
            rk = K.new_recovery_key()
            slot = K.make_recovery_slot(self.keys.master_key, rk, self.vault_id, self.chunk_log2)
            slots = [s for s in self._header.slots if s.type != fmt.SLOT_RECOVERY]
            if len(slots) >= fmt.MAX_SLOTS:
                raise PVaultError("no free key slot")
            slots.append(slot)
            self._write_header(slots)
            return K.format_recovery_key(rk)

    def remove_recovery(self):
        with self._lock:
            self._check_writable()
            self._require_clean()
            slots = [s for s in self._header.slots if s.type != fmt.SLOT_RECOVERY]
            if len(slots) == len(self._header.slots):
                return
            if not slots:
                raise PVaultError("the vault would have no key slot left")
            self._write_header(slots)

    # ================================================================================================================
    # housekeeping
    # ================================================================================================================
    def gc(self):
        """Delete objects nothing points to (left by a crash or an aborted change) and leftover temporary files."""
        with self._lock:
            self._check_writable()
            self._require_clean()
            if self._snap_holds:
                raise PVaultError("a backup is running; try again when it is finished")
            reachable = {self.root_id, *self._staged}              # staged objects are in use: an open file of the FUSE adapter
            reachable.update(e.id for _, e in self.iter_entries())
            removed = kept = 0
            strays = []
            for bucket in self.fs.listdir(fmt.OBJECT_DIR):
                if not _BUCKET.match(bucket):
                    strays.append("d/" + bucket)
                    continue
                for name in self.fs.listdir("d/" + bucket):
                    if not _OBJNAME.match(name):
                        strays.append("d/%s/%s" % (bucket, name))
                    elif bytes.fromhex(bucket + name) in reachable:
                        kept += 1
                    else:
                        self.fs.unlink("d/%s/%s" % (bucket, name))
                        removed += 1
            tmp = 0
            for name in self.fs.listdir(fmt.TMP_DIR):
                if "tmp/" + name != fmt.OPEN_MARKER:
                    self.fs.unlink("tmp/" + name)
                    tmp += 1
            return GcReport(removed, kept, tmp, strays)

    def snapshot_to(self, dest, *, link=False, verify=False, on_event=None):
        """Copy the committed state of this vault into the new, empty folder `dest`: a complete vault of its own (same password, same
        keys). It is a consistent picture of one moment even if the vault is changed while it is copied: objects are never modified, and
        the ones a commit makes obsolete stay until the copy is finished. Works on read-only vaults too.

        link=True makes hard links instead of copies where the destination is on the same file system (instant, no extra space; the
        files are never modified, so sharing them is safe). The `root` file is written last: a folder without it is not a vault.
        verify=True reads every copied object back and compares it byte for byte (SHA-256) with the original; links need no check.
        Returns (generation, object count, bytes of objects).
        """
        dest = os.path.abspath(dest)
        here = os.path.realpath(self.path)
        if os.path.realpath(dest) == here or os.path.realpath(dest).startswith(here + os.sep) or here.startswith(os.path.realpath(dest) + os.sep):
            raise VaultOSError(errno.EINVAL, "the backup folder and the vault must be separate folders", dest)
        if os.path.exists(dest) and (not os.path.isdir(dest) or os.listdir(dest)):
            raise VaultOSError(errno.EEXIST, "the backup folder exists and is not empty", dest)
        with self._snap_lock:
            with self._lock:
                self._check_open()
                self._require_clean()
                header = self.fs.read(fmt.HEADER_FILE, limit=1 << 24)
                backup = self.fs.read(fmt.HEADER_BACKUP, limit=1 << 24) if self.fs.exists(fmt.HEADER_BACKUP) else None
                root = self.fs.read(fmt.ROOT_FILE, limit=1 << 24)
                generation = self.generation
                wanted = {self.root_id}
                wanted.update(e.id for _, e in self.iter_entries())
                self._snap_holds += 1
            try:
                return self._copy_snapshot(dest, header, backup, root, generation, sorted(wanted), link, verify, on_event)
            finally:
                with self._lock:
                    self._snap_holds -= 1
                    if not self._snap_holds and not self._closed:
                        for obj_id in self._held_garbage:
                            with contextlib.suppress(OSError):
                                self.fs.unlink(fmt.object_rel(obj_id))
                        self._held_garbage.clear()

    def _copy_snapshot(self, dest, header, backup, root, generation, wanted, link, verify, on_event):
        os.makedirs(dest, mode=0o700, exist_ok=True)
        os.makedirs(os.path.join(dest, fmt.OBJECT_DIR), mode=0o700, exist_ok=True)
        os.makedirs(os.path.join(dest, fmt.TMP_DIR), mode=0o700, exist_ok=True)
        total = 0
        buckets = set()
        for obj_id in wanted:
            rel = fmt.object_rel(obj_id)
            src, dst = self.fs.abspath(rel), os.path.join(dest, rel)
            if os.path.dirname(dst) not in buckets:
                os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
                buckets.add(os.path.dirname(dst))
            done = False
            if link:
                try:
                    os.link(src, dst)
                    done = True
                except OSError as e:
                    if e.errno not in (errno.EXDEV, errno.EPERM, errno.EMLINK, errno.ENOTSUP, errno.EOPNOTSUPP):
                        raise
            if not done:
                with open(src, "rb") as f, open(dst, "xb") as g:
                    shutil.copyfileobj(f, g, 1 << 20)
                    g.flush()
                    os.fsync(g.fileno())
                if verify and _file_digest(src) != _file_digest(dst):
                    raise IntegrityError("the copy of %s differs from the original" % rel)
            total += os.path.getsize(dst)
            if on_event:
                on_event("object", rel)
        for name, data in ((fmt.HEADER_FILE, header), (fmt.HEADER_BACKUP, backup)):
            if data is not None:
                self._write_new(os.path.join(dest, name), data)
        for d in [os.path.join(dest, fmt.OBJECT_DIR)] + sorted(buckets) + [dest]:
            _fsync_dir(d)
        self._write_new(os.path.join(dest, fmt.ROOT_FILE), root)             # last: from here on the folder is a vault
        _fsync_dir(dest)
        return generation, len(wanted), total

    @staticmethod
    def _write_new(path, data):
        with open(path, "xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())

    def stats(self):
        with self._lock:
            self._check_open()
            files = dirs = size = 0
            for _, e in self.iter_entries():
                if e.kind == fmt.KIND_FILE:
                    files += 1
                    size += e.size
                else:
                    dirs += 1
            return {"files": files, "folders": dirs, "bytes": size, "generation": self.generation,
                    "chunk_size": 1 << self.chunk_log2, "has_recovery": self.has_recovery}

    # ================================================================================================================
    # closing
    # ================================================================================================================
    def _wipe(self):
        if self.keys is not None:
            self.keys.wipe()
        self.keys = None
        self._root = None

    def close(self):
        with self._snap_lock:                                    # a running snapshot is finished first
            self._close()

    def _close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                if not self.readonly and not self._poisoned and (self._txn or self._modified):
                    self._rollback()
                for obj_id in list(self._staged) + list(self._held_garbage):   # nobody attached them / the old state a snapshot needed
                    with contextlib.suppress(OSError):
                        self.fs.unlink(fmt.object_rel(obj_id))
                self._staged.clear()
                self._held_garbage.clear()
                if self._marker:
                    with contextlib.suppress(OSError):
                        self.fs.unlink(fmt.OPEN_MARKER)
                    self._marker = False
            finally:
                for r in list(self._readers):
                    with contextlib.suppress(Exception):
                        r.close()
                self._wipe()
                self._release_lock()

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        self.close()
        return False

    def __del__(self):
        with contextlib.suppress(Exception):
            if not getattr(self, "_closed", True):
                self.close()

    def __repr__(self):
        return "<Vault %s generation=%s%s>" % (self.path, self.generation, " closed" if self._closed else "")


def read_header_info(path):
    """What can be said about a vault without unlocking it: version, chunk size, key slots and their costs. Raises FormatError."""
    fs = HostFS(path)
    last = None
    out = []
    for name in (fmt.HEADER_FILE, fmt.HEADER_BACKUP):
        try:
            h = fmt.parse_header(fs.read(name, 4096))
        except FileNotFoundError:
            continue
        except FormatError as e:
            last = e
            continue
        out.append({"file": name, "version": h.version, "hdr_gen": h.hdr_gen, "vault_id": h.vault_id.hex(), "chunk_size": 1 << h.chunk_log2,
                    "slots": [{"type": "password" if s.type == fmt.SLOT_PASSWORD else "recovery",
                               "argon2id": {"memory_kib": s.m_kib, "passes": s.t, "lanes": s.p} if s.type == fmt.SLOT_PASSWORD else None}
                              for s in h.slots]})
    if not out:
        raise last or FormatError("not a pvault (no header)")
    return out
