#!/usr/bin/env python3
"""Apps in control groups of their own, and what each of them may do in the network (branding/apps, stage2/60-netmode.sh).

    python3 -u -I tools/appnettest.py --host          without a VM: everything runs in namespaces of the calling user (the kernel of the computer has to know
                                                      nft_socket and WireGuard): the root side, the parsers, then a small pretend world
    python3 -u -I tools/appnettest.py IMAGE OUTDIR    the same questions to the real system (QEMU, a disposable copy of an image, no network): its kernel, systemd,
                                                      the sandbox of the root side, the desktop, a new start of the computer

The world of the first one:

A network card (veth) to a "world" with servers, name servers, a real WireGuard server and two sniffers (on the wire, and inside the tunnel);
a stand-in for Tor (its TransPort, DNSPort, SocksPort and control socket); the real firewall rules (vpn-net), the real privos-run, the real root side with
the list /etc/privos/apps.conf. The question is always: which way did it go, and what did the wire see?"""
import importlib.machinery, importlib.util, json, os, re, shutil, socket, struct, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
APPS = LFS + '/branding/apps'
sys.path[:0] = [HERE, LFS + '/branding/gateway']
sys.dont_write_bytecode = True
bad, total = [], 0


def check(what, ok, detail=''):
    global total
    total += 1
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '   [%s]' % str(detail)[:1200]), flush=True)
    if not ok:
        bad.append(what)
    return ok


def load(name, path):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def refused(h, fn, *a):
    try:
        return fn(*a)
    except h.Refuse as e:
        return str(e)


