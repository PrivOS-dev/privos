#!/usr/bin/env python3
"""Who draws the desktop, the graphics card or the processor? (branding/graphics, branding/src/gfx-try.c, branding/src/privos-session.c, docs/HARDWARE.md)

    python3 -I -B tools/gfxdrawtest.py --host     a made-up computer in a folder: pretend cards, a pretend gfx-try that crashes, hangs or draws rubbish, and a
                                                  pretend Hyprland that does not come up, dies, or dies while it is locked. No real card is touched.
    python3 -u -I tools/gfxdrawtest.py IMAGE OUTDIR [--cards TAR TAR]     in a VM, on a disposable copy: the plain card of the VM; a card that looks like a real one
                                                  but for which Mesa has no driver (tools/screensmod.py; without --cards both cards are built); crashes, also of a
                                                  locked desktop; a card whose driver passes the test and then cannot start the desktop; one that can ("draws":
                                                  Mesa lets the processor do it, but nobody notices); a power cut during the first desktop; the guest
Every line is ok or FAIL; the exit code is the number of FAILs."""
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
total, bad = 0, []


def check(what, ok, extra=''):
    global total
    total += 1
    if not ok:
        bad.append(what)
    print(('ok    ' if ok else 'FAIL  ') + what + ('' if ok else '   [%s]' % str(extra)[:900]), flush=True)
    return ok


def until(fn, secs=15, every=0.05):
    end = time.time() + secs
    while time.time() < end:
        r = fn()
        if r:
            return r
        time.sleep(every)
    return fn()


# ------------------------------------------------------------------------------------------------------------------------------ a made-up computer
FAKE_TRY = '''#!/usr/bin/python3 -I
import json, os, signal, sys, time
here, node = os.path.dirname(os.path.abspath(sys.argv[0])), os.path.basename(sys.argv[1])
open(here + '/calls', 'a').write(node + '\\n')
what = open(here + '/' + node).read().strip()
if what in ('SEGV', 'ALRM', 'ABRT'):
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    os.kill(os.getpid(), getattr(signal, 'SIG' + what))
if what == 'sleep':
    time.sleep(60)
if what == 'rubbish':
    print('{"ok"'); sys.exit(0)
print(json.dumps({'ok': what == '0', 'what': 'pretend', 'driver': 'radeonsi', 'renderer': 'Pretend card', 'ms': 1}))
sys.exit(int(what))
'''

FAKE_HYPRLAND = '''#!/usr/bin/python3 -I
import json, os, signal, sys, time
here = os.path.dirname(os.path.abspath(sys.argv[0]))
a = sys.argv[1:]
fd = int(a[a.index('--watchdog-fd') + 1])
n = len(open(here + '/runs').readlines()) if os.path.exists(here + '/runs') else 0
plan = json.load(open(here + '/plan'))
keep = {k: v for k, v in os.environ.items() if k in ('LIBGL_ALWAYS_SOFTWARE', 'GBM_ALWAYS_SOFTWARE', 'PRIVOS_DRAW', 'AQ_DRM_DEVICES')}
again = os.environ['XDG_RUNTIME_DIR'] + '/privos-again'
with open(here + '/runs', 'a') as f:
    f.write(json.dumps({'args': a, 'env': keep, 'pid': os.getpid(), 'again': json.load(open(again)) if os.path.exists(again) else None}) + '\\n')
def term(*_):
    os.write(fd, b'end\\n')
    open(here + '/term', 'a').write('x')
    sys.exit(0)
signal.signal(signal.SIGTERM, term)
for step in plan[min(n, len(plan) - 1)]:
    if isinstance(step, (int, float)):
        time.sleep(step)
    elif step in ('SEGV', 'ABRT', 'KILL'):
        os.kill(os.getpid(), getattr(signal, 'SIG' + step))
        time.sleep(5)
    elif step == 'deaf':
        signal.signal(signal.SIGTERM, signal.SIG_IGN); signal.signal(signal.SIGABRT, signal.SIG_IGN)
    elif step.startswith('exit'):
        sys.exit(int(step[4:]))
    else:
        os.write(fd, (step + '\\n').encode())
'''


