#!/usr/bin/env python3
"""Renders parts of the PrivOS shell (Quickshell QML) on the host into PNG files: a fast loop for the QML (seconds instead
of an image build + VM boot). Quickshell runs on Qt's "offscreen" platform inside a private D-Bus session, the pictures
come from grabToImage - no compositor, nothing appears on the user's screen and nothing of the user's session is touched.

    python3 -I tools/shellpreview.py OUTDIR [--scenario NAME ...] [--size 1280x800] [--lang de] [--wait 4]

Scenarios (what the fake gateway handler answers and which kind of session it is):
  gateway           Gateway desktop, Tor connected, circuits, apps (Discord uses the VPN)
  gateway-boot      Gateway desktop while Tor is still connecting (35 %)
  gateway-offline   Gateway desktop, the handler does not answer
  gateway-ask       the same, asking for root's password: an app wants to use the VPN
  private           bar of a Private (guest) session
  desktop           bar of the strict Desktop
  desktop-mic       the bar while a program records with the microphone (red microphone), speakers at 45 %
  desktop-cast      the bar while two apps see the screen, with the card that says so
  desktop-locked    the bar while two locked apps run behind the app lock
  applock           the question for the PIN of a locked app; applock-wrong: after a wrong one, applock-wait: after too many, applock-settings: for the settings of the lock
  desktop-music     the bar while a program plays music; music: with the music card open (two programs)
  shot              the screenshot editor with a picture that something was drawn on; it also makes the finished picture (shot-made-*.png) and compares it,
                    pixel by pixel, with the one it began with. desktop-shot: the card after a screenshot
  desktop-wifi      the bar of a computer with Wi-Fi (three bars)
  desktop-laptop[-charging|-low]   the same on a laptop: the battery in the bar (64 % on battery, 23 % charging, 9 % nearly empty)
  settings[-PAGE][-gateway]   the Settings window, e.g. settings-display (two screens), settings-display1 (one screen), settings-input,
                    settings-network-gateway, settings-power-laptop, settings-network-wifi (the Wi-Fi card; -ask: a password is asked for,
                  -off: Wi-Fi switched off, -many: a long list), settings-network-wifi-guest (the Private session), settings-vpn (nothing set up; -on, -off, -silent: the
                    server does not answer, -places: with Mullvad's list, -on-hop: two servers in a row, -on-chain: seven, -daita: with DAITA, -on-places-choose: somebody is choosing, -on-ask: asks for root's password, -behind: a gateway VM, -guest),
                    settings-apps (Tor, the VPN or nothing, app by app; -novpn: no VPN is on, -ask: asks for root's password, -guest), settings-watch (the net watcher; -behind, -guest), settings-privacy-pin (the app lock
                    with a PIN and two apps), settings-updates (never looked; -new, -get, -part, -ready, -installed, -newest, -nokey, -guest); PAGE = display power appearance input notify privacy network language system shortcuts
                    any of them with "-end": scrolled to the end of the page; settings-display-night: with the night light;
                    settings-display-card: the graphics card draws, -gfxbad: its driver has crashed, -gfxsafe: started with safe graphics
  apps[-PAGE]       the Apps window with a fake helper (fake apps; nothing is downloaded): apps (Discover with the categories), apps-search,
                    apps-category, apps-nosource, apps-nolist, apps-installed, apps-updates, apps-downloads, apps-sources, apps-app (an app that
                    is not installed: size and what it may do), apps-app-installed (with the switches), apps-app-risky (very high access),
                    apps-app-x11 (an app that has no window here)
  files-flow        no picture: a scripted run of the Files window's own logic (unlock, copy into the vault and out, move, rename, delete,
                    search, lock, close and open again) against the real helper; prints FLOW-OK / FLOW-FAIL per step
  files[-X]         the Files window with the REAL helper (privos-files backend) on a made-up home folder and a made-up vault (password
                    "preview-password", all in the scratch folder): files (Documents), files-preview (a text chosen), files-preview-image,
                    files-search, files-dialog (delete?), files-job (a copy at 30 %), files-leave (copy out of the vault?), files-notice,
                    files-vault (closed vault), files-vault-open, files-vault-none (no vault yet), files-vault-private (the same in a Private session), files-vault-key (the recovery key, shown once)
                    files-logins, -logins-edit, -logins-delete, -logins-none, files-codes, -codes-qr, -codes-add, -codes-none, files-notes, -notes-write, -notes-none:
                    the pages of the vault with made-up passwords, codes and notes (vaultpreview.py)
  vault-X           the cards that use the vault without the window: vault-type (into the window in front), vault-type-locked, -search, -copy, -none (no vault),
                    vault-qr (a 2FA key on the screen), vault-qr-ask (the vault is locked), -saved, -many, -empty
  vault-flow        no picture: a scripted run that presses the keys and buttons of these pages and cards; prints FLOW-OK / FLOW-FAIL per step
  choose[-X]        an app asks for a file, with the real helper on the made-up home folder (choosepreview.py): choose (pictures), choose-save, choose-folder,
                    choose-files (several names into a folder), choose-app (which program?), choose-app-none, choose-access (may it do something?),
                    choose-cast (may it see the screen, or a window?), choose-cast-one, choose-cast-none
  choose-flow       no picture: a scripted run through the choosing; prints FLOW-OK / FLOW-FAIL per step
  share[-X]         photos from the phone and files over Tor (sharepreview.py): share-phone (the code), -phone-here (photos arrive), -phone-vault, -phone-cable, -phone-off
                    (no network), share-send, -send-known (a friend loads), -send-over (everything was loaded), -send-off (no Tor); files-menu, files-menu-empty: the right-click menu
  share-flow        no picture: a scripted run through both windows and the menu with the real programs behind them; prints FLOW-OK / FLOW-FAIL per step
  settings-spoof    the page Hardware Spoof with the real root side in a made-up root folder (spoofpreview.py): -spoof (off), -spoof-picked, -saved, -on, -on-open, -seen,
                    -failed, -vm, -guest
  spoof-flow[-failed]   no picture: a scripted run through that page; prints FLOW-OK / FLOW-FAIL per step
  settings-privacy-keystick   the card "Key of the disk" on the page Privacy, with the real root side and files as disks (keystickpreview.py): -make, -code, -old, -plain, -chip,
                    -chip-changed, -setup; use a high window (--size 1280x1900)
  keystick-flow[-old|-chip]   no picture: a scripted run through that card (-old: a disk that only a passphrase opens; -chip: the chip of the computer)
  settings-privacy-secureboot   the card "Secure Boot" on the same page, with the real root side and a made-up UEFI (securebootpreview.py): -form, -keys, -on, -unsigned, -old, -none
  secureboot-flow   no picture: a scripted run through that card
  settings-updates-apps   the card "Browser and apps" on the page Updates (newappspreview.py): -load, -wait, -held, -refused, -off, -fresh, -guest; use a high window
                    (--size 1280x1700). apps-updates-held: the Apps window with an app whose new version wants to do more
  newapps-flow      no picture: a scripted run through that card
  compile           no picture: every QML file of the shell is compiled by the engine and the errors are listed (qmllint and
                    qmlformat do NOT find everything the real engine rejects, e.g. a ';' after a nested object's '}')
The shell files are copied and patched (paths to fake files, a fake gateway-client, windows made plain); the repository
files are not changed. The applications listed are fake .desktop files: the picture never shows what the host has installed.
The layer-shell windows (bar, panels) are plain items here, so what this checks is layout, texts and QML errors, not the
compositor's behaviour; that is what the VM tests are for."""
import json, os, shlex, shutil, signal, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import choosepreview
import keystickpreview
import newappspreview
import securebootpreview
import sharepreview
import spoofpreview
import vaultpreview
SHELL = os.path.normpath(os.path.join(HERE, '..', 'branding', 'shell'))
WALL = os.path.normpath(os.path.join(HERE, '..', 'branding'))
SCRATCH = os.environ.get('PREVIEW_TMP') or tempfile.mkdtemp(prefix='shellpreview-')

FAKE_CLIENT = r'''#!/usr/bin/python3 -I
import json, os, sys, time
scenario = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scenario')).read().strip()
op = sys.argv[1] if len(sys.argv) > 1 else ''
t = time.time()
def out(o): print(json.dumps(o)); sys.exit(0 if o.get('ok') else 1)
if scenario == 'gateway-offline':
    out({'ok': False, 'error': 'no-service'})
if op == 'status':
    boot = scenario == 'gateway-boot'
    out({'ok': True, 'role': 'gateway', 'now': int(t), 'uptime': 1234, 'firewall': True,
         'uplink': {'name': 'enp0s3', 'mac': '52:54:00:12:34:56', 'ip': '10.0.2.15/24', 'up': True,
                    'rx': int(5e6 + t * 31000 % 1e9), 'tx': int(1e6 + t * 7000 % 1e9)},
         'tor': {'running': True, 'version': '0.4.9.18', 'progress': 35 if boot else 100,
                 'summary': 'Loading relay descriptors' if boot else 'Done', 'established': not boot,
                 'read': int(t * 48000 % 1e10), 'written': int(t * 9000 % 1e10), 'circuits': 0 if boot else 7,
                 'streams': 0 if boot else 12, 'bridges': False}})
if op == 'circuits':
    hop = lambda n, cc, ip: {'fp': 'ABCD1234', 'nick': n, 'ip': ip, 'cc': cc}
    out({'ok': True, 'circuits': [] if scenario == 'gateway-boot' else [
        {'id': '11', 'purpose': 'GENERAL', 'hops': [hop('Quetzalcoatl', 'de', '1.1.1.1'), hop('relayfoo', 'se', '2.2.2.2'), hop('exitbar', 'nl', '3.3.3.3')]},
        {'id': '12', 'purpose': 'GENERAL', 'hops': [hop('guardian', 'fr', '1.1.1.2'), hop('midway', 'us', '2.2.2.3'), hop('outbound', 'ch', '3.3.3.4')]},
        {'id': '14', 'purpose': 'GENERAL', 'hops': [hop('Quetzalcoatl', 'de', '1.1.1.1'), hop('hopper', 'fi', '2.2.2.4'), hop('leaver', 'is', '3.3.3.5')]}]})
if op == 'bridges-get':
    out({'ok': True, 'lines': []})
if op == 'log':
    out({'ok': True, 'log': 'Dec 23 12:00:01 Bootstrapped 5% (conn): Connecting to a relay\nDec 23 12:00:02 Bootstrapped 100% (done): Done\n'})
out({'ok': True})
'''

FAKE_HYPRCTL = r'''#!/usr/bin/python3 -I
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
scenario = open(os.path.join(here, 'scenario')).read().strip()
open(os.path.join(here, 'hyprctl-calls.log'), 'a').write(' '.join(sys.argv[1:]) + '\\n')
a = sys.argv[1:]
def mon(i, name, desc, w, h, r, x, modes, scale=1.0):
    return {'id': i, 'name': name, 'description': desc, 'width': w, 'height': h, 'refreshRate': r, 'x': x, 'y': 0, 'scale': scale,
            'transform': 0, 'disabled': False, 'mirrorOf': 'none', 'focused': i == 0, 'activeWorkspace': {'id': i + 1, 'name': str(i + 1)},
            'availableModes': modes}
A = mon(0, 'DP-1', 'Dell Inc. DELL U2723QE 7TXYZ', 2560, 1440, 143.912, 0,
        ['2560x1440@143.91Hz', '2560x1440@120.00Hz', '2560x1440@59.95Hz', '1920x1080@143.85Hz', '1920x1080@60.00Hz', '1280x720@60.00Hz'])
B = mon(1, 'HDMI-A-1', 'Samsung Electric Company S24F350 H4ZZZ', 1920, 1080, 60.0, 2560,
        ['1920x1080@60.00Hz', '1920x1080@50.00Hz', '1680x1050@59.95Hz', '1280x1024@60.02Hz', '1280x720@60.00Hz', '1024x768@60.00Hz'])
if a[:3] == ['monitors', 'all', '-j']:
    print(json.dumps([A] if scenario.startswith('settings-display1') else [A, B]))
else:
    print('ok')
'''

