#!/usr/bin/python3 -I
"""privos vpn-daita (runs as the user privos-vpn, who has no rights at all): the first tunnel of the VPN, when DAITA is on.

DAITA is Mullvad's: between this computer and the first server every packet gets the same size, and there are dummies between them, so that somebody on the
line cannot tell from the pattern what goes on inside. The WireGuard of the kernel cannot do that; privos-daita can (GotaTun, by Mullvad). This program tells
it what to do:

 1. a tunnel with the key of this computer that carries nothing but a question to the server's own service (10.64.0.1, port 1337);
 2. the question: DAITA, please, for this new public key. The answer says when to send dummies;
 3. the tunnel with the new key and with DAITA. Only from here on everything else may use it;
 4. then the tunnel is looked after. A server forgets the new key when it hears nothing for a while, or when it starts anew: then all of this from 1.

As long as it does not work, nothing gets out: the firewall knows no other way (vpn-net), and a tunnel that is not ready carries nothing else.

The settings come from vpn-net, by way of systemd: device, address and port of the server, its key, the key of this computer. How it goes stands in
/run/privos-daita/state for vpn-handler (JSON, no secrets). The service speaks gRPC over HTTP/2; here are only the few words of it that one question needs."""
import base64, fcntl, json, os, re, select, socket, struct, subprocess, sys, time

TOOL = '/usr/lib/privos/privos-daita'
STATE = '/run/privos-daita/state'
SERVICE = ('10.64.0.1', 1337)
SIZE = 1380                                                  # of the biggest packet in the tunnel (vpn-net). Every one is made that big, which makes 1440 bytes on the line
QUESTION = '/ephemeralpeer.EphemeralPeer/RegisterPeerV1'
MOST = 1 << 20                                               # an answer that is longer is none


class Problem(Exception):
    """silent: nothing comes back. refused: the server gives no DAITA. broken: something on this computer"""


# ------------------------------------------------------------------------------------------------------- one question in gRPC
def frame(kind, flags, stream, body=b''):
    return struct.pack('>I', len(body))[1:] + bytes([kind, flags]) + struct.pack('>I', stream) + body


def header(name, value):
    return b'\0' + bytes([len(name)]) + name.encode() + bytes([len(value)]) + value.encode()       # (as it is: no table, not compressed)


def call(s, path, message, wait=15):
    """a question on a connection of its own -> the answer. What the headers of the answer say is not read: without a message in it, it is a refusal"""
    end = time.monotonic() + wait
    s.sendall(b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n' + frame(4, 0, 0, struct.pack('>HIHI', 2, 0, 4, MOST)) + frame(8, 0, 0, struct.pack('>I', MOST))
              + frame(1, 4, 1, b''.join(header(*h) for h in ((':method', 'POST'), (':scheme', 'http'), (':path', path), (':authority', '%s:%d' % SERVICE),
                                                             ('te', 'trailers'), ('content-type', 'application/grpc'))))
              + frame(0, 1, 1, b'\0' + struct.pack('>I', len(message)) + message))
    raw, data, over = b'', b'', False
    while not over:
        while len(raw) < 9 or len(raw) < 9 + int.from_bytes(raw[:3], 'big'):
            s.settimeout(max(0.1, end - time.monotonic()))
            more = s.recv(65536)
            if not more or time.monotonic() > end:
                raise Problem('silent')
            raw += more
        size, kind, flags, stream = int.from_bytes(raw[:3], 'big'), raw[3], raw[4], int.from_bytes(raw[5:9], 'big') & 0x7fffffff
        body, raw = raw[9:9 + size], raw[9 + size:]
        if size > 16384 or len(data) > MOST:
            raise Problem('refused')
        if kind == 4 and not flags & 1:                      # SETTINGS: they are fine, whatever they are
            s.sendall(frame(4, 1, 0))
        elif kind == 6 and not flags & 1:                    # PING
            s.sendall(frame(6, 1, 0, body))
        elif kind == 7 or (kind == 3 and stream == 1):       # GOAWAY, RST_STREAM
            over = True
        elif kind in (0, 1) and stream == 1:                 # DATA, HEADERS
            if kind == 0:
                data += body[1:size - body[0]] if flags & 8 and size else body
            over = bool(flags & 1)
    if len(data) < 5 or data[0] or len(data) != 5 + int.from_bytes(data[1:5], 'big'):
        raise Problem('refused')
    return data[5:]


