"""A small D-Bus connection in plain Python for the tests: calls, answers, signals and objects of one's own. PrivOS has no Python binding for D-Bus, and the tests
in the VM have to speak it: as an app that asks for a file, as a program that plays music.

    bus = Bus()                                                     # the session bus ($DBUS_SESSION_BUS_ADDRESS), or Bus('unix:path=...')
    bus.call('org.x', '/org/x', 'org.x.Iface', 'Method', 's', ('text',))    -> [what comes back]
    V('u', 1) is a variant; a dictionary a{sv} is {'key': V('s', 'text')}; an answer has the plain values of its variants (bus.typed = True: V objects).
    Bus(files=True): open files can come along; they wait in bus.files, and an 'h' of an answer is the place in the ones that came with it."""
import os
import re
import socket
import struct
import time

FIXED = {'y': ('B', 1), 'n': ('h', 2), 'q': ('H', 2), 'i': ('i', 4), 'u': ('I', 4), 'x': ('q', 8), 't': ('Q', 8), 'd': ('d', 8), 'h': ('I', 4)}
CALL, ANSWER, ERROR, SIGNAL = 1, 2, 3, 4


class V:
    def __init__(self, sig, value):
        self.sig, self.value = sig, value

    def __eq__(self, other):
        return isinstance(other, V) and (self.sig, self.value) == (other.sig, other.value)

    def __repr__(self):
        return 'V(%r, %r)' % (self.sig, self.value)


class DBusError(Exception):
    def __init__(self, name, text=''):
        super().__init__('%s: %s' % (name, text))
        self.name = name


def types(sig):
    """'sa{sv}u' -> ['s', 'a{sv}', 'u']"""
    out, i = [], 0
    while i < len(sig):
        j = i
        while sig[j] == 'a':
            j += 1
        if sig[j] in '({':
            depth = 0
            while True:
                depth += (sig[j] in '({') - (sig[j] in ')}')
                if depth == 0:
                    break
                j += 1
        out.append(sig[i:j + 1])
        i = j + 1
    return out


def align(t):
    return FIXED[t][1] if t in FIXED else 1 if t in 'gv' else 8 if t[0] in '({' else 4


class Out:
    def __init__(self):
        self.b = bytearray()

    def pad(self, n):
        self.b += b'\0' * (-len(self.b) % n)

    def put(self, t, v):
        self.pad(align(t))
        if t in FIXED:
            self.b += struct.pack('<' + FIXED[t][0], v)
        elif t == 'b':
            self.b += struct.pack('<I', 1 if v else 0)
        elif t in 'so':
            data = v.encode()
            self.b += struct.pack('<I', len(data)) + data + b'\0'
        elif t == 'g':
            self.b += bytes([len(v)]) + v.encode() + b'\0'
        elif t == 'v':
            self.put('g', v.sig)
            self.put(v.sig, v.value)
        elif t[0] == '(':
            for x, y in zip(types(t[1:-1]), v):
                self.put(x, y)
        elif t[0] == 'a':
            at = len(self.b)
            self.b += b'\0\0\0\0'
            self.pad(align(t[1:]))
            start = len(self.b)
            if t[1] == '{':
                k, w = types(t[2:-1])
                for key, value in v.items():
                    self.pad(8)
                    self.put(k, key)
                    self.put(w, value)
            else:
                for x in v:
                    self.put(t[1:], x)
            struct.pack_into('<I', self.b, at, len(self.b) - start)


class In:
    def __init__(self, data, order, typed=False):
        self.b, self.o, self.i, self.typed = data, order, 0, typed

    def pad(self, n):
        self.i += -self.i % n

    def num(self, f, n):
        v = struct.unpack_from(self.o + f, self.b, self.i)[0]
        self.i += n
        return v

    def get(self, t):
        self.pad(align(t))
        if t in FIXED:
            return self.num(*FIXED[t])
        if t == 'b':
            return self.num('I', 4) != 0
        if t in 'sog':
            n = self.num('B', 1) if t == 'g' else self.num('I', 4)
            v = self.b[self.i:self.i + n].decode('utf-8', 'replace')
            self.i += n + 1
            return v
        if t == 'v':
            sig = self.get('g')
            return V(sig, self.get(sig)) if self.typed else self.get(sig)
        if t[0] == '(':
            return tuple(self.get(x) for x in types(t[1:-1]))
        n = self.num('I', 4)
        self.pad(align(t[1:]))
        end = self.i + n
        if t[1] == '{':
            k, w = types(t[2:-1])
            out = {}
            while self.i < end:
                self.pad(8)
                key = self.get(k)
                out[key] = self.get(w)
            return out
        out = []
        while self.i < end:
            out.append(self.get(t[1:]))
        return bytes(out) if t == 'ay' else out


