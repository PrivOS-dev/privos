"""The FUSE server: mounts a PVaultFS with the kernel's /dev/fuse protocol, without libfuse.

The mount is made by `fusermount3` (the helper that is installed setuid for exactly this), which hands us the open /dev/fuse
descriptor over a socket. We then read requests from it with a few threads, call the matching method of PVaultFS and write the
replies. `auto_unmount` makes fusermount3 stay behind as a small watcher that unmounts when this process ends, however it ends.

Only the owner of the mount can use it (no `allow_other`), and `nosuid,nodev` (and by default `noexec`) are set.
"""
import array
import errno
import logging
import os
import signal
import socket
import subprocess
import threading
import time

from . import fuseproto as P
from .fusefs import to_errno

log = logging.getLogger("pvault.fuse")

MAX_WRITE = 1 << 20
BUFFER_SIZE = MAX_WRITE + 8192             # the kernel refuses a smaller buffer than max_write + 4096
ENTRY_TTL = 1.0                            # seconds the kernel may remember a name / the attributes of a node
ATTR_TTL = 1.0
THREADS = 6
FUSERMOUNT = "fusermount3"

WANTED_INIT_FLAGS = (P.INIT_ASYNC_READ | P.INIT_ATOMIC_O_TRUNC | P.INIT_BIG_WRITES | P.INIT_AUTO_INVAL_DATA |
                     P.INIT_PARALLEL_DIROPS | P.INIT_MAX_PAGES)

NOREPLY = object()


class MountError(OSError):
    pass


def find_fusermount():
    for d in os.environ.get("PATH", "/usr/bin:/bin").split(":"):
        p = os.path.join(d, FUSERMOUNT)
        if os.access(p, os.X_OK):
            return p
    for p in ("/usr/bin/" + FUSERMOUNT, "/bin/" + FUSERMOUNT, "/usr/local/bin/" + FUSERMOUNT):
        if os.access(p, os.X_OK):
            return p
    raise MountError(errno.ENOENT, "%s was not found: it is the small helper that lets a user mount a FUSE file system" % FUSERMOUNT)


def mount_options(*, readonly=False, noexec=True, fsname="pvault", auto_unmount=True):
    opts = ["fsname=" + fsname, "subtype=pvault", "default_permissions", "nosuid", "nodev", "noatime"]
    if noexec:
        opts.append("noexec")
    if readonly:
        opts.append("ro")
    if auto_unmount:
        opts.append("auto_unmount")
    return ",".join(opts)


def open_mount(mountpoint, options):
    """Mount with fusermount3. Returns (fd of /dev/fuse, the socket that keeps the auto-unmount watcher informed, the helper process)."""
    helper = find_fusermount()
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    env = dict(os.environ, _FUSE_COMMFD=str(b.fileno()))
    try:
        proc = subprocess.Popen([helper, "-o", options, "--", mountpoint], env=env, pass_fds=[b.fileno()],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError:
        a.close()
        b.close()
        raise
    b.close()
    a.settimeout(30)
    try:
        msg, anc, _flags, _addr = a.recvmsg(1, socket.CMSG_LEN(array.array("i").itemsize))
    except (socket.timeout, OSError):
        msg, anc = b"", []
    fd = -1
    for level, typ, data in anc:
        if level == socket.SOL_SOCKET and typ == socket.SCM_RIGHTS and len(data) >= 4:
            fd = array.array("i", data[:4])[0]
    if fd < 0:
        try:
            out, err = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
        a.close()
        text = (err or out or b"").decode("utf-8", "replace").strip() or "no reason given"
        raise MountError(errno.EPERM if proc.returncode else errno.EIO, "mounting failed: " + text)
    a.settimeout(None)
    return fd, a, proc


def unmount(mountpoint, lazy=False):
    """Unmount with fusermount3 -u. Returns None, or the error text (for example when files are still open)."""
    cmd = [find_fusermount(), "-u"] + (["-z"] if lazy else []) + ["--", mountpoint]
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True)
    if r.returncode == 0:
        return None
    return (r.stderr or r.stdout).decode("utf-8", "replace").strip() or "unmounting failed"


