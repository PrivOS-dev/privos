#!/usr/bin/python3 -I
"""privos vpn handler (runs as root): a WireGuard VPN in front of Tor. One request per connection on /run/privos/vpn.sock; only the group
"gatewayctl" (the desktop user) can connect. systemd starts one copy per connection: fd 0 is the connection. A request is one JSON line:

  {"op": "status"}                            what is set and how the tunnels are doing (no secrets)
  {"op": "key"}                               makes a new key pair, keeps the private half here, returns the public one
  {"op": "set", "password": "<root's>", "name", "place", "endpoint", "port", "peer", "address", "dns", ["way", "hops", "daita", "until", "key", "psk"]}
                                              a VPN to use from now on (without "key": the pair of the last {"op": "key"}); switches it on
  {"op": "server", "password", "name", "place", "endpoint", "port", "peer", ["way", "hops", "daita", "dns"]}     another server of the same VPN
  {"op": "on" | "off" | "forget", "password"}

"name" and "endpoint" are those of the last server, or the only one. Several in a row are tunnels in tunnels: "way" is a list of the tunnels before the last one,
{"endpoint", "port", "peer"}, the outermost first. "hops" names the servers before the last one: {"name", "place", "tunnel": the number of the one it is in, from 0}
(two servers can share a tunnel: the first one hands on what comes to a port of the second one). "daita": true: the first tunnel is made by vpn-daita.
"until": the day the account is paid to.

Everything that changes something needs root's password: a program that runs as the desktop user could otherwise switch the VPN off, or put
its own server there, without anybody noticing. This program never talks to the internet: `privos-vpn` (the user's side) asks Mullvad,
through Tor. Every value is checked here before it is written into /etc/privos/vpn.conf.

With the VPN on, only its encrypted packets leave the computer (/usr/lib/privos/vpn-net makes those rules). When it is switched on, the
rules come first and the tunnel second; when it is switched off, it is the other way round. If a step fails, nothing gets out.

Answer: one JSON line, {"ok": true, ...} or {"ok": false, "error": "<code>"}."""
import base64, ipaddress, json, os, pwd, re, socket, struct, subprocess, sys, time

sys.path.insert(0, '/usr/lib/privos')
import rootpw

RUN = '/run/privos'
CONF = '/etc/privos/vpn.conf'
NEW_KEY = '/etc/privos/vpn-new.key'
VPN_NET = '/usr/lib/privos/vpn-net'
DAITA = 'privos-daita.service'
DAITA_STATE = '/run/privos-daita/state'
MOST = 8                                                     # tunnels (vpn-net says why)
USUAL_PORT = 51820
FIELDS = ('ON', 'NAME', 'PLACE', 'HOPS', 'WAY', 'ENDPOINT', 'PORT', 'PEER', 'ADDRESS', 'DNS', 'DAITA', 'UNTIL', 'KEY', 'PSK')


class Refuse(Exception):
    pass


def read(path, default=''):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def write_atomic(path, text, mode):
    tmp = path + '.new'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.fchmod(fd, mode)
        os.write(fd, text.encode())
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)


def run(*cmd, timeout=40):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError('%s: %s' % (' '.join(cmd[:3]), (r.stderr or r.stdout).strip()[:200]))
    return r.stdout


# ------------------------------------------------------------------------------------------------------- what is written into the file
def config():
    c = {}
    for line in read(CONF).splitlines():
        k, _, v = line.partition('=')
        if k in FIELDS:
            c[k] = v.strip()
    return c


def save(c):
    write_atomic(CONF, '# The VPN in front of Tor. Written by privos-vpn (Settings > VPN); read by /usr/lib/privos/vpn-net.\n'
                 + ''.join('%s=%s\n' % (k, c[k]) for k in FIELDS if c.get(k)), 0o600)


def address(v, what):
    """an IPv4 address of a computer"""
    try:
        ip = ipaddress.IPv4Address(v if isinstance(v, str) else '')
    except ValueError:
        raise Refuse('bad-' + what)
    if ip.is_loopback or ip.is_multicast or ip.is_unspecified or ip.is_link_local or ip.is_reserved:
        raise Refuse('bad-' + what)
    return str(ip)


