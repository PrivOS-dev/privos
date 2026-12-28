#!/usr/bin/env python3
"""Clock test: privos-clock (the root helper behind Settings > Language and time) in a VM whose hardware clock QEMU sets to a
known date. Run it on a reflink COPY of a test image:

    python3 -u -I tools/clocktest.py IMAGE OUTDIR [--ui]

Checks: status, setting the time (system clock AND hardware clock), refusals (times that make no sense, zone names that try to leave
/usr/share/zoneinfo, files that are no time zone, garbage), the time zone of the whole system, the hardware clock in local time (as
Windows keeps it) written and read back, that the clock is still right after a reboot with the hardware clock in local time (systemd
corrects it), going back to UTC, and that the Private session (user guest) cannot reach the helper. With --ui the Settings page
"Language and time" is opened in the real shell (picture, no QML errors). Exit status 1 when a check failed."""
import calendar, json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdesk import Desk, PW

IMG, OUT = sys.argv[1], sys.argv[2]
UI = '--ui' in sys.argv
os.makedirs(OUT, exist_ok=True)
START = '2030-05-17T10:00:00'
# kvmclock off: with it the guest takes the time of day from the host and never looks at the hardware clock (the test would learn nothing)
d = Desk(IMG, OUT, mem='2G', cpus=2, cpu='max,kvmclock=off', extra=['-rtc', 'base=%s,clock=vm' % START])
problems = []


def say(t=''):
    print(t, flush=True)


def check(what, ok, extra=''):
    extra = str(extra)
    if ok and (len(extra) > 70 or '\n' in extra):
        extra = ''
    say('CHECK %-88s %s %s' % (what, 'OK' if ok else 'FAILED', extra))
    if not ok:
        problems.append(what)


def root(cmd, timeout=60):
    return d.run(cmd, timeout=timeout, show=False)


def user(cmd, timeout=60):
    d.put('/tmp/w.sh', cmd + '\n', '755')
    return root("su user -c 'sh /tmp/w.sh' 2>&1", timeout=timeout)


def clock(*args):
    """privos-clock --json as the user -> the decoded answer"""
    out = user('privos-clock %s --json </dev/null' % ' '.join(args))
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return {'ok': False, 'error': 'unreadable', 'raw': out[-300:]}


def raw(text):
    """one request line straight to the socket, as the user -> the decoded answer"""
    d.put('/tmp/req.txt', text + '\n')
    out = user("python3 -I -c \"import socket; s=socket.socket(socket.AF_UNIX); s.connect('/run/privos/clock.sock'); s.sendall(open('/tmp/req.txt','rb').read()); print(s.recv(4096).decode())\"")
    for line in reversed(out.splitlines()):
        if line.strip().startswith('{'):
            try:
                return json.loads(line.strip())
            except ValueError:
                pass
    return {'ok': None, 'raw': out[-200:]}


def sysnow():
    return int(re.search(r'SYS=(\d{9,})', root('echo SYS=$(date -u +%s)')).group(1))


def rtcraw():
    """what the hardware clock holds, as the kernel reads it (a plain date and time, no zone) -> seconds as if it were UTC"""
    out = root('echo RTC=$(cat /sys/class/rtc/rtc0/date) $(cat /sys/class/rtc/rtc0/time)')
    m = re.search(r'RTC=(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d)', out)
    return calendar.timegm(tuple(int(x) for x in m.groups())) if m else None


def adjtime():
    return root('cat /etc/adjtime').split()


def zonelink():
    return re.search(r'LINK=(\S+)', root('echo LINK=$(readlink /etc/localtime)')).group(1)


def epoch(y, mo, da, h, mi):
    return calendar.timegm((y, mo, da, h, mi, 0))


def relogin():
    ok = d.vm.expect(r'privos login:', 180)
    d.vm.buf = ''
    d.vm.send('root\r')
    d.vm.expect(r'[Pp]assword:', 20)
    d.vm.buf = ''
    d.vm.send(PW + '\r')
    return ok and d.vm.expect(r'root@privos:', 40)


