#!/usr/bin/env python3
"""Several monitors: does PrivOS find them, also when they come and go while it runs, and does the lock screen cover every one of them?

    python3 -u -I tools/screenstest.py IMAGE OUTDIR [--steps LIST]

The monitors are real ones for everything above the kernel: a test module (screensmod.py) gives the machine a graphics card with the
connectors DP-1, HDMI-A-1, DP-2 and HDMI-A-2, each with its own monitor description, which can be plugged in and pulled out. What this
cannot show is whether the driver of a real graphics card (i915, amdgpu, nouveau) finds the monitors of a real computer.

  --steps LIST  comma separated:
    start     three monitors of different sizes at the login: name, mode, place, bar and wallpaper of each
    plug      a fourth one is plugged in while the desktop runs
    places    a monitor sleeps and wakes up again: everybody keeps its place, and the pointer reaches every monitor all the time
    windows   a monitor with a window on it goes and comes back
    none      all monitors go (every one switched off) and come back
    lock      the same while the screen is locked: a monitor that is plugged in then must never show the desktop
    settings  the page "Displays": a higher refresh rate, and it is still there when the monitor was off; the arrangement that is saved with it when a
              monitor in the middle is gone
    other     (after settings) another monitor is plugged in where one with saved settings was: it must get a resolution that it has, also at the login
    log       the desktop's log (it lies in memory) must not grow with every movement of the mouse
    last      the only monitor that is left was switched off in Settings: it comes on, also at the login after a restart; and so does another monitor
              that is plugged in there
    second    a second machine with TWO graphics cards: the picture that really arrives at the second one
Runs on a disposable copy only (cp --reflink=always); the machine cannot reach the network. The exit code is 1 when a check failed."""
import io
import json
import os
import re
import sys
import tarfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PIL import Image  # noqa: E402
import screensmod  # noqa: E402
from vmdesk import Desk, PW  # noqa: E402

args = sys.argv[1:]
if len(args) < 2:
    sys.exit(__doc__)
IMG, OUT = args[0], os.path.abspath(args[1])
steps = (args[args.index('--steps') + 1] if '--steps' in args else 'start,plug,places,windows,none,lock,settings,other,log,last,second').split(',')
os.makedirs(OUT, exist_ok=True)
NAMES = [s[0] for s in screensmod.SCREENS]
MODES = {s[0]: s[4][0][:3] for s in screensmod.SCREENS}                 # the mode each monitor prefers: (width, height, refresh)
MODEL = {s[0]: s[1] for s in screensmod.SCREENS}
problems = []


def say(text=''):
    print(text, flush=True)


def check(what, ok, extra=''):
    say('CHECK %-76s %s %s' % (what, 'OK' if ok else 'FAILED', str(extra)[:600]))
    if not ok:
        problems.append(what)


TAR = screensmod.build(os.path.join(OUT, 'module'))
if not TAR:
    say('SKIPPED: this test needs the kernel tree the image was built from (rootfs/sources/linux-VERSION, built)')
    sys.exit(0)


