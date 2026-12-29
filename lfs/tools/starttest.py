#!/usr/bin/env python3
"""The PrivOS start screen with real key presses (QEMU, real boot path BIOS -> GRUB -> kernel), on a disposable copy of
an image: loading screen, first-start setup (passwords), the cards (Desktop, Terminal, Gateway, Private, Install), the
hand-over to each of them, what each leaves behind, fallbacks.
Every screen is compared pixel by pixel with the same scene rendered on the host from branding/ui (what the VM
shows must be what the code draws). Screenshots go to OUTDIR; the first failure shows up there.

    python3 -u -I tools/starttest.py IMAGE OUTDIR            # IMAGE = a throw-away copy (cp --reflink=always). The ISO works, too: as a stick that could
                                                             # be written to. After a restart nothing may be left, and not a byte of the stick may be another one

Hermetic: the VM's network is QEMU "restrict=on" (no contact with the outside, Tor cannot bootstrap).
At the end the whole disk image is searched for a marker that was only ever written inside a Private session (it must
not be there) and for a control marker written to the normal disk (it must be there: proves the search works)."""
import hashlib, os, re, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vmdrive import VM
UIDIR = os.path.normpath(os.path.join(HERE, '..', 'branding', 'ui'))
BRAND = os.path.normpath(os.path.join(HERE, '..', 'branding'))
sys.path.insert(0, UIDIR)
import fbui
fbui.DATA = os.path.join(UIDIR, 'data')
import start
from PIL import Image, ImageChops, ImageDraw, ImageStat

IMG, OUT = sys.argv[1], sys.argv[2]
ISO = IMG.endswith('.iso')
PW = 'privos-test-only-1'
W, H = 1280, 800
results = []

font = fbui.Font()
fake = fbui.FakeFB(W, H, font)
ui = start.UI(fake, None, 'en')
ui.can_install = True        # the dev images are installation media too: marker /etc/privos/live, installer, install_ui.py


def ok(name, cond, extra=''):
    results.append((name, bool(cond)))
    print(('PASS  ' if cond else 'FAIL  ') + name + ('   ' + str(extra) if extra else ''), flush=True)
    return bool(cond)


def render(scene, setup=None):
    if setup:
        setup(scene)
    scene.draw()
    return fake.image()


def differs(got, exp, ignore=()):
    d = ImageChops.difference(got, exp).convert('L').point(lambda v: 255 if v > 8 else 0)
    dr = ImageDraw.Draw(d)
    for r in ignore:
        dr.rectangle(r, fill=0)
    return d.getbbox()


def look(vm, name, exp, ignore=(), tries=8, wait=0.7):
    """Screenshots until the screen equals exp (outside the ignored rectangles). -> True / False"""
    bbox = None
    for _ in range(tries):
        time.sleep(wait)
        got = Image.open(vm.shot(name)).convert('RGB')
        bbox = differs(got, exp, ignore)
        if bbox is None:
            return True
    print('      (%s differs in %s)' % (name, bbox), flush=True)
    exp.save(os.path.join(OUT, name + '-expected.png'))
    return False


def pw_page(acct, v0='', v1='', focus=0, error=''):
    def setup(p):
        p.f[0].value, p.f[1].value, p.focus, p.error = v0, v1, focus, error
    return render(start.PasswordPage(ui, acct), setup)


def menu(sel, mode='standalone'):
    def setup(m):
        m.sel, m.mode = sel, mode
        m.refresh_state = lambda: None
        m.tor_at = time.time() + 1e6
    return render(start.Menu(ui, sel), setup)


def auth_page(value='', error=False):
    def setup(a):
        a.field.value = value
        a.error = error
    return render(start.Auth(ui, ui.T('auth_title'), ui.T('auth_sub')), setup)


