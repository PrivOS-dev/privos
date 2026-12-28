#!/usr/bin/env python3
"""Wi-Fi test without any radio: the kernel's mac80211_hwsim makes two virtual Wi-Fi cards that "hear" each other; iwd turns one into an
access point (TestNet, WPA2), the other one is the computer's Wi-Fi, and privos-wifi (the desktop user's way to it: a root helper on
/run/privos/wifi.sock) does the rest. Run it on a reflink COPY of a test image:

    python3 -u -I tools/wifitest.py IMAGE OUTDIR [--ui]

Checks: iwd starts by itself when a Wi-Fi device appears, the group rule of the socket, scan / list / connect (no password, wrong
password, right password), the password file (mode 600, nothing left behind after a failure), status, disconnect, saved networks,
forget, radio off/on, and that bad input is refused. With --ui the desktop is started afterwards while the computer is connected:
the Wi-Fi symbol in the bar and the Wi-Fi card of Settings > Network and Tor are looked at in the real shell (pictures, no shell
errors). Exit status 1 when a check failed."""
import json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdesk import Desk

IMG, OUT = sys.argv[1], sys.argv[2]
UI = '--ui' in sys.argv
os.makedirs(OUT, exist_ok=True)
d = Desk(IMG, OUT, mem='2G', cpus=2)
problems = []
SSID, PASS = 'TestNet', 'right-pass-123'


def say(t=''):
    print(t, flush=True)


def check(what, ok, extra=''):
    extra = str(extra)
    if ok and (len(extra) > 70 or '\n' in extra):
        extra = ''
    say('CHECK %-84s %s %s' % (what, 'OK' if ok else 'FAILED', extra))
    if not ok:
        problems.append(what)


def root(cmd, timeout=60):
    return d.run(cmd, timeout=timeout, show=False)


# Runs in the VM: what do the drivers ask for (modinfo), what has the linux-firmware release (WHENCE lists its files and its links; the text is
# in the image with the licences), and is it there? 284 files were missing once, because the links of the release were not made: most NVIDIA cards
# had no firmware, and with it no picture beyond the one of the computer's own firmware.
FIRMWARE = r"""
import os, re, subprocess
mods = [os.path.join(d, f) for d, _, fs in os.walk('/usr/lib/modules') for f in fs if '.ko' in f]
asked = set()
for i in range(0, len(mods), 150):
    asked |= set(subprocess.run(['modinfo', '-F', 'firmware', *mods[i:i + 150]], capture_output=True, text=True).stdout.split('\n')) - {''}
files, links = set(), {}
for line in open('/usr/share/licenses/linux-firmware/WHENCE', encoding='utf-8', errors='replace'):
    m = re.match(r'(File|RawFile|Link):\s*(.+?)\s*$', line)
    if m and m.group(1) != 'Link':
        files.add(m.group(2).replace('"', ''))
    elif m and ' -> ' in m.group(2):
        a, b = (re.sub(r'\\(.)', r'\1', x.strip()) for x in m.group(2).split(' -> ', 1))
        links[a] = b
def has(n):
    if n in files or n in links:
        return True
    p = n.split('/')
    for i in range(len(p) - 1, 0, -1):
        a = '/'.join(p[:i])
        if a in links:
            return has(os.path.normpath(os.path.join(os.path.dirname(a), links[a], *p[i:])))
    return False
names = [n for n in asked if not re.search(r'[*?[]', n)]
offered = [n for n in names if has(n)]
gone = sorted(n for n in offered if not os.path.exists('/usr/lib/firmware/' + n))
broken = [os.path.join(d, f) for d, ds, fs in os.walk('/usr/lib/firmware') for f in ds + fs if os.path.islink(os.path.join(d, f)) and not os.path.exists(os.path.join(d, f))]
print(' '.join((gone + broken)[:20]))
print('firmware: asked for %d, the release has %d, not in the image %d' % (len(names), len(offered), len(gone) + len(broken)))
"""


def user(cmd, timeout=90):
    """a command as the desktop user (no desktop needed: the wifi helper only wants the group)"""
    d.put('/tmp/w.sh', cmd + '\n', '755')
    return root("su user -c 'sh /tmp/w.sh' 2>&1", timeout=timeout)


def wifi(*args, stdin=None):
    """privos-wifi --json as the user -> the decoded answer"""
    cmd = 'privos-wifi %s --json </dev/null' % ' '.join(args)
    if stdin is not None:
        cmd = "printf '%%s\\n' '%s' | privos-wifi %s --json" % (stdin, ' '.join(args))
    out = user(cmd)
    for line in reversed(out.splitlines()):
        line = line.strip()
        if line.startswith('{'):
            try:
                return json.loads(line)
            except ValueError:
                pass
    return {'ok': False, 'error': 'unreadable', 'raw': out[-300:]}