class Machine:
    """a desktop on the card with the four connectors. have: the numbers of the monitors that are there from the start; second: QEMU's own card is used too"""

    def __init__(self, have, second=False):
        self.xfer = os.path.join(OUT, 'pictures.img')
        with open(self.xfer, 'wb') as f:
            f.truncate(128 << 20)
        self.d = Desk(IMG, OUT, extra=['-drive', 'file=%s,format=raw,if=virtio,readonly=on' % TAR,
                                       '-drive', 'file=%s,format=raw,if=virtio,cache=writethrough' % self.xfer], cpus=3)
        self.d.log, self.second, self.others = False, second, 0
        if not self.d.boot():
            sys.exit('the machine does not come to the login')
        self.d.run('rm -rf /home/user/.config/privos')                    # the machine before this one may have left its settings on the disk
        self.desktop(have)

    def desktop(self, have):
        out = self.d.run('mkdir -p /run/screens && tar -xf /dev/vdb -C /run/screens && OTHER=%d sh /run/screens/setup.sh %s' % (self.others, ' '.join(map(str, have))))
        card = re.findall(r'^card\d+$', out, re.M)
        if not card:
            sys.exit('the test card is not there: %s' % out)
        cards = '/dev/dri/' + card[-1]
        if not self.second:                                               # QEMU's own card is not used here: nothing is plugged in there
            self.d.run('for c in /sys/class/drm/card*-Virtual-1; do echo off > $c/status; done')
        if self.second:
            cards += ':' + ':'.join('/dev/dri/' + c for c in ('card0', 'card1') if c != card[-1])
        self.d.start_desktop(env='AQ_DRM_DEVICES=' + cards)

    def restart(self, have):
        """the computer is started again, with these monitors"""
        self.d.vm.buf = ''
        self.d.vm.send('sync; systemctl reboot\r')
        if not self.d.vm.expect(r'privos login:', 180) or not self.d.vm.login_root(PW):
            sys.exit('the machine does not come back from the restart')
        self.desktop(have)

    def u(self, script, timeout=60):
        return self.d.user(script, show=False, timeout=timeout)

    def plug(self, *numbers, there=True):
        self.d.run('for i in %s; do echo %d > /sys/kernel/config/vkms/test/connectors/n$i/status; done' % (' '.join(map(str, numbers)), 1 if there else 2))

    def pull(self, *numbers):
        self.plug(*numbers, there=False)

    def exchange(self, number, other=True):
        """another monitor is plugged in there (the next one of the list), or the first one again"""
        name = NAMES[number]
        self.pull(number)
        self.wait(lambda: name not in self.monitors())
        self.others = self.others | 1 << number if other else self.others & ~(1 << number)
        self.d.run('echo %d > /sys/module/vkms/parameters/test_other' % self.others)
        self.plug(number)

    def mode(self, name):
        got = self.monitors().get(name, {})
        return got.get('w'), got.get('h'), round(got.get('hz', 0))

    def json(self, command, expression):
        out = self.u("%s | python3 -c \"import json,sys; j=json.load(sys.stdin); print(json.dumps(%s))\"" % (command, expression))
        for line in reversed(out.splitlines()):
            if line.strip()[:1] in ('[', '{'):
                try:
                    return json.loads(line)
                except ValueError:
                    pass
        return None

    def monitors(self):
        """{name: {...}} of the monitors that are in use"""
        ms = self.json('hyprctl monitors -j', "[{'name': m['name'], 'x': m['x'], 'y': m['y'], 'w': m['width'], 'h': m['height'], 'hz': m['refreshRate'], "
                       "'what': m['description'], 'id': m['id'], 'focused': m['focused']} for m in j]") or []
        return {m['name']: m for m in ms}

    def where(self):
        return {n: (m['x'], m['y']) for n, m in self.monitors().items()}

    def main(self):
        """the monitors that show the desktop's cards (one: the main one)"""
        return [n for n, l in self.layers().items() if 'privos-desktop' in l]

    def walk(self, a, b):
        """the pointer goes straight to the right from monitor a, in small steps: does it get to monitor b?"""
        ms = self.monitors()
        if a not in ms or b not in ms:
            return 'a monitor is missing'
        self.u("hyprctl dispatch 'hl.dsp.cursor.move({ x = %d, y = %d })'" % (ms[a]['x'] + 50, ms[a]['y'] + 400))
        steps = (ms[b]['x'] - ms[a]['x']) // 40 + 5
        for _ in range(max(0, steps)):
            self.d.vm.monitor('mouse_move 40 0', 0.02)
        x = (self.cursor() or (0, 0))[0]
        return True if x >= ms[b]['x'] else 'it stops at %d' % x

    def layers(self):
        return self.json('hyprctl layers -j', "{k: sorted(set(l['namespace'] for lv in v['levels'].values() for l in lv)) for k, v in j.items()}") or {}

    def windows(self):
        """{title: name of the monitor}"""
        ids = {m['id']: n for n, m in self.monitors().items()}
        ws = self.json('hyprctl clients -j', "[[c['title'], c['monitor']] for c in j]") or []
        return {t: ids.get(m, m) for t, m in ws}

    def wait(self, condition, seconds=20):
        """-> how long it took until condition() was true, or None"""
        t0 = time.time()
        while time.time() - t0 < seconds:
            if condition():
                return round(time.time() - t0, 1)
            time.sleep(0.5)
        return None

    def complete(self, names):
        """exactly these monitors, each with its bar and its wallpaper"""
        return lambda: set(self.monitors()) == set(names) and all({'privos-bar', 'wallpaper'} <= set(self.layers().get(n, [])) for n in names)

    def pictures(self, name, monitors, scale=1.0):
        """what the monitors show -> {name: picture}; the files come over a disk (the serial line is slow)"""
        self.u('rm -f /tmp/P-*.png; ' + '; '.join('timeout 20 grim -s %s -o %s /tmp/P-%s.png' % (scale, m, m) for m in monitors), timeout=90)
        return {k: v for k, v in ((n[2:-4], im) for n, im in self.fetch('P-*.png')) if v.save(os.path.join(OUT, '%s-%s.png' % (name, k))) is None}

    def fetch(self, pattern):
        self.d.run('cd /tmp && tar -cf /dev/vdc %s && sync; cd' % pattern, timeout=90)
        out = []
        with tarfile.open(self.xfer) as t:
            for m in t:
                out.append((m.name, Image.open(io.BytesIO(t.extractfile(m).read())).convert('RGB')))
        return sorted(out, key=lambda e: e[0])

    def green_windows(self, names):
        """a bright green window on every one of these monitors: easy to find in a picture"""
        self.d.put('/tmp/green', "#!/bin/sh\nwhile :; do printf '\\033[48;2;0;255;0m\\033[2J\\033[?25l'; sleep 1; done\n")
        for n in names:
            self.u("hyprctl dispatch 'hl.dsp.focus({ monitor = \"%s\" })'; sleep 0.5; hyprctl dispatch 'hl.dsp.exec_cmd(\"foot -T green-%s sh /tmp/green\")'" % (n, n))
            self.wait(lambda: 'green-' + n in self.windows(), 15)
        time.sleep(3)

    def pids(self):
        return self.u('pgrep -u user -x Hyprland; pgrep -u user -x quickshell').split()

    def cursor(self):
        m = re.search(r'^\s*(-?\d+),\s*(-?\d+)\s*$', self.u('hyprctl cursorpos'), re.M)
        return (int(m.group(1)), int(m.group(2))) if m else None

    def click(self, x, y):
        return self.d.vm.click_at(x, y, self.cursor)

    def log_lines(self):
        m = re.search(r'^\d+$', self.u('cat $XDG_RUNTIME_DIR/hypr/*/hyprland.log | wc -l'), re.M)
        return int(m.group(0)) if m else -1


