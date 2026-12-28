"""POSIX behaviour on top of an open pvault Vault, without any knowledge of the FUSE wire protocol (that is fuseserver.py).

What this layer does, in short:

* It keeps a table of nodes (the things the kernel has looked up) that follows renames and removals, so that a path is only ever
  computed from the table and never stored.
* Every change of the tree (create, mkdir, unlink, rmdir, rename, chmod, utimes) is applied to the vault at once, one commit each.
* The content of a file that is open for writing is kept in a FileState shared by all handles of the file:
    - a file that is written from the start, strictly sequentially (copying, downloading, saving a document), is streamed straight into
      a new encrypted object, so the memory used is one chunk and nothing is encrypted twice;
    - anything else (writing in the middle, appending to an existing file, truncating to another size, reading what was just written)
      is kept as a set of changed byte ranges in memory ("overlay") over the old content; if that gets bigger than a limit it is
      written out into a new object and goes on from there;
    - at flush / fsync / last close the new content becomes the file in the vault (one commit). Plain text never touches the disk:
      the staging objects are encrypted like everything else. Version 1 of the format rewrites a changed file as a whole.
* Symbolic links, hard links, device files, FIFOs and sockets are refused (the format stores only files and folders), and so are
  extended attributes; locking is left to the kernel.

Locks: `ns` guards the node table and every change of the tree; each FileState has its own lock. The order is always
file lock -> ns -> vault lock; code that holds `ns` never waits for a file lock.
"""
import bisect
import collections
import errno
import itertools
import logging
import os
import stat as stat_mod
import threading
import time

from . import format as fmt
from .errors import FormatError, IntegrityError, PVaultError, ReadOnlyError, VaultClosedError

log = logging.getLogger("pvault.fuse")

ROOT_ID = 1
NAME_MAX = fmt.MAX_NAME_LEN
SPILL_LIMIT = 256 << 20                  # bytes of changed ranges kept in memory per file before they are written out
BLOCK = 1 << 20                          # size of the pieces in which content is merged and copied
SEEK_DATA, SEEK_HOLE = 3, 4

Attr = collections.namedtuple("Attr", "ino size mode nlink uid gid atime_ns mtime_ns ctime_ns")


def to_errno(exc):
    """The errno that the kernel should see for an exception that escaped from the vault or from this layer."""
    if isinstance(exc, OSError) and exc.errno:
        return exc.errno
    if isinstance(exc, ReadOnlyError):
        return errno.EROFS
    if isinstance(exc, (IntegrityError, FormatError)):
        return errno.EIO
    if isinstance(exc, VaultClosedError):
        return errno.ENODEV
    if isinstance(exc, PVaultError):
        return errno.EIO
    if isinstance(exc, MemoryError):
        return errno.ENOMEM
    return errno.EIO


def _pseudo_ino(parent_id, name):
    """A stable number for a directory entry that has no node yet (only used in directory listings)."""
    return (hash((parent_id, name)) & 0x3FFF_FFFF_FFFF_FFFF) | (1 << 62)


class Overlay:
    """Byte ranges written over a base content: sorted, never overlapping, never touching (touching ones are merged)."""
    __slots__ = ("starts", "bufs", "nbytes")

    def __init__(self):
        self.starts = []
        self.bufs = []
        self.nbytes = 0

    def clear(self):
        self.starts, self.bufs, self.nbytes = [], [], 0

    def write(self, off, data):
        n = len(data)
        if n == 0:
            return
        end = off + n
        i = bisect.bisect_right(self.starts, off) - 1
        first = i if i >= 0 and self.starts[i] + len(self.bufs[i]) >= off else i + 1
        j = bisect.bisect_right(self.starts, end)                    # extents first..j-1 overlap or touch [off, end)
        if first == j:
            self.starts.insert(first, off)
            self.bufs.insert(first, bytearray(data))
            self.nbytes += n
            return
        if j - first == 1 and self.starts[first] <= off:             # one extent holds the start: overwrite or append in place
            b = self.bufs[first]
            rel, old = off - self.starts[first], len(b)
            b[rel:rel + n] = data
            self.nbytes += len(b) - old
            return
        lo = min(off, self.starts[first])
        hi = max(end, self.starts[j - 1] + len(self.bufs[j - 1]))
        merged = bytearray(hi - lo)
        for k in range(first, j):
            s, b = self.starts[k], self.bufs[k]
            merged[s - lo:s - lo + len(b)] = b
            self.nbytes -= len(b)
        merged[off - lo:off - lo + n] = data
        self.starts[first:j] = [lo]
        self.bufs[first:j] = [merged]
        self.nbytes += len(merged)

    def truncate(self, size):
        k = bisect.bisect_left(self.starts, size)                    # extents starting at or after `size` go
        for b in self.bufs[k:]:
            self.nbytes -= len(b)
        del self.starts[k:], self.bufs[k:]
        if self.starts:
            s, b = self.starts[-1], self.bufs[-1]
            if s + len(b) > size:
                self.nbytes -= s + len(b) - size
                del b[size - s:]

    def fill(self, out, off):
        """Copy every changed range that lies in [off, off + len(out)) into `out` (which holds the old content there)."""
        end = off + len(out)
        i = max(bisect.bisect_right(self.starts, off) - 1, 0)
        while i < len(self.starts) and self.starts[i] < end:
            s, b = self.starts[i], self.bufs[i]
            lo, hi = max(s, off), min(s + len(b), end)
            if lo < hi:
                out[lo - off:hi - off] = b[lo - s:hi - s]
            i += 1


