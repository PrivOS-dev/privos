#!/usr/bin/env python3
"""Automatic clock test (privos-timesync, the clock through Tor) in a VM, on a reflink COPY of a test image:

    python3 -u -I tools/timesyncvmtest.py IMAGE OUTDIR [--ui]

The VM has no network (QEMU restrict=on). Tor and the onion time services are stand-ins that run inside the VM (tools/timesyncfake.py): a
control port and a SOCKS port on loopback that the daemon is pointed to through /etc/privos/timesync.conf, and a fake `tor` for the
probe. What is real: the image's units, the daemon, the root helper and the command line, the clock and the hardware clock, the floor
service at boot, the clock shim with the REAL Tor binary, and the real probe code (user, environment, clean-up) against the real Tor.

Checks: files and units; the shim (real Tor logs the fake date); the real probe's failure path; the fine stage for a clock behind / ahead
(system clock and hardware clock both follow); a clock days ahead is refused (not corrected without a consensus to learn from); the probe
(fake Tor that is not ready) finds the time from a consensus; one lying pool among three; pools that disagree; SOCKS credentials
differ per request; `privos-clock auto off|on|default` (service, config, the clock is left alone while it is off); the floor file and
the clock after a reboot with an emptied hardware clock; AUTO=off at boot; the gateway mode (the service is skipped, privos-clock says why, setting by hand works); the state file is
readable in the Private session. With
--ui the card in Settings > Language and time is shown by the real shell. Exit status 1 when a check failed. --patch (development):
the daemon of the repository is copied over the one in the image first."""
import base64, calendar, hashlib, json, os, re, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vmdesk import Desk, PW

IMG, OUT = sys.argv[1], sys.argv[2]
UI = '--ui' in sys.argv
PATCH = '--patch' in sys.argv        # development only: the daemon of the repository replaces the one in the image (no rebuild per fix)
os.makedirs(OUT, exist_ok=True)
FAKE = '/usr/local/lib/tsfake'          # not in /tmp: the service has a private /tmp of its own
START = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.time() - 600))      # the hardware clock is ten minutes behind
# kvmclock off: the guest reads the hardware clock at boot (with it the guest takes the time of day from the host)
d = Desk(IMG, OUT, mem='2G', cpus=2, cpu='max,kvmclock=off', extra=['-rtc', 'base=%s,clock=vm' % START])
problems = []


def say(t=''):
    print(t, flush=True)


def check(what, ok, extra=''):
    extra = str(extra)
    if ok and (len(extra) > 70 or '\n' in extra):
        extra = ''
    say('CHECK %-92s %s %s' % (what, 'OK' if ok else 'FAILED', extra))
    if not ok:
        problems.append(what)


def root(cmd, timeout=60):
    return d.run(cmd, timeout=timeout, show=False)


def user(cmd, timeout=60):
    d.put('/tmp/w.sh', cmd + '\n', '755')
    return root("su user -c 'sh /tmp/w.sh' 2>&1", timeout=timeout)


def onion(n):
    """a valid v3 onion address (checksum right) for a made-up key"""
    pub = hashlib.sha256(b'timesyncvmtest-%d' % n).digest()
    chk = hashlib.sha3_256(b'.onion checksum' + pub + b'\x03').digest()[:2]
    return base64.b32encode(pub + chk + b'\x03').decode().lower() + '.onion'


HOSTS = {pool: [onion(pool * 10 + i) for i in (1, 2, 3)] for pool in (1, 2, 3)}
SOURCES = '# the test sources: three pools of three organisations\n' + ''.join(
    '%d org%d%d http://%s/\n' % (pool, pool, i + 1, h) for pool, hs in HOSTS.items() for i, h in enumerate(hs))
BASE = dict(TOR_CONTROL='127.0.0.1:19051', TOR_SOCKS='127.0.0.1:19050', PROBE='off', HEARTBEAT=5, FIRST_FINE=3, FINE_MIN=60, FINE_MAX=90,
            RETRY_MIN=20, T_STUCK=10, PROBE_SETTLE=3, PROBE_TIMEOUT=60)