# ================================================================================================================== the parts one by one
def units(tmp):
    h = load('apps_handler', APPS + '/handler.py')
    w = load('apps_watch', APPS + '/watch.py')
    h.CONF, h.RUN, h.ENTRIES = tmp + '/apps.conf', tmp, tmp + '/entries'
    os.makedirs(h.ENTRIES, exist_ok=True)
    # ---- the list
    P = {'com.discordapp.Discord': {'vpn': True, 'blocked': False, 'program': ''}, 'zen': {'vpn': True, 'blocked': True, 'program': '/usr/bin/zen'},
         'org.x.Y': {'vpn': False, 'blocked': True, 'program': ''}, 'nothing': {'vpn': False, 'blocked': False, 'program': ''}}
    h.save(P)
    check('list: written and read back, what has no rule is not in it', h.policy() == {k: v for k, v in P.items() if k != 'nothing'}, h.policy())
    check('list: everybody may read it (privos-run does), only root writes it', os.stat(h.CONF).st_mode & 0o777 == 0o644)
    open(h.CONF, 'a').write('bad/../id vpn\n-x vpn\n%s blocked\n  # comment vpn\nok.one vpn # why\n' % ('a' * 101))
    check('list: lines that are none are skipped', set(h.policy()) == {'com.discordapp.Discord', 'zen', 'org.x.Y', 'ok.one'}, h.policy())
    check('list: the word for an app', [h.word_of(a, h.policy()) for a in ('com.discordapp.Discord', 'zen', 'org.x.Y', 'other')] == ['vpn', 'blocked', 'blocked', 'tor'])
    # ---- names of control groups
    m = h.SCOPE.match('app-com.discordapp.Discord-0a1b2c3d.scope')
    check('scope: the name of the app is in the name of the group', m and m.group(1) == 'com.discordapp.Discord' and h.SCOPE.match('app-a-b-c-00000000.scope').group(1) == 'a-b-c'
          and not h.SCOPE.match('app-x.scope') and not h.SCOPE.match('getty@tty1.service'))
    check('scope: names that are none', all(refused(h, h.start, a, 1) == 'bad-request' for a in ('', '../x', 'a b', '-a', 'a/b', 'a' * 101, 'a\nb', '.a')))
    # ---- is it the app?
    J = h.is_the_app
    part = ['/usr/lib/privos/bin/flatpak', 'run', '--sandbox', '--env-fd=9', '--unset-env=X', '--share=network', '--runtime=org.x.Platform', '--command=/app/bin/x', 'org.x.Y/x86_64/stable', 'org.x.Z']
    check('a part of an app that Flatpak\'s portal starts: it is the app that the portal names, whatever is in front of it; only the portal may say it that way',
          J('org.x.Y', part, '', True) and not J('org.x.Y', part, '') and not J('org.x.Z', part, '', True) and not J('org.x', part, '', True) and not J('org.x.Y', part[:-2], '', True)
          and not J('org.x.Y', ['bash'] + part[1:], '', True), part)
    me = subprocess.Popen(['sleep', '5'])
    check('who has started a process', h.started_by(me.pid) == os.path.realpath('/proc/self/exe') and h.started_by(1 << 29) == '', h.started_by(me.pid))
    me.kill(); me.wait()
    good = (['flatpak', 'run', 'org.x.Y'], ['/usr/bin/flatpak', 'run', '--branch=stable', '--arch=x86_64', '--command=discord', '--file-forwarding', 'org.x.Y', '@@u', 'x', '@@'], ['flatpak', 'run', '--user', 'org.x.Y'])
    evil = (['flatpak', 'run', 'org.x.Z'], ['flatpak', 'run', '--share=network', 'org.x.Y'], ['flatpak', 'run', '--filesystem=host', 'org.x.Y'], ['/tmp/flatpak', 'run', 'org.x.Y'], ['bash', '-c', 'flatpak run org.x.Y'],
            ['flatpak', 'run', '--command=../../sh', 'org.x.Z', 'org.x.Y'], ['flatpak', 'run'], ['flatpak'], [], ['flatpak', 'run', '--env=LD_PRELOAD=/tmp/x', 'org.x.Y'], ['env', 'LD_PRELOAD=x', 'flatpak', 'run', 'org.x.Y'])
    check('the command of a Flatpak app: %d good ones, %d others' % (len(good), len(evil)), all(J('org.x.Y', a, '') for a in good) and not any(J('org.x.Y', a, '') for a in evil),
          ([a for a in good if not J('org.x.Y', a, '')], [a for a in evil if J('org.x.Y', a, '')]))
    check('the command of a program: the noted one only', J('x', ['/usr/bin/true'], os.path.realpath('/usr/bin/true')) and J('x', ['true', 'a'], os.path.realpath('/usr/bin/true'))
          and not J('x', ['/usr/bin/false'], os.path.realpath('/usr/bin/true')) and not J('x', [], os.path.realpath('/usr/bin/true')) and not J('x', ['/nowhere/x'], '/usr/bin/true'))
    true, python = os.path.realpath('/usr/bin/true'), os.path.realpath('/usr/bin/python3')
    open(h.ENTRIES + '/set.desktop', 'w').write('[Desktop Entry]\nExec=env A=b C= /usr/bin/true --one %U\n')
    open(h.ENTRIES + '/script.desktop', 'w').write('[Desktop Entry]\nExec=python3 -I /opt/x/x.py --open %U\n')
    good = (('set', ['env', 'A=b', 'C=', '/usr/bin/true', '--one', 'x'], true), ('set', ['/usr/bin/true', 'x'], true), ('set', ['env', 'A=b', 'privos-box', '--profile', 'viewer', '--', '/usr/bin/true', '--one'], true),
            ('x', ['privos-box', '--profile', 'viewer', '--', 'true', 'x'], true), ('script', ['python3', '-I', '/opt/x/x.py', '--open', 'file:///a'], python), ('script', ['privos-box', '--', 'python3', '-I', '/opt/x/x.py', '--open'], python))
    evil = (('set', ['env', 'LD_PRELOAD=/tmp/x.so', '/usr/bin/true', '--one'], true), ('set', ['env', 'A=b', 'BASH_ENV=/tmp/x', '/usr/bin/true'], true), ('set', ['env', 'A=c', '/usr/bin/true'], true), ('x', ['env', 'A=b', 'true'], true),
            ('set', ['env', '-S', 'A=b /usr/bin/true'], true), ('set', ['A=b', '/usr/bin/true'], true), ('set', ['privos-box', '--profile', 'viewer', '--', 'env', 'LD_PRELOAD=/tmp/x.so', '/usr/bin/true'], true),
            ('x', ['privos-box', '--rw', '--', '--ro', '/usr/bin/true', '--', '/tmp/evil'], true), ('x', ['/tmp/privos-box', '--', '/usr/bin/true'], true), ('x', ['privos-box', '/usr/bin/true'], true), ('x', ['privos-box', '--', 'privos-box', '--', '/usr/bin/false'], true),
            ('script', ['python3', '-I', '/tmp/evil.py'], python), ('script', ['python3', '/opt/x/x.py'], python), ('script', ['python3', '-c', 'evil'], python), ('script', ['python3'], python), ('script', ['env', 'PYTHONPATH=/tmp', 'python3', '-I', '/opt/x/x.py', '--open'], python))
    check('... in front of it only what its launcher entry has there, or a box; a script needs the whole command: %d good ones, %d others' % (len(good), len(evil)), all(J(*a) for a in good) and not any(J(*a) for a in evil),
          ([a for a in good if not J(*a)], [a for a in evil if J(*a)]))
    mine = tmp + '/prog'
    shutil.copy('/usr/bin/true', mine)
    os.chmod(mine, 0o755)
    check('a program that the user can change is refused', refused(h, h.real_program, mine) == 'unsafe-program' and refused(h, h.real_program, 'no-such-program') == 'not-installed'
          and h.real_program('/usr/bin/true') == os.path.realpath('/usr/bin/true'))
    open(h.ENTRIES + '/true.desktop', 'w').write('[Desktop Entry]\nName=T\nExec=env A=b /usr/bin/true %U\n')
    open(h.ENTRIES + '/term.desktop', 'w').write('[Desktop Entry]\nExec=/usr/bin/true\nTerminal=true\n')
    open(h.ENTRIES + '/part.desktop', 'w').write('[Desktop Entry]\nExec=/usr/bin/true\nTerminal=false\n\n[Desktop Action a]\nExec=/usr/bin/false\nTerminal=true\n')
    open(h.ENTRIES + '/odd.desktop', 'w').write('[Desktop Entry]\nExec="/usr/bin/true\n')
    check('what is noted for an app: the program of its entry, or nothing for a Flatpak app', h.note_program('true', '') == os.path.realpath('/usr/bin/true') and h.note_program('com.discordapp.Discord', '') == ''
          and refused(h, h.note_program, 'term', '') == 'terminal' and h.note_program('part', '') == os.path.realpath('/usr/bin/true') and refused(h, h.note_program, 'odd', '') == 'unknown-app' and refused(h, h.note_program, 'plain', '') == 'unknown-app')
    # ---- requests
    asked = []

    class RP:
        class Wrong(Exception):
            pass

        @staticmethod
        def check(p):
            asked.append(p)
            if p != 'right':
                raise RP.Wrong('bad-password')
    sys.modules['rootpw'] = RP
    synced = []
    h.sync = lambda: synced.append(1)
    os.unlink(h.CONF)
    open(tmp + '/mode', 'w').write('standalone\n')
    H = lambda **r: refused(h, h.handle, r, None)
    check('request: the VPN needs root\'s password', H(op='set', id='com.discordapp.Discord', net='vpn', password='no') == 'bad-password' and not os.path.exists(h.CONF) and not synced)
    check('request: with it the app is noted and the firewall told', H(op='set', id='com.discordapp.Discord', net='vpn', password='right') == {'ok': True} and h.policy()['com.discordapp.Discord']['vpn'] and synced == [1])
    n = len(asked)
    check('request: back to Tor and blocking need none', H(op='block', id='com.discordapp.Discord', on=True) == {'ok': True} and h.word_of('com.discordapp.Discord', h.policy()) == 'blocked'
          and H(op='block', id='com.discordapp.Discord', on=False) == {'ok': True} and h.word_of('com.discordapp.Discord', h.policy()) == 'vpn'
          and H(op='set', id='com.discordapp.Discord', net='tor') == {'ok': True} and h.policy() == {} and len(asked) == n, h.policy())
    check('request: a program of the entry is noted', H(op='set', id='true', net='vpn', password='right') == {'ok': True} and h.policy()['true']['program'] == os.path.realpath('/usr/bin/true'))
    wrong = [r for r in (dict(op='set', id='a/b', net='vpn'), dict(op='set', id='x'), dict(op='set', id=5, net='tor'), dict(op='block', id='x', on='yes'), dict(op='nothing', id='x'), dict(),
                         dict(op='set', id='true', net='direct'), dict(op='set', id='true', net='vpn', program=5)) if H(**r) != 'bad-request']
    check('request: nonsense is refused', not wrong, wrong)
    s = H(op='list')
    check('request: the list for Settings', s['ok'] and s['apps'] == {'true': {'net': 'vpn', 'blocked': False}} and s['mode'] == 'standalone' and s['vpn'] is False, s)
    open(tmp + '/mode', 'w').write('gateway\n')
    check('request: behind a Tor gateway VM no app gets the VPN', H(op='set', id='true', net='vpn', password='right') == 'gateway')
    del sys.modules['rootpw']
    # ---- names out of DNS answers
    def answer(name, ips, cname=None):
        q = b''.join(bytes([len(x)]) + x.encode() for x in name.split('.')) + b'\0'
        d = struct.pack('!HHHHHH', 7, 0x8180, 1, len(ips) + (1 if cname else 0), 0, 0) + q + struct.pack('!HH', 1, 1)
        if cname:
            c = b''.join(bytes([len(x)]) + x.encode() for x in cname.split('.')) + b'\0'
            d += b'\xc0\x0c' + struct.pack('!HHIH', 5, 1, 60, len(c)) + c
        for i in ips:
            d += b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + socket.inet_aton(i)
        return bytes([0x45]) + b'\0' * 19 + struct.pack('!HHHH', 53, 40000, 8 + len(d), 0) + d
    check('names: an answer with two addresses and a second name', w.dns_names(answer('Cdn.Example.com', ['1.2.3.4', '5.6.7.8'], 'other.example.net')) == [('1.2.3.4', 'cdn.example.com'), ('5.6.7.8', 'cdn.example.com')])
    whole = answer('a.example', ['1.2.3.4'])
    ok = True
    for n in range(len(whole)):
        try:
            w.dns_names(whole[:n]), w.dns_names(whole[:n] + b'\xff' * 9), w.dns_names(os.urandom(n))
        except Exception as e:
            ok = e
    check('names: broken packets do no harm', ok is True, ok)
    check('names: a name with other characters is not taken', w.dns_names(answer('a<b>.example', ['1.2.3.4'])) == [])
    check('Tor\'s events: who asked for what', w.parse_stream('650 STREAM 12 NEW 0 Example.com:443 SOURCE_ADDR=127.0.0.1:51234 PURPOSE=USER') == (('127.0.0.1', 51234), 'example.com', 443)
          and w.parse_stream('650 STREAM 12 CLOSED 3 example.com:443 REASON=DONE') is None and w.parse_stream('650 STREAM') is None and w.parse_stream('250 OK') is None
          and w.parse_stream('650 STREAM 9 NEW 0 abc.onion:80 SOURCE_ADDR=(Tor_internal):0 PURPOSE=X') is None)