class Node:
    """Something the kernel knows by number: a folder or a file, and where it is now (parent and name)."""
    __slots__ = ("id", "parent", "name", "is_dir", "nlookup", "nchildren", "dead", "state", "snap")

    def __init__(self, node_id, parent, name, is_dir):
        self.id, self.parent, self.name, self.is_dir = node_id, parent, name, is_dir
        self.nlookup = 0
        self.nchildren = 0               # nodes that name this one as their parent: a folder is kept as long as there are any
        self.dead = False                # removed (or replaced) in the tree; kept only while the kernel or an open file refers to it
        self.state = None                # FileState while the file is open
        self.snap = None                 # the last Stat seen (what an open file that was unlinked still reports)

    def path(self):
        parts, n = [], self
        while n.parent is not None:
            if n.dead:
                raise OSError(errno.ENOENT, "removed")
            parts.append(n.name)
            n = n.parent
        if n.id != ROOT_ID or self.dead:
            raise OSError(errno.ENOENT, "removed")
        return b"/" + b"/".join(reversed(parts))


class Handle:
    __slots__ = ("node", "state", "entries", "sync")

    def __init__(self, node, state=None, entries=None, sync=False):
        self.node, self.state, self.entries, self.sync = node, state, entries, sync


class FileState:
    """The content of one open file, shared by all of its handles. See the module text for the three ways it is kept."""

    def __init__(self, fs, node, base, size, mode):
        self.fs, self.node = fs, node
        self.lock = threading.RLock()
        self.base = base                         # ObjectReader of the content this one was changed from (or None)
        self.base_len = size if base is not None else 0   # how many bytes of `base` still count (a truncation lowers it)
        self.base_staged = None                  # id of `base` when it is a staged object that is not in the tree yet
        self.size = size
        self.mode = mode
        self.mtime_ns = None                     # None: the vault's value; set by writes and by utimes
        self.overlay = Overlay()
        self.stream = None                       # StagedWriter: the content is exactly what was streamed so far
        self.dirty = False
        self.failed = None                       # errno of a write whose data is lost: sticky until the file is truncated or closed
        self.opens = 0                           # protected by fs.ns, not by self.lock
        self.closed = False

    # ---- helpers (the lock is held) ----
    def _touch(self):
        self.mtime_ns = time.time_ns()
        self.dirty = True

    def _drop_base(self):
        if self.base is not None:
            try:
                self.base.close()
            except Exception:
                pass
            self.base = None
        if self.base_staged is not None:
            self.fs.vault.discard_object(self.base_staged)
            self.base_staged = None
        self.base_len = 0

    def _adopt(self, oid, size, staged):
        """Make the object `oid` (just built, size `size`) the base; the overlay is empty from now on."""
        reader = self.fs.vault.open_object(oid)
        self._drop_base()
        self.base, self.base_len = reader, size
        self.base_staged = oid if staged else None
        self.overlay.clear()

    def _abort_stream(self):
        if self.stream is not None:
            self.stream.abort()
            self.stream = None

    def _fail(self, exc):
        """Data was lost (a stream could not be sealed or written): remember the error until the file is truncated or closed."""
        self.failed = to_errno(exc)
        self._abort_stream()
        self.overlay.clear()

    def _to_overlay(self):
        """Stop streaming: the streamed content becomes the base, so that it can be read and changed in the middle.
        If that fails the streamed data is gone (finish() throws it away): the file is marked failed until it is truncated."""
        try:
            oid, size = self.stream.finish()
        except BaseException as e:
            self.stream = None
            self._fail(e)
            raise
        self.stream = None
        self._adopt(oid, size, staged=True)

    def _stream_write(self, data):
        try:
            self.stream.write(data)
        except BaseException as e:
            self._fail(e)
            raise
        self.size = self.stream.size
        self._touch()

    def _compose(self, off, n):
        """The content in [off, off + n) (inside the file, no stream running): base, overwritten by the changed ranges, zeros else."""
        if not self.overlay.starts and self.base is not None and off + n <= self.base_len:
            return self.base.read_at(off, n)
        out = bytearray(n)
        if self.base is not None and off < self.base_len:
            take = min(n, self.base_len - off)
            data = self.base.read_at(off, take)
            if len(data) != take:
                raise IntegrityError("short read from an object")
            out[:take] = data
        self.overlay.fill(out, off)
        return bytes(out)

    def _build(self):
        """Write the whole current content into a new staged object. Returns (id, size)."""
        w = self.fs.vault.staged_writer()
        try:
            for off in range(0, self.size, BLOCK):
                w.write(self._compose(off, min(BLOCK, self.size - off)))
            return w.finish()
        except BaseException:
            w.abort()
            raise

    def _flatten(self):
        """Too many changed bytes in memory: write the content out and go on from there."""
        oid, size = self._build()
        self._adopt(oid, size, staged=True)

    # ---- the operations ----
    def read(self, off, n):
        with self.lock:
            if off >= self.size or n <= 0:
                return b""
            n = min(n, self.size - off)
            if self.stream is not None:
                self._to_overlay()
            return self._compose(off, n)

    def write(self, off, data):
        n = len(data)
        if n == 0:
            return 0
        with self.lock:
            if self.failed:
                raise OSError(self.failed, "an earlier write failed")
            if off + n > self.fs.max_size:
                raise OSError(errno.EFBIG, "file too large")
            if self.stream is not None and off == self.stream.size:
                self._stream_write(data)
                return n
            if self.stream is None and off == 0 and self.size == 0 and not self.overlay.starts:
                try:
                    self._drop_base()                                    # an empty file: start streaming it
                    self.stream = self.fs.vault.staged_writer()
                except BaseException as e:
                    self._fail(e)
                    raise
                self._stream_write(data)
                return n
            if self.stream is not None:
                self._to_overlay()
            self.overlay.write(off, data)
            if off + n > self.size:
                self.size = off + n
            self._touch()
            if self.overlay.nbytes > self.fs.spill_limit:
                try:
                    self._flatten()
                except Exception as e:                                   # keep it in memory; saving the file will report the problem
                    log.warning("could not write out the changed ranges of %r: %s", self.node.name, e)
            return n

    def truncate(self, new):
        with self.lock:
            if new > self.fs.max_size:
                raise OSError(errno.EFBIG, "file too large")
            if new == 0:
                self.failed = None                                       # a new start
            elif self.failed:
                raise OSError(self.failed, "an earlier write failed")
            if new == self.size:
                self.mtime_ns = time.time_ns()
                return
            if new == 0:
                self._abort_stream()
                self._drop_base()
                self.overlay.clear()
            else:
                if self.stream is not None:
                    self._to_overlay()
                if new < self.size:
                    self.overlay.truncate(new)
                    self.base_len = min(self.base_len, new)
            self.size = new
            self._touch()

    def commit(self):
        """Make the current content the content of the file in the vault (nothing to do if it was not changed)."""
        with self.lock:
            if self.failed:
                raise OSError(self.failed, "an earlier write failed")
            if not self.dirty:
                return
            node = self.node
            if node.dead:                                            # removed while open: nothing to write to
                return
            try:
                if self.stream is not None:
                    self._to_overlay()                               # sealed and published: it is the (staged) base now
                elif self.base_staged is not None and not self.overlay.starts and self.base_len == self.size == self.base.size:
                    pass                                             # the staged base already is the content
                else:
                    oid, size = self._build()
                    self._adopt(oid, size, staged=True)
                attached = self.fs._attach(node, self.base_staged, self.mode, self.mtime_ns)
            except BaseException as e:
                if isinstance(e, (IntegrityError, FormatError)):
                    log.error("while saving %r: %s", node.name, e)
                raise
            if attached:
                self.base_staged = None                              # in the tree now: it is an ordinary object
                self.dirty = False

    def close(self):
        """The last handle is gone: give back everything (staged objects that never became the file are deleted)."""
        with self.lock:
            if self.closed:
                return
            self.closed = True
            self._abort_stream()
            self._drop_base()
            self.overlay.clear()