WORLD = {}


def state():
    out = root('cat /run/privos/timesync/state.json 2>/dev/null; echo')      # (the file has no line break at its end)
    for line in reversed(out.splitlines()):
        if line.strip().startswith('{'):
            try:
                return json.loads(line.strip())
            except ValueError:
                pass
    return None


def wait_state(pred, timeout=120, step=3):
    end = time.time() + timeout
    st = None
    while time.time() < end:
        st = state()
        if st and pred(st):
            return st
        time.sleep(step)
    return st


def gerr():
    """the guest's clock minus the host's, in seconds (the serial console adds up to a second of delay)"""
    out = root('echo GT=$(date -u +%s.%N)')
    t = time.time()
    return float(re.search(r'GT=(\d+\.\d+)', out).group(1)) - t


def rtcraw():
    out = root('echo RTC=$(cat /sys/class/rtc/rtc0/date) $(cat /sys/class/rtc/rtc0/time)')
    m = re.search(r'RTC=(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)', out)
    return calendar.timegm(tuple(int(x) for x in m.groups())) if m else None


def sysnow():
    return int(re.search(r'SYS=(\d{9,})', root('echo SYS=$(date -u +%s)')).group(1))


def set_clock(delta):
    """set the guest's clock to the true time plus delta seconds (what the host says is true)"""
    root('date -u -s @%d >/dev/null' % int(time.time() + delta + 0.5))


def put_world(**kw):
    WORLD.update(kw)
    d.put('/run/tsfake/w.tmp', json.dumps(WORLD))
    root('mv /run/tsfake/w.tmp /run/tsfake/world.json')


def start_world(**kw):
    root('mkdir -p /run/tsfake; chmod 1777 /run/tsfake; rm -f /run/tsfake/requests.log')
    root('(setsid python3 -I %s/fake.py world </dev/null >/run/tsfake/fake.log 2>&1 &)' % FAKE)
    time.sleep(2)
    out = root('python3 -I -c \'import time; print("MONO=%.3f" % time.monotonic())\'')
    t = time.time()
    WORLD.clear()
    WORLD.update(dict(true_at=t, mono_at=float(re.search(r'MONO=(\d+\.\d+)', out).group(1)), ready=True, consensus=True, age=0, skew={}, mode={},
                      default_skew=0, probe_consensus=True, probe_age=0))
    put_world(**kw)


def conf(auto='auto', **kw):
    values = dict(BASE, **kw)
    d.put('/etc/privos/timesync.conf', 'AUTO=%s\n' % auto + ''.join('%s=%s\n' % (k, v) for k, v in values.items() if v is not None))


def restart():
    root('systemctl restart privos-timesync; sleep 2; systemctl is-active privos-timesync')


def sync():
    """privos-clock sync --wait as the user -> (text, exit status)"""
    out = user('privos-clock sync --wait </dev/null; echo rc=$?', timeout=360)
    m = re.search(r'rc=(\d+)', out)
    return out, int(m.group(1)) if m else None


def service(unit='privos-timesync'):
    """what `systemctl is-active` says: active | inactive | failed | activating ... (compare the whole word: "inactive" ends with "active")"""
    out = root('systemctl is-active %s' % unit).split()
    return out[-1] if out else ''


def steps():
    """every step of the clock the daemon logged so far (all boots of this run): [(kind, seconds)]"""
    out = root('journalctl --no-pager -o cat -u privos-timesync | grep " step: "')
    return [(m.group(1), float(m.group(2))) for m in re.finditer(r'(\w+) step: ([+-]\d+\.\d)', out)]


def settle(tries=3):
    """sync --wait until the clock is right. The daemon sees a jump of the clock by itself within seconds and may have looked first, and
    a big step of a clock it still trusts needs two looks: so the first answer can be "seen once" or "already right".
    -> (text of the last answer, its exit status, how many runs)"""
    out, rc, n = '', None, 0
    for n in range(1, tries + 1):
        out, rc = sync()
        if abs(gerr()) < 8:
            break
    return out, rc, n