DESKTOP = '[Desktop Entry]\nType=Application\nName=%s\nGenericName=%s\nExec=%s\nIcon=%s\nCategories=Utility;\n'
APPS = [('discord', 'Discord', 'Chat', 'discord'), ('robloxplayer', 'Roblox Player', 'Games', 'roblox'),
        ('zen', 'Zen Browser', 'Web Browser', 'zen'), ('kitty', 'kitty', 'Terminal', 'kitty'),
        ('htop', 'htop', 'Process Viewer', 'htop'), ('vim', 'Vim', 'Text Editor', 'vim'),
        ('mpv', 'mpv Media Player', 'Video Player', 'mpv'), ('gimp', 'GIMP', 'Image Editor', 'gimp')]

# the shell of the preview: one plain window with the wallpaper and the parts of the scenario
PREVIEW_QML = '''import QtQuick
import Quickshell

ShellRoot {
    FloatingWindow {
        id: w
        implicitWidth: %(w)d
        implicitHeight: %(h)d
        color: "#000000"
        visible: true
        Item {
            id: scene
            anchors.fill: parent
            Image { anchors.fill: parent; source: "file://%(wall)s"; fillMode: Image.PreserveAspectCrop }
%(content)s
        }
        Timer {
            interval: %(wait)d
            running: true
            onTriggered: scene.grabToImage(function(r) { r.saveToFile("%(out)s"); Qt.quit(); })
        }
        Timer { interval: %(giveup)d; running: true; onTriggered: Qt.quit() }
    }
}
'''
FAKE_WIFI = r'''#!/usr/bin/python3 -I
import json, os, sys
sc = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scenario')).read().strip()
args = [a for a in sys.argv[1:] if a != '--json']
op = args[0] if args else ''
def out(o): print(json.dumps(o)); sys.exit(0 if o.get('ok') else 1)
if 'guest' in sc:
    out({'ok': False, 'error': 'no-service', 'message': 'The Wi-Fi helper does not answer.'})
off = '-off' in sc
nets = [('Home-5G', 'psk', 72, True, True), ('Neighbour', 'psk', 55, False, False), ('Cafe-Guest', 'open', 41, False, False),
        ('FRITZ!Box 7590 XY', 'psk', 33, False, False), ('Corp-WPA', '8021x', 20, False, False)]
if '-many' in sc:
    nets += [('Net-%02d' % i, 'psk', 30 - i, False, False) for i in range(1, 11)]
if op == 'status':
    out({'ok': True, 'present': True, 'rfkill': 'none', 'powered': not off, 'state': 'off' if off else 'connected', 'ssid': None if off else 'Home-5G',
         'signal': None if off else 72, 'device': 'wlan0'})
if op in ('list', 'networks'):
    out({'ok': True, 'networks': [] if off else [{'ssid': n, 'security': s, 'signal': g, 'known': k, 'connected': c} for n, s, g, k, c in nets]})
if op in ('saved', 'known'):
    out({'ok': True, 'known': [{'ssid': 'Home-5G', 'security': 'psk', 'auto': True}, {'ssid': 'Old-Flat', 'security': 'psk', 'auto': True}]})
if op in ('raw', 'connect', 'scan', 'disconnect', 'forget', 'on', 'off'):
    sys.stdin.readline() if op == 'raw' else None
    out({'ok': True})
out({'ok': False, 'error': 'bad-request'})
'''
FAKE_VPN = r'''#!/usr/bin/python3 -I
import json, os, sys, time
sc = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scenario')).read().strip()
op = sys.argv[1] if len(sys.argv) > 1 else ''
def out(o): print(json.dumps(o)); sys.exit(0 if o.get('ok') else 1)
if 'guest' in sc:
    out({'ok': False, 'error': 'no-service'})
now = int(time.time())
if op == 'places':
    if '--cached' in sys.argv and not any(k in sc for k in ('-places', '-hop', '-chain')):
        out({'ok': False, 'error': 'no-net'})
    towns = (('Austria', 'Vienna', 6, 'at-vie'), ('Finland', 'Helsinki', 9, 'fi-hel'), ('Sweden', 'Gothenburg', 12, 'se-got'), ('Sweden', 'Malmö', 20, 'se-mma'), ('Switzerland', 'Zurich', 14, 'ch-zrh'))
    out({'ok': True, 'places': [{'country': c, 'city': t, 'servers': n} for c, t, n, _ in towns], 'ports': [[53, 53], [123, 123], [4000, 33433], [33565, 51820], [52001, 60000]],
         'servers': [{'name': '%s-wg-%03d' % (s, i + 1), 'country': c, 'city': t, 'own': s[:2] in ('se', 'fi') and i % 3 > 0, 'daita': s in ('se-got', 'ch-zrh') and i < 4} for c, t, n, s in towns for i in range(n)]})
if op == 'status':
    on, there = '-on' in sc or '-silent' in sc, '-on' in sc or '-silent' in sc or '-off' in sc
    way = [('se-mma-wg-001', 'Malmö, Sweden')] if there else [('', '')]              # -hop: two servers, -chain: seven, the third one is silent (-silent); -daita
    if '-hop' in sc: way.insert(0, ('ch-zrh-wg-003', 'Zurich, Switzerland'))
    if '-chain' in sc: way[:0] = [('ch-zrh-wg-003', 'Zurich, Switzerland'), ('at-vie-wg-002', 'Vienna, Austria'), ('fi-hel-wg-004', 'Helsinki, Finland'), ('se-got-wg-002', 'Gothenburg, Sweden'), ('at-vie-wg-005', 'Vienna, Austria'), ('ch-zrh-wg-008', 'Zurich, Switzerland')]
    n = (len(way) + 1) // 2
    tunnels = [now - (9 + 7 * i if not '-silent' in sc or i == 0 and n > 1 else 900) for i in range(n)] if on else []
    out({'ok': True, 'mode': 'gateway' if '-behind' in sc else 'standalone', 'set': there, 'on': on, 'now': now, 'name': way[-1][0], 'place': way[-1][1], 'hops': [{'name': a, 'place': p, 'tunnel': i // 2} for i, (a, p) in enumerate(way[:-1])],
         'endpoint': '192.0.2.1' if there else '', 'port': 51820 if there else 0, 'chosen_port': 0, 'daita': ('on' if on else 'off') if '-daita' in sc else '', 'extra': 21700000 if on and '-daita' in sc else 0,
         'tunnels': tunnels, 'address': '10.0.0.2' if there else '', 'tunnel': on,
         'dns': ('100.64.0.7' if '-hop' in sc else '10.64.0.1') if there else '', 'until': '2027-01-26' if there else '',
         'handshake': tunnels[-1] if on else 0, 'rx': 48200000 if on else 0, 'tx': 6100000 if on else 0})
for l in sys.stdin: pass
out({'ok': False, 'error': 'bad-password'})
'''
FAKE_UPDATE = r'''#!/usr/bin/python3 -I
import json, os, sys, time
sc = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scenario')).read().strip()
now, MB = int(time.time()), 1 << 20
if 'guest' in sc:
    print(json.dumps({'ok': False, 'error': 'no-service'})); sys.exit()
o = {'ok': True, 'version': '0.1.0', 'build': 1798300000, 'other': 0, 'other_next': False, 'other_new': False, 'source': 'https://example.org/releases', 'key': '-nokey' not in sc, 'checked': 0, 'offer': None,
     'newer': False, 'job': '', 'have': 0, 'ready': False, 'speed': 0, 'error': ''}
offer = {'version': '0.2.0', 'build': 1799000000, 'file': 'privos-0.2.0-x86_64.update', 'size': 1112 * MB, 'sha256': '0' * 64, 'tag': 'v0.2.0',
         'notes': ['A VPN can run in front of Tor (Settings > VPN).', 'New versions can be downloaded and installed here.', 'The browser is up to date again.']}
if any(k in sc for k in ('-new', '-get', '-part', '-ready')):
    o.update(offer=offer, newer=True, checked=now - 60)
if '-get' in sc: o.update(job='get', have=412 * MB, speed=1840000)
if '-part' in sc: o.update(have=412 * MB, error='no-net', failed='get')
if '-ready' in sc: o.update(have=1112 * MB, ready=True)
if '-installed' in sc: o.update(offer=offer, checked=now - 60, other=1799000000, other_next=True, other_new=True)
if '-newest' in sc: o.update(offer=dict(offer, build=1798300000), checked=now - 86400 * 9, other=1797000000)
print(json.dumps(o))
'''
# privos-net (branding/apps/client.py): Discord uses the VPN, one app is blocked
FAKE_NET = r'''#!/usr/bin/python3 -I
import json, os, sys
sc = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scenario')).read().strip()
if 'guest' in sc or sc == 'private':
    print(json.dumps({'ok': False, 'error': 'no-service'})); sys.exit(1)
if sys.argv[1:2] == ['watch']:
    import math, time
    n = 0
    def server(name, port, down, up, live=True, ip='203.0.113.7'): return {'name': name, 'port': port, 'ip': '' if name else ip, 'via': 'tor', 'down': int(down), 'up': int(up), 'live': live}
    while True:
        n += 1
        w = 0.5 + 0.5 * math.sin(n / 5.0)
        zen = [server('news.example.org', 443, 3.1e6 + 90000 * n, 84000 + 900 * n), server('images.example.net', 443, 12.4e6, 61000), server('fonts.example.com', 443, 310000, 9000, False), server('ads.tracker.example', 443, 88000, 41000),
               server('', 8443, 1200, 900, False), server('update.example.org', 443, 5400, 2100, False)]
        print(json.dumps({'ok': True, 'vpn': True, 'mode': 'gateway' if '-behind' in sc else 'standalone', 'apps': [
            {'id': '', 'net': 'tor', 'blocked': False, 'running': False, 'up': 900, 'down': 2100, 'up_rate': 0, 'down_rate': 0, 'servers': [server('', 80, 2100, 900, False)]},
            {'id': 'discord', 'net': 'vpn', 'blocked': False, 'running': True, 'up': 5e6, 'down': 9e6, 'up_rate': int(96000 * w), 'down_rate': int(120000 * (1 - w) + 30000),
             'servers': [server('gateway.chat.example', 443, 1.2e6, 220000), server('voice7.chat.example', 50003, 7.4e6 + 60000 * n, 4.6e6 + 48000 * n)]},
            {'id': 'mygame', 'net': 'vpn', 'blocked': True, 'running': True, 'up': 0, 'down': 0, 'up_rate': 0, 'down_rate': 0, 'servers': []},
            {'id': 'zen', 'net': 'tor', 'blocked': False, 'running': True, 'up': 2e5, 'down': 16e6, 'up_rate': int(9000 * w), 'down_rate': int(640000 * w), 'servers': zen}]}), flush=True)
        time.sleep(0.05)
print(json.dumps({'ok': True, 'mode': 'standalone', 'vpn': 'novpn' not in sc, 'running': {'discord': 1, 'zen': 1},
                  'apps': {'discord': {'net': 'vpn', 'blocked': False}, 'mygame': {'net': 'vpn', 'blocked': True}}}))
'''
FAKE_APPS = r'''#!/usr/bin/python3 -I
# a fake `privos-flatpak backend`: answers the Apps window with invented apps (no flatpak, no network)
import json, os, sys, threading, time
sc = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'scenario')).read().strip()
lock = threading.Lock()
def send(o):
    with lock:
        sys.stdout.write(json.dumps(o) + '\n'); sys.stdout.flush()
def P(i, level, arg='', mode='', ov=None):
    return {'id': i, 'level': level, 'arg': arg, 'mode': mode, 'ov': ov or ['share', i]}
RISKY = [P('escape', 'critical', 'org.freedesktop.Flatpak', 'talk', ['talk', 'org.freedesktop.Flatpak']), P('fs-home', 'critical', 'home', 'rw', ['filesystem', 'home']),
         P('audio', 'medium', '', '', ['socket', 'pulseaudio']), P('pipewire', 'medium', 'xdg-run/pipewire-0', 'rw', ['filesystem', 'xdg-run/pipewire-0']),
         P('network', 'medium', '', '', ['share', 'network']), P('gpu', 'low', '', '', ['device', 'dri']), P('x11', 'low', '', '', ['socket', 'x11']), P('wayland', 'low', '', '', ['socket', 'wayland'])]
OLD = [P('x11', 'medium', '', 'only', ['socket', 'x11']), P('audio', 'medium', '', '', ['socket', 'pulseaudio']), P('gpu', 'low', '', '', ['device', 'dri'])]
CALM = [P('fs-xdg', 'medium', 'xdg-pictures', 'rw', ['filesystem', 'xdg-pictures']), P('gpu', 'low', '', '', ['device', 'dri']), P('wayland', 'low', '', '', ['socket', 'wayland']),
        P('ipc', 'low', '', '', ['share', 'ipc'])]
def app(i, name, summary, dev, cats, verified, ver, icon=''):
    return {'id': i, 'ref': 'app/%s/x86_64/stable' % i, 'name': name, 'summary': summary, 'developer': dev, 'icon': icon, 'categories': cats,
            'verified': verified, 'remote': 'flathub', 'version': ver}
APPS = [app('org.example.PixelPaint', 'Pixel Paint', 'Draw and edit pictures', 'Example Studio', ['Graphics'], True, '2.4.1'),
        app('org.example.Notebook', 'Notebook', 'Notes that stay on your computer', 'A. Writer', ['Office', 'Utility'], True, '1.9'),
        app('org.example.SoundMixer', 'Sound Mixer', 'Mix and record audio', 'Open Audio Group', ['AudioVideo', 'Audio'], False, '0.8.2'),
        app('org.example.ChessClub', 'Chess Club', 'Play chess against the computer', 'Board Games e.V.', ['Game'], False, '5.0'),
        app('org.example.TextEdit', 'Text Edit', 'A small text editor', 'Example Studio', ['Utility', 'Development'], True, '3.2.0'),
        app('org.example.PhotoFrame', 'Photo Frame', 'Look at your pictures', 'Lena K.', ['Graphics'], False, '1.1'),
        app('org.example.WeatherWindow', 'Weather Window', 'The weather, without an account', 'Open Sky', ['Utility'], False, '4.4'),
        app('org.example.TermPlus', 'Terminal Plus', 'A terminal with tabs', 'Example Studio', ['System', 'Development'], True, '0.20.1')]
FULL = {a['id']: dict(a, runtime='org.freedesktop.Platform/x86_64/24.08', kind='desktop-application', homepage='https://example.invalid/' + a['id'].split('.')[-1].lower(),
                      license='GPL-3.0-or-later', keywords=[], icon_big='', date=0, verified_by='example.invalid' if a['verified'] else '',
                      description='This is an invented app for the picture of the Apps window.\n\n• it does nothing\n• it is not on any store') for a in APPS}
INSTALLED = [dict(id='org.example.Notebook', name='Notebook', version='1.9', branch='stable', remote='flathub', size=48200000, ref='app/org.example.Notebook/x86_64/stable', kind='app', options=''),
             dict(id='org.example.TextEdit', name='Text Edit', version='3.2.0', branch='stable', remote='flathub', size=21300000, ref='app/org.example.TextEdit/x86_64/stable', kind='app', options=''),
             dict(id='org.example.ChessClub', name='Chess Club', version='5.0', branch='stable', remote='flathub', size=96700000, ref='app/org.example.ChessClub/x86_64/stable', kind='app', options=''),
             dict(id='org.freedesktop.Platform', name='Freedesktop Platform', version='', branch='24.08', remote='flathub', size=612000000, ref='runtime/org.freedesktop.Platform/x86_64/24.08', kind='runtime', options=''),
             dict(id='org.freedesktop.Platform.GL.default', name='Mesa', version='', branch='24.08', remote='flathub', size=388000000, ref='runtime/org.freedesktop.Platform.GL.default/x86_64/24.08', kind='runtime', options='')]
if 'installed' in sc or sc == 'apps-updates':
    pass
elif sc in ('apps', 'apps-search', 'apps-category', 'apps-app', 'apps-app-x11', 'apps-app-risky', 'apps-app-confirm', 'apps-nolist', 'apps-nosource', 'apps-sources', 'apps-downloads'):
    INSTALLED = INSTALLED[:0] if sc in ('apps-nosource', 'apps-nolist') else INSTALLED[:1] + INSTALLED[3:4]
KEY = {'fingerprint': '6E5C05D979C76DAF93C081354184DD4D907A7CAE', 'uid': 'Flathub Repo Signing Key', 'valid_until': 1812000000}
REMOTES = [] if sc == 'apps-nosource' else [{'name': 'flathub', 'url': 'https://dl.flathub.org/repo/', 'options': '', 'title': 'Flathub', 'keys': [KEY]}]
CATS = [['Utility', 61], ['Game', 54], ['Graphics', 38], ['AudioVideo', 33], ['Development', 29], ['Network', 27], ['Office', 22], ['Education', 17], ['Science', 14], ['System', 9]]
def status():
    return {'flatpak': 'Flatpak 1.18.6', 'bwrap': 'bubblewrap 0.13.1', 'userns': {'usable': True, 'max': 7743}, 'installation': '/home/user/.local/share/flatpak', 'guest': False,
            'role': 'desktop', 'installed': {'apps': 2, 'runtimes': 2}, 'remotes': REMOTES, 'problems': []}
JOBS = []
def job(i, kind, title, ref, st, pct, speed='', line='', err=''):
    return {'id': i, 'kind': kind, 'title': title, 'ref': ref, 'remote': 'flathub', 'state': st, 'percent': pct, 'speed': speed, 'line': line, 'error': err,
            'item': [1, 2], 'attempts': 1, 'started': 0, 'finished': 0}
if sc == 'apps-downloads':
    JOBS = [job(1, 'install', 'Pixel Paint', 'app/org.example.PixelPaint/x86_64/stable', 'running', 42, '2.4 MB/s', 'Installing 1/2'),
            job(2, 'install', 'Sound Mixer', 'app/org.example.SoundMixer/x86_64/stable', 'queued', 0),
            job(3, 'update', 'All apps', '', 'failed', 17, '', '', 'error: Unable to connect to dl.flathub.org: the connection was closed'),
            job(4, 'uninstall', 'Weather Window', 'app/org.example.WeatherWindow/x86_64/stable', 'done', 100)]
def answer(req):
    c = req.get('cmd')
    if c in ('hello',): return {'version': 1}
    if c == 'status': return status()
    if c == 'remotes': return REMOTES
    if c == 'catalog': return {'count': 0 if sc in ('apps-nosource', 'apps-nolist') else 408, 'categories': [] if sc in ('apps-nosource', 'apps-nolist') else CATS, 'have': sc not in ('apps-nosource', 'apps-nolist')}
    if c == 'search':
        q, cat = (req.get('q') or '').lower(), req.get('category') or ''
        return [a for a in APPS if (not cat or cat in a['categories']) and (not q or q in a['name'].lower() or q in a['summary'].lower())]
    if c == 'app':
        a = FULL.get(req.get('app'))
        if a is None: raise KeyError('this app is not in the catalog')
        return a
    if c == 'installed': return INSTALLED
    if c == 'perms':
        eff = [p for p in RISKY if p['id'] != 'x11'] if sc == 'apps-app-installed' else CALM
        own = RISKY if sc == 'apps-app-installed' else CALM
        return {'own': own, 'effective': eff, 'override': {'sockets': ['!x11']} if sc == 'apps-app-installed' else {}, 'worst': 3 if sc == 'apps-app-installed' else 1}
    if c == 'app_remote':
        perms = RISKY if sc in ('apps-app-risky', 'apps-app-confirm') else OLD if sc == 'apps-app-x11' else CALM
        return {'ref': req.get('ref'), 'download_size': 41800000, 'installed_size': 118000000, 'runtime': 'org.freedesktop.Platform/x86_64/24.08', 'commit': 'abc', 'date': '',
                'permissions': {'own': perms, 'effective': perms, 'override': {}, 'worst': 3 if sc in ('apps-app-risky', 'apps-app-confirm') else 1}}
    if c == 'updates':
        return {'errors': [], 'updates': [dict(id='org.example.Notebook', ref='app/org.example.Notebook/x86_64/stable', remote='flathub', download_size=3200000, installed_size=48500000, name='Notebook'),
                dict(id='org.freedesktop.Platform', ref='runtime/org.freedesktop.Platform/x86_64/24.08', remote='flathub', download_size=88000000, installed_size=612000000, name='Freedesktop Platform')]}
    if c == 'jobs': return JOBS
    return True
send({'event': 'ready', 'version': 1})
for j in JOBS: send({'event': 'job', 'job': j})
for line in sys.stdin:
    req = json.loads(line)
    try: send({'id': req['id'], 'ok': True, 'data': answer(req)})
    except Exception as e: send({'id': req['id'], 'ok': False, 'error': str(e)})
'''
CONTENT = {
    'spoof-flow': '        SpoofFlow { anchors.fill: parent }\n',
    'spoof-flow-failed': '        SpoofFlow { anchors.fill: parent }\n',
    'keystick-flow': '        KeystickFlow { anchors.fill: parent }\n',
    'newapps-flow': '        NewAppsFlow { anchors.fill: parent }\n',
    'keystick-flow-old': '        KeystickFlow { anchors.fill: parent }\n',
    'keystick-flow-chip': '        KeystickFlow { anchors.fill: parent }\n',
    'secureboot-flow': '        SecureBootFlow { anchors.fill: parent }\n',
    'gateway': '        GatewayPanel { anchors.fill: parent }\n        Bar { width: parent.width }\n',
    'private': '        DesktopSummary { x: 20; y: Theme.bar + 20; width: implicitWidth; height: implicitHeight }\n        DesktopText { x: parent.width - width - 20; y: Theme.bar + 20; width: implicitWidth; height: implicitHeight; maxHeight: parent.height - Theme.bar - 40 }\n        Bar { width: parent.width }\n',
    'desktop': '        DesktopSummary { x: 20; y: Theme.bar + 20; width: implicitWidth; height: implicitHeight; Component.onCompleted: Net.refresh() }\n        DesktopText { x: parent.width - width - 20; y: Theme.bar + 20; width: implicitWidth; height: implicitHeight; maxHeight: parent.height - Theme.bar - 40 }\n        Bar { width: parent.width }\n',
    'applock': '        Bar { width: parent.width }\n        Rectangle { anchors.fill: parent; color: "black"; opacity: 0.6 }\n        AppLockCard { anchors.centerIn: parent }\n',
    'desktop-cast': '        Bar { width: parent.width }\n        CastList { x: parent.width - width - Theme.gap; y: Theme.bar + Theme.gap }\n',
    'music': '        Bar { width: parent.width }\n        MediaCard { x: parent.width - width - Theme.gap; y: Theme.bar + Theme.gap }\n',
    'shot': '        Rectangle { anchors.fill: parent; color: Theme.bg }\n        ShotEditor { id: shot; anchors.fill: parent; file: "@ROOT@/screenshot-2026-01-31-120000.png"; tool: "arrow"\n'
            '            Timer { interval: 900; running: true; onTriggered: { shot.steps = @STEPS@; shot.make("@OUT@", ok => console.log(ok ? "SHOT-OK" : "SHOT-FAILED")); } } }\n',
    'settings': '        Rectangle { anchors.fill: parent; color: Theme.bg }\n        SettingsView { anchors.fill: parent }\n',
    'apps': '        Rectangle { anchors.fill: parent; color: Theme.bg }\n        AppsView { anchors.fill: parent }\n',
    'files': '        Rectangle { anchors.fill: parent; color: Theme.bg }\n        FilesView { anchors.fill: parent; store: Vault.store }\n',
}


