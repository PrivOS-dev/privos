"""The caller's side of the helper (see server.py): connect to /run/privos/pkg.sock, ask for root's password, send requests."""
import errno
import json
import os
import socket

from . import PROTO
from .errors import PkgError, from_dict

SOCKET = '/run/privos/pkg.sock'


class Helper:
    def __init__(self, path=SOCKET, timeout=None, sock=None):
        self.path, self.timeout = path, timeout
        self.sock = sock                    # a connection that exists already (the tests)
        self.buf = b''

    def connect(self):
        if self.sock is None:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.connect(self.path)
            except OSError as e:
                s.close()
                raise PkgError('forbidden' if e.errno in (errno.EACCES, errno.EPERM) else 'no-service')
            s.settimeout(self.timeout)
            self.sock = s
        reply = self.call('hello')
        if reply.get('proto') != PROTO:
            raise PkgError('no-service')
        return reply

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def _line(self):
        while b'\n' not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise PkgError('no-service')
            self.buf += chunk
        line, self.buf = self.buf.split(b'\n', 1)
        return line

    def call(self, op, fds=(), on_event=None, **fields):
        """send one request (with open files attached) and wait for its answer; progress lines go to on_event(kind, **values).
        -> the answer dict; raises PkgError when the helper refused."""
        req = dict(fields, op=op)
        try:
            socket.send_fds(self.sock, [(json.dumps(req) + '\n').encode('utf-8')], list(fds))
            while True:
                try:
                    d = json.loads(self._line().decode('utf-8'))
                except ValueError:
                    raise PkgError('no-service')
                if not isinstance(d, dict):
                    raise PkgError('no-service')
                if 'event' in d:
                    if on_event:
                        on_event(d.pop('event'), **d)
                    continue
                if d.get('ok'):
                    return d
                raise from_dict(d)
        except (BrokenPipeError, ConnectionResetError):
            raise PkgError('no-service')

    def authenticate(self, password):
        self.call('auth', password=password)
