#!/usr/bin/python3 -I
"""privos share handler (runs as root): opens a door for one window of the desktop, and closes it when that window is gone.
One request per connection on /run/privos/share.sock; only the group "gatewayctl" (the desktop user) can connect. systemd starts one copy per connection:
fd 0 is the connection. As long as the caller keeps it, the door is open. A request is one line:

  {"op": "lan"}      a listening socket for the own local network ("photos from the phone"). The firewall lets in what comes from the addresses of that
                     network to this one port, nothing else, and lets out only the answers.
  {"op": "onion"}    a listening socket that only Tor can reach, and an address (.onion) that leads there ("send over Tor"). The key of the address is
                     never stored: when the connection ends, nobody can bring the address back, not even this computer.

The answer is one line, {"ok": true, "address": ..., ...} together with the listening socket, or {"ok": false, "error": CODE}. After that come lines with
{"event": ...}: "published" (the address is known in the Tor network), "gone" (the network has changed, Tor has ended) before the end."""
import ipaddress, json, os, pwd, re, secrets, select, socket, struct, subprocess, sys, time

sys.path.insert(0, '/usr/lib/privos')

RUN = '/run/privos'
FOLDER = '/run/privos-share'
NFT, IP = '/usr/sbin/nft', '/usr/sbin/ip'
PRIVATE = [ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16', '100.64.0.0/10')]
LIFE, EVERY = 60, 15                          # the hole in the firewall is gone by itself after LIFE seconds, unless this program says every EVERY seconds that it is needed
LONGEST = 6 * 3600                            # a window that was forgotten


class Refuse(Exception):
    pass


def read(path, default=''):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read().strip()
    except OSError:
        return default


def out_of(*cmd):
    try:
        return json.loads(subprocess.run(cmd, capture_output=True, text=True, timeout=5).stdout or '[]')
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


# ------------------------------------------------------------------------------------------------------- the local network
def networks():
    """-> [(interface, address, network)]: where this computer has a private address; first the one that also leads to the internet"""
    ways = {}
    for r in out_of(IP, '-j', '-4', 'route', 'show', 'table', 'main'):
        if r.get('dst') == 'default' and 'dev' in r:
            ways[r['dev']] = min(ways.get(r['dev'], 1 << 32), r.get('metric', 0))
    found = []
    for link in out_of(IP, '-j', '-4', 'addr', 'show', 'up'):
        name = link.get('ifname', '')
        if name == 'lo' or name.startswith('vpn') or 'LOOPBACK' in link.get('flags', []) or not re.match(r'[A-Za-z0-9._-]{1,15}\Z', name):
            continue
        for a in link.get('addr_info', []):
            try:
                here = ipaddress.ip_interface('%s/%d' % (a['local'], a['prefixlen']))
            except (KeyError, ValueError, TypeError):
                continue
            if here.version == 4 and here.network.prefixlen <= 30 and any(here.ip in n for n in PRIVATE):
                found.append((ways.get(name, 1 << 33), name, here))
    return [(name, str(here.ip), str(here.network)) for _, name, here in sorted(found, key=lambda f: f[:2])]


def nft(text):
    r = subprocess.run([NFT, '-f', '-'], input=text, capture_output=True, text=True, timeout=10)
    if r.returncode:
        nft.error = r.stderr.strip()[:300]
    return r.returncode == 0


def hole(name, address, net, port, on=True):
    """(add, delete, add: like this it works whether it is there already or not, and the time starts again)"""
    what = 'element inet privos lan_open { "%s" . %s . %s . %d%%s }\n' % (name, net, address, port)
    return nft('add ' + what % '' + 'delete ' + what % '' + ('add ' + what % (' timeout %ds' % LIFE) if on else ''))


def lan(conn):
    if read(RUN + '/mode') != 'standalone':
        raise Refuse('gateway')
    here = networks()
    if not here:
        raise Refuse('no-network')
    name, address, net = here[0]
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, name.encode() + b'\0')
    s.bind((address, 0))                                      # (the kernel takes a free port, another one every time)
    s.listen(16)
    port = s.getsockname()[1]
    if not hole(name, address, net, port):
        print('share-handler: nft: ' + nft.error, file=sys.stderr)
        raise Refuse('firewall')
    try:
        tell(conn, {'ok': True, 'address': address, 'port': port, 'wifi': os.path.isdir('/sys/class/net/%s/wireless' % name)}, s)
        s.close()
        end = time.monotonic() + LONGEST
        while time.monotonic() < end:
            if gone(conn, EVERY):
                return
            if (name, address, net) not in networks():
                break
            hole(name, address, net, port)                     # (if the rules were just made new: the next time)
        tell(conn, {'event': 'gone'})
    finally:
        hole(name, address, net, port, on=False)