FILES_DIR = os.path.normpath(os.path.join(HERE, '..', 'branding', 'files'))
FILES_BIN = os.path.join(FILES_DIR, 'bin', 'privos-files')
FILES_PASSWORD = 'preview-password'
FILES_LSBLK = r"""#!/bin/sh
cat <<EOF
{"blockdevices": [
 {"name": "sda", "label": null, "size": 500107862016, "rm": false, "hotplug": false, "type": "disk", "fstype": null, "mountpoints": ["/"], "model": "Example SSD", "children": [
  {"name": "sda1", "label": null, "size": 500000000000, "rm": false, "hotplug": false, "type": "part", "fstype": "ext4", "mountpoints": ["/"]}]},
 {"name": "sdb", "label": null, "size": 16000000000, "rm": true, "hotplug": true, "type": "disk", "fstype": null, "mountpoints": [null], "model": "Example Stick", "children": [
  {"name": "sdb1", "label": "HOLIDAY", "size": 15999000000, "rm": true, "hotplug": true, "type": "part", "fstype": "vfat", "mountpoints": ["@STICK@"]}]},
 {"name": "sdc", "label": null, "size": 64000000000, "rm": true, "hotplug": true, "type": "disk", "fstype": null, "mountpoints": [null], "model": "Spare Stick", "children": [
  {"name": "sdc1", "label": "BACKUP", "size": 63999000000, "rm": true, "hotplug": true, "type": "part", "fstype": "ext4", "mountpoints": [null]}]}]}
EOF
"""