# photographs a monitor again and again until there are 15 pictures: the first one as soon as the monitor is there
SERIES = '''touch /tmp/L-ready
n=100
end=$(($(date +%s) + 40))
while [ $n -lt 115 ] && [ $(date +%s) -lt $end ]; do
  if timeout 5 grim -s 0.1 -o "$1" /tmp/L-$n.png 2>/dev/null; then
    [ -e /tmp/L-first ] || date +%s%3N > /tmp/L-first
    n=$((n + 1))
  else
    rm -f /tmp/L-$n.png
  fi
  sleep 0.03
done
touch /tmp/L-end
'''


def green(im):
    b = im.tobytes()
    return sum(1 for i in range(0, len(b), 3) if b[i + 1] > 150 and b[i] < 90 and b[i + 2] < 90) * 100 // max(1, im.width * im.height)      # in percent


def bar(im):
    """how many light pixels there are in the bar at the top left (letters and numbers)"""
    return sum(v > 40 for v in im.crop((0, 0, min(800, im.width), 22)).convert('L').tobytes())


def grey_values(im):
    return len(set(im.convert('L').tobytes()))


def one_card():
    m = Machine([0, 1, 2])
    try:
        three, four = NAMES[:3], NAMES
        say('== three monitors at the login')
        check('all three are there, each with a bar and a wallpaper', m.wait(m.complete(three)) is not None, {**m.monitors(), **m.layers()})
        ms = m.monitors()
        if 'start' in steps:
            for n in three:
                got = ms.get(n, {})
                check('%s: the mode the monitor prefers' % n, (got.get('w'), got.get('h')) == MODES[n][:2] and abs(got.get('hz', 0) - MODES[n][2]) < 0.5, got)
                check('%s: its name (%s)' % (n, MODEL[n]), MODEL[n] in got.get('what', ''), got.get('what'))
            row = sorted(ms.values(), key=lambda v: v['x'])
            check('they stand side by side, without a gap and without overlapping', all(a['x'] + a['w'] == b['x'] for a, b in zip(row, row[1:])),
                  [(v['name'], v['x'], v['w']) for v in row])
            for n, im in m.pictures('start', three).items():
                check('%s: a picture of its size, with bar and wallpaper' % n, im.size == MODES[n][:2] and bar(im) > 60 and grey_values(im) > 60, (im.size, bar(im), grey_values(im)))
        if 'plug' in steps:
            say('== a fourth monitor is plugged in while the desktop runs')
            m.plug(3)
            took = m.wait(m.complete(four))
            check('%s comes on by itself, with a bar and a wallpaper' % four[3], took is not None, '%s s' % took if took is not None else (m.monitors(), m.layers()))
            now = m.monitors()
            check('... in the mode it prefers', (now.get(four[3], {}).get('w'), now.get(four[3], {}).get('h')) == MODES[four[3]][:2], now.get(four[3]))
            check('... and the others stay where they are', all((now.get(n, {}).get('x'), now.get(n, {}).get('y')) == (ms[n]['x'], ms[n]['y']) for n in ms), now)
        else:
            m.plug(3)
            m.wait(m.complete(four))
        if 'places' in steps:
            say('== a monitor sleeps and wakes up (nothing was arranged in Settings)')
            at, main = m.where(), m.main()
            check('one main monitor', len(main) == 1, main)
            m.pull(0)
            m.wait(lambda: four[0] not in m.monitors())
            m.plug(0)
            check('%s, the left one, is back on the left' % four[0], m.wait(lambda: m.where() == at) is not None, (at, m.where()))
            m.pull(1)
            check('%s, between the others, is gone: the pointer gets from %s to %s' % (four[1], four[0], four[2]),
                  m.wait(lambda: four[1] not in m.monitors()) is not None and (time.sleep(2) or m.walk(four[0], four[2])) is True, m.where())
            m.plug(1)
            check('it is back, and everybody is in the old place', m.wait(lambda: m.where() == at) is not None, (at, m.where()))
            m.pull(0, 1, 2, 3)
            time.sleep(4)
            for i in (3, 1, 2, 0):
                m.plug(i)
                time.sleep(1.5)
            check('all were off and came back in another order: the old places', m.wait(lambda: m.where() == at) is not None, (at, m.where()))
            m.u('hyprctl reload')
            time.sleep(3)
            check('... also after the configuration was read again', m.wait(lambda: m.where() == at, 6) is not None, (at, m.where()))
            check('the main monitor is still the same one', m.wait(lambda: m.main() == main, 6) is not None, (main, m.main()))
        pids = m.pids()
        m.green_windows(four)
        at_home = {'green-' + n: n for n in four}
        check('a window on every monitor', {t: n for t, n in m.windows().items() if t.startswith('green-')} == at_home, m.windows())

        if 'windows' in steps:
            say('== a monitor goes and comes back')
            m.pull(2)
            check('%s goes' % four[2], m.wait(m.complete([four[0], four[1], four[3]])) is not None, m.monitors())
            w = m.windows()
            check('its window is on another monitor now', w.get('green-' + four[2]) in (four[0], four[1], four[3]), w)
            m.plug(2)
            check('it comes back', m.wait(m.complete(four)) is not None, m.monitors())
            check('and so does its window', m.wait(lambda: {t: n for t, n in m.windows().items() if t.startswith('green-')} == at_home, 6) is not None, m.windows())
        if 'none' in steps:
            say('== all monitors go and come back')
            at = m.where()
            m.pull(0, 1, 2, 3)
            time.sleep(6)
            check('none is left', not set(m.monitors()) & set(four), m.monitors())
            check('the desktop goes on without a monitor', m.pids() == pids, (pids, m.pids()))
            m.plug(0, 1, 2, 3)
            check('all four are back', m.wait(m.complete(four)) is not None, (m.monitors(), m.layers()))
            check('... and it is still the same desktop', m.pids() == pids, (pids, m.pids()))
            check('... with every monitor in its place', m.wait(lambda: m.where() == at, 6) is not None, (at, m.where()))
            check('every window is on its monitor again', m.wait(lambda: {t: n for t, n in m.windows().items() if t.startswith('green-')} == at_home, 6) is not None, m.windows())
            time.sleep(2)
            for n, im in m.pictures('back', four, 0.25).items():
                check('%s shows it' % n, green(im) > 50, '%d %% green' % green(im))
        if 'lock' in steps:
            say('== the lock screen')
            m.u('privos-shell lock')
            time.sleep(4)
            seen = {n: (green(im), grey_values(im)) for n, im in m.pictures('locked', four, 0.25).items()}
            check('it covers all four monitors', len(seen) == 4 and all(v[0] == 0 and v[1] > 40 for v in seen.values()), seen)
            m.pull(3)
            m.wait(lambda: four[3] not in m.monitors())
            m.d.put('/tmp/series.sh', SERIES)
            m.u('rm -f /tmp/L-*; sh /tmp/series.sh %s > /dev/null 2>&1 &' % four[3])
            m.d.run('until [ -e /tmp/L-ready ]; do sleep 0.1; done; date +%s%3N > /tmp/L-plug; echo 1 > /sys/kernel/config/vkms/test/connectors/n3/status')
            m.wait(lambda: 'L-end' in m.u('ls /tmp/L-end 2>/dev/null'), 60)
            row = m.fetch('L-*.png')
            m.d.run('chmod 644 /tmp/L-plug')
            first = m.u('expr $(cat /tmp/L-first) - $(cat /tmp/L-plug)').split()[-1:]
            check('a monitor that is plugged in now: pictures from its first moment on', len(row) == 15, '%d pictures, the first one %s ms after it was plugged in' % (len(row), ''.join(first)))
            check('... and none of them shows the desktop', row and all(green(im) == 0 for _, im in row), [green(im) for _, im in row])
            m.pull(0, 1, 2, 3)
            time.sleep(5)
            m.plug(0, 1, 2, 3)
            m.wait(m.complete(four))
            time.sleep(2)
            seen = {n: (green(im), grey_values(im)) for n, im in m.pictures('locked-back', four, 0.25).items()}
            check('all monitors off and on again: still locked, on all four', len(seen) == 4 and all(v[0] == 0 and v[1] > 40 for v in seen.values()), seen)
            m.d.vm.type(PW)
            m.d.vm.key('ret')
            time.sleep(4)
            seen = {n: green(im) for n, im in m.pictures('unlocked', four, 0.25).items()}
            check('the password opens it, and every monitor shows its window', len(seen) == 4 and all(v > 50 for v in seen.values()), seen)
        m.u('pkill -x foot')
        time.sleep(1)
        if 'settings' in steps:
            say('== Settings, Displays: a higher refresh rate')
            m.u("hyprctl dispatch 'hl.dsp.focus({ monitor = \"%s\" })'; privos-shell settings display" % four[0])
            time.sleep(4)
            win = m.json('hyprctl clients -j', "[c['at'] for c in j if c['title'] == 'PrivOS Settings']")
            check('the page opens', bool(win), win)
            if win:
                x, y = win[0]
                m.pictures('settings', [four[0]])
                m.click(x + 898, y + 540)                                              # the list of refresh rates
                time.sleep(1)
                m.click(x + 774, y + 577)                                              # its first entry
                time.sleep(1)
                m.click(x + 282, y + 652)                                              # Apply
                time.sleep(3)
                m.d.vm.key('ret')                                                      # Keep
                time.sleep(3)
                want = screensmod.SCREENS[0][4][1][2]
                rate = lambda: m.monitors().get(four[0], {}).get('hz', 0)              # noqa: E731
                check('%s runs with %d Hz' % (four[0], want), abs(rate() - want) < 0.5, rate())
                m.pull(0)
                m.wait(lambda: four[0] not in m.monitors())
                m.plug(0)
                m.wait(m.complete(four))
                check('... also after it was switched off and on', abs(rate() - want) < 0.5, rate())
                got = m.monitors()
                check('... and it stands where it stood', (got.get(four[0], {}).get('x'), got.get(four[0], {}).get('y')) == (0, 0), got.get(four[0]))
                errs = m.u('hyprctl configerrors').strip()
                check('no errors in the configuration', errs == '' or 'no errors' in errs.lower(), errs[:200])
                m.u('privos-shell settings')
                at = m.where()
                m.pull(1)
                check('the arrangement is saved now, %s in the middle is gone: the pointer gets from %s to %s' % (four[1], four[0], four[2]),
                      m.wait(lambda: four[1] not in m.monitors()) is not None and (time.sleep(2) or m.walk(four[0], four[2])) is True, m.where())
                m.plug(1)
                check('it is back, and everybody is in the saved place', m.wait(lambda: m.where() == at) is not None, (at, m.where()))
        if 'other' in steps:
            say('== another monitor is plugged in where one with saved settings was')
            home = {n: (m.mode(n), at) for n, at in m.where().items()}
            saved = m.u('grep -c %s ~/.config/privos/hypr-user.lua' % four[1])
            check('the arrangement is saved', re.search(r'^[1-9]', saved, re.M) is not None, saved)
            m.exchange(1)
            small = MODES[four[2]]
            check('%s, a smaller one is there now: its own resolution' % four[1], m.wait(lambda: m.mode(four[1]) == small, 12) is not None, m.monitors().get(four[1]))
            check('... with a bar and a wallpaper, and the pointer gets past it', m.wait(m.complete(four)) is not None and (time.sleep(2) or m.walk(four[0], four[2])) is True, m.where())
            m.u('pkill -STOP -x quickshell; hyprctl reload')
            time.sleep(3)
            check('the configuration knows it too, without the help of the shell', m.mode(four[1]) == small, m.monitors().get(four[1]))
            m.u('pkill -CONT -x quickshell')
            m.exchange(0)
            check('%s, one that does not have the saved resolution either' % four[0], m.wait(lambda: m.mode(four[0]) == MODES[four[1]], 12) is not None, m.monitors().get(four[0]))
            m.restart([0, 1, 2, 3])
            check('a restart with both of them: everything is there', m.wait(m.complete(four)) is not None, (m.monitors(), m.layers()))
            check('... each in its own resolution', m.wait(lambda: (m.mode(four[0]), m.mode(four[1])) == (MODES[four[1]], small), 12) is not None, m.monitors())
            errs = m.u('hyprctl configerrors').strip()
            check('... and the configuration has no errors', errs == '' or 'no errors' in errs.lower(), errs[:200])
            m.exchange(0, False)
            m.exchange(1, False)
            m.wait(m.complete(four))
            back = lambda: {n: (m.mode(n), at) for n, at in m.where().items()}         # noqa: E731
            check('the first two are back: with their saved settings, in their places', m.wait(lambda: back() == home) is not None, (home, back()))
        if 'log' in steps:
            say('== the log')
            a = m.log_lines()
            for i in range(200):
                m.d.vm.monitor('mouse_move %d 2' % (7 if i % 40 < 20 else -7), 0.02)
            b = m.log_lines()
            check('200 movements of the mouse do not make it longer', 0 < a <= b < a + 20, '%d -> %d lines' % (a, b))
        if 'last' in steps:
            say('== the only monitor that is left was switched off in Settings')
            m.pull(2, 3)
            m.wait(m.complete(four[:2]))
            m.u("hyprctl dispatch 'hl.dsp.focus({ monitor = \"%s\" })'; privos-shell settings display" % four[0])
            time.sleep(4)
            win = m.json('hyprctl clients -j', "[c['at'] for c in j if c['title'] == 'PrivOS Settings']")
            check('the page opens', bool(win), win)
            if win:
                x, y = win[0]
                m.click(x + 437, y + 421)                                              # the second monitor
                time.sleep(1)
                m.click(x + 936, y + 460)                                              # Use this screen: off
                time.sleep(1)
                m.pictures('off', [four[0]])
                m.click(x + 282, y + 652)                                              # Apply
                time.sleep(3)
                m.d.vm.key('ret')                                                      # Keep
                time.sleep(3)
                m.u('privos-shell settings')
                check('%s is switched off' % four[1], m.wait(m.complete(four[:1])) is not None, m.where())
                m.exchange(1)
                check('another monitor is plugged in there: that one is on', m.wait(m.complete(four[:2])) is not None and m.mode(four[1]) == MODES[four[2]], (m.monitors(), m.layers()))
                m.exchange(1, False)
                check('the first one is back: off', m.wait(m.complete(four[:1])) is not None, m.where())
                m.pull(0)
                check('%s is unplugged: %s comes on by itself' % (four[0], four[1]), m.wait(m.complete(four[1:2])) is not None, (m.where(), m.layers()))
                m.pictures('last', [four[1]], 0.25)
                m.plug(0)
                check('%s is back: %s is off again' % (four[0], four[1]), m.wait(m.complete(four[:1])) is not None, (m.where(), m.layers()))
                m.restart([1])
                check('a restart with nothing but %s: it is on' % four[1], m.wait(m.complete(four[1:2])) is not None, (m.where(), m.layers()))
                errs = m.u('hyprctl configerrors').strip()
                check('... and the configuration has no errors', errs == '' or 'no errors' in errs.lower(), errs[:200])
                m.plug(0)
                check('%s is plugged in: %s is off again' % (four[0], four[1]), m.wait(m.complete(four[:1])) is not None, (m.where(), m.layers()))
    finally:
        m.d.close()


