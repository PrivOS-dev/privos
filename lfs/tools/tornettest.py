#!/usr/bin/env python3
"""The one test that needs the REAL internet: does PrivOS connect to the real Tor network, and does nothing but Tor leave the machine?

    python3 -u -I tools/tornettest.py IMAGE OUTDIR [desktop,gateway,clock,sources]

It is NOT part of testall.py: everything there is hermetic. Run it only if you want your line to be used: the Tor in the VM connects to
relays from your address, and through Tor the VM asks check.torproject.org, the Tor Project's onion site, the page of the releases (the first
byte of a file) and the time sources of the clock. Nothing is downloaded and nobody logs in anywhere.

  desktop   Tor connects; what the bar shows meanwhile; a program, the browser and an onion site through Tor; the network goes away and
            comes back; the clock
  gateway   the Gateway desktop: the control centre with real circuits, a new identity
  clock     the same first start with a clock that is wrong by days (ahead) and by years (behind), and with an old image
  sources   only when named: asks every onion service on the clock's list once

IMAGE is only read. Every part runs on its own copy, and the network card is recorded: afterwards every packet that left the VM must be
DHCP, ARP or a connection to a relay from Tor's own lists. The copies and the recordings are deleted; addresses are never printed."""
import base64, collections, datetime, gzip, json, os, re, struct, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
PW = 'privos-test-only-1'
ONION = '2gzyxa5ihm7nsggfxnu52rck2vv4rvmdlkiu3zzui5du4xyclen53wid.onion'          # www.torproject.org
MAC = bytes.fromhex('525400123456')
bad, total = [], 0


def clean(text):
    """no addresses in the output: not of relays, not of exits, not of this line"""
    return re.sub(r'\b\d{1,3}(?:\.\d{1,3}){3}\b', '<address>', str(text))


def check(what, ok, detail=''):
    global total
    total += 1
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '   [%s]' % clean(detail)[:700]), flush=True)
    if not ok:
        bad.append(what)
    return ok


def info(what, value):
    print('info  %s: %s' % (what, clean(value)), flush=True)