FILES_FLOW = r"""
    // ---- the scripted flow of the preview tool (--scenario files-flow): it drives this window's logic against the real helper,
    // and prints FLOW-OK / FLOW-FAIL lines for the tool to count
    property int flowAt: -1
    property int flowWaited: 0
    property bool flowStarted: false
    property int flowFailed: 0
    property int flowExits: 0
    property int flowMark: 0
    property var flowData: null
    function flowHas(name) { return root.rows.some(r => r.name === name); }
    function flowPick(names) { root.selected = root.rows.filter(r => names.indexOf(r.name) >= 0).map(r => r.path); }
    function flowAsk(cmd, params) { flowData = null; root.request(cmd, params, (ok, d) => { root.flowData = { ok: ok, d: d }; }); }
    function flowIn(dir) { return root.loaded && root.path === dir && !root.listing; }
    function flowReport(name, ok, extra) {
        console.log((ok ? "FLOW-OK " : "FLOW-FAIL ") + name + (ok ? "" : "  -- " + extra));
        if (!ok) flowFailed++;
    }
    readonly property string flowDocs: root.home + "/Documents"
    readonly property string flowPics: root.home + "/Pictures"
    readonly property string flowDown: root.home + "/Downloads"
    readonly property var flowSteps: [
        { name: "start: the folder it was asked for is shown, the vault is locked", until: () => flowIn(flowDocs) && flowHas("notes.txt"),
          check: () => (root.area === "open" && root.vaultState === "locked") || ("area=" + root.area + " vault=" + root.vaultState) },
        { name: "places: the standard folders and the two sticks (one mounted)", until: () => root.devices.length > 0,
          check: () => (root.folders.length >= 3 && root.devices.length === 2 && root.devices.some(d => d.mounted && d.name === "HOLIDAY") && root.devices.some(d => !d.mounted)) || JSON.stringify(root.devices) },
        { name: "a wrong password is refused and says so", run: () => { root.goVault(); root.unlock("wrong password here", false); },
          until: () => !root.working && root.lockError !== "",
          check: () => (root.vaultState === "locked" && root.lockPage && root.lockError === "Wrong password.") || root.lockError },
        { name: "the right password opens the vault", run: () => root.unlock("preview-password", false),
          until: () => root.vaultState === "open" && flowIn("/"),
          check: () => (root.area === "vault" && flowHas("Letters") && flowHas("Photos") && !root.lockPage && root.lockError === "") || JSON.stringify(root.rows.map(r => r.name)) },
        { name: "go to Documents", run: () => root.go("open", flowDocs), until: () => flowIn(flowDocs) && flowHas("notes.txt") },
        { name: "copy two files", run: () => { flowPick(["notes.txt", "budget.csv"]); root.copySelected(false); },
          check: () => (root.clip.items.length === 2 && !root.clip.move) || JSON.stringify(root.clip) },
        { name: "go into a folder of the vault", run: () => root.go("vault", "/Letters"), until: () => flowIn("/Letters") && flowHas("to-the-bank.txt") },
        { name: "paste them into the vault", run: () => root.paste(), until: () => root.job === null && flowHas("budget.csv") && flowHas("notes.txt") && root.notice !== "",
          check: () => (root.noticeTone === "good" && root.notice.indexOf("Copied 2") === 0) || root.notice },
        { name: "what is in the vault reads back as it was", run: () => flowAsk("preview", { area: "vault", path: "/Letters/notes.txt" }), until: () => flowData !== null,
          check: () => (flowData.ok && flowData.d.kind === "text" && flowData.d.text.indexOf("Shopping list") === 0) || JSON.stringify(flowData) },
        { name: "pasting again does not replace: the name gets (2)", run: () => root.paste(), until: () => root.job === null && flowHas("notes (2).txt") },
        { name: "new folder: asks for a name", run: () => root.askNewFolder(),
          check: () => (root.dialog.kind === "mkdir" && root.dialog.value === "New folder") || JSON.stringify(root.dialog) },
        { name: "new folder: made", run: () => root.submitDialog("Taxes"), until: () => flowHas("Taxes") && root.dialog.kind === "" },
        { name: "rename a folder", run: () => { flowPick(["Taxes"]); root.askRename(); root.submitDialog("Taxes 2025"); }, until: () => flowHas("Taxes 2025") && !flowHas("Taxes") },
        { name: "rename onto a name that is taken: refused, the question stays", run: () => { flowPick(["Taxes 2025"]); root.askRename(); root.submitDialog("notes.txt"); },
          until: () => root.dialog.kind === "rename" && root.dialog.error !== "",
          check: () => root.dialog.error === "Something with that name is there already." || root.dialog.error },
        { name: "close that question", run: () => root.closeDialog(), check: () => root.dialog.kind === "" },
        { name: "delete: asks first", run: () => { flowPick(["Taxes 2025"]); root.askDelete(); },
          check: () => (root.dialog.kind === "delete" && root.dialog.danger === true) || JSON.stringify(root.dialog) },
        { name: "delete: done", run: () => root.submitDialog(""), until: () => !flowHas("Taxes 2025") && root.notice !== "",
          check: () => root.notice.indexOf("Deleted 1") === 0 || root.notice },
        { name: "go to the vault folder again, take a file out", run: () => root.go("vault", "/Letters"), until: () => flowIn("/Letters") && flowHas("notes.txt") },
        { name: "copy out of the vault, to Downloads", run: () => { flowPick(["notes.txt"]); root.copySelected(false); root.go("open", flowDown); }, until: () => flowIn(flowDown) },
        { name: "leaving the vault asks first (nothing is copied yet)", run: () => root.paste(),
          check: () => (root.dialog.kind === "leave" && root.job === null && !flowHas("notes.txt")) || JSON.stringify(root.dialog) },
        { name: "... and then it is copied, as plain files", run: () => root.submitDialog(""), until: () => root.job === null && flowHas("notes.txt") && root.notice !== "",
          check: () => root.notice.indexOf("Copied 1") === 0 || root.notice },
        { name: "go to Documents for a move", run: () => root.go("open", flowDocs), until: () => flowIn(flowDocs) && flowHas("todo.md") },
        { name: "cut a file, go to Pictures", run: () => { flowPick(["todo.md"]); root.copySelected(true); root.go("open", flowPics); }, until: () => flowIn(flowPics) },
        { name: "paste: moved", run: () => root.paste(), until: () => root.job === null && flowHas("todo.md") && root.notice !== "",
          check: () => (root.notice.indexOf("Moved 1") === 0 && root.clip.items.length === 0) || root.notice },
        { name: "... and it is gone from where it was", run: () => root.go("open", flowDocs), until: () => flowIn(flowDocs) && flowHas("notes.txt"), check: () => !flowHas("todo.md") },
        { name: "search finds by a part of the name, in the folders below", run: () => root.search("rep"), until: () => root.results !== null,
          check: () => (root.results.some(r => r.name === "report-2026.txt") && root.results.every(r => r.name.toLowerCase().indexOf("rep") >= 0)) || JSON.stringify(root.results.map(r => r.name)) },
        { name: "search: cleared", run: () => root.clearSearch(), check: () => root.results === null && root.query === "" },
        { name: "hidden files show when asked", run: () => { root.showHidden = true; }, until: () => flowHas(".hidden-settings") },
        { name: "... and hide again", run: () => { root.showHidden = false; }, check: () => !flowHas(".hidden-settings") },
        { name: "sort by size: folders first, then small to large", run: () => root.sortBy("size"),
          check: () => { const r = root.rows; const fs = r.filter(x => x.kind === "file").map(x => x.size); return (r[0].kind === "dir" && fs.every((v, i) => i === 0 || fs[i - 1] <= v)) || JSON.stringify(fs); } },
        { name: "... and again: large to small", run: () => root.sortBy("size"),
          check: () => { const fs = root.rows.filter(x => x.kind === "file").map(x => x.size); return fs.every((v, i) => i === 0 || fs[i - 1] >= v) || JSON.stringify(fs); } },
        { name: "... back to the name", run: () => { root.sortBy("name"); }, check: () => root.sortKey === "name" },
        { name: "the folder of the vault cannot be deleted from the open area", run: () => root.go("open", root.parentOf(root.vaultPath)), until: () => flowIn(root.parentOf(root.vaultPath)) && flowHas("vault") },
        { name: "... it is refused", run: () => { flowPick(["vault"]); root.askDelete(); root.submitDialog(""); }, until: () => root.notice !== "",
          check: () => (root.notice.indexOf("folder of the vault") > 0 && root.noticeTone === "bad") || root.notice },
        { name: "... and it is still there", run: () => root.refresh(), until: () => flowHas("vault") },
        { name: "go into the vault, mark the count of lock events", run: () => { root.go("vault", "/Letters"); root.flowMark = root.flowExits; }, until: () => flowIn("/Letters") },
        { name: "locking the screen locks the vault at once", run: () => { Session.locked = true; },
          check: () => (root.vaultState === "locked" && root.lockPage && root.rows.length === 0 && root.preview === null) || root.vaultState },
        { name: "... the helper (and the key with it) is gone, a new one starts", until: () => root.flowExits > root.flowMark && root.ready, check: () => root.vaultState === "locked" },
        { name: "unlock again: everything is still there", run: () => { Session.locked = false; root.unlock("preview-password", false); }, until: () => root.vaultState === "open" && flowIn("/Letters") && flowHas("notes.txt"),
          check: () => (flowHas("notes (2).txt") && flowHas("tax-2025.txt")) || JSON.stringify(root.rows.map(r => r.name)) },
        { name: "idle: what the person does counts, the timer (cut to 1.5 s here, 10 minutes for real) keeps being pushed back", run: () => { root.flowMark = root.flowExits; idleLock.interval = 1500; idleLock.restart(); },
          until: () => { root.touch(); return root.flowWaited >= 3200; }, check: () => root.vaultState === "open" || root.vaultState },
        { name: "idle: a copy that runs keeps the vault open, too", run: () => { root.job = ({ id: 99, move: false, files: 1, bytes: 1, total_files: 2, total_bytes: 2, name: "x" }); idleLock.interval = 800; idleLock.restart(); },
          until: () => root.flowWaited >= 2500, check: () => (root.vaultState === "open" && root.job !== null) || root.vaultState },
        { name: "idle: a recovery key that is shown keeps the vault open (it is shown once: it must not vanish while it is written down)", run: () => { root.job = null; root.recoveryKey = "ABCD-EFGH-IJKL"; idleLock.restart(); },
          until: () => root.flowWaited >= 2500, check: () => (root.vaultState === "open" && root.recoveryKey !== "" && root.lockPage) || root.vaultState },
        { name: "idle: when nothing runs and nothing is shown, the vault locks by itself", run: () => { root.recoveryKey = ""; }, until: () => root.vaultState === "locked",
          check: () => (root.lockPage && root.rows.length === 0 && root.preview === null && root.notice.indexOf("Nothing was done") === 0) || (root.vaultState + " / " + root.notice) },
        { name: "... the helper (and the key with it) is gone, a new one starts", run: () => { idleLock.interval = 600000; }, until: () => root.flowExits > root.flowMark && root.ready, check: () => root.vaultState === "locked" },
        { name: "unlock once more: everything is still there", run: () => root.unlock("preview-password", false), until: () => root.vaultState === "open" && flowIn("/Letters") && flowHas("notes.txt"),
          check: () => (flowHas("notes (2).txt") && flowHas("tax-2025.txt")) || JSON.stringify(root.rows.map(r => r.name)) },
        { name: "closing the window ends the helper", run: () => { Session.filesOpen = false; }, until: () => !helper.running,
          check: () => root.vaultState === "unknown" && root.recoveryKey === "" },
        { name: "opened again: the vault is locked, the open area shows", run: () => { Session.filesOpen = true; root.begin(); }, until: () => root.vaultState === "locked" && root.loaded,
          check: () => (root.area === "open" && root.lockError === "") || root.area }
    ]
    Timer {
        id: flowTimer
        interval: 40
        running: true
        repeat: true
        onTriggered: {
            if (root.flowAt >= root.flowSteps.length) return;
            if (root.flowAt < 0) root.flowAt = 0;
            const st = root.flowSteps[root.flowAt];
            if (!root.flowStarted) {
                root.flowStarted = true;
                root.flowWaited = 0;
                root.notice = "";                              // a note of an earlier step must not count for this one
                root.noticeTone = "";
                try { if (st.run) st.run(); } catch (e) { root.flowReport(st.name + " (run)", false, String(e)); }
            }
            let ok = false;
            try { ok = st.until ? st.until() : true; } catch (e) { ok = false; }
            root.flowWaited += flowTimer.interval;
            if (ok || root.flowWaited >= (st.ms ?? 8000)) {
                let r = true;
                try { if (ok && st.check) r = st.check(); } catch (e) { r = String(e); }
                root.flowReport(st.name, ok && r === true, ok ? String(r) : "timed out waiting");
                root.flowAt++;
                root.flowStarted = false;
                if (root.flowAt >= root.flowSteps.length) {
                    console.log("FLOW-DONE failed=" + root.flowFailed + " steps=" + root.flowSteps.length);
                    Qt.quit();
                }
            }
        }
    }
"""


