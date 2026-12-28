#!/usr/bin/env python3
"""Shell test: boots a PrivOS TEST image (never the real privos.img!), starts the desktop and exercises the Quickshell
shell with real mouse clicks and keys: bar, the cards on the empty desktop, notification, launcher (also a terminal app), the Super key
by itself, workspace switching, lock screen (wrong + right password) and memory use.

    python3 -u -I tools/shelltest.py IMAGE OUTDIR [--shell DIR] [--software] [--tag NAME]

  --shell DIR   upload the QML files from DIR over the serial console and run them instead of the installed shell
  --software    run the shell with QT_QUICK_BACKEND=software (no GL)
  --lang de     set the user's language first (privos-lang de)
  --tag NAME    prefix of the screenshots (default: gl, or sw with --software)
  --steps LIST  comma separated parts to run: cards,super,notify,launcher,term,ws,lock,keys (default: all of these), plus the ones that end the session or the VM, one per\n                run: power (shut down), reboot (restart), logout
"""
import base64, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdrive import VM
import theme

args = sys.argv[1:]


def opt(name, default=None):
    return args[args.index(name) + 1] if name in args else default


IMG, OUT = args[0], args[1]
shell_dir = opt('--shell')
steps = opt('--steps', 'cards,super,notify,launcher,term,ws,lock,keys').split(',')
software = '--software' in args
lang = opt('--lang')
tag = opt('--tag', 'sw' if software else 'gl')
PW = 'privos-test-only-1'
QS = '/tmp/shell' if shell_dir else '/usr/share/privos/shell'
vm = VM(IMG, OUT, mem='2G', cpus=2, direct=False, vga='std')


def run(cmd, timeout=60, show=True):
    if show: print('$', cmd[:200])
    out = vm.sh(cmd, timeout=timeout)
    if show: print(out); print()
    return out


def put(path, data, mode='644'):
    b = base64.b64encode(data).decode()
    run('rm -f /tmp/put.b64', show=False)
    for i in range(0, len(b), 600):
        run("printf '%%s' '%s' >> /tmp/put.b64" % b[i:i + 600], show=False)
    run("base64 -d /tmp/put.b64 > '%s' && chmod %s '%s'" % (path, mode, path), show=False)


def user_script(name, text, show=True):
    """Run a small script as the normal user with the session environment (WAYLAND_DISPLAY, D-Bus, Hyprland socket)."""
    put('/tmp/%s.sh' % name, ('. /tmp/qsenv\n' + text + '\n').encode(), '755')
    return run("su user -c 'sh /tmp/%s.sh'" % name, show=show)


def kmem(label):
    print('== memory (kitty):', label)
    run("for pid in $(pgrep -u user -x kitty); do echo kitty $pid; grep -E '^(Rss|Pss|Pss_Anon|Pss_File):' /proc/$pid/smaps_rollup | tr '\\n' ' '; echo; done; "
        "free -m | sed -n 2p")


def mem(label):
    print('== memory:', label)
    run("for n in quickshell Hyprland; do pid=$(pgrep -u user -n $n); echo $n; grep -E '^(Rss|Pss|Pss_Anon|Pss_File):' "
        "/proc/$pid/smaps_rollup | tr '\\n' ' '; echo; done; free -m | sed -n 2p")


# ---- pointer: relative moves in small steps (a PS/2 mouse), position read back from Hyprland
def cursor():
    out = user_script('cursor', 'hyprctl cursorpos', show=False)
    m = re.search(r'^\s*(-?\d+),\s*(-?\d+)\s*$', out, re.M)
    return (int(m.group(1)), int(m.group(2))) if m else None


def move_to(x, y):
    for _ in range(40):
        c = cursor()
        if not c:
            print('cursor position unknown'); return False
        dx, dy = x - c[0], y - c[1]
        if abs(dx) <= 3 and abs(dy) <= 3:
            return True
        vm.monitor('mouse_move %d %d' % (max(-60, min(60, dx)), max(-60, min(60, dy))))
    return False


def click(x, y):
    ok = move_to(x, y)
    vm.monitor('mouse_button 1'); time.sleep(0.15); vm.monitor('mouse_button 0'); time.sleep(1.0)
    print('click at', (x, y), 'ok' if ok else 'NOT REACHED')
    return ok


def shot(name):
    return vm.shot('%s-%s' % (tag, name))


