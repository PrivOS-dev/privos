#!/usr/bin/env python3
"""Apps window test: boots a PrivOS TEST image (never the real privos.img!), starts the desktop, builds a signed Flatpak repository
inside the VM (the one of tools/flatpaktest.py, served on 127.0.0.1; the QEMU network is `restrict=on`, nothing leaves the machine) and
drives the REAL Apps window with its REAL helper: keys, the mouse and pictures.

    python3 -u -I tools/appsuitest.py IMAGE OUTDIR [--script "STEP; STEP; ..."] [--shell DIR] [--helper DIR] [--lang de] [--slow SECONDS] [--pre SCRIPT]

  --script   what to do (below). The default is the whole tour: search, an app's page, install, the queue, the installed list,
             the launcher entry, the permission switches, updates.
  --shell    use the QML files of DIR (lfs/branding/shell) instead of the installed shell; --helper: the Python files of DIR
             (lfs/branding/flatpak/privos_flatpak) instead of the installed ones. For trying a change without building an image;
             the result of a run for a release must come without both.
  --slow     the repository server waits this many seconds per object (a download you can watch), default 0.
  --real     no repository of our own and a network that is NOT cut off: the window talks to the real Flathub, through the real Tor network,
             over your line. It downloads what the steps ask for (hundreds of MB for one app). IMAGE must be a copy you throw away.
  --follow   FILE: after the script, do the steps that are appended to FILE, line by line, until a line says "quit" (for driving it by hand)
STEPS, separated by ;   wait N | shot NAME | open [PAGE] | app ID (the page of an app) | launcher | type TEXT | key KEY (a QEMU key name: ret, esc, meta_l-spc) |
                        click X Y | sh COMMAND (as the user, with the session environment) | expect TEXT / reject TEXT (in / not in the output of the last sh) |
                        root COMMAND | serve SECONDS (restart the repository server) | v2 (publish version 2 of the test app)
The pictures are OUTDIR/NAME.png. The exit code is the number of failed `expect`s.
"""
import os, re, sys, tarfile, time, base64
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdrive import VM
import flatpaktest as ft          # the test app, the repository builder and the payload drive

args = sys.argv[1:]


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


IMG, OUT = args[0], args[1]
real, follow = '--real' in args, opt('--follow')
shell_dir, helper_dir, lang, slow, pre = opt('--shell'), opt('--helper'), opt('--lang'), opt('--slow', '0'), opt('--pre')
PW = 'privos-test-only-1'
QS = '/tmp/shell' if shell_dir else '/usr/share/privos/shell'

# The whole tour, for a window 1060 x 700 at (110, 70) on a 1280 x 800 screen; the clicks are in screen pixels (English texts).
TOUR = '; '.join([
    # the real key (hyprland.lua: bind and window rule); `open discover` only makes sure when the key did not work (the picture 09 says)
    'wait 3', 'key meta_l-a', 'wait 6', 'shot 09-key-super-a', 'open discover', 'wait 2', 'shot 10-discover',
    # search, the page of an app, install with a progress bar, then it is installed
    'type big test', 'wait 3', 'shot 11-search', 'click 700 202', 'wait 14', 'shot 12-app-page',
    'click 399 235', 'wait 4', 'shot 13-installing',
    # `open` without a page toggles: the window closes, the download goes on, and a notification says when it is done
    'open', 'wait 9', 'shot 14a-window-closed', 'wait 9', 'shot 14b-notification', 'wait 6',
    'sh flatpak list --user --columns=application', 'expect org.privos.FlatpakBig',
    'sh ls ~/.local/share/flatpak/exports/share/applications', 'expect org.privos.FlatpakBig.desktop',
    'sh ls ~/.local/share/flatpak/exports/share/icons/hicolor', 'expect index.theme', 'reject icon-theme.cache',
    'app org.privos.FlatpakBig', 'wait 5', 'shot 14-installed',
    'open installed', 'wait 3', 'shot 15-installed-list', 'open downloads', 'wait 3', 'shot 16-downloads',
    # a permission that was added outside the window shows up as "added by you"
    'sh flatpak override --user --share=network org.privos.FlatpakBig', 'app org.privos.FlatpakBig', 'wait 5', 'shot 17-switches',
    # an app that asks for the whole home folder: the second question before it installs
    'open discover', 'wait 2', 'click 700 143', 'key ctrl-a', 'type risky', 'wait 3', 'click 700 202', 'wait 12', 'shot 20-risky-page',
    'click 399 235', 'wait 2', 'shot 21-confirm', 'click 435 335', 'wait 10', 'shot 22-risky-installed',
    'sh flatpak list --user --columns=application', 'expect org.privos.FlatpakRisky',
    # updates: install the small app, publish version 2, check, update
    'app org.privos.FlatpakTest', 'wait 6', 'click 399 235', 'wait 14', 'sh flatpak list --user --columns=application', 'expect org.privos.FlatpakTest',
    'sh flatpak remote-ls --user --updates --columns=application', 'reject org.privos.FlatpakTest',
    'v2', 'open updates', 'wait 3', 'shot 30-updates', 'click 435 143', 'wait 20', 'shot 31-updates-found',
    'click 600 143', 'wait 25', 'shot 32-updated', 'sh flatpak remote-ls --user --updates --columns=application', 'reject org.privos.FlatpakTest',
    # the launcher knows the installed apps
    'launcher', 'wait 2', 'type privos', 'wait 2', 'shot 40-launcher', 'key esc',
])