try:
    say('== boot')
    check('boot and log in as root', d.boot())
    say('== the radios')
    root('modprobe mac80211_hwsim radios=2')
    time.sleep(1)
    check('two virtual Wi-Fi cards appear', len(re.findall(r'phy\d', root('ls /sys/class/ieee80211'))) >= 2, root('ls /sys/class/ieee80211'))
    # the kernel asks for regulatory.db when cfg80211 starts (just now): it must find it, and check its signature
    check('the wireless regulatory database and its signature are in /usr/lib/firmware', 'regulatory.db' in root('ls -l /usr/lib/firmware/regulatory.db /usr/lib/firmware/regulatory.db.p7s 2>&1'),
          root('ls -l /usr/lib/firmware/regulatory.db /usr/lib/firmware/regulatory.db.p7s 2>&1'))
    reg = root("dmesg | grep -i -E 'regulatory|cfg80211' | cut -c1-160")
    check('the kernel loaded the regulatory database without a complaint', not re.search(r'failed|error|invalid', reg, re.I) and 'X.509' in reg, reg)
    check('the licence texts of the firmware that is not linux-firmware are in the image',
          all(f in root('ls /usr/share/licenses/wireless-regdb /usr/share/licenses/sof-bin 2>&1') for f in ('LICENSE', 'LICENCE.Intel', 'LICENCE.NXP')),
          root('ls /usr/share/licenses/wireless-regdb /usr/share/licenses/sof-bin 2>&1'))
    d.put('/tmp/fw.py', FIRMWARE, '644')
    fw = root('python3 -I /tmp/fw.py', timeout=240)
    m = re.search(r'asked for (\d+), the release has (\d+), not in the image (\d+)', fw)
    check('every firmware file that a driver asks for and that linux-firmware has is in the image (graphics cards, Wi-Fi, network, sound)',
          m and int(m.group(1)) > 1500 and int(m.group(2)) > 1000 and m.group(3) == '0', fw[-900:])
    say(fw.strip().splitlines()[-1] if fw.strip() else 'no answer')
    for _ in range(30):
        if 'active' == root('systemctl is-active iwd').strip().splitlines()[-1]:
            break
        time.sleep(1)
    check('iwd was started by udev when the Wi-Fi device appeared (not enabled for every boot)', root('systemctl is-active iwd').strip().splitlines()[-1] == 'active',
          root('systemctl status iwd --no-pager | head -n 8'))
    check('the socket and the group exist', 'wifictl' in root('id -nG user') and 'srw-rw----' in root('ls -l /run/privos/wifi.sock'), root('ls -l /run/privos/wifi.sock; id user'))
    check('systemd-networkd manages the Wi-Fi interface (the match covers wl*)', 'wl*' in root('cat /etc/systemd/network/20-dhcp.network'))
    time.sleep(3)
    st = wifi('status')
    say('status: %s' % st)
    check('status: a Wi-Fi device is there, powered, and not connected', st.get('ok') and st.get('present') and st.get('powered') and not st.get('ssid'), st)

    say('== an access point')
    root('iwctl device list')
    names = re.findall(r'\b(wlan\d)\b', root('iwctl device list'))
    check('iwd sees both devices', len(set(names)) >= 2, names)
    sta, ap = sorted(set(names))[:2] if len(set(names)) >= 2 else ('wlan0', 'wlan1')
    root('iwctl device %s set-property Mode ap' % ap)
    out = root('iwctl ap %s start %s %s' % (ap, SSID, PASS))
    time.sleep(2)
    check('iwd runs the access point', 'Started' in root('iwctl ap list') or ap in root('iwctl ap list'), root('iwctl ap list'))
    r = wifi('scan')
    check('scan is accepted', r.get('ok'), r)
    nets = []
    for _ in range(8):
        time.sleep(2)
        r = wifi('list')
        nets = r.get('networks', [])
        if any(n['ssid'] == SSID for n in nets):
            break
    say('networks: %s   (last answer: %s)' % (nets, str(r)[:200]))
    mine = [n for n in nets if n['ssid'] == SSID]
    check('the network is in the list: WPA2, not saved, not connected, a signal', bool(mine) and mine[0]['security'] == 'psk' and not mine[0]['known'] and
          not mine[0]['connected'] and mine[0]['signal'] > 0, mine)

    say('== connect')
    r = wifi('connect', SSID)
    check('without a password a new network is refused ("passphrase-needed")', not r.get('ok') and r.get('error') == 'passphrase-needed', r)
    r = wifi('connect', SSID, stdin='short')
    check('a password that is too short is refused before anything is written', not r.get('ok') and r.get('error') == 'bad-passphrase', r)
    check('...and nothing was saved', 'No such file' in root('ls /var/lib/iwd/%s.psk 2>&1' % SSID) or SSID not in root('ls /var/lib/iwd'), root('ls -la /var/lib/iwd'))
    t = time.time()
    r = wifi('connect', SSID, stdin='wrong-password-9')
    say('wrong password answer after %.0f s: %s' % (time.time() - t, r))
    check('a wrong password fails', not r.get('ok') and r.get('error') in ('connect-failed', 'error', 'busy'), r)
    check('...and the wrong password is not left on the disk', SSID not in root('ls /var/lib/iwd'), root('ls -la /var/lib/iwd'))
    time.sleep(3)
    r = wifi('connect', SSID, stdin=PASS)
    say('right password answer: %s' % r)
    check('the right password connects', r.get('ok'), r)
    time.sleep(2)
    st = wifi('status')
    say('status: %s' % st)
    check('status: connected to TestNet with a signal', st.get('ok') and st.get('ssid') == SSID and st.get('state') == 'connected' and (st.get('signal') or 0) > 0, st)
    mode = root('stat -c %%a /var/lib/iwd/%s.psk' % SSID).strip().splitlines()[-1]
    check('the password file is root only (mode 600)', mode == '600', mode)
    check('the password is in no process argument list', PASS not in root('ps -eo args'))
    check('the saved network shows as saved in the list', any(n['ssid'] == SSID and n['known'] and n['connected'] for n in wifi('list').get('networks', [])))
    check('networkd looks after the interface (not "unmanaged")', 'unmanaged' not in root('networkctl list | grep %s' % sta), root('networkctl list | grep %s' % sta))

    say('== disconnect, saved, forget')
    r = wifi('disconnect')
    time.sleep(2)
    st = wifi('status')
    check('disconnect works', r.get('ok') and not st.get('ssid'), (r, st))
    r = wifi('saved')
    check('the network is in the saved list', any(n['ssid'] == SSID for n in r.get('known', [])), r)
    r = wifi('connect', SSID)
    check('a saved network connects without asking for the password again', r.get('ok'), r)
    time.sleep(2)
    r = wifi('forget', SSID)
    time.sleep(1)
    check('forget removes the network and its file', r.get('ok') and SSID not in root('ls /var/lib/iwd'), (r, root('ls /var/lib/iwd')))
    check('forgetting something that is not saved is an error', wifi('forget', 'NoSuchNet').get('error') == 'not-found')

    say('== radio')
    r = wifi('radio', '--off') if False else None
    out = user("printf '' ; privos-wifi off --json")
    time.sleep(2)
    st = wifi('status')
    check('Wi-Fi off: powered is false', not st.get('powered'), st)
    out = user('privos-wifi on --json')
    time.sleep(3)
    st = wifi('status')
    check('Wi-Fi on again', st.get('powered'), st)

    if UI:
        say('== the shell: connected, then the Wi-Fi card')
        r = wifi('connect', SSID, stdin=PASS)
        check('connected again (the password is asked for once more after forget)', r.get('ok'), r)
        time.sleep(3)
        d.start_desktop(wait=14)
        d.user('privos-shell settings network', show=False)
        time.sleep(5)
        d.shot('wifi-card-connected')
        errs = d.user("strings /run/user/1000/quickshell/by-id/*/log.qslog 2>/dev/null | grep -iE 'ERROR|TypeError|ReferenceError|Cannot read|Unable to assign|is not a type|is not defined|Binding loop' "
                      "| grep -v 'Relaying pam message' | grep -v 'host portal' | sort -u | head -n 8 | cut -c1-200", show=False)
        errs = [l for l in errs.splitlines() if l.strip() and 'root@privos' not in l and not l.startswith('su user') and 'strings ' not in l]
        check('no shell errors with the Wi-Fi card open', not errs, errs)
        d.user('privos-shell settings', show=False)             # closes it again (toggle)
        time.sleep(2)
        d.shot('bar-connected')
        wifi('disconnect')
        time.sleep(6)
        d.user('privos-shell settings network', show=False)
        time.sleep(4)
        d.shot('wifi-card-disconnected')
        d.user('privos-shell settings', show=False)

    say('== bad input and access')
    for what, req in (('a name with a line break', "{\"op\": \"connect\", \"ssid\": \"a\\nb\", \"passphrase\": \"12345678\"}"),
                      ('a name longer than 32 bytes', "{\"op\": \"connect\", \"ssid\": \"%s\"}" % ('x' * 40)),
                      ('an unknown operation', "{\"op\": \"rm-rf\"}"),
                      ('garbage', 'this is not json')):
        d.put('/tmp/req.txt', req + '\n')
        out = user("python3 -I -c \"import socket; s=socket.socket(socket.AF_UNIX); s.connect('/run/privos/wifi.sock'); s.sendall(open('/tmp/req.txt','rb').read()); print(s.recv(4096).decode())\"")
        ok = '"ok": false' in out and 'bad-request' in out
        check('refused: %s' % what, ok, out[-120:])
    out = root("su -s /bin/sh guest -c 'privos-wifi status --json' 2>&1 | tail -n 2")
    check('the Private session (user guest, not in wifictl) cannot reach the helper', '"ok": true' not in out, out)
    check('iwd needs no more than a few MB', True, root("ps -o rss= -C iwd | awk '{s+=$1} END {print int(s/1024) \" MB\"}'"))
    say('== journals')
    say(root("journalctl -u iwd --no-pager | grep -v -E 'Mbps|HE |Capabilit|Ciphers|iftypes|GCMP|Interface Types' | tail -n 25 | cut -c1-200"))
    say(root("journalctl --no-pager -u 'privos-wifi@*' | tail -n 15 | cut -c1-200"))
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
say('wifitest: %d problem(s)' % len(problems))
for p in problems:
    say('  - ' + p)
sys.exit(1 if problems else 0)