# ------------------------------------------------------------------------------------------------------- an address in the Tor network
def onion(conn):
    if read(RUN + '/mode') != 'standalone':
        raise Refuse('gateway')
    import torctl
    group = pwd.getpwnam('tor').pw_gid
    path = '%s/%s.sock' % (FOLDER, secrets.token_hex(8))
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
    tor = None
    try:
        os.umask(0o177)
        s.bind(path)
        os.chown(path, 0, group)
        os.chmod(path, 0o660)
        s.listen(32)
        try:
            tor = torctl.Control(timeout=20.0)
            tor.cmd('SETEVENTS HS_DESC')
            told = tor.cmd('ADD_ONION NEW:ED25519-V3 Flags=DiscardPK,MaxStreamsCloseCircuit MaxStreams=64 Port=80,unix:' + path)
        except torctl.TorError as e:
            print('share-handler: tor: %s' % e, file=sys.stderr)
            raise Refuse('no-tor')
        name = next((t[10:] for _, t in told if t.startswith('ServiceID=')), '')
        if not re.match(r'[a-z2-7]{56}\Z', name):
            raise Refuse('no-tor')
        tell(conn, {'ok': True, 'address': name + '.onion'}, s)
        s.close()
        known = False
        tor.s.settimeout(None)
        while True:
            for line in lines(tor):
                if not known and line.startswith('650 HS_DESC UPLOADED ' + name):
                    known = True
                    tell(conn, {'event': 'published'})
            ready = select.select([conn, tor.s], [], [])[0]
            if conn in ready and gone(conn, 0):
                return
            if tor.s in ready:
                more = tor.s.recv(65536)
                if not more:                                   # Tor has ended: the address is gone with it
                    tell(conn, {'event': 'gone'})
                    return
                tor.buf += more
    finally:
        if tor:
            tor.close()                                        # (the address belongs to this connection: Tor takes it away with it)
        try:
            os.unlink(path)
        except OSError:
            pass


def lines(tor):
    """what Tor says by itself. (An event can already be there when the answer to a command is read: Control.cmd() gives it back with that answer.)"""
    while b'\r\n' in tor.buf:
        line, tor.buf = tor.buf.split(b'\r\n', 1)
        yield line.decode('utf-8', 'replace')


# ------------------------------------------------------------------------------------------------------- the caller
def tell(conn, what, sock=None):
    line = (json.dumps(what) + '\n').encode()
    conn.settimeout(5)
    if sock is None:
        conn.sendall(line)
    else:
        socket.send_fds(conn, [line], [sock.fileno()])


def gone(conn, wait):
    """waits; -> True as soon as the caller is not there any more"""
    if not select.select([conn], [], [], wait)[0]:
        return False
    try:
        return not conn.recv(4096)
    except OSError:
        return True


def main():
    conn = socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM)
    conn.settimeout(5)
    try:
        _, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))
        try:
            allowed = uid == 0 or uid == pwd.getpwnam('user').pw_uid
        except KeyError:
            allowed = False
        data = b''
        while b'\n' not in data and len(data) < 4096:
            chunk = conn.recv(4096)
            if not chunk:
                return
            data += chunk
        if not allowed:
            raise Refuse('forbidden')
        try:
            op = json.loads(data.split(b'\n', 1)[0].decode())['op']
        except (ValueError, KeyError, TypeError):
            op = None
        if op not in ('lan', 'onion'):
            raise Refuse('bad-request')
        (lan if op == 'lan' else onion)(conn)
    except Refuse as e:
        answer(conn, str(e))
    except (BrokenPipeError, ConnectionResetError):
        pass
    except Exception as e:                                     # never leave the caller waiting
        print('share-handler: %r' % e, file=sys.stderr)
        answer(conn, 'failed')


def answer(conn, code):
    try:
        tell(conn, {'ok': False, 'error': code})
    except OSError:
        pass


if __name__ == '__main__':
    main()
