"""The net watcher (root side; apps-handler imports it): which app talks to which server right now, and how much it sends and gets.

Where the numbers come from: the firewall marks every connection with the number of the app that opened it (the map app_mark), and the kernel's
list of connections (conntrack) counts the bytes of each one in both directions. Names: a connection only knows an address. While somebody looks, the
answers to the computer's own name lookups are read along, and Tor says what the programs ask it for that speak to it directly (the browser).

Nothing is written down. It runs only while the window is open and forgets everything when it is closed; the numbers begin with the opening."""
import ctypes, json, os, select, socket, struct, time

PERIOD = 2.0
SOCKS_PORTS = (9050, 9150)
VIA_VPN = 0x80000000                           # the marks of connections (stage2/60-netmode.sh): the number of the app, with this bit when it used the VPN
OF_TOR, OF_TUNNEL = 0x40000001, 0x40000002     # the connections of Tor itself, and the packets of the tunnel
MAX_SERVERS = 40
CT_DESTROY = 1 << (3 - 1)                      # the group NFNLGRP_CONNTRACK_DESTROY


def attrs(b):
    i = 0
    while i + 4 <= len(b):
        n, t = struct.unpack_from('HH', b, i)
        if n < 4:
            return
        yield t & 0x3fff, b[i + 4:i + n]
        i += (n + 3) & ~3


def parse_flow(body):
    """the body of a ctnetlink message (after the nfgenmsg) -> dict, or None for what is not IPv4 TCP or UDP"""
    f = {'mark': 0, 'up': 0, 'down': 0, 'id': 0}
    for t, v in attrs(body):
        if t == 1:                                               # the tuple of the first packet: who asked whom
            for t2, v2 in attrs(v):
                if t2 == 1:
                    for t3, v3 in attrs(v2):
                        if t3 in (1, 2):
                            f['src' if t3 == 1 else 'dst'] = socket.inet_ntoa(v3[:4])
                elif t2 == 2:
                    for t3, v3 in attrs(v2):
                        if t3 == 1:
                            f['proto'] = v3[0]
                        elif t3 in (2, 3):
                            f['sport' if t3 == 2 else 'dport'] = struct.unpack('!H', v3[:2])[0]
        elif t == 8:
            f['mark'] = struct.unpack('!I', v[:4])[0]
        elif t in (9, 10):
            for t2, v2 in attrs(v):
                if t2 == 2:
                    f['up' if t == 9 else 'down'] = struct.unpack('!Q', v2[:8])[0]
        elif t == 12:
            f['id'] = struct.unpack('!I', v[:4])[0]
    return f if f.get('proto') in (6, 17) and 'dst' in f and 'dport' in f else None


def messages(data):
    """-> (type, body) of the netlink messages in one datagram"""
    while len(data) >= 16:
        n, t = struct.unpack_from('IH', data)
        if n < 16:
            return
        yield t, data[16:n]
        data = data[(n + 3) & ~3:]


def flows():
    """every connection of the moment"""
    out = []
    with socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 12) as s:
        s.settimeout(3)
        s.bind((0, 0))
        s.send(struct.pack('IHHIIBBH', 20, 0x0101, 0x301, 1, 0, socket.AF_INET, 0, 0))
        while True:
            for t, body in messages(s.recv(1 << 18)):
                if t in (2, 3):                                  # an error, or the end
                    return out
                f = parse_flow(body[4:])
                if f:
                    out.append(f)


def asker(packet):
    """an IPv4 packet with UDP -> the port it goes to: for a DNS answer, that of the program that asked"""
    try:
        return struct.unpack_from('!H', packet, (packet[0] & 15) * 4 + 2)[0]
    except (IndexError, struct.error):
        return None


def dns_names(packet):
    """an IPv4 packet with a DNS answer -> [(address, name that was asked for)]"""
    try:
        ihl = (packet[0] & 15) * 4
        d = packet[ihl + 8:]
        flags, questions, answers = struct.unpack_from('!HHH', d, 2)
        if not flags & 0x8000 or questions != 1 or not answers:
            return []

        def skip(i):
            while d[i]:
                if d[i] & 0xc0:
                    return i + 2
                i += d[i] + 1
            return i + 1

        labels, i = [], 12
        while d[i]:
            if d[i] & 0xc0:
                return []
            labels.append(d[i + 1:i + 1 + d[i]].decode('ascii'))
            i += d[i] + 1
        name = '.'.join(labels).lower()
        if not name or len(name) > 253 or not all(c.isalnum() or c in '-._' for c in name):
            return []
        i += 5
        out = []
        for _ in range(min(answers, 60)):
            i = skip(i)
            kind, klass, _, size = struct.unpack_from('!HHIH', d, i)
            i += 10
            if kind == 1 and klass == 1 and size == 4:
                out.append((socket.inet_ntoa(d[i:i + 4]), name))
            i += size
        return out
    except (IndexError, struct.error, UnicodeDecodeError, OSError):
        return []


