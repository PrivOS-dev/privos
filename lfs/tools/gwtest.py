#!/usr/bin/env python3
"""The Gateway desktop in QEMU, on a disposable copy of an image: the start screen's Gateway card (real key presses), the
root-side handler (status, circuits, new identity, bridges, restarting Tor, the log), the rules of the apps (privos-net: root's
password and the brake against guessing), and the Gateway panel itself, driven with a real mouse and keys: the VPN for an app, a
wrong password, the right one, back to Tor, no internet, Escape. (What a rule does to the packets: vpntest.py and appnettest.py.)

    python3 -u -I tools/gwtest.py IMAGE OUTDIR            # IMAGE = a throw-away copy (cp --reflink=always)

Hermetic: QEMU "restrict=on" (nothing leaves the machine; Tor cannot bootstrap, so the panel shows "connecting")."""
import json, os, re, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vmdrive import VM
import theme
from PIL import Image, ImageStat

IMG, OUT = sys.argv[1], sys.argv[2]
PW = 'privos-test-only-1'                    # throwaway password, only for this disposable image
W, H = 1280, 800
results = []


def ok(name, cond, extra=''):
    results.append((name, bool(cond)))
    print(('PASS  ' if cond else 'FAIL  ') + name + (('   [' + str(extra)[:260] + ']') if extra != '' else ''), flush=True)
    return bool(cond)


NIC = ['-nic', 'user,model=virtio-net-pci,restrict=on']
vm = VM(IMG, OUT, mem='2G', cpus=2, direct=False, vga='std', nics=NIC)


def sh(cmd, timeout=60):
    return vm.sh(cmd, timeout=timeout)


def serial_login(user):
    vm.buf = ''
    vm.send('\r')
    vm.expect(r'privos login:', 20)
    vm.buf = ''
    vm.send(user + '\r')
    vm.expect(r'Password:', 15)
    vm.buf = ''
    vm.send(PW + '\r')
    return vm.expect(r'%s@privos:' % user, 20)


def gw(args, pw=None, who='user', timeout=60):
    """gateway-client as `who` -> (exit status, the JSON answer or {})"""
    cmd = '/usr/lib/privos/gateway-client ' + args
    if pw is not None:
        cmd = "printf '%%s\\n' '%s' | %s" % (pw, cmd)
    t = time.time()
    out = sh('su %s -c "%s" 2>&1; echo rc=$?' % ('-s /bin/sh ' + who if who != 'user' else '- user', cmd), timeout)
    rc = re.search(r'rc=(\d+)', out)
    js = {}
    for line in out.splitlines():
        line = line.strip()
        if line.startswith('{') and line.endswith('}'):
            try:
                js = json.loads(line)
            except ValueError:
                pass
    gw.took = time.time() - t
    return (int(rc.group(1)) if rc else -1), js


def user_cmd(cmd, timeout=40):
    return sh('su - user -c "%s" 2>&1' % cmd, timeout)


HYPR = "XDG_RUNTIME_DIR=/run/user/1000 HYPRLAND_INSTANCE_SIGNATURE=\\$(ls /run/user/1000/hypr | head -1) hyprctl"


def cursor():
    out = user_cmd(HYPR + ' cursorpos')
    m = re.search(r'(-?\d+),\s*(-?\d+)', out)
    return (int(m.group(1)), int(m.group(2))) if m else None


def near(p, c, tol=16):
    return all(abs(a - b) <= tol for a, b in zip(p, c))


# the three parts of the switch of an app (AppWay.qml): where to look for the colour of the chosen one (left and right of what is written there),
# where to click. No VPN is on in this test: amber
PARTS = {'tor': (530, theme.over('green', 0.26), 575), 'vpn': (596, theme.over('amber', 0.26), 645), 'none': (660, theme.over('red', 0.26), 683)}