def number(n):
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    return bytes(out) + bytes([n])


def put(field, value):
    """one field of a protobuf message"""
    return number(field << 3 | 2) + number(len(value)) + value if isinstance(value, bytes) else number(field << 3) + number(value)


def fields(b):
    """a protobuf message -> its fields: (number, value), a value of 4 or 8 bytes or of any length as it is"""
    i = 0

    def take():
        nonlocal i
        n = shift = 0
        while True:
            byte, i = b[i], i + 1
            n |= (byte & 127) << shift
            shift += 7
            if byte < 128:
                return n
    while i < len(b):
        key = take()
        kind = key & 7
        if kind == 0:
            yield key >> 3, take()
            continue
        n = take() if kind == 2 else {1: 8, 5: 4}[kind]
        if i + n > len(b):
            raise IndexError
        yield key >> 3, b[i:i + n]
        i += n


def daita_please(parent, new):
    """asks the service of the server: DAITA for the public key `new`, please -> the lines for privos-daita"""
    question = put(1, parent) + put(2, new) + put(5, put(1, 2) + put(2, 2))       # version 2, for a WireGuard outside of the kernel on Linux, as much as is usual
    try:
        with socket.create_connection(SERVICE, 12) as s:
            answer = call(s, QUESTION, question)
        daita = next((v for n, v in fields(answer) if n == 2 and isinstance(v, bytes)), None)
        if daita is None:
            raise Problem('refused')
        machines, most = [], {2: 0.0, 3: 0.0}
        for n, v in fields(daita):
            if n == 1:
                machines.append(v.decode('ascii'))
            elif n in most:
                most[n] = struct.unpack('<d', v)[0]
    except OSError:
        raise Problem('silent')
    except (IndexError, KeyError, ValueError, TypeError, AttributeError, struct.error):
        raise Problem('refused')
    if len(machines) > 100 or not all(re.fullmatch(r'[A-Za-z0-9+/=]{3,}', m) for m in machines) or not all(0 <= f <= 1 for f in most.values()):
        raise Problem('refused')                             # (each of them becomes a line of its own: nothing else may get in with it)
    return ['daita_enable=1', *('daita_machine=' + m for m in machines), 'daita_max_decoy_frac=%r' % most[2], 'daita_max_delay_frac=%r' % most[3],
            'daita_max_delayed_packets=1024', 'daita_min_delay_capacity=50']