def files_patches(root, sc, patch):
    """the Files window talks to the real helper; a wrapper puts a fake lsblk in front (the picture must not show the host's disks)"""
    fakebin = os.path.join(root, 'fakebin')
    os.makedirs(fakebin, exist_ok=True)
    stick = os.path.join(root, 'home', 'stick')
    open(os.path.join(fakebin, 'lsblk'), 'w').write(FILES_LSBLK.replace('@STICK@', stick))
    os.chmod(os.path.join(fakebin, 'lsblk'), 0o755)
    wrapper = os.path.join(root, 'fake-files')
    open(wrapper, 'w').write('#!/bin/sh\nPATH="%s:$PATH"\nexport PATH\nexec python3 -I -B "%s" backend\n' % (fakebin, FILES_BIN))
    os.chmod(wrapper, 0o755)
    docs = os.path.join(root, 'home', 'Documents')
    start = {'files-preview': docs + '/notes.txt', 'files-preview-image': os.path.join(root, 'home', 'Pictures', 'sunset.png')}.get(sc, docs)
    patch('Session.qml', [('property bool filesOpen: false', 'property bool filesOpen: %s' % ('false' if sc.startswith('vault') else 'true')),
                          ('property string filesStart: ""', 'property string filesStart: "%s"' % start)])
    go = 'showPath(start);'
    if sc in ('files-vault', 'files-vault-none', 'files-vault-private'):
        go = 'goVault();'
    elif sc == 'files-vault-open':
        go = 'goVault(); unlock("%s", false);' % FILES_PASSWORD
    elif vaultpreview.is_page(sc):
        go = 'goPage("%s"); %s' % ('logins' if sc == 'vault-flow' else sc.split('-')[1], '' if sc == 'vault-flow' else 'unlock("%s", false);' % FILES_PASSWORD)
    elif sc == 'files-vault-key':
        go = 'goVault(); createVault("%s", true);' % FILES_PASSWORD
    timer = {
        'files-search': 'root.search("re");',
        'files-dialog': 'root.selected = [root.join(root.path, "notes.txt")]; root.askDelete();',
        'files-job': 'root.job = ({ id: 1, move: false, files: 37, bytes: 52000000, total_files: 120, total_bytes: 140000000, name: "holiday-0037.jpg" });',
        'files-leave': 'root.dialog = ({ kind: "leave", title: I18n.tr("Copy out of the vault?"), text: I18n.tr("What leaves the vault is NOT encrypted any more. '
                       'Anybody who can read the place it goes to can read it."), ok: I18n.tr("Copy out"), items: [], dest: ({}), move: false });',
        'files-notice': 'root.notify(I18n.tr("Copied %1 file(s).").arg(3), "good");',
    }.get(sc, '')
    extra = ('    Timer { interval: 2500; running: true; onTriggered: { %s } }\n' % timer) if timer else ''
    more = []
    if sc == 'files-flow':
        extra = FILES_FLOW
        more = [('        const planned = expectExit;\n', '        flowExits++;\n        const planned = expectExit;\n')]
    patch('FilesStore.qml', more + [('readonly property var command: ["privos-files", "backend"]', 'readonly property var command: ["%s"]' % wrapper),
                             ('            else showPath(start);\n        });', '            else { %s }\n        });' % go),
                             ('    function closeDialog() { dialog = ({ kind: "" }); }\n', '    function closeDialog() { dialog = ({ kind: "" }); }\n' + extra)])


class MiniHelper:
    """just enough of the helper's protocol to make the made-up vault with the helper's own code"""

    def __init__(self, env):
        self.p = subprocess.Popen([sys.executable, '-I', '-B', FILES_BIN, 'backend'], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.n = 0

    def call(self, cmd, **kw):
        self.n += 1
        self.p.stdin.write(json.dumps(dict(kw, id=self.n, cmd=cmd)) + '\n')
        self.p.stdin.flush()
        while True:
            line = self.p.stdout.readline()
            if not line:
                raise SystemExit('the files helper ended')
            o = json.loads(line)
            if o.get('id') == self.n:
                if not o.get('ok'):
                    raise SystemExit('the files helper refused %s: %s' % (cmd, o))
                return o['data']

    def close(self):
        self.p.stdin.close()
        self.p.wait(30)


def png_bytes(w, h, top, bottom):
    import struct, zlib
    rows = b''.join(b'\x00' + bytes(v for x in range(w) for v in tuple(int(top[i] + (bottom[i] - top[i]) * y / (h - 1)) for i in range(3))) for y in range(h))
    def chunk(t, d):
        c = struct.pack('>I', len(d)) + t + d
        return c + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b'')


def make_files_home(root, env, sc):
    """a made-up home folder (and, for most scenarios, a made-up vault) inside the scratch folder; nothing of the real user's is read"""
    home = env['HOME']
    year = time.localtime().tm_year
    def put(rel, data, month, day, base=home):
        path = os.path.join(base, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, 'wb').write(data if isinstance(data, bytes) else data.encode())
        t = time.mktime((year, month, day, 14, 30, 0, 0, 0, -1)) if year else 0
        os.utime(path, (t, t))
    notes = 'Shopping list\n- bread\n- oat milk\n- tomatoes\n\nCall the dentist on Monday.\nBook the train for the 14th.\n\nIdeas for the garden:\n  * a bench by the fence\n  * more herbs\n'
    put('Documents/notes.txt', notes, 11, 28)
    put('Documents/report-2026.txt', 'Quarterly report\n' * 40, 10, 2)
    put('Documents/budget.csv', 'month,income,costs\njan,2100,1800\nfeb,2100,1650\n', 9, 17)
    put('Documents/holiday-plan.pdf', b'%PDF-1.4\n' + bytes(range(256)) * 80, 6, 3)
    put('Documents/todo.md', '# To do\n- [ ] call the bank\n', 12, 20)
    put('Documents/.hidden-settings', 'x', 3, 1)
    put('Documents/Letters/to-the-landlord.txt', 'Dear Sir or Madam,\n', 5, 9)
    put('Documents/Recipes/pancakes.txt', 'flour, milk, eggs\n', 4, 21)
    os.makedirs(os.path.join(home, 'Documents', 'Projects'), exist_ok=True)
    put('Pictures/sunset.png', png_bytes(320, 200, (242, 140, 72), (46, 36, 82)), 8, 12)
    put('Pictures/lake.png', png_bytes(320, 200, (120, 190, 220), (20, 60, 90)), 7, 30)
    put('Downloads/installer.zip', b'PK\x03\x04' + bytes(range(256)) * 3000, 12, 1)
    put('Downloads/song.mp3', b'ID3' + bytes(range(256)) * 900, 11, 9)
    for d in ('Desktop', 'Music', 'Videos', 'stick/DCIM'):
        os.makedirs(os.path.join(home, d), exist_ok=True)
    for r_, ds, fs in os.walk(os.path.join(home, 'Documents')):          # folders have a date of the year, too (not "today")
        for d in ds:
            t = time.mktime((year, 5, 20, 9, 15, 0, 0, 0, -1))
            os.utime(os.path.join(r_, d), (t, t))
    if sc in ('files-vault-none', 'files-vault-key', 'files-vault-private', 'vault-type-none') or sc.startswith('choose'):
        return
    src = os.path.join(root, 'vault-src')
    shutil.rmtree(src, ignore_errors=True)
    put('Letters/to-the-bank.txt', 'Dear Sir or Madam,\nplease change the standing order.\n', 2, 11, src)
    put('Letters/tax-2025.txt', 'tax return, copy\n' * 30, 3, 31, src)
    put('Contracts/rental-agreement.txt', 'rental agreement\n' * 100, 1, 15, src)
    put('Photos/id-card.png', png_bytes(320, 200, (200, 200, 205), (90, 92, 100)), 1, 5, src)
    put('recovery-codes.txt', 'ABCD-EFGH\n' * 5, 4, 2, src)
    h = MiniHelper(env)
    try:
        h.call('create', password=FILES_PASSWORD, recovery=False)
        for d in ('Letters', 'Contracts', 'Photos'):
            h.call('mkdir', area='vault', path='/', name=d)
        for d in ('Letters', 'Contracts', 'Photos'):
            h.call('transfer', items=[{'area': 'open', 'path': os.path.join(src, d, n)} for n in sorted(os.listdir(os.path.join(src, d)))], dest={'area': 'vault', 'path': '/' + d}, move=False)
        h.call('transfer', items=[{'area': 'open', 'path': os.path.join(src, 'recovery-codes.txt')}], dest={'area': 'vault', 'path': '/'}, move=False)
        if vaultpreview.wants(sc):
            vaultpreview.fill(h)
        h.call('lock')
    finally:
        h.close()
    shutil.rmtree(src, ignore_errors=True)