def rows(png):
    """The app rows of the panel: [(y of the middle, 'tor' | 'vpn' | 'none')] from the coloured part of their switches."""
    im = Image.open(png).convert('RGB')
    found = []
    for kind, (x, col, x2) in PARTS.items():
        def on(y):                                       # (both ends, and exactly: the picture behind the panel and a part with the pointer on it look alike)
            return near(im.getpixel((x, y)), col, 4) and near(im.getpixel((x2, y)), col, 4)
        y = 120
        while y < H - 30:
            if on(y):
                y0 = y
                while y < H and on(y):
                    y += 1
                if y - y0 >= 12:
                    found.append(((y0 + y) // 2, kind))
            y += 1
    return sorted(found)


def mean(png, box):
    return ImageStat.Stat(Image.open(png).convert('RGB').crop(box)).mean


def count(png, box, name):
    """pixels in `box` that have (nearly) the colour `name` of the shell"""
    b, c = Image.open(png).convert('RGB').crop(box).tobytes(), theme.rgb(name)
    return sum(1 for i in range(0, len(b), 3) if near(b[i:i + 3], c, 30))


def red_pixels(png, box):
    return count(png, box, 'red')


def green_pixels(png, box):
    return count(png, box, 'green')


def way(app):
    """what the list of the root side says about an app"""
    return sh("grep '^%s ' /etc/privos/apps.conf; echo end" % app).replace('\r', '').strip().splitlines()[0].replace('end', '').partition(' ')[2]


def net(args, pw=''):
    """privos-net as the user of the desktop -> the JSON answer or {}"""
    t = time.time()
    out = sh("printf '%%s\\n' '%s' | su - user -c 'privos-net %s --json' 2>&1" % (pw, args))
    net.took = time.time() - t
    try:
        return json.loads(out[out.index('{'):out.rindex('}') + 1])
    except ValueError:
        return {}


def wait_panel(secs=40):
    """-> path of a screenshot that shows the panel (rows of switches), or None"""
    t = time.time()
    while time.time() - t < secs:
        png = vm.shot('gw-panel')
        if rows(png):
            return png
        time.sleep(2)
    return None


try:
    vm.boot()
    ok('first login on the serial console', vm.login_root(PW))
    sh('echo "user:%s" | chpasswd; systemctl restart getty@tty1; sleep 2; echo restarted' % PW)

    # ---------------------------------------------------------------- before the Gateway role: everything refused
    rc, js = gw('status')
    ok('no Gateway role chosen: the handler refuses (not-gateway)', rc == 1 and js.get('error') == 'not-gateway', js)
    rc, js = gw('status', who='guest')
    ok('a user outside the group gatewayctl cannot even connect', rc == 1 and js.get('error') == 'no-service', js)

    # ---------------------------------------------------------------- the start screen: Gateway
    time.sleep(3)
    vm.key('g')
    vm.key('ret')
    time.sleep(2)
    vm.type(PW, fast=True)
    vm.key('ret')
    t1 = time.time()
    up = False
    while time.time() - t1 < 90:
        out = sh("pgrep -u user -x Hyprland >/dev/null && pgrep -u user -x quickshell >/dev/null && echo UP || echo down", 15)
        if 'UP' in out:
            up = True
            break
        time.sleep(2)
    ok('Gateway: Hyprland and the shell run as user', up, 'after %.0f s' % (time.time() - t1))
    out = sh('cat /run/privos/role; ls -l /run/privos/gateway.sock | cut -c1-40; systemctl is-active tor')
    ok('role gateway, the handler socket exists, Tor runs', out.split()[0] == 'gateway' and 'srw-rw----' in out and out.split()[-1] == 'active', out.replace('\n', ' | '))

    # ---------------------------------------------------------------- the handler
    rc, js = gw('status')
    print(js, flush=True)
    ok('status: ok, role gateway, kill switch loaded', rc == 0 and js.get('ok') and js.get('role') == 'gateway' and js.get('firewall') is True, js)
    ok('status: uplink and Tor information', bool(js.get('uplink', {}).get('name')) and js.get('tor', {}).get('running') is True and bool(js['tor'].get('version')), js.get('tor'))
    rc, js = gw('circuits')
    ok('circuits: ok, a list (empty while Tor cannot bootstrap)', rc == 0 and isinstance(js.get('circuits'), list), js)
    rc, js = gw('newnym')
    ok('new identity: the control socket accepts the request (AUTHENTICATE without a password)', rc == 0 and js.get('ok') is True, js)
    rc, js = gw('log')
    ok('log: ok, text', rc == 0 and isinstance(js.get('log'), str) and len(js['log']) > 20, str(js)[:120])

    good = '1.2.3.4:443 0123456789abcdef0123456789abcdef01234567'
    rc, js = gw("bridges-set '%s'" % good)
    ok('bridges-set: a plain bridge is accepted (fingerprint upper-cased)', rc == 0 and js.get('lines') == ['1.2.3.4:443 0123456789ABCDEF0123456789ABCDEF01234567'], js)
    out = sh('cat /etc/tor/torrc.d/privos-bridges.conf; su -s /bin/sh tor -c \"tor --verify-config -f /etc/tor/torrc\" 2>&1 | tail -n 2')
    print(out, flush=True)
    ok('the file Tor reads has UseBridges and the Bridge line, and Tor accepts the configuration',
       'UseBridges 1' in out and 'Bridge 1.2.3.4:443 0123456789ABCDEF' in out and 'Configuration was valid' in out, out.replace('\n', ' | '))
    rc, js = gw('bridges-get')
    ok('bridges-get returns it', js.get('lines') == ['1.2.3.4:443 0123456789ABCDEF0123456789ABCDEF01234567'], js)
    for what, line, err in (('a pluggable transport (needs a program that is not installed)', 'obfs4 1.2.3.4:443 cert=abc iat-mode=0', 'no-transport'),
                            ('a private address', '10.1.2.3:443', 'invalid-bridge'),
                            ('a port out of range', '1.2.3.4:99999', 'invalid-bridge'),
                            ('a bad fingerprint', '1.2.3.4:443 XYZ', 'invalid-bridge'),
                            ('a line that smuggles in a second option (a real line break)', "$'1.2.3.4:443\\nControlPort 9051'", 'invalid-bridge')):
        rc, js = gw('bridges-set ' + (line if line.startswith("$'") else "'%s'" % line))
        ok('bridges-set refuses ' + what, rc == 1 and js.get('error') == err, js)
    rc, js = gw('bridges-set ' + ' '.join('1.2.3.%d:443' % i for i in range(1, 10)))
    ok('bridges-set refuses more than 8 lines', js.get('error') == 'bad-request', js)
    out = sh("grep -c '^Bridge ' /etc/tor/torrc.d/privos-bridges.conf; echo end")
    ok('refused lines changed nothing (still the one good bridge)', out.split()[0] == '1', out.replace('\n', ' '))
    rc, js = gw('bridges-clear')
    out = sh('ls /etc/tor/torrc.d | wc -l; su -s /bin/sh tor -c \"tor --verify-config -f /etc/tor/torrc\" 2>&1 | tail -n 1')
    ok('bridges-clear: the file is gone, Tor accepts the configuration', rc == 0 and out.split()[0] == '0' and 'valid' in out, out.replace('\n', ' '))

    pid1 = sh('systemctl show -p MainPID --value tor').strip().splitlines()[-1]
    rc, js = gw('restart-tor')
    time.sleep(4)
    pid2 = sh('systemctl show -p MainPID --value tor; systemctl is-active tor').strip().splitlines()
    ok('restart-tor: Tor runs again with a new process', rc == 0 and pid2[-1] == 'active' and pid2[0] != pid1, (pid1, pid2))
    rc, js = gw('restart-tor')
    ok('restart-tor again at once is refused (too-soon)', js.get('error') == 'too-soon', js)

    # ---------------------------------------------------------------- apps: Tor, the VPN or no internet
    sh('rm -f /run/privos/gateway-auth')
    js = net('list')
    ok('apps: nothing has a rule, and it is known which ones run', js.get('ok') and js.get('apps') == {} and js.get('vpn') is False and isinstance(js.get('running'), dict), js)
    js = net('tor kitty')
    ok('back to Tor needs no password', js.get('ok') and way('kitty') == '', js)
    js = net('vpn kitty', 'not-the-password')
    ok('the VPN for an app with a wrong password: refused, and it costs time (the brake)', js.get('error') == 'bad-password' and way('kitty') == '' and net.took >= 1.8, 'took %.1f s, %s' % (net.took, js))
    js = net('vpn kitty')
    ok('an empty password is refused too', js.get('error') == 'bad-password' and way('kitty') == '', js)
    for i in range(4):                                                     # (the empty one above does not count) -> five wrong in a row
        js = net('vpn kitty', 'not-the-password')
    js = net('vpn kitty', PW)
    ok('five wrong passwords lock the question: even the right one is refused (locked)', js.get('error') == 'locked' and way('kitty') == '', js)
    sh('rm -f /run/privos/gateway-auth')                                   # as if the minute were over
    js = net('vpn kitty', PW)
    ok('the right password (root\'s): kitty may use the VPN', js.get('ok') and way('kitty').startswith('vpn program=/'), (js, way('kitty')))
    js = net('tor kitty')
    ok('and back through Tor (no password)', js.get('ok') and way('kitty') == '', js)
    js = net('vpn mytool /usr/bin/true', PW)
    ok('a program without a launcher entry, given with its path', js.get('ok') and way('mytool').startswith('vpn program='), (js, way('mytool')))
    js = net('vpn mytool2 /home/user/x', PW)
    js2 = net('vpn mytool2 /opt/x', PW) if sh('cp /usr/bin/true /opt/x; chown user /opt/x; chmod 755 /opt/x; echo made') else {}
    ok('a program that is not there, and one the user could swap, are refused', js.get('error') == 'not-installed' and js2.get('error') == 'unsafe-program' and way('mytool2') == '', (js, js2))
    js = net('vpn htop', PW)
    ok('a program for the terminal always goes through Tor (explained)', js.get('error') == 'terminal', js)
    js = net('vpn ../etc', PW), net('vpn -- kitty', PW)
    ok('nonsense is refused', js[0].get('error') == 'bad-request' and not js[1].get('ok'), js)
    js = net('tor mytool')
    ok('mytool goes back through Tor', js.get('ok') and way('mytool') == '', js)

    # ---------------------------------------------------------------- the panel, with the mouse
    png = wait_panel()
    ok('the Gateway panel shows the apps with their switches', png is not None)
    if png:
        r = rows(png)
        print('rows:', r, flush=True)
        # the apps the panel lists: every visible launcher entry that is no program for the terminal, by name, without Settings and Apps. "Files" has no switch
        found = re.findall(r'^(\S+)\.desktop:Name=(.*)$', sh('cd /usr/share/applications && grep -L -e ^NoDisplay=true -e ^Terminal=true *.desktop | xargs grep -m1 ^Name='), re.M)
        apps = sorted(((n.strip().lower(), f) for f, n in found if f not in ('privos-settings', 'privos-apps', 'privos-files')))
        print('apps in the panel:', apps, flush=True)
        n_apps, names = len(apps), [f for _, f in apps]
        for i in range(8):                                    # (the panel asks for the list every few seconds: mytool was in it a moment ago)
            if len(r) == n_apps:
                break
            time.sleep(2)
            r = rows(vm.shot('gw-panel'))
        ok('%d apps (%s), all through Tor' % (n_apps, ', '.join(names)), 'kitty' in names and [k for _, k in r] == ['tor'] * n_apps, r)
        there = vm.move_to(1000, 600, cursor)
        c = cursor()
        ok('the mouse reaches the place we ask for (steps, position read back from Hyprland)', there and c is not None and abs(c[0] - 1000) <= 4 and abs(c[1] - 600) <= 4, c)
        i_kitty = names.index('kitty')
        y_kitty = r[i_kitty][0]
        vm.click_at(PARTS['vpn'][0] + 25, y_kitty, cursor)
        time.sleep(1.5)
        p = vm.shot('gw-question')
        moved = [y for y, _ in rows(p)]
        ok('the VPN for kitty: the question opens below its row, nothing has changed yet', way('kitty') == '' and [k for _, k in rows(p)][i_kitty] == 'vpn'
           and (i_kitty == n_apps - 1 or moved[i_kitty + 1] > r[i_kitty + 1][0] + 30), (moved, r))
        vm.type('wrongpw')
        vm.key('ret')
        time.sleep(5)
        p = vm.shot('gw-wrong')
        ok('a wrong password: a red message, the app stays on Tor', red_pixels(p, (40, 250, 740, 790)) > 30 and way('kitty') == '' and [k for _, k in rows(p)] == ['tor'] * n_apps,
           (red_pixels(p, (40, 250, 740, 790)), rows(p)))
        vm.click_at(PARTS['vpn'][0] + 25, y_kitty, cursor)
        time.sleep(1)
        vm.type(PW, fast=True)
        vm.key('ret')
        time.sleep(5)
        p = vm.shot('gw-vpn')
        r2 = rows(p)
        print('rows after:', r2, flush=True)
        ok('the right password: kitty uses the VPN (list and panel)', way('kitty').startswith('vpn') and [k for _, k in r2].count('vpn') == 1 and r2[i_kitty][1] == 'vpn', r2)
        vm.click_at(PARTS['none'][0] + 11, y_kitty, cursor)
        vm.move_to(1000, 600, cursor)                        # (this part is as small as the pointer)
        time.sleep(3)
        p = vm.shot('gw-none')
        ok('no internet: one click, no question', 'blocked' in way('kitty') and rows(p)[i_kitty][1] == 'none', (way('kitty'), rows(p)))
        vm.click_at(PARTS['tor'][0] + 20, y_kitty, cursor)
        time.sleep(3)
        p = vm.shot('gw-back')
        ok('"Tor" puts it back at once, without a question', way('kitty') == '' and [k for _, k in rows(p)] == ['tor'] * n_apps, rows(p))
        vm.click_at(PARTS['vpn'][0] + 25, y_kitty, cursor)
        time.sleep(1)
        vm.key('esc')
        time.sleep(1.5)
        p = vm.shot('gw-esc')
        ok('Escape closes the question', way('kitty') == '' and [k for _, k in rows(p)] == ['tor'] * n_apps, rows(p))

    # ---------------------------------------------------------------- the Settings window in the Gateway desktop
    UENV = 'XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-1 HYPRLAND_INSTANCE_SIGNATURE=\\$(ls /run/user/1000/hypr | head -1) '
    user_cmd(UENV + 'privos-shell settings network')
    time.sleep(5)
    out = user_cmd(HYPR + " clients | grep -A8 -e '-> PrivOS Settings:' | grep -c 'floating: 1'; true")
    ok('Settings opens in the Gateway desktop (a floating window)', out.strip().splitlines()[-1] == '1', out.strip().splitlines()[-1:])
    p0 = vm.shot('gw-settings-0')
    box = (360, 350, 1130, 560)
    before = green_pixels(p0, box)
    after = before
    for y in (379, 396):                                          # "New identity": the status card above it is one line shorter when Tor has no connection
        vm.click_at(1037, y, cursor)
        for _ in range(4):
            time.sleep(1.5)
            p1 = vm.shot('gw-settings-1-new-identity')
            after = green_pixels(p1, box)
            if after > before + 25:
                break
        if after > before + 25:
            break
    ok('Settings > Network and Tor > New identity: the handler answers, the green message appears', after > before + 25, (before, after))
    pid1 = sh('systemctl show -p MainPID --value tor').strip().splitlines()[-1]
    vm.click_at(1034, y + 45, cursor)                             # "Restart Tor"
    time.sleep(6)
    pid2 = sh('systemctl show -p MainPID --value tor; systemctl is-active tor').strip().splitlines()
    ok('Settings > Network and Tor > Restart Tor: Tor runs again with a new process', pid2[-1] == 'active' and pid2[0] != pid1, (pid1, pid2))
    user_cmd(UENV + 'privos-shell settings')                       # toggles it closed again
    time.sleep(2)
    out = user_cmd(HYPR + " clients | grep -c -e '-> PrivOS Settings:'; true")
    ok('and the Settings window closes again', out.strip().splitlines()[-1] == '0', out.strip().splitlines()[-1:])

    out = sh("strings /run/user/1000/quickshell/by-id/*/log.qslog 2>/dev/null | grep -E 'WARN|ERROR|FATAL|qml:|Error' | grep -v -E 'Blackholed|Hyprland' | tail -n 12 | cut -c1-220; echo end-of-log")
    print(out, flush=True)
    ok('the shell log has no errors or warnings from the panel', not re.search(r'(Gateway|Role|Net|App[A-Z]|Gw[A-Z])\w*\.qml', out) and 'ReferenceError' not in out and 'TypeError' not in out, out.replace('\n', ' | ')[-200:])
    out = sh('journalctl -b -p warning --no-pager 2>&1 | grep -i -E "gateway|privos" | cut -c1-200 | tail -n 8; echo end')
    print(out, flush=True)
    sh('rm -f /run/privos/gateway-auth')
finally:
    try:
        vm.close()
    except Exception:
        pass

bad = [n for n, c in results if not c]
print('\n%d checks, %d failed%s' % (len(results), len(bad), (': ' + '; '.join(bad)) if bad else ''))
sys.exit(1 if bad else 0)
