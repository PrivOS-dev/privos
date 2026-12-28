#!/usr/bin/python3 -I
"""privos gateway handler (runs as root). One request per connection on /run/privos/gateway.sock; only the group
"gatewayctl" (the desktop user) can connect. systemd starts one copy per connection: fd 0 is the connection.

The Gateway desktop is the PrivOS session with the Tor control centre (see `privos role`). Its panel talks to this handler. A request is one
JSON line:

  {"op": "status"}  {"op": "circuits"}  {"op": "newnym"}  {"op": "restart-tor"}  {"op": "log"}
  {"op": "bridges-get"}  {"op": "bridges-set", "lines": ["1.2.3.4:443 <fingerprint>", ...]}  {"op": "bridges-clear"}

It only works while the Gateway desktop runs (/run/privos/role) and takes nothing else: no commands, no file names, no addresses. Bridge lines are
validated strictly; only plain bridges are accepted (a pluggable transport needs a client program the image does not have). What the apps may do in
the network is the business of another helper (branding/apps/handler.py).

Answer: one JSON line, {"ok": true, ...} or {"ok": false, "error": "<code>"}."""
import ipaddress, json, os, pwd, re, socket, struct, subprocess, sys, time

sys.path.insert(0, '/usr/lib/privos')
import torctl

RUN = '/run/privos'
ROLE_FILE = RUN + '/role'
BRIDGES = '/etc/tor/torrc.d/privos-bridges.conf'
MAX_BRIDGES = 8
RESTART_STAMP = RUN + '/gateway-restart-at'
PT_PROGRAMS = ('/usr/bin/lyrebird', '/usr/bin/obfs4proxy', '/usr/bin/snowflake-client')


class Refuse(Exception):
    pass


def read(path, default=''):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def peer_ok(conn):
    """Root, or the desktop user (the socket's group already limits who can connect; this is the second lock)."""
    pid, uid, gid = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))
    if uid == 0:
        return True
    try:
        return uid == pwd.getpwnam('user').pw_uid
    except KeyError:
        return False


# ------------------------------------------------------------------------------------------------------- status
def nic_stats(name):
    base = '/sys/class/net/' + name

    def num(f):
        try:
            return int(read(base + '/statistics/' + f) or 0)
        except ValueError:
            return 0
    ip = ''
    r = subprocess.run(['/usr/sbin/ip', '-4', '-o', 'addr', 'show', 'dev', name], capture_output=True, text=True)
    m = re.search(r'inet (\S+)', r.stdout)
    if m:
        ip = m.group(1)
    return {'name': name, 'mac': read(base + '/address'), 'ip': ip, 'up': read(base + '/operstate') in ('up', 'unknown'),
            'rx': num('rx_bytes'), 'tx': num('tx_bytes')}


def uplink():
    for line in read('/proc/net/route').splitlines()[1:]:
        f = line.split()
        try:
            if len(f) > 3 and f[1] == '00000000' and int(f[3], 16) & 2:
                return f[0]
        except ValueError:
            pass
    for name in sorted(os.listdir('/sys/class/net')):
        if name != 'lo' and os.path.exists('/sys/class/net/%s/device' % name):
            return name
    return ''


def firewall_ok():
    """The kill switch is loaded: the table exists and the rule that lets only Tor's user out is in it."""
    r = subprocess.run(['/usr/sbin/nft', 'list', 'chain', 'inet', 'privos', 'output'], capture_output=True, text=True)
    return r.returncode == 0 and 'skuid 105' in r.stdout and 'policy drop' in r.stdout