class Computer:
    """cards, a kernel, a Mesa: only files"""

    def __init__(self, tmp, name):
        self.root = os.path.join(tmp, name)
        for d in ('sys/class/drm', 'proc/sys/kernel', 'usr/lib/privos', 'usr/share/hwdata', 'run/privos', 'var/lib/privos', 'home'):
            os.makedirs(self.root + '/' + d)
        self.write('proc/sys/kernel/osrelease', '7.1.8-privos\n')
        self.write('proc/cmdline', 'root=/dev/x quiet\n')
        self.write('usr/lib/libgallium-26.3.1.so', '')
        self.write('usr/share/hwdata/pci.ids', '# ids\n1002  Advanced Micro Devices, Inc. [AMD/ATI]\n\t73bf  Navi 21 [Radeon RX 6800/6800 XT / 6900 XT]\n\t\t1002 0e3a  Radeon\n'
                                               '10de  NVIDIA Corporation\n\t2d04  GB206 [GeForce RTX 5060 Ti]\nabcd  Some Company\n\t0001  Card without brackets\n')
        self.write('usr/lib/privos/gfx-try', FAKE_TRY, 0o755)
        self.times = '1.2 0.5 2'
        self.sock = self.root + '/run/privos/graphics.sock'
        self.procs, self.listener = [], None

    def write(self, path, text, mode=0o644):
        p = self.root + '/' + path
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w') as f:
            f.write(text)
        os.chmod(p, mode)

    def read(self, path):
        try:
            with open(self.root + '/' + path) as f:
                return f.read()
        except OSError:
            return ''

    def json(self, path):
        try:
            return json.loads(self.read(path) or '{}')
        except ValueError:
            return {'broken': self.read(path)}

    state = property(lambda self: self.json('var/lib/privos/graphics.json'))
    result = property(lambda self: self.json('run/privos/graphics.json'))

    def card(self, n, ident='1002:73bf', driver='amdgpu', render=True, ports=None, boot=False, does='0'):
        d = 'sys/devices/pci/0000:%02x:00.0' % n
        c = '%s/drm/card%d' % (d, n)
        for port, status in (ports or {'DP-1': 'connected', 'HDMI-A-1': 'disconnected'}).items():
            self.write('%s/card%d-%s/status' % (c, n, port), status + '\n')
        if ident:
            self.write(d + '/vendor', '0x' + ident.split(':')[0] + '\n')
            self.write(d + '/device', '0x' + ident.split(':')[1] + '\n')
            self.write(d + '/boot_vga', '1\n' if boot else '0\n')
        os.makedirs(self.root + '/sys/bus/pci/drivers/' + driver, exist_ok=True)
        os.symlink(self.root + '/sys/bus/pci/drivers/' + driver, self.root + '/' + d + '/driver')
        os.symlink('../..', self.root + '/' + c + '/device')
        os.symlink('../../devices/pci/0000:%02x:00.0/drm/card%d' % (n, n), self.root + '/sys/class/drm/card%d' % n)
        if render:
            os.makedirs(self.root + '/%s/drm/renderD%d' % (d, 128 + n))
            self.does(n, does)
        return self

    def does(self, n, what):
        self.write('usr/lib/privos/renderD%d' % (128 + n), what)

    def calls(self):
        got = self.read('usr/lib/privos/calls').split()
        self.write('usr/lib/privos/calls', '')
        return got

    def env(self):
        return {'PATH': '/usr/bin', 'PRIVOS_ROOT': self.root, 'PRIVOS_GRAPHICS_TIMES': self.times, 'LANG': 'C.UTF-8'}

    def helper(self, *args):
        r = subprocess.run(['python3', '-I', LFS + '/branding/graphics/graphics', *args], env=self.env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        if r.returncode or 'Traceback' in r.stdout:
            print(r.stdout[-1500:])
        return r

    def boot(self):
        """the computer starts: /run is empty"""
        for f in ('graphics.json', 'graphics.json.lock'):
            if os.path.exists(self.root + '/run/privos/' + f):
                os.remove(self.root + '/run/privos/' + f)
        self.helper('check')
        return self.result

    # ---- the socket (what systemd does)
    def serve(self):
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(self.sock)
        self.listener.listen(8)

        def run():
            while True:
                try:
                    c = self.listener.accept()[0]
                except OSError:
                    return
                self.procs.append(subprocess.Popen(['python3', '-I', LFS + '/branding/graphics/graphics', 'session'], stdin=c, env=self.env()))
                c.close()
        threading.Thread(target=run, daemon=True).start()
        return self

    def talk(self):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(10)
        s.connect(self.sock)
        return s

    def ask(self, *words):
        """-> the socket and the answer to the first word"""
        s = self.talk()
        s.sendall((words[0] + '\n').encode())
        try:
            a = s.recv(300).decode().strip()
        except OSError:
            a = '(nothing)'
        for w in words[1:]:
            s.sendall((w + '\n').encode())
        return s, a

    def rest(self):
        """everybody has gone home"""
        return until(lambda: all(p.poll() is not None for p in self.procs), 10)

    def close(self):
        if self.listener:
            self.listener.close()
            os.remove(self.sock)
            self.listener = None
        for p in self.procs:
            if p.poll() is None:
                p.kill()


def host_helper(tmp):
    n = iter(range(1000))
    new = lambda: Computer(tmp, 'pc%d' % next(n))
    c = new()
    r = c.boot()
    check('no graphics card at all: nothing to decide', (r.get('draw'), r.get('force'), r.get('why')) == ('cpu', False, 'none') and not c.state, r)

    c = new().card(1, '1234:1111', 'bochs-drm', render=False)
    r = c.serve().boot()
    s, a = c.ask('begin')
    check('a card that can only show pictures (a virtual machine): Mesa decides, as before', a == 'auto' and r['why'] == 'none' and r['cards'][0]['name'].startswith('QEMU') and not c.calls(), (a, r))
    c.close()

    c = new().card(1, boot=True).serve()
    r = c.boot()
    check('a card whose driver draws right: it is tried, and its name is known',
          r['draw'] == 'card' and r['state'] == 'new' and c.calls() == ['renderD129'] and r['cards'][0]['name'] == 'AMD Radeon RX 6800/6800 XT / 6900 XT' and r['cards'][0]['gl'] == 'radeonsi', r)
    s, a = c.ask('begin')
    check('... the first desktop: the card draws, and until it has proved itself that is written down', a == 'card' and c.state['state'] == 'trying' == c.result['state'], (a, c.state))
    s.sendall(b'up\n')
    check('... after a while it counts as good', until(lambda: c.state['state'] == 'good', 4) and c.result['state'] == 'good' and c.rest(), c.state)
    s.close()
    s, a = c.ask('begin')
    check('... from then on the answer comes and nobody watches any more', a == 'card' and c.rest() and s.recv(10) == b'' and c.state['state'] == 'good', a)
    r = c.boot()
    check('... at the next start it is tried again (every time), and stays good', c.calls() == ['renderD129'] and r['draw'] == 'card' and r['state'] == 'good', r)
    c.does(1, '3')
    r = c.boot()
    check('... a good driver that draws rubbish one day: the processor draws for that time', (r['draw'], r['force'], r['why'], c.state['state']) == ('cpu', True, 'wrong', 'good') and len(c.calls()) == 2, r)
    c.does(1, '0')
    check('... and the next time the card again', c.boot()['draw'] == 'card')
    s, a = c.ask('begin')
    c.rest()
    c.ask('crashed')
    check('... a good driver under which the desktop dies twice: the processor, from now on', until(lambda: c.state['state'] == 'bad', 3) and c.state['why'] == 'crashed' and
          (c.result['draw'], c.result['force'], c.result['why']) == ('cpu', True, 'crashed'), (c.state, c.result))
    c.calls()
    r = c.boot()
    check('... at the next start it is not even tried', r['draw'] == 'cpu' and r['force'] and r['why'] == 'crashed' and not c.calls(), r)
    check('... the desktop is told', c.ask('begin')[1] == 'soft')
    c.write('proc/sys/kernel/osrelease', '7.2.0-privos\n')
    r = c.boot()
    check('... a new kernel is a new chance', r['draw'] == 'card' and r['state'] == 'new' and c.state['why'] == '', r)
    c.close()

    for does, why, twice in (('SEGV', 'crash', True), ('ABRT', 'crash', True), ('ALRM', 'hang', False), ('sleep', 'hang', False), ('3', 'wrong', True), ('1', 'failed', True), ('rubbish', 'failed', True)):
        c = new().card(1, boot=True, does=does)
        r = c.boot()
        ok = (r['draw'], r['force'], r['why'], r['state']) == ('cpu', True, why, 'bad') and len(c.calls()) == 1 + twice
        c.does(1, '0')
        r2 = c.boot()
        check('the test ends with %s: "%s", the processor draws, also at the next start' % (does, why), ok and r2['why'] == why and r2['draw'] == 'cpu' and not c.calls(), (r, r2))
    c.write('usr/lib/libgallium-26.3.1.so', '')
    os.rename(c.root + '/usr/lib/libgallium-26.3.1.so', c.root + '/usr/lib/libgallium-26.3.2.so')
    check('... a new Mesa is a new chance', c.boot()['draw'] == 'card')
    c.write('var/lib/privos/graphics.json', json.dumps(dict(c.state, state='bad', why='crash')))
    ok = c.boot()['draw'] == 'cpu'
    c.write('usr/bin/Hyprland', 'another one')
    check('... and so is another build of the same version, or another Hyprland', ok and c.boot()['draw'] == 'card')

    c = new().card(1, boot=True, does='2').serve()
    r = c.boot()
    check('a card for which there is no driver that draws: the processor has to', (r['draw'], r['force'], r['why'], r['state']) == ('cpu', True, 'driver', 'new') and len(c.calls()) == 1, r)
    check('... the desktop is told so', c.ask('begin')[1] == 'soft')
    c.close()

    # ---- the computer stops
    c = new().card(1, boot=True)
    c.boot()
    st = dict(c.state or {}, key=c.result['key'], want='auto', state='testing', why='', short=0)
    c.write('var/lib/privos/graphics.json', json.dumps(st))
    c.calls()
    r = c.boot()
    check('the computer stopped while the card was tried: never again by itself', r['why'] == 'hang' and r['draw'] == 'cpu' and c.state['state'] == 'bad' and not c.calls(), r)
    c = new().card(1, boot=True, does='sleep')
    p = subprocess.Popen(['python3', '-I', LFS + '/branding/graphics/graphics', 'check'], env=c.env(), start_new_session=True)
    seen = until(lambda: c.state.get('state') == 'testing', 5)
    p.terminate()
    ok = p.wait(5) == 0
    os.killpg(p.pid, signal.SIGKILL) if c.calls() and subprocess.run(['pgrep', '-g', str(p.pid)], stdout=subprocess.DEVNULL).returncode == 0 else None
    check('... shut down while the card is tried: that says nothing about the driver', seen and ok and c.state['state'] == 'new', c.state)
    c = new().card(1, boot=True).serve()
    c.boot()
    s, a = c.ask('begin', 'up')
    until(lambda: c.state['state'] == 'trying')
    for p in c.procs:
        p.kill()
    r = c.boot()
    check('the computer was switched off without an end while the first desktop ran: the processor', r['why'] == 'off' and r['draw'] == 'cpu' and c.state['state'] == 'bad', r)
    s, a = c.ask('want auto')
    check('... "try again" in Settings: tried at once, and the next desktop uses it', a == 'ok' and c.result['draw'] == 'card' and c.state['state'] == 'new', (a, c.result, c.state))
    c.calls()
    s, a = c.ask('want cpu')
    r = c.boot()
    check('... the owner wants the processor: also after a restart, and the card is left in peace', a == 'ok' and r['why'] == 'wanted' and r['draw'] == 'cpu' and r['force'] and not c.calls(), r)
    c.write('proc/sys/kernel/osrelease', '7.2.0-privos\n')
    check('... and after an update', c.boot()['why'] == 'wanted')
    c.helper('auto')
    check('... privos-gfxmode: the card again', c.result['draw'] == 'card' and c.state['want'] == 'auto', c.result)
    c.write('proc/cmdline', 'root=/dev/x nomodeset\n')
    env = '# GRUB Environment Block\nboot_ok=1\nsaved_entry=privos-safe\n'
    c.write('boot/grub/grubenv', env + '#' * (1024 - len(env)))
    c.write('var/lib/privos/gfxwatch-restarted', '')
    c.calls()
    r = c.boot()
    check('safe graphics (boot menu): nothing is tried', r['why'] == 'safe' and not c.calls() and c.state['state'] == 'new' and r['safe'], r)
    s, a = c.ask('want auto')
    e = c.read('boot/grub/grubenv')
    check('... "use the driver again" in Settings: from the next start on', a == 'ok' and len(e) == 1024 and e.startswith('# GRUB Environment Block\nboot_ok=1\n###') and not c.result['safe'] and
          not os.path.exists(c.root + '/var/lib/privos/gfxwatch-restarted'), (a, len(e), e[:80]))
    c.close()

    # ---- how the first desktops end
    c = new().card(1, boot=True).serve()
    c.boot()
    s, a = c.ask('begin', 'up')
    time.sleep(0.7)
    s.sendall(b'end\n')
    c.rest()
    check('a first desktop that was in use for a while and was ended: neither good nor bad', (c.state['state'], c.state['short']) == ('new', 0), c.state)
    for i in range(3):
        s, a = c.ask('begin', 'up', 'end')
        c.rest()
        if i < 2:
            check('ended at once, number %d: another try' % (i + 1), a == 'card' and (c.state['state'], c.state['short']) == ('new', i + 1), c.state)
    check('ended at once for the third time (did nobody see anything?): the processor', c.state['state'] == 'bad' and c.state['why'] == 'short', c.state)
    c.helper('auto')
    s, a = c.ask('begin')
    s.close()
    c.rest()
    check('the starter is gone without a word: counts as ended', (c.state['state'], c.state['short']) == ('new', 1), c.state)
    s, a = c.ask('begin', 'up')
    until(lambda: c.state['state'] == 'trying')
    time.sleep(0.6)
    c.procs[-1].terminate()
    c.rest()
    check('the computer is shut down during the first desktop: another try', (c.state['state'], c.state['short']) == ('new', 0), c.state)
    s, a = c.ask('begin', 'failed')
    c.rest()
    check('the desktop does not come up: the processor, and the running desktop knows it', c.state['state'] == 'bad' and c.state['why'] == 'start' and c.result['why'] == 'start' and c.result['draw'] == 'cpu', c.result)
    r = subprocess.run(['python3', '-I', '-c', 'import socket,sys;s=socket.socket(1);s.connect(sys.argv[1]);s.sendall(b"x"*5000);s.settimeout(5);print(s.recv(9))', c.sock], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True)
    check('rubbish on the socket: no answer', "b''" in r.stdout or 'Reset' in r.stdout or 'Broken' in r.stdout, r.stdout[-200:])
    c.close()

    # ---- several cards
    two = {'DP-1': 'connected'}, {'HDMI-A-1': 'disconnected'}
    c = new().card(0, '1002:73bf', ports=two[0], boot=True).card(1, '10de:2d04', 'nouveau', ports=two[1])
    r = c.boot()
    check('two cards that draw: the desktop chooses as ever', r['draw'] == 'card' and r['devices'] == '' and [x['card'] for x in r['cards']] == ['card0', 'card1'] and r['cards'][1]['name'].endswith('GeForce RTX 5060 Ti'), r)
    c = new().card(0, ports=two[0], boot=True).card(1, '10de:2d04', 'nouveau', ports=two[1], does='SEGV')
    r = c.boot()
    check('the second one fails and has no monitor: it is left out', r['draw'] == 'card' and r['devices'] == '/dev/dri/card0' and r['state'] == 'new', r)
    c = new().card(0, ports=two[0], boot=True).card(1, '10de:2d04', 'nouveau', ports={'DP-2': 'connected'}, does='2')
    r = c.boot()
    check('the second one fails and has a monitor: the processor draws for both', r['draw'] == 'cpu' and r['force'] and r['why'] == 'driver', r)
    c = new().card(0, ports=two[1], boot=True, does='3').card(1, '10de:2d04', 'nouveau', ports=two[0])
    r = c.boot()
    check('the first one fails and has no monitor: the other one draws', r['draw'] == 'card' and r['devices'] == '/dev/dri/card1', r)
    c = new().card(0, '10de:2d04', 'nouveau', ports=two[0], boot=True).card(1, ports={'eDP-1': 'connected'})
    r = c.boot()
    check('a laptop: the card with the built-in screen comes first (as in Hyprland)', [x['card'] for x in r['cards']] == ['card1', 'card0'], r)
    c = new().card(0, '1a03:2000', 'ast', render=False, ports=two[1], boot=True).card(1, ports=two[0])
    r = c.boot()
    check('a server board with a plain card and a real one with the monitor: the real one goes first', r['draw'] == 'card' and r['devices'] == '/dev/dri/card1:/dev/dri/card0', r)
    c = new().card(0, '1a03:2000', 'ast', render=False, ports=two[0], boot=True).card(1, ports=two[1])
    r = c.boot()
    check('... with the monitor at the plain one: the processor', r['draw'] == 'cpu' and r['force'], r)
    c = new().card(1, 'abcd:0001', 'some', ports=two[0], boot=True)
    check('a card that nobody has a short name for', c.boot()['cards'][0]['name'] == 'Some Company Card without brackets', c.result)
    c.write('var/lib/privos/graphics.json', '{"key": ')
    check('a broken memory: like a new one', c.boot()['draw'] == 'card')


# ------------------------------------------------------------------------------------------------------------------------------------ the starter
class Starter:
    def __init__(self, c, binary, plan, times='600 2 3 0.3', env=None, helper=True):
        self.dir = os.path.join(c.root, 'starter%d' % len(os.listdir(c.root)))
        os.makedirs(self.dir + '/run')
        self.c = c
        with open(self.dir + '/plan', 'w') as f:
            json.dump(plan, f)
        with open(self.dir + '/Hyprland', 'w') as f:
            f.write(FAKE_HYPRLAND)
        os.chmod(self.dir + '/Hyprland', 0o755)
        e = {'PATH': self.dir + ':/usr/bin', 'XDG_RUNTIME_DIR': self.dir + '/run', 'PRIVOS_GRAPHICS_SOCK': c.sock if helper else self.dir + '/nobody', 'PRIVOS_SESSION_TIMES': times, 'LANG': 'C.UTF-8'}
        e.update(env or {})
        self.log = open(self.dir + '/log', 'w+')
        self.p = subprocess.Popen([binary], env=e, stdin=subprocess.DEVNULL, stdout=self.log, stderr=subprocess.STDOUT, start_new_session=True)

    def wait(self, secs=20):
        try:
            return self.p.wait(secs)
        except subprocess.TimeoutExpired:
            self.p.kill()
            return 'still running'

    @property
    def runs(self):
        try:
            with open(self.dir + '/runs') as f:
                return [json.loads(l) for l in f]
        except OSError:
            return []

    def said(self):
        self.log.seek(0)
        return self.log.read()


SOFT = {'LIBGL_ALWAYS_SOFTWARE': '1', 'GBM_ALWAYS_SOFTWARE': '1', 'PRIVOS_DRAW': 'cpu'}


def host_starter(tmp):
    binary = tmp + '/privos-session'
    subprocess.run(['gcc', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined', '-o', binary, LFS + '/branding/src/privos-session.c'], check=True)
    n = iter(range(1000))

    def pc(does='0', **k):
        c = Computer(tmp, 'st%d' % next(n)).card(1, boot=True, does=does, **k).serve()
        c.boot()
        return c
    good = ['vax', 0.4, 'end', 'exit0']
    c = pc()
    s = Starter(c, binary, [good])
    check('a normal desktop on the card: started once, ended with success', s.wait() == 0 and len(s.runs) == 1 and s.runs[0]['env'] == {'PRIVOS_DRAW': 'card'} and s.runs[0]['args'][:1] == ['--watchdog-fd'] and
          len(s.runs[0]['args']) == 2 and s.said() == '', (s.runs, s.said()))
    c.rest()
    check('... and the root side has heard of it', (c.state['state'], c.state['short']) == ('new', 1), c.state)
    s = Starter(c, binary, [good], env={'AQ_DRM_DEVICES': '/dev/dri/card7'})
    s.wait()
    check('... a list of cards that somebody has set stays', s.runs[0]['env'].get('AQ_DRM_DEVICES') == '/dev/dri/card7')
    s = Starter(c, binary, [good], env={'LIBGL_ALWAYS_SOFTWARE': '1'})
    s.wait()
    check('... somebody wants software: nobody is asked', s.runs[0]['env'] == SOFT and not os.path.exists(s.dir + '/run/privos-again'), s.runs)
    c.close()

    c = Computer(tmp, 'st%d' % next(n)).card(0, ports={'DP-1': 'connected'}, boot=True).card(1, '10de:2d04', 'nouveau', ports={'DP-2': 'disconnected'}, does='3').serve()
    c.boot()
    s = Starter(c, binary, [good])
    s.wait()
    check('a second card that cannot draw is left out', s.runs[0]['env'].get('AQ_DRM_DEVICES') == '/dev/dri/card0', s.runs)
    c.close()

    c = pc()
    s = Starter(c, binary, [['ABRT'], good])
    ok = s.wait() == 0
    r = s.runs
    check('it does not come up on the card: at once again, and the processor draws', ok and len(r) == 2 and r[1]['env'] == SOFT and r[1]['again'] == {'locked': False, 'why': 'start', 'draw': 'cpu'}, (r, s.said()))
    c.rest()
    check('... that is remembered', c.state['state'] == 'bad' and c.state['why'] == 'start', c.state)
    s = Starter(c, binary, [good])
    s.wait()
    check('... the next desktop is drawn by the processor right away', len(s.runs) == 1 and s.runs[0]['env'] == SOFT, s.runs)
    c.close()

    c = pc()
    s = Starter(c, binary, [[30], good], times='600 0.8 3 0.3')
    check('it says nothing and does not end: it is ended, and the processor draws', s.wait() == 0 and len(s.runs) == 2 and s.runs[1]['env'] == SOFT and 'does not come up' in s.said(), (s.runs, s.said()))
    c.close()
    c = pc()
    s = Starter(c, binary, [['deaf', 30], good], times='600 0.8 3 0.3')
    t = time.time()
    check('... also when it does not listen to anything', s.wait() == 0 and len(s.runs) == 2 and time.time() - t < 9, (s.runs, s.said()))
    c.close()

    c = pc()
    s = Starter(c, binary, [['vax', 0.1, 'SEGV'], good])
    ok = s.wait() == 0 and len(s.runs) == 2 and s.runs[1]['env'] == SOFT
    c.rest()
    check('it comes up and dies within seconds: the same', ok and c.state['why'] == 'crashed', (s.runs, c.state))
    c.close()

    c = pc()
    s = Starter(c, binary, [['vax', 0.5, 'SEGV'], ['vax', 0.5, 'ABRT'], good])
    ok = s.wait() == 0
    r = s.runs
    c.rest()
    check('it dies later: again on the card, not with a bare desktop', ok and len(r) == 3 and r[1]['env'] == {'PRIVOS_DRAW': 'card'} and '--safe-mode' not in r[1]['args'] and '--locked-cmd' not in r[1]['args'] and
          r[1]['again'] == {'locked': False, 'why': 'crash', 'draw': 'card'}, r)
    check('... the second time in ten minutes: the processor, and that stays so', r[2]['env'] == SOFT and r[2]['again'] == {'locked': False, 'why': 'crash', 'draw': 'cpu'} and c.state['state'] == 'bad', (r, c.state))
    c.close()

    c = pc()
    s = Starter(c, binary, [['lock', 'unlock', 'vax', 0.1, 'lock', 0.4, 'SEGV'], ['lock', 'vax', 'lock', 0.4, 'unlock', 0.1, 'end', 'exit0']])
    ok = s.wait() == 0
    r = s.runs
    check('it dies while it is locked: it comes back locked, before anything is to be seen', ok and len(r) == 2 and r[1]['args'][2:] == ['--locked-cmd', 'true'] and r[1]['again']['locked'] is True, r)
    s = Starter(c, binary, [['vax', 'lock', 0.2, 'unlock', 0.3, 'SEGV'], good])
    s.wait()
    check('... unlocked before it died: not locked', '--locked-cmd' not in s.runs[1]['args'] and s.runs[1]['again']['locked'] is False, s.runs)
    c.rest()
    c.helper('auto')
    s = Starter(c, binary, [['vax', 'lock', 0.4, 'SEGV'], ['lock', 'ABRT'], good])
    s.wait()
    check('... and it stays locked when the second start fails', len(s.runs) == 3 and s.runs[2]['args'][2:] == ['--locked-cmd', 'true'] and s.runs[2]['again']['locked'] is True, s.runs)
    c.close()

    c = pc()
    s = Starter(c, binary, [['vax', 0.5, 'SEGV'], ['vax', 0.9, 'SEGV'], good], times='0.6 2 3 0.3')
    s.wait()
    check('two deaths that lie far apart: the card keeps drawing', len(s.runs) == 3 and all(x['env'] == {'PRIVOS_DRAW': 'card'} for x in s.runs), s.runs)
    c.close()

    # ---- nobody to ask, and the processor
    c = pc()
    s = Starter(c, binary, [good], helper=False)
    check('nobody to ask: as ever', s.wait() == 0 and s.runs[0]['env'] == {'PRIVOS_DRAW': 'cpu'}, s.runs)
    s = Starter(c, binary, [['ABRT'], good], helper=False)
    check('... and it does not start: the processor', s.wait() == 0 and len(s.runs) == 2 and s.runs[1]['env'] == SOFT, s.runs)
    s = Starter(c, binary, [['ABRT']], helper=False)
    check('... not even with the processor: there is no desktop', s.wait() == 1 and len(s.runs) == 2, s.runs)
    s = Starter(c, binary, [['vax', 0.05, 'SEGV']], env={'LIBGL_ALWAYS_SOFTWARE': '1'})
    check('it dies again and again: after five times it is over', s.wait() == 1 and len(s.runs) == 5, len(s.runs))
    s = Starter(c, binary, [['exit1']], env={'LIBGL_ALWAYS_SOFTWARE': '1'})
    check('a broken configuration: an error, not a loop', s.wait() == 1 and len(s.runs) == 1, s.runs)
    s = Starter(c, binary, [['vax', 0.4, 'exit0']])
    check('ended without a word but with success: ended', s.wait() == 0 and len(s.runs) == 1, s.runs)
    os.remove(s.dir + '/Hyprland')
    s2 = Starter(c, binary, [good], env={'PATH': '/nowhere'})
    check('no Hyprland: an error', s2.wait() == 1 and 'No such file' in s2.said(), s2.said())

    # ---- the session is ended from outside
    c.helper('auto')
    s = Starter(c, binary, [['vax', 30]])
    until(lambda: s.runs)
    time.sleep(0.3)
    s.p.terminate()
    check('the session has to end: Hyprland is told, and it is no crash', s.wait() == 0 and os.path.exists(s.dir + '/term') and len(s.runs) == 1, (s.runs, s.said()))
    s = Starter(c, binary, [['deaf', 'vax', 30]])
    until(lambda: s.runs)
    time.sleep(0.3)
    s.p.terminate()
    t = time.time()
    check('... also when it does not listen', s.wait() == 0 and 7 < time.time() - t < 10, time.time() - t)
    s = Starter(c, binary, [['deaf', 'vax', 30]])
    until(lambda: s.runs)
    pid = s.runs[0]['pid']
    s.p.kill()
    s.p.wait()
    gone = until(lambda: not os.path.exists('/proc/%d' % pid), 3)
    check('the starter is killed: the desktop does not stay behind', gone)
    c.close()


def host():
    tmp = tempfile.mkdtemp(prefix='gfxdraw-', dir=os.environ.get('PRIVOS_TMP') or None)
    try:
        r = subprocess.run(['gcc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', '-o', tmp + '/gfx-try', LFS + '/branding/src/gfx-try.c', '-lEGL', '-lGLESv2', '-lgbm'], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True)
        check('the drawing test compiles without a warning', r.returncode == 0, r.stdout[-600:])
        r = subprocess.run([tmp + '/gfx-try', '/dev/dri/none'], stdout=subprocess.PIPE, text=True)
        check('... a card that does not exist: failed, in one line of JSON', r.returncode == 1 and json.loads(r.stdout)['ok'] is False, r.stdout)
        check('... wrong use', subprocess.run([tmp + '/gfx-try'], stderr=subprocess.DEVNULL).returncode == 64)
        host_helper(tmp)
        host_starter(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------------------------------------------------------------------- in a VM
STUB = '#!/bin/sh\necho \'{"ok": true, "what": "the test says so", "driver": "pretend", "renderer": "Pretend card", "ms": 1}\'\n'


def in_vm(image, out, tars):
    from vmdesk import Desk, ENV_CMD, PW
    os.makedirs(out, exist_ok=True)
    if not tars:
        import screensmod
        tars = [screensmod.build(os.path.join(out, 'card-' + n), n) for n in ('testcard', 'virtio_gpu')]
        if not all(tars):
            print('SKIPPED: this test needs the kernel tree the image was built from (rootfs/sources/linux-VERSION, built)')
            return
    d = Desk(image, out, cpus=3, extra=[a for t in tars for a in ('-drive', 'file=%s,format=raw,if=virtio,readonly=on' % os.path.abspath(t))])
    d.log = False
    run = d.run
    J = lambda path: json.loads((re.search(r'\{.*\}', run('cat ' + path).replace('\n', ' '), re.S) or ['{}'])[0])
    result, state = lambda: J('/run/privos/graphics.json'), lambda: J('/var/lib/privos/graphics.json')
    ipc = lambda *a: d.user('quickshell -p /usr/share/privos/shell ipc --any-display call -- ' + ' '.join(a), show=False).strip()
    hypr = lambda: re.findall(r'^\d+$', run('pgrep -u user -x Hyprland'), re.M)
    env = lambda: dict(l.split('=', 1) for l in run('tr "\\0" "\\n" < /proc/$(pgrep -n -u user -x Hyprland)/environ | grep -E "^(PRIVOS_DRAW|LIBGL_|GBM_|AQ_|MESA_)"').splitlines() if re.match(r'[A-Z_]+=', l))
    started = {}

    def card(n):
        """the pretend card number n is there, and nothing else has a monitor"""
        run('mkdir -p /run/screens && tar -xf /dev/vd%s -C /run/screens && sh /run/screens/setup.sh 0 && for c in /sys/class/drm/card*-Virtual-1; do echo off > $c/status; done' % 'bc'[n])
        started['card'] = re.search(r'^card\d+$', run('for c in /sys/class/drm/card*-DP-1; do basename $c | sed "s/-.*//"; done'), re.M)[0]
        run('systemctl restart privos-graphics.service')

    def desktop(wait=12):
        d.start_desktop(env='AQ_DRM_DEVICES=/dev/dri/' + started['card'], wait=wait)
        return until(lambda: hypr() and 'DP-1' in d.user('hyprctl monitors', show=False), 30, 2)

    def leave():
        d.user("hyprctl dispatch 'hl.dsp.exit()'", show=False)
        ok = until(lambda: not hypr(), 20, 1)
        time.sleep(2)
        return ok

    def back(old, secs=60):
        """another Hyprland than `old` is there, with a shell"""
        ok = until(lambda: hypr() and hypr() != old and re.search(r'^\d+$', run('pgrep -u user -x quickshell'), re.M), secs, 1)
        time.sleep(6)
        run(ENV_CMD)
        return ok

    def picture(name):
        """something is on the screen: the bar is lighter than the black around it"""
        from PIL import Image
        im = Image.open(d.grim(name)).convert('L')
        return im.width >= 1280 and len(set(im.crop((0, 0, im.width, 60)).tobytes())) > 8

    try:
        if not check('the image starts', d.boot()):
            return
        # ---- the plain card of the VM
        log = until(lambda: result().get('why') and run('systemctl show -p Result,ActiveState,ExecMainStatus privos-graphics.service'), 60, 2) or ''
        r = result()
        check('the plain card of the VM: nothing to draw with, nothing to decide', (r['draw'], r['force'], r['why']) == ('cpu', False, 'none') and 'ExecMainStatus=0' in log and not state(), (r, log))
        tried = run('for a in "--any /dev/dri/card0" "--any --spoil /dev/dri/card0" "/dev/dri/card0"; do /usr/lib/privos/gfx-try $a; echo "exit=$?"; done', 90)
        codes = re.findall(r'exit=(\d+)', tried)
        check('the drawing test itself: right with the processor, a spoiled spot is noticed, and the processor does not count as a card', codes == ['0', '3', '2'], tried[-900:])

        # ---- a card as in a real computer, but Mesa has no driver for it
        card(0)
        r = result()
        check('a real card without a driver that draws: the processor has to', (r['draw'], r['force'], r['why']) == ('cpu', True, 'driver') and state()['state'] == 'new', r)
        ok = desktop()
        e = env()
        check('... the desktop comes up on it, drawn by the processor', ok and e.get('PRIVOS_DRAW') == 'cpu' and e.get('LIBGL_ALWAYS_SOFTWARE') == '1' and e.get('GBM_ALWAYS_SOFTWARE') == '1', (e, run('tail -c 600 /tmp/desktop.log')))
        check('... there is a picture', ok and picture('driver-none'))
        one = hypr()
        check('... started by privos-session, once', len(one) == 1 and run('pgrep -c -x privos-session').split()[0] == '1')
        d.user('privos-shell settings display', show=False)
        time.sleep(3)
        picture('settings-driver-none')
        d.user('privos-shell settings', show=False)

        # ---- it crashes
        time.sleep(4)
        run('pkill -SEGV -u user -x Hyprland')
        ok = back(one)
        check('Hyprland crashes: it comes back by itself, with the shell', ok and picture('crashed'), run('tail -c 900 /tmp/desktop.log'))
        n = run('for p in privos-audio pipewire swaybg quickshell; do pgrep -u user -c -f "(^|/)$p( |$)"; done').split()
        check('... everything runs once', [x for x in n if x.isdigit()][:1] == ['1'] and run('pgrep -u user -c -x swaybg').split()[0] == '1' and run('pgrep -u user -c -x pipewire').split()[0] == '1', n)
        check('... not locked, and the note is gone', ipc('lock', 'isLocked') == 'false' and 'privos-again' not in run('ls /run/user/1000'))
        ipc('lock', 'lockQuiet')
        check('(the screen is locked)', until(lambda: ipc('lock', 'isLocked') == 'true', 10, 1))
        time.sleep(3)
        old = hypr()
        run('pkill -SEGV -u user -x Hyprland')
        until(lambda: hypr() and hypr() != old, 30, 0.3)
        args = run('tr "\\0" " " < /proc/$(pgrep -n -u user -x Hyprland)/cmdline')
        ok = back(old)
        check('it crashes while it is locked: the new one starts locked', ok and '--locked-cmd true' in args and ipc('lock', 'isLocked') == 'true' and 'true' in d.user('hyprctl locked', show=False).lower(), args)
        picture('locked-again')
        d.vm.type(PW)
        d.vm.key('ret')
        check('... and the password opens it', until(lambda: ipc('lock', 'isLocked') == 'false', 15, 1) and 'false' in d.user('hyprctl locked', show=False).lower())
        check('... (then the desktop can be left)', leave(), hypr())

        # ---- a driver that passes the test and cannot start the desktop
        run("cat > /run/stub <<'EOF'\n%sEOF\nchmod 755 /run/stub; mount --bind /run/stub /usr/lib/privos/gfx-try; systemctl restart privos-graphics.service" % STUB)
        r = result()
        check('a driver that passes the test: the card is to draw', r['draw'] == 'card' and r['state'] == 'new', r)
        ok = desktop(wait=16)
        e, r, s = env(), result(), state()
        log = run('grep -a privos-session /tmp/desktop.log | tail -n 5')
        check('... Hyprland cannot start on it: the processor draws at once, without a second login', ok and e.get('PRIVOS_DRAW') == 'cpu' and e.get('LIBGL_ALWAYS_SOFTWARE') == '1' and 'did not start' in log, (e, log))
        check('... that is remembered, and Settings knows why', s['state'] == 'bad' and s['why'] == 'start' and r['why'] == 'start' and r['draw'] == 'cpu', (s, r))
        until(lambda: 'graphicsTold' in run('cat /home/user/.config/privos/settings.json'), 20, 1)
        check('... the owner is told once', run('grep -c graphicsTold /home/user/.config/privos/settings.json').split()[0] == '1' and picture('told'))
        d.user('privos-shell settings display', show=False)
        time.sleep(3)
        picture('settings-start-failed')
        d.user('privos-shell settings', show=False)
        out = d.user('privos-gfxmode; privos-gfxmode cpu; privos-gfxmode safe; echo "exit=$?"', show=False)
        check('privos-gfxmode: says why, the owner may choose the processor without root, safe graphics only as root', 'did not come up with the card' in out and 'Done.' in out and 'exit=1' in out and state()['want'] == 'cpu', out)
        out = d.user('privos-gfxmode auto', show=False)
        check('... and give the card another chance', 'Done.' in out and result()['draw'] == 'card' and state() | {'key': ''} == {'want': 'auto', 'key': '', 'state': 'new', 'why': '', 'short': 0}, (out, state()))
        leave()
        out = run('su -s /bin/sh guest -c "privos-gfxmode cpu"; su -s /bin/sh nobody -c "privos-gfxmode cpu"')
        check('the guest of the Private session and strangers may not', 'you may not change this' in out and 'did not answer' in out and state()['want'] == 'auto', out)

        # ---- a card that can: Mesa takes the processor for this one, and Hyprland does not notice
        key = state()['key']
        run('echo 0 > /sys/kernel/config/vkms/test/enabled; cd /sys/kernel/config/vkms/test; rm -f */*/possible_*/*; for k in connectors encoders planes crtcs; do rmdir $k/*; done; cd /; rmdir /sys/kernel/config/vkms/test; rmmod vkms')
        card(1)
        r, new = result(), state()['key']
        check('the other card draws', r['draw'] == 'card' and r['state'] == 'new' and new, (key, new, r))        # (that another card starts from the beginning: --host. These two have no number)
        ok = desktop()
        e, s = env(), state()
        check('a card that can: the desktop runs on it, on probation', ok and e.get('PRIVOS_DRAW') == 'card' and 'LIBGL_ALWAYS_SOFTWARE' not in e and s['state'] == 'trying', (e, s, run('tail -c 600 /tmp/desktop.log')))
        check('... there is a picture', ok and picture('card-draws'))
        check('... after two minutes it is trusted', until(lambda: state()['state'] == 'good', 140, 4) and result()['state'] == 'good', state())
        old = hypr()
        run('pkill -ABRT -u user -x Hyprland')
        ok = back(old)
        check('it crashes once: the card goes on', ok and env().get('PRIVOS_DRAW') == 'card' and state()['state'] == 'good', (env(), state()))
        time.sleep(12)
        old = hypr()
        run('pkill -ABRT -u user -x Hyprland')
        ok = back(old)
        check('it crashes a second time: the processor', ok and env().get('PRIVOS_DRAW') == 'cpu' and state()['state'] == 'bad' and state()['why'] == 'crashed', (env(), state()))
        picture('crashed-twice')
        d.user('privos-gfxmode auto', show=False)
        leave()

        # ---- the computer is switched off during the first desktop
        run('systemctl disable privos-graphics.service; sync')  # (at the next start the pretend card is not there from the beginning, as a real one is: it must not be looked for yet)
        ok = desktop() and env().get('PRIVOS_DRAW') == 'card' and state()['state'] == 'trying'
        time.sleep(1)
        d.vm.monitor('system_reset')
        d.vm.buf = ''
        ok2 = bool(d.vm.expect(r'privos login:', 180)) and d.vm.login_root(PW)
        s = state()
        check('the plug is pulled during the first desktop: that was on the disk already', ok and ok2 and s.get('state') == 'trying', (ok, ok2, s))
        run('systemctl enable privos-graphics.service')
        card(1)
        r = result()
        check('... at the next start the processor draws', r['draw'] == 'cpu' and r['why'] == 'off' and state()['state'] == 'bad', r)
        ok = desktop()
        check('... and there is a desktop', ok and env().get('LIBGL_ALWAYS_SOFTWARE') == '1' and picture('switched-off'), env())
        out = run('journalctl -b --no-pager -p warning -u "privos-graphics*" | tail -5')
        check('the root side has nothing to complain about', 'Traceback' not in out and 'Failed' not in out, out)
    finally:
        d.close()


def main():
    args = sys.argv[1:]
    if '--host' in args:
        host()
    elif len(args) < 2 or args[0].startswith('-'):
        print(__doc__)
        return 2
    else:
        in_vm(args[0], os.path.abspath(args[1]), args[args.index('--cards') + 1:][:2] if '--cards' in args else [])
    print('gfxdrawtest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED: %s' % (len(bad), '; '.join(bad))))
    return min(len(bad), 100)


if __name__ == '__main__':
    sys.exit(main())