try:
    say('== boot (hardware clock: %s)' % START)
    check('boot and log in as root', d.boot())
    t0 = epoch(2030, 5, 17, 10, 0)
    now = sysnow()
    check('the system clock starts from the hardware clock (2030-05-17 10:00 UTC, a few minutes later)', 0 <= now - t0 < 900, now - t0)
    check('the hardware clock is there (/dev/rtc0)', 'rtc0' in root('ls /dev/rtc0 /sys/class/rtc'), root('ls /dev/rtc0 /sys/class/rtc'))
    check('the socket belongs to the group power', 'srw-rw----' in root('ls -l /run/privos/clock.sock') and 'power' in root('ls -l /run/privos/clock.sock'), root('ls -l /run/privos/clock.sock'))
    check('/usr/sbin/hwclock is there', 'hwclock' in root('ls /usr/sbin/hwclock'))

    say('== status')
    st = clock('status')
    say(str(st))
    check('status: ok, time of the system, zone UTC, hardware clock in UTC, a hardware clock is present',
          st.get('ok') and abs(st.get('time', 0) - now) < 60 and st.get('zone') == 'UTC' and st.get('rtc') == 'utc' and st.get('rtc_present') is True, st)
    out = user('privos-clock status </dev/null')
    check('the command line says it in words', 'system time zone UTC' in out and 'hardware clock in utc time' in out, out[-160:])

    say('== set the time')
    r = clock('set', '"2031-03-02 04:05"')
    check('set 2031-03-02 04:05 (read in the time zone of the shell: UTC)', r.get('ok'), r)
    now, want = sysnow(), epoch(2031, 3, 2, 4, 5)
    check('the system clock follows (within half a minute)', 0 <= now - want < 30, now - want)
    rt = rtcraw()
    check('the hardware clock follows as well, in UTC', rt is not None and abs(rt - now) < 30, None if rt is None else rt - now)
    out = user('privos-clock set "2031-03-02 04:10:30" </dev/null; date -u +%H:%M')
    check('seconds are accepted too', re.search(r'\b04:1[01]\b', out) is not None, out[-80:])
    out = user('privos-clock set "tomorrow" </dev/null; echo rc=$?')
    check('a time that is not a time is refused by the command (rc 2)', 'rc=2' in out, out[-120:])

    say('== refusals (nothing may change)')
    before = (adjtime(), zonelink(), sysnow())
    host_before = time.time()
    for what, req in (('a time before 2024', '{"op": "set", "epoch": 5}'),
                      ('a time after 2100', '{"op": "set", "epoch": 99999999999}'),
                      ('a time as text', '{"op": "set", "epoch": "1900000000"}'),
                      ('a time as true', '{"op": "set", "epoch": true}'),
                      ('a time with decimals', '{"op": "set", "epoch": 1900000000.5}'),
                      ('no time at all', '{"op": "set"}'),
                      ('a zone that climbs out of the folder', '{"op": "zone", "name": "../../etc/passwd"}'),
                      ('a zone with .. in the middle', '{"op": "zone", "name": "Europe/../../etc/passwd"}'),
                      ('an absolute path', '{"op": "zone", "name": "/etc/passwd"}'),
                      ('a file that is no time zone (the dot)', '{"op": "zone", "name": "zone1970.tab"}'),
                      ('a file that is no time zone (a text file)', '{"op": "zone", "name": "leapseconds"}'),
                      ('a folder', '{"op": "zone", "name": "Europe"}'),
                      ('an empty zone', '{"op": "zone", "name": ""}'),
                      ('a zone with a line break', '{"op": "zone", "name": "Europe/Berlin\\nx"}'),
                      ('a zone that is a number', '{"op": "zone", "name": 5}'),
                      ('a hardware clock mode that does not exist', '{"op": "rtc", "mode": "weird"}'),
                      ('an unknown operation', '{"op": "rm-rf"}'),
                      ('garbage', 'this is not json'),
                      ('a list instead of an object', '[1, 2]')):
        r = raw(req)
        check('refused: %s' % what, r.get('ok') is False, r)
    after = (adjtime(), zonelink(), sysnow())
    check('...and nothing changed: /etc/adjtime, /etc/localtime', before[:2] == after[:2], (before, after))
    check('...and the time did not jump (it went on by as many seconds as passed)', abs((after[2] - before[2]) - (time.time() - host_before)) < 30,
          (after[2] - before[2], round(time.time() - host_before)))

    say('== time zone of the whole system')
    r = clock('zone', 'Europe/Berlin')
    check('zone Europe/Berlin', r.get('ok') and r.get('zone') == 'Europe/Berlin', r)
    check('/etc/localtime points into /usr/share/zoneinfo', zonelink() == '/usr/share/zoneinfo/Europe/Berlin', zonelink())
    out = root('date -d @%d +%%Z' % epoch(2031, 3, 2, 4, 5))
    check('date knows it (CET in March, UTC+1)', re.search(r'\bCET\b', out) is not None, out)
    st = clock('status')
    check('status says Europe/Berlin', st.get('zone') == 'Europe/Berlin', st)
    before_t = sysnow()
    r = clock('set', '"2031-03-02 05:05"')
    now = sysnow()
    check('set 05:05 is read in the system time zone: 04:05 UTC', r.get('ok') and 0 <= now - epoch(2031, 3, 2, 4, 5) < 40, now - epoch(2031, 3, 2, 4, 5))
    check('a zone with a slash level more works (America/Argentina/Buenos_Aires)', clock('zone', 'America/Argentina/Buenos_Aires').get('ok'))
    check('a name with + works (Etc/GMT+1)', clock('zone', 'Etc/GMT+1').get('ok'))
    check('... and back', clock('zone', 'Europe/Berlin').get('ok') and zonelink() == '/usr/share/zoneinfo/Europe/Berlin')

    say('== hardware clock in local time (Windows)')
    r = clock('rtc', 'local')
    check('rtc local', r.get('ok') and r.get('rtc') == 'local', r)
    check('/etc/adjtime says LOCAL in its third line', adjtime()[-1:] == ['LOCAL'], adjtime())
    now, rt = sysnow(), rtcraw()
    check('the hardware clock holds local time: one hour more than UTC (CET)', rt is not None and 3500 < rt - now < 3700, None if rt is None else rt - now)
    check('status says local', clock('status').get('rtc') == 'local')
    r = clock('set', '"2031-03-02 06:00"')
    now, rt = sysnow(), rtcraw()
    check('setting the time writes local time into the hardware clock', r.get('ok') and 3500 < rt - now < 3700 and 0 <= now - epoch(2031, 3, 2, 5, 0) < 40,
          (None if rt is None else rt - now, now - epoch(2031, 3, 2, 5, 0)))

    say('== reboot with the hardware clock in local time')
    d.vm.buf = ''
    d.vm.send('reboot\r')
    check('the machine starts again and one can log in', relogin())
    now = sysnow()
    want = epoch(2031, 3, 2, 5, 0)
    say('seconds after the set time: %d' % (now - want))
    check('the system clock is right after the reboot (not one hour off: systemd corrects the local-time clock)', 0 <= now - want < 600, now - want)
    check('/etc/adjtime and the zone survived', adjtime()[-1:] == ['LOCAL'] and zonelink() == '/usr/share/zoneinfo/Europe/Berlin', (adjtime(), zonelink()))
    check('the helper answers again (socket activation)', clock('status').get('ok'))

    say('== back to UTC')
    r1 = clock('zone', 'UTC')
    r2 = clock('rtc', 'utc')
    check('zone UTC and rtc utc', r1.get('ok') and r2.get('ok') and r2.get('rtc') == 'utc', (r1, r2))
    now, rt = sysnow(), rtcraw()
    check('the hardware clock holds UTC again', rt is not None and abs(rt - now) < 30, None if rt is None else rt - now)
    check('/etc/adjtime says UTC, the zone is UTC', adjtime()[-1:] == ['UTC'] and zonelink() == '/usr/share/zoneinfo/UTC', (adjtime(), zonelink()))

    say('== access')
    out = root("su -s /bin/sh guest -c 'privos-clock status --json' 2>&1 | tail -n 2")
    check('the Private session (user guest, not in the group power) cannot reach the helper', '"ok": true' not in out, out)
    out = root('journalctl --no-pager -u "privos-clock@*" | tail -n 8 | cut -c1-200')
    say(out)

    if UI:
        say('== the page in the real shell')
        d.start_desktop(wait=14)
        d.user('privos-shell settings language', show=False)
        time.sleep(3)
        d.shot('language-page')
        errs = root("grep -c -i -E 'error|warn' /tmp/desktop.log")
        say('desktop log lines with error/warn: %s' % errs.strip().splitlines()[-1:])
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
say('clocktest: %d problem(s)' % len(problems))
for p in problems:
    say('  - ' + p)
sys.exit(1 if problems else 0)
