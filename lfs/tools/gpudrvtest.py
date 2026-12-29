#!/usr/bin/env python3
"""Graphics driver tests: what happens on a real computer when the graphics driver takes the screen over from the firmware.

    python3 -I tools/gpudrvtest.py IMAGE OUTDIR [scenario ...]

At the start the screen is the firmware's framebuffer (simpledrm). Some seconds into the boot udev loads the driver of the graphics card
(i915, amdgpu, nouveau, ...), which first takes the screen away and then starts the hardware. QEMU can play two cards whose drivers are
kernel modules, so the same thing happens here:
  vmware   the driver (vmwgfx) takes the screen and then FAILS (QEMU's card lacks a feature): the classic black screen with no console
  cirrus   the driver (cirrus-qemu) takes the screen and works

scenarios (default: all):
  fail-uefi, fail-bios          privos-gfxwatch must see that there is no screen, make "safe graphics" the choice of the next start and
                                restart; the second start must have a screen (simpledrm) and a visible start screen; privos-gfxmode auto
                                must undo the choice, and the whole cycle must work a second time
  loop-uefi                     the boot loader ignores the choice (patched menu): the second start fails again and must NOT restart again
  takeover-uefi, takeover-bios  the driver is held back (modprobe.blacklist) until the start screen is up, then loaded by hand: the start
                                screen must notice that its framebuffer was replaced and come back on the new one
  natural-uefi, natural-bios    nothing held back: after the boot the start screen must be visible on the native driver's framebuffer
  dark-uefi, dark-bios          the graphics driver (bochs) works, but no monitor is switched on (video=Virtual-1:d): that is no failure, so no restart; the
                                start screen waits for a monitor (a virtual one, screensmod.py) and is there when it is switched on, also when
                                it goes off and on again. When a whole start passes without a monitor, the next one that sees none tries
                                safe graphics: a driver that does not find the monitor looks the same from here
Each runs on a reflink copy of IMAGE next to it (deleted afterwards); the network card of the VM cannot reach outside."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vmdrive import VM  # noqa: E402

PW = 'privos-test-only-1'          # throwaway password of the test copies
LOGO = 0.8                          # per mille of the screen that is violet when the start screen shows its logo
SCENARIOS = {
    'fail-uefi': ('uefi', 'vmware', 'fail'), 'fail-bios': ('bios', 'vmware', 'fail'), 'loop-uefi': ('uefi', 'vmware', 'loop'),
    'takeover-uefi': ('uefi', 'cirrus', 'takeover'), 'takeover-bios': ('bios', 'cirrus', 'takeover'),
    'natural-uefi': ('uefi', 'cirrus', 'natural'), 'natural-bios': ('bios', 'cirrus', 'natural'),
    'dark-uefi': ('uefi', 'std', 'dark'), 'dark-bios': ('bios', 'std', 'dark'),
}


def root_offset(img):
    j = json.loads(subprocess.run(['sfdisk', '--json', img], capture_output=True, text=True, check=True).stdout)
    return int(j['partitiontable']['partitions'][-1]['start']) * 512


def debugfs(img, *cmds):
    off = root_offset(img)
    out = ''
    for c in cmds:
        r = subprocess.run(['debugfs', '-w', '-R', c, '%s?offset=%d' % (img, off)], capture_output=True, text=True)
        if r.returncode != 0 or 'rror' in r.stderr.replace('debugfs ', ''):
            raise RuntimeError('debugfs %r: %s %s' % (c, r.stdout.strip(), r.stderr.strip()))
        out += r.stdout
    return out


def change_menu(img, fn):
    """Rewrites the boot menu of the copy (grub.cfg is a plain file in the root partition): fn(text) -> text."""
    new = fn(debugfs(img, 'cat /boot/grub/grub.cfg'))
    with tempfile.NamedTemporaryFile('w', suffix='.cfg', delete=False) as f:
        f.write(new)
        tmp = f.name
    try:
        debugfs(img, 'rm /boot/grub/grub.cfg', 'write %s /boot/grub/grub.cfg' % tmp)
    finally:
        os.remove(tmp)


def add_kernel_args(text, args):
    new, n = re.subn(r'(?m)^(set privos_args=")([^"]*)"', lambda m: '%s%s %s"' % (m.group(1), m.group(2), args), text)
    if n != 1:
        raise RuntimeError('grub.cfg: privos_args not found')
    return new


def ignore_saved_entry(text):
    new, n = re.subn(r'if \[ -[fs] "\$\{prefix\}/grubenv" \]; then', 'if [ 1 = 2 ]; then', text)
    if n != 1:
        raise RuntimeError('grub.cfg: the grubenv block was not found')
    return new


def logo_share(png):
    """(per mille of violet pixels in the upper middle, percent of black pixels). The start screen is black with the violet logo in the upper middle; a text
    console has nothing there (the kernel's own small logo stands at the left edge)."""
    from PIL import Image
    im = Image.open(png).convert('RGB')
    data, n = im.tobytes(), im.width * im.height
    black = sum(1 for i in range(0, len(data), 3 * 7) if max(data[i:i + 3]) < 9)                       # every seventh pixel is enough
    data = im.crop((im.width // 3, 0, im.width * 2 // 3, im.height // 2)).tobytes()
    violet = sum(1 for i in range(0, len(data), 3) if data[i + 2] > 140 and data[i + 2] - data[i + 1] > 70 and data[i] > 50)
    return violet * 1000 / n, black * 700 / n


class Run:
    def __init__(self, name, image, outdir):
        self.name, self.problems = name, []
        self.fw, self.vga, self.kind = SCENARIOS[name]
        self.dir = os.path.join(outdir, name)
        self.img = os.path.join(os.path.dirname(os.path.abspath(image)), 'gt-%s.img' % name)
        subprocess.run(['cp', '--reflink=always', image, self.img], check=True)
        self.vm, self.extra = None, None

    def bad(self, msg):
        self.problems.append('%s: %s' % (self.name, msg))
        print('  PROBLEM: ' + msg, flush=True)

    def start(self):
        self.vm = VM(self.img, self.dir, mem='2G', cpus=2, direct=False, firmware=self.fw, vga=self.vga, bus='virtio', extra=self.extra)
        self.vm.start()

    def prompt(self, what, timeout=300):
        """Waits for the next login prompt (the buffer is emptied by whoever asked for the restart)."""
        if not self.vm.expect(r'privos login:', timeout):
            self.bad('%s: no login prompt within %d s' % (what, timeout))
            print(self.vm.clean()[-1500:])
            return False
        return True

    def login(self, what):
        if not self.vm.login_root(PW):
            self.bad('%s: root login failed' % what)
            return False
        self.vm.run('stty cols 250')
        return True

    def sh(self, cmd, timeout=60):
        return self.vm.run(cmd, timeout)

    def stop(self):
        try:
            if self.vm:
                self.vm.close()
        finally:
            try:
                os.remove(self.img)
            except OSError:
                pass

    def screen_ok(self, label):
        """A screenshot; the start screen must be on it (its logo)."""
        return self.judge(label, self.vm.shot(label))

    def judge(self, label, png):
        logo, black = logo_share(png)
        print('  screen %-10s logo: %.1f per mille violet, %.0f %% black' % (label, logo, black), flush=True)
        if logo < LOGO:
            self.bad('the start screen is not visible (%s: %.1f per mille violet, %.0f %% black)' % (label, logo, black))
        return logo


def check_safe_start(r, label):
    """The computer has just come up again after the failure: is it the safe start, and does everything say so?"""
    cmdline = r.sh('cat /proc/cmdline')
    if 'nomodeset' not in cmdline:
        r.bad('%s: the start after the failure is not the safe one: %s' % (label, cmdline[-160:]))
    fb = r.sh('cat /sys/class/graphics/fb0/name 2>&1 | head -1')
    print('  %s: fb0=%s' % (label, fb), flush=True)
    if 'simple' not in fb:
        r.bad('%s: the safe start has no firmware framebuffer (fb0=%s)' % (label, fb))
    mode = r.sh('privos-gfxmode')
    if 'Next start:    safe graphics' not in mode or 'This start:    safe graphics' not in mode:
        r.bad('%s: privos-gfxmode says: %s' % (label, mode))
    note = r.sh('cat /var/lib/privos/gfxwatch.txt 2>&1 | head -12')
    if 'no screen' not in note or 'framebuffers: none' not in note:
        r.bad('%s: the note about the failure is missing or wrong: %s' % (label, note[:300]))
    elif label.endswith('1'):
        print('  note: ' + ' | '.join(l[:110] for l in note.split('\n') if l.strip())[:900], flush=True)
    time.sleep(3)
    files = r.sh('ls /var/lib/privos | tr "\\n" " "')
    if 'gfxwatch-restarted' in files:
        r.bad('%s: the restart marker was not cleared by the safe start (%s)' % (label, files))
    state = r.sh('systemctl is-system-running; systemctl --failed --no-legend --plain | cut -d" " -f1 | tr "\\n" " "')
    if not state.startswith(('running', 'degraded')) or len(state.split()) > 1:
        r.bad('%s: system state / failed units: %s' % (label, state))
    r.screen_ok(label)


def scenario_fail(r):
    r.start()
    vm = r.vm
    # start 1: the normal start. The driver fails, nothing is on the screen, the watchdog restarts the computer. (Nothing is done here
    # meanwhile: the first login only sets the throwaway password, which the next start needs.)
    if not r.prompt('start 1'):
        return
    vm.buf = ''
    t0 = time.time()
    if not r.prompt('start 2 (after the failure)'):
        return
    print('  the computer restarted by itself; start 2 is up after %.0f s' % (time.time() - t0), flush=True)
    if not r.login('start 2'):
        return
    check_safe_start(r, 'safe-1')
    back = r.sh('privos-gfxmode auto')
    env = r.sh('grub-editenv /boot/grub/grubenv list')
    if 'Done' not in back or 'saved_entry' in env:
        r.bad('privos-gfxmode auto did not undo the choice: %s / %s' % (back, env))
    # start 3 is normal again (so the driver fails again), start 4 must be the safe one again: the marker must have been cleared
    vm.send('systemctl reboot\r')
    vm.buf = ''
    if not r.prompt('start 3 (normal again)'):
        return
    vm.buf = ''
    if not r.prompt('start 4 (the second failure)'):
        return
    if not r.login('start 4'):
        return
    check_safe_start(r, 'safe-2')


def scenario_loop(r):
    change_menu(r.img, ignore_saved_entry)
    r.start()
    vm = r.vm
    if not r.prompt('start 1'):
        return
    vm.buf = ''
    if not r.prompt('start 2 (the menu ignores the choice)'):
        return
    if not r.login('start 2'):
        return
    cmdline = r.sh('cat /proc/cmdline')
    if 'nomodeset' in cmdline:
        r.bad('the patched menu should have started normally again')
    time.sleep(25)                                      # the watchdog needs about 12 s after udev: it must have decided by now
    log = r.sh('journalctl -b -u privos-gfxwatch --no-pager -o cat | cut -c1-200')
    print('  watchdog log: ' + ' | '.join(l for l in log.split('\n') if l.strip())[:500], flush=True)
    if 'Not restarting again' not in log and 'not restarting again' not in log:
        r.bad('the watchdog did not refuse the second restart: %s' % log[-300:])
    up1 = float(r.sh('cut -d" " -f1 /proc/uptime'))
    time.sleep(40)
    up2 = float(r.sh('cut -d" " -f1 /proc/uptime'))
    if up2 < up1 + 35:
        r.bad('the computer restarted although it must not (uptime %.0f -> %.0f)' % (up1, up2))
    else:
        print('  no third start: uptime %.0f s -> %.0f s' % (up1, up2), flush=True)


def dump_journal(r):
    j = r.sh('journalctl -b -u getty@tty1 --no-pager -o cat | tail -n 40 | cut -c1-220')
    print('  --- journal of the start screen (last lines) ---', flush=True)
    for l in j.split('\n'):
        print('  | ' + l, flush=True)


def scenario_takeover(r, held_back):
    r.fw_note = ''
    if held_back:
        change_menu(r.img, lambda t: add_kernel_args(t, 'modprobe.blacklist=cirrus_qemu'))
    r.start()
    if not r.prompt('start'):
        return
    if not r.login('start'):
        return
    fb0 = r.sh('cat /sys/class/graphics/fb0/name 2>&1 | head -1')
    print('  before: fb0=%s' % fb0, flush=True)
    if held_back:
        if 'simple' not in fb0:
            r.bad('the held-back start should still be on the firmware framebuffer (fb0=%s)' % fb0)
        time.sleep(5)
        r.screen_ok('before')
        print('  loading cirrus-qemu by hand ...', flush=True)
        r.sh('modprobe cirrus-qemu', 60)
        time.sleep(12)
    else:
        time.sleep(15)
    fb0 = r.sh('cat /sys/class/graphics/fb0/name 2>&1 | head -1')
    print('  after:  fb0=%s' % fb0, flush=True)
    if 'cirrus' not in fb0:
        r.bad('the native driver did not become fb0 (fb0=%s)' % fb0)
    log = r.sh('journalctl -b -u getty@tty1 --no-pager -o cat | grep -c "framebuffer was replaced"')
    print('  start screen restarts: %s' % log, flush=True)
    if held_back and log.strip() != '1':
        r.bad('the start screen did not restart itself on the new framebuffer (log lines: %s)' % log)
    out = r.sh('ps -eo args | grep -c "[p]rivos/ui/main.py"')
    if out.strip() != '1':
        r.bad('the start screen is not running (processes: %s)' % out)
        dump_journal(r)
    r.screen_ok('after')
    tb = r.sh('journalctl -b -u getty@tty1 --no-pager -o cat | grep -c Traceback || true')
    if tb.strip() not in ('0', ''):
        r.bad('a traceback in the log of the start screen')
        dump_journal(r)


def framebuffer(r, label):
    """what is in /dev/fb0 as a picture: the monitor of the test module cannot be photographed from outside. It comes over a disk (the serial line is slow)"""
    from PIL import Image
    out = r.sh("python3 -c \"import fcntl, struct; f = open('/dev/fb0', 'rb'); v = struct.unpack_from('2I', fcntl.ioctl(f, 0x4600, bytes(160))); "
               "s = struct.unpack_from('I', fcntl.ioctl(f, 0x4602, bytes(80)), 48)[0]; open('/dev/vdc', 'wb').write(f.read(s * v[1])); print('FB', v[0], v[1], s)\"; sync")
    m = re.search(r'FB (\d+) (\d+) (\d+)', out)
    if not m:
        return None
    w, h, stride = map(int, m.groups())
    with open(os.path.join(r.dir, 'picture.img'), 'rb') as f:
        im = Image.frombytes('RGB', (w, h), f.read(stride * h), 'raw', 'BGRX', stride)
    im.save(os.path.join(r.dir, label + '.png'))
    return os.path.join(r.dir, label + '.png')


def comes_up(r, label, wait=30):
    """the start screen is on the new monitor within some seconds"""
    t0 = time.time()
    while time.time() - t0 < wait:
        png = framebuffer(r, label)
        if png and logo_share(png)[0] >= LOGO and r.sh('cat /sys/class/drm/card*-DP-1/enabled').strip() == 'enabled':
            print('  %-20s %.0f s after the monitor was switched on' % (label, time.time() - t0), flush=True)
            return
        time.sleep(1)
    if png:
        r.judge(label, png)
        print('  the monitor gets a picture: %s' % r.sh('cat /sys/class/drm/card*-DP-1/enabled').strip(), flush=True)
        r.bad('%s: the start screen is not on the monitor' % label)
    else:
        r.bad('%s: no framebuffer %d s after the monitor was switched on' % (label, wait))


def scenario_dark(r):
    import screensmod
    tar = screensmod.build(os.path.join(r.dir, 'module'))
    if not tar:
        print('  SKIPPED: needs the built kernel tree (screensmod.py)', flush=True)
        return
    with open(os.path.join(r.dir, 'picture.img'), 'wb') as f:
        f.truncate(64 << 20)
    r.extra = ['-drive', 'file=%s,format=raw,if=virtio,readonly=on' % tar, '-drive', 'file=%s,format=raw,if=virtio,cache=writethrough' % os.path.join(r.dir, 'picture.img')]
    change_menu(r.img, lambda t: add_kernel_args(t, 'video=Virtual-1:d'))
    r.start()
    if not r.prompt('start') or not r.login('start'):
        return
    r.vm.buf = ''
    t0 = time.time()
    if r.vm.expect(r'privos login:', 35):                                # udev and the grace period of the watchdog are over by then
        r.bad('only the monitor is off, and the computer has restarted by itself (%.0f s after the login)' % (time.time() - t0))
        if r.login('after the restart'):
            print('  its note: ' + ' | '.join(r.sh('cat /var/lib/privos/gfxwatch.txt | head -n 4').split('\n')) + ' | safe graphics now: %s'
                  % ('nomodeset' in r.sh('cat /proc/cmdline')), flush=True)
        return
    r.vm.send('\r')
    seen = r.sh('cat /sys/class/drm/card*-Virtual-1/status; ls /sys/class/graphics | grep -c "^fb[0-9]"').split()
    print('  the monitor, framebuffers: ' + ' '.join(seen), flush=True)
    if seen != ['disconnected', '0']:
        r.bad('the situation is not there (a card, no monitor, no framebuffer): %s' % ' '.join(seen)[:200])
        return
    if 'nomodeset' in r.sh('cat /proc/cmdline') or 'saved_entry' in r.sh('grub-editenv /boot/grub/grubenv list'):
        r.bad('safe graphics was chosen although only the monitor is off')
    ps = r.sh('ps -t tty1 -o args --no-headers')
    if 'privos/ui/main.py' not in ps or 'agetty' in ps:
        r.bad('the start screen does not wait for a monitor: %s' % ps)
        dump_journal(r)
    # a second card without a monitor; then its monitor is switched on
    r.sh('mkdir -p /run/screens && tar -xf /dev/vdb -C /run/screens && sh /run/screens/setup.sh')
    time.sleep(6)
    if r.sh('ls /sys/class/graphics | grep -c "^fb[0-9]"').strip() != '0':
        r.bad('a framebuffer without a monitor')
    power = lambda on: r.sh('echo %d > /sys/kernel/config/vkms/test/connectors/n0/status' % (1 if on else 2))       # noqa: E731
    power(True)
    comes_up(r, 'monitor-on')
    for i in range(2):
        power(False)
        time.sleep(3)
        power(True)
        time.sleep(1)
        comes_up(r, 'on-again-%d' % (i + 1))
    ps = r.sh('ps -t tty1 -o args --no-headers')
    if 'privos/ui/main.py' not in ps:
        r.bad('the start screen is gone: %s' % ps)
    time.sleep(3)
    left = r.sh('ls /var/lib/privos | grep gfxwatch; systemctl is-active privos-gfxwatch').split()
    if left != ['inactive']:
        r.bad('there is a screen now, but the watchdog left something behind or still runs: %s' % ' '.join(left))
    if r.sh('journalctl -b -u getty@tty1 -u privos-gfxwatch --no-pager -o cat | grep -c Traceback || true').strip() not in ('0', ''):
        r.bad('a traceback in the log')
        dump_journal(r)
    # a start that never sees a monitor, and then another one
    r.vm.send('systemctl reboot\r')
    r.vm.buf = ''
    if not r.prompt('start 2 (no monitor at all)') or not r.login('start 2'):
        return
    time.sleep(30)
    if 'nomodeset' in r.sh('cat /proc/cmdline'):
        r.bad('safe graphics after the first start without a monitor')
        return
    r.vm.send('systemctl reboot\r')
    r.vm.buf = ''
    if not r.prompt('start 3 (no monitor again)'):
        return
    r.vm.buf = ''
    if not r.prompt('start 4 (safe graphics)', 120) or not r.login('start 4'):
        return
    if 'nomodeset' not in r.sh('cat /proc/cmdline'):
        r.bad('two starts without a monitor must lead to safe graphics')
        return
    time.sleep(5)
    r.screen_ok('safe')


def run(name, image, outdir):
    print('== %s' % name, flush=True)
    r = Run(name, image, outdir)
    try:
        if r.kind == 'fail':
            scenario_fail(r)
        elif r.kind == 'loop':
            scenario_loop(r)
        elif r.kind == 'dark':
            scenario_dark(r)
        else:
            scenario_takeover(r, held_back=(r.kind == 'takeover'))
    except Exception as e:
        import traceback
        traceback.print_exc()
        r.bad('exception %r' % e)
    finally:
        r.stop()
    return r.problems


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    image, outdir = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    names = sys.argv[3:] or list(SCENARIOS)
    problems = []
    for n in names:
        problems += run(n, image, outdir)
    print('gpudrvtest: %d problem(s)' % len(problems))
    for p in problems:
        print('  - ' + p)
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