def is_mounted(mountpoint):
    """True if something is mounted at `mountpoint` (compares the device numbers of the folder and its parent)."""
    try:
        return os.path.ismount(mountpoint)
    except OSError as e:
        return e.errno == errno.ENOTCONN            # a mount whose server is gone: still mounted, and in the way


class Server:
    def __init__(self, fs, mountpoint, *, noexec=True, threads=THREADS, readonly=None, fsname="pvault"):
        self.fs = fs
        self.mountpoint = os.path.abspath(mountpoint)
        self.noexec = noexec
        self.nthreads = threads
        self.readonly = fs.readonly if readonly is None else readonly
        self.fsname = fsname
        self.fd = -1
        self._sock = None
        self._proc = None
        self._threads = []
        self._stopping = threading.Event()
        self._gone = threading.Event()               # the kernel ended the connection (unmounted)
        self._init_done = threading.Event()
        self.minor = P.OUR_MINOR
        self.counts = {}
        self.errors = 0
        self._dispatch = self._make_dispatch()

    # ---- mounting and serving ----
    def mount(self):
        if not os.path.isdir(self.mountpoint):
            raise MountError(errno.ENOTDIR, "the mount point %s is not a folder" % self.mountpoint)
        if is_mounted(self.mountpoint):
            raise MountError(errno.EBUSY, "something is mounted at %s already" % self.mountpoint)
        opts = mount_options(readonly=self.readonly, noexec=self.noexec, fsname=self.fsname)
        self.fd, self._sock, self._proc = open_mount(self.mountpoint, opts)
        threading.Thread(target=self._reap_helper, daemon=True).start()

    def _reap_helper(self):
        try:
            self._proc.wait()                       # with auto_unmount the helper may stay as the watcher: then this never returns
        except Exception:
            pass

    def start(self):
        for i in range(self.nthreads):
            t = threading.Thread(target=self._worker, name="fuse-%d" % i, daemon=True)
            t.start()
            self._threads.append(t)

    def wait(self, timeout=None):
        """Block until the file system is unmounted (or stop() was called). Returns True if it is over."""
        end = None if timeout is None else time.monotonic() + timeout
        while any(t.is_alive() for t in self._threads):
            for t in self._threads:
                t.join(0.2)
                if end is not None and time.monotonic() > end:
                    return False
        return True

    def stop(self, lazy=False):
        """Unmount. Returns None when it worked, else the reason (still in use). The workers end by themselves afterwards."""
        self._stopping.set()
        return unmount(self.mountpoint, lazy=lazy)

    def close(self):
        """Let go of the connection. Worker threads still blocked in a read (only after a lazy unmount with files left open) are daemon
        threads and end with the process."""
        end = time.monotonic() + 2.0
        for t in self._threads:
            t.join(max(0.0, end - time.monotonic()))
        if self.fd >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1
        if self._sock is not None:
            self._sock.close()                      # lets the auto-unmount watcher go
            self._sock = None

    # ---- the request loop ----
    def _worker(self):
        buf = bytearray(BUFFER_SIZE)
        fd = self.fd
        while True:
            try:
                n = os.readv(fd, [buf])
            except OSError as e:
                if e.errno in (errno.EINTR, errno.ENOENT, errno.EAGAIN):    # ENOENT: the request was interrupted before it was read
                    continue
                if e.errno != errno.ENODEV:
                    log.error("reading from the kernel failed: %s", e)
                self._gone.set()
                return
            if n == 0:
                self._gone.set()
                return
            try:
                req = P.parse_request(buf, n)
            except P.ProtocolError as e:
                log.error("bad request from the kernel: %s", e)
                continue
            self._handle(req)
            if req.opcode == P.FUSE_DESTROY:
                self._gone.set()
                return

    def _handle(self, req):
        op = req.opcode
        self.counts[op] = self.counts.get(op, 0) + 1
        fn = self._dispatch.get(op)
        try:
            if fn is None:
                raise OSError(errno.ENOSYS, "not implemented")
            out = fn(req)
        except OSError as e:
            if e.errno not in (errno.ENOENT, errno.EEXIST, errno.ENOTDIR, errno.EISDIR, errno.ENOTEMPTY, errno.ENOSYS, errno.ENXIO):
                self.errors += 1
                if e.errno in (errno.EIO, errno.ENOSPC, errno.EROFS, errno.EFBIG):
                    log.warning("%s failed: %s", P.OPCODE_NAMES.get(op, op), e)
            self._reply_error(req, e.errno or errno.EIO)
            return
        except Exception as e:                                               # a failure of the vault or a bug
            self.errors += 1
            code = to_errno(e)
            log.error("%s failed: %r", P.OPCODE_NAMES.get(op, op), e, exc_info=not isinstance(e, tuple(_EXPECTED)))
            self._reply_error(req, code)
            return
        if out is NOREPLY:
            return
        self._reply(req, out)

    def _reply(self, req, out):
        if out is None:
            parts = []
        elif isinstance(out, (bytes, bytearray, memoryview)):
            parts = [out]
        else:
            parts = list(out)
        total = P.OUT_HEADER.size + sum(len(p) for p in parts)
        try:
            os.writev(self.fd, [P.OUT_HEADER.pack(total, 0, req.unique)] + parts)
        except OSError as e:
            if e.errno not in (errno.ENOENT, errno.ENODEV, errno.EBADF):     # ENOENT: the request was given up (interrupted)
                log.error("sending a reply failed: %s", e)

    def _reply_error(self, req, code):
        try:
            os.write(self.fd, P.OUT_HEADER.pack(P.OUT_HEADER.size, -code, req.unique))
        except OSError as e:
            if e.errno not in (errno.ENOENT, errno.ENODEV, errno.EBADF):
                log.error("sending an error failed: %s", e)

    # ---- the operations ----
    def _make_dispatch(self):
        return {
            P.FUSE_INIT: self.op_init, P.FUSE_DESTROY: self.op_destroy,
            P.FUSE_LOOKUP: self.op_lookup, P.FUSE_FORGET: self.op_forget, P.FUSE_BATCH_FORGET: self.op_batch_forget,
            P.FUSE_GETATTR: self.op_getattr, P.FUSE_SETATTR: self.op_setattr,
            P.FUSE_MKNOD: self.op_mknod, P.FUSE_MKDIR: self.op_mkdir, P.FUSE_UNLINK: self.op_unlink, P.FUSE_RMDIR: self.op_rmdir,
            P.FUSE_RENAME: self.op_rename, P.FUSE_RENAME2: self.op_rename2,
            P.FUSE_OPEN: self.op_open, P.FUSE_READ: self.op_read, P.FUSE_WRITE: self.op_write, P.FUSE_RELEASE: self.op_release,
            P.FUSE_FLUSH: self.op_flush, P.FUSE_FSYNC: self.op_fsync, P.FUSE_CREATE: self.op_create, P.FUSE_LSEEK: self.op_lseek,
            P.FUSE_OPENDIR: self.op_opendir, P.FUSE_READDIR: self.op_readdir, P.FUSE_RELEASEDIR: self.op_releasedir,
            P.FUSE_FSYNCDIR: self.op_ok, P.FUSE_STATFS: self.op_statfs, P.FUSE_ACCESS: self.op_ok,
            P.FUSE_INTERRUPT: self.op_noreply,
            P.FUSE_SYMLINK: self.op_perm, P.FUSE_LINK: self.op_perm, P.FUSE_READLINK: self.op_inval,
        }

    def _entry(self, nodeid, attr):
        return P.pack_entry_out(nodeid, 0, self._attr(attr), ENTRY_TTL, ATTR_TTL)

    @staticmethod
    def _attr(a):
        return P.pack_attr(a.ino, a.size, a.mode, a.nlink, a.uid, a.gid, a.atime_ns, a.mtime_ns, a.ctime_ns)

    def op_init(self, req):
        major, minor, max_readahead, flags = P.parse_init_in(req.body)
        if major < P.KERNEL_MAJOR:
            raise OSError(errno.EPROTO, "kernel protocol too old")
        self.minor = min(minor, P.OUR_MINOR)
        use = WANTED_INIT_FLAGS & flags
        out = P.pack_init_out(self.minor, min(max_readahead, MAX_WRITE), use, 16, 12, MAX_WRITE, 1, MAX_WRITE // 4096)
        self._init_done.set()
        log.debug("kernel protocol %d.%d, flags %#x, using %#x", major, minor, flags, use)
        return out

    def op_destroy(self, req):
        self._gone.set()
        return None

    def op_ok(self, req):
        return None

    def op_noreply(self, req):
        return NOREPLY

    def op_perm(self, req):
        raise OSError(errno.EPERM, "links are not stored in a vault")

    def op_inval(self, req):
        raise OSError(errno.EINVAL, "not a link")

    def op_lookup(self, req):
        name, _ = P.cstring(req.body)
        node, attr = self.fs.lookup(req.nodeid, name)
        return self._entry(node, attr)

    def op_forget(self, req):
        (n,) = P.FORGET_IN.unpack_from(req.body)
        self.fs.forget(req.nodeid, n)
        return NOREPLY

    def op_batch_forget(self, req):
        count, _ = P.BATCH_FORGET_IN.unpack_from(req.body)
        off = P.BATCH_FORGET_IN.size
        for _ in range(count):
            nodeid, n = P.FORGET_ONE.unpack_from(req.body, off)
            off += P.FORGET_ONE.size
            self.fs.forget(nodeid, n)
        return NOREPLY

    def op_getattr(self, req):
        return P.pack_attr_out(self._attr(self.fs.getattr(req.nodeid)), ATTR_TTL)

    def op_setattr(self, req):
        (valid, _pad, fh, size, _lock, _at, mt, _ct, _atn, mtn, _ctn, mode, _u4, uid, gid, _u5) = P.SETATTR_IN.unpack_from(req.body)
        kw = {}
        if valid & P.FATTR_MODE:
            kw["mode"] = mode & 0o7777
        if valid & P.FATTR_UID:
            kw["uid"] = uid
        if valid & P.FATTR_GID:
            kw["gid"] = gid
        if valid & P.FATTR_SIZE:
            kw["size"] = size
        if valid & P.FATTR_MTIME_NOW:
            kw["mtime_ns"] = time.time_ns()
        elif valid & P.FATTR_MTIME:
            kw["mtime_ns"] = mt * 1_000_000_000 + mtn
        if valid & P.FATTR_FH:
            kw["fh"] = fh
        if valid & P.FATTR_KILL_SUIDGID:
            kw["kill_suidgid"] = True
        a = self.fs.setattr(req.nodeid, **kw)
        return P.pack_attr_out(self._attr(a), ATTR_TTL)

    def op_mknod(self, req):
        mode, _rdev, _umask, _pad = P.MKNOD_IN.unpack_from(req.body)
        name, _ = P.cstring(req.body, P.MKNOD_IN.size)
        node, attr = self.fs.mknod(req.nodeid, name, mode)
        return self._entry(node, attr)

    def op_mkdir(self, req):
        mode, _umask = P.MKDIR_IN.unpack_from(req.body)
        name, _ = P.cstring(req.body, P.MKDIR_IN.size)
        node, attr = self.fs.mkdir(req.nodeid, name, mode)
        return self._entry(node, attr)

    def op_unlink(self, req):
        name, _ = P.cstring(req.body)
        self.fs.unlink(req.nodeid, name)

    def op_rmdir(self, req):
        name, _ = P.cstring(req.body)
        self.fs.rmdir(req.nodeid, name)

    def op_rename(self, req):
        (newdir,) = P.RENAME_IN.unpack_from(req.body)
        old, off = P.cstring(req.body, P.RENAME_IN.size)
        new, _ = P.cstring(req.body, off)
        self.fs.rename(req.nodeid, old, newdir, new, 0)

    def op_rename2(self, req):
        newdir, flags, _pad = P.RENAME2_IN.unpack_from(req.body)
        old, off = P.cstring(req.body, P.RENAME2_IN.size)
        new, _ = P.cstring(req.body, off)
        self.fs.rename(req.nodeid, old, newdir, new, flags)

    def op_open(self, req):
        flags, _of = P.OPEN_IN.unpack_from(req.body)
        fh = self.fs.open(req.nodeid, flags)
        read_only = flags & os.O_ACCMODE == os.O_RDONLY
        return P.OPEN_OUT.pack(fh, P.FOPEN_NOFLUSH if read_only else 0, 0)

    def op_create(self, req):
        flags, mode, _umask, _of = P.CREATE_IN.unpack_from(req.body)
        name, _ = P.cstring(req.body, P.CREATE_IN.size)
        node, attr, fh = self.fs.create(req.nodeid, name, mode, flags)
        return [self._entry(node, attr), P.OPEN_OUT.pack(fh, 0, 0)]

    def op_read(self, req):
        fh, offset, size, _rf, _lo, _fl, _pad = P.READ_IN.unpack_from(req.body)
        return self.fs.read(fh, offset, size)

    def op_write(self, req):
        fh, offset, size, _wf, _lo, _fl, _pad = P.WRITE_IN.unpack_from(req.body)
        start = P.WRITE_IN.size
        if len(req.body) < start + size:
            raise OSError(errno.EINVAL, "short write request")
        n = self.fs.write(fh, offset, req.body[start:start + size])
        return P.WRITE_OUT.pack(n, 0)

    def op_release(self, req):
        fh = P.RELEASE_IN.unpack_from(req.body)[0]
        self.fs.release(fh)

    def op_flush(self, req):
        fh = P.FLUSH_IN.unpack_from(req.body)[0]
        self.fs.flush(fh)

    def op_fsync(self, req):
        fh = P.FSYNC_IN.unpack_from(req.body)[0]
        self.fs.fsync(fh)

    def op_lseek(self, req):
        fh, offset, whence, _pad = P.LSEEK_IN.unpack_from(req.body)
        return P.LSEEK_OUT.pack(self.fs.lseek(fh, offset, whence))

    def op_opendir(self, req):
        fh = self.fs.opendir(req.nodeid)
        return P.OPEN_OUT.pack(fh, 0, 0)

    def op_readdir(self, req):
        fh, offset, size, _rf, _lo, _fl, _pad = P.READ_IN.unpack_from(req.body)
        entries = self.fs.readdir(fh)
        out, used = [], 0
        for i in range(offset, len(entries)):
            name, ino, dtype = entries[i]
            need = P.dirent_size(len(name))
            if used + need > size:
                break
            out.append(P.pack_dirent(ino, i + 1, dtype, name))
            used += need
        return b"".join(out)

    def op_releasedir(self, req):
        fh = P.RELEASE_IN.unpack_from(req.body)[0]
        self.fs.releasedir(fh)

    def op_statfs(self, req):
        blocks, bfree, bavail, files, ffree, bsize, namelen, frsize = self.fs.statfs()
        return P.pack_statfs(blocks, bfree, bavail, files, ffree, bsize, namelen, frsize)


def _expected_exceptions():
    from .errors import FormatError, IntegrityError, PVaultError
    return (IntegrityError, FormatError, PVaultError)


_EXPECTED = _expected_exceptions()


def install_signal_handlers(callback):
    """Call `callback()` (from a normal thread, not inside the handler) on SIGTERM, SIGINT and SIGHUP."""
    ev = threading.Event()

    def handler(signum, _frame):
        ev.set()

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, handler)

    def watch():
        ev.wait()
        callback()
    t = threading.Thread(target=watch, daemon=True)
    t.start()
    return ev