class Machine:
    def __init__(self, name, img, out, rtc=None, mem='3G', before=None):
        from vmdrive import VM
        self.name, self.dir = name, os.path.join(out, name)
        os.makedirs(self.dir, exist_ok=True)
        self.img, self.pcap = os.path.join(out, name + '.img'), os.path.join(out, name + '.pcap')
        subprocess.run(['cp', '--reflink=auto', img, self.img], check=True)
        if before:                                   # something to prepare without a network, before the start that counts
            vm = VM(self.img, self.dir, mem=mem, cpus=2, direct=False, vga='std', nics=['-nic', 'none'])
            vm.boot()
            vm.login_root(PW)
            vm.sh(before + '; sync', timeout=60)
            vm.send('poweroff\r')
            vm.p.wait(60)
            vm.close()
        # (without kvmclock: with it the guest takes the time from this computer and never looks at its own hardware clock)
        self.vm = VM(self.img, self.dir, mem=mem, cpus=2, direct=False, vga='std', cpu='max,kvmclock=off' if rtc else None, extra=['-rtc', 'base=' + rtc] if rtc else None,
                     nics=['-netdev', 'user,id=n0', '-device', 'virtio-net-pci,netdev=n0,id=nic0,mac=52:54:00:12:34:56',
                           '-object', 'filter-dump,id=dump0,netdev=n0,maxlen=128,file=' + self.pcap])
        self.t0 = time.time()
        self.vm.boot()
        self.vm.login_root(PW)
        self.sh('echo "user:%s" | chpasswd' % PW)

    def sh(self, cmd, timeout=60):
        return self.vm.sh(cmd, timeout=timeout)

    def state(self):
        m = re.search(r'(connecting|ready|offline) (\d+)', self.sh('cat /run/privos-tor/state 2>&1', 20))
        return (m.group(1), int(m.group(2))) if m else ('none', 0)

    def follow(self, want, timeout, each=1.0, look=None):
        """watch what Tor says until it is one of `want` -> (the changes with their time, reached?)"""
        t, seen = time.time(), []
        while time.time() - t < timeout:
            s = self.state()
            if not seen or seen[-1][1] != s:
                seen.append((round(time.time() - t, 1), s))
            if look:
                look(s)
            if s[0] in want:
                return seen, True
            time.sleep(each)
        return seen, False

    def desktop(self):
        """the desktop on the screen, its environment in /tmp/qsenv"""
        self.sh("openvt -s -c 2 -- sh -c 'su - user -c privos-desktop > /tmp/desktop.log 2>&1'; sleep 16; echo started", 60)
        self.env()

    def env(self):
        self.sh("pid=$(pgrep -u user -n quickshell); tr '\\0' '\\n' < /proc/$pid/environ | grep -E '^(DBUS_SESSION_BUS_ADDRESS|WAYLAND_DISPLAY|XDG_RUNTIME_DIR|"
                "HYPRLAND_INSTANCE_SIGNATURE|XDG_DATA_DIRS|XDG_CURRENT_DESKTOP|PATH|HOME|LANG)=' | sed \"s/=/='/;s/\\$/'/\" > /tmp/qsenv; chmod 644 /tmp/qsenv")

    def user(self, cmd, timeout=60):
        return self.sh("su user -c 'set -a; . /tmp/qsenv; set +a; %s'" % cmd, timeout)

    def titles(self):
        return self.user('hyprctl clients -j | grep \\"title\\"', 20)

    def page(self, url, want, timeout=150):
        """open a link in the browser -> seconds until a window with `want` in its title is there, None if it does not come"""
        t = time.time()
        self.user('xdg-open "%s" > /dev/null 2>&1 < /dev/null' % url)
        while time.time() - t < timeout:
            if want in self.titles():
                return round(time.time() - t)
            time.sleep(3)
        return None

    def bar(self, name):
        """the colour of the Tor display in the bar"""
        import theme
        return theme.status(self.vm.shot(name), (860, 1, 1280, 21))

    def offset(self):
        """how wrong the clock of the VM is, in seconds (against this computer)"""
        a = time.time()
        m = re.search(r'(?m)^(\d+\.\d+)', self.sh('date +%s.%N', 20))
        return float(m.group(1)) - (a + time.time()) / 2 if m else None

    def relays(self):
        """every relay this Tor knows, as (address, port): the signed list, and the first contacts that are built into the program"""
        s = self.sh("cat /var/lib/tor/cached-microdesc-consensus /var/lib/tor/cached-consensus 2>/dev/null | awk '/^r /{print $(NF-2), $(NF-1), $NF}' | sort -u | gzip -9 | base64 -w 160; echo @@; "
                    "strings -n 8 /usr/bin/tor | grep orport= | gzip -9 | base64 -w 160; echo @@", 120)
        out, parts = set(), s.split('@@')
        for i, part in enumerate(parts[:2]):
            try:
                text = gzip.decompress(base64.b64decode(''.join(re.findall(r'(?m)^[A-Za-z0-9+/=]+\s*$', part)))).decode()
            except Exception as e:
                info('the list of relays could not be read', '%d %s' % (i, e))
                continue
            for line in text.splitlines():
                if i == 0:
                    a, *ports = line.split()
                    out |= {(a, int(p)) for p in ports if p.isdigit()}
                else:
                    ors = [int(p) for p in re.findall(r'orport=(\d+)', line)]
                    for a, p in re.findall(r'(\d+\.\d+\.\d+\.\d+)(?::(\d+))?', line):
                        out |= {(a, x) for x in ors + ([int(p)] if p else [])}
        return out

    def through(self, limit=300):
        """seconds until a program gets an answer through Tor, None: it does not"""
        t = time.time()
        while time.time() - t < limit:
            if '"IsTor":true' in self.sh("su - user -c 'curl -s -m 12 https://check.torproject.org/api/ip'", 40).replace(' ', ''):
                return round(time.time() - t, 1)
        return None

    def close(self):
        """shut down, then look at every packet that left the machine"""
        try:
            known = self.relays()
        finally:
            self.vm.close()
        kinds, tcp = collections.Counter(), collections.Counter()
        with open(self.pcap, 'rb') as f:
            d = f.read()
        p = 24
        while p + 16 <= len(d):
            n = struct.unpack('<I', d[p + 8:p + 12])[0]
            f, p = d[p + 16:p + 16 + n], p + 16 + n
            if f[6:12] != MAC:
                continue
            if f[12:14] == b'\x08\x06':
                kinds['ARP'] += 1
            elif f[12:14] == b'\x08\x00':
                l4 = f[14 + (f[14] & 15) * 4:]
                if f[23] == 6:
                    tcp[('.'.join(map(str, f[30:34])), struct.unpack('>H', l4[2:4])[0])] += 1
                elif f[23] == 17:
                    kinds['UDP to port %d' % struct.unpack('>H', l4[2:4])[0]] += 1
                else:
                    kinds['IP protocol %d' % f[23]] += 1
            else:
                kinds['type 0x' + f[12:14].hex()] += 1
        strange = [a for a in tcp if a not in known]
        info('%s: what left the machine' % self.name, '%d packets to %d relays, %s' % (sum(tcp.values()), len(tcp) - len(strange), dict(kinds)))
        check('%s: every connection went to a relay from Tor\'s own lists (%d relays known)' % (self.name, len(known)), len(known) > 1000 and tcp and not strange,
              '%d known, %d of %d elsewhere, ports %s' % (len(known), len(strange), len(tcp), sorted({q for _, q in strange})))
        check('%s: besides that only DHCP and ARP: no DNS, no time server, no IPv6, nothing else' % self.name, set(kinds) <= {'ARP', 'UDP to port 67'}, dict(kinds))
        for f in (self.img, self.pcap):
            os.unlink(f)