def wg_key(v):
    """a WireGuard key: 32 bytes in base64"""
    if not isinstance(v, str) or not re.fullmatch(r'[A-Za-z0-9+/]{42}[AEIMQUYcgkosw048]=', v):
        raise Refuse('bad-key')
    return v


def names(o):
    name, place = o.get('name') or '', o.get('place') or ''
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9._ -]{1,60}', name) or name != name.strip():
        raise Refuse('bad-name')
    if not isinstance(place, str) or len(place) > 60 or not (place == '' or place.isprintable()) or place != place.strip():
        raise Refuse('bad-name')
    return name, place


def tunnel_of(o):
    port = o.get('port')
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise Refuse('bad-port')
    return address(o.get('endpoint'), 'endpoint'), str(port), wg_key(o.get('peer'))


def server(req):
    name, place = names(req)
    way, hops = req.get('way') or [], req.get('hops') or []
    if not all(isinstance(l, list) and all(isinstance(o, dict) for o in l) for l in (way, hops)) or len(way) >= MOST or len(hops) >= 2 * MOST:
        raise Refuse('bad-request')
    way = [tunnel_of(o) for o in way + [req]]
    if len({ip for ip, _, _ in way}) != len(way):
        raise Refuse('bad-endpoint')                         # (the way to a server goes by its address: none can be there twice)
    number = [o.get('tunnel') for o in hops] + [len(way) - 1]
    if not all(type(n) is int for n in number) or sorted(set(number)) != list(range(len(way))) or number != sorted(number) or max(map(number.count, number)) > 2:
        raise Refuse('bad-request')                          # (one or two servers in every tunnel, in their order)
    endpoint, port, peer = way.pop()
    c = {'NAME': name, 'PLACE': place, 'ENDPOINT': endpoint, 'PORT': port, 'PEER': peer, 'WAY': ' '.join(':'.join(t) for t in way),
         'HOPS': json.dumps([[*names(o), o['tunnel']] for o in hops]) if hops else '', 'DAITA': 'yes' if req.get('daita') is True else ''}
    if req.get('dns'):
        c['DNS'] = address(req['dns'], 'dns')
    return c


def new_key():
    """-> the public half; the private one waits in NEW_KEY until a "set" uses it"""
    der = subprocess.run(['/usr/bin/openssl', 'genpkey', '-algorithm', 'X25519', '-outform', 'DER'], capture_output=True, timeout=20).stdout
    pub = subprocess.run(['/usr/bin/openssl', 'pkey', '-inform', 'DER', '-pubout', '-outform', 'DER'], input=der, capture_output=True, timeout=20).stdout
    if len(der) != 48 or len(pub) != 44:                     # (the raw keys are the last 32 bytes of both)
        raise RuntimeError('openssl made no key')
    write_atomic(NEW_KEY, base64.b64encode(der[-32:]).decode() + '\n', 0o600)
    return {'ok': True, 'public': base64.b64encode(pub[-32:]).decode()}


# ------------------------------------------------------------------------------------------------------- is the tunnel alive?
def attrs(b):
    i = 0
    while i + 4 <= len(b):
        n, t = struct.unpack_from('HH', b, i)
        if n < 4:
            return
        yield t & 0x3fff, b[i + 4:i + n]
        i += (n + 3) & ~3


def attr(t, data):
    return struct.pack('HH', 4 + len(data), t) + data + b'\0' * (-len(data) % 4)


def genl(s, family, cmd, version, payload, flags):
    """one generic netlink request -> the bodies of the answers"""
    body = struct.pack('BBH', cmd, version, 0) + payload
    s.send(struct.pack('IHHII', 16 + len(body), family, 1 | flags, 1, 0) + body)
    out = []
    while True:
        data = s.recv(1 << 16)
        while len(data) >= 16:
            n, t = struct.unpack_from('IH', data)
            if t == 2:                                       # NLMSG_ERROR
                code = struct.unpack_from('i', data, 16)[0]
                if code:
                    raise OSError(-code, os.strerror(-code))
                return out
            if t == 3:                                       # NLMSG_DONE
                return out
            out.append(data[20:n])
            data = data[(n + 3) & ~3:]
        if not flags & 0x300:                                # (not a dump: one answer)
            return out