def dns_socket():
    """a socket that sees every IPv4 packet that is an answer of a name server (UDP from port 53, or 5353: Tor's), and nothing else"""
    class Filter(ctypes.Structure):
        _fields_ = [('code', ctypes.c_uint16), ('jt', ctypes.c_uint8), ('jf', ctypes.c_uint8), ('k', ctypes.c_uint32)]

    class Program(ctypes.Structure):
        _fields_ = [('len', ctypes.c_uint16), ('filter', ctypes.POINTER(Filter))]

    code = [(0x30, 0, 0, 9), (0x15, 0, 7, 17),                   # UDP
            (0x28, 0, 0, 6), (0x45, 5, 0, 0x1fff),               # not a later piece of a packet
            (0xb1, 0, 0, 0), (0x48, 0, 0, 0),                    # the port it comes from
            (0x15, 1, 0, 53), (0x15, 0, 1, 5353),
            (0x06, 0, 0, 0xffff), (0x06, 0, 0, 0)]
    prog = Program(len(code), (Filter * len(code))(*[Filter(*c) for c in code]))
    s = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(0x0800))
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.setsockopt(s.fileno(), socket.SOL_SOCKET, 26, ctypes.byref(prog), ctypes.sizeof(prog)):
        raise OSError(ctypes.get_errno(), 'SO_ATTACH_FILTER')
    s.setblocking(False)
    try:
        while True:
            s.recv(1)                                            # what came in before the filter was there
    except BlockingIOError:
        return s


def new_apps(folder):
    """a file that can be read when a control group is made in there (inotify), or None: an app can come and go between two looks"""
    libc = ctypes.CDLL(None)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd < 0:
        return None
    if libc.inotify_add_watch(fd, folder.encode(), 0x100) < 0:
        os.close(fd)
        return None
    return os.fdopen(fd, 'rb', 0)


def parse_stream(line):
    """a STREAM event of Tor -> ((address, port) of the program that asked, host, port) for a new connection, else None"""
    w = line.split()
    if len(w) < 5 or w[:2] != ['650', 'STREAM'] or w[3] not in ('NEW', 'SENTCONNECT', 'SUCCEEDED'):
        return None
    source = next((x[12:] for x in w[6:] if x.startswith('SOURCE_ADDR=')), '')
    host, _, port = w[5].rpartition(':') if len(w) > 5 else ('', '', '')
    ip, _, sport = source.rpartition(':')
    if not host or not port.isdigit() or not sport.isdigit() or sport == '0':
        return None
    host = host.split('.$')[0].strip('[]')                       # (name.$fingerprint.exit)
    return (ip, int(sport)), host.lower(), int(port)