def layers():
    """{namespace: how many} of the surfaces the shell shows besides windows (bar, launcher, cards ...)"""
    out = user_script('layers', "hyprctl layers | grep -o 'namespace: [a-z-]*' | sort | uniq -c", show=False)
    return {m.group(2): int(m.group(1)) for m in re.finditer(r'(\d+) namespace: (\S+)', out)}


def workspace():
    m = re.search(r'workspace (?:ID )?(\d+)', user_script('ws', 'hyprctl activeworkspace | head -1', show=False))
    return int(m.group(1)) if m else None


problems = []


def check(what, ok):
    print('CHECK %-64s %s' % (what, 'OK' if ok else 'FAILED'), flush=True)
    if not ok:
        problems.append(what)


try:
    print('boot:', vm.boot()); print('login:', vm.login_root(PW))
    run('echo "user:%s" | chpasswd' % PW, show=False)
    if shell_dir:
        run('rm -rf /tmp/shell; mkdir -p /tmp/shell/pam', show=False)
        for root, _, files in os.walk(shell_dir):
            for f in files:
                rel = os.path.relpath(os.path.join(root, f), shell_dir)
                put('/tmp/shell/' + rel, open(os.path.join(root, f), 'rb').read())
        run('chown -R user:user /tmp/shell; ls -R /tmp/shell | head -30')
    if lang:
        run("su - user -c 'privos-lang %s'" % lang)
    run("openvt -s -c 2 -- sh -c 'su - user -c privos-desktop > /tmp/desktop.log 2>&1'; sleep 16; echo started")
    if shell_dir or software:
        # restart the shell with our own settings and its output captured
        qsrun = '''export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1
export HYPRLAND_INSTANCE_SIGNATURE=$(ls /run/user/1000/hypr | head -1)
export DBUS_SESSION_BUS_ADDRESS=$(tr '\\0' '\\n' < /proc/$(pgrep -u user -n Hyprland)/environ | sed -n 's/^DBUS_SESSION_BUS_ADDRESS=//p')
env | grep -E '^(DBUS_SESSION_BUS_ADDRESS|XDG_RUNTIME_DIR|WAYLAND_DISPLAY|HYPRLAND_INSTANCE_SIGNATURE)=' | sed "s/^/export /;s/=/='/;s/\\$/'/" > /tmp/qsenv
cd /home/user
%s
exec quickshell -p %s > /tmp/qs.log 2>&1
''' % ('export QT_QUICK_BACKEND=software' if software else '', QS)
        run('pkill -u user quickshell; sleep 1; echo killed')
        put('/tmp/qsrun.sh', qsrun.encode(), '755')
        run("su user -c 'nohup sh /tmp/qsrun.sh > /dev/null 2>&1 &'; sleep 9; chmod 644 /tmp/qsenv; wc -l /tmp/qsenv")
    else:
        run("pid=$(pgrep -u user -n quickshell); tr '\\0' '\\n' < /proc/$pid/environ | grep -E '^(DBUS_SESSION_BUS_ADDRESS|WAYLAND_DISPLAY|XDG_RUNTIME_DIR|HYPRLAND_INSTANCE_SIGNATURE)=' | sed \"s/^/export /;s/=/='/;s/\\$/'/\" > /tmp/qsenv; chmod 644 /tmp/qsenv; wc -l /tmp/qsenv")
    run('pgrep -a quickshell; cat /tmp/qs.log 2>/dev/null | cut -c1-200 | tail -n 20')
    out = run("echo FAILED-LOADS=$(strings /run/user/1000/quickshell/by-id/*/log.qslog /tmp/qs.log 2>/dev/null | grep -c 'Failed to load configuration'); "
              "echo SHELL-PROCS=$(pgrep -u user -c quickshell)", show=False)
    check('the shell loaded (no "Failed to load configuration" in its log)', 'FAILED-LOADS=0' in out)
    check('exactly one quickshell process runs', 'SHELL-PROCS=1' in out)
    bar = theme.bar_items(shot('10-bar'))
    print('things in the bar at x =', bar, flush=True)
    check('the bar shows the logo, five workspaces and the status', len(bar) >= 10 and bar[0] < 40)
    logo, ws1, ws3, lock, power = bar[0], bar[1], bar[3], bar[-3], bar[-1]
    mem('idle')

    user_script('cfg', 'hyprctl configerrors; echo configerrors-end')
    if 'keys' in steps:
        vm.key('meta_l-spc'); time.sleep(3); shot('50-key-launcher')
        vm.key('esc'); time.sleep(1.5); shot('51-key-escape')
        vm.key('meta_l-l'); time.sleep(3); shot('52-key-lock')
        vm.type(PW); vm.key('ret'); time.sleep(5); shot('53-key-unlocked')
        vm.key('shift-print'); time.sleep(3)
        run('ls -la /home/user/Pictures 2>&1 | tail -n 3')
        # Print = region: slurp shows a selection overlay, drag a rectangle with the mouse, grim saves it
        vm.key('print'); time.sleep(2.5); shot('54-print-slurp')
        vm.monitor('mouse_button 1'); time.sleep(0.3)
        for _ in range(5): vm.monitor('mouse_move 30 20')
        shot('55-print-drag')
        vm.monitor('mouse_button 0'); time.sleep(3)
        run('ls -la /home/user/Pictures 2>&1 | tail -n 4; pgrep -a slurp || echo slurp-gone')
        user_script('pic', 'for f in ~/Pictures/*.png; do echo $f; file $f 2>/dev/null | cut -c1-120; done')

    # ---- the empty desktop: the summary and the help lie on it, and go away while a window is open
    if 'cards' in steps:
        check('two cards on the empty desktop (summary, help)', layers().get('privos-desktop') == 2)
        user_script('own', "mkdir -p ~/.config/privos; printf 'MY TITLE\\n---\\nmy own text\\n' > ~/.config/privos/text.txt; hyprctl dispatch 'hl.dsp.exec_cmd(\"foot\")'")
        time.sleep(4); shot('13-cards-window')
        check('a window is open: no cards', layers().get('privos-desktop', 0) == 0)
        vm.key('meta_l-q'); time.sleep(3); shot('14-cards-own-text')
        check('the window is closed: they are back (the picture shows the own text)', layers().get('privos-desktop') == 2)
        user_script('own', 'rm -f ~/.config/privos/text.txt')

    # ---- the Super key by itself opens and closes the launcher; with another key it does what that key says, and only that
    if 'super' in steps:
        def launcher():
            return layers().get('privos-launcher', 0)
        vm.key('meta_l'); time.sleep(1.5); shot('15-super')
        check('Super alone opens the launcher', launcher() == 1)
        vm.key('meta_l'); time.sleep(1.5)
        check('Super again closes it', launcher() == 0)
        vm.key('meta_r'); time.sleep(1.5)
        check('the right Super key opens it too', launcher() == 1)
        vm.key('esc'); time.sleep(1.5)
        check('Escape closes it', launcher() == 0)
        vm.key('meta_l-3'); time.sleep(1.5)
        check('Super + 3 goes to workspace 3 and opens no launcher', workspace() == 3 and launcher() == 0)
        vm.key('meta_l-1'); time.sleep(1.5)
        check('Super + 1 goes back, again without a launcher', workspace() == 1 and launcher() == 0)
        vm.key('meta_l-shift-3'); time.sleep(1)
        vm.key('meta_l-u'); time.sleep(1.5)
        check('Super with a key that means nothing opens no launcher', launcher() == 0)

    # ---- notification: shown, dismissed by a click
    if 'notify' in steps:
        user_script('notify', 'busctl --user call org.freedesktop.Notifications /org/freedesktop/Notifications '
                    'org.freedesktop.Notifications Notify susssasa{sv}i PrivOS 0 "" "Hello from PrivOS" "This is a test notification" 0 0 20000')
        time.sleep(1.5); shot('11-notification')
        check('the notification is on the screen', layers().get('privos-notifications') == 1)
        click(1090, 90); shot('12-notification-clicked')
        check('a click takes it away', layers().get('privos-notifications', 0) == 0)

    # ---- launcher: opened with the logo, filter, start a terminal app (vim runs in kitty)
    if 'launcher' in steps:
        click(logo, 11); shot('20-launcher')
        check('a click on the logo opens the launcher', layers().get('privos-launcher') == 1)
        mem('launcher open')
        vm.type('vi'); time.sleep(1); shot('21-filter')
        vm.key('ret'); time.sleep(5); shot('22-vim')
        run('pgrep -a "kitty|vim" | cut -c1-150')
        check('the launcher started vim in a terminal', 'RUNS' in run('pgrep -u user -x vim > /dev/null && echo RUNS; echo end', show=False).split())
        user_script('clients', 'hyprctl clients | grep -E "class|title|workspace:"')
        run('pkill -u user -x vim; pkill -u user -x htop; sleep 1; echo apps-closed')

    # ---- terminal: Super+Enter opens kitty, which shows the fastfetch summary with the PrivOS logo; a second window
    # must share the process (--single-instance)
    if 'term' in steps:
        vm.key('meta_l-ret'); time.sleep(8); shot('60-kitty')
        run('pgrep -a kitty | cut -c1-120')
        user_script('kclients', 'hyprctl clients | grep -E "class|title|size"')
        kmem('first window')
        vm.type('stty size'); vm.key('ret'); time.sleep(1.5); shot('61-kitty-size')
        vm.key('meta_l-ret'); time.sleep(6); shot('62-kitty-second')
        run('echo kitty processes: $(pgrep -c -x kitty); pgrep -a kitty | cut -c1-120')
        kmem('two windows')
        vm.key('meta_l-q'); time.sleep(1.5); vm.key('meta_l-q'); time.sleep(2.5); shot('63-kitty-closed')
        run('pgrep -a kitty | cut -c1-120 || echo no-kitty-left')

    # ---- workspaces: Hyprland dispatch syntax of the Lua config + clicks on the dots
    if 'ws' in steps:
        user_script('ws2', "hyprctl dispatch 'hl.dsp.focus({ workspace = \"2\" })'; sleep 1; hyprctl activeworkspace | head -1")
        time.sleep(1); shot('30-ws2')
        check('the shell shows workspace 2', workspace() == 2)
        click(ws1, 11); shot('31-click-1')
        check('a click on the 1 in the bar goes to workspace 1', workspace() == 1)
        click(ws3, 11); shot('32-click-3')
        check('a click on the 3 goes to workspace 3', workspace() == 3)
        click(ws1, 11)

    # ---- lock screen: lock button, wrong password, right password
    if 'lock' in steps:
        def locked():                                   # on the lock screen there is no bar: its strip shows nothing light
            return len(theme.bar_items(shot('43-look'))) < 6
        click(lock, 11); time.sleep(2); shot('40-lock')
        check('a click on the lock in the bar locks the screen', locked())
        mem('locked')
        vm.type('wrong-password'); vm.key('ret'); time.sleep(5); shot('41-wrong-password')
        check('a wrong password does not unlock', locked())
        vm.type(PW); vm.key('ret'); time.sleep(5); shot('42-unlocked')
        check('the right one does', not locked())

    run("strings /run/user/1000/quickshell/by-id/*/log.qslog 2>/dev/null | grep -E 'WARN|ERROR|FATAL|qml:' | grep -v 'Hyprland\\|Blackholed' | tail -n 15 | cut -c1-220; echo end-of-log")
    mem('end')
    run('tail -n 25 /tmp/qs.log 2>/dev/null | cut -c1-220')

    # ---- power menu: each of these ends the session or the VM, so run them one per test run (--steps power|reboot|logout)
    if 'power' in steps or 'reboot' in steps or 'logout' in steps:
        run('id user; ls -l /run/privos/power.sock; systemctl is-active privos-power.socket')
        click(power, 11); shot('70-power-menu')
        check('the power symbol opens the menu', layers().get('privos-power') == 1)
        vm.key('esc'); time.sleep(1.5); shot('71-power-closed')
        click(power, 11); time.sleep(1)
    if 'power' in steps:
        click(790, 400)                              # "Shut down"
        for _ in range(40):
            if vm.p.poll() is not None: break
            time.sleep(1)
        print('power-off through the menu:', 'OK, QEMU exited' if vm.p.poll() is not None else 'FAILED (VM still running)')
    if 'reboot' in steps:
        vm.buf = ''
        click(640, 400)                              # "Restart"
        print('restart through the menu:', 'OK, login prompt again' if vm.expect(r'privos login:', 120) else 'FAILED (no new boot)')
    if 'logout' in steps:
        vm.key('o'); time.sleep(5)                   # key "o" = log out
        run("pgrep -u user -a 'Hyprland|quickshell' || echo 'no desktop processes left'; tail -n 3 /tmp/desktop.log")
        print('log out through the menu: see above')
finally:
    vm.close()
if problems:
    print('%d CHECK(S) FAILED: %s' % (len(problems), '; '.join(problems)))
    sys.exit(1)