def tunnel(name):
    """-> {"handshake": unix time of the last one (0: never), "rx", "tx"}, or None when there is no such tunnel"""
    if not os.path.isdir('/sys/class/net/' + name):
        return None
    try:
        s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 16)
        with s:
            s.settimeout(3)
            s.bind((0, 0))
            family = None
            for body in genl(s, 16, 3, 1, attr(2, b'wireguard\0'), 0):       # CTRL_CMD_GETFAMILY by name
                family = next((struct.unpack('H', v)[0] for t, v in attrs(body) if t == 1), None)
            if family is None:
                return None
            s2 = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 16)       # (a fresh one: no late answer of the first request)
            with s2:
                s2.settimeout(3)
                s2.bind((0, 0))
                r = {'handshake': 0, 'rx': 0, 'tx': 0}
                for body in genl(s2, family, 0, 1, attr(2, name.encode() + b'\0'), 0x300):      # WG_CMD_GET_DEVICE
                    for t, v in attrs(body):
                        if t != 8:                                           # WGDEVICE_A_PEERS
                            continue
                        for _, peer in attrs(v):
                            for pt, pv in attrs(peer):
                                if pt == 6:
                                    r['handshake'] = struct.unpack_from('q', pv)[0]
                                elif pt == 7:
                                    r['rx'] = struct.unpack('Q', pv)[0]
                                elif pt == 8:
                                    r['tx'] = struct.unpack('Q', pv)[0]
                return r
    except (OSError, struct.error) as e:
        print('vpn-handler: the tunnel cannot be read: %r' % e, file=sys.stderr)
        return None


def daita():
    """how vpn-daita is doing: {"what": "asking" (the server, for DAITA), "on", "silent" (the server), "refused" (by the server), "broken", "handshake", "rx", "tx", "extra": bytes
    that are only there because of DAITA}"""
    try:
        o = json.loads(read(DAITA_STATE))
        return {'what': str(o['what'])[:20], **{k: int(o[k]) for k in ('handshake', 'rx', 'tx', 'extra')}}
    except (ValueError, KeyError, TypeError):
        return {'what': 'asking', 'handshake': 0, 'rx': 0, 'tx': 0, 'extra': 0}


def status():
    c = config()
    way = [t.split(':') for t in c.get('WAY', '').split()] + [[c.get('ENDPOINT', ''), c.get('PORT', '')]]
    try:
        hops = [{'name': str(name), 'place': str(place), 'tunnel': int(n)} for name, place, n in json.loads(c.get('HOPS') or '[]')]
    except (ValueError, TypeError):
        hops = []
    on, port = c.get('ON') == 'yes', int(way[0][1]) if way[0][1].isdigit() else 0
    alone = not hops or [h['tunnel'] for h in hops].count(0) + (len(way) == 1) == 1
    r = {'ok': True, 'mode': read(RUN + '/mode'), 'set': bool(c.get('KEY')), 'on': on, 'now': int(time.time()), 'name': c.get('NAME', ''), 'place': c.get('PLACE', ''),
         'endpoint': way[0][0], 'port': port,                # (the one this computer speaks to)
         'chosen_port': port if alone and port != USUAL_PORT else 0,         # (otherwise it is the usual one, or the one that belongs to the second server)
         'address': c.get('ADDRESS', ''), 'dns': c.get('DNS', ''), 'hops': hops, 'until': c.get('UNTIL', ''), 'daita': 'off' if c.get('DAITA') else '', 'extra': 0}
    names = ['vpn%d' % i for i in range(1, len(way))] + ['vpn0']
    tunnels = [daita() if i == 0 and c.get('DAITA') else tunnel(name) for i, name in enumerate(names) if on]
    if on and c.get('DAITA'):
        r['daita'], r['extra'] = tunnels[0]['what'], tunnels[0]['extra']
    r['tunnel'] = on and os.path.isdir('/sys/class/net/vpn0')
    r['tunnels'] = [t['handshake'] if t else 0 for t in tunnels]             # (when each of them last heard from its server, the outermost first)
    r.update({k: tunnels[-1][k] if on and tunnels[-1] else 0 for k in ('handshake', 'rx', 'tx')})
    return r