class PVaultFS:
    """The file system. All methods raise OSError with an errno on failure; they return plain values."""

    def __init__(self, vault, *, uid=None, gid=None, readonly=False, spill_limit=SPILL_LIMIT):
        self.vault = vault
        self.uid = os.getuid() if uid is None else uid
        self.gid = os.getgid() if gid is None else gid
        self.readonly = readonly or vault.readonly
        self.spill_limit = spill_limit
        self.max_size = fmt.MAX_CHUNKS * (1 << vault.chunk_log2) - 1
        self.ns = threading.RLock()
        self._nodes = {}
        self._by_key = {}
        self._ids = itertools.count(ROOT_ID + 1)
        self._fhs = itertools.count(1)
        self._handles = {}
        self._hlock = threading.Lock()
        root = Node(ROOT_ID, None, b"", True)
        root.nlookup = 1
        self._nodes[ROOT_ID] = root
        self.root = root
        self.closed = False

    # ---- small helpers ----
    def _writable(self):
        if self.readonly:
            raise OSError(errno.EROFS, "the vault is mounted read-only")

    @staticmethod
    def _check_name(name):
        if not name or b"/" in name or b"\0" in name or name in (b".", b".."):
            raise OSError(errno.EINVAL, "bad name")
        if len(name) > NAME_MAX:
            raise OSError(errno.ENAMETOOLONG, "name too long")

    def _node(self, nodeid):
        n = self._nodes.get(nodeid)
        if n is None:
            raise OSError(errno.ESTALE, "unknown node")
        return n

    def _live_dir(self, nodeid):
        n = self._node(nodeid)
        if not n.is_dir:
            raise OSError(errno.ENOTDIR, "not a directory")
        if n.dead:
            raise OSError(errno.ENOENT, "removed")
        return n

    @staticmethod
    def _join(parent_path, name):
        return (parent_path if parent_path == b"/" else parent_path + b"/") + name

    def _vstat(self, path):
        st = self.vault.stat(path)
        return st

    def _adopt(self, parent, name, st):
        """The node for (parent, name), made if there is none; one more lookup reference. Call with ns held."""
        key = (parent.id, name)
        node = self._by_key.get(key)
        if node is not None and node.is_dir != st.is_dir:
            self._kill(node)
            node = None
        if node is None:
            node = Node(next(self._ids), parent, name, st.is_dir)
            parent.nchildren += 1
            self._nodes[node.id] = node
            self._by_key[key] = node
        node.snap = st
        node.nlookup += 1
        return node

    def _kill(self, node):
        """The thing is gone from the tree (removed, or replaced by a rename). The node lives on while it is looked up or open."""
        if node.dead:
            return
        node.dead = True
        key = (node.parent.id, node.name) if node.parent is not None else None
        if key is not None and self._by_key.get(key) is node:
            del self._by_key[key]
        self._maybe_drop(node)

    def _maybe_drop(self, node):
        """Forget a node once the kernel has let go of it, no file of it is open and no other node hangs below it."""
        while node is not None and node.id != ROOT_ID and node.nlookup <= 0 and node.state is None and node.nchildren == 0:
            if self._nodes.pop(node.id, None) is None:
                return
            parent = node.parent
            if parent is not None:
                if self._by_key.get((parent.id, node.name)) is node:
                    del self._by_key[(parent.id, node.name)]
                parent.nchildren -= 1
            node = parent                                        # the folder above may be free now

    def _attr(self, node, st):
        """The attributes of `node` whose tree entry is `st` (None: it was removed while open). Never call with ns held."""
        size, mode, mtime = (0, st.mode, st.mtime_ns) if st is not None else (0, 0o600, 0)
        if st is not None and st.is_dir:
            return Attr(node.id, 4096, stat_mod.S_IFDIR | (st.mode & 0o7777), 1, self.uid, self.gid, st.mtime_ns, st.mtime_ns, st.mtime_ns)
        if st is not None:
            size = st.size
        state = node.state
        if state is not None:                                    # plain attribute reads: no lock, so a long save does not block a listing
            size, mode = state.size, state.mode
            if state.mtime_ns is not None:
                mtime = state.mtime_ns
        elif st is None:
            raise OSError(errno.ENOENT, "removed")
        return Attr(node.id, size, stat_mod.S_IFREG | (mode & 0o7777), 1, self.uid, self.gid, mtime, mtime, mtime)

    def _stat_node(self, node):
        """The tree entry of a node. A removed file that is still open keeps the entry it had; anything else removed: ENOENT."""
        if node.id == ROOT_ID:
            return self.vault.stat(b"/")
        if node.dead:
            if node.state is not None and not node.is_dir and node.snap is not None:
                return node.snap
            raise OSError(errno.ENOENT, "removed")
        st = self.vault.stat(node.path())
        node.snap = st
        return st

    # ---- names ----
    def lookup(self, parent, name):
        self._check_name(name)
        with self.ns:
            p = self._live_dir(parent)
            st = self.vault.stat(self._join(p.path(), name))
            node = self._adopt(p, name, st)
        return node.id, self._attr(node, st)

    def forget(self, nodeid, nlookup):
        with self.ns:
            node = self._nodes.get(nodeid)
            if node is None or nodeid == ROOT_ID:
                return
            node.nlookup -= nlookup
            self._maybe_drop(node)

    def getattr(self, nodeid):
        with self.ns:
            node = self._node(nodeid)
            st = self._stat_node(node)
        return self._attr(node, st)

    def mkdir(self, parent, name, mode):
        self._writable()
        self._check_name(name)
        with self.ns:
            p = self._live_dir(parent)
            path = self._join(p.path(), name)
            self.vault.mkdir(path, mode=mode & 0o7777)
            st = self.vault.stat(path)
            node = self._adopt(p, name, st)
        return node.id, self._attr(node, st)

    def mknod(self, parent, name, mode):
        if stat_mod.S_IFMT(mode) not in (0, stat_mod.S_IFREG):
            raise OSError(errno.EPERM, "only regular files can be created")
        self._writable()
        self._check_name(name)
        with self.ns:
            p = self._live_dir(parent)
            path = self._join(p.path(), name)
            self.vault.write_file(path, b"", mode=mode & 0o7777, overwrite=False)
            st = self.vault.stat(path)
            node = self._adopt(p, name, st)
        return node.id, self._attr(node, st)

    def unlink(self, parent, name):
        self._writable()
        self._check_name(name)
        with self.ns:
            p = self._live_dir(parent)
            path = self._join(p.path(), name)
            st = self.vault.stat(path)
            if st.is_dir:
                raise OSError(errno.EISDIR, "is a directory")
            self.vault.unlink(path)
            node = self._by_key.get((p.id, name))
            if node is not None:
                node.snap = st
                self._kill(node)

    def rmdir(self, parent, name):
        self._writable()
        self._check_name(name)
        with self.ns:
            p = self._live_dir(parent)
            path = self._join(p.path(), name)
            self.vault.rmdir(path)
            node = self._by_key.get((p.id, name))
            if node is not None:
                self._kill(node)

    def rename(self, parent, name, newparent, newname, flags=0):
        self._writable()
        self._check_name(name)
        self._check_name(newname)
        if flags & ~1:                                       # only RENAME_NOREPLACE is supported
            raise OSError(errno.EINVAL, "unsupported rename flags")
        with self.ns:
            p, np_ = self._live_dir(parent), self._live_dir(newparent)
            src, dst = self._join(p.path(), name), self._join(np_.path(), newname)
            if flags & 1 and self.vault.exists(dst):
                raise OSError(errno.EEXIST, "exists")
            self.vault.rename(src, dst)
            moved = self._by_key.pop((p.id, name), None)
            if (p.id, name) == (np_.id, newname):
                if moved is not None:
                    self._by_key[(p.id, name)] = moved
                return
            victim = self._by_key.get((np_.id, newname))
            if victim is not None and victim is not moved:           # the target was replaced: it is gone, like after unlink
                self._kill(victim)
            if moved is not None:
                old_parent = moved.parent
                moved.parent, moved.name = np_, newname
                if old_parent is not np_:
                    np_.nchildren += 1
                    old_parent.nchildren -= 1
                    self._maybe_drop(old_parent)
                self._by_key[(np_.id, newname)] = moved

    # ---- directories ----
    def opendir(self, nodeid):
        with self.ns:
            d = self._live_dir(nodeid)
            path = d.path()
            listing = self.vault.scandir(path)
            parent_id = d.parent.id if d.parent is not None else ROOT_ID
            entries = [(b".", d.id, 4), (b"..", parent_id, 4)]
            for e in listing:
                name = e.name.encode("utf-8", "surrogateescape")
                node = self._by_key.get((d.id, name))
                entries.append((name, node.id if node is not None else _pseudo_ino(d.id, name), 4 if e.stat.is_dir else 8))
        fh = next(self._fhs)
        with self._hlock:
            self._handles[fh] = Handle(d, entries=entries)
        return fh

    def readdir(self, fh):
        """The whole listing as it was when the directory was opened: [(name, ino, type)]. The first two are '.' and '..'."""
        return self._handle(fh).entries

    def releasedir(self, fh):
        with self._hlock:
            self._handles.pop(fh, None)

    # ---- files ----
    def _handle(self, fh):
        h = self._handles.get(fh)
        if h is None:
            raise OSError(errno.EBADF, "bad file handle")
        return h

    def _get_state(self, node, fresh=False):
        """The FileState of an open file, made if this is the first open; one more open reference. Call with ns held.
        `fresh`: the file was created just now (empty), there is nothing to read."""
        if node.state is None:
            if node.dead:
                raise OSError(errno.ENOENT, "removed")
            path = node.path()
            st = self.vault.stat(path)
            if st.is_dir:
                raise OSError(errno.EISDIR, "is a directory")
            if fresh and st.size == 0:
                node.snap = st
                node.state = FileState(self, node, None, 0, st.mode)
            else:
                base = self.vault.open_read(path)
                node.snap = st
                node.state = FileState(self, node, base, st.size, st.mode)
        node.state.opens += 1
        return node.state

    def _new_handle(self, node, state, flags):
        sync = bool(flags & (os.O_SYNC | os.O_DSYNC))
        fh = next(self._fhs)
        with self._hlock:
            self._handles[fh] = Handle(node, state, sync=sync)
        return fh

    def open(self, nodeid, flags):
        write = bool(flags & (os.O_WRONLY | os.O_RDWR))
        if write or flags & os.O_TRUNC:
            self._writable()
        with self.ns:
            node = self._node(nodeid)
            if node.is_dir:
                raise OSError(errno.EISDIR, "is a directory")
            state = self._get_state(node)
        fh = self._new_handle(node, state, flags)
        if flags & os.O_TRUNC:
            try:
                state.truncate(0)
            except BaseException:
                self.release(fh)
                raise
        return fh

    def create(self, parent, name, mode, flags):
        self._writable()
        self._check_name(name)
        with self.ns:
            p = self._live_dir(parent)
            path = self._join(p.path(), name)
            existed = False
            try:
                self.vault.write_file(path, b"", mode=mode & 0o7777, overwrite=False)
            except OSError as e:
                if e.errno != errno.EEXIST or flags & os.O_EXCL:
                    raise
                existed = True
            st = self.vault.stat(path)
            if st.is_dir:
                raise OSError(errno.EISDIR, "is a directory")
            node = self._adopt(p, name, st)
            state = self._get_state(node, fresh=not existed)
        fh = self._new_handle(node, state, flags)
        if existed and flags & os.O_TRUNC:
            state.truncate(0)
        return node.id, self._attr(node, st), fh

    def read(self, fh, offset, size):
        return self._handle(fh).state.read(offset, size)

    def write(self, fh, offset, data):
        h = self._handle(fh)
        n = h.state.write(offset, data)
        if h.sync:
            h.state.commit()
        return n

    def flush(self, fh):
        h = self._handle(fh)
        if h.state is not None:
            h.state.commit()

    fsync = flush

    def release(self, fh):
        with self._hlock:
            h = self._handles.pop(fh, None)
        if h is None or h.state is None:
            return
        state, node = h.state, h.node
        with self.ns:
            state.opens -= 1
            last = state.opens == 0
        if not last:
            return
        try:
            state.commit()
        except Exception as e:
            log.error("could not save %r when it was closed: %s", node.name, e)
        with self.ns:
            if state.opens != 0:
                return
            node.state = None
            self._maybe_drop(node)
        state.close()

    def lseek(self, fh, offset, whence):
        state = self._handle(fh).state
        with state.lock:
            size = state.size
        if whence not in (SEEK_DATA, SEEK_HOLE):
            raise OSError(errno.EINVAL, "bad whence")
        if offset < 0 or offset >= size:
            raise OSError(errno.ENXIO, "no such position")
        return offset if whence == SEEK_DATA else size

    def _attach(self, node, oid, mode, mtime_ns):
        """Put a finished staged object into the tree as the content of `node`. False if the file was removed meanwhile."""
        with self.ns:
            if node.dead:
                return False
            self.vault.attach_object(node.path(), oid, mode=mode, mtime_ns=mtime_ns, overwrite=True)
            return True

    # ---- attributes ----
    def setattr(self, nodeid, *, fh=None, mode=None, size=None, mtime_ns=None, uid=None, gid=None, kill_suidgid=False):
        if (uid is not None and uid != self.uid) or (gid is not None and gid != self.gid):
            raise OSError(errno.EPERM, "only the owner is possible here")
        if mode is not None or size is not None or mtime_ns is not None or kill_suidgid:
            self._writable()
        with self.ns:
            node = self._node(nodeid)
            state = None
            if size is not None:
                if node.is_dir:
                    raise OSError(errno.EISDIR, "is a directory")
                state = self._get_state(node)                     # an open handle's state, or a temporary one for truncate(path)
        if size is not None:
            try:
                state.truncate(size)
                if fh is None:
                    state.commit()
            finally:
                self._release_temp(node, state)
        if mode is not None or mtime_ns is not None or kill_suidgid:
            self._set_mode_mtime(node, mode, mtime_ns, kill_suidgid)
        return self.getattr(nodeid)

    def _release_temp(self, node, state):
        with self.ns:
            state.opens -= 1
            last = state.opens == 0
        if not last:
            return
        with self.ns:
            if state.opens != 0:
                return
            node.state = None
            self._maybe_drop(node)
        state.close()

    def _set_mode_mtime(self, node, mode, mtime_ns, kill):
        state = node.state                                        # the state first: a commit that is running must not undo this
        if state is not None:
            with state.lock:
                if kill and mode is None:
                    mode = state.mode & ~0o6000
                if mode is not None:
                    state.mode = mode & 0o7777
                if mtime_ns is not None:
                    state.mtime_ns = mtime_ns
        with self.ns:
            if node.dead or node.id == ROOT_ID:
                return
            path = node.path()
            if kill and mode is None:
                cur = self.vault.stat(path).mode
                mode = cur & ~0o6000
                if mode == cur:
                    mode = None
            if mode is not None or mtime_ns is not None:
                self.vault.set_attr(path, mode=None if mode is None else mode & 0o7777, mtime_ns=mtime_ns)

    def statfs(self):
        s = os.statvfs(self.vault.path)
        return s.f_blocks, s.f_bfree, s.f_bavail, s.f_files, s.f_ffree, s.f_bsize, NAME_MAX, s.f_frsize

    # ---- shutdown ----
    def sync_all(self):
        """Save every file that was changed and is still open (errors are logged, the first one is raised at the end)."""
        with self.ns:
            states = [n.state for n in self._nodes.values() if n.state is not None]
        first = None
        for st in states:
            try:
                st.commit()
            except Exception as e:
                log.error("could not save %r: %s", st.node.name, e)
                first = first or e
        if first is not None:
            raise first

    def close(self):
        """Save and release everything. The vault itself is not closed (whoever opened it does that)."""
        if self.closed:
            return
        self.closed = True
        err = None
        try:
            self.sync_all()
        except Exception as e:
            err = e
        with self.ns:
            states = [n.state for n in self._nodes.values() if n.state is not None]
            for n in self._nodes.values():
                n.state = None
        for st in states:
            st.close()
        with self._hlock:
            self._handles.clear()
        if err is not None:
            raise err
