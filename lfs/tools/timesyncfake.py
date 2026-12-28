#!/usr/bin/env python3
"""Stand-in for Tor and for onion time services. It runs INSIDE the test VM of tools/timesyncvmtest.py (standard library only); nothing
here touches a real network.

    timesyncfake.py world       Tor's control port on 127.0.0.1:19051 and its SOCKS port on 127.0.0.1:19050: the daemon's `TOR_CONTROL` and
                                `TOR_SOCKS` point there. Any onion name is a time service; what it answers is set per name in the world file.
    timesyncfake.py tor -f TORRC    what the probe starts instead of /usr/bin/tor: a control socket (the `ControlSocket` of TORRC) that
                                says what a Tor would say after it fetched a consensus. It writes the environment it was started with to
                                /run/tsfake/probe-env.txt (the test looks for the clock shim and the user).

The world file /run/tsfake/world.json is read again for every request:
    true_at, mono_at   the true time (epoch seconds) at the moment CLOCK_MONOTONIC was mono_at: the true time from then on is
                       true_at + (monotonic - mono_at), whatever the guest's own clock says
    ready              the main Tor has a circuit        consensus   the main Tor holds a consensus        age   how old (seconds)
    probe_consensus    the probe's Tor fetches one       probe_age   how old (seconds)
    skew               {"<onion host>": seconds its clock is off}      default_skew   for every other name
    mode               {"<onion host>": "ok" | "nodate" | "refuse" | "hang"}
"""
import json, os, socket, struct, sys, threading, time

WORLD = '/run/tsfake/world.json'
REQUESTS = '/run/tsfake/requests.log'


def world():
    try:
        with open(WORLD) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def true_now(w):
    return w.get('true_at', time.time()) + (time.monotonic() - w.get('mono_at', time.monotonic()))


def answer(w, key, probe):
    """what the control port says to GETINFO key (None: no such thing)"""
    ready = bool(w.get('ready'))
    if key == 'status/circuit-established':
        return '0' if probe else ('1' if ready else '0')
    if key == 'status/bootstrap-phase':
        return 'NOTICE BOOTSTRAP PROGRESS=100 TAG=done SUMMARY="Done"' if ready and not probe else 'NOTICE BOOTSTRAP PROGRESS=14 TAG=loading_status SUMMARY="Loading"'
    if key.startswith('consensus/'):
        if not w.get('probe_consensus' if probe else 'consensus', True):
            return None
        va = int((true_now(w) - w.get('probe_age' if probe else 'age', 0)) // 3600 * 3600)
        t = {'valid-after': va, 'fresh-until': va + 3600, 'valid-until': va + 10800}.get(key[len('consensus/'):])
        return None if t is None else time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(t))
    return None


def control(conn, probe):
    f = conn.makefile('rwb')
    for raw in f:
        line = raw.decode('utf-8', 'replace').strip()
        if line.startswith('AUTHENTICATE'):
            out = b'250 OK\r\n'
        elif line.startswith('GETINFO '):
            key = line[8:]
            val = answer(world(), key, probe)
            if val is None:
                out = b'551 Consensus not available\r\n' if key.startswith('consensus') else b'552 Unrecognized key\r\n'
            else:
                out = ('250-%s=%s\r\n250 OK\r\n' % (key, val)).encode()
        else:
            out = b'510 Unrecognized command\r\n'
        f.write(out)
        f.flush()


def rx(c, n):
    d = b''
    while len(d) < n:
        k = c.recv(n - len(d))
        if not k:
            raise OSError('closed')
        d += k
    return d


def socks(c):
    c.settimeout(10)
    if rx(c, 3) != b'\x05\x01\x02':
        return
    c.sendall(b'\x05\x02')
    _, ul = rx(c, 2)
    user = rx(c, ul)
    pw = rx(c, rx(c, 1)[0])
    c.sendall(b'\x01\x00')
    rx(c, 4)
    host = rx(c, rx(c, 1)[0]).decode()
    rx(c, 2)
    w = world()
    mode = w.get('mode', {}).get(host, 'ok')
    with open(REQUESTS, 'a') as log:
        log.write(json.dumps({'host': host, 'user': user.decode(), 'pw': pw.decode(), 'mode': mode}) + '\n')
    if mode == 'refuse':
        c.sendall(b'\x05\x04\x00\x01\x00\x00\x00\x00\x00\x00')
        return
    c.sendall(b'\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00')
    req = b''
    while b'\r\n\r\n' not in req:
        req += c.recv(1024)
    if mode == 'hang':
        time.sleep(30)
        return
    date = time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime(true_now(w) + w.get('skew', {}).get(host, w.get('default_skew', 0))))
    head = ['HTTP/1.1 200 OK', 'Server: tsfake', 'Content-Length: 2'] + ([] if mode == 'nodate' else ['Date: ' + date])
    c.sendall(('\r\n'.join(head) + '\r\n\r\nok').encode())


def serve(listener, handler):
    while True:
        try:
            c, _ = listener.accept()
        except OSError:
            return

        def one(c=c):
            try:
                handler(c)
            except (OSError, struct.error, ValueError):
                pass
            finally:
                c.close()
        threading.Thread(target=one, daemon=True).start()


def tcp(port):
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(('127.0.0.1', port))
    s.listen(16)
    return s


def main(argv):
    mode = argv[0] if argv else ''
    if mode == 'world':
        os.makedirs('/run/tsfake', exist_ok=True)
        threading.Thread(target=serve, args=(tcp(19051), lambda c: control(c, False)), daemon=True).start()
        serve(tcp(19050), socks)
        return 0
    if mode == 'tor':
        torrc = argv[argv.index('-f') + 1]
        path = [l.split(None, 1)[1].strip() for l in open(torrc) if l.startswith('ControlSocket ')][0]
        with open('/run/tsfake/probe-env.txt', 'w') as f:
            f.write('uid=%d fake=%s preload=%s\n' % (os.getuid(), os.environ.get('PRIVOS_FAKE_TIME', ''), os.environ.get('LD_PRELOAD', '')))
        s = socket.socket(socket.AF_UNIX)
        s.bind(path)
        s.listen(4)
        serve(s, lambda c: control(c, True))
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