# ------------------------------------------------------------------------------------------------------- switching
def load_rules():
    run(VPN_NET, 'load', timeout=60)                         # in one step, with the apps that run: there is no moment without a kill switch


def load_tunnel():
    """the tunnels as /etc/privos/vpn.conf says, from nothing: never the old key with the new server"""
    run('/usr/bin/systemctl', 'stop', DAITA)
    for _, name in socket.if_nameindex():
        if re.fullmatch(r'vpn\d+', name):
            subprocess.run(['/usr/sbin/ip', 'link', 'del', name], capture_output=True, timeout=20)
    run(VPN_NET, 'network')
    run('/usr/bin/networkctl', 'reload')
    run('/usr/bin/systemctl', '--no-block', 'start', DAITA)                  # (without DAITA there are no settings for it, and nothing starts)


def apply(on):
    if on:
        load_rules()
        load_tunnel()
    else:
        load_tunnel()
        load_rules()
    run('/usr/bin/systemctl', 'try-restart', 'tor', timeout=90)              # its connections belong to the way before
    return {'ok': True}


# ------------------------------------------------------------------------------------------------------- requests
def handle(req):
    op = req.get('op')
    if op == 'status':
        return status()
    if read(RUN + '/mode') != 'standalone':
        raise Refuse('gateway')                              # behind a Tor gateway VM: that VM is the way out
    if op == 'key':
        return new_key()
    if op not in ('set', 'server', 'on', 'off', 'forget'):
        raise Refuse('bad-request')
    c = config()
    if op == 'set':                                          # look at everything before asking the password (its brake costs time)
        c = {'ON': 'yes', **server(req), 'ADDRESS': address(req.get('address'), 'address')}
        c['KEY'] = wg_key(req['key'] if req.get('key') else read(NEW_KEY))
        if req.get('until'):
            if not isinstance(req['until'], str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', req['until']):
                raise Refuse('bad-request')
            c['UNTIL'] = req['until']
        if req.get('psk'):
            c['PSK'] = wg_key(req['psk'])
    elif not c.get('KEY'):
        raise Refuse('not-set')
    elif op == 'server':
        c.update(server(req), ON='yes')
    try:
        rootpw.check(req.get('password'))
    except rootpw.Wrong as e:
        raise Refuse(str(e))
    if op in ('on', 'off'):
        c['ON'] = 'yes' if op == 'on' else 'no'
    if op == 'forget':
        os.unlink(CONF)
        c = {}
    else:
        save(c)
    if op == 'set' and os.path.exists(NEW_KEY):
        os.unlink(NEW_KEY)
    return apply(c.get('ON') == 'yes')


def peer_ok(conn):
    """root, or the desktop user (the socket's group already limits who can connect; this is the second lock)"""
    uid = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))[1]
    try:
        return uid == 0 or uid == pwd.getpwnam('user').pw_uid
    except KeyError:
        return False


def main():
    conn = socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM)
    conn.settimeout(5)
    try:
        if not peer_ok(conn):
            raise Refuse('forbidden')
        data = b''
        while b'\n' not in data and len(data) < 32768:
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
        try:
            req = json.loads(data.split(b'\n', 1)[0].decode())
            if not isinstance(req, dict):
                raise ValueError
        except ValueError:
            raise Refuse('bad-request')
        conn.settimeout(60)
        reply = handle(req)
    except Refuse as e:
        reply = {'ok': False, 'error': str(e)}
    except Exception as e:                                   # never leave the caller hanging
        print('vpn-handler: %r' % e, file=sys.stderr)
        reply = {'ok': False, 'error': 'failed'}
    try:
        conn.sendall((json.dumps(reply) + '\n').encode())
    except OSError:
        pass


if __name__ == '__main__':
    main()