def relogin():
    ok = d.vm.expect(r'privos login:', 180)
    d.vm.buf = ''
    d.vm.send('root\r')
    d.vm.expect(r'[Pp]assword:', 20)
    d.vm.buf = ''
    d.vm.send(PW + '\r')
    return ok and d.vm.expect(r'root@privos:', 40)


try:
    say('== boot (hardware clock ten minutes behind)')
    check('boot and log in as root', d.boot())
    mode = root('cat /run/privos/mode').strip().splitlines()[-1:]
    check('the machine runs in standalone mode (Tor on this computer)', mode == ['standalone'], mode)

    say('== installed files and units')
    for f in ('/usr/lib/privos/timesync', '/usr/lib/privos/timeshift.so', '/usr/share/privos/build-epoch', '/usr/share/privos/timesync-sources.conf',
              '/etc/privos/timesync.conf', '/etc/systemd/system/privos-timesync.service', '/etc/systemd/system/privos-timesync-floor.service'):
        check('%s is there' % f, root('test -e %s && echo yes' % f).strip().endswith('yes'))
    be = int(re.search(r'EPOCH=(\d+)', root('echo EPOCH=$(cat /usr/share/privos/build-epoch)')).group(1))
    check('the build date is plausible (after 2024, not in the future)', 1704067200 < be < time.time() + 86400, be)
    out = root('systemctl is-enabled privos-timesync privos-timesync-floor | tr "\\n" " "')
    check('both units are enabled', out.split().count('enabled') == 2, out)
    out = root('systemctl show -p Result -p ExecMainStatus privos-timesync-floor | tr "\\n" " "')
    check('the floor service ran at boot and succeeded', 'Result=success' in out and 'ExecMainStatus=0' in out, out)
    out = root('/usr/lib/privos/timesync policy; echo rc=$?')
    check('the policy says: on (standalone mode)', 'rc=0' in out, out)
    out = root('python3 -I -c "import ast; ast.parse(open(\'/usr/lib/privos/timesync\').read()); print(\'PARSED\')"')
    check('the daemon parses with the image\'s Python', 'PARSED' in out, out)
    if PATCH:
        d.put('/usr/lib/privos/timesync', open(os.path.join(HERE, '..', 'branding', 'clock', 'timesync.py'), encoding='utf-8').read(), '755')
        root('systemctl restart privos-timesync')
        say('NOTE: --patch: the daemon of the image was replaced by the one of the repository')
    st = wait_state(lambda s: True, timeout=60)
    check('the daemon is running and has written its state (world-readable, version 1)', st is not None and st.get('v') == 1 and st.get('enabled') is True, st)
    out = root("su -s /bin/sh guest -c 'cat /run/privos/timesync/state.json' 2>&1")
    check('the Private session (user guest) can read the state', '"v": 1' in out, out[-120:])
    out = root('ls -l /run/privos/timesync/ctl.sock')
    check('the control socket is root only (mode 600)', 'srw-------' in out and ' root ' in out, out)
    out = root("su -s /bin/sh guest -c 'privos-clock auto off </dev/null' 2>&1; echo rc=$?")
    check('the Private session cannot switch it (no access to the helper)', 'rc=0' not in out, out[-120:])
    out = user('privos-clock status </dev/null')
    check('the command line status has the "automatic sync" line', 'automatic sync:' in out, out[-300:])

    say('== the clock shim with the real Tor binary')
    d.put('/tmp/shim.sh', 'mkdir -p /tmp/shimtor\ncd /tmp/shimtor\n'
          'LD_PRELOAD=/usr/lib/privos/timeshift.so PRIVOS_FAKE_TIME=1700000000 timeout 6 /usr/bin/tor --DataDirectory /tmp/shimtor/d --SocksPort 0 '
          '--ClientOnly 1 --Log "notice stdout" 2>&1 | head -n 5\n', '755')
    out = root("su -s /bin/sh tor -c 'sh /tmp/shim.sh'", timeout=60)
    check('real Tor with the shim logs the fake date (Nov 14 22:13, 2023)', 'Nov 14 22:13' in out, out[:200])
    d.put('/tmp/plain.sh', 'mkdir -p /tmp/plaintor\ncd /tmp/plaintor\n'
          'timeout 6 /usr/bin/tor --DataDirectory /tmp/plaintor/d --SocksPort 0 --ClientOnly 1 --Log "notice stdout" 2>&1 | head -n 3\n', '755')
    out = root("su -s /bin/sh tor -c 'sh /tmp/plain.sh'", timeout=60)
    today = time.strftime('%b %d', time.gmtime())
    check('...and without the shim Tor logs the real date (today)', today in out and 'Nov 14 22:13' not in out, out[:200])

    say('== the real probe (real Tor binary, nothing to reach): failure path and clean-up')
    d.put('/tmp/probe1.py', "import importlib.util, sys\nfrom importlib.machinery import SourceFileLoader\n"
          "l = SourceFileLoader('ts', '/usr/lib/privos/timesync')\nts = importlib.util.module_from_spec(importlib.util.spec_from_loader('ts', l))\nl.exec_module(ts)\n"
          "open('/tmp/p.conf', 'w').write('RUN_DIR=/run/tsprobe\\nPROBE_TIMEOUT=25\\nPROBE_SETTLE=3\\n')\n"
          "env = ts.RealEnv('/tmp/p.conf')\n"
          "try:\n    env.probe(1700000000)\n    print('PROBE-RESULT ok')\nexcept ts.ProbeError as e:\n    print('PROBE-RESULT', e.code, '|', e.detail)\n")
    out = root('python3 -I /tmp/probe1.py', timeout=120)
    say(out.strip()[-300:])
    check('the probe starts the real Tor as user tor and gives up cleanly: probe-failed', 'PROBE-RESULT probe-failed' in out, out[-200:])
    check('...the Tor it started saw the fake clock (a log line of 14 Nov 2023)', 'Nov 14 22:' in out, out[-300:])
    out = root('pgrep -u tor -f tsprobe | wc -l; ls -A /run/tsprobe 2>/dev/null | wc -l')
    check('...and nothing is left behind (no process, no directory)', out.split() == ['0', '0'], out)

    say('== the daemon against the stand-in Tor and onion services')
    root('mkdir -p -m 755 %s' % FAKE)        # (root's shell has umask 077: the user tor has to get in, the probe starts the fake Tor as tor)
    d.put(FAKE + '/fake.py', open(os.path.join(HERE, 'timesyncfake.py')).read(), '755')
    d.put(FAKE + '/faketor', '#!/bin/sh\nexec python3 -I %s/fake.py tor "$@"\n' % FAKE, '755')
    d.put('/etc/privos/timesync-sources.conf', SOURCES)
    start_world()
    conf()
    restart()
    st = wait_state(lambda s: s.get('last') and s['last'].get('kind') == 'fine', timeout=90)
    say(json.dumps(st))
    check('Tor counts as ready and the first fine sync ran', st is not None and st.get('tor') == 'ready' and st.get('last', {}).get('kind') == 'fine', st)
    check('the ten minutes the hardware clock was behind were corrected (ok-set, about +600 s)',
          st is not None and st['last'].get('outcome') == 'ok-set' and 500 < st['last'].get('offset', 0) < 700, st and st.get('last'))
    check('...three pools agreed', st is not None and st['last'].get('n') == 3, st and st.get('last'))
    check('the clock is right now (within 8 s of the host)', abs(gerr()) < 8, gerr())
    check('the hardware clock follows the system clock', abs(rtcraw() - sysnow()) < 8, rtcraw())
    check('verified', st is not None and st.get('verified') is True, st and st.get('verified'))
    out = user('privos-clock status </dev/null')
    say(out.strip())
    check('status says: on, Tor connected, verified, last: the clock was corrected', 'automatic sync: on, Tor connected, verified' in out and 'corrected' in out, out[-300:])

    say('== clock 3 hours ahead')
    n0 = len(steps())
    set_clock(10800)
    out, rc, runs = settle()
    say('%d run(s): %s' % (runs, out.strip()[-200:]))
    new = steps()[n0:]
    check('sync --wait brings the clock back, exit status 0', rc == 0 and abs(gerr()) < 8, (rc, runs, gerr()))
    check('...with ONE step of about -3 hours (not applied on a first look at a clock it trusted, never twice)',
          len(new) == 1 and new[0][0] == 'fine' and abs(new[0][1] + 10800) < 60, new)
    check('...and the hardware clock was written too', abs(rtcraw() - sysnow()) < 8, rtcraw() - sysnow())

    if UI:
        say('== the card in the real shell')
        d.start_desktop(wait=14)
        d.user('privos-shell settings language', show=False)
        time.sleep(4)
        d.shot('language-card')
        out = root("grep -i 'ClockSync' /tmp/desktop.log | head -n 5")
        check('the shell logs no error about the card (ClockSync.qml)', 'ClockSync' not in out.replace("grep -i 'ClockSync'", ''), out[-200:])

    say('== clock 5 minutes behind (not further: the floor, taken from the consensus, is about this close behind the real time)')
    set_clock(-300)
    out, rc, runs = settle()
    check('sync --wait: the clock is right again, exit status 0', rc == 0 and abs(gerr()) < 8, (rc, runs, gerr()))

    say('== a clock days ahead is not touched without a consensus to learn from (no probe here)')
    set_clock(3 * 86400)
    out, rc = sync()
    st = state()
    say(out.strip()[-200:])
    check('sync --wait: refused (step-too-large), exit status 1', rc == 1 and st['last'].get('outcome') == 'step-too-large', (rc, st and st.get('last')))
    check('...and the clock is still three days ahead', 3 * 86400 - 60 < gerr() < 3 * 86400 + 60, gerr())

    say('== the probe: Tor does not get ready, the fake probe Tor sees the consensus')
    put_world(ready=False)
    conf(PROBE=None, TOR_BIN=FAKE + '/faketor', SHIM='/usr/lib/privos/timeshift.so')
    restart()
    st = wait_state(lambda s: s.get('last') and s['last'].get('kind') == 'rough', timeout=150)
    say(json.dumps(st))
    check('after ten seconds stuck, the probe ran and set the clock from the consensus (rough-set)',
          st is not None and st['last'].get('kind') == 'rough' and st['last'].get('outcome') == 'rough-set', st and st.get('last'))
    check('...to within 45 minutes of the real time (the consensus says it to within an hour)', abs(gerr()) < 2700, gerr())
    out = root('cat /run/tsfake/probe-env.txt')
    tor_uid = re.search(r'TUID=(\d+)', root('echo TUID=$(id -u tor)')).group(1)
    check('the probe Tor ran as user tor with the clock shim in its environment',
          'uid=%s ' % tor_uid in out and 'preload=/usr/lib/privos/timeshift.so' in out and re.search(r'fake=\d{10}', out) is not None, out)
    m = re.search(r'fake=(\d+)', out)
    check('...and a start time that is not in the future and not before the build date', m is not None and be - 10 <= int(m.group(1)) <= time.time(), out)
    out = root('pgrep -f "fake.py tor" | wc -l; ls /run/privos/timesync/ | tr "\\n" " "')
    check('the probe left nothing behind (no process, no probe directory)', out.strip().startswith('0') and 'probe' not in out, out)
    put_world(ready=True)
    out, rc = sync()
    check('with Tor ready the fine sync follows: the clock is right to the second (exit status 0)', rc == 0 and abs(gerr()) < 8, (rc, gerr()))
    conf()
    restart()
    wait_state(lambda s: s.get('tor') == 'ready', timeout=60)

    say('== one lying pool among three')
    put_world(skew={h: 86400 for h in HOSTS[1]})
    n0 = len(steps())
    set_clock(1800)
    out, rc, runs = settle()
    st = state()
    check('the two honest pools win: the clock is right, two answers used', rc == 0 and abs(gerr()) < 8 and st['last'].get('n') == 2, (rc, runs, gerr(), st and st.get('last')))
    new = steps()[n0:]
    check('...one step of about -30 minutes (the liar did not move it a day)', len(new) == 1 and abs(new[0][1] + 1800) < 60, new)

    say('== three pools that disagree')
    put_world(skew={HOSTS[1][0]: 3600, HOSTS[1][1]: 3600, HOSTS[1][2]: 3600, HOSTS[2][0]: -3600, HOSTS[2][1]: -3600, HOSTS[2][2]: -3600,
                    HOSTS[3][0]: 18000, HOSTS[3][1]: 18000, HOSTS[3][2]: 18000})
    set_clock(1800)
    out, rc = sync()
    st = state()
    check('refused: disagree, exit status 1', rc == 1 and st['last'].get('outcome') in ('disagree', 'too-few'), (rc, st and st.get('last')))
    check('...and the clock was not moved (still half an hour ahead)', 1700 < gerr() < 1900, gerr())
    put_world(skew={})

    say('== every request has its own SOCKS credentials')
    out = root('cat /run/tsfake/requests.log')
    rows = []
    for line in out.splitlines():
        if line.strip().startswith('{'):
            try:
                rows.append(json.loads(line.strip()))
            except ValueError:
                pass
    pairs = {(r['user'], r['pw']) for r in rows}
    check('requests were made (%d) and none shares its user name and password with another' % len(rows), len(rows) >= 10 and len(pairs) == len(rows), (len(rows), len(pairs)))
    all_hosts = {h for hs in HOSTS.values() for h in hs}
    check('...only onion names from the list were asked, in at least two pools', {r['host'] for r in rows} <= all_hosts and
          len({p for p, hs in HOSTS.items() if {r['host'] for r in rows} & set(hs)}) >= 2, sorted({r['host'][:8] for r in rows}))

    say('== privos-clock auto off | on | default')
    out = user('privos-clock auto off </dev/null; echo rc=$?')
    check('auto off: exit status 0', 'rc=0' in out, out[-150:])
    time.sleep(3)
    check('...the service is stopped', service() == 'inactive', service())
    out = root('cat /etc/privos/timesync.conf')
    check('...AUTO=off is written and the other settings stayed', 'AUTO=off' in out and 'TOR_CONTROL=127.0.0.1:19051' in out, out)
    out = user('privos-clock auto status </dev/null')
    check('...status says off', 'off' in out.lower(), out[-200:])
    set_clock(1200)
    time.sleep(75)
    check('...nothing corrects the clock while it is off (still 20 minutes ahead after 75 s)', 1100 < gerr() < 1400, gerr())
    out = user('privos-clock auto on </dev/null; echo rc=$?')
    time.sleep(3)
    check('auto on: the service runs again', 'rc=0' in out and service() == 'active', (out[-150:], service()))
    out, rc = sync()
    check('...and corrects the clock (sync --wait)', rc == 0 and abs(gerr()) < 8, (rc, gerr()))
    out = user('privos-clock auto default </dev/null; echo rc=$?')
    conf_text = root('cat /etc/privos/timesync.conf')
    check('auto default: AUTO=auto, the service runs', 'rc=0' in out and re.search(r'^AUTO=auto$', conf_text, re.M) is not None and
          service() == 'active', (out[-100:], conf_text[:60], service()))

    say('== the floor: saved while running, applied at boot before anything else')
    st = wait_state(lambda s: s.get('floor', 0) > 0, timeout=30)
    time.sleep(8)
    fl = root('cat /var/lib/privos/timesync/floor 2>&1').strip().splitlines()[-1]
    check('a floor file was written (a number)', fl.isdigit(), fl)
    floor = int(fl) if fl.isdigit() else 0
    check('...it is a plausible time: between the build date and now', be <= floor <= time.time(), (be, floor))
    check('...and it is close to the real time (the stand-in consensus is at most an hour old)', time.time() - floor < 4200, time.time() - floor)
    root('hwclock --set --date="1970-01-01 00:00:00" --utc')
    d.vm.buf = ''
    d.vm.send('reboot\r')
    check('the machine starts again and one can log in', relogin())
    now = sysnow()
    check('the clock was set forward to the floor at boot, long before any network (not 1970, not later than the real time)',
          floor - 5 <= now <= time.time() + 5, (now - floor, now - time.time()))
    check('...and it is close to the floor, not to the real time (nothing else corrected it yet)', now - floor < 900, now - floor)
    out = root('journalctl -b --no-pager -u privos-timesync-floor | tail -n 5 | cut -c1-200')
    check('the floor service says what it did', 'forward' in out or 'floor' in out.lower(), out[-300:])
    check('the hardware clock was left alone by the floor service (it was reset to 1970, not written)', (rtcraw() or 0) < 100000000 or abs(rtcraw() - now) < 1200, rtcraw())

    say('== AUTO=off at boot: nothing touches the clock')
    out = user('privos-clock auto off </dev/null; echo rc=$?')
    root('hwclock --set --date="1970-01-01 00:00:00" --utc')
    d.vm.buf = ''
    d.vm.send('reboot\r')
    check('the machine starts again (AUTO=off)', relogin())
    now = sysnow()
    # (systemd itself lifts a clock that is before its own epoch, so "1970" is not what one sees: the build date of systemd)
    check('the floor service did nothing at boot: the clock is far before the floor (not stepped to it)', now < floor - 600, (floor - now))
    check('...and the sync service does not run', service() == 'inactive', service())
    out = user('privos-clock set "%s" </dev/null; echo rc=$?' % time.strftime('%Y-%m-%d %H:%M', time.gmtime()))
    check('privos-clock set still works by hand', 'rc=0' in out and abs(gerr()) < 120, (out[-100:], gerr()))
    out = user('privos-clock auto default </dev/null; echo rc=$?')
    time.sleep(3)
    check('auto default brings it back', 'rc=0' in out and service() == 'active', (out[-100:], service()))

    say('== behind the Tor gateway the gateway has the clock (the mode file says gateway)')
    root('echo gateway > /run/privos/mode; systemctl restart privos-timesync; sleep 2')
    out = root('/usr/lib/privos/timesync policy; echo rc=$?')
    check('the policy says: off in gateway mode', 'rc=1' in out, out[-100:])
    st_, failed = service(), root('systemctl is-failed privos-timesync').split()[-1:]
    check('...the service is not running, and not "failed" either (its condition skips it)', st_ == 'inactive' and failed == ['inactive'], (st_, failed))
    out = user('privos-clock sync </dev/null; echo rc=$?')
    check('privos-clock sync: an error, the Tor gateway has the clock', 'gateway' in out.lower() and 'rc=0' not in out, out[-200:])
    out = user('privos-clock auto on </dev/null; echo rc=$?')
    check('privos-clock auto on is refused (Tor does not run on this computer)', 'rc=0' not in out and 'gateway' in out.lower(), out[-200:])
    out = user('privos-clock status </dev/null')
    check('status: not used here, the gateway has the clock', 'not used here' in out, out[-300:])
    out = user('privos-clock set "%s" </dev/null; echo rc=$?' % time.strftime('%Y-%m-%d %H:%M', time.gmtime()))
    check('setting the clock by hand still works', 'rc=0' in out, out[-120:])
    root('echo standalone > /run/privos/mode; systemctl restart privos-timesync; sleep 2')
    check('back in standalone mode the service runs again', service() == 'active', service())

    say('== what the daemon logged')
    out = root('journalctl --no-pager -u privos-timesync | tail -n 25 | cut -c1-200')
    say(out)
    root('poweroff')
    for _ in range(30):
        if d.vm.p.poll() is not None:
            break
        time.sleep(1)
finally:
    try:
        d.close()
    except Exception:
        pass

say()
if PATCH:
    say('NOTE: this run used --patch: the daemon that is installed in the image was NOT what was tested')
say('timesyncvmtest: %d problem(s)' % len(problems))
for p in problems:
    say('  - ' + p)
sys.exit(1 if problems else 0)