problems = []


def run(cmd, timeout=60, show=True):
    if show:
        print('$', cmd[:200])
    out = vm.sh(cmd, timeout=timeout)
    if show:
        print(out)
        print()
    return out


def put(path, data, mode='644'):
    b = base64.b64encode(data).decode()
    run('rm -f /tmp/put.b64', show=False)
    for i in range(0, len(b), 600):
        run("printf '%%s' '%s' >> /tmp/put.b64" % b[i:i + 600], show=False)
    run("base64 -d /tmp/put.b64 > '%s' && chmod %s '%s'" % (path, mode, path), show=False)


def user_script(name, text, show=True):
    put('/tmp/%s.sh' % name, ('. /tmp/qsenv\n' + text + '\n').encode(), '755')
    return run("su user -c 'sh /tmp/%s.sh'" % name, show=show)


def cursor():
    out = user_script('cursor', 'hyprctl cursorpos', show=False)
    m = re.search(r'^\s*(-?\d+),\s*(-?\d+)\s*$', out, re.M)
    return (int(m.group(1)), int(m.group(2))) if m else None


def move_to(x, y):
    for _ in range(60):
        c = cursor()
        if not c:
            print('cursor position unknown')
            return False
        dx, dy = x - c[0], y - c[1]
        if abs(dx) <= 3 and abs(dy) <= 3:
            return True
        vm.monitor('mouse_move %d %d' % (max(-60, min(60, dx)), max(-60, min(60, dy))))
    return False


def click(x, y):
    ok = move_to(x, y)
    vm.monitor('mouse_button 1')
    time.sleep(0.15)
    vm.monitor('mouse_button 0')
    time.sleep(1.0)
    print('click at', (x, y), 'ok' if ok else 'NOT REACHED')
    return ok


def step(line):
    line = line.strip()
    if not line:
        return
    cmd, _, rest = line.partition(' ')
    print('--- %s' % line, flush=True)
    if cmd == 'wait':
        time.sleep(float(rest))
    elif cmd == 'shot':
        print('picture:', vm.shot(rest))
    elif cmd == 'open':
        if shell_dir:
            user_script('open', 'quickshell -p %s ipc --any-display call apps %s' % (QS, ('open ' + rest) if rest else 'toggle'))
        else:
            user_script('open', 'privos-shell apps %s' % rest)
    elif cmd == 'app':
        if shell_dir:
            user_script('open', 'quickshell -p %s ipc --any-display call apps app %s' % (QS, rest))
        else:
            user_script('open', 'privos-shell apps app %s' % rest)
    elif cmd == 'launcher':
        if shell_dir:
            user_script('launcher', 'quickshell -p %s ipc --any-display call launcher toggle' % QS)
        else:
            user_script('launcher', 'privos-shell launcher')
    elif cmd == 'type':
        vm.type(rest)
    elif cmd == 'key':
        vm.key(rest)
    elif cmd == 'click':
        x, y = rest.split()
        click(int(x), int(y))
    elif cmd == 'sh':
        step.last = user_script('sh', rest)
    elif cmd == 'expect':
        ok = rest in getattr(step, 'last', '')
        print('CHECK %-70s %s' % (rest[:70], 'OK' if ok else 'FAILED'), flush=True)
        if not ok:
            problems.append(rest)
    elif cmd == 'reject':
        ok = rest not in getattr(step, 'last', '')
        print('CHECK not: %-66s %s' % (rest[:66], 'OK' if ok else 'FAILED'), flush=True)
        if not ok:
            problems.append('unexpected ' + rest)
    elif cmd == 'root':
        run(rest, timeout=120)
    elif cmd == 'serve':
        run('bash /root/p/fp.sh serveonly %s 2>&1 | tail -n 3' % rest, timeout=60)
    elif cmd == 'v2':
        run('bash /root/p/fp.sh publishv2 2>&1 | tail -n 3', timeout=120)
    else:
        print('unknown step', cmd)
        problems.append('unknown step ' + cmd)