def prepare(root, sc, size):
    shell = os.path.join(root, 'shell')
    if os.path.exists(shell):
        shutil.rmtree(shell)
    shutil.copytree(SHELL, shell)
    kind = 'gateway' if sc.startswith('gateway') else 'settings' if sc.startswith('settings') else 'apps' if sc.startswith('apps') else 'files' if sc.startswith('files') else sc
    gw = sc.startswith('gateway') or sc.endswith('-gateway')
    open(os.path.join(root, 'mode'), 'w').write('standalone\n')
    open(os.path.join(root, 'role'), 'w').write('gateway\n' if gw else 'desktop\n')
    fake = os.path.join(root, 'fake-hyprctl')
    open(fake, 'w').write(FAKE_HYPRCTL)
    os.chmod(fake, 0o755)
    if os.path.exists(os.path.join(root, 'hyprctl-calls.log')):
        os.unlink(os.path.join(root, 'hyprctl-calls.log'))
    client = os.path.join(root, 'fake-client')
    open(client, 'w').write(FAKE_CLIENT)
    os.chmod(client, 0o755)
    wifi = os.path.join(root, 'fake-wifi')
    open(wifi, 'w').write(FAKE_WIFI)
    os.chmod(wifi, 0o755)
    open(os.path.join(root, 'scenario'), 'w').write(sc + '\n')
    apps = os.path.join(root, 'data', 'applications')
    shutil.rmtree(os.path.join(root, 'data'), ignore_errors=True)
    os.makedirs(apps)
    os.symlink('/usr/share/icons', os.path.join(root, 'data', 'icons'))       # icon themes only, no desktop entries of the host
    for id_, name, generic, icon in APPS:
        open(os.path.join(apps, id_ + '.desktop'), 'w').write(DESKTOP % (name, generic, '/usr/bin/true', icon))

    def patch(fname, pairs):
        p = os.path.join(shell, fname)
        s = open(p, encoding='utf-8').read()
        for old, new in pairs:
            if old not in s:
                raise SystemExit('patch failed in %s: %s' % (fname, old))
            s = s.replace(old, new)
        open(p, 'w', encoding='utf-8').write(s)

    patch('Gateway.qml', [('"/usr/lib/privos/gateway-client"', '"%s"' % client)])
    patch('Role.qml', [('path: "/run/privos/role"', 'path: "%s/role"' % root),
                       ('["df", "-B1", "--output=used", "/home/guest"]', '["sh", "-c", "echo Used; echo 48234496"]')])
    # the graphics cards: "-card" (it draws), "-gfxbad" (its driver has crashed), "-gfxsafe" (started without it); else the plain card of a VM
    amd = {'card': 'card1', 'render': 'renderD128', 'driver': 'amdgpu', 'name': 'AMD Radeon RX 6800 XT', 'monitors': 1}
    gfx = {'draw': 'card', 'why': '', 'want': 'auto', 'state': 'good', 'safe': False, 'key': 'k', 'cards': [amd]}
    if '-gfxbad' in sc:
        gfx.update(draw='cpu', why='crash', state='bad')
    elif '-gfxsafe' in sc:
        gfx.update(draw='cpu', why='safe', safe=True, cards=[dict(amd, driver='', render='')])
    elif '-card' not in sc:
        gfx.update(draw='cpu', why='none', state='new', cards=[dict(amd, driver='bochs-drm', render='', name='QEMU')])
    json.dump(gfx, open(os.path.join(root, 'graphics.json'), 'w'))
    patch('Graphics.qml', [('path: "/run/privos/graphics.json"', 'path: "%s/graphics.json"' % root),
                           ('Quickshell.env("PRIVOS_DRAW") === "card"', 'true' if '-card' in sc else 'false')])
    net = os.path.join(root, 'fake-net')
    open(net, 'w', encoding='utf-8').write(FAKE_NET)
    os.chmod(net, 0o755)
    patch('Net.qml', [('readonly property string client: "/usr/bin/privos-net"', 'readonly property string client: "%s"' % net)])
    if sc.startswith('settings-apps-ask') or sc == 'gateway-ask':
        patch('AppList.qml', [('property string pending: ""', 'property string pending: "robloxplayer"')])
    if sc.startswith('applock') or sc == 'desktop-locked':
        patch('AppLock.qml', [('property string asking: ""', 'property string asking: "%s"' % ('settings' if sc == 'applock-settings' else 'discord')),
                              ('    property var windows: ({})', '    property var windows: ({ discord: 1, zen: 2 })')])
        if sc == 'applock-wait':
            patch('AppLock.qml', [('property real waitUntil: 0', 'property real waitUntil: Date.now() + 28000'), ('property real now: 0', 'property real now: Date.now()')])
        if sc == 'applock-wrong':
            patch('AppLockCard.qml', [('property bool failed: false', 'property bool failed: true')])
    patch('Screens.qml', [('property string hyprctl: "hyprctl"', 'property string hyprctl: "%s"' % fake)])
    # a scenario with "laptop" in its name has a battery (charging: "laptop-charging", nearly empty: "laptop-low") and can suspend; the others
    # are desktop PCs without one
    battery = 'echo none'
    if 'laptop' in sc:
        battery = 'echo %s' % ('23 charging' if 'charging' in sc else '9 discharging' if 'low' in sc else '64 discharging')
    patch('Sys.qml', [('''command: ["sh", "-c", "cat /run/privos/mode 2>/dev/null || echo '?'; systemctl is-active tor 2>/dev/null || true; awk '/^MemTotal/{t=$2} /^MemAvailable/{a=$2} END{print int((t-a)/1024), int(t/1024)}' /proc/meminfo; privos-battery 2>/dev/null || echo none; grep -qE 'mem|freeze' /sys/power/state 2>/dev/null && echo yes || echo no; head -c 40 /run/privos-tor/state 2>/dev/null || echo -; head -n 2 /run/privos/vpn 2>/dev/null || echo -"]''',
                       '''command: ["sh", "-c", "cat %s/mode 2>/dev/null || echo '?'; echo active; echo 357 1977; %s; echo %s; echo %s; echo %s"]''' % (root, battery, 'yes' if 'laptop' in sc else 'no',
                                                                                    'connecting 45' if 'connecting' in sc else 'ready 100', 'on; echo se-sto-wg-001' if 'vpn' in sc and 'on' in sc.split('-') or sc.startswith(('settings-apps', 'settings-watch', 'gateway', 'settings-privacy-pin')) and 'novpn' not in sc else '-; echo -'))])
    if sc.startswith('settings') and 'laptop' in sc:
        # the Power page asks the machine: fake answers (a laptop with a backlight at 60 %, a keyboard light at 1 of 2, a lid)
        patch('SetPower.qml', [('command: ["sh", "-c", `', 'command: ["sh", "-c", `echo screen=60; echo kbd=1/2; echo lid=yes; echo action=suspend; exit 0\n')])
    patch('HyprConf.qml', [('property string hyprctl: "hyprctl"', 'property string hyprctl: "%s"' % fake)])
    vpn = os.path.join(root, 'fake-vpn')
    open(vpn, 'w', encoding='utf-8').write(FAKE_VPN)
    os.chmod(vpn, 0o755)
    patch('Vpn.qml', [('readonly property string client: "/usr/bin/privos-vpn"', 'readonly property string client: "%s"' % vpn),
                      ('find \\"$HOME\\" ', 'printf \'/home/user/Downloads/se-mma-wg-001.conf\\\\n/home/user/office.conf\\\\n\'; exit 0; find \\"$HOME\\" ')])
    upd = os.path.join(root, 'privos-update')
    open(upd, 'w', encoding='utf-8').write(FAKE_UPDATE)
    os.chmod(upd, 0o755)
    patch('Updates.qml', [('readonly property string client: "/usr/sbin/privos-update"', 'readonly property string client: "%s"' % upd)])
    if sc.startswith('settings-vpn-places'):
        patch('SetVpn.qml', [('Binding { target: Vpn; property: "wanted"; value: Session.settingsOpen }', 'Binding { target: Vpn; property: "wanted"; value: Session.settingsOpen }\n    Component.onCompleted: Vpn.loadPlaces()')])
    if '-choose' in sc and sc.startswith('settings-vpn'):              # somebody is choosing: a place, a port of their own, two lists
        patch('SetVpn.qml', [('property var wish: null', "property var wish: ({ way: [{ place: 'Zurich, Switzerland', server: '', now: '' }, { place: '', server: '', now: '' }, { place: 'Sweden', server: 'se-got-wg-002', now: '' }],"
                                                         " own: false, daita: true, port: 443, block: ['ads'] })"), ('property bool otherPort: false', 'property bool otherPort: true')])
    if sc.startswith('settings-vpn-ask'):
        patch('SetVpn.qml', [('property string pending: ""', 'property string pending: "off"')])
    patch('Wifi.qml', [('readonly property string client: "/usr/bin/privos-wifi"', 'readonly property string client: "%s"' % wifi),
                       ('[ -n \\"$(ls /sys/class/ieee80211 2>/dev/null)\\" ]', 'true' if 'wifi' in sc else 'false')]
          + ([('property string askSsid: ""', 'property string askSsid: "Neighbour"')] if sc.endswith('-ask') else []))
    if sc.startswith('settings'):
        # the clock helper: answers "all fine" (the hardware clock keeps UTC); the scenario "-guest" has none
        patch('SetLanguage.qml', [('command: ["privos-clock", "raw"]', 'command: ["sh", "-c", "head -n 1 > /dev/null; %s"]' % (
            'exit 1' if 'guest' in sc else 'echo \'{\\"ok\\": true, \\"rtc\\": \\"utc\\", \\"zone\\": \\"UTC\\"}\''))])
        # the automatic clock: the helper's status carries the setting, the service's state file is a fake one next to the others
        now = int(time.time())
        open(os.path.join(root, 'timesync-state.json'), 'w').write(json.dumps({
            'v': 1, 'updated': now + 3600, 'enabled': True, 'why': 'on', 'mode': 'standalone', 'phase': 'idle', 'tor': 'ready', 'verified': True,
            'floor': now - 3600, 'hint': None, 'next': now + 5400, 'last': {'at': now - 720, 'kind': 'fine', 'outcome': 'ok-set', 'offset': 2.4, 'n': 3}}))
        patch('ClockSync.qml', [('path: "/run/privos/timesync/state.json"', 'path: "%s/timesync-state.json"' % root),
                                ('Math.abs(Date.now() / 1000 - o.updated) < 240', 'true'),
                                ('command: ["privos-clock", "raw"]', 'command: ["sh", "-c", "head -n 1 > /dev/null; %s"]' % (
                                    'exit 1' if 'guest' in sc else 'echo \'{\\"ok\\": true, \\"sync\\": {\\"available\\": true, \\"auto\\": \\"auto\\", \\"enabled\\": true, \\"why\\": \\"on\\"}}\''))])
    # the sound server: fake answers (speakers at 45 %, microphone at 80 %; "-mic": a program records; "-nosound": no server)
    audio = 'echo none; echo none; echo no' if 'nosound' in sc else 'echo 45 on; echo 80 on; echo %s' % ('yes' if 'mic' in sc else 'no')
    patch('Audio.qml', [('command: ["sh", "-c", "privos-volume get 2>/dev/null || echo none; ', 'command: ["sh", "-c", "%s; exit 0; ' % audio)])
    if sc.startswith('settings'):
        patch('SetSound.qml', [('command: ["privos-volume", "devices", "sink"]',
                                'command: ["sh", "-c", "printf \'51\\t1\\tBuilt-in Audio Analog Stereo\\n52\\t0\\tHDMI / DisplayPort 1\\n\'"]'),
                               ('command: ["privos-volume", "devices", "source"]',
                                'command: ["sh", "-c", "printf \'53\\t1\\tBuilt-in Audio Analog Stereo\\n54\\t0\\tUSB Headset\\n\'"]')])
    if sc.startswith('settings') and sc.endswith('-end'):
        patch('SettingsView.qml', [('            boundsBehavior: Flickable.StopAtBounds\n', '            boundsBehavior: Flickable.StopAtBounds\n'
                                    '            Timer { interval: 1200; running: true; repeat: true; onTriggered: flick.contentY = Math.max(0, flick.contentHeight - flick.height) }\n')])
    if sc.startswith('settings'):
        parts = sc.split('-')
        page = parts[1].rstrip('1') if len(parts) > 1 and parts[1] != 'gateway' else 'display'
        patch('Session.qml', [('property string settingsPage: "display"', 'property string settingsPage: "%s"' % page),
                              ('property bool settingsOpen: false', 'property bool settingsOpen: true')])
    # the bar is a layer-shell window in the real shell: a plain item here
    patch('Bar.qml', [('''PanelWindow {
    id: bar

    anchors { top: true; left: true; right: true }
    implicitHeight: Theme.bar
    exclusiveZone: implicitHeight
    color: Theme.bg
    WlrLayershell.namespace: "privos-bar"
''', '''Rectangle {
    id: bar
    implicitHeight: Theme.bar
    color: Theme.bg
    height: implicitHeight
    property var screen: null
''')])
    if sc.startswith('settings'):
        # the default wallpapers are in the repository, not in /usr/share/backgrounds
        patch('SetAppearance.qml', [('readonly property string defaultPicture: "file:///usr/share/backgrounds/privos/" + (Role.priv ? "private" : Role.gateway ? "gateway" : "default") + ".png"',
                                     'readonly property string defaultPicture: "file://%s/wallpaper-1920x1080.png"' % WALL)])
    # the System page and the summary on the desktop would show the host's own data: fake values
    patch('Bar.qml', [('source: "file:///usr/share/icons/hicolor/22x22/apps/privos.png"', 'source: "file://%s/privos-mark-22.png"' % WALL)])
    patch('Machine.qml', [('property int watchers: 0', 'property int watchers: 1'), ('onTriggered: collect.running = true',
                           'onTriggered: root.info = ({ os: "PrivOS 0.1.0 (LFS 13.1)", kernel: "7.1.8-privos", host: "privos", up: "4980", '
                           'cpu: "Example CPU 8-Core Processor (2)", ram: "357 / 1977 MB", disk: "1.7G / 5.8G (29%)", tor: "0.4.9.18", user: "user" })')])
    patch('DesktopSummary.qml', [('source: "file:///usr/share/icons/hicolor/96x96/apps/privos.png"', 'source: "file://%s/privos-mark-96.png"' % WALL)])
    if sc.startswith('apps'):
        fakeapps = os.path.join(root, 'fake-apps')
        open(fakeapps, 'w').write(FAKE_APPS)
        os.chmod(fakeapps, 0o755)
        patch('AppsStore.qml', [('readonly property var command: ["privos-flatpak", "backend"]', 'readonly property var command: ["%s"]' % fakeapps)])
        page = {'apps-installed': 'installed', 'apps-updates': 'updates', 'apps-updates-held': 'updates', 'apps-downloads': 'downloads', 'apps-sources': 'sources'}.get(sc, 'discover')
        app = {'apps-app': 'org.example.PixelPaint', 'apps-app-x11': 'org.example.ChessClub', 'apps-app-installed': 'org.example.ChessClub', 'apps-app-risky': 'org.example.SoundMixer', 'apps-app-confirm': 'org.example.SoundMixer'}.get(sc, '')
        patch('Session.qml', [('property bool appsOpen: false', 'property bool appsOpen: true'), ('property string appsPage: "discover"', 'property string appsPage: "%s"' % page),
                              ('property string appsApp: ""', 'property string appsApp: "%s"' % app)])
        if sc == 'apps-app-confirm':
            patch('AppsAppPage.qml', [('permsError = ""; confirmRemove = false; confirmInstall = false;', 'permsError = ""; confirmRemove = false; confirmInstall = true;')])
        if sc == 'apps-search':
            patch('AppsDiscover.qml', [('placeholder: I18n.tr("Search apps")', 'placeholder: I18n.tr("Search apps")\n            text: "paint"')])
        if sc == 'apps-category':
            patch('AppsDiscover.qml', [('property string category: ""', 'property string category: "Graphics"')])
        if sc.startswith('apps-updates'):
            patch('AppsUpdates.qml', [('    id: pg\n', '    id: pg\n    Component.onCompleted: AppsStore.checkUpdates()\n')])
    for name, pairs in sharepreview.patches(sc).items():
        patch(name, pairs)
    if root_side(sc):
        mod, page, flow = root_side(sc)
        for name, pairs in mod.patches(sc, os.path.join(root, 'root.sock'), os.path.join(root, 'no-status')).items():
            patch(name, pairs)
        if '-flow' in sc:
            patch('Session.qml', [('property string settingsPage: "display"', 'property string settingsPage: "%s"' % page), ('property bool settingsOpen: false', 'property bool settingsOpen: true')])
        if '-flow' in sc:
            for name, text in ((flow, mod.FLOW), ('FlowRunner.qml', vaultpreview.RUNNER)):
                open(os.path.join(shell, name), 'w').write(text)
    if sc.startswith(('files', 'choose', 'vault')) or sc == 'share-flow':
        files_patches(root, sc, patch)
        for name, pairs in vaultpreview.patches(sc).items():
            patch(name, pairs)
    w, h = (int(v) for v in size.split('x'))
    wall = {'gateway': 'wallpaper-gateway-1920x1080.png', 'private': 'wallpaper-private-1920x1080.png'}.get(kind, 'wallpaper-1920x1080.png')
    wall = os.path.join(os.environ.get('PREVIEW_WALL', WALL), wall)          # PREVIEW_WALL: a folder with other pictures, to try them
    if not os.path.exists(wall):
        wall = os.path.join(WALL, 'wallpaper-1920x1080.png')
    content = CONTENT.get('applock' if sc.startswith('applock') else kind, CONTENT['desktop'])
    if sc in ('shot', 'desktop-shot'):
        shot_picture(os.path.join(root, 'screenshot-2026-01-31-120000.png'))
    if sc == 'desktop-cast':
        patch('Casting.qml', [('property var list: []', 'property var list: [{ line: null, app: "discord", what: "screen", name: "DP-1" }, { line: null, app: "org.example.Meet", what: "window", name: "Timetable of the north line - Zen Browser" }]')])
    if sc == 'desktop-shot':
        patch('Session.qml', [('property string shot: ""', 'property string shot: "%s/screenshot-2026-01-31-120000.png"' % root)])
        content += '        ShotCard { x: parent.width - width - Theme.gap; y: parent.height - height - Theme.gap }\n'
    if sc.startswith('vault'):
        content, more = vaultpreview.content(sc, FILES_PASSWORD)
        for name, pairs in more.items():
            patch(name, pairs)
    if sc.startswith('choose'):
        more, content = choosepreview.files(sc, os.path.join(root, 'home'))
        for name, text in more.items():
            open(os.path.join(shell, name), 'w').write(text)
    if sc.startswith('share'):
        content = sharepreview.content(sc)
    content = content.replace('@ROOT@', root).replace('@STEPS@', json.dumps(SHOT_STEPS))
    return shell, w, h, wall, content


