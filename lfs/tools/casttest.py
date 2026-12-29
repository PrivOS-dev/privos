#!/usr/bin/env python3
"""Sharing the screen (docs/FLATPAK.md): an app in a sandbox asks to see it the way Discord does, through the portal, and takes the pictures it gets.

    python3 -u -I tools/casttest.py IMAGE OUTDIR           in a test VM without a network, about ten minutes
    python3 -u -I tools/casttest.py IMAGE OUTDIR --card    only the pictures, on a pretend graphics card that draws the desktop (tools/screensmod.py): there they stay in the
                                                           memory of the card, and the app takes them from there (DMA-BUF), as on a real computer

The app and its runtime are made of the programs of the image and installed with Flatpak. castclient.c is its part that takes pictures (PipeWire) and sound
(PulseAudio); it is compiled on this computer against the libraries of the image (rootfs/, or ROOTFS=...). What the app sees is compared with the real screen."""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from portaltest import BUILD, check
import portaltest

ROOTFS = os.environ.get('ROOTFS') or os.path.join(HERE, '..', 'rootfs')
APP = 'org.privos.CastTest'
NAMED = 'Cast Test'
DATA = '/home/user/.var/app/%s/data' % APP
HIDE = '--env=CAST_HIDE=1'         # castclient then cannot be looked at from outside: nobody can find out that it comes from a sandbox
ASK = r'''#!/usr/bin/python3 -I
# the test app: it wants to see the screen the way every app does, and says what it got (lines of JSON)
import json, os, socket, struct, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from minibus import Bus, DBusError, SIGNAL, V
def say(**o): print('SAID ' + json.dumps(o), flush=True)
what, place = sys.argv[1], os.environ.get('XDG_DATA_HOME', '/tmp')
DESK = ('org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop')
if what == 'cast':
    bus = Bus(files=True)
    me = bus.name[1:].replace('.', '_')
    def match(path): bus.call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'AddMatch', 's', ("type='signal',path='%s'" % path,))
    def request(member, sig, args, options):
        path = '%s/request/%s/t1' % (DESK[1], me)            # (the same name every time: some apps do that)
        match(path)
        bus.call(*DESK, 'org.freedesktop.portal.ScreenCast', member, sig + 'a{sv}', args + (dict(options, handle_token=V('s', 't1')),))
        while True:
            m = bus.next()
            if m.kind == SIGNAL and m.member == 'Response' and m.path == path: return m.args
            if m.kind == SIGNAL and m.member == 'Closed': say(closed=True); sys.exit()
    props = bus.call(*DESK, 'org.freedesktop.DBus.Properties', 'GetAll', 's', ('org.freedesktop.portal.ScreenCast',))[0]
    say(can=props)
    session = request('CreateSession', '', (), {'session_handle_token': V('s', 's1')})[1]['session_handle']
    match(session)
    say(asks=True)
    r = request('SelectSources', 'o', (session,), {'types': V('u', int(sys.argv[2])), 'multiple': V('b', False), 'cursor_mode': V('u', 2), 'persist_mode': V('u', 2)})
    say(selected=r[0])
    if r[0]: sys.exit()
    r = request('Start', 'os', (session, ''), {})
    say(started=r[0], results=r[1])
    if r[0]: sys.exit()
    bus.call(*DESK, 'org.freedesktop.portal.ScreenCast', 'OpenPipeWireRemote', 'oa{sv}', (session, {}))
    fd = bus.files[-1]
    p = subprocess.Popen([HERE + '/castclient', 'video', str(fd), str(r[1]['streams'][0][0]), place + '/frame.ppm'], pass_fds=[fd])
    while p.poll() is None:
        m = bus.next(0.3)
        if m and m.kind == SIGNAL and m.member == 'Closed' and m.path == session: say(closed=True); time.sleep(1.5); p.kill()
        if os.path.exists(place + '/stop'):
            os.unlink(place + '/stop')
            bus.call(*DESK[:1], session, 'org.freedesktop.portal.Session', 'Close')
            say(ended=True); time.sleep(1.5); p.kill()
elif what == 'sound':
    subprocess.run([HERE + '/castclient'] + sys.argv[2:])
elif what == 'own':                     # past the portal: seconds, node, category
    subprocess.run([HERE + '/castclient', 'own'] + sys.argv[2:4] + [place + '/own.ppm'] + sys.argv[4:])
elif what == 'reach':
    s = socket.socket(socket.AF_UNIX)
    s.connect(os.path.join(os.environ['XDG_RUNTIME_DIR'], os.environ['WAYLAND_DISPLAY']))
    s.sendall(struct.pack('<IIIIII', 1, 12 << 16 | 1, 2, 1, 12 << 16, 3))
    data, names, done = b'', [], False
    while not done:
        data += s.recv(65536)
        while len(data) >= 8:
            obj, word = struct.unpack_from('<II', data)
            if len(data) < word >> 16: break
            if obj == 2: n = struct.unpack_from('<I', data, 12)[0]; names.append(data[16:16 + n - 1].decode())
            if obj == 3: done = True
            data = data[word >> 16:]
    bus, out = Bus(), {}
    for name in ('org.freedesktop.impl.portal.desktop.hyprland', 'org.freedesktop.impl.portal.desktop.privos'):
        try: bus.call(name, DESK[1], 'org.freedesktop.DBus.Peer', 'Ping'); out[name] = 'reached'
        except DBusError as e: out[name] = e.name
    for iface in ('ScreenCast', 'Screenshot', 'RemoteDesktop', 'GlobalShortcuts', 'InputCapture', 'Camera'):
        r = bus.call(*DESK, 'org.freedesktop.DBus.Properties', 'GetAll', 's', ('org.freedesktop.portal.' + iface,)) if iface == 'ScreenCast' else None
        try: r = bus.call(*DESK, 'org.freedesktop.DBus.Properties', 'GetAll', 's', ('org.freedesktop.portal.' + iface,))[0]
        except DBusError as e: r = e.name
        out[iface] = r
    say(globals=sorted(names), out=out, socket=os.path.exists(os.environ['XDG_RUNTIME_DIR'] + '/privos-portal'), pipewire=os.path.exists(os.environ['XDG_RUNTIME_DIR'] + '/pipewire-0'))
'''
# what the picture taker needs besides Python: its libraries, and what PipeWire loads while it runs
MORE = r"""
cp /tmp/castclient /usr/bin/privos-play $A/files/bin/; chmod 755 $A/files/bin/castclient        # (nothing can be started in /tmp, and ldd does that)
for f in $(ldd $A/files/bin/castclient | grep -o '/[^ ]*' | grep '\.so' | sort -u); do case $f in *ld-linux*) ;; *) cp -L $f $R/usr/lib/ ;; esac; done
mkdir -p $R/usr/lib/pipewire-0.3 $R/usr/lib/spa-0.2 $R/usr/share/pipewire
cp /usr/lib/pipewire-0.3/libpipewire-module-{protocol-native,client-node,client-device,adapter,metadata,session-manager,rt}.so $R/usr/lib/pipewire-0.3/
cp -r /usr/lib/spa-0.2/{support,videoconvert,audioconvert} $R/usr/lib/spa-0.2/; cp /usr/share/pipewire/client.conf $R/usr/share/pipewire/
"""
LOOK = r'''
import sys
def read(p):
    b = open(p, 'rb').read(); h = b.split(b'\n', 3)
    if len(h[0].split()) == 1: w, x = h[1].split(); d = h[3]
    else: _, w, x, _ = h[0].split(); d = b[len(h[0]) + 1:]
    return int(w), int(x), d
def part(p, x, y, w, h):
    W, H, d = p; w, h = w or W, h or H
    return b''.join(d[((y + i) * W + x) * 3:((y + i) * W + x + w) * 3] for i in range(h))
box = [int(v) for v in sys.argv[-1].split(',')]
a = read(sys.argv[2])
if sys.argv[1] == 'png':                # (small enough for the serial console)
    import struct, zlib
    part_ = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    rows = b''.join(b'\0' + a[2][y * a[0] * 3:(y + 1) * a[0] * 3] for y in range(a[1]))
    open('/tmp/look.png', 'wb').write(b'\x89PNG\r\n\x1a\n' + part_(b'IHDR', struct.pack('>IIBBBBB', a[0], a[1], 8, 2, 0, 0, 0)) + part_(b'IDAT', zlib.compress(rows)) + part_(b'IEND', b''))
elif sys.argv[1] == 'mean':
    b = part(a, *box); print('MEAN', a[0], a[1], *[sum(b[c::3]) // (len(b) // 3) for c in range(3)])
else:
    b = read(sys.argv[3]); m, n = part(a, *box), part(b, *box)
    d = [abs(i - j) for i, j in zip(m, n)]
    print('DIFF', a[0] == b[0] and a[1] == b[1], round(sum(d) / max(1, len(d)), 3), round(sum(1 for i in d if i > 40) / max(1, len(d)), 5))
'''