ASK = """import collections, importlib.machinery, importlib.util, random, threading
l = importlib.machinery.SourceFileLoader('ts', '/usr/lib/privos/timesync')
ts = importlib.util.module_from_spec(importlib.util.spec_from_loader('ts', l)); l.exec_module(ts)
src, out = ts.parse_sources(open('/usr/share/privos/timesync-sources.conf').read())[0], collections.defaultdict(list)
def ask(s):
    for i in range(2):
        try:
            r = '%+.1f' % ts.fetch_date('127.0.0.1:9050', s, 75, 30, random.SystemRandom())[0]
            break
        except ts.FetchError as e:
            r = str(e)
    out['%d %s' % (s[0], s[1])].append(r)
t = [threading.Thread(target=ask, args=(s,)) for s in src]
for i in range(0, len(t), 5):
    [x.start() for x in t[i:i + 5]]; [x.join() for x in t[i:i + 5]]
for k in sorted(out): print('SOURCE', k, ' '.join(out[k]))
"""


def sources(m):
    """ask every time source of the clock once, as the clock itself would (it takes three of them, by chance)"""
    s = m.sh('echo %s | base64 -d > /tmp/ask.py; python3 -I /tmp/ask.py 2>&1 | tail -n 40' % base64.b64encode(ASK.encode()).decode(), 900)
    rows = re.findall(r'(?m)^SOURCE (\d) (\S+) (.*?)\s*$', s)
    good = [bool(re.search(r'[+-]\d', r)) for _, _, r in rows]
    check('the time sources of the clock answer (one that is down now and then is planned for)', len(rows) > 15 and sum(good) >= 0.7 * len(rows), s[-600:])
    info('time sources (pool, who, how far this clock is from theirs in seconds)', '; '.join(' '.join(r) for r in rows))


def curl(m):
    """one small question to check.torproject.org -> (Tor?, seconds, what came). An exit relay may fail (nobody's fault here): three tries"""
    said = []
    for i in range(3):
        s = m.sh("su - user -c \"curl -s -m 60 -w ' %{time_total} exit=%{exitcode} %{errormsg}' https://check.torproject.org/api/ip\"; echo", 80)
        t = re.search(r' (\d+\.\d+) exit=(\d+)([^\r\n]*)', s)
        said.append('%s s, exit %s%s' % t.groups() if t else s[-200:])
        if '"IsTor":true' in s.replace(' ', ''):
            if i:
                info('this answer needed %d tries' % (i + 1), said)
            return True, float(t.group(1)) if t else None, said
        time.sleep(3)
    return False, None, said