# what is in the settings file (~/.config/privos/settings.json) of a scenario; a longer name wins over a shorter one it starts with
PREFS = {
    'settings-privacy-pin': {'lockedApps': ['discord', 'privos-files']},
    'settings-apps': {'lockedApps': ['discord']},
    'gateway': {'lockedApps': ['discord']},
    'applock': {'lockedApps': ['discord', 'zen']},
    'desktop-locked': {'lockedApps': ['discord', 'zen']},
    'settings-display-night': {'nightMode': 'evening', 'nightFrom': 1230, 'nightTo': 390, 'nightWarmth': 65},
}
# what is drawn on the picture of the scenario "shot": see check_shot()
SHOT_STEPS = [
    {'kind': 'crop', 'x': 100, 'y': 60, 'w': 1301, 'h': 701},
    {'kind': 'bar', 'x': 330, 'y': 208, 'w': 190, 'h': 30},
    {'kind': 'box', 'x': 320, 'y': 330, 'w': 420, 'h': 60, 'width': 3, 'color': '#e5484d'},
    {'kind': 'mark', 'x': 330, 'y': 420, 'w': 300, 'h': 26, 'color': '#ffc53d'},
    {'kind': 'arrow', 'x1': 1000, 'y1': 600, 'x2': 760, 'y2': 365, 'width': 6, 'color': '#e5484d'},
    {'kind': 'pen', 'points': [{'x': 900 + 6 * i, 'y': 200 + (i % 7) * 9} for i in range(40)], 'width': 3, 'color': '#3e8bff'},
    {'kind': 'text', 'x': 1010, 'y': 590, 'text': 'look here', 'size': 30, 'color': '#e5484d'},
]


def shot_picture(path):
    """the picture that the editor gets: a window with a few lines of text, and noise in one corner (so that a changed pixel shows)"""
    import random
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new('RGB', (1600, 900), '#202024')
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype('/usr/share/fonts/TTF/JetBrainsMonoNerdFont-Regular.ttf', 22)
    d.rectangle((260, 120, 1400, 780), fill='#f4f4f4')
    for i, l in enumerate(['Mail', '', 'From:    Alex Example', 'To:      someone', 'Subject: Saturday', '', 'We meet at eight, at the old station.', '', 'Bring the blue folder, please.']):
        d.text((300, 140 + i * 35), l, font=f, fill='#1c1c1c')
    rnd = random.Random(1)
    for y in range(640, 760):
        for x in range(1200, 1390):
            im.putpixel((x, y), tuple(rnd.randrange(256) for _ in range(3)))
    im.save(path)


def check_shot(before, after):
    """the finished picture: the right size, black bars that are really black, and not one pixel changed where nothing was drawn -> number of problems"""
    from PIL import Image, ImageChops
    a, b = Image.open(before).convert('RGB'), Image.open(after)
    c = SHOT_STEPS[0]
    bad = []
    if b.size != (c['w'], c['h']):
        return print('    the finished picture has the size', b.size) or 1
    if b.mode == 'RGBA' and b.getchannel('A').getextrema() != (255, 255):
        bad.append('it is see-through')
    b = b.convert('RGB')
    a = a.crop((c['x'], c['y'], c['x'] + c['w'], c['y'] + c['h']))
    at = lambda x1, y1, x2, y2: (x1 - c['x'], y1 - c['y'], x2 - c['x'], y2 - c['y'])
    if b.crop(at(330, 208, 520, 238)).getextrema() != ((0, 0),) * 3:
        bad.append('the black bar is not black')
    if a.crop(at(330, 208, 520, 238)).getextrema() == ((0, 0),) * 3:
        bad.append('there was nothing under the black bar')
    if b.getpixel(at(320 + 200, 331, 0, 0)[:2]) != (0xe5, 0x48, 0x4d):
        bad.append('the box is not there: %s' % (b.getpixel(at(520, 331, 0, 0)[:2]),))
    if b.getpixel(at(880, 482, 0, 0)[:2])[0] < 200:
        bad.append('the arrow is not there: %s' % (b.getpixel(at(880, 482, 0, 0)[:2]),))
    diff = ImageChops.difference(a, b)
    for name, r in (('left of everything', at(100, 60, 318, 760)), ('the noise', at(1200, 640, 1390, 760)), ('the subject line', at(300, 280, 700, 320)), ('below the black bar', at(300, 239, 700, 262))):
        if diff.crop(r).getbbox():
            bad.append('pixels changed: ' + name)
    for l in bad:
        print('    ' + l)
    print('%-16s finished picture %dx%d, %d problem(s)' % ('shot', b.size[0], b.size[1], len(bad)))
    return len(bad)


