"""A small Tor control-protocol client for the PrivOS gateway tools (standard library only).
Tor's ControlSocket (/run/tor/control) takes no password: who may open the socket is decided by its file permissions."""
import socket

CONTROL = '/run/tor/control'


class TorError(Exception):
    pass


class Control:
    def __init__(self, path=CONTROL, timeout=4.0):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.settimeout(timeout)
        try:
            self.s.connect(path)
        except OSError as e:
            self.s.close()
            raise TorError('no control socket: %s' % e)
        self.buf = b''
        self.cmd('AUTHENTICATE ""')

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _line(self):
        while b'\r\n' not in self.buf:
            try:
                chunk = self.s.recv(65536)
            except OSError as e:
                raise TorError('control socket: %s' % e)
            if not chunk:
                raise TorError('control socket closed')
            self.buf += chunk
        line, self.buf = self.buf.split(b'\r\n', 1)
        return line.decode('utf-8', 'replace')

    def cmd(self, line):
        """Sends one command; -> list of (status, text) reply lines ('+' data blocks are joined with newlines)."""
        if '\r' in line or '\n' in line:
            raise TorError('bad command')
        self.s.sendall(line.encode() + b'\r\n')
        out = []
        while True:
            l = self._line()
            if len(l) < 4:
                raise TorError('bad reply: %r' % l)
            code, sep, text = l[:3], l[3], l[4:]
            if sep == '+':                                   # data block: until a line with a single dot
                data = []
                while True:
                    d = self._line()
                    if d == '.':
                        break
                    data.append(d[1:] if d.startswith('..') else d)
                out.append((code, text + '\n'.join(data)))
                continue
            out.append((code, text))
            if sep == ' ':
                break
        if not out or not out[-1][0].startswith('2'):
            raise TorError(' / '.join(t for _, t in out) or 'no reply')
        return out

    def getinfo(self, key):
        for _, text in self.cmd('GETINFO ' + key):
            if text.startswith(key + '='):
                return text[len(key) + 1:]
        return ''

    def signal(self, name):
        self.cmd('SIGNAL ' + name)