RELEASE = r"""
import importlib.machinery, importlib.util
s = importlib.util.spec_from_loader('fetch', importlib.machinery.SourceFileLoader('fetch', '/usr/lib/privos/update-fetch'))
f = importlib.util.module_from_spec(s); s.loader.exec_module(f)
u = f.tool().source() + '/latest/download/UPDATE'
if u[0] == '/': u = 'https://github.com/zen-browser/desktop/releases/latest/download/zen.linux-x86_64.tar.xz'
for start in (0, 100):
    try:
        with f.opened(u, start) as r: print('RELEASE', start, r.status, r.headers.get('Content-Range') or '-', r.url.split('/')[2], len(r.read(1)))
    except Exception as e: print('RELEASE', start, repr(e))
"""


def releases(m):
    """does the place where updates come from answer through Tor? The part of privos-update that downloads asks for the newest release and for a place
    in the middle of a file, and reads one byte of each. (An image without an address of its own asks for a file of the browser's project)"""
    for _ in range(3):                                     # (an exit relay may fail)
        s = m.sh('echo %s | base64 -d > /tmp/release.py; chmod 644 /tmp/release.py; su - user -c "python3 -I /tmp/release.py 2>&1"' % base64.b64encode(RELEASE.encode()).decode(), 240)
        got = re.findall(r'(?m)^RELEASE (\d+) (.*?)\s*$', s)
        ok = len(got) == 2 and got[0][1].startswith('200 ') and got[1][1].startswith('206 bytes 100-') and all(g[1].endswith(' 1') for g in got)
        if ok:
            break
        time.sleep(5)
    check('a release on the code host answers through Tor, from the beginning and from the middle of a file', ok, s[-600:])
    info('the answers', '; '.join(' '.join(g) for g in got))


def clock(m, what, limit, timeout):
    """wait until the clock is right and Tor is connected"""
    t, first, o = time.time(), m.offset(), None
    while time.time() - t < timeout:
        o = m.offset()
        if o is not None and abs(o) < limit and m.state()[0] == 'ready' and re.search(r', verified;', m.sh('privos-clock auto status 2>&1', 30)):
            break
        time.sleep(4)
    ok = o is not None and abs(o) < limit and m.state()[0] == 'ready'
    check('%s: the clock is right and Tor is connected' % what, ok, 'off by %s s, %s' % (o, m.state()))
    s = m.sh('journalctl -b -k -o short-iso --no-pager | head -n 1 | cut -c1-25; journalctl -b -o cat --no-pager | grep -E "rtc_cmos|setting system clock" | head -n 3', 30)
    info(what + ', the hardware clock at the start', ' | '.join(l.strip() for l in s.splitlines() if l.strip()))
    info(what, 'off by %.0f s at first, by %.1f s after %.0f s' % (first or 0, o or 0, time.time() - t))
    info(what + ', what the clock says', ' | '.join(l.strip() for l in m.sh('privos-clock status 2>&1', 30).splitlines() if l.strip())[:600])
    info(what + ', its log', ' | '.join(l.replace('privos-timesync: ', '') for l in m.sh('journalctl -b -u privos-timesync -u privos-timesync-floor -o cat --no-pager | tail -n 24', 30).splitlines() if 'privos-timesync:' in l)[:1500])