class Message:
    def __init__(self, kind, serial, head, args):
        self.kind, self.serial, self.args = kind, serial, args
        self.path, self.iface, self.member, self.error, self.answers, self.sender = (head.get(i) for i in (1, 2, 3, 4, 5, 7))


class Bus:
    def __init__(self, address=None, files=False):
        address = address or os.environ['DBUS_SESSION_BUS_ADDRESS']
        self.s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        m = re.search(r'unix:(?:.*,)?(path|abstract)=([^,;]+)', address)
        self.s.connect(m.group(2) if m.group(1) == 'path' else '\0' + m.group(2))
        self.s.sendall(b'\0AUTH EXTERNAL ' + str(os.getuid()).encode().hex().encode() + b'\r\n')
        if not self.s.recv(512).startswith(b'OK'):
            raise DBusError('auth')
        self.files = [] if files else None
        if files:
            self.s.sendall(b'NEGOTIATE_UNIX_FD\r\n')
            if not self.s.recv(512).startswith(b'AGREE_UNIX_FD'):
                raise DBusError('files')
        self.s.sendall(b'BEGIN\r\n')
        self.data, self.serial, self.waiting, self.typed = b'', 0, [], False
        self.name = self.call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'Hello')[0]

    def send(self, kind, head, sig='', args=(), flags=0):
        body = Out()
        for t, v in zip(types(sig), args):
            body.put(t, v)
        if sig:
            head = dict(head, **{'8': V('g', sig)})
        self.serial += 1
        o = Out()
        o.b += struct.pack('<cBBBII', b'l', kind, flags, 1, len(body.b), self.serial)
        o.put('a(yv)', [(int(k), v) for k, v in head.items()])
        o.pad(8)
        self.s.sendall(bytes(o.b + body.b))
        return self.serial

    def read(self, timeout=None):
        """the next message, or None"""
        end = None if timeout is None else time.monotonic() + timeout
        while True:
            if len(self.data) >= 16:
                order = '<' if self.data[:1] == b'l' else '>'
                body, serial, fields = struct.unpack_from(order + 'III', self.data, 4)
                start = 16 + fields + (-fields % 8)
                if len(self.data) >= start + body:
                    r = In(self.data[:start], order)
                    r.i = 12
                    head = dict(r.get('a(yv)'))
                    b = In(self.data[start:start + body], order, self.typed)
                    args = [b.get(t) for t in types(head.get(8, ''))]
                    kind = self.data[1]
                    self.data = self.data[start + body:]
                    return Message(kind, serial, head, args)
            self.s.settimeout(None if end is None else max(0.001, end - time.monotonic()))
            try:
                if self.files is None:
                    more = self.s.recv(65536)
                else:
                    more, fds, _, _ = socket.recv_fds(self.s, 65536, 16)
                    self.files += fds
            except (TimeoutError, socket.timeout):
                return None
            if not more:
                raise EOFError('the bus has closed the connection')
            self.data += more

    def next(self, timeout=None):
        """the next message that nobody has looked at yet"""
        return self.waiting.pop(0) if self.waiting else self.read(timeout)

    def call(self, dest, path, iface, member, sig='', args=(), timeout=25):
        n = self.send(CALL, {'1': V('o', path), '2': V('s', iface), '3': V('s', member), '6': V('s', dest)}, sig, args)
        end = time.monotonic() + timeout
        while True:
            m = self.read(max(0.001, end - time.monotonic()))
            if m is None:
                raise DBusError('timeout', member)
            if m.answers == n:
                if m.kind == ERROR:
                    raise DBusError(m.error, m.args[0] if m.args else '')
                return m.args
            self.waiting.append(m)

    def own(self, name):
        return self.call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'RequestName', 'su', (name, 4))[0] == 1

    def answer(self, m, sig='', args=()):
        self.send(ANSWER, {'5': V('u', m.serial), '6': V('s', m.sender)}, sig, args, 1)

    def refuse(self, m, name='org.freedesktop.DBus.Error.UnknownMethod', text=''):
        self.send(ERROR, {'4': V('s', name), '5': V('u', m.serial), '6': V('s', m.sender)}, 's', (text,), 1)

    def signal(self, path, iface, member, sig='', args=(), dest=None):
        self.send(SIGNAL, dict({'1': V('o', path), '2': V('s', iface), '3': V('s', member)}, **({'6': V('s', dest)} if dest else {})), sig, args, 1)