def two_cards():
    """QEMU photographs its own card from outside: what is seen there has really arrived at the second card"""
    say('== two graphics cards, a monitor at the second one')
    m = Machine([0, 1], second=True)
    try:
        names = NAMES[:2] + ['Virtual-1']
        check('the monitors of both cards are there, each with a bar and a wallpaper', m.wait(m.complete(names)) is not None, (m.monitors(), m.layers()))
        size = m.monitors().get('Virtual-1', {})
        im = Image.open(m.d.shot('second-card')).convert('RGB')
        check('the monitor at the second card really shows them', im.size == (size.get('w'), size.get('h')) and bar(im) > 60 and grey_values(im) > 60, (im.size, bar(im), grey_values(im)))
        m.green_windows(['Virtual-1'])
        im = Image.open(m.d.shot('second-card-window')).convert('RGB')
        check('... and a window that opens there', green(im) > 50, '%d %% green' % green(im))
        m.u('pkill -x foot')
        m.plug(2, 3)
        check('two more monitors at the first card: found', m.wait(m.complete(NAMES + ['Virtual-1'])) is not None, m.monitors())
        m.pull(0, 1, 2, 3)
        check('all monitors of the first card go: the second one stays', m.wait(m.complete(['Virtual-1'])) is not None, m.monitors())
        time.sleep(1)
        im = Image.open(m.d.shot('second-card-alone')).convert('RGB')
        check('... with its picture', bar(im) > 60 and grey_values(im) > 60, (bar(im), grey_values(im)))
        m.plug(0, 1)
        check('and they come back', m.wait(m.complete(names)) is not None, m.monitors())
    finally:
        m.d.close()


if set(steps) - {'second'}:
    one_card()
if 'second' in steps:
    two_cards()
say()
say('%d problems%s' % (len(problems), ': ' + '; '.join(problems) if problems else ''))
sys.exit(1 if problems else 0)