# ================================================================================================================== the pretend world
TOR = r'''
# a stand-in for Tor (runs as uid 105): TransPort 9040, DNSPort 5353, SocksPort 9050, a control socket that tells about new connections
import os, socket, struct, sys, threading
os.setgroups([]); os.setgid(105); os.setuid(105)
listeners, lock, number = [], threading.Lock(), [0]
def tell(target, a):
    with lock:
        number[0] += 1
        for c in list(listeners):
            try: c.sendall(('650 STREAM %d NEW 0 %s SOURCE_ADDR=%s:%d PURPOSE=USER\r\n' % (number[0], target, a[0], a[1])).encode())
            except OSError: listeners.remove(c)
def relay(a, b):
    def one(x, y):
        try:
            while True:
                d = x.recv(65536)
                if not d: break
                y.sendall(d)
        except OSError: pass
        for s in (x, y):
            try: s.shutdown(2)
            except OSError: pass
    threading.Thread(target=one, args=(a, b), daemon=True).start(); one(b, a); a.close(); b.close()
def out(c, addr):
    try: s = socket.create_connection(addr, 5); s.settimeout(None)
    except OSError: c.close(); return
    relay(c, s)
def listen(port, fn):
    s = socket.socket(); s.setsockopt(1, 2, 1); s.bind(('127.0.0.1', port)); s.listen(50)
    while True:
        c, a = s.accept(); threading.Thread(target=fn, args=(c, a), daemon=True).start()
def trans(c, a):
    o = c.getsockopt(0, 80, 16); addr = (socket.inet_ntoa(o[4:8]), struct.unpack('!H', o[2:4])[0])
    tell('%s:%d' % addr, a); out(c, addr)
def socks(c, a):
    c.recv(3); c.sendall(b'\5\0'); h = c.recv(5); name = c.recv(h[4]).decode(); port = struct.unpack('!H', c.recv(2))[0]
    tell('%s:%d' % (name, port), a); c.sendall(b'\5\0\0\1' + b'\0' * 6); out(c, ('203.0.113.7', port))
def dns():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('127.0.0.1', 5353))
    while True:
        d, a = s.recvfrom(2000)
        s.sendto(d[:2] + b'\x81\x80' + d[4:6] + b'\0\1\0\0\0\0' + d[12:] + b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + socket.inet_aton('203.0.113.7'), a)
def control():
    p = '/run/tor/control'; s = socket.socket(socket.AF_UNIX); s.bind(p); os.chmod(p, 0o666); s.listen(5)
    while True:
        c, _ = s.accept()
        def one(c=c):
            f = c.makefile('rb')
            for l in f:
                c.sendall(b'250 OK\r\n')
                if l.startswith(b'SETEVENTS STREAM'):
                    with lock: listeners.append(c)
        threading.Thread(target=one, daemon=True).start()
for f, a in ((listen, (9040, trans)), (listen, (9050, socks)), (dns, ()), (control, ())): threading.Thread(target=f, args=a, daemon=True).start()
print('tor is there', flush=True)
threading.Event().wait()
'''
APP = r'''
# an app: does what it is told on the lines of its input (one JSON list each), keeps its connections, answers one JSON line each
import json, os, socket, struct, sys, time
kept = {}
def ask(name, server):
    q = struct.pack('!HHHHHH', 9, 0x100, 1, 0, 0, 0) + b''.join(bytes([len(x)]) + x.encode() for x in name.split('.')) + b'\0' + struct.pack('!HH', 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(2); s.connect((server, 53)); s.send(q); d = s.recv(2000)
    return socket.inet_ntoa(d[-4:])
def do(c):
    k = c[0]
    if k == 'dns': return ask(c[1], c[2] if len(c) > 2 else '127.0.0.1')
    if k == 'open':
        s = socket.socket(); s.settimeout(c[4] if len(c) > 4 else 3); s.connect((c[2], c[3])); kept[c[1]] = s; return do(['say', c[1]])
    if k == 'socks':
        s = socket.create_connection(('127.0.0.1', 9050), 3); s.settimeout(3); s.sendall(b'\5\1\0'); s.recv(2)
        n = c[2].encode(); s.sendall(b'\5\1\0\3' + bytes([len(n)]) + n + struct.pack('!H', c[3])); s.recv(10); kept[c[1]] = s; return do(['say', c[1]])
    if k == 'say': kept[c[1]].sendall(b'who\n'); return kept[c[1]].recv(200).decode().strip()
    if k == 'send':
        n = c[2]; s = kept[c[1]]; s.sendall(b'%d\n' % n); got = 0
        while got < n: got += len(s.recv(65536))
        return got
    if k == 'udp':
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(2)
        if len(c) > 3: s.bind((c[3], 0))
        s.connect((c[1], c[2])); s.send(b'x'); return s.recv(100).decode()
    if k == 'cgroup': return open('/proc/self/cgroup').read().strip()
    if k == 'env': return dict(os.environ)
    if k == 'run':
        import subprocess
        return subprocess.run(c[1], capture_output=True, text=True, timeout=20).stdout.strip()
for l in sys.stdin:
    try: r = do(json.loads(l))
    except Exception as e: r = 'NOT ' + type(e).__name__
    print(json.dumps(r), flush=True)
'''
# the root side as systemd would start it: one process per connection, with the group made by hand (there is no systemd in here)
ROOT_SIDE = r'''
import importlib.machinery, importlib.util, os, pwd, secrets, socket, sys, types
apps, tmp = sys.argv[1:3]
sys.dont_write_bytecode = True
def load(name, path):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, path)); m = importlib.util.module_from_spec(spec); sys.modules[name] = m; spec.loader.exec_module(m); return m
sys.path.insert(0, apps + '/../gateway')
h = load('__handler__', apps + '/handler.py'); load('apps_watch', apps + '/watch.py')
def make_scope(pid, app):
    unit = 'app-%s-%s.scope' % (app, secrets.token_hex(4)); d = '%s/%s/%s' % (h.CGROUP, h.SLICE, unit)
    os.makedirs(d); open(d + '/cgroup.procs', 'w').write(str(pid)); return unit
h.make_scope, h.STARTER, h.ENTRIES = make_scope, tmp + '/privos-run', tmp + '/entries'
real = pwd.getpwnam
# (in the namespace the real root's files belong to nobody)
o = types.SimpleNamespace(**{k: getattr(os, k) for k in dir(os)}); h.os = o
def stat(*a, **k):
    s = os.stat(*a, **k); return types.SimpleNamespace(st_uid=0 if s.st_uid == 65534 else s.st_uid, st_mode=s.st_mode, st_ino=s.st_ino)
o.stat = stat
h.pwd = types.SimpleNamespace(getpwnam=lambda n: types.SimpleNamespace(pw_uid=1000) if n == 'user' else real(n))
rp = types.ModuleType('rootpw')
class Wrong(Exception): pass
def pw(p):
    if p != 'right': raise Wrong('bad-password')
rp.Wrong, rp.check = Wrong, pw; sys.modules['rootpw'] = rp
if sys.argv[3:]: sys.argv = ['x'] + sys.argv[3:]; h.main(); sys.exit()
sys.argv = ['x']
s = socket.socket(socket.AF_UNIX); s.bind('/run/privos/apps.sock'); os.chmod('/run/privos/apps.sock', 0o666); s.listen(20)
import signal; signal.signal(signal.SIGCHLD, signal.SIG_IGN)
while True:
    c, _ = s.accept()
    if os.fork() == 0:
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        s.close(); os.dup2(c.fileno(), 0); c.close(); h.main(); os._exit(0)
    c.close()
'''