def tor_info():
    try:
        t = torctl.Control(timeout=3.0)
    except torctl.TorError:
        return {'running': False}
    with t:
        info = {'running': True}
        try:
            info['version'] = t.getinfo('version').split()[0]
            phase = t.getinfo('status/bootstrap-phase')
            m = re.search(r'PROGRESS=(\d+)', phase)
            info['progress'] = int(m.group(1)) if m else 0
            m = re.search(r'SUMMARY="([^"]*)"', phase)
            info['summary'] = m.group(1) if m else ''
            info['established'] = t.getinfo('status/circuit-established') == '1'
            # Tor believes in its connections for many minutes after the cable is out: torstate.c knows better (connecting, ready, offline)
            info['state'] = (read('/run/privos-tor/state').split() or [''])[0]
            info['read'] = int(t.getinfo('traffic/read') or 0)
            info['written'] = int(t.getinfo('traffic/written') or 0)
            circ = t.getinfo('circuit-status')
            info['circuits'] = sum(1 for l in circ.splitlines() if ' BUILT ' in l)
            info['streams'] = len([l for l in t.getinfo('stream-status').splitlines() if l.strip()])
            conf = t.cmd('GETCONF UseBridges')[0][1]
            info['bridges'] = conf.strip().endswith('=1')
        except torctl.TorError as e:
            info['error'] = str(e)[:120]
        return info


def status():
    up = uplink()
    return {'ok': True, 'role': read(ROLE_FILE), 'now': int(time.time()),
            'uptime': int(float(read('/proc/uptime').split()[0] or 0)),
            'uplink': nic_stats(up) if up else None, 'firewall': firewall_ok(), 'tor': tor_info()}


# ----------------------------------------------------------------------------------------------------- circuits
HOP = re.compile(r'\$([0-9A-Fa-f]{40})(?:[~=]([A-Za-z0-9]{1,19}))?\Z')


def parse_circuits(text):
    """GETINFO circuit-status -> [{"id", "purpose", "hops": [(fingerprint, nickname)]}] for the built circuits."""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 3 or parts[1] != 'BUILT':
            continue
        hops = []
        for h in parts[2].split(','):
            m = HOP.match(h)
            if m:
                hops.append((m.group(1).upper(), m.group(2) or ''))
        kv = dict(p.split('=', 1) for p in parts[3:] if '=' in p)
        if hops:
            out.append({'id': parts[0], 'purpose': kv.get('PURPOSE', ''), 'hops': hops})
    return out


def relay_ip(ns_text):
    """The IPv4 address in the "r" line of a router status entry ("r nick id digest date time IP orport dirport")."""
    for line in ns_text.splitlines():
        f = line.split()
        if len(f) >= 8 and f[0] == 'r':
            try:
                return str(ipaddress.IPv4Address(f[6]))
            except ValueError:
                return ''
    return ''


def circuits():
    out = []
    try:
        with torctl.Control(timeout=4.0) as t:
            known = {}

            def relay(fp, nick):
                if fp not in known:
                    ip, cc = '', ''
                    try:
                        ip = relay_ip(t.getinfo('ns/id/' + fp))
                        if ip:
                            cc = t.getinfo('ip-to-country/' + ip).strip().lower()
                    except torctl.TorError:
                        pass
                    known[fp] = {'fp': fp[:8], 'nick': nick, 'ip': ip, 'cc': cc if re.fullmatch(r'[a-z?]{1,2}', cc) else ''}
                return known[fp]

            for c in parse_circuits(t.getinfo('circuit-status'))[:12]:
                out.append({'id': c['id'], 'purpose': c['purpose'], 'hops': [relay(fp, n) for fp, n in c['hops']]})
    except torctl.TorError:
        pass
    return {'ok': True, 'circuits': out}


# ------------------------------------------------------------------------------------------------------ bridges
def valid_bridge(line):
    """-> the normalized bridge line ("ip:port [fingerprint]") or raises Refuse."""
    line = ' '.join(line.strip().split())
    if line.lower().startswith('bridge '):
        line = line[7:].strip()
    if not line or len(line) > 120:
        raise Refuse('invalid-bridge')
    first = line.split(' ', 1)[0]
    if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', first):                      # "obfs4 1.2.3.4:443 ..." = a pluggable transport
        raise Refuse('no-transport')
    m = re.fullmatch(r'([0-9.]{7,15}):([0-9]{1,5})(?: ([0-9A-Fa-f]{40}))?', line)
    if not m:
        raise Refuse('invalid-bridge')
    try:
        ip = ipaddress.IPv4Address(m.group(1))
    except ValueError:
        raise Refuse('invalid-bridge')
    port = int(m.group(2))
    if not 1 <= port <= 65535 or ip.is_private or ip.is_loopback or ip.is_multicast or ip.is_unspecified:
        raise Refuse('invalid-bridge')
    return '%s:%d%s' % (ip, port, (' ' + m.group(3).upper()) if m.group(3) else '')