def vm(img, out, card=False):
    from vmdesk import Desk, PW
    from PIL import Image
    client = os.path.join(out, 'castclient')
    r = subprocess.run(['gcc', '--sysroot=' + os.path.abspath(ROOTFS), '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', '-s', '-o', client, os.path.join(HERE, 'castclient.c'),
                        '-I%s/usr/include/pipewire-0.3' % ROOTFS, '-I%s/usr/include/spa-0.2' % ROOTFS, '-L%s/usr/lib' % ROOTFS, '-lpipewire-0.3', '-lpulse', '-lm'], capture_output=True, text=True)
    if not check('the picture taker compiles without a warning', r.returncode == 0, r.stderr):
        return
    extra = ['-audiodev', 'none,id=snd1', '-device', 'intel-hda', '-device', 'hda-duplex,audiodev=snd1']
    if card:
        import screensmod
        tar = screensmod.build(os.path.join(out, 'card'), 'virtio_gpu')
        if not tar:
            print('SKIPPED: this test needs the kernel tree the image was built from (rootfs/sources/linux-VERSION, built)')
            return
        extra += ['-drive', 'file=%s,format=raw,if=virtio,readonly=on' % os.path.abspath(tar)]
    d = Desk(img, out, mem='3G', cpus=4, vga='std', nics=['-nic', 'user,model=virtio-net-pci,restrict=on'], extra=extra)
    d.log = False

    def until(fn, secs=15, every=0.6):
        end = time.time() + secs
        while time.time() < end:
            r = fn()
            if r:
                return r
            time.sleep(every)
        return fn()

    def js(cmd, default):
        o = d.user("echo JSON:$(%s 2>&1 | tr -d '\\n')" % cmd, show=False).replace('\r', '').replace('\n', '')
        try:
            return json.JSONDecoder().raw_decode(o[o.index('JSON:') + 5:].lstrip())[0]
        except ValueError:
            return default

    ipc = 'quickshell -p /usr/share/privos/shell ipc --any-display call -- '

    def shell(*w):
        return d.user(ipc + ' '.join(w), show=False)

    def windows():
        return js('hyprctl clients -j', [])

    def window(title):
        return next((c for c in windows() if c.get('title') == title), None)

    def cursor():
        m = re.search(r'(-?\d+), *(-?\d+)', d.user('hyprctl cursorpos', show=False))
        return (int(m.group(1)), int(m.group(2))) if m else None

    def ask(types, n=1):
        """the app (n = 1), or the same as an ordinary program of the user (n = 2), starts and asks"""
        prog = '/usr/lib/privos/bin/flatpak run ' + ('--env=CAST_CARD=1 ' if card else '') + APP if n == 1 else 'python3 -I /home/user/cast/ask'
        d.user('rm -f /tmp/said%d %s/stop; (setsid %s cast %d > /tmp/said%d 2>&1 &); echo started' % (n, DATA, prog, types, n), show=False)

    def own(seconds, node, *category, hide=''):
        """another app that has a connection of its own to PipeWire, as Discord and OBS ask for one: what it sees there -> the third set of words"""
        d.user('rm -f /tmp/said3; (setsid /usr/lib/privos/bin/flatpak run --filesystem=xdg-run/pipewire-0 %s %s own %d %d %s > /tmp/said3 2>&1 &); echo started' % (hide, APP, seconds, node, ' '.join(category)), show=False)

    def said(n=1):
        """everything it has said so far -> one dictionary (the last word counts), 'lines': all of them"""
        t = d.run('tail -c 6000 /tmp/said%d' % n, show=False).replace('\r', '')
        o = {'lines': []}
        for l in t.splitlines():
            m = re.search(r'(?:SAID )?(\{.*\})\s*$', l)
            if m:
                try:
                    x = json.loads(m.group(1))
                except ValueError:
                    continue
                o['lines'].append(x)
                o.update(x)
        o['text'] = t[-600:]
        return o

    def question(wait=25):
        w = until(lambda: window('PrivOS Question'), wait)
        time.sleep(2)
        return w

    def key(*ks):
        for k in ks:
            d.vm.key(k)
            time.sleep(0.4)

    def casting():
        return js(ipc + 'casting list', None)

    def grows(n=1, wait=2.5):
        a = said(n).get('n', 0)
        time.sleep(wait)
        return said(n).get('n', 0) - a

    def frame(n=1):
        return DATA + '/frame.ppm' if n == 1 else '/tmp/frame.ppm'

    def mean(path, box='0,0,0,0'):
        m = re.search(r'MEAN (\d+) (\d+) (\d+) (\d+) (\d+)', d.run('python3 -I /tmp/look.py mean %s %s' % (path, box), show=False))
        return tuple(int(x) for x in m.groups()) if m else None

    def near(a, b, by=6):
        return a is not None and all(abs(x - y) <= by for x, y in zip(a, b))

    def differs(box='0,0,0,0', n=1):
        """what the app has against a picture of the screen made now -> (same size, mean difference, share of the pixels that are really different)"""
        d.user('grim -t ppm /tmp/g.ppm', show=False)
        m = re.search(r'DIFF (\w+) ([\d.]+) ([\d.]+)', d.run('python3 -I /tmp/look.py diff %s /tmp/g.ppm %s' % (frame(n), box), show=False))
        return (m.group(1) == 'True', float(m.group(2)), float(m.group(3))) if m else (False, 999, 1)

    def keep(name):
        """a picture of what the app has, for the eyes of whoever reads the results"""
        d.run('python3 -I /tmp/look.py png %s 0,0,0,0' % frame(), show=False)
        with open(os.path.join(d.outdir, name + '.png'), 'wb') as f:
            f.write(d.get('/tmp/look.png'))

    def seen(name, box):
        """the mean colour of a part of the real screen (what the user sees)"""
        im = Image.open(d.shot(name)).convert('RGB').crop(box)
        b = im.tobytes()
        return tuple(sum(b[c::3]) // (len(b) // 3) for c in range(3)), len({b[i:i + 3] for i in range(0, len(b), 3)})
    try:
        check('boot', d.boot())
        d.run('install -d -m755 /home/user/cast', show=False)
        for path, text, mode in (('/tmp/ask.py', ASK, '644'), ('/home/user/cast/ask', ASK, '755'), ('/tmp/minibus.py', open(os.path.join(HERE, 'minibus.py'), encoding='utf-8').read(), '644'), ('/tmp/look.py', LOOK, '644'),
                                 ('/tmp/build.sh', BUILD.replace("printf '[Runtime]", MORE + "printf '[Runtime]").replace('sockets=wayland;', 'sockets=wayland;pulseaudio;').replace('Portal Test', NAMED).replace('@APP@', APP), '755')):
            d.put(path, text, mode)
        d.put('/tmp/castclient', open(client, 'rb').read(), '755')
        d.run('install -m755 /tmp/castclient /tmp/minibus.py /home/user/cast/', show=False)
        o = d.run("su - user -c 'bash /tmp/build.sh' 2>&1 | tail -n 12", 240, show=False)
        if not check('an app and its runtime, made of the programs of this image, are installed', APP in o, o):
            return
        if card:
            from gfxdrawtest import STUB
            d.put('/run/stub', STUB, '755')
            d.run('mount --bind /run/stub /usr/lib/privos/gfx-try; mkdir -p /run/screens && tar -xf /dev/vdb -C /run/screens && sh /run/screens/setup.sh 0 && for c in /sys/class/drm/card*-Virtual-1; do echo off > $c/status; done', show=False)
            o = d.run('for c in /sys/class/drm/card*-DP-1; do n=$(basename $c | sed "s/-.*//"); echo "CARD $n $(ls /sys/class/drm/$n/device/drm | grep render)"; done; systemctl restart privos-graphics.service; '
                      'cat /run/privos/graphics.json; echo', show=False)
            c = re.search(r'^CARD (card\d+) (renderD\d+)', o, re.M)
            # (the processor is what draws for this card, and Mesa then makes memory only at the card itself, not at its drawing part: here the one lies over the other)
            if not check('a graphics card that draws', c and '"draw": "card"' in o and '0' in d.run('mount --bind /dev/dri/%s /dev/dri/%s; echo $?' % c.groups(), show=False), o):
                return
        d.start_desktop(wait=10, env='AQ_DRM_DEVICES=/dev/dri/' + c[1] if card else '')
        if not check('the desktop is there, with its shell', 'false' in shell('lock', 'isLocked'), d.run('grep -aE "caused by|ERROR" /tmp/desktop.log | tail -n 5', show=False)):
            return
        # two windows of one colour each, and one in which something moves all the time (a picture comes only when there is something new to see)
        for name, colour in (('Green', '10803c'), ('Blue', '1c3cb4')):
            d.user("cd; (setsid foot -T %s -o colors-dark.background=%s sh -c 'printf \"\\033[?25l\"; sleep 9000' > /tmp/foot-%s.log 2>&1 &)" % (name, colour, name), show=False)
            check('a window of one colour: ' + name, until(lambda: window(name), 10), d.run('cat /tmp/foot-%s.log' % name, show=False))
        d.user("cd; (setsid foot -T Moving sh -c 'while :; do date +%N; sleep 0.1; done' > /dev/null 2>&1 &)", show=False)
        until(lambda: window('Moving'), 10)
        time.sleep(1)
        if card:
            m = (js('hyprctl monitors -j', []) or [{}])[0]
            ask(1)
            question()
            key('right', 'ret')
            r = until(lambda: (lambda s: s if s.get('n', 0) > 5 else None)(said()), 25) or said()
            ok = check('the app takes the pictures out of the memory of the card: they come', r.get('card') is True and r.get('n', 0) > 5 and [r.get('w'), r.get('h')] == [m.get('width'), m.get('height')], (r, m))
            for l in d.run('grep -aiE "dma|gbm|render node|fall" /tmp/desktop.log | cut -c1-200 | sort | uniq -c | tail -n 12', show=False).strip().splitlines():
                print('      ' + l.strip(), flush=True)
            if not ok:
                return
            check('the bar says so', casting() == [{'app': APP, 'what': 'screen', 'name': m['name']}], casting())
            w = window('Green')
            box = '%d,%d,%d,%d' % (w['at'][0] + 10, w['at'][1] + 10, w['size'][0] - 20, w['size'][1] - 20)
            r = differs(box)
            check('... they are the pictures of this screen', r[0] and r[1] < 1.5 and r[2] < 0.004, r)
            print('      %.0f pictures a second (the processor draws)' % (grows(wait=4) / 4))
            d.user('python3 -I - << "EOF"\nimport sys; sys.path.insert(0, "/home/user/cast")\nfrom minibus import Bus, V\nBus().call("org.freedesktop.Notifications", "/org/freedesktop/Notifications", '
                   '"org.freedesktop.Notifications", "Notify", "susssasa{sv}i", ("Chat", 0, "", "Anna", "This is only for you", [], {}, 20000))\nEOF', show=False)
            time.sleep(2)
            r = mean(frame(), '%d,56,352,76' % (m['width'] - 364))
            check('a notification: for the app that place is black', r and r[2:] == (0, 0, 0), r)
            shell('lock', 'lock')
            until(lambda: 'true' in shell('lock', 'isLocked'), 10)
            time.sleep(1.5)
            n = grows(wait=4)
            check('the screen is locked: no pictures', n == 0, n)
            d.vm.type(PW)
            key('ret')
            until(lambda: 'false' in shell('lock', 'isLocked'), 15)
            time.sleep(1)
            check('... unlocked: they go on', 'false' in shell('lock', 'isLocked') and grows() > 1, said())
            shell('casting', 'stop')
            check('`privos-shell casting stop` ends it', until(lambda: casting() == [], 5) and until(lambda: said().get('closed'), 5), said())
            ask(2)
            question()
            key('right', 'ret')
            r = until(lambda: (lambda s: s if s.get('n', 0) > 3 else None)(said()), 15) or said()
            c = casting() or [{}]
            g = window(c[0].get('name', ''))
            time.sleep(1)
            p = mean(frame())
            check('only a window: the app gets that one, in its size, the same way', g and c[0].get('what') == 'window' and r.get('card') is True and [r.get('w'), r.get('h')] == g['size'] and p and sum(p[2:]) > 60, (r, c, p, g and g['size']))
            shell('casting', 'stop')
            until(lambda: casting() == [], 5)
            o = d.run('coredumpctl list --no-pager 2>/dev/null | tail -n 3; dmesg | grep -iE "segfault|traps|general prot" | tail -n 5; echo', show=False).strip()
            check('nothing has crashed', not o, o)
            return
        # ---- what the app can reach by itself
        d.user('/usr/lib/privos/bin/flatpak run %s reach > /tmp/said1 2>&1' % APP, show=False)
        r = said()
        bad = [g for g in r.get('globals', ['?']) if re.search(r'screencopy|image_copy|image_capture|toplevel_export|export_dmabuf|virtual_keyboard|virtual_pointer|toplevel_m|data_control|layer_shell|focus_grab|global_shortcuts|\?', g)]
        check('without the portal the app reaches nothing that films the screen, types or looks at other windows', len(r.get('globals', [])) > 10 and not bad, bad or r)
        o = r.get('out', {})
        check('... it cannot speak with what is behind the portal', r.get('socket') is False and r.get('pipewire') is False and all('Error' in str(o.get('org.freedesktop.impl.portal.desktop.' + x)) for x in ('hyprland', 'privos')), r)
        check('the portal offers screens and windows, always with the question', o.get('ScreenCast', {}).get('AvailableSourceTypes') == 3, o)
        check('... and no screenshots, no remote control, no keys', all(o.get(x) == 'org.freedesktop.DBus.Error.InvalidArgs' for x in ('Screenshot', 'RemoteDesktop', 'GlobalShortcuts', 'InputCapture')), o)
        # ---- no
        t0 = time.time()
        ask(3)
        w = question()
        check('it asks to see the screen: the question is there after %.1f s, in the middle of the screen' % (time.time() - t0), w and w['floating'], (w, said()))
        d.shot('question-1')
        key('ret')
        time.sleep(1)
        check('nothing is chosen beforehand: Return shares nothing', window('PrivOS Question') and 'selected' not in said() and casting() == [], said())
        key('esc')
        r = until(lambda: (lambda s: s if 'selected' in s else None)(said()), 8) or said()
        check('Esc: the app sees nothing, and is told so', r.get('selected') == 1 and window('PrivOS Question') is None, r)
        # ---- the whole screen; another app has its own connection to PipeWire, and lies in wait
        own(90, 0)
        until(lambda: 'node' in said(3), 15)
        ask(3)
        question()
        key('right')
        time.sleep(0.5)
        d.shot('question-2')
        key('ret')
        r = until(lambda: (lambda s: s if s.get('n', 0) > 5 else None)(said()), 20) or said()
        ok = check('the screen is chosen and shared: pictures come', r.get('n', 0) > 5 and (r.get('w'), r.get('h')) == (1280, 800), r)
        o = {x['class'] for x in r['lines'] if 'node' in x}
        check('... the connection that it was given shows this one source, and no sound', 'Video/Source' in o and o <= {'Video/Source', 'Stream/Input/Video'}, o)
        check('... it is told what it is, and nothing it could use the next time', r.get('results', {}).get('streams', [[0, {}]])[0][1].get('source_type') == 1 and 'restore_token' not in r.get('results', {}), r.get('results'))
        time.sleep(1)
        check('the bar says so', casting() == [{'app': APP, 'what': 'screen', 'name': 'Virtual-1'}], casting())
        d.shot('sign-1')
        if not ok:
            print(d.run('cat /tmp/said1; ps -eo pid,etimes,stat,args | grep -E "[p]ortal|[q]uickshell|[c]ast"; dmesg | grep -iE "segfault|traps|general prot" | tail -n 5; grep -aE "sc\\]|screencopy|pipewire|portal|terminate|what" /tmp/desktop.log | tail -n 40 | cut -c1-240', show=False))
            return
        time.sleep(1)
        w = window('Green')
        box = '%d,%d,%d,%d' % (w['at'][0] + 10, w['at'][1] + 10, w['size'][0] - 20, w['size'][1] - 20)
        r = differs(box)
        check('... they are the pictures of this screen', r[0] and r[1] < 1.5 and r[2] < 0.004, r)
        n = grows(wait=4) / 4
        print('      %.0f pictures a second (the processor draws)' % n)
        check('... they go on', n > 3, n)
        # ---- the other app: the pictures are not for it
        lines = d.run('grep -c Audio/Sink /tmp/said3; grep -c Video/Source /tmp/said3; echo', show=False).split()
        r = said(3)
        check('another app that may speak with PipeWire directly has waited for this: it sees the loudspeakers, but no pictures', lines[-2:-1] and int(lines[-2]) > 0 and lines[-1] == '0' and r.get('n') == 0, (lines, r))
        d.run("pkill -u user -f 'castclient own'; sleep 0.5; echo", show=False)
        node = said()['results']['streams'][0][0]
        for name, category, hide in (('... it knows the number of the picture source', (), ''), ('... it calls itself a manager', ('Manager',), ''), ('... it hides that it comes from a sandbox', (), HIDE)):
            own(5, node, *category, hide=hide)
            until(lambda: said(3).get('state') == 'end', 15)
            check(name + ': no pictures', said(3).get('n') == 0 and said(3).get('state') == 'end', said(3))
        check('... the app that you have chosen still gets them', grows() > 3, said())
        # ---- what the others do not see
        d.user('python3 -I - << "EOF"\nimport sys; sys.path.insert(0, "/home/user/cast")\nfrom minibus import Bus, V\nBus().call("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify", "susssasa{sv}i", ("Chat", 0, "", "Anna", "This is only for you", [], {}, 20000))\nEOF', show=False)
        time.sleep(2)
        (rgb, colours) = seen('notification-real', (916, 56, 1268, 132))
        r = mean(frame(), '916,56,352,76')
        keep('notification-app')
        check('a notification: you see it, for the app that place is black', colours > 20 and r and r[2:] == (0, 0, 0), (rgb, colours, r))
        at = (w['at'][0] + 20, w['at'][1] + 200)
        r = [seen('notification-real-2', at + (at[0] + 100, at[1] + 100))[0], mean(frame(), '%d,%d,100,100' % at)]
        check('... only that place', near(r[1][2:], r[0]), r)
        shell('casting', 'show')
        time.sleep(1)
        d.shot('sign-2-card')
        # ---- a second one asks at the same time, an ordinary program
        key('esc')
        ask(1, 2)
        w = question()
        check('another program asks: the first one still gets pictures meanwhile', w and grows() > 3, (w, said(2)))
        d.shot('question-3-program')
        key('right', 'ret')
        r = until(lambda: (lambda s: s if s.get('n', 0) > 5 else None)(said(2)), 15) or said(2)
        check('... both see the screen, and the bar names both', r.get('n', 0) > 5 and grows() > 3 and [c['app'] for c in casting() or []] == [APP, ''], (r, casting()))
        d.run("pkill -u user -f '/home/user/cast/ask'; pkill -u user -f 'castclient video .* /tmp/frame.ppm'; sleep 1.5", show=False)
        check('... one of them ends: its name goes, the other one goes on', [c['app'] for c in casting() or []] == [APP] and grows() > 3, casting())
        # ---- locked
        shell('lock', 'lock')
        until(lambda: 'true' in shell('lock', 'isLocked'), 10)
        time.sleep(1.5)
        n = grows(wait=4)
        check('the screen is locked: no pictures', n == 0, n)
        d.shot('locked')
        d.vm.type(PW)
        key('ret')
        until(lambda: 'false' in shell('lock', 'isLocked'), 15)
        time.sleep(1)
        check('... unlocked: they go on', 'false' in shell('lock', 'isLocked') and grows() > 3, said())
        # ---- the shell ends and comes back
        d.run('pkill -KILL -u user -x quickshell; sleep 1.5; echo ended', show=False)
        n = grows(wait=2)
        check('the shell is gone, so no sign: no pictures', n == 0, n)
        d.user('(setsid privos-shell > /tmp/shell2.log 2>&1 &)', show=False)
        r = until(lambda: casting() or None, 20)
        time.sleep(1)
        check('... it is back: the sign, too, and the pictures', r == [{'app': APP, 'what': 'screen', 'name': 'Virtual-1'}] and grows() > 3, (r, said()))
        # ---- ended with the mouse
        d.vm.click_at(1000, 11, cursor)
        time.sleep(1.2)
        p = d.shot('sign-3')
        shell('casting', 'show') if not re.search('privos-casting', d.user('hyprctl layers', show=False)) else None
        time.sleep(1)
        d.shot('sign-4-card')
        d.vm.click_at(912 + 60 + 75, 30 + 14 + 78, cursor)
        r = until(lambda: (lambda s: s if s.get('closed') else None)(said()), 8) or said()
        check('"Stop sharing": the app is told that it is over', r.get('closed') is True, r)
        check('... and gets nothing any more; the sign is gone', casting() == [] and grows() == 0, casting())
        d.user('python3 -I - << "EOF"\nimport sys; sys.path.insert(0, "/home/user/cast")\nfrom minibus import Bus\nBus().call("org.freedesktop.Notifications", "/org/freedesktop/Notifications", "org.freedesktop.Notifications", "Notify", "susssasa{sv}i", ("Chat", 0, "", "Anna", "This is only for you", [], {}, 20000))\nEOF', show=False)
        time.sleep(1.5)
        d.user('grim -t ppm /tmp/g.ppm', show=False)
        r = d.run('python3 -I - << "EOF"\nd = open("/tmp/g.ppm", "rb").read()[-1280*800*3:]\nprint("COLOURS", len({d[(y*1280+x)*3:(y*1280+x)*3+3] for y in range(56, 132) for x in range(916, 1268)}))\nEOF', show=False)
        check('nobody looks any more: a picture of your own shows the notification', int(re.search(r'COLOURS (\d+)', r).group(1)) > 20, r)
        # ---- one window
        ask(2)
        question()
        d.shot('question-4-windows')
        order = [c['title'] for c in windows()]
        key('right', 'ret')
        r = until(lambda: (lambda s: s if s.get('n', 0) > 3 else None)(said()), 15) or said()
        c = casting() or [{}]
        g = window(c[0].get('name', ''))
        want = {'Green': lambda r, g, b: g > r + 60 and g > b + 40, 'Blue': lambda r, g, b: b > g + 60 and b > r + 60}.get(c[0].get('name'))
        time.sleep(1)
        m = mean(frame())
        ok = check('only a window: the app gets that one, in its size and colour', g and c[0].get('what') == 'window' and m and want and want(*m[2:]) and [r['w'], r['h']] == g['size'], (r, c, m, g and g['size'], order))
        other = 'Blue' if c[0].get('name') == 'Green' else 'Green'
        d.eval('hl.dispatch(hl.dsp.window.fullscreen({ window = "title:^%s$" }))' % other, show=False)
        time.sleep(2)
        d.shot('window-covered')
        m = mean(frame())
        check('... the other one covers the whole screen: it still sees its own only', ok and want(*m[2:]), m)
        d.eval('hl.dispatch(hl.dsp.window.fullscreen({ window = "title:^%s$" }))' % other, show=False)
        time.sleep(1.5)
        r = said()
        d.eval('hl.dispatch(hl.dsp.window.close({ window = "title:^%s$" }))' % c[0].get('name'), show=False)
        r = until(lambda: (lambda s: s if s.get('closed') else None)(said()), 8) or said()
        check('... the window is closed: so is the sharing, and the app is told', r.get('closed') is True and casting() == [], (r, casting()))
        # ---- a second screen, and somebody pulls it out
        d.user('hyprctl output create headless', show=False)
        until(lambda: len(js('hyprctl monitors -j', [])) == 2, 10)
        time.sleep(3)
        more = next((m for m in js('hyprctl monitors -j', []) if m['name'] != 'Virtual-1'), {})
        ask(1)
        question()
        d.shot('question-5-screens')
        key('right', 'right', 'ret')
        r = until(lambda: (lambda s: s if s.get('n', 0) > 0 else None)(said()), 15) or said()
        c = casting() or [{}]
        check('two screens: the second one is chosen, the app gets that one', c[0].get('name') == more.get('name') and [r.get('w'), r.get('h')] == [more.get('width'), more.get('height')], (r, c, more))
        d.user('hyprctl output remove ' + more.get('name', 'x'), show=False)
        r = until(lambda: (lambda s: s if s.get('closed') else None)(said()), 8) or said()
        check('... that screen is gone: so is the sharing, and the app is told', r.get('closed') is True and casting() == [], (r, casting()))
        time.sleep(2)
        # ---- the app ends it, or is gone
        ask(1)
        question()
        key('right', 'ret')
        until(lambda: said().get('n', 0) > 3, 15)
        was = casting()
        d.user('mkdir -p %s; touch %s/stop' % (DATA, DATA), show=False)
        r = until(lambda: (lambda s: s if s.get('ended') else None)(said()), 8) or said()
        check('the app ends it by itself: the sign goes', was and r.get('ended') and until(lambda: casting() == [], 5), (was, r, casting()))
        ask(1)
        question()
        key('right', 'ret')
        until(lambda: said().get('n', 0) > 3, 15)
        was = casting()
        d.run("pkill -KILL -u user -f /app/bin/", show=False)
        check('the app is killed: the sign goes', was and until(lambda: casting() == [], 8), (was, casting()))
        ask(1)
        question()
        d.run("pkill -KILL -u user -f /app/bin/", show=False)
        check('the app is killed while it asks: the question goes', until(lambda: window('PrivOS Question') is None, 8))
        # ---- the vault
        from keeptest import FILL, VAULT_PW
        d.put('/tmp/fill.py', FILL % {'vault': VAULT_PW, 'hard': 'x-9-y', 'key': 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'})
        o = d.user('python3 -I /tmp/fill.py', show=False)
        state = lambda: js(ipc + 'vault state', {})
        d.user('privos-shell type', show=False)
        until(lambda: state().get('type'), 8)
        time.sleep(1.5)
        d.vm.type(VAULT_PW)
        key('ret')
        s = until(lambda: state() if state().get('vault') == 'open' else None, 20)
        key('esc')
        d.user('privos-shell vault logins', show=False)
        until(lambda: window('PrivOS Files'), 15)
        time.sleep(2)
        ask(1)
        question()
        key('right', 'ret')
        until(lambda: said().get('n', 0) > 3, 15)
        time.sleep(1.5)
        w = window('PrivOS Files')
        if check('the vault is open in the Files window', s and w and 'FILLED' in o, (s, state(), o[-300:])):
            (x, y), (ww, h) = w['at'], w['size']
            box = (x + 20, y + 60, x + ww - 20, y + h - 20)
            _, colours = seen('vault-real', box)
            m = mean(frame(), '%d,%d,%d,%d' % (box[0], box[1], box[2] - box[0], box[3] - box[1]))
            keep('vault-app')
            check('... you see it, for the app the window is black', colours > 20 and m and m[2:] == (0, 0, 0), (colours, m))
            shell('vault', 'lock')
            time.sleep(2)
            m = mean(frame(), '%d,%d,%d,%d' % (box[0], box[1], box[2] - box[0], box[3] - box[1]))
            check('... the vault is locked again: the window is seen', m and m[2:] != (0, 0, 0), m)
        shell('casting', 'stop')
        check('`privos-shell casting stop` ends it as well', until(lambda: casting() == [], 5) and until(lambda: said().get('closed'), 5), said())
        # ---- no shell at all: it ends by itself
        ask(1)
        question()
        key('right', 'ret')
        until(lambda: said().get('n', 0) > 3, 15)
        d.run('pkill -KILL -u user -x quickshell; echo ended', show=False)
        r = until(lambda: (lambda s: s if s.get('closed') else None)(said()), 20) or said()
        check('no shell comes back within ten seconds: the sharing ends', r.get('closed') is True, r)
        ask(1)
        r = until(lambda: (lambda s: s if 'selected' in s else None)(said()), 20) or said()
        check('... without it nothing can be asked: the app gets nothing', r.get('selected') == 1, r)
        d.user('(setsid privos-shell > /tmp/shell2.log 2>&1 &)', show=False)
        until(lambda: casting() == [], 20)
        # ---- sound
        d.run('python3 -I - << "EOF"\nimport math, struct, wave\nfor name, hz in (("low", 330), ("high", 880)):\n    w = wave.open("/tmp/%s.wav" % name, "wb"); w.setnchannels(2); w.setsampwidth(2); w.setframerate(48000)\n'
              '    w.writeframes(b"".join(struct.pack("<hh", *[int(12000 * math.sin(2 * math.pi * hz * i / 48000))] * 2) for i in range(48000 * 12))); w.close()\nEOF\nchmod 644 /tmp/*.wav', show=False)

        def hears(*what, hide=''):
            d.user('/usr/lib/privos/bin/flatpak run %s %s sound %s > /tmp/said1 2>&1' % (hide, APP, ' '.join(what)), show=False)
            return said()
        d.user('(setsid privos-play /tmp/low.wav > /dev/null 2>&1 &); sleep 1', show=False)
        r = hears('monitor', '3')
        check('the sound of the computer: the app can take it along (as Discord does)', 320 < r.get('hz', 0) < 340 and r.get('rms', 0) > 0.05, r)
        d.run('install -o user -g user -m644 /tmp/high.wav %s/high.wav' % DATA, show=False)
        d.user('pkill privos-play; sleep 0.5; (setsid /usr/lib/privos/bin/flatpak run --filesystem=xdg-run/pipewire-0 --command=privos-play %s %s/high.wav > /tmp/said3 2>&1 &); sleep 2' % (APP, DATA), show=False)
        r = hears('monitor', '3')
        check('... an app that speaks with PipeWire directly plays its sound', 870 < r.get('hz', 0) < 890 and r.get('rms', 0) > 0.05, (r, said(3)['text']))
        d.user('pkill privos-play; sleep 0.5; (setsid privos-play /tmp/low.wav > /dev/null 2>&1 &); (setsid pacat --playback --rate=48000 --channels=2 --format=s16le --client-name=Player /tmp/high.wav > /dev/null 2>&1 &); sleep 1', show=False)
        r = hears('app', '3', 'Player')
        check('... or that of one program only', 870 < r.get('hz', 0) < 890 and r.get('rms', 0) > 0.05, r)
        print('      ' + json.dumps([x for x in r['lines'] if 'stream' in x]))
        # ---- the sound server does nothing for an app that the app itself may not do
        d.user('/usr/lib/privos/bin/flatpak run --filesystem=xdg-run/pipewire-0 %s sound make > /tmp/said3 2>&1; /home/user/cast/castclient make > /tmp/said4 2>&1' % APP, show=False)
        r = said(3), said(4)
        check('an app cannot make a part of the sound server work for it (outside of its sandbox); an ordinary program can', r[0].get('refused') and 'made' not in r[0] and r[0].get('state') == 'end' and r[1].get('made', 0) > 0, r)
        r = hears('module', 'module-null-sink')
        check('... nor make its PulseAudio side load a module', r.get('module') == 'Access denied', r)
        r = hears('volume'), hears('volume', hide=HIDE)
        check('... nor turn the loudspeakers down for everybody, also when it hides that it comes from a sandbox', [x.get('volume') for x in r] == ['Access denied'] * 2, r)
        r = d.run('cat /proc/asound/card*/pcm*c/sub*/status | sort | uniq -c', show=False)
        check('... and the microphone stays off', 'RUNNING' not in r, r)
        d.user('pkill privos-play; pkill pacat', show=False)
        # ---- complaints
        r = d.run("pgrep -c -u user -x xdg-desktop-por; ps -o rss=,args= -u user | grep -E 'desktop-porta[l]' | cut -c1-120", show=False)
        for l in r.strip().splitlines()[1:]:
            print('      ' + l.strip())
        d.run("strings /run/user/1000/quickshell/by-id/*/log.qslog 2>/dev/null | grep -E 'WARN|ERROR|FATAL|Error' | grep -E '\\.qml|TypeError|ReferenceError' | sort | uniq -c | tail -n 8 | cut -c1-240 > /tmp/complaints; stat -c 'size=%s' /tmp/complaints", show=False)
        o = d.run('cat /tmp/complaints; echo; echo size=$(stat -c %s /tmp/complaints)', show=False)
        check('the shell has nothing to complain about', 'size=0' in o, o)
        d.run('grep -iE "screencopy|xdph|pipewire" /tmp/desktop.log | sort | uniq -c | sort -rn | head -n 12 | cut -c1-200 > /tmp/words', show=False)
        for l in d.run('cat /tmp/words', show=False).strip().splitlines():
            print('      ' + l.strip())
    finally:
        d.close()


def main():
    a = sys.argv[1:]
    if len(a) not in (2, 3) or a[0].startswith('-') or a[2:] not in ([], ['--card']):
        sys.exit(__doc__)
    os.makedirs(a[1], exist_ok=True)
    vm(a[0], a[1], len(a) == 3)
    print('casttest: %d checks, %s' % (portaltest.total, 'all ok' if not portaltest.bad else '%d FAILED:' % len(portaltest.bad)))
    for b in portaltest.bad:
        print('  - ' + b)
    sys.exit(1 if portaltest.bad else 0)


if __name__ == '__main__':
    main()