# programs that play something in a scenario: tools/fakeplayer.py on the private session bus of the preview
PLAYERS = {
    'desktop-music': [['Example Player', 'A rather long title of a song that does not fit', 'Some Artist', '215', '63']],
    'music': [['Example Player', 'A rather long title of a song that does not fit into one line of the card', 'Some Artist', '215', '63'],
              ['Zen Browser', 'A video on a page', '', '600', '10', 'paused']],
}
# programs of PrivOS that the shell starts: they are found first in the PATH of the preview and do nothing
FAKES = {
    'privos-nightlight': '#!/bin/sh\n[ "$1" = --table ] && { echo 1.0 0.8 0.6; exit; }\necho "screens 1 0"\nexec cat > /dev/null\n',
}

COMPILE_QML = """
import QtQuick
import Quickshell

ShellRoot {
    Component.onCompleted: {
        const files = %(files)s;
        let bad = 0;
        for (const f of files) {
            const c = Qt.createComponent(Qt.resolvedUrl(f));
            // (a PanelWindow cannot exist without a compositor: that message is expected here, everything else is a real error)
            const errs = c.status === Component.Error ? c.errorString().split("\\n").filter(l => l.trim() !== "" && l.indexOf("No PanelWindow backend loaded") < 0 && l.indexOf("Singleton") < 0) : [];
            if (errs.length > 0) {
                console.log("COMPILE-ERROR " + f + ": " + errs.join(" | "));
                bad++;
            } else {
                console.log("COMPILE-OK " + f);
            }
        }
        console.log("COMPILE-DONE " + bad);
        Qt.quit();
    }
}
"""


def make_env(root, lang, user, sc=''):
    """hermetic: own HOME and XDG dirs (no desktop entries, icons, settings or Quickshell state of the real user)"""
    home = os.path.join(root, 'home')
    shutil.rmtree(home, ignore_errors=True)
    os.makedirs(home)
    run = '/run/user/%d/pvq%d' % (os.getuid(), os.getpid() % 1000)
    os.makedirs(run, mode=0o700, exist_ok=True)
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_BACKEND='software', QS_NO_RELOAD_POPUP='1',
               HOME=home, XDG_DATA_HOME=os.path.join(home, 'data'), XDG_CONFIG_HOME=os.path.join(home, 'config'),
               XDG_STATE_HOME=os.path.join(home, 'state'), XDG_CACHE_HOME=os.path.join(SCRATCH, 'cache'), XDG_RUNTIME_DIR=run,
               XDG_DATA_DIRS=os.path.join(root, 'data'), XDG_CONFIG_DIRS=os.path.join(home, 'config-dirs'),
               LANG='de_DE.UTF-8' if lang == 'de' else 'en_US.UTF-8', LC_ALL='C.UTF-8', USER=user)
    prefs = max((k for k in PREFS if sc.startswith(k)), key=len, default=None)
    if prefs:
        os.makedirs(os.path.join(home, '.config', 'privos'))
        json.dump(PREFS[prefs], open(os.path.join(home, '.config', 'privos', 'settings.json'), 'w'))
        if 'lockedApps' in PREFS[prefs]:
            open(os.path.join(home, '.config', 'privos', 'app-pin'), 'w').write('scrypt 00 00\n')           # (no PIN fits)
    fakes = os.path.join(root, 'bin')
    os.makedirs(fakes, exist_ok=True)
    for name, text in FAKES.items():
        open(os.path.join(fakes, name), 'w').write(text)
        os.chmod(os.path.join(fakes, name), 0o755)
    env['PATH'] = fakes + ':' + env['PATH']
    for k in ('WAYLAND_DISPLAY', 'DISPLAY', 'HYPRLAND_INSTANCE_SIGNATURE', 'DBUS_SESSION_BUS_ADDRESS'):
        env.pop(k, None)
    return env, run


def compile_check(root):
    """Every QML file of the shell goes through the real engine's compiler. -> number of files that do not compile"""
    shell = os.path.join(root, 'shell')
    shutil.rmtree(shell, ignore_errors=True)
    shutil.copytree(SHELL, shell)
    files = sorted(f for f in os.listdir(shell) if f.endswith('.qml') and f != 'shell.qml')
    open(os.path.join(shell, 'shell.qml'), 'w').write(COMPILE_QML % dict(files=json.dumps(files)))
    env, run = make_env(root, 'en', 'user')
    log = os.path.join(root, 'quickshell.log')
    p = subprocess.Popen(['dbus-run-session', '--', 'quickshell', '-p', shell], env=env, start_new_session=True,
                         stdout=open(log, 'w'), stderr=subprocess.STDOUT)
    try:
        p.wait(timeout=60)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except OSError:
        pass
    shutil.rmtree(run, ignore_errors=True)
    lines = open(log).read().splitlines()
    errs = [l for l in lines if 'COMPILE-ERROR' in l]
    done = [l for l in lines if 'COMPILE-DONE' in l]
    print('%-16s %d files compiled, %d with errors%s' % ('compile', sum('COMPILE-OK' in l for l in lines), len(errs),
                                                       '' if done else '   (the check itself did not finish: ' + ' | '.join(lines[-3:])[:300] + ')'))
    for l in errs:
        print('    ' + l[l.index('COMPILE-ERROR'):][:400])
    return len(errs) + (0 if done else 1)


FLOWS = ('files-flow', 'choose-flow', 'vault-flow', 'share-flow', 'spoof-flow', 'spoof-flow-failed', 'keystick-flow', 'keystick-flow-old', 'keystick-flow-chip',
         'secureboot-flow', 'newapps-flow')


def root_side(sc):
    """the pages of the settings with a root side of their own: (module, page, file name of its flow)"""
    return (spoofpreview, 'spoof', 'SpoofFlow.qml') if 'spoof' in sc else (keystickpreview, 'privacy', 'KeystickFlow.qml') if 'keystick' in sc else (
        securebootpreview, 'privacy', 'SecureBootFlow.qml') if 'secureboot' in sc else (
        newappspreview, 'updates', 'NewAppsFlow.qml') if sc.startswith(('settings-updates-apps', 'newapps-flow', 'apps-updates-held')) else None


def flow_report(name, text):
    """the lines of a scripted flow of the Files window (FLOW-OK / FLOW-FAIL / FLOW-DONE) -> number of problems"""
    lines = [l[l.index('FLOW-'):] for l in text.splitlines() if 'FLOW-' in l]
    fails = [l for l in lines if l.startswith('FLOW-FAIL')]
    ok = sum(l.startswith('FLOW-OK') for l in lines)
    done = [l for l in lines if l.startswith('FLOW-DONE')]
    for l in fails:
        print('    ' + l[:300])
    qerrs = [l for l in text.splitlines() if any(k in l for k in ('ReferenceError', 'TypeError', 'is not a function', 'is not defined', 'Cannot read'))]
    for l in qerrs[:6]:
        print('    quickshell: ' + l[:230])
    print('%-16s %d steps ok, %d failed%s' % (name, ok, len(fails), '' if done else '   (the flow did not finish: ' + (lines[-1][:120] if lines else 'no output') + ')'))
    return len(fails) + len(qerrs) + (0 if done else 1)


def main():
    args = sys.argv[1:]
    if not args or args[0].startswith('--'):
        sys.exit(__doc__)
    out = os.path.abspath(args[0])
    os.makedirs(out, exist_ok=True)
    scen, size, lang, wait = [], '1280x800', 'en', 4
    i = 1
    while i < len(args):
        if args[i] == '--scenario':
            scen.append(args[i + 1]); i += 2
        elif args[i] == '--size':
            size = args[i + 1]; i += 2
        elif args[i] == '--lang':
            lang = args[i + 1]; i += 2
        elif args[i] == '--wait':
            wait = float(args[i + 1]); i += 2
        else:
            sys.exit('unknown option ' + args[i])
    scen = scen or ['gateway']
    bad = 0
    for sc in scen:
        root = os.path.join(SCRATCH, sc)
        os.makedirs(root, exist_ok=True)
        if sc == 'compile':
            bad += compile_check(root)
            continue
        shell, w, h, wall, content = prepare(root, sc, size)
        if sc in FLOWS:
            wait = max(wait, 100)                       # the flow ends the program itself, as soon as its last step is done
        png = os.path.join(out, '%s-%s-%s.png' % (sc, lang, size))
        if os.path.exists(png):
            os.unlink(png)
        open(os.path.join(shell, 'shell.qml'), 'w').write(PREVIEW_QML % dict(
            w=w, h=h, wall=wall, content=content.replace('@OUT@', os.path.join(out, 'shot-made-%s.png' % size)), wait=int(wait * 1000), giveup=int(wait * 1000) + 15000, out=png))
        env, run = make_env(root, lang, 'guest' if sc in ('private', 'files-vault-private') else 'user', sc)
        if sc.startswith(('files', 'choose', 'vault')) or sc == 'share-flow':
            make_files_home(root, env, sc)
        if sc == 'vault-flow':
            for name, qml in vaultpreview.flow_files(root, FILES_PASSWORD).items():
                open(os.path.join(shell, name), 'w').write(qml)
        helper = ''
        if sc == 'share-flow':
            for name, qml in dict(sharepreview.flow_files(root, FILES_PASSWORD), **{'FlowRunner.qml': vaultpreview.RUNNER}).items():
                open(os.path.join(shell, name), 'w').write(qml)
            env['PRIVOS_SHARE_SOCK'] = run + '/share.sock'
            helper = 'python3 -I -B %s root "$PRIVOS_SHARE_SOCK" &\n' % shlex.quote(sharepreview.__file__)
        if root_side(sc):                               # (the shell waits until the socket is there)
            env['PREVIEW_SCENE'], env['PREVIEW_ROOT'] = sc, root
            sock = os.path.join(root, 'root.sock')
            if os.path.exists(sock):
                os.unlink(sock)
            helper = '%s root %s &\nfor i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30; do [ -S %s ] && break; sleep 0.2; done\n' % (
                shlex.join(['python3', '-I', '-B', root_side(sc)[0].__file__]), shlex.join([sock, root, sc]), shlex.quote(sock))
        log = os.path.join(root, 'quickshell.log')
        start = helper + ''.join('python3 -I %s &\n' % shlex.join([os.path.join(HERE, 'fakeplayer.py')] + a) for a in PLAYERS.get(sc, []))
        p = subprocess.Popen(['dbus-run-session', '--', 'sh', '-c', start + 'exec quickshell -p "$0"', shell], env=env, start_new_session=True,
                             stdout=open(log, 'w'), stderr=subprocess.STDOUT)
        try:
            p.wait(timeout=int(wait) + 40)
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        shutil.rmtree(run, ignore_errors=True)
        text = open(log).read()
        if sc in FLOWS:
            bad += flow_report(sc, text)
            continue
        if sc == 'shot':
            made = os.path.join(out, 'shot-made-%s.png' % size)
            bad += check_shot(os.path.join(root, 'screenshot-2026-01-31-120000.png'), made) if 'SHOT-OK' in text and os.path.exists(made) else (print('    no finished picture') or 1)
        benign = ('built against Qt', 'HYPRLAND_INSTANCE_SIGNATURE', 'icons/hicolor/22x22/apps/privos.png', 'window masks',
                  'No file name specified', 'configwatcher', 'xdg-desktop-portal', 'host portal', 'wl_display', 'idle monitor')
        errs = [l for l in text.splitlines() if any(k in l for k in ('ERROR', 'WARN', 'rror:', 'not a type', 'Cannot', 'ReferenceError', 'TypeError', 'is not defined'))
                and not any(b in l for b in benign)]
        ok = os.path.exists(png)
        bad += 0 if ok else 1
        print('%-16s %s' % (sc, png if ok else 'NO SCREENSHOT'))
        for l in errs[:12]:
            print('    quickshell: ' + l[:230])
        if not ok:
            print('    log tail: ' + ' | '.join(text.strip().splitlines()[-4:])[:400])
    if bad or os.environ.get('PREVIEW_TMP'):
        print('scratch: ' + SCRATCH)                # kept for the logs of a failed run (or when the caller chose the folder)
    else:
        shutil.rmtree(SCRATCH, ignore_errors=True)
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