os.makedirs(OUT, exist_ok=True)
if real:
    tarp = os.path.join(OUT, 'payload.tar')
    tarfile.open(tarp, 'w').close()
else:
    tarp = ft.build_payload(OUT)
with tarfile.open(tarp, 'a') as t:
    if shell_dir:
        t.add(shell_dir, arcname='shell')
    if helper_dir:
        t.add(helper_dir, arcname='helper', filter=lambda ti: None if '__pycache__' in ti.name else ti)
vm = VM(IMG, OUT, mem='3G' if real else '2G', cpus=2, direct=False, vga='std',
        nics=['-netdev', 'user,id=n0' + ('' if real else ',restrict=on'), '-device', 'virtio-net-pci,netdev=n0'], extra=ft.extra_drive(tarp, 'pl', 'payload'))
try:
    print('boot:', vm.boot())
    print('login:', vm.login_root(PW))
    run('echo "user:%s" | chpasswd' % PW, show=False)
    run('mkdir -p /root && tar -xf /dev/vdb -C /root && ls /root | tr "\\n" " "', 60)
    if helper_dir:
        run('cp /root/helper/*.py /usr/lib/privos/flatpak/privos_flatpak/ && echo helper-overlay-done')
    if lang:
        run("su - user -c 'privos-lang %s'" % lang)
    if real:
        run('for i in $(seq 90); do grep -q ready /run/privos-tor/state && break; sleep 1; done; cat /run/privos-tor/state', timeout=120)
    else:
        print(run('bash /root/p/fp.sh uirepo %s 2>&1 | tail -n 6' % slow, timeout=300, show=False))
    if pre:        # a shell script (a file of this computer) that runs as root in the VM before the desktop starts, to try a change without building an image
        put('/tmp/pre.sh', open(pre, 'rb').read(), '755')
        run('sh /tmp/pre.sh', timeout=60)
    run("openvt -s -c 2 -- sh -c 'su - user -c privos-desktop > /tmp/desktop.log 2>&1'; sleep 16; echo started")
    if shell_dir:
        qsrun = '''export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1
export HYPRLAND_INSTANCE_SIGNATURE=$(ls /run/user/1000/hypr | head -1)
export DBUS_SESSION_BUS_ADDRESS=$(tr '\\0' '\\n' < /proc/$(pgrep -u user -n Hyprland)/environ | sed -n 's/^DBUS_SESSION_BUS_ADDRESS=//p')
env | grep -E '^(DBUS_SESSION_BUS_ADDRESS|XDG_RUNTIME_DIR|WAYLAND_DISPLAY|HYPRLAND_INSTANCE_SIGNATURE)=' | sed "s/^/export /;s/=/='/;s/\\$/'/" > /tmp/qsenv
cd /home/user
exec quickshell -p %s > /tmp/qs.log 2>&1
''' % QS
        run('cp -a /root/shell /tmp/shell; chown -R user:user /tmp/shell; pkill -u user quickshell; sleep 1; echo killed')
        put('/tmp/qsrun.sh', qsrun.encode(), '755')
        run("su user -c 'nohup sh /tmp/qsrun.sh > /dev/null 2>&1 &'; sleep 9; chmod 644 /tmp/qsenv; wc -l /tmp/qsenv")
    else:
        run("pid=$(pgrep -u user -n quickshell); tr '\\0' '\\n' < /proc/$pid/environ | grep -E '^(DBUS_SESSION_BUS_ADDRESS|WAYLAND_DISPLAY|XDG_RUNTIME_DIR|HYPRLAND_INSTANCE_SIGNATURE|XDG_DATA_DIRS)=' | "
            "sed \"s/^/export /;s/=/='/;s/\\$/'/\" > /tmp/qsenv; chmod 644 /tmp/qsenv; wc -l /tmp/qsenv")
    run('pgrep -a quickshell | cut -c1-120; tail -n 5 /tmp/qs.log 2>/dev/null | cut -c1-200')
    for s in re.split(r'\s*;\s*', opt('--script', '' if follow else TOUR)):
        step(s)
    if follow:
        print('following', follow, flush=True)
        seen = 0
        while True:
            lines = open(follow).read().split('\n')[:-1] if os.path.exists(follow) else []
            if seen == len(lines):
                time.sleep(0.5)
                continue
            line, seen = lines[seen], seen + 1
            if line.strip() == 'quit':
                break
            for s in re.split(r'\s*;\s*', line):
                step(s)
            print('done %d' % seen, flush=True)
finally:
    vm.close()
print('\n%d failed' % len(problems), problems)
sys.exit(min(len(problems), 1))