class Watch:
    def __init__(self, handler):
        self.h = handler
        self.names = {}                                          # address -> name
        self.names_of = {}                                       # (app, address) -> name: many names share one address, the app's own question counts first
        self.answers = {}                                        # port of the program that asked -> [(address, name)], until the next look says which app that is
        self.streams = {}                                        # (address, port) of a program -> (host, port): what it asked Tor's SOCKS port for
        self.last = {}                                           # connection -> (up, down) at the last look
        self.total = {}                                          # app -> {(name, port, address, way): [up, down, seen last]}
        self.rate = {}                                           # app -> (up, down) of the last period
        self.period = {}
        self.who = {}                                            # number -> app

    def heard(self, packet):
        """a DNS answer went by"""
        found = dns_names(packet)
        if found and len(self.names) < 20000:
            self.names.update(found)
            self.answers.setdefault(asker(packet), []).extend(found)

    def name(self, app, ip):
        return self.names_of.get((app, ip)) or self.names.get(ip, '')

    def server(self, f, app):
        via = 'vpn' if f['mark'] & VIA_VPN else 'tor'
        if f['dst'].startswith('127.'):
            if f['dport'] not in SOCKS_PORTS:
                return None                                      # something inside this computer
            host, port = self.streams.get((f['src'], f['sport']), ('', 0))
            return (host, port, '', via)
        if f['dport'] == 53:
            return None                                          # a name lookup
        return (self.name(app, f['dst']), f['dport'], f['dst'], via)

    def app(self, f):
        return self.who.get(f['mark'] & ~VIA_VPN, '')

    def add(self, f, now, gone=False):
        key = (f['id'], f['src'], f['sport'], f['dst'], f['dport'], f['proto'])
        up, down = self.last.get(key, (0, 0) if self.started else (f['up'], f['down']))
        if gone:
            self.last.pop(key, None)
        else:
            self.last[key] = (f['up'], f['down'])
        if f['mark'] in (OF_TOR, OF_TUNNEL):
            return                                               # (what the apps send is in there a second time)
        app = self.app(f)
        server = self.server(f, app)
        if server is None:
            return
        d = (max(0, f['up'] - up), max(0, f['down'] - down))
        s = self.total.setdefault(app, {}).setdefault(server, [0, 0, 0])
        s[0] += d[0]
        s[1] += d[1]
        s[2] = now
        p = self.period.setdefault(app, [0, 0])
        p[0] += d[0]
        p[1] += d[1]

    started = False

    def meet(self):
        for name, app, number in self.h.scopes(empty=True):
            self.who[number] = app

    def look(self, now):
        self.meet()
        alive, all_flows = set(), flows()
        for f in all_flows:
            if f['dport'] == 53 and f['sport'] in self.answers:
                for ip, name in self.answers[f['sport']]:
                    self.names_of[(self.app(f), ip)] = name
        self.answers = {}
        for f in all_flows:
            if f['mark'] == 0 and f['src'].startswith('127.') and f['dst'].startswith('127.') and f['dport'] not in SOCKS_PORTS:
                continue
            alive.add((f['id'], f['src'], f['sport'], f['dst'], f['dport'], f['proto']))
            self.add(f, now)
        for key in [k for k in self.last if k not in alive]:
            del self.last[key]
        # a connection that got its name only now: put it where it belongs
        for app, servers in self.total.items():
            for old in [s for s in servers if s[2] and self.name(app, s[2]) not in ('', s[0])]:
                new = servers.setdefault((self.name(app, old[2]),) + old[1:], [0, 0, 0])
                was = servers.pop(old)
                new[0] += was[0]
                new[1] += was[1]
                new[2] = max(new[2], was[2])
        self.rate, self.period = self.period, {}
        self.started = True

    def report(self, now):
        policy, running = self.h.policy(), {a for _, a, _ in self.h.scopes()}
        apps = []
        for app in sorted(set(policy) | running | set(self.total)):
            servers = self.total.get(app, {})
            rows = sorted(servers.items(), key=lambda kv: (-(kv[1][2] == now), -(kv[1][0] + kv[1][1])))[:MAX_SERVERS]
            up, down = self.rate.get(app, (0, 0))
            a = policy.get(app, {})
            apps.append({'id': app, 'net': 'vpn' if a.get('vpn') else 'tor', 'blocked': bool(a.get('blocked')), 'running': app in running,
                         'up': sum(s[0] for s in servers.values()), 'down': sum(s[1] for s in servers.values()), 'up_rate': int(up / PERIOD), 'down_rate': int(down / PERIOD),
                         'servers': [{'name': k[0], 'port': k[1], 'ip': k[2], 'via': k[3], 'up': v[0], 'down': v[1], 'live': v[2] == now} for k, v in rows]})
        return {'ok': True, 'apps': apps, 'vpn': os.path.exists(self.h.RUN + '/vpn'), 'mode': self.h.read(self.h.RUN + '/mode')}


def tor_events():
    """Tor's control connection, set to tell about new connections -> a socket, or None"""
    try:
        import torctl
        t = torctl.Control(timeout=3.0)
        t.cmd('SETEVENTS STREAM')
        return t
    except Exception:
        return None


def run(conn, handler):
    w = Watch(handler)
    dns = dns_socket()
    ends = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 12)   # connections that ended between two looks
    ends.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    ends.bind((0, CT_DESTROY))
    ends.setblocking(False)
    born = new_apps('%s/%s' % (handler.CGROUP, handler.SLICE))
    tor = tor_events()
    tail = tor.buf if tor else b''
    conn.setblocking(True)
    due = time.monotonic()
    while True:
        left = due - time.monotonic()
        if left <= 0:
            due = max(due + PERIOD, time.monotonic() + PERIOD / 2)
            now = time.monotonic()
            w.look(now)
            try:
                conn.sendall((json.dumps(w.report(now)) + '\n').encode())
            except OSError:
                return
            continue
        ready = select.select([conn, dns, ends] + ([born] if born else []) + ([tor.s] if tor else []), [], [], left)[0]
        if conn in ready and not conn.recv(4096):
            return                                               # the window was closed
        if dns in ready:
            try:
                w.heard(dns.recv(4096))
            except OSError:
                pass
        if born in ready:
            born.read(4096)
            w.meet()
        if ends in ready:
            try:
                for t, body in messages(ends.recv(1 << 16)):
                    f = parse_flow(body[4:]) if t == 0x0102 else None
                    if f:
                        w.add(f, time.monotonic(), gone=True)
            except OSError:                                      # (too many at once: the next look goes on from there)
                pass
        if tor and tor.s in ready:
            try:
                data = tor.s.recv(65536)
            except OSError:
                data = b''
            if not data:
                tor = None
                continue
            lines = (tail + data).split(b'\r\n')
            tail = lines.pop()
            for line in lines:
                s = parse_stream(line.decode(errors='replace'))
                if s:
                    w.streams[s[0]] = s[1:]
