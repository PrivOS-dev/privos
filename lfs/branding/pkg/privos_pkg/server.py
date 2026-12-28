"""The root side of privos-pkg for the desktop user (no sudo, no polkit, no setuid): a systemd socket /run/privos/pkg.sock that only the
group "pkgctl" can reach starts one copy of handler.py per connection, as root. A connection is a session:

    request   one JSON object on one line (at most 64 KiB), optionally with open files attached (SCM_RIGHTS)
    answer    any number of {"event": ...} lines (progress), then ONE line {"ok": true, ...} or {"ok": false, "error": CODE, "params": {...}}

    {"op": "hello"}                                       protocol version
    {"op": "auth", "password": "..."}                     root's password; with the brake of the Gateway panel (2 s a guess, 5 = a minute)
    {"op": "install", "opts": {...}}  + 1 file            install / upgrade the package in the attached file
    {"op": "remove", "names": ["hello"]}
    {"op": "repair"}
    {"op": "key-add", "name": "mykey", "pem": "..."}      {"op": "key-remove", "name": "mykey"}
    {"op": "repo-add", "name": "usb", "location": "/mnt/usb/repo"}      {"op": "repo-remove", "name": "usb"}
    {"op": "repo-store", "name": "usb"} + 2 files          the list and its signature, fetched by the caller

Everything but hello and auth needs the password first. The package is never given as a PATH: the caller opens the file as himself and
hands over the open file, so root can only read what he could read, and the file cannot be exchanged between the check and the use.
The helper does not touch the network (the caller downloads); it runs no program but openssl (to check a signature)."""
import json
import os
import socket
import stat
import struct
import time

from . import PROTO, repo, store
from .core import KEYNAME_RE, NAME_RE, Limits
from .errors import PkgError

MAX_LINE = 65536
MAX_FDS = 2
IDLE, AUTHED_IDLE, MAX_REQUESTS = 120, 900, 400
PRIVILEGED = {'install', 'remove', 'repair', 'key-add', 'key-remove', 'repo-add', 'repo-remove', 'repo-store'}


def peer_uid(conn):
    return struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))[1]


def read_request(conn):
    """-> (request dict, [fds]) or None at the end of the connection. Raises PkgError for what cannot be a request (the caller then ends
    the connection: the framing is lost); closes the files it was given in that case. A request is ONE line; the caller waits for the
    answer before it sends the next, so anything after the line is refused."""
    data, fds = b'', []
    try:
        while b'\n' not in data:
            if len(data) > MAX_LINE:
                raise PkgError('bad-request')
            msg, new, flags, _ = socket.recv_fds(conn, 4096, MAX_FDS)
            fds.extend(new)
            if flags & socket.MSG_CTRUNC or len(fds) > MAX_FDS:
                raise PkgError('bad-request')
            if not msg:
                if not data and not fds:
                    return None
                raise PkgError('bad-request')
            data += msg
        line, rest = data.split(b'\n', 1)
        if len(line) > MAX_LINE or rest:
            raise PkgError('bad-request')
        try:
            req = json.loads(line.decode('utf-8'))
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise PkgError('bad-request')
        if not isinstance(req, dict) or not isinstance(req.get('op'), str):
            raise PkgError('bad-request')
        out, fds = fds, []
        return req, out
    finally:
        for fd in fds:
            os.close(fd)


def read_fd(fd, limit):
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
        raise PkgError('bad-request')
    out = b''
    while len(out) <= limit:
        chunk = os.pread(fd, 1 << 16, len(out))
        if not chunk:
            return out
        out += chunk
    raise PkgError('bad-request')


def clean_opts(o):
    if o is None:
        return {}
    if not isinstance(o, dict):
        raise PkgError('bad-request')
    out = {}
    for k in ('reinstall', 'allow_downgrade'):
        if k in o:
            if not isinstance(o[k], bool):
                raise PkgError('bad-request')
            out[k] = o[k]
    if 'reason' in o:
        if o['reason'] not in ('explicit', 'dependency'):
            raise PkgError('bad-request')
        out['reason'] = o['reason']
    if 'source' in o:
        if not isinstance(o['source'], str) or len(o['source']) > 100 or not o['source'].isprintable():
            raise PkgError('bad-request')
        out['source'] = o['source']
    return out


