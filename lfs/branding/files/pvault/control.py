"""A small control socket for a mounted vault.

While a vault is mounted, the helper process holds it open (and locked): no other program can open it. This socket lets other programs of
the same user ask the helper for the things that need the unlocked vault: a status line and a consistent backup. One JSON object per line
in, one per line out. The socket lives in a private folder (0700) as a 0600 file, and the helper also checks the user id of every peer.
It never hands out keys, passwords or file contents.
"""
import errno
import hashlib
import json
import os
import socket
import stat
import struct
import tempfile
import threading

MAX_LINE = 1 << 16


class ControlError(OSError):
    """No helper answers for this vault, or it refused / failed the request."""


def socket_path(vault_path, runtime_dir=None):
    base = runtime_dir or os.environ.get("XDG_RUNTIME_DIR") or os.path.join(tempfile.gettempdir(), "pvault-%d" % os.getuid())
    key = hashlib.sha256(os.path.realpath(vault_path).encode("utf-8", "surrogateescape")).hexdigest()[:20]
    return os.path.join(base, "pvault", key + ".sock")


def _private_dir(path):
    """Make the folder (0700, ours) or refuse: a socket in a folder others can write to could be replaced."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    d = os.path.dirname(path)
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ControlError(errno.EPERM, "the folder %s is not private to this user" % d)


def _read_line(conn):
    buf = b""
    while b"\n" not in buf:
        chunk = conn.recv(4096)
        if not chunk:
            break
        buf += chunk
        if len(buf) > MAX_LINE:
            raise ValueError("request too long")
    return buf.split(b"\n", 1)[0]


class ControlServer:
    def __init__(self, vault, path, *, mountpoint=None, fs=None):
        self.vault, self.path, self.mountpoint, self.fs = vault, path, mountpoint, fs
        self._sock = None
        self._thread = None
        self._stopping = False

    def start(self):
        _private_dir(self.path)
        if os.path.exists(self.path):
            try:
                request_path(self.path, {"cmd": "status"}, timeout=3)
            except ControlError:
                os.unlink(self.path)                                  # left by a helper that did not clean up
            else:
                raise ControlError(errno.EADDRINUSE, "another helper already serves this vault")
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        old = os.umask(0o177)
        try:
            s.bind(self.path)
        finally:
            os.umask(old)
        os.chmod(self.path, 0o600)
        s.listen(4)
        self._sock = s
        self._thread = threading.Thread(target=self._accept_loop, name="control", daemon=True)
        self._thread.start()

    def stop(self):
        self._stopping = True
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        try:
            os.unlink(self.path)
        except OSError:
            pass

    def _accept_loop(self):
        while not self._stopping:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), name="control-client", daemon=True).start()

    def _serve(self, conn):
        with conn:
            conn.settimeout(30)
            try:
                _pid, uid, _gid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
                if uid != os.geteuid():
                    return                                            # not ours: no answer at all
                req = json.loads(_read_line(conn).decode("utf-8"))
                conn.settimeout(None)                                 # a backup may take a while
                reply = self.handle(req)
            except Exception as e:                                    # noqa: BLE001  (any failure becomes an answer, never a crash)
                reply = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
            try:
                conn.sendall(json.dumps(reply).encode("utf-8") + b"\n")
            except OSError:
                pass

    def handle(self, req):
        if not isinstance(req, dict):
            raise ValueError("a request is a JSON object")
        cmd = req.get("cmd")
        v = self.vault
        if cmd == "status":
            return {"ok": True, "generation": v.generation, "readonly": v.readonly, "mountpoint": self.mountpoint,
                    "vault": v.path, "pid": os.getpid()}
        if cmd == "snapshot":
            dest = req.get("dest")
            if not isinstance(dest, str) or not os.path.isabs(dest):
                raise ValueError("dest must be an absolute path")
            gen, count, size = v.snapshot_to(dest, link=bool(req.get("link")), verify=True)
            return {"ok": True, "generation": gen, "objects": count, "bytes": size, "verified": not req.get("link")}
        raise ValueError("unknown command %r" % (cmd,))


def request_path(path, message, *, timeout=600):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path)
        s.sendall(json.dumps(message).encode("utf-8") + b"\n")
        line = _read_line(s)
    except (OSError, socket.timeout) as e:
        raise ControlError(getattr(e, "errno", None) or errno.ECONNREFUSED, "no helper answers at %s: %s" % (path, e)) from e
    finally:
        s.close()
    if not line:
        raise ControlError(errno.ECONNRESET, "the helper closed the connection without an answer")
    try:
        reply = json.loads(line.decode("utf-8"))
    except ValueError as e:
        raise ControlError(errno.EPROTO, "the helper sent something unreadable") from e
    if not isinstance(reply, dict):
        raise ControlError(errno.EPROTO, "the helper sent something unreadable")
    return reply


def request(vault_path, message, *, timeout=600, runtime_dir=None):
    """Ask the helper that serves `vault_path`. Raises ControlError if none does; a refused request comes back as {"ok": False, ...}."""
    return request_path(socket_path(vault_path, runtime_dir), message, timeout=timeout)