def part_desktop(img, out):
    m = Machine('desktop', img, out)
    try:
        seen, ok = m.follow(('ready',), 240)
        check('Tor connects to the real network by itself', ok, seen)
        info('from the login prompt on', ', '.join('%s s: %s %d' % (t, *s) for t, s in seen))
        info('since power-on', '%.0f s' % (time.time() - m.t0))
        m.desktop()
        time.sleep(6)
        check('the bar: green', m.bar('1-ready') == 'green')
        # again from the start, watched in the bar
        m.sh('systemctl restart tor')
        shots = []
        seen, ok = m.follow(('ready',), 240, each=1.5, look=lambda s: shots.append((s[0], m.bar('2-%02d-%s' % (len(shots), s[0])))) if len(shots) < 40 else None)
        time.sleep(6.5)
        last = m.bar('3-ready-again')
        # (the bar looks every five seconds: when Tor needs less than that, amber is never seen)
        check('Tor starts again: connected, and the bar is green', ok and last == 'green', (seen, shots, last))
        info('what the bar showed meanwhile', shots)
        info('the second time', ', '.join('%s s: %s %d' % (t, *s) for t, s in seen))
        ok, t, s = curl(m)
        check('a program of the user gets out through Tor (check.torproject.org says so)', ok, s)
        info('that answer took', '%s s' % t)
        s = m.sh("su - user -c 'getent ahostsv4 www.debian.org | wc -l; ping -c 1 -W 3 1.1.1.1 > /dev/null 2>&1; echo ping=$?'", 60)
        check('names are looked up through Tor; a ping does not get out', re.search(r'(?m)^[1-9]\d*\s*$', s) and 'ping=0' not in s, s)
        s = m.sh('su - user -c \'python3 -I -c "import socket, time; h = \\"%s\\"; t = time.time(); a = socket.gethostbyname(h); s = socket.create_connection((a, 80), 90); '
                 's.sendall(b\\"GET / HTTP/1.1\\\\r\\\\nHost: \\" + h.encode() + b\\"\\\\r\\\\nConnection: close\\\\r\\\\n\\\\r\\\\n\\"); print(\\"ONION\\", s.recv(300).split()[1].decode(), round(time.time() - t, 1))"\'' % ONION, 120)
        check('an onion site answers a program', re.search(r'ONION [23]\d\d', s), s)
        info('onion site', (re.findall(r'ONION .*', s) or ['?'])[-1])
        releases(m)
        t = m.page('https://check.torproject.org/', 'Congratulations')
        m.vm.shot('4-zen-check')
        check('Zen shows that it uses Tor (check.torproject.org)', t, m.titles())
        info('that page took', '%s s, the start of the browser included' % t)
        t = m.page('http://%s/' % ONION, 'Tor Project', 120)
        m.vm.shot('5-zen-onion')
        check('Zen opens an onion site', t, m.titles())
        info('that site took', '%s s' % t)
        m.sh('pkill -f /usr/lib/zen/zen')
        clock(m, 'the right clock at the start', 5, 600)
        # the cable is pulled
        m.vm.monitor('set_link nic0 off')
        seen, ok = m.follow(('offline',), 60)
        check('the cable is out: "offline" within ten seconds', ok and seen[-1][0] < 10, seen)
        time.sleep(6.5)
        check('... the bar is amber', m.bar('7-cable-out') == 'amber')
        time.sleep(60)                               # long enough for the connections to wait longer and longer between two tries
        t = time.time()
        m.vm.monitor('set_link nic0 on')
        seen, ok = m.follow(('ready',), 300)
        check('the cable is back: "ready" by itself', ok, seen)
        info('after the cable', ', '.join('%s s: %s %d' % (t, *s) for t, s in seen))
        ok = m.through()
        check('... and it is true: a program gets out', ok)
        info('a program got its answer', '%.0f s after the cable' % (time.time() - t))
        time.sleep(6.5)
        check('... the bar is green', m.bar('8-cable-in') == 'green')
        # the cable is in, but nobody answers any more (a router without internet)
        cut = "nft 'add table inet cut; add chain inet cut i { type filter hook input priority -400; }; add chain inet cut o { type filter hook output priority -400; }; " \
              "add rule inet cut i iifname != \"lo\" meta l4proto tcp drop; add rule inet cut o oifname != \"lo\" meta l4proto tcp drop'; echo done"
        m.sh(cut)
        seen, ok = m.follow(('offline',), 120, each=2)
        info('a dead line, nobody asks', seen)
        if not ok:
            m.sh("systemd-run -q --unit=asker --uid=user sh -c 'while true; do curl -s -m 30 -o /dev/null https://check.torproject.org/api/ip; sleep 1; done'")
            seen, ok = m.follow(('offline',), 240, each=2)
            info('a dead line, a program asks', seen)
            m.sh('systemctl stop asker')
        check('a dead line: "offline" after a while', ok, seen)
        t = time.time()
        m.sh('nft delete table inet cut')
        seen, ok = m.follow(('ready',), 300)
        check('the line is back: "ready" by itself', ok, seen)
        info('after the dead line', ', '.join('%s s: %s %d' % (t, *s) for t, s in seen))
        ok = m.through()
        check('... and it is true: a program gets out', ok)
        info('a program got its answer', '%.0f s after the line was back' % (time.time() - t))
        s = m.sh("systemctl --failed --no-legend | wc -l; journalctl -b -p warning -o cat --no-pager -u tor -u privos-torstate -u privos-timesync -u privos-netmode | tail -n 8", 30)
        check('no failed service', re.search(r'(?m)^0\s*$', s), s)
        info('warnings of Tor and the clock', ' | '.join(s.splitlines()[1:])[:900] or 'none')
    finally:
        m.close()