class Session:
    def __init__(self, conn, env, auth, log=lambda *a: None, who=0):
        self.conn, self.env, self.auth, self.log, self.who = conn, env, auth, log, who
        self.authed = False
        self.gone = False

    def send(self, obj):
        self.conn.sendall((json.dumps(obj, separators=(',', ':')) + '\n').encode('utf-8'))

    def event(self, kind, **kw):
        """progress for the caller. If the caller has gone away the installation is NOT stopped half way: it finishes, nobody listens."""
        if self.gone:
            return
        d = {'event': kind}
        d.update({k: v for k, v in kw.items() if isinstance(v, (str, int))})
        try:
            self.send(d)
        except OSError:
            self.gone = True

    # -------------------------------------------------------------------------------------------------------- operations
    def op_hello(self, req, fds):
        return {'proto': PROTO, 'pending': os.path.exists(self.env.journal_path), 'auth': self.authed}

    def op_auth(self, req, fds):
        try:
            self.auth.check(req.get('password'))
        except PkgError as e:
            self.log('uid %d: root password refused (%s)' % (self.who, e.code))        # never the password itself
            raise
        self.authed = True
        self.log('uid %d: root password accepted' % self.who)
        return {}

    def op_install(self, req, fds):
        if len(fds) != 1:
            raise PkgError('bad-request')
        rec = store.install(self.env, fds[0], clean_opts(req.get('opts')), self.event)
        self.log('uid %d: installed %s %s' % (self.who, rec.name, rec.version))
        return {'name': rec.name, 'version': rec.version}

    def op_remove(self, req, fds):
        names = req.get('names')
        if not isinstance(names, list) or not names or len(names) > 50 or not all(isinstance(n, str) and NAME_RE.match(n) for n in names):
            raise PkgError('bad-request')
        store.remove(self.env, names, self.event)
        self.log('uid %d: removed %s' % (self.who, ' '.join(names)))
        return {}

    def op_repair(self, req, fds):
        report = store.repair(self.env, self.event)
        self.log('uid %d: repair, %d findings' % (self.who, len(report)))
        return {'report': [[a, b] for a, b in report]}

    def op_key_add(self, req, fds):
        name, pem = req.get('name'), req.get('pem')
        if not isinstance(name, str) or not KEYNAME_RE.match(name) or not isinstance(pem, str):
            raise PkgError('bad-request')
        k = store.key_add(self.env, name, pem)
        self.log('uid %d: trusts the key %s (%s)' % (self.who, name, k.fingerprint))
        return {'keyid': k.keyid}

    def op_key_remove(self, req, fds):
        name = req.get('name')
        if not isinstance(name, str) or not KEYNAME_RE.match(name):
            raise PkgError('bad-request')
        store.key_remove(self.env, name)
        self.log('uid %d: no longer trusts the key %s' % (self.who, name))
        return {}

    def op_repo_add(self, req, fds):
        name, loc = req.get('name'), req.get('location')
        if not isinstance(name, str) or not isinstance(loc, str):
            raise PkgError('bad-request')
        repo.repo_add(self.env, name, loc)
        self.log('uid %d: repository %s added (%s)' % (self.who, name, loc[:200]))
        return {}

    def op_repo_remove(self, req, fds):
        name = req.get('name')
        if not isinstance(name, str):
            raise PkgError('bad-request')
        repo.repo_remove(self.env, name)
        self.log('uid %d: repository %s removed' % (self.who, name[:50]))
        return {}

    def op_repo_store(self, req, fds):
        name = req.get('name')
        if not isinstance(name, str) or len(fds) != 2:
            raise PkgError('bad-request')
        raw, sig = read_fd(fds[0], repo.MAX_INDEX), read_fd(fds[1], Limits.signature)
        serial, n = repo.store_index(self.env, name, raw, sig)
        self.log('uid %d: list %d of the repository %s stored (%d packages)' % (self.who, serial, name, n))
        return {'serial': serial, 'packages': n}

    OPS = {'hello': op_hello, 'auth': op_auth, 'install': op_install, 'remove': op_remove, 'repair': op_repair, 'key-add': op_key_add,
           'key-remove': op_key_remove, 'repo-add': op_repo_add, 'repo-remove': op_repo_remove, 'repo-store': op_repo_store}

    def handle(self, req, fds):
        op = req['op']
        fn = self.OPS.get(op)
        if fn is None:
            raise PkgError('bad-request')
        if op in PRIVILEGED and not self.authed:
            raise PkgError('need-auth')
        reply = {'ok': True}
        reply.update(fn(self, req, fds))
        return reply


def serve(conn, env, auth, allowed=None, who=None, log=lambda *a: None):
    """one connection from first request to the end. allowed: who may talk to us (a function of the uid); who: the uid of the caller."""
    who = peer_uid(conn) if who is None else who
    s = Session(conn, env, auth, log, who)
    permitted = allowed is None or allowed(who)
    try:
        for _ in range(MAX_REQUESTS):
            conn.settimeout(AUTHED_IDLE if s.authed else IDLE)
            fds = []
            try:
                got = read_request(conn)
                if got is None:
                    return
                req, fds = got
                if not permitted:
                    s.send(PkgError('forbidden').to_dict())
                    return
                if req['op'] == 'bye':
                    s.send({'ok': True})
                    return
                try:
                    conn.settimeout(None)                # a long installation: the caller waits as long as it takes
                    reply = s.handle(req, fds)
                except PkgError as e:
                    reply = e.to_dict()
                except Exception as e:                   # never leave the caller hanging, never show internals
                    log('internal error: %s: %s' % (type(e).__name__, str(e)[:200]))
                    reply = PkgError('internal').to_dict()
                if s.gone:
                    return
                s.send(reply)
            except PkgError as e:                         # the request was no request: say so and end the connection
                try:
                    s.send(e.to_dict())
                except OSError:
                    pass
                return
            except (socket.timeout, OSError):
                return
            finally:
                for fd in fds:
                    os.close(fd)
    finally:
        try:
            conn.close()
        except OSError:
            pass
