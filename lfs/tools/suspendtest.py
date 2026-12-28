#!/usr/bin/env python3
"""Sleep test: boots a PrivOS TEST image (never the real privos.img!) in QEMU with ACPI S3 switched on and checks what a laptop
user relies on: the computer really sleeps and wakes up, the screens are LOCKED before it sleeps (the picture that is left on the
screen while the machine is suspended must be the lock screen, not the desktop), the password unlocks it, and the paths into
sleep work: the power socket client (privos-power), the power menu of the bar, the idle timer of Settings > Power, and the lid
setting. QEMU wakes the guest with the monitor command system_wakeup.

    python3 -u -I tools/suspendtest.py IMAGE OUTDIR [--steps LIST] [--uefi]

  --uefi        UEFI firmware (OVMF) instead of the BIOS. Use it for the whole test: QEMU's default BIOS (SeaBIOS) puts a guest to
                sleep ONCE per start - a second sleep returns at once (seen with this very image: the same flow sleeps again with
                OVMF), so with the BIOS only the first sleep of a run is tried and the later ones are skipped.
  --steps LIST  comma separated: headless (root suspends without a desktop), config (the wiring: no Hyprland errors, service,
                tools on a computer without battery), basic (privos-power suspend as the user), again (a second cycle), menu (the
                power menu), lid, idle (the idle timer, about 2 minutes). Default: all of these.
Prints CHECK lines; the exit code is 1 when one failed. Screenshots (PNG) end up in OUTDIR."""
import json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdesk import Desk, PW
import theme

args = sys.argv[1:]


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


IMG, OUT = args[0], args[1]
steps = opt('--steps', 'headless,config,basic,again,menu,lid,idle').split(',')
os.makedirs(OUT, exist_ok=True)
kw = {'extra': ['-global', 'ICH9-LPC.disable_s3=0']}
if '--uefi' in args:
    kw.update(firmware='uefi', bootindex=False)
d = Desk(IMG, OUT, **kw)
problems = []
QS = 'quickshell -p /usr/share/privos/shell'


def say(t=''):
    print(t, flush=True)


def check(what, ok, extra=''):
    say('CHECK %-78s %s %s' % (what, 'OK' if ok else 'FAILED', extra))
    if not ok:
        problems.append(what)


def u(script, show=False, timeout=60):
    return d.user(script, show=show, timeout=timeout)


def root(cmd, timeout=60):
    return d.run(cmd, timeout=timeout, show=False)


def sock_ask(request):
    """talk to /run/privos/power.sock as the desktop user (the image has no netcat): request None = only connect, nothing is sent"""
    send = ''
    if request is not None:
        d.put('/tmp/req.txt', request)
        send = "s.sendall(open('/tmp/req.txt', 'rb').read())\n"
    d.put('/tmp/ask.py', "import socket\ns = socket.socket(socket.AF_UNIX)\ns.settimeout(8)\ns.connect('/run/privos/power.sock')\nprint('connected')\n" + send +
          "s.shutdown(socket.SHUT_WR)\ntry:\n    print(repr(s.recv(100)))\nexcept Exception as e:\n    print('no answer:', e)\n")
    return u('python3 -I /tmp/ask.py 2>&1', timeout=40).strip()


def alive():
    """does the serial console answer?  (after a wake-up the first prompt can take a moment)"""
    for _ in range(12):
        try:
            if 'ALIVE-42' in d.vm.sh('echo ALIVE-$((6*7))', timeout=10):
                return True
        except Exception:
            pass
        time.sleep(2)
    return False


