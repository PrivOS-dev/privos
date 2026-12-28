#!/usr/bin/env python3
"""Pictures for the website (site/): boots a PrivOS TEST image (a disposable copy, never an image that you use), starts the desktop and
takes the screenshots of its screen (the screendump of QEMU), without a mouse pointer.

    python3 -u -I tools/sitepics.py IMAGE_COPY OUTDIR [--grow 24G]

One session of the strict Desktop: a terminal with the system summary, the launcher, two pages of Settings, two terminals side by side
(the system check and htop) and the lock screen. The mouse pointer is switched off (Hyprland draws it into the picture otherwise).
(No grim in the machine: its picture has to come out over the serial console as base64, and a big one makes the driver wait for ever.)
The virtual machine gets a made-up processor name (the real one of the computer that runs the test must not be in a picture) and,
with --grow, a bigger disk (the first start makes the system fill it), so that the summary shows a disk that is not full.
Like every test, the machine is hermetic: nothing reaches the network, Tor never connects.

The start screen and the installer draw straight onto the framebuffer: their pictures come from starttest.py, installuitest.py and
installpreview.py; the Gateway panel with sample data comes from shellpreview.py (--scenario gateway)."""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdesk import Desk

args = sys.argv[1:]
if len(args) < 2:
    print(__doc__)
    sys.exit(2)
IMG, OUT = os.path.abspath(args[0]), os.path.abspath(args[1])
grow = args[args.index('--grow') + 1] if '--grow' in args else None
if grow:
    mult = {'G': 1 << 30, 'M': 1 << 20}[grow[-1].upper()]
    if os.path.getsize(IMG) < int(grow[:-1]) * mult:
        os.truncate(IMG, int(grow[:-1]) * mult)             # sparse; the first start extends partition 3 and its file system
os.makedirs(OUT, exist_ok=True)
CPU = 'max,model-id=Virtual CPU'
problems = []


def session(name, body):
    print('== session: %s' % name, flush=True)
    d = Desk(IMG, os.path.join(OUT, name), mem='2G', cpus=2, cpu=CPU, vga='std')
    d.log = False
    try:
        if not d.boot():
            problems.append('%s: no login' % name)
            return
        body(d)
    finally:
        d.close()


def snap(d, name):
    path = d.shot(name)
    size = os.path.getsize(path) if os.path.exists(path) else 0
    print('picture %-22s %7d bytes' % (name, size), flush=True)
    if size < 5000:
        problems.append('picture %s is empty' % name)


def desktop(d):
    d.start_desktop()
    vm = d.vm
    d.eval('hl.config({ cursor = { invisible = true } })', show=False)           # no mouse pointer in the pictures
    time.sleep(4)
    vm.key('meta_l-ret'); time.sleep(9)                        # kitty: the system summary appears by itself
    snap(d, 'desktop-terminal')
    vm.key('meta_l-q'); time.sleep(2.5)
    vm.key('meta_l-spc'); time.sleep(3)                         # the launcher
    snap(d, 'launcher')
    vm.key('esc'); time.sleep(1.5)
    for page in ('appearance', 'privacy'):
        d.user('privos-shell settings ' + page, show=False)
        time.sleep(3.5)
        snap(d, 'settings-' + page)
        d.user('privos-shell settings', show=False)             # the same call again closes the window
        time.sleep(2)
    print('privos-check:\n' + d.run('privos-check 2>&1 | head -n 60', 90, show=False), flush=True)
    vm.key('meta_l-ret'); time.sleep(8)                         # two terminals side by side: htop on the right, the system check on the left
    vm.key('meta_l-ret'); time.sleep(8)                         # the new window opens to the right and gets the focus
    vm.type('htop'); vm.key('ret'); time.sleep(4)
    vm.key('meta_l-left'); time.sleep(1.5)                      # back to the left window (the keys are typed with real key presses: no ";" here)
    vm.type('clear'); vm.key('ret'); time.sleep(1.5)
    vm.type('privos-check'); vm.key('ret'); time.sleep(12)
    snap(d, 'desktop-tiled')
    vm.key('meta_l-q'); time.sleep(2); vm.key('meta_l-q'); time.sleep(2.5)         # closes the focused window, twice: htop is closed with its window
    d.user('privos-shell lock', show=False)
    time.sleep(4)
    snap(d, 'lock')


try:
    session('desktop', desktop)
finally:
    print('sitepics: %d problem(s)' % len(problems))
    for p in problems:
        print('  - ' + p)
sys.exit(1 if problems else 0)