STATUS = (0, H - 44, W, H)                  # the Tor status line of the menu changes
sp = start.Splash(ui)
BAR = (sp.cx - sp.bw // 2 - 4, sp.by - 4, sp.cx + sp.bw // 2 + 4, sp.by + sp.bh + 4)


def serial_login(vm, user):
    vm.buf = ''
    vm.send('\r')
    vm.expect(r'privos login:', 20)
    vm.buf = ''
    vm.send(user + '\r')
    vm.expect(r'Password:', 15)
    vm.buf = ''
    vm.send(PW + '\r')
    return vm.expect(r'%s@privos:' % user, 20)


def tty1_procs(vm):
    return vm.sh("ps -t tty1 -o user=,comm= | tr '\\n' ';'; echo")


def wait_session(vm, user, secs=70):
    """Hyprland and the shell run as `user`? -> seconds it took, or None"""
    t1 = time.time()
    while time.time() - t1 < secs:
        out = vm.sh("pgrep -u %s -x Hyprland >/dev/null && pgrep -u %s -x quickshell >/dev/null && echo UP || echo down" % (user, user), 15)
        if 'UP' in out:
            return time.time() - t1
        time.sleep(2)
    return None


def memline(vm, label, user):
    """Print how much RAM the VM and the shell use (information for the README, not a check)."""
    out = vm.sh("free -m | sed -n 2p | tr -s ' '; for n in quickshell Hyprland; do pid=$(pgrep -u %s -n $n); "
                "echo $n Pss $(grep -E '^Pss:' /proc/$pid/smaps_rollup | tr -s ' '); done" % user)
    print('      memory (%s): %s' % (label, ' | '.join(l.strip() for l in out.strip().splitlines())), flush=True)


def wallpaper_ok(vm, name, kind, tries=6):
    """The bottom band of the screen (nothing but wallpaper there) has the colour of the wallpaper `kind` ('' | 'gateway-' | 'private-')."""
    box = (0, 730, W, 790)
    im = Image.open(os.path.join(BRAND, 'wallpaper-%s2560x1440.png' % kind)).convert('RGB')
    s = max(W / im.width, H / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    l, t = (im.width - W) // 2, (im.height - H) // 2
    want = ImageStat.Stat(im.crop((l, t, l + W, t + H)).crop(box)).mean
    for _ in range(tries):
        time.sleep(2)
        got = ImageStat.Stat(Image.open(vm.shot(name)).convert('RGB').crop(box)).mean
        if all(abs(a - b) <= 12 for a, b in zip(got, want)):
            return True
    print('      wallpaper band: screen %s, expected %s' % ([round(v) for v in got], [round(v) for v in want]), flush=True)
    return False


def scan_image(path, pats):
    """How often does each byte string occur anywhere in the disk image? (64 MiB at a time)"""
    keep = max(len(p) for p in pats) - 1
    counts = {p: 0 for p in pats}
    tail = b''
    with open(path, 'rb', buffering=0) as f:
        while True:
            chunk = f.read(64 << 20)
            if not chunk:
                break
            data = tail + chunk
            for p in pats:
                counts[p] += data.count(p)
            tail = data[-keep:]
    return counts


def checksum(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


# the marker only ever written inside the Private session, and a control marker that goes to the disk. Built in the VM from
# two halves so that the command line itself (typed on the console) never contains the whole marker.
SECRET = b'PRIVOS' + b'GUESTDATA' + b'7731'
CONTROL = b'PRIVOS' + b'ROOTDATA' + b'4417'

# the firewall: does it drop what no rule lets out, and how many apps have the VPN instead of Tor?
RULES = "nft list chain inet privos output | grep -c 'policy drop'; nft list set inet privos app_vpn | grep -c elements"
NIC = ['-nic', 'user,model=virtio-net-pci,restrict=on']
WELCOME = render(start.Welcome(ui, b_key='welcome_iso' if ISO else 'welcome_b', installer=True))
vm = VM(IMG, OUT, mem='2G', cpus=2, direct=False, vga='std', nics=NIC, bus='usb' if ISO else 'virtio')
if ISO:
    before = checksum(IMG)
try:
    # ---------------------------------------------------------------- loading screen, first-start setup
    vm.start()
    t0 = time.time()
    seen = False
    while time.time() - t0 < 40:
        vm._read(0.3)
        got = Image.open(vm.shot('splash')).convert('RGB')
        if differs(got, render(start.Splash(ui)), [BAR]) is None:
            seen = True
            break
        if differs(got, WELCOME) is None:
            break
    ok('loading screen shows up (logo, bar, text)', seen, 'after %.1f s' % (time.time() - t0))
    ok('loading screen ends by itself, the setup starts (welcome page, pixel-identical)', look(vm, 'welcome', WELCOME, tries=40, wait=1.0))
    vm.key('ret')
    ok('root password page', look(vm, 'pw-root', pw_page('root')))
    vm.type('abc', fast=True)
    ok('typing: three dots, meter weak', look(vm, 'pw-root-typing', pw_page('root', 'abc')))
    vm.key('ret')
    ok('too short: message, stays in the first field', look(vm, 'pw-root-short', pw_page('root', 'abc', '', 0, 'short')))
    vm.key('ctrl-u')
    vm.type(PW, fast=True)
    ok('typing the real password: strength meter', look(vm, 'pw-root-typed', pw_page('root', PW)))
    vm.key('ret')
    ok('second field focused', look(vm, 'pw-root-second', pw_page('root', PW, '', 1)))
    vm.type(PW + 'x', fast=True)
    vm.key('ret')
    ok('mismatch: message, second field cleared', look(vm, 'pw-root-mismatch', pw_page('root', PW, '', 1, 'mismatch')))
    vm.type(PW, fast=True)
    vm.key('ret')
    ok('user password page', look(vm, 'pw-user', pw_page('user'), tries=12))
    vm.type(PW, fast=True); vm.key('ret'); time.sleep(0.5)
    vm.type(PW, fast=True); vm.key('ret')
    ok('setup finished page', look(vm, 'done', render(start.Welcome(ui, 'done', 'done_a', '')), tries=12))
    vm.key('ret')

    # ---------------------------------------------------------------- the four cards
    ok('menu, Desktop selected', look(vm, 'menu-0', menu(0), [STATUS], tries=12))
    vm.key('right')
    ok('Right: Terminal selected', look(vm, 'menu-1', menu(1), [STATUS]))
    vm.key('right')
    ok('Right: Gateway selected', look(vm, 'menu-2', menu(2), [STATUS]))
    vm.key('right')
    ok('Right: Private selected (fourth card)', look(vm, 'menu-3', menu(3), [STATUS]))
    vm.key('right')
    ok('Right: Install selected (fifth card)', look(vm, 'menu-4', menu(4), [STATUS]))
    vm.key('right')
    ok('Right again wraps around to Desktop', look(vm, 'menu-0b', menu(0), [STATUS]))
    vm.key('left')
    ok('Left wraps around to Install', look(vm, 'menu-4b', menu(4), [STATUS]))
    vm.key('i')
    ok('I selects Install', look(vm, 'menu-i', menu(4), [STATUS]))
    vm.key('g')
    ok('G selects Gateway', look(vm, 'menu-g', menu(2), [STATUS]))
    vm.key('1')
    ok('1 selects Desktop', look(vm, 'menu-k1', menu(0), [STATUS]))
    vm.key('v')
    ok('V selects Private', look(vm, 'menu-v', menu(3), [STATUS]))
    vm.key('t')
    ok('T selects Terminal', look(vm, 'menu-t', menu(1), [STATUS]))

    # ---------------------------------------------------------------- the passwords really are set
    ok('serial login with the password chosen on the screen', serial_login(vm, 'root'))
    out = vm.sh("passwd -S root; passwd -S user; passwd -S guest; echo role=$(cat /run/privos/role 2>/dev/null) mode=$(cat /run/privos/mode)")
    print(out, flush=True)
    ok('root and user have a password now, guest has none and cannot log in', 'root P ' in out and 'user P ' in out and 'guest L ' in out)
    ok('no role is chosen yet, standalone mode', 'role= mode=standalone' in out)
    out = vm.sh("systemctl is-active getty@tty1; cat /proc/$(systemctl show -p MainPID --value getty@tty1)/comm; ls /run/privos | tr '\\n' ' '")
    print(out, flush=True)
    ok('tty1 is run by the start screen', 'active' in out and 'python3' in out)
    # control marker on the normal disk (the final search of the image must find it)
    vm.sh("printf '%s%s\\n' PRIVOS ROOTDATA4417 > /root/control.txt; sync")

    # ---------------------------------------------------------------- restart / power off questions
    vm.key('r')
    ok('R asks: restart?', look(vm, 'ask-restart', render(start.Ask(ui, ui.T('ask_restart')))))
    vm.key('esc')
    ok('Esc: back to the menu', look(vm, 'menu-after-ask', menu(1), [STATUS]))

    # ---------------------------------------------------------------- Terminal -> text login on tty1
    vm.key('ret')
    time.sleep(2.5)
    procs = tty1_procs(vm)
    print(procs, flush=True)
    ok('Terminal: agetty runs on tty1 (text login)', 'agetty' in procs and 'python3' not in procs)
    got = Image.open(vm.shot('terminal')).convert('RGB')
    ok('Terminal: the screen is the text console, not the menu', differs(got, menu(1), [STATUS]) is not None)
    vm.type('root'); vm.key('ret'); time.sleep(1.5)
    vm.type(PW, fast=True); vm.key('ret'); time.sleep(3)
    procs = tty1_procs(vm)
    print(procs, flush=True)
    ok('Terminal: logging in on tty1 works (a root shell runs there)', 'root     bash' in procs or 'root     -bash' in procs)
    vm.type('exit'); vm.key('ret')
    ok('leaving the shell returns to the start screen (preselects Terminal)', look(vm, 'menu-back', menu(1), [STATUS], tries=12))

    # ---------------------------------------------------------------- Desktop: password, session, back to the menu
    vm.key('d')
    vm.key('ret')
    ok('Desktop asks for the password of user', look(vm, 'auth', auth_page()))
    vm.type('wrong-pw', fast=True)
    ok('password dots', look(vm, 'auth-typing', auth_page('wrong-pw')))
    vm.key('ret')
    ok('wrong password: message, field cleared', look(vm, 'auth-wrong', auth_page('', True), tries=10))
    vm.key('esc')
    ok('Esc: back to the menu', look(vm, 'menu-after-auth', menu(0), [STATUS]))
    vm.key('ret')
    time.sleep(1.5)
    vm.type(PW, fast=True)
    vm.key('ret')
    took = wait_session(vm, 'user')
    ok('Desktop: Hyprland and the shell run as user', took is not None, 'after %.0f s' % (took or 0))
    procs = tty1_procs(vm)
    print(procs, flush=True)
    # (privos-desktop waits there; whoever belongs to the console could read what is typed in every window: privos-session.c)
    ok('the start screen has started it on tty1, but nothing of the desktop belongs to that console', took is not None and 'user     privos-desktop' in procs and 'Hyprland' not in procs and 'dbus' not in procs, procs)
    ok('Desktop: the purple wallpaper', wallpaper_ok(vm, 'desktop', ''))
    memline(vm, 'Desktop', 'user')
    out = vm.sh('cat /run/privos/role; ' + RULES)
    ok('role is now desktop, and the firewall drops what is not Tor', out.split()[:3] == ['desktop', '1', '0'], out.replace('\n', ' '))
    vm.sh("pkill -TERM -u user -x Hyprland; sleep 3; echo ended")
    ok('after the session ends the menu is back (Desktop selected)', look(vm, 'menu-after-desktop', menu(0), [STATUS], tries=20, wait=1.0))
    vm.key('g')
    ok('Gateway can be chosen after a Desktop session, without a restart', look(vm, 'menu-gw-desktop', menu(2), [STATUS]))

    # ---------------------------------------------------------------- Private: no password, RAM only, erased afterwards
    vm.key('v')
    ok('V: so can Private', look(vm, 'menu-private', menu(3), [STATUS]))
    vm.key('ret')
    took = wait_session(vm, 'guest')
    ok('Private: Hyprland and the shell run as guest, without any password', took is not None, 'after %.0f s' % (took or 0))
    ok('Private: the pink wallpaper', wallpaper_ok(vm, 'private-desktop', 'private-'))
    memline(vm, 'Private', 'guest')
    out = vm.sh("findmnt -no FSTYPE /home/guest; findmnt -no FSTYPE /var/tmp; findmnt -no FSTYPE /var/log/wtmp; stat -c %U:%a /home/guest; "
                "cat /run/privos/role; ls /run/user; " + RULES)
    print(out, flush=True)
    lines = out.split()
    ok('Private: /home/guest, /var/tmp and the login records live in RAM (tmpfs)', lines[:3] == ['tmpfs', 'tmpfs', 'tmpfs'], ' '.join(lines[:3]))
    ok('Private: the home is private to the guest (0700)', lines[3:5] == ['guest:700', 'desktop'], ' '.join(lines[3:5]))
    ok('Private: the firewall drops what is not Tor, and no app has the VPN', lines[-2:] == ['1', '0'], ' '.join(lines))
    # what the guest does in there (done as the guest, from the root console)
    vm.sh("su -s /bin/sh guest -c 'cd /home/guest && mkdir -p Documents .cache/x && printf \"%s%s\\n\" PRIVOS GUESTDATA7731 > Documents/note.txt "
          "&& cp Documents/note.txt .cache/x/copy && printf \"%s%s\\n\" PRIVOS GUESTDATA7731 > /var/tmp/vt.txt && printf \"%s%s\\n\" PRIVOS GUESTDATA7731 > /tmp/t.txt'")
    out = vm.sh("ls /home/guest/Documents /var/tmp /tmp | tr '\\n' ' '; echo; find / -xdev -user guest 2>/dev/null | head -3")
    ok('Private: the guest could write its files', 'note.txt' in out and 'vt.txt' in out and 't.txt' in out, out.strip().replace('\n', ' | '))
    out = vm.sh("df -P /home/guest | tail -1 | tr -s ' ' | cut -d' ' -f2; wc -c < /run/privos/private-active")
    print('guest home size (1K blocks) / marker bytes:', out.replace('\n', ' '), flush=True)
    vm.sh("pkill -TERM -u guest -x Hyprland; sleep 3; echo ended")
    ok('after the Private session the menu is back, Private still selected',
       look(vm, 'menu-after-private', menu(3), [STATUS], tries=20, wait=1.0))
    out = vm.sh("findmnt -n /home/guest >/dev/null && echo HOME-MOUNTED || echo home-free; findmnt -n /var/tmp >/dev/null && echo VT-MOUNTED || echo vt-disk; "
                "findmnt -n /var/log/wtmp >/dev/null && echo WTMP-MOUNTED || echo wtmp-disk; "
                "echo files=$(ls -A /home/guest | wc -l) procs=$(pgrep -u guest | wc -l) run=$(ls /run/user | tr '\\n' ,) "
                "tmp=$(ls /tmp /var/tmp | grep -c -e t.txt -e vt.txt) marker=$(ls /run/privos | grep -c -e private-active -e priv-)")
    print(out, flush=True)
    ok('after Private: everything is unmounted, the home directory on the disk is empty', 'home-free' in out and 'vt-disk' in out and 'wtmp-disk' in out and 'files=0' in out, out.replace('\n', ' '))
    ok('after Private: no process of the guest is left, no runtime directory, no files in /tmp, /var/tmp, no marker',
       'procs=0' in out and 'run=1000,' in out and '1001' not in out and ' tmp=0' in out and 'marker=0' in out)
    out = vm.sh("echo disk=$(cat /var/lib/privos/start-last) ram=$(cat /run/privos/start-last)")
    print(out, flush=True)
    ok('the disk does not even remember that Private was chosen (only RAM does)', 'disk=desktop ram=private' in out, out.strip())
    out = vm.sh("echo wtmp=$(grep -c guest /var/log/wtmp) lastlog-empty=$(python3 -c \"f=open('/var/log/lastlog','rb'); f.seek(1001*292); d=f.read(292); print(int(d.count(b'\\\\0')==len(d)))\")")
    print(out, flush=True)
    ok('no login record of the guest on the disk (wtmp, lastlog)', 'wtmp=0 lastlog-empty=1' in out, out.strip())

    # ---------------------------------------------------------------- Restart through the menu
    vm.buf = ''
    vm.key('r')
    vm.key('ret')
    ok('restart question confirmed: the VM reboots', vm.expect(r'privos login:', 120))
    vm.buf = ''
    if ISO:
        ok('after the reboot nothing is left: the setup starts again', look(vm, 'welcome-reboot', WELCOME, tries=40, wait=1.0))
        vm.key('ret')
        for page in ('root', 'user'):
            ok('... and asks for the password of %s' % page, look(vm, 'pw-again-' + page, pw_page(page), tries=12))
            for _ in range(2):
                vm.type(PW, fast=True)
                vm.key('ret')
                time.sleep(0.5)
        ok('... and is finished', look(vm, 'done-again', render(start.Welcome(ui, 'done', 'done_a', '')), tries=12))
        vm.key('ret')
    ok('after the reboot the loading screen is shown again, then the menu%s, Desktop preselected' % (' after the setup' if ISO else ' directly (no setup)'),
       look(vm, 'menu-reboot', menu(0), [STATUS], tries=40, wait=1.0))

    # ---------------------------------------------------------------- Gateway
    ok('serial login after the reboot', serial_login(vm, 'root'))
    out = vm.sh("systemctl show -p Result privos-private-cleanup.service | tr '\\n' ' '; findmnt -n /home/guest >/dev/null && echo MOUNTED || echo home-free")
    ok('the boot-time cleanup of the guest account ran (and nothing of it is mounted)', 'Result=success' in out and 'home-free' in out, out.strip())
    vm.key('g')
    ok('Gateway can be selected', look(vm, 'menu-gw', menu(2), [STATUS]))
    vm.key('ret')
    if not ISO:                                                                       # (from the ISO it was chosen a moment ago: then nobody is asked)
        ok('Gateway asks for the password of user, too', look(vm, 'auth-gw', auth_page()))
        vm.type(PW, fast=True)
        vm.key('ret')
    took = wait_session(vm, 'user', 90)
    ok('Gateway: Hyprland and the shell run as user', took is not None, 'after %.0f s' % (took or 0))
    ok('Gateway: the teal wallpaper', wallpaper_ok(vm, 'gateway-desktop', 'gateway-'))
    memline(vm, 'Gateway', 'user')
    out = vm.sh('cat /run/privos/role; ' + RULES)
    print(out, flush=True)
    ok('role is gateway, and the firewall is the same one', out.split()[:3] == ['gateway', '1', '0'], out.replace('\n', ' '))
    vm.sh("pkill -TERM -u user -x Hyprland; sleep 3; echo ended")
    ok('after the Gateway session: the menu with Gateway selected', look(vm, 'menu-after-gateway', menu(2), [STATUS], tries=20, wait=1.0))
    vm.key('d')
    ok('Desktop can be chosen after a Gateway session, without a restart', look(vm, 'menu-d-gateway', menu(0), [STATUS]))
    vm.key('ret')
    time.sleep(1.5)
    vm.type(PW, fast=True)
    vm.key('ret')
    took = wait_session(vm, 'user', 90)
    out = vm.sh('cat /run/privos/role; ' + RULES)
    ok('... and it is the Desktop then', took is not None and wallpaper_ok(vm, 'desktop-again', '') and out.split()[:3] == ['desktop', '1', '0'], out.replace('\n', ' '))
    vm.sh('systemctl restart getty@tty1; echo gone')
    out = vm.sh('for i in $(seq 20); do pgrep -u user -x "Hyprland|quickshell|dbus-daemon" > /dev/null || break; sleep .5; done; ps -u user -o comm= | tr "\\n" " "; echo')
    ok('the console is taken away from a desktop: it ends, and the menu is back', not re.search('Hyprland|quickshell|dbus|pipewire', out) and look(vm, 'menu-after-desktop-again', menu(0), [STATUS], tries=20, wait=1.0), out)

    # ---------------------------------------------------------------- Fallbacks
    ok('serial login again', serial_login(vm, 'root'))
    vm.sh("cp /usr/lib/privos/ui/start.py /root/start.py.good; echo 'this is not python(' >> /usr/lib/privos/ui/start.py; rm -rf /usr/lib/privos/ui/__pycache__; "
          "rm -f /run/privos/start-tries; systemctl restart getty@tty1; sleep 8; echo done")
    procs = tty1_procs(vm)
    print(procs, flush=True)
    ok('broken start screen code: after three tries the plain text login takes over', 'agetty' in procs)
    vm.sh("cp /root/start.py.good /usr/lib/privos/ui/start.py; rm -rf /usr/lib/privos/ui/__pycache__; systemctl restart getty@tty1; sleep 3; echo fixed")
    ok('fixed code: menu again (Desktop preselected, it was the last one)', look(vm, 'menu-fixed', menu(0), [STATUS], tries=12))

    # ---------------------------------------------------------------- switched off while the desktop is there
    vm.key('ret')
    time.sleep(1.5)
    vm.type(PW, fast=True)
    vm.key('ret')
    took = wait_session(vm, 'user', 90)
    time.sleep(5)
    t = time.time()
    vm.send('systemctl poweroff\r')
    while vm.p.poll() is None and time.time() - t < 120:
        time.sleep(.2)
    ok('switched off from the desktop: that takes a few seconds', took is not None and vm.p.poll() is not None and time.time() - t < 25, '%.1f s' % (time.time() - t))
finally:
    try:
        vm.close()
    except Exception:
        pass

# ---------------------------------------------------------------- what is on the disk afterwards
t = time.time()
found = scan_image(IMG, [SECRET, CONTROL])
print('disk image searched in %.0f s: guest marker %d x, control marker %d x' % (time.time() - t, found[SECRET], found[CONTROL]), flush=True)
ok('the disk image contains nothing of what was written inside the Private session', found[SECRET] == 0)
if ISO:
    ok('nor anything else: the stick is the same as before, byte by byte', found[CONTROL] == 0 and checksum(IMG) == before)
else:
    ok('(control) the marker written to the normal disk IS found, so the search works', found[CONTROL] >= 1)

bad = [n for n, c in results if not c]
print('\n%d checks, %d failed%s' % (len(results), len(bad), (': ' + '; '.join(bad)) if bad else ''))
sys.exit(1 if bad else 0)