def status_has(word, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if word in d.vm.monitor('info status', 0.5):
            return True
        time.sleep(1)
    return False


def start_detached(script_text, name):
    """start a script as root a few seconds from now, in the background: the console gets its prompt back before the machine sleeps"""
    d.put('/tmp/%s.sh' % name, script_text, '755')
    root("(sleep 3; sh /tmp/%s.sh > /tmp/%s.log 2>&1) > /dev/null 2>&1 &" % (name, name))


def locked():
    out = u('%s ipc call lock isLocked 2>&1' % QS).strip().splitlines()
    return (out[-1].strip() if out else '') == 'true'


def picture_distance(a, b):
    """mean difference (0..255) of two screenshots, grey and small"""
    from PIL import Image, ImageChops, ImageStat
    ia = Image.open(a).convert('L').resize((160, 100))
    ib = Image.open(b).convert('L').resize((160, 100))
    return ImageStat.Stat(ImageChops.difference(ia, ib)).mean[0]


def picture_brightness(a):
    from PIL import Image, ImageStat
    return ImageStat.Stat(Image.open(a).convert('L').resize((160, 100))).mean[0]


def journal_order():
    """-> (index of 'sleep lock finished' line, index of the kernel's 'PM: suspend entry' line) of the LAST sleep in this boot, or None"""
    out = root("journalctl -b -o short-monotonic --no-pager 2>/dev/null | grep -E 'privos-sleep-lock|privos-lock-all|Lock the screens|PM: suspend entry|"
               "PM: suspend exit|Performing sleep' | cut -c1-200; echo journal-end")
    lines = [l for l in out.splitlines() if re.match(r'^\[', l)]
    last_entry = max((i for i, l in enumerate(lines) if 'PM: suspend entry' in l), default=None)
    if last_entry is None:
        return lines, None, None
    before = [i for i, l in enumerate(lines[:last_entry]) if re.search(r'(Finished|Started) .*[Ll]ock the screens|privos-sleep-lock.service', l)]
    return lines, (before[-1] if before else None), last_entry


cycles_done = 0


def sleep_cycle(label, trigger, ref_lock=None, ref_desk=None, unlock=True):
    """trigger() puts the computer to sleep; the machine must report 'suspended', must show the LOCK screen while it sleeps, must wake
    up on system_wakeup, still be there afterwards (shell, Hyprland) and be unlocked with the password. -> True when all of that held"""
    global cycles_done
    if cycles_done and '--uefi' not in args:
        say('SKIP %s: with the BIOS (SeaBIOS) QEMU sleeps only once per start; run the test with --uefi to try more cycles' % label)
        return False
    trigger()
    cycles_done += 1
    went = status_has('suspended', 90)
    check('%s: the computer went to sleep (QEMU says suspended)' % label, went, d.vm.monitor('info status', 0.5).strip())
    if not went:
        return False
    time.sleep(1.5)
    pic = d.shot(label + '-while-asleep')
    if ref_lock and ref_desk:
        if picture_brightness(pic) < 6:
            say('NOTE %s: the emulated screen is black while the machine sleeps (QEMU switches the display off): the lock screen cannot be seen '
                'from outside; that the screens were locked is checked after the wake-up and in the journal' % label)
        else:
            dl, dd = picture_distance(pic, ref_lock), picture_distance(pic, ref_desk)
            check('%s: the screen shows the lock screen while the computer sleeps' % label, dl < dd, 'distance to lock %.1f, to desktop %.1f' % (dl, dd))
    time.sleep(1)
    res = d.vm.monitor('system_wakeup', 1.0)
    check('%s: system_wakeup accepted' % label, 'Unable' not in res, res.strip())
    check('%s: the machine answers after the wake-up' % label, alive())
    lines, svc, ent = journal_order()
    check('%s: the sleep-lock service finished BEFORE the kernel suspended' % label, svc is not None and ent is not None and svc < ent,
          '\n    ' + '\n    '.join(lines[-8:]))
    bad = root("journalctl -b --no-pager 2>/dev/null | grep -E 'did not lock|No running instances' | tail -n 3 | cut -c1-160; echo end")
    check('%s: privos-lock-all reached the shell (no "did not lock" in the journal)' % label, 'did not lock' not in bad and 'No running instances' not in bad, bad.strip())
    return True


def after_wake_desktop(label, ref_lock=None):
    time.sleep(3)
    check('%s: Hyprland and the shell are still running' % label,
          'UP' in root("pgrep -u user -x Hyprland >/dev/null && pgrep -u user -x quickshell >/dev/null && echo UP || echo down"))
    check('%s: the screen is locked after waking up' % label, locked())
    d.shot(label + '-after-wake')
    d.vm.type(PW)
    d.vm.key('ret')
    time.sleep(4)
    check('%s: the password unlocks it' % label, not locked())
    d.shot(label + '-unlocked')


try:
    say('== boot')
    check('boot and log in as root', d.boot())
    say(root('cat /sys/power/state; cat /sys/power/mem_sleep; uname -r'))
    can_s3 = 'mem' in root('cat /sys/power/state')
    check('the kernel offers real sleep (mem) in this machine', can_s3)

    # ---- no desktop: root suspends and wakes; there is nobody to lock
    if 'headless' in steps and can_s3:
        say('== headless')
        check('privos-lock-all --list prints nobody (no desktop yet)', root('privos-lock-all --list; echo end').strip() == 'end')
        check('the power socket is there', 'active' in root('systemctl is-active privos-power.socket'))
        sleep_cycle('headless', lambda: start_detached('privos-power suspend\n', 'susp'))
        root('journalctl -b --no-pager -u privos-sleep-lock.service | tail -n 6')
        check('no failed units after the sleep', 'failed' not in root('systemctl --failed --no-legend | cut -c1-80; echo end').replace('0 loaded', ''),
              root('systemctl --failed --no-legend | cut -c1-120'))

    say('== start the desktop')
    d.start_desktop()
    up = 'UP' in root("pgrep -u user -x Hyprland >/dev/null && pgrep -u user -x quickshell >/dev/null && echo UP || echo down")
    check('desktop is up', up)
    if not up:
        raise SystemExit(1)

    if 'config' in steps:
        say('== config')
        errs = u('hyprctl configerrors').strip()
        check('Hyprland has no configuration errors (the new keys XF86MonBrightness*, XF86KbdBrightness*, XF86Sleep)', errs == '' or 'no errors' in errs.lower(), errs[:300])
        check('the sleep-lock service is wired into sleep.target', 'privos-sleep-lock.service' in root('ls /etc/systemd/system/sleep.target.wants/'))
        check('privos-lock-all lists the desktop session', 'user (/run/user/1000)' in root('privos-lock-all --list'))
        rc = root('privos-battery; echo rc=$?').strip()
        check('privos-battery: no output and status 1 on a computer without battery', rc == 'rc=1', rc)
        out = u('privos-brightness 2>&1; echo rc=$?').strip()
        check('privos-brightness: says so on a computer without a backlight', 'rc=1' in out and 'no screen' in out, out)
        out = u('privos-power bogus 2>&1; echo rc=$?').strip()
        check('privos-power refuses an unknown command (status 2)', out.endswith('rc=2'), out)
        out = sock_ask(None)
        check('the desktop user can connect to the power socket (and sends nothing: no sleep now)', 'connected' in out, out)
        say(root('ls -l /run/privos/power.sock | cut -c1-60'))
        # a first look at the shell: no QML errors, then the Power page
        u('pkill -u user -x quickshell; sleep 1; echo killed')
        d.put('/tmp/qsrun.sh', b'. /tmp/qsenv\ncd /home/user\nexport QT_QUICK_BACKEND=software\nexec quickshell -p /usr/share/privos/shell > /tmp/qs.log 2>&1\n', '755')
        root("su user -c 'nohup sh /tmp/qsrun.sh >/dev/null 2>&1 &'; sleep 6; pgrep -u user -x quickshell | head -3")
        errs = root("grep -iE 'ERROR|TypeError|ReferenceError|Cannot read|Unable to assign|is not a type|is not defined|Binding loop' /tmp/qs.log | "
                    "grep -vc 'Relaying pam message'; true").strip().splitlines()[-1]
        check('the shell logs no QML errors', errs == '0', errs)
        u('privos-shell settings power')
        time.sleep(3)
        d.shot('settings-power')
        u('privos-shell settings')
        time.sleep(1.5)
        # the reference pictures: the desktop and the lock screen as they look in this VM
        d.shot('ref-desktop')
        u('privos-shell lock')
        time.sleep(3)
        d.shot('ref-lock')
        check('the lock screen answers isLocked', locked())
        d.vm.type(PW); d.vm.key('ret'); time.sleep(4)
        check('unlocked again', not locked())

    ref_desk = os.path.join(OUT, 'ref-desktop.png')
    ref_lock = os.path.join(OUT, 'ref-lock.png')
    if not (os.path.exists(ref_desk) and os.path.exists(ref_lock)):
        ref_desk = ref_lock = None

    def via_client():
        start_detached("su user -c '. /tmp/qsenv; privos-power suspend'\n", 'susp')

    if can_s3 and 'basic' in steps:
        say('== basic: privos-power suspend as the user')
        if sleep_cycle('basic', via_client, ref_lock, ref_desk):
            after_wake_desktop('basic')
    if can_s3 and 'again' in steps:
        say('== again: a second cycle')
        if sleep_cycle('again', via_client, ref_lock, ref_desk):
            after_wake_desktop('again')

    if can_s3 and 'menu' in steps:
        say('== menu: the power menu of the bar')
        def cursor():
            out = u('hyprctl cursorpos')
            m = re.search(r'^\s*(-?\d+),\s*(-?\d+)\s*$', out, re.M)
            return (int(m.group(1)), int(m.group(2))) if m else None
        ok = d.vm.click_at(theme.bar_items(d.shot('menu-bar'))[-1], 11, cursor)        # the last thing in the bar
        time.sleep(1.5)
        d.shot('menu-open')
        check('the power menu opened (pointer reached the icon)', ok)
        txt = u("%s ipc show 2>&1 | head -n 12" % QS)
        if sleep_cycle('menu', lambda: d.vm.key('u'), ref_lock, ref_desk):
            after_wake_desktop('menu')

    if 'lid' in steps:
        say('== lid')
        out = u('privos-power lid ignore 2>&1; echo rc=$?')
        time.sleep(1.5)
        conf = root('cat /etc/systemd/logind.conf.d/20-privos-lid.conf')
        check('lid ignore is written for logind', 'HandleLidSwitch=ignore' in conf and 'HandleLidSwitchExternalPower=ignore' in conf, conf)
        check('systemd-logind still runs', 'active' in root('systemctl is-active systemd-logind'))
        u('privos-power lid suspend 2>&1')
        time.sleep(1.5)
        conf = root('cat /etc/systemd/logind.conf.d/20-privos-lid.conf')
        check('lid suspend is written for logind', 'HandleLidSwitch=suspend' in conf, conf)
        check('systemd-logind still runs after the second change', 'active' in root('systemctl is-active systemd-logind'))
        answer = sock_ask('lid suspend; touch /tmp/pwned\n')
        time.sleep(1)
        conf = root('cat /etc/systemd/logind.conf.d/20-privos-lid.conf')
        check('a request with anything else in it is ignored (nothing was run, the setting is unchanged)',
              'HandleLidSwitch=suspend' in conf and 'No such file' in root('ls /tmp/pwned 2>&1'), (answer, conf))

    if can_s3 and 'idle' in steps and cycles_done and '--uefi' not in args:
        say('SKIP idle: with the BIOS (SeaBIOS) QEMU sleeps only once per start; run the test with --uefi')
    elif can_s3 and 'idle' in steps:
        say('== idle: the idle timer of Settings > Power (1 minute for the test)')
        u('mkdir -p ~/.config/privos; python3 - <<EOF\nimport json, os\np = os.path.expanduser("~/.config/privos/settings.json")\n'
          'try: s = json.load(open(p))\nexcept Exception: s = {}\ns["autosuspend"] = 1\njson.dump(s, open(p, "w"))\nEOF\ncat ~/.config/privos/settings.json')
        u('pkill -u user -x quickshell; sleep 1; echo killed')
        root("su user -c 'nohup sh /tmp/qsrun.sh >/dev/null 2>&1 &'; sleep 6; pgrep -u user -x quickshell | head -3")
        t0 = time.time()
        went = status_has('suspended', 200)
        check('the idle timer put the computer to sleep by itself', went, '%.0f s after the shell started' % (time.time() - t0))
        if went:
            time.sleep(1.5)
            pic = d.shot('idle-while-asleep')
            if ref_lock and ref_desk:
                dl, dd = picture_distance(pic, ref_lock), picture_distance(pic, ref_desk)
                check('idle: the screen shows the lock screen while the computer sleeps', dl < dd, 'distance to lock %.1f, to desktop %.1f' % (dl, dd))
            d.vm.monitor('system_wakeup', 1.0)
            check('idle: the machine answers after the wake-up', alive())
            after_wake_desktop('idle')
        u('python3 - <<EOF\nimport json, os\np = os.path.expanduser("~/.config/privos/settings.json")\ns = json.load(open(p))\ns["autosuspend"] = 0\njson.dump(s, open(p, "w"))\nEOF\ncat ~/.config/privos/settings.json')

    say('== final state')
    root('systemctl --failed --no-legend | cut -c1-120; journalctl -b -p warning --no-pager 2>/dev/null | grep -iE "privos|sleep|suspend|lock" | tail -n 12 | cut -c1-200; echo end')
except SystemExit:
    pass
except Exception as e:
    import traceback
    traceback.print_exc()
    problems.append('exception: %s' % e)
finally:
    d.close()

say()
say('suspendtest: %d problem(s)' % len(problems))
for p in problems:
    say('  - ' + p)
sys.exit(1 if problems else 0)