def bridges_get():
    lines = [l[7:].strip() for l in read(BRIDGES).splitlines() if l.startswith('Bridge ')]
    return {'ok': True, 'lines': lines}


def reload_tor():
    try:
        with torctl.Control() as t:
            t.signal('RELOAD')
    except torctl.TorError:
        raise Refuse('no-tor')


def bridges_set(lines):
    if not isinstance(lines, list) or len(lines) > MAX_BRIDGES or not all(isinstance(l, str) for l in lines):
        raise Refuse('bad-request')
    good = []
    for l in lines:
        if l.strip():
            b = valid_bridge(l)
            if b not in good:
                good.append(b)
    if not good:
        return bridges_clear()
    text = '# PrivOS: bridges for Tor (set in the Gateway panel)\nUseBridges 1\n' + ''.join('Bridge %s\n' % b for b in good)
    os.makedirs(os.path.dirname(BRIDGES), exist_ok=True)
    tmp = BRIDGES + '.new'
    with open(tmp, 'w') as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, BRIDGES)
    reload_tor()
    return {'ok': True, 'lines': good}


def bridges_clear():
    try:
        os.unlink(BRIDGES)
    except FileNotFoundError:
        pass
    reload_tor()
    return {'ok': True, 'lines': []}


# ------------------------------------------------------------------------------------------------------ requests
def handle(req):
    op = req.get('op')
    if read(ROLE_FILE) != 'gateway':
        raise Refuse('not-gateway')
    if op == 'status':
        return status()
    if op == 'circuits':
        return circuits()
    if op == 'newnym':
        try:
            with torctl.Control() as t:
                t.signal('NEWNYM')
        except torctl.TorError:
            raise Refuse('no-tor')
        return {'ok': True}
    if op == 'restart-tor':
        last = 0.0
        try:
            last = float(read(RESTART_STAMP) or 0)
        except ValueError:
            pass
        if time.time() - last < 10:
            raise Refuse('too-soon')
        with open(RESTART_STAMP, 'w') as f:
            f.write('%f\n' % time.time())
        r = subprocess.run(['/usr/bin/systemctl', 'restart', 'tor'], capture_output=True, text=True)
        return {'ok': True} if r.returncode == 0 else {'ok': False, 'error': 'restart-failed'}
    if op == 'log':
        r = subprocess.run(['/usr/bin/journalctl', '-u', 'tor', '-n', '120', '--no-pager', '-o', 'cat'],
                           capture_output=True, text=True)
        text = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', r.stdout)[-12000:]
        return {'ok': True, 'log': text}
    if op == 'bridges-get':
        return bridges_get()
    if op == 'bridges-set':
        return bridges_set(req.get('lines'))
    if op == 'bridges-clear':
        return bridges_clear()
    raise Refuse('bad-request')


def main():
    conn = socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM)
    conn.settimeout(5)
    try:
        if not peer_ok(conn):
            raise Refuse('forbidden')
        data = b''
        while b'\n' not in data and len(data) < 8192:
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
        conn.settimeout(30)                                                 # restarting Tor takes time
        reply = handle(req)
    except Refuse as e:
        reply = {'ok': False, 'error': str(e)}
    except Exception as e:                                                  # never leave the caller hanging
        print('gateway-handler: %r' % e, file=sys.stderr)
        reply = {'ok': False, 'error': 'internal'}
    try:
        conn.sendall((json.dumps(reply) + '\n').encode())
    except OSError:
        pass


if __name__ == '__main__':
    main()