# ------------------------------------------------------------------------------------------------------- the tunnel
class Tunnel:
    """privos-daita and what is said to it. For another key it is started anew: that is quick, and nothing of the one before is left"""

    def __init__(self, way, key, allowed, more=()):
        device, server, port, peer = way
        self.tool = subprocess.Popen([TOOL, device], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        try:
            self.ask('set=1', 'private_key=' + key, 'public_key=' + peer, 'endpoint=%s:%s' % (server, port), 'persistent_keepalive_interval=25',
                     *('allowed_ip=' + a for a in allowed), *more)
        except Problem:
            self.__exit__()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.tool.kill()
        self.tool.wait()
        self.tool.stdin.close()
        self.tool.stdout.close()

    def ask(self, *lines):
        try:
            self.tool.stdin.write(('\n'.join(lines) + '\n\n').encode())
            text = b''
            while not text.endswith(b'\n\n'):
                more = os.read(self.tool.stdout.fileno(), 65536) if select.select([self.tool.stdout], [], [], 10)[0] else b''
                if not more:
                    raise Problem('broken')
                text += more
        except OSError:
            raise Problem('broken')
        answer = dict(line.split('=', 1) for line in text.decode().split('\n') if '=' in line)
        if answer.get('errno') != '0':
            raise Problem('broken')
        return answer

    def heard(self):
        """-> when the last handshake was, the bytes that came and went, and how many of them are only there because of DAITA"""
        a = {k: int(v) for k, v in self.ask('get=1').items() if v.isdigit()}
        return {'handshake': a.get('last_handshake_time_sec', 0), 'rx': a.get('rx_bytes', 0), 'tx': a.get('tx_bytes', 0),
                'extra': sum(a.get('daita_' + k, 0) for k in ('rx_padding_bytes', 'tx_padding_bytes', 'rx_decoy_packet_bytes', 'tx_decoy_packet_bytes'))}

    def answers(self, wait):
        """is the server there? Something goes into the tunnel; it does not matter what comes back"""
        came = self.heard()['rx']
        with socket.socket() as s:
            s.setblocking(False)
            s.connect_ex(SERVICE)
            for _ in range(wait * 5):
                time.sleep(0.2)
                if self.heard()['rx'] > came:
                    return True
        return False


def tell(what, more=None):
    with open(STATE + '.new', 'w') as f:
        json.dump({'what': what, 'handshake': 0, 'rx': 0, 'tx': 0, 'extra': 0, **(more or {})}, f)
    os.replace(STATE + '.new', STATE)


def size_of(device):
    """the size of the biggest packet that the device takes; 0: it is not there"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            return struct.unpack('16si', fcntl.ioctl(s, 0x8921, struct.pack('16si20x', device.encode(), 0))[:20])[1]       # SIOCGIFMTU
        except OSError:
            return 0


def slept():
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()


def key_of(what, text=''):
    out = subprocess.run([TOOL, what], input=text, capture_output=True, text=True, timeout=20).stdout.split()
    if not out or not all(re.fullmatch('[0-9a-f]{64}', k) for k in out):
        raise Problem('broken')
    return out


def live(way, key, allowed):
    """from the question to the moment when the server does not know us any more: ends with a Problem"""
    tell('asking')
    mine, public = key_of('--key')
    with Tunnel(way, key, [SERVICE[0] + '/32']):
        lines = daita_please(bytes.fromhex(key_of('--public', key)[0]), bytes.fromhex(public))
    with Tunnel(way, mine, [allowed, SERVICE[0] + '/32'], lines) as t:
        if not t.answers(15):
            raise Problem('silent')
        asleep, now = slept(), None
        while True:
            before, now = now, t.heard()
            if before is None:                               # (dummies that were made before the server had answered never went out)
                lost = max(0, now['extra'] - now['rx'] - now['tx'])
            tell('on', dict(now, extra=now['extra'] - lost))
            if before is None or now['rx'] != before['rx']:
                since, sent = time.monotonic(), now['tx']
            if slept() - asleep > 20:                        # the computer was asleep: the key is forgotten by now, do not wait to find out
                raise Problem('silent')
            # nothing comes any more. (WireGuard shakes hands every two minutes, also when nobody uses it; when something was sent, an answer is due earlier)
            if time.monotonic() - since > (20 if now['tx'] - sent > 1000 else 150) and not t.answers(12):
                raise Problem('silent')
            time.sleep(5)


def main():
    device, server, port, peer, key, allowed = open(os.environ['CREDENTIALS_DIRECTORY'] + '/settings').read().split()
    peer, key = (base64.b64decode(k).hex() for k in (peer, key))
    wait = 1
    while True:
        began = time.monotonic()
        try:
            for _ in range(100):                             # (at the start of the computer systemd-networkd makes the device about now, and gives it its size a moment later)
                if size_of(device) == SIZE:
                    break
                time.sleep(0.2)
            else:
                raise OSError('the device has the size %d' % size_of(device))
            live((device, server, port, peer), key, allowed)
        except Problem as e:
            what = str(e)
        except (OSError, subprocess.SubprocessError) as e:
            what = 'broken'
            print('vpn-daita: %r' % e, file=sys.stderr)
        if time.monotonic() - began > 120:
            wait = 1
        tell(what)
        pause = 60 if what == 'refused' else wait
        print('vpn-daita: %s; the next try is in %d seconds' % ({'silent': 'no answer from the server', 'refused': 'the server gives no DAITA'}.get(what, 'something is broken'),
                                                                pause), file=sys.stderr)
        time.sleep(pause)
        wait = min(wait * 2, 15)


if __name__ == '__main__':
    main()