class App:
    """an app of the desktop: privos-run ID -- python3 app.py, as the user"""
    def __init__(self, box, app, uid=1000, plain=False, argv=None):
        self.box, self.app = box, app
        cmd = argv or ['/usr/bin/python3', '-I', box.tmp + '/app.py']
        self.p = subprocess.Popen(['setpriv', '--reuid', str(uid), '--regid', str(uid), '--clear-groups'] + ([] if plain else [box.tmp + '/privos-run', app, '--']) + cmd,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env={'PATH': '/usr/bin', 'HOME': '/', 'LD_PRELOAD_X': 'evil', 'LANG': 'C'})

    def __call__(self, *cmd):
        try:
            self.p.stdin.write(json.dumps(cmd) + '\n')
            self.p.stdin.flush()
            line = self.p.stdout.readline()
            return json.loads(line) if line else 'GONE ' + self.p.stderr.read()[:300]
        except OSError:
            return 'GONE ' + self.p.stderr.read()[:300]

    def end(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        self.p.wait(10)


class Box:
    def __init__(self, tmp):
        self.tmp = tmp

    def sh(self, cmd):
        r = subprocess.run(['sh', '-c', cmd], capture_output=True, text=True, timeout=60)
        return (r.stdout + r.stderr).strip()

    def request(self, **req):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(10)
        s.connect('/run/privos/apps.sock')
        s.sendall((json.dumps(req) + '\n').encode())
        return json.loads(s.makefile().readline())

    def vpn(self, on, dns=True):
        """the VPN as Settings switches it: the file, the real rules, the tunnel (networkd's part is done by hand here, from its files)"""
        c = dict(self.conf, ON='yes' if on else 'no')
        if not dns:
            del c['DNS']
        open('/etc/privos/vpn.conf', 'w').write(''.join('%s=%s\n' % kv for kv in c.items()))
        self.sh('ip link del vpn0')
        for _ in range(4):
            if 'Priority' not in self.sh('ip rule del table 5056; ip rule del priority 80; ip rule del priority 90'):
                pass
        out = self.sh('%s/branding/vpn/vpn-net network; %s/branding/vpn/vpn-net load' % (LFS, LFS))
        if on:
            net = open('/run/systemd/network/20-privos-vpn0.network').read()
            assert 'IPv4RouteLocalnet=yes' in net
            self.sh('ip link add vpn0 mtu 1380 type wireguard; ip addr add 10.0.0.2/32 dev vpn0')
            self.wg('vpn0', self.conf['KEY'], 0, 0x5056, self.server_public, ('198.51.100.9', 51820), '0.0.0.0/0')
            out += self.sh('ip link set vpn0 up; ip route add default dev vpn0 table 5056; sysctl -qw net.ipv4.conf.vpn0.route_localnet=1')
            for part in net.split('[RoutingPolicyRule]')[1:]:
                f = dict(l.split('=', 1) for l in part.split('[')[0].strip().splitlines() if '=' in l)
                out += self.sh('ip rule add ' + ' '.join(x for k, x in (('To', 'to %s' % f.get('To')), ('FirewallMark', 'fwmark %s' % f.get('FirewallMark')), ('Table', 'table ' + f['Table']),
                                                                       ('Priority', 'priority ' + f['Priority']), ('SuppressPrefixLength', 'suppress_prefixlength 0')) if k in f))
        return out

    def wg(self, dev, key, port, mark, peer, endpoint, allowed):
        subprocess.run([sys.executable, '-I', self.tmp + '/wg.py', dev, key, str(port), str(mark), peer, '%s:%d' % endpoint if endpoint else '-', allowed], check=True)

    def seen(self):
        """what the sniffers and servers have seen since the last time"""
        time.sleep(0.7)
        t = json.load(open('/tmp/world.json'))
        open('/tmp/world.reset', 'w').close()
        for _ in range(40):
            time.sleep(0.05)
            if not os.path.exists('/tmp/world.reset'):
                break
        return t


WG = r'''
import base64, socket, struct, sys
dev, key, port, mark, peer, endpoint, allowed = sys.argv[1:]
def at(t, d): return struct.pack('HH', 4 + len(d), t) + d + b'\0' * (-len(d) % 4)
def genl(fam, cmd, body, flags):
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 16); s.bind((0, 0)); b = struct.pack('BBH', cmd, 1, 0) + body
    s.send(struct.pack('IHHII', 16 + len(b), fam, flags, 1, 0) + b); return s.recv(65536)
r = genl(16, 3, at(2, b'wireguard\0'), 1); i, fam = 20, None
while i + 4 <= len(r):
    n, t = struct.unpack_from('HH', r, i)
    if t == 1: fam = struct.unpack_from('H', r, i + 4)[0]
    i += (n + 3) & ~3
net, bits = allowed.split('/')
a = at(0x8000, at(1, struct.pack('H', 2)) + at(2, socket.inet_aton(net)) + at(3, bytes([int(bits)])))
p = at(1, base64.b64decode(peer)) + at(3, struct.pack('I', 2)) + at(0x8009, a)
if endpoint != '-':
    ip, pt = endpoint.split(':'); p += at(4, struct.pack('!HH4s8x', 0, int(pt), socket.inet_aton(ip)).replace(b'\0\0', struct.pack('H', 2), 1)) + at(5, struct.pack('H', 25))
b = at(2, dev.encode() + b'\0') + at(3, base64.b64decode(key)) + at(5, struct.pack('I', 1)) + (at(6, struct.pack('H', int(port))) if int(port) else b'') + (at(7, struct.pack('I', int(mark))) if int(mark) else b'') + at(0x8008, at(0x8000, p))
e = struct.unpack_from('i', genl(fam, 1, b, 5), 16)[0]
if e: sys.exit('wireguard: %d' % e)
'''


def world_program():
    """the world of vpntest.py, with servers that stay on the line and a name server that gives real answers"""
    import vpntest
    w = vpntest.WORLD
    more = r'''
def line(port):
    s = socket.socket(); s.setsockopt(1, 2, 1); s.bind(('203.0.113.7', port)); s.listen(20)
    def one(c, a):
        f = c.makefile('rb')
        for l in f:
            l = l.strip()
            if l.isdigit(): c.sendall(b'z' * int(l)); note('served', 'bytes to ' + a[0])
            else: note('served', 'tcp from ' + a[0]); c.sendall(('you are ' + a[0] + '\n').encode())
    while True:
        c, a = s.accept(); threading.Thread(target=one, args=(c, a), daemon=True).start()
def names(addr, what, ip):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind((addr, 53))
    while True:
        d, a = s.recvfrom(2000); note('served', '%s from %s' % (what, a[0]))
        s.sendto(d[:2] + b'\x81\x80' + d[4:6] + b'\0\1\0\0\0\0' + d[12:] + b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + socket.inet_aton(ip), a)
for f, a in ((line, (443,)), (line, (8443,)), (names, ('203.0.113.7', 'dns outside', '203.0.113.7')), (names, ('10.64.0.1', 'dns of the VPN', '203.0.113.7'))): threading.Thread(target=f, args=a, daemon=True).start()
'''
    for old in ("(udp, ('10.64.0.1', 53, 'dns of the VPN')),", ' (tcp, (443,)),'):          # these two answer in another way here
        assert w.count(old) == 1
        w = w.replace(old, '')
    assert 'while True: time.sleep(60)' in w
    return w.replace('while True: time.sleep(60)', more + 'while True: time.sleep(60)')


def inside(tmp):
    """runs as root of a user, network, mount, cgroup and pid namespace"""
    from vpntest import keypair
    b = Box(tmp)
    sh = b.sh
    print(sh('mount --make-rprivate /; mount -t tmpfs t /tmp2 2>/dev/null; mount -t tmpfs t /run; mkdir -p /run/privos /run/tor /run/netns; mount -t cgroup2 none /sys/fs/cgroup; ip link set lo up; '
             'mkdir -p /run/etc/up /run/etc/work; mount -t overlay o -o lowerdir=/etc,upperdir=/run/etc/up,workdir=/run/etc/work /etc && mkdir -p /etc/privos; '
             'chown 105:105 /run/tor; echo standalone > /run/privos/mode; mkdir /sys/fs/cgroup/privosapps.slice'), flush=True)
    if not check('the box of the test is there (cgroups, /run, /etc of its own)', os.path.isdir('/etc/privos') and os.path.isdir('/sys/fs/cgroup/privosapps.slice') and not os.listdir('/etc/privos'), sh('mount | tail -n 5; ls -la /etc/privos')):
        return
    # vpn-net reads /usr/share/privos and calls /usr/lib/privos/apps-handler: /usr gets a layer of its own as well
    # (the folders are made in the layer: those of the computer belong to a root that does not exist in here)
    sh('mkdir -p /run/usr/up/share/privos /run/usr/up/lib/privos /run/usr/work; mount -t overlay o -o lowerdir=/usr,upperdir=/run/usr/up,workdir=/run/usr/work /usr')
    recipe = open(LFS + '/stage2/60-netmode.sh', encoding='utf-8').read()
    open('/usr/share/privos/nft-standalone.conf', 'w').write(re.search(r"nft-standalone\.conf <<'EOT'\n(.*?)\nEOT\n", recipe, re.S).group(1) + '\n')
    for name, text in (('tor.py', TOR), ('app.py', APP), ('root.py', ROOT_SIDE), ('wg.py', WG), ('world.py', world_program())):
        open(tmp + '/' + name, 'w').write(text)
    open('/usr/lib/privos/apps-handler', 'w').write('#!/bin/sh\nexec /usr/bin/python3 -I %s/root.py %s %s "$@"\n' % (tmp, APPS, tmp))
    os.chmod('/usr/lib/privos/apps-handler', 0o755)
    os.makedirs(tmp + '/entries', exist_ok=True)
    open(tmp + '/entries/browser.desktop', 'w').write('[Desktop Entry]\nExec=/usr/bin/python3 %U\n')
    r = subprocess.run(['gcc', '-O2', '-Wall', '-Wextra', '-Werror', '-static', '-o', tmp + '/privos-run', APPS + '/privos-run.c'], capture_output=True, text=True)
    check('privos-run is built', r.returncode == 0, r.stderr)
    sh('chmod -R go+rX ' + tmp)
    # ---- the card, the world, the VPN, Tor
    skey, spub = keypair()
    ckey, cpub = keypair()
    b.server_public = spub
    b.conf = {'ENDPOINT': '198.51.100.9', 'PORT': '51820', 'PEER': spub, 'ADDRESS': '10.0.0.2', 'KEY': ckey, 'DNS': '10.64.0.1', 'NAME': 'test', 'PLACE': 'here'}
    print(sh('ip netns add world; ip link add nic0 type veth peer name w0; ip link set w0 netns world; ip addr add 192.168.77.10/24 dev nic0; ip link set nic0 up; '
             'sysctl -qw net.netfilter.nf_conntrack_acct=1'), flush=True)
    procs = [subprocess.Popen(['ip', 'netns', 'exec', 'world', sys.executable, '-I', tmp + '/world.py', skey, cpub, '51820'], stdout=open('/tmp/world.log', 'w'), stderr=subprocess.STDOUT),
             subprocess.Popen([sys.executable, '-I', tmp + '/tor.py'], stdout=open('/tmp/tor.log', 'w'), stderr=subprocess.STDOUT)]
    time.sleep(1.5)
    sh('ip route add default via 192.168.77.1')
    procs.append(subprocess.Popen([sys.executable, '-I', tmp + '/root.py', APPS, tmp], stderr=open('/tmp/root.log', 'w')))
    out = b.vpn(False)
    time.sleep(0.7)
    if not check('the world, Tor and the root side are there; the rules are loaded', 'wireguard: 0' in open('/tmp/world.log').read() and 'tor is there' in open('/tmp/tor.log').read() and not out
                 and os.path.exists('/run/privos/apps.sock') and 'app_vpn' in sh('nft list ruleset'), open('/tmp/world.log').read() + open('/tmp/tor.log').read() + out + open('/tmp/root.log').read()):
        return
    try:
        scenes(b)
    finally:
        for p in procs:
            p.kill()
    out = open('/tmp/root.log').read()
    check('the root side has nothing to complain about', not out.strip(), out)


ME, VIA_TOR, VIA_VPN = 'you are ', 'you are 192.168.77.10', 'you are 10.0.0.2'
WEB = ('203.0.113.7', 443)


def scenes(b):
    # ---- everything through Tor (the stand-in connects from the network card, so the server sees the card's address: that is what "through Tor" looks like here)
    a = App(b, 'org.x.Chat')
    check('an app is in its own control group', re.search(r'/privosapps\.slice/app-org\.x\.Chat-[0-9a-f]{8}\.scope$', str(a('cgroup'))), a('cgroup'))
    check('an app of the list "Tor" keeps its environment', 'LD_PRELOAD_X' in a('env'))
    b.seen()
    r = a('open', 'one', *WEB), a('dns', 'chat.example')
    s = b.seen()
    tor_only = ('TCP 192.168.77.10 > 203.0.113.7:443', 'ARP')
    check('without a rule: names and connections go through Tor', r == (VIA_TOR, '203.0.113.7') and not [k for k in s['wire'] if k not in tor_only] and not s['served'].get('dns outside'), (r, s))
    r = a('udp', '203.0.113.7', 7778), a('dns', 'chat.example', '192.168.77.1'), a('udp', '192.168.77.1', 9999)
    s = b.seen()
    check('without a rule: UDP goes nowhere, a name lookup at the router ends at Tor', r[0].startswith('NOT') and r[1] == '203.0.113.7' and r[2].startswith('NOT') and not s['served'], (r, s))
    # ---- blocked, while it runs
    check('block: no password needed', b.request(op='block', id='org.x.Chat', on=True) == {'ok': True})
    t0 = time.time()
    r = a('say', 'one'), a('open', 'two', *WEB), a('dns', 'chat.example'), a('socks', 's', 'chat.example', 443), a('udp', '203.0.113.7', 7778)
    s = b.seen()
    check('blocked: the open connection ends and nothing new gets out, also not through Tor\'s own port', all(str(x).startswith('NOT') or x == '' for x in r) and not s['served'], (r, s))
    check('blocked: the app hears it at once, it does not hang', time.time() - t0 < 4, time.time() - t0)
    c = App(b, 'org.x.Other')
    check('another app is not touched by it', c('open', 'one', *WEB) == VIA_TOR and c('dns', 'x.example') == '203.0.113.7')
    r = a('run', [b.tmp + '/privos-run', 'org.x.Other', '--', '/bin/cat', '/proc/self/cgroup'])
    check('a blocked app cannot start itself as another one', 'app-org.x.Chat-' in r, r)
    check('unblocked: it works again', b.request(op='block', id='org.x.Chat', on=False) == {'ok': True} and a('open', 'three', *WEB) == VIA_TOR, '')
    # ---- the VPN without a VPN
    fl = b.tmp + '/flatpak'
    check('set to the VPN: root\'s password is needed', b.request(op='set', id='browser', net='vpn', password='x') == {'ok': False, 'error': 'bad-password'}
          and b.request(op='set', id='browser', net='vpn', password='right') == {'ok': True})
    v = App(b, 'browser')
    b.seen()
    r = v('cgroup'), v('env'), v('open', 'one', *WEB), v('dns', 'chat.example'), v('udp', '203.0.113.7', 7778)
    s = b.seen()
    check('an app for the VPN, but there is none: no internet, neither directly nor through Tor', 'app-browser-' in str(r[0]) and all(str(x).startswith('NOT') for x in r[2:]) and not s['served'] and not
          [k for k in s['wire'] if k != 'ARP'], (r, s))
    check('an app for the VPN gets only the harmless part of the environment', isinstance(r[1], dict) and 'LD_PRELOAD_X' not in r[1] and r[1].get('PATH') == '/usr/local/bin:/usr/bin:/usr/sbin' and r[1].get('LANG') == 'C', r[1])
    x = App(b, 'browser', argv=['/bin/cat'])
    out = x('hello')
    check('another program that says it is this app is not started', str(out).startswith('GONE') and 'other-program' in str(out), out)
    # ---- with the VPN
    out = b.vpn(True)
    ok = any(v('open', 'one', *WEB) == VIA_VPN or time.sleep(1) for _ in range(12))
    check('the VPN is on: the running app has internet through it', ok, (out, v('open', 'one', *WEB), b.sh('ip rule; ip route show table 5056; nft list ruleset | head -n 80')))
    b.seen()
    r = v('say', 'one'), v('dns', 'chat.example'), v('udp', '203.0.113.7', 7778), v('dns', 'chat.example', '203.0.113.7')
    s = b.seen()
    check('its names are looked up at the VPN\'s name server, whichever one it asks', r[1] == '203.0.113.7' == r[3] and s['served'].get('dns of the VPN from 10.0.0.2') == 2 and not s['served'].get('dns outside from 10.0.0.2'), (r, s))
    check('UDP works too (calls)', r[2] == 'hello', r[2])
    r = v('dns', 'chat.example', '192.168.77.1'), v('udp', '203.0.113.7', 7778, '192.168.77.10')
    s2 = b.seen()
    check('... also when it asks the router for a name, or sends from the address of the network card: into the tunnel, with the tunnel\'s address', r == ('203.0.113.7', 'hello')
          and s2['served'].get('dns of the VPN from 10.0.0.2') == 1 and s2['served'].get('udp from 10.0.0.2') == 1 and not [k for k in s2['wire'] if k not in ('ARP', 'UDP 192.168.77.10 > 198.51.100.9:51820')], (r, s2))
    wire = lambda s: [k for k in s['wire'] if k not in ('ARP', 'UDP 192.168.77.10 > 198.51.100.9:51820')]
    check('the wire sees nothing but the tunnel', not wire(s) and s['wire'].get('UDP 192.168.77.10 > 198.51.100.9:51820'), s)
    r = v('udp', '192.168.77.1', 53), v('open', 'lan', '192.168.77.1', 53, 1), v('udp', '10.64.0.1', 9999), v('udp', '198.51.100.9', 51820), v('open', 'srv', '198.51.100.9', 443, 1)
    s = b.seen()
    check('it cannot reach the local network, the VPN\'s own machines or the VPN server past the tunnel', all(str(x).startswith('NOT') for x in r[1:]) and not wire(s) and not s['served'].get('dns of the network from 192.168.77.10'), (r, s))
    r = c('open', 'two', *WEB), c('dns', 'x.example'), c('udp', '203.0.113.7', 7778)
    s = b.seen()
    check('other apps still go through Tor, and Tor through the VPN', r[:2] == (VIA_VPN, '203.0.113.7') and r[2].startswith('NOT') and not wire(s) and not s['served'].get('dns of the VPN from 10.0.0.2'), (r, s))
    p = App(b, 'x', plain=True)
    r = p('open', 'one', *WEB), p('udp', '203.0.113.7', 7778)
    check('a program without a group goes through Tor', r[0] == VIA_VPN and r[1].startswith('NOT') and 'privosapps' not in p('cgroup'), r)
    # ---- the net watcher, while all this runs
    watcher(b, v, c)
    # ---- switched while it runs
    v('open', 'old', *WEB)
    check('back to Tor needs no password', b.request(op='set', id='browser', net='tor') == {'ok': True})
    r = v('say', 'old'), v('open', 'new', *WEB), v('udp', '203.0.113.7', 7778)
    check('switched to Tor while it runs: the old connection ends, new ones go through Tor', (r[0].startswith('NOT') or r[0] == '') and r[1] == VIA_VPN and r[2].startswith('NOT'), r)
    b.request(op='set', id='browser', net='vpn', password='right')
    r = v('say', 'new'), v('udp', '203.0.113.7', 7778), v('open', 'new2', *WEB)
    check('and back again: the connection through Tor ends, the new way works', (r[0].startswith('NOT') or r[0] == '') and r[1:] == ('hello', VIA_VPN), r)
    # ---- a VPN without a name server of its own
    b.vpn(True, dns=False)
    any(v('open', 'n', *WEB) == VIA_VPN or time.sleep(1) for _ in range(12))
    b.seen()
    r = v('dns', 'chat.example'), v('udp', '203.0.113.7', 7778)
    s = b.seen()
    check('a VPN without a name server: Tor looks the names up, the rest works', r == ('203.0.113.7', 'hello') and not s['served'].get('dns of the VPN from 10.0.0.2') and not wire(s), (r, s))
    # ---- the tunnel disappears, the VPN is switched off
    b.vpn(True)
    any(v('open', 'n', *WEB) == VIA_VPN or time.sleep(1) for _ in range(12))
    b.sh('ip link del vpn0')
    b.seen()
    r = v('say', 'n'), v('open', 'm', *WEB), v('dns', 'chat.example'), v('udp', '203.0.113.7', 7778), c('open', 'q', *WEB)
    s = b.seen()
    check('the tunnel is gone: nobody gets out past it', all(x.startswith('NOT') or x == '' for x in r) and not s['served'] and not wire(s), (r, s))
    b.vpn(False)
    b.seen()
    r = v('say', 'n'), v('open', 'm', *WEB), v('dns', 'chat.example'), v('udp', '203.0.113.7', 7778)
    v.end()
    s = b.seen()
    check('the VPN is switched off: the app has no internet again, not even its last packets get out', all(x.startswith('NOT') or x == '' for x in r) and not s['served'] and not [k for k in s['wire'] if k != 'ARP'], (r, s))
    check('... and the others go through Tor', c('open', 'z', *WEB) == VIA_TOR)
    # ---- many apps come and go while the rules are loaded
    stop, wrong = threading.Event(), []

    def churn(name):
        while not stop.is_set():
            k = App(b, name, argv=['/bin/true'])
            k.p.wait()
            if k.p.returncode:
                wrong.append(k.p.stderr.read())
            for d in os.listdir('/sys/fs/cgroup/privosapps.slice'):       # (systemd's part)
                if name in d:
                    os.rmdir('/sys/fs/cgroup/privosapps.slice/' + d)
    ts = [threading.Thread(target=churn, args=('org.x.Short%d' % i,)) for i in range(4)]
    [t.start() for t in ts]
    res = [subprocess.run([LFS + '/branding/vpn/vpn-net', 'load'], capture_output=True, text=True) for _ in range(12)]
    lst = [b.request(op='block', id='org.x.Nobody', on=bool(i % 2)) for i in range(12)]
    stop.set()
    [t.join() for t in ts]
    check('apps come and go while the rules are loaded and the list changes: all of it works', not wrong and all(r.returncode == 0 for r in res) and all(r['ok'] for r in lst),
          (wrong[:3], [r.stderr[-300:] for r in res if r.returncode], lst))
    # ---- no root side
    os.rename('/run/privos/apps.sock', '/run/privos/apps.away')
    n = App(b, 'org.x.Chat', argv=['/usr/bin/python3', '-I', b.tmp + '/app.py'])
    m = App(b, 'browser')
    check('the root side is away: an ordinary app starts (through Tor), one with a rule does not', n('open', 'one', *WEB) == VIA_TOR and str(m('cgroup')).startswith('GONE'), '')
    os.rename('/run/privos/apps.away', '/run/privos/apps.sock')
    for z in (a, c, p, n, m, x):
        z.end()


def watcher(b, v, c):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(10)
    s.connect('/run/privos/apps.sock')
    s.sendall(b'{"op": "watch"}\n')
    f = s.makefile()
    first = json.loads(f.readline())
    if not check('net watcher: starts with the apps that run', first['ok'] and {'browser', 'org.x.Other'} <= {a['id'] for a in first['apps'] if a['running']} and first['vpn'] is True,
                 (first, open('/tmp/root.log').read())):
        return
    v('dns', 'cdn.example.org')
    v('open', 'w', *WEB)
    v('send', 'w', 3000000)
    c('dns', 'forum.example.org')
    c('open', 'w', '203.0.113.7', 8443)
    c('socks', 's', 'shop.example.com', 443)
    c('send', 's', 500000)
    k = App(b, 'org.x.Brief')                                  # opens, loads and ends between two looks
    k('open', 'w', *WEB)
    k('send', 'w', 700000)
    k.end()
    got = {}
    peak = 0
    for _ in range(3):
        r = json.loads(f.readline())
        got = {a['id']: a for a in r['apps']}
        peak = max(peak, got['browser']['down_rate'])
    B, C, K = got.get('browser', {}), got.get('org.x.Other', {}), got.get('org.x.Brief', {})
    names = lambda a: {(x['name'], x['port'], x['via']) for x in a.get('servers', [])}
    check('net watcher: an app in the VPN, its server by name, and how much it loads', ('cdn.example.org', 443, 'vpn') in names(B) and 3000000 < B['down'] < 3400000 and peak > 500000, B)
    check('net watcher: an app through Tor, and what it asked Tor for by name', ('forum.example.org', 8443, 'tor') in names(C) and ('shop.example.com', 443, 'tor') in names(C) and 500000 < C['down'] < 700000, C)
    check('net watcher: an app that came and went between two looks is counted', 700000 < K.get('down', 0) < 900000 and not K.get('running'), K)
    s.shutdown(2)
    s.close()
    time.sleep(1)
    check('net watcher: ends with its window', b.sh('pgrep -fc "root.py %s" ' % APPS).strip() == '1', b.sh('pgrep -fa root.py'))


# ================================================================================================================== in a VM, the real system
# an app that keeps talking: every second a new connection and a name lookup; what it got goes into a file
TALKER = r"""
import socket, sys, time
log = open(sys.argv[1], 'a', buffering=1)
s = None
while True:
    try:
        if s is None:
            s = socket.create_connection(('203.0.113.7', 7779), 2); s.settimeout(2)
        s.sendall(b'x' * 1000); s.recv(100); log.write('old ')
    except OSError as e:
        s = None; log.write('lost ')
    try:
        c = socket.create_connection(('203.0.113.7', 9001), 2); c.settimeout(2); log.write('GOT ' if c.recv(50) else 'EMPTY '); c.close()
    except OSError as e:
        log.write(type(e).__name__ + ' ')
    log.write('\n'); time.sleep(1)
"""
ECHO = r"""
import socket, threading
def one(c):
    try:
        while True:
            d = c.recv(4000)
            if not d: return
            c.sendall(b'ok')
    except OSError: pass
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('203.0.113.7', 7779)); s.listen(9)
while True: threading.Thread(target=one, args=(s.accept()[0],), daemon=True).start()
"""


def vm(img, out):
    import vpntest
    from vmdesk import Desk, PW
    d = Desk(img, out, nics=['-nic', 'none'], mem='2560M', cpus=4)
    d.log = False
    t = vpntest.T(desk=d)
    try:
        check('boot', d.boot())
        t.sh('echo "root:%s" | chpasswd; rm -f /run/privos/gateway-auth; mkdir -p /opt/vt; chmod 755 /opt/vt' % PW)
        d.put('/opt/vt/probe.py', vpntest.PROBE)
        d.put('/opt/vt/talker.py', TALKER)
        d.put('/tmp/echo.py', ECHO)

        def user(cmd, wait=60):
            return t.sh("su - user -c %s 2>&1" % ("'" + cmd.replace("'", "'\\''") + "'"), wait)

        def net(what, pw=PW):
            out = t.sh("printf '%%s\\n' '%s' | su - user -c 'privos-net %s --json' 2>&1" % (pw, what))
            try:
                return json.loads(out[out.index('{'):out.rindex('}') + 1])
            except ValueError:
                return {'text': out}

        def app(*what, name='vt'):
            """a connection from inside an app"""
            out = user('privos-run %s -- /usr/bin/python3 -I /opt/vt/probe.py 0 0 %s' % (name, ' '.join(map(str, what))))
            return 'GOT' if 'GOT' in out else 'NOT' if 'NOT' in out else out
        TCP = ('tcp', '203.0.113.7', 9001, 4)
        # ---- the parts
        out = t.sh('systemctl is-active privos-apps.socket; stat -c %a:%U:%G /run/privos/apps.sock; sysctl -n net.netfilter.nf_conntrack_acct; nft list ruleset | grep -c "socket cgroupv2"')
        check('the socket of the root side: only for the desktop user\'s group; the kernel counts per connection; the rules know the groups', out.split()[:3] == ['active', '660:root:gatewayctl', '1']
              and int(out.split()[3]) >= 4, out)
        out = t.sh("su -s /bin/sh nobody -c 'privos-net list --json' 2>&1")
        check('nobody else can ask', 'no-service' in out, out)
        r = net('list')
        check('nothing is set', r.get('ok') and r['apps'] == {} and r['running'] == {}, r)
        out = user('privos-run vt -- cat /proc/self/cgroup')
        check('an app gets a group of its own', re.search(r'^0::/privosapps\.slice/app-vt-[0-9a-f]{8}\.scope$', out, re.M), out)
        out = user('for i in 1 2 3 4 5; do privos-run vt -- /usr/bin/true; done; s=$(date +%s%N); for i in 1 2 3 4 5 6 7 8 9 10; do privos-run vt -- /usr/bin/true; done; e=$(date +%s%N); echo ms=$(( (e - s) / 10000000 ))')
        ms = int((re.findall(r'ms=(\d+)', out) or [9999])[0])
        check('that costs %d ms when an app starts' % ms, ms < 300, out)
        time.sleep(1)
        check('... and nothing is left of it', t.sh('ls /sys/fs/cgroup/privosapps.slice 2>/dev/null | grep -c scope').strip() == '0', t.sh('ls /sys/fs/cgroup/privosapps.slice'))
        # ---- the VPN for an app, and none is on
        check('the VPN for an app: not without root\'s password', net('vpn vt /usr/bin/python3', 'wrong').get('error') == 'bad-password')
        check('... and with it', net('vpn vt /usr/bin/python3').get('ok') is True, t.sh('cat /etc/privos/apps.conf'))
        # ---- the world, and the VPN on
        check('a VPN server inside the VM, and the VPN is on', t.connect())
        t.sh('(ip netns exec world setsid python3 -I /tmp/echo.py > /dev/null 2>&1 &); sleep 1')
        t.seen(reset=True)
        a, b = app(*TCP), app(*TCP, name='other')
        s = t.seen(reset=True)
        check('the app is outside the tunnel nowhere and inside it at its goal; another app goes to Tor', a == 'GOT' and b != 'GOT' and s['served'].get('tcp from 10.0.0.2') == 1 and not s['served'].get('tcp from 192.168.77.10'), (a, b, s))
        vpntest.bad, vpntest.total = bad, 0
        odd = [k for k in s['wire'] if k not in ('ARP', 'DHCP', 'UDP 192.168.77.10 > 198.51.100.9:51820')]
        check('... the wire sees only WireGuard', not odd, odd)
        r = app('udp', '9.9.9.9', 53, 3), app('udp', '192.168.77.1', 9999, 1), app('udp', '203.0.113.7', 7778, 3)
        s = t.seen(reset=True)
        check('its name lookups go to the server of the VPN, the local network is out of reach, UDP works', r == ('GOT', 'NOT', 'GOT') and s['served'].get('dns of the VPN from 10.0.0.2') and not s['served'].get('dns of the network from 192.168.77.10'), (r, s['served']))
        # ---- pretending
        out = user('privos-run vt -- /usr/bin/cat /etc/hostname')
        check('another program does not start under its name', out.strip() == 'privos-run: vt: other-program', out)
        out = user('privos-run vt -- env LD_PRELOAD=/tmp/evil.so /usr/bin/python3 -I -c pass; privos-run vt -- /usr/bin/env PYTHONHOME=/tmp /usr/bin/python3 -I -c pass')
        check('... nor the right one with other settings in front of it', out.count('privos-run: vt: other-program') == 2, out)
        out = user('LD_PRELOAD=/tmp/evil.so PYTHONSTARTUP=/tmp/x privos-run vt -- /usr/bin/python3 -I -c "import os; print(sorted(k for k in os.environ if k[:3] in (chr(76)+chr(68)+chr(95), chr(80)+chr(89)+chr(84))))"')
        check('nothing that loads other code gets into it from outside', '[]' in out, out)
        out = user('/usr/bin/python3 -I /opt/vt/probe.py 0 0 tcp 203.0.113.7 9001 3; privos-run other -- /usr/bin/python3 -I /opt/vt/probe.py 0 0 tcp 203.0.113.7 9001 3')
        check('the same program, started without the rule, does not get into the tunnel', 'GOT hello' not in out, out)
        # ---- while it runs
        user('rm -f talk.log; (setsid privos-run vt -- /usr/bin/python3 -I /opt/vt/talker.py /home/user/talk.log > /dev/null 2>&1 &) ; sleep 4')

        def talk(wait=4):
            t.sh('sleep %d' % wait)
            return t.sh('tail -n 2 /home/user/talk.log')
        a = talk(1)
        r = net('block vt')
        b = talk()
        s0 = t.seen(reset=True)
        b2, s = talk(3), t.seen()
        check('a click takes the internet away from an app that runs: also from its open connection', 'GOT' in a and 'old' in a and r.get('ok') and 'GOT' not in b2 and 'old' not in b2 and not s['served'], (a, b2, s['served']))
        net('allow vt')
        c = talk()
        check('... and back', 'GOT' in c and 'old' in c, c)
        # ---- the net watcher
        out = user('timeout 9 privos-net watch --json | head -n 3 | tail -n 1', 40)
        try:
            w = json.loads(out[out.index('{'):out.rindex('}') + 1])
        except ValueError:
            w = {'apps': []}
        m = next((a for a in w['apps'] if a['id'] == 'vt'), None)
        check('the net watcher: the app, its server, how much it sends', m and m['net'] == 'vpn' and any(v['ip'] == '203.0.113.7' and v['port'] == 7779 and v['up'] > 1500 for v in m['servers']), out[-900:])
        # ---- the VPN is switched off
        t.seen(reset=True)
        r = t.vpn('off')
        c = talk()
        s = t.seen(reset=True)
        check('the VPN is switched off: the app has no internet, and nothing of it goes past the tunnel', r.get('ok') and 'GOT' not in c and not s['served'].get('tcp from 192.168.77.10') and not any('203.0.113.7' in k for k in s['wire']), (c, s))
        r = net('tor vt')
        c = talk()
        s = t.seen(reset=True)
        check('back to Tor while it runs: it still does not reach that server directly', r.get('ok') and 'GOT' not in c and not any('203.0.113.7' in k and 'tcp' in k for k in s['served']), (c, s['served']))
        t.sh('pkill -f talker.py')
        r = t.vpn('on')
        # ---- a new start of the computer
        check('the rule for an app is there after a new start', net('vpn vt /usr/bin/python3').get('ok'))
        t.sh('sync')
        d.vm.send('reboot\r')
        time.sleep(8)
        d.vm.buf = ''
        check('it starts again', d.vm.expect(r'privos login:', 150) and d.vm.login_root(PW))
        d.put('/tmp/world.py', vpntest.WORLD)
        d.put('/tmp/probe.py', vpntest.PROBE)
        t.world(t.client)
        t.address()
        ok = any(app(*TCP) == 'GOT' or time.sleep(2) for _ in range(12))
        s = t.seen(reset=True)
        check('... and the app goes through the VPN again', ok and s['served'].get('tcp from 10.0.0.2') and not s['served'].get('tcp from 192.168.77.10'), s)
        # ---- the desktop
        d.start_desktop(wait=12)
        d.vm.key('meta_l-ret')
        time.sleep(6)
        out = t.sh('cat /proc/$(pgrep -u user -x kitty | head -n 1)/cgroup; cat /proc/$(pgrep -u user -x quickshell | head -n 1)/cgroup')
        check('desktop: the terminal is in a group of its own, the shell is not in one', re.search(r'app-kitty-[0-9a-f]{8}\.scope', out) and 'privosapps' not in out.strip().splitlines()[-1], out)
        watch_page(t, d, user, net)
        out = t.sh("journalctl -b --no-pager -o cat -u 'privos-apps@*' -p warning; systemctl --failed --no-legend --plain")
        check('the root side has nothing to complain about, no failed service', not out.strip(), out[-600:])
        out = t.sh('systemd-analyze security --no-pager privos-apps@x.service 2>/dev/null | tail -n 1')
        print('      ' + out.strip()[:200], flush=True)
    finally:
        d.close()


def watch_page(t, d, user, net):
    """Settings > Net watcher, with the mouse: the app that sends something is there, and its button takes the internet away and gives it back"""
    import theme
    t.sh('pkill -x kitty; (ip netns exec world setsid python3 -I /tmp/echo.py > /dev/null 2>&1 &)')
    user('rm -f talk.log; (setsid privos-run vt -- /usr/bin/python3 -I /opt/vt/talker.py /home/user/talk.log > /dev/null 2>&1 &) ; sleep 2')
    d.user('privos-shell settings watch', show=False)
    time.sleep(8)
    win = next((c for c in json.loads(d.user('hyprctl clients -j', show=False) or '[]') if c.get('title') == 'PrivOS Settings'), None)
    if not check('Settings > Net watcher: the window is there', win is not None):
        return
    (x, y), (w, h) = win['at'], win['size']

    def cursor():
        m = re.search(r'(-?\d+), *(-?\d+)', d.user('hyprctl cursorpos', show=False))
        return (int(m.group(1)), int(m.group(2))) if m else None

    def button(name):
        d.vm.move_to(x + 100, y + h - 40, cursor)
        time.sleep(1)
        f = theme.fields(d.shot(name), x + w - 28 - 10 - 105, y + 60, y + h, 95, 29, theme.EDGE)
        return (x + w - 28 - 10 - 55, f[0]) if f else None

    def talk():
        t.sh('sleep 6')
        return t.sh('tail -n 1 /home/user/talk.log')
    at = button('watch')
    if not check('... with the app in it, and its button', at is not None):
        return
    a = talk()
    d.vm.click_at(*at, cursor)
    b, rule = talk(), net('list')['apps'].get('vt')
    at = button('watch-blocked')
    d.vm.click_at(*(at or (x, y)), cursor)
    c = talk()
    button('watch-again')
    check('... a click takes its internet away, another one gives it back, without a password', 'GOT' in a and 'GOT' not in b and 'GOT' in c, (a, b, rule, c))
    d.user('privos-shell settings toggle', show=False)


def main():
    global total
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if len(args) == 2 and sys.argv[1] != '--inside':
        vm(*args)
        return
    if sys.argv[1:2] == ['--inside']:
        inside(sys.argv[2])
        print('@%d %s' % (total, json.dumps(bad)))
        return
    tmp = tempfile.mkdtemp(prefix='appnettest-')
    try:
        units(tmp)
        box = tmp + '/box'
        os.mkdir(box)
        os.chmod(tmp, 0o755)
        cmd = ['systemd-run', '--user', '--scope', '-q', '-p', 'Delegate=yes', 'unshare', '--map-root-user', '--map-auto', '--net', '--mount', '--cgroup', '--uts', '--ipc', '--pid', '--fork', '--mount-proc',
               '--kill-child', sys.executable, '-u', '-I', os.path.abspath(__file__), '--inside', box]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        last = ''
        for line in p.stdout:
            if line.startswith('@'):
                last = line
            elif line.strip():
                print(line, end='', flush=True)
        n, _, l = last[1:].partition(' ')
        check('the part in the namespaces came to its end', bool(last) and p.wait() == 0, last)
        total += int(n or 0)
        bad.extend(json.loads(l or '[]'))
    finally:
        subprocess.run(['rm', '-rf', tmp]) if tmp.startswith(tempfile.gettempdir()) else None


if __name__ == '__main__':
    main()
    if sys.argv[1:2] != ['--inside']:
        print('\nappnettest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED:\n  - %s' % (len(bad), '\n  - '.join(bad))))
        sys.exit(1 if bad else 0)