def part_gateway(img, out):
    m = Machine('gateway', img, out)

    def gw(args):
        s = m.sh('su - user -c "/usr/lib/privos/gateway-client %s" 2>&1' % args, 60)
        for line in s.splitlines():
            if line.strip().startswith('{'):
                try:
                    return json.loads(line)
                except ValueError:
                    pass
        return {}
    try:
        m.sh('systemctl restart getty@tty1; sleep 5')
        m.vm.key('g')
        m.vm.key('ret')
        time.sleep(2)
        m.vm.type(PW, fast=True)
        m.vm.key('ret')
        seen, ok = m.follow(('ready',), 240)
        check('Gateway: Tor connects', ok, seen)
        time.sleep(25)
        c = {}
        for _ in range(20):
            c = gw('circuits')
            if any(len(x.get('path') or x.get('hops') or []) >= 3 for x in c.get('circuits', [])):
                break
            time.sleep(3)
        n = [len(x.get('path') or x.get('hops') or []) for x in c.get('circuits', [])]
        check('Gateway: real circuits with three relays', c.get('ok') and any(x >= 3 for x in n), (list(c), n, list((c.get('circuits') or [{}])[0])))
        info('circuits (number of relays in each)', n)
        time.sleep(6)
        m.vm.shot('1-panel')
        r = gw('newnym')
        check('Gateway: a new identity', r.get('ok'), r)
        ok, t, s = curl(m)
        check('Gateway: a program that is not on Direct gets out through Tor', ok, s)
        m.vm.shot('2-panel-later')
        m.vm.monitor('set_link nic0 off')
        seen, ok = m.follow(('offline',), 60)
        time.sleep(6)
        r = gw('status').get('tor', {})
        m.vm.shot('3-panel-cable-out')
        check('Gateway: the cable is out: the panel says so', ok and r.get('state') == 'offline', (seen, r.get('state')))
        m.vm.monitor('set_link nic0 on')
        seen, ok = m.follow(('ready',), 300)
        check('Gateway: the cable is back: connected by itself', ok, seen)
    finally:
        m.close()


def part_clock(img, out):
    now = datetime.datetime.now(datetime.timezone.utc)
    old = int((now - datetime.timedelta(days=60)).timestamp())
    # an image that lay around for two months, on a computer with an empty battery: the clock starts at the day of the build
    aged = 'echo %d > /usr/share/privos/build-epoch; rm -rf /var/lib/privos/timesync/* /var/lib/tor/cached-*; touch -d @%d /usr/lib/clock-epoch' % (old, old)
    for name, rtc, before in (('five days ahead', now + datetime.timedelta(days=5), None), ('reset to 2020', datetime.datetime(2020, 1, 1), None),
                              ('reset to 2020 and an image of two months ago', datetime.datetime(2020, 1, 1), aged)):
        m = Machine('clock-' + name.replace(' ', '-'), img, out, rtc=rtc.strftime('%Y-%m-%dT%H:%M:%S'), mem='1536M', before=before)
        try:
            clock(m, 'a clock ' + name, 5, 1200)
            ok, t, s = curl(m)
            check('a clock %s: a program gets out through Tor afterwards' % name, ok, s)
        finally:
            m.close()


def part_sources(img, out):
    m = Machine('sources', img, out, mem='1536M')
    try:
        seen, ok = m.follow(('ready',), 240)
        clock(m, 'before the sources', 5, 600)
        sources(m)
    finally:
        m.close()


if __name__ == '__main__':
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    image, outdir = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    os.makedirs(outdir, exist_ok=True)
    for part in (sys.argv[3] if len(sys.argv) > 3 else 'desktop,gateway,clock').split(','):
        print('== ' + part, flush=True)
        try:
            {'desktop': part_desktop, 'gateway': part_gateway, 'clock': part_clock, 'sources': part_sources}[part](image, outdir)
        except Exception as e:                       # one part that breaks does not take the others with it
            check('%s: ran to the end' % part, False, '%s: %s' % (type(e).__name__, e))
    print('tornettest: %d checks, %d failed' % (total, len(bad)))
    for b in bad:
        print('   ', b)
    sys.exit(min(len(bad), 100))
