#!/usr/bin/env python3
"""What an app in a sandbox may ask the desktop for (branding/portal, branding/shell/Portal.qml): a file, a place to save one, a link for the browser, how the
desktop looks, a notification.

    python3 -I tools/portaltest.py --host               on this computer, in a few seconds: the backend on a D-Bus of its own with a stand-in for the shell, and the
                                                        mounting in a user namespace. Nothing appears on the screen, nothing of the real session is touched
    python3 -u -I tools/portaltest.py IMAGE OUTDIR      in a test VM without a network: an app is made there from the programs of the image, installed with Flatpak
                                                        and asks for everything through the real portal; the windows are used with the mouse and the keyboard"""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from minibus import Bus, CALL, DBusError, SIGNAL, V

SRC = os.path.join(HERE, '..', 'branding', 'portal')
NAME, PATH, IMPL = 'org.freedesktop.impl.portal.desktop.privos', '/org/freedesktop/portal/desktop', 'org.freedesktop.impl.portal.'
total, bad = 0, []


def check(name, ok, detail=''):
    global total
    total += 1
    if not ok:
        bad.append(name)
    print(('ok    ' if ok else 'FAIL  ') + name + ('' if ok else '   [' + str(detail)[:900] + ']'), flush=True)
    return bool(ok)


# ------------------------------------------------------------------------------------------------ on this computer: the backend
class Shell:
    """what Portal.qml does: a socket, a line of JSON in, a line out"""

    def __init__(self, path):
        self.asked, self.gone, self.say, self.held = [], 0, {'response': 1}, []
        self.s = socket.socket(socket.AF_UNIX)
        self.s.bind(path)
        self.s.listen(9)
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        f = c.makefile('rw')
        line = f.readline()
        self.asked.append(json.loads(line))
        if self.say is not None:
            f.write(json.dumps(self.say) + '\n')
            f.flush()
        while c.recv(100):
            pass
        self.gone += 1


def until(what, wait=5):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        r = what()
        if r:
            return r
        time.sleep(0.02)
    return what()


def host(tmp):
    run, conf = tmp + '/run', tmp + '/config'
    os.makedirs(conf + '/privos')
    os.mkdir(run, 0o700)
    open(conf + '/privos/settings.json', 'w').write('{"accent": "#7f3fff"}')
    flags = '-std=gnu11 -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=3 -fsanitize=address,undefined -fno-omit-frame-pointer -g'.split()
    libs = subprocess.run(['pkg-config', '--cflags', '--libs', 'gio-unix-2.0', 'json-glib-1.0'], capture_output=True, text=True).stdout.split()
    for prog, more in (('privos-portal', libs), ('fusermount3', [])):
        r = subprocess.run(['gcc', *flags, '-o', '%s/%s' % (tmp, prog), '%s/%s.c' % (SRC, prog), *more], capture_output=True, text=True)
        if not check('%s compiles without a warning' % prog, r.returncode == 0, r.stderr):
            return
    data = tmp + '/data'
    os.makedirs(data + '/applications')
    open(data + '/applications/org.example.Chat.desktop', 'w').write('[Desktop Entry]\nType=Application\nName=Chat\nExec=/usr/bin/true\nIcon=chat-icon\n')
    env = dict(PATH=os.environ['PATH'], HOME=tmp, XDG_RUNTIME_DIR=run, XDG_CONFIG_HOME=conf, XDG_DATA_DIRS=data, XDG_DATA_HOME=tmp + '/none', LANG='C.UTF-8', G_DEBUG='fatal-criticals', ASAN_OPTIONS='detect_leaks=0',
               XCURSOR_THEME='plume-pixel', XCURSOR_SIZE='24')
    open(tmp + '/bus.conf', 'w').write('<busconfig><type>session</type><listen>unix:path=%s/bus</listen><policy context="default"><allow send_destination="*" eavesdrop="true"/>'
                                       '<allow eavesdrop="true"/><allow own="*"/></policy></busconfig>' % run)
    procs = [subprocess.Popen(['dbus-daemon', '--config-file=' + tmp + '/bus.conf', '--nofork', '--nopidfile'], env=env)]
    until(lambda: os.path.exists(run + '/bus'))
    env['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=%s/bus' % run
    log = open(tmp + '/portal.log', 'w')
    try:
        note = Bus(env['DBUS_SESSION_BUS_ADDRESS'])
        note.own('org.freedesktop.Notifications')
        procs.append(subprocess.Popen([tmp + '/privos-portal'], env=env, stderr=log))
        bus = Bus(env['DBUS_SESSION_BUS_ADDRESS'])
        bus.typed = True
        dbus = ('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus')
        if not check('it takes its name', until(lambda: bus.call(*dbus, 'NameHasOwner', 's', (NAME,))[0])):
            return
        n = [0]

        def call(iface, member, sig, *args, wait=8):
            """a question of the portal, with a handle of its own -> (response, results)"""
            n[0] += 1
            return tuple(bus.call(NAME, PATH, IMPL + iface, member, 'o' + sig, ('/req/%d' % n[0],) + args, timeout=wait))
        options = {'multiple': V('b', True), 'accept_label': V('s', '_Send'), 'filters': V('a(sa(us))', [('Pictures', [(1, 'image/*')]), ('Ä "quoted"\n', [(0, '*.x')])]),
                   'current_folder': V('ay', b'/home/user/\xc3\xa4 b\0'), 'choices': V('a(ssa(ss)s)', [('c', 'Coding', [('u', 'UTF-8')], 'u')]), 'modal': V('b', True), 'junk': V('v', V('i', 3))}
        r = call('FileChooser', 'OpenFile', 'sssa{sv}', 'org.example.Chat', 'wayland:x', 'Send', options)
        check('no shell: the question ends at once, and is not a file', r[0] == 2 and r[1] == {}, r)
        shell = Shell(run + '/privos-portal')
        shell.say = {'response': 0, 'paths': ['/home/user/ä b/1 % #.png', '/2'], 'filter': 1, 'choices': [['c', 'u']]}
        r = call('FileChooser', 'OpenFile', 'sssa{sv}', 'org.example.Chat', 'wayland:x', 'Send', options)
        q = shell.asked[-1]
        check('a file is asked for: the shell gets all of it', q == {'kind': 'open', 'app': 'org.example.Chat', 'title': 'Send', 'accept_label': '_Send', 'multiple': True, 'current_folder': '/home/user/ä b',
              'filters': [['Pictures', [[1, 'image/*']]], ['Ä "quoted"\n', [[0, '*.x']]]], 'choices': [['c', 'Coding', [['u', 'UTF-8']], 'u']]}, q)
        check('... and the app gets the files, as addresses, with the kind and the choices', r == (0, {'uris': V('as', ['file:///home/user/%C3%A4%20b/1%20%25%20%23.png', 'file:///2']), 'writable': V('b', True),
              'choices': V('a(ss)', [('c', 'u')]), 'current_filter': V('(sa(us))', ('Ä "quoted"\n', [(0, '*.x')]))}), r)
        check('... and the connection ends', until(lambda: shell.gone == 1), shell.gone)
        shell.say = {'response': 1}
        r = call('FileChooser', 'SaveFile', 'sssa{sv}', '', '', 'Save', {'current_name': V('s', 'a.txt'), 'current_file': V('ay', b'/tmp/a.txt\0')})
        check('saving, cancelled', r == (1, {}) and shell.asked[-1] == {'kind': 'save', 'app': '', 'title': 'Save', 'current_name': 'a.txt', 'current_file': '/tmp/a.txt'}, (r, shell.asked[-1]))
        shell.say = {'response': 0, 'paths': ['/d/a', '/d/b'], 'filter': 7}
        r = call('FileChooser', 'SaveFiles', 'sssa{sv}', 'x', '', 'Save', {'files': V('aay', [b'a\0', b'b\0', b'\xff\0', b'\0'])})
        check('several names', r == (0, {'uris': V('as', ['file:///d/a', 'file:///d/b']), 'writable': V('b', True)}) and shell.asked[-1]['files'] == ['a', 'b'], (r, shell.asked[-1]))
        for what, say in (('no JSON', 'x'), ('a number', 5), ('a list', [1]), ('an unknown answer', {'response': 99}), ('odd parts', {'response': 0, 'paths': 7, 'choices': [[1], 'x', ['a', 'b']], 'choice': None})):
            shell.say = say
            r = call('FileChooser', 'OpenFile', 'sssa{sv}', 'x', '', '', {})
            check('a shell that says nonsense (%s) does no harm' % what, r[0] in (0, 2) and 'uris' not in r[1], r)
        # ---- taken back
        shell.say, shell.gone = None, 0
        other = Bus(env['DBUS_SESSION_BUS_ADDRESS'])
        got = []
        t = threading.Thread(target=lambda: got.append(call('FileChooser', 'OpenFile', 'sssa{sv}', 'x', '', 'waits', {})))
        t.start()
        until(lambda: shell.asked[-1].get('title') == 'waits')
        time.sleep(0.2)
        check('a question waits as long as the user does', not got and shell.gone == 0, got)
        other.call(NAME, '/req/%d' % n[0], IMPL + 'Request', 'Close')
        t.join(5)
        check('the app takes it back: it is over for the app, and the window goes', got and got[0][0] == 1 and until(lambda: shell.gone == 1), (got, shell.gone))
        try:
            other.call(NAME, '/req/%d' % n[0], IMPL + 'Request', 'Close')
            gone = False
        except DBusError:
            gone = True
        check('... nothing of it is left', gone)
        # ---- which program
        shell.say = {'response': 0, 'choice': 'zen'}
        r = call('AppChooser', 'ChooseApplication', 'ssasa{sv}', 'x', '', ['zen', 'vim'], {'last_choice': V('s', 'vim'), 'uri': V('s', 'https://example.org'), 'content_type': V('s', 'x-scheme-handler/https')})
        check('which program', r == (0, {'choice': V('s', 'zen')}) and shell.asked[-1] == {'kind': 'app', 'app': 'x', 'apps': ['zen', 'vim'], 'last_choice': 'vim', 'content_type': 'x-scheme-handler/https',
              'uri': 'https://example.org'}, (r, shell.asked[-1]))
        shell.say = {'response': 0, 'choices': [['a', 'true']]}
        r = call('Access', 'AccessDialog', 'sssssa{sv}', 'x', '', 'Title', 'Sub', 'Body', {'grant_label': V('s', 'Yes'), 'icon': V('s', 'x')})
        check('may it do something?', r == (0, {'choices': V('a(ss)', [('a', 'true')])}) and shell.asked[-1] == {'kind': 'access', 'app': 'x', 'title': 'Title', 'subtitle': 'Sub', 'body': 'Body', 'grant_label': 'Yes'}, (r, shell.asked[-1]))
        # ---- the look
        r = bus.call(NAME, PATH, IMPL + 'Settings', 'ReadAll', 'as', (['org.freedesktop.*'],))[0]
        a = r.get('org.freedesktop.appearance', {})
        check('the look: dark, the accent colour of the shell', list(r) == ['org.freedesktop.appearance'] and a['color-scheme'] == V('u', 1) and a['accent-color'].sig == '(ddd)'
              and [round(v * 255) for v in a['accent-color'].value] == [0x7f, 0x3f, 0xff] and a['reduced-motion'] == V('u', 0), r)
        r = bus.call(NAME, PATH, IMPL + 'Settings', 'ReadAll', 'as', ([],))[0]
        check('... all of it: the mouse pointer too', sorted(r) == ['org.freedesktop.appearance', 'org.gnome.desktop.interface'] and r['org.gnome.desktop.interface']['cursor-theme'] == V('s', 'plume-pixel'), r)
        check('... one of it', bus.call(NAME, PATH, IMPL + 'Settings', 'Read', 'ss', ('org.gnome.desktop.interface', 'color-scheme'))[0] == V('s', 'prefer-dark'))
        try:
            bus.call(NAME, PATH, IMPL + 'Settings', 'Read', 'ss', ('a', 'b'))
            err = ''
        except DBusError as e:
            err = e.name
        check('... one that is not there', err == 'org.freedesktop.portal.Error.NotFound', err)
        bus.call(*dbus, 'AddMatch', 's', ("type='signal',interface='%sSettings'" % IMPL,))
        bus.waiting.clear()

        def write(text):
            """as Prefs.qml does: a new file in the place of the old one"""
            open(conf + '/privos/new', 'w').write(text)
            os.rename(conf + '/privos/new', conf + '/privos/settings.json')
            out, end = [], time.monotonic() + 1.5
            while time.monotonic() < end:
                m = bus.next(0.2)
                if m and m.kind == SIGNAL and m.member == 'SettingChanged':
                    out.append(tuple(m.args[:2]) + (m.args[2],))
            return out
        r = write('{"accent": "#ff0000", "animations": "off"}')
        check('a change in Settings is told to the apps, and only the change', {(a, b) for a, b, _ in r} == {('org.freedesktop.appearance', 'accent-color'), ('org.freedesktop.appearance', 'reduced-motion'),
              ('org.gnome.desktop.interface', 'enable-animations')} and len(r) == 3, r)
        check('... a file that is broken changes nothing but falls back', len(write('{"accent": 5, "animations": [')) == 3 and write('[]') == [])
        # ---- notifications
        note.typed = True
        note.waiting.clear()
        got = []

        def shown(number):
            """the shell's side of one notification"""
            while True:
                m = note.next(5)
                if m is None or m.kind == CALL:
                    break
            got.append((m.member, m.args) if m else None)
            if m:
                note.answer(m, *(('u', (number,)) if m.member == 'Notify' else ()))

        def send(member, sig, args, number=0):
            t = threading.Thread(target=shown, args=(number,))
            t.start()
            bus.call(NAME, PATH, IMPL + 'Notification', member, sig, args)
            t.join(6)
            return got[-1]
        body = {'title': V('s', 'Anna'), 'body': V('s', 'a <b>& c'), 'priority': V('s', 'urgent'), 'default-action': V('s', 'app.open'), 'default-action-target': V('s', 'chat7'),
                'buttons': V('aa{sv}', [{'label': V('s', 'Answer'), 'action': V('s', 'app.answer')}, {'label': V('s', 'broken')}])}
        m = send('AddNotification', 'ssa{sv}', ('org.example.Chat', 'one', body), 41)
        check('a notification: the shell gets it with the name of the app, its text as text', m and m[0] == 'Notify' and m[1][:6] == ['Chat', 0, 'chat-icon', 'Anna', 'a <b>& c', ['default', '', 'button app.answer', 'Answer']]
              and m[1][6] == {'urgency': V('y', 2), 'desktop-entry': V('s', 'org.example.Chat')}, m)
        m = send('AddNotification', 'ssa{sv}', ('org.example.Chat', 'one', {'title': V('s', 'Anna again'), 'default-action': V('s', 'app.open'), 'default-action-target': V('s', 'chat7')}), 41)
        check('... the same one again replaces it', m and m[1][1] == 41 and m[1][3] == 'Anna again', m)
        m = send('AddNotification', 'ssa{sv}', ('org.example.Chat', 'two', {'title': V('s', 'T'), 'markup-body': V('s', 'a <b>bold</b> <a href="https://x.org">link</a> &lt;3 &amp;amp; R&D <br')}), 42)
        check('... tags are left out', m and m[1][4] == 'a bold link <3 &amp; R&D ', m)
        bus.call(*dbus, 'AddMatch', 's', ("type='signal',interface='%sNotification'" % IMPL,))
        bus.waiting.clear()
        note.signal('/org/freedesktop/Notifications', 'org.freedesktop.Notifications', 'ActionInvoked', 'us', (41, 'default'))
        note.signal('/org/freedesktop/Notifications', 'org.freedesktop.Notifications', 'ActionInvoked', 'us', (40, 'default'))
        m = bus.next(3)
        check('... a click on it reaches the app, with what the app wanted to know', m and m.member == 'ActionInvoked' and m.args == ['org.example.Chat', 'one', 'app.open', [V('s', 'chat7')]] and bus.next(0.3) is None, m and m.args)
        m = send('RemoveNotification', 'ss', ('org.example.Chat', 'one'))
        check('... and the app can take it away', m == ('CloseNotification', [41]), m)
        note.signal('/org/freedesktop/Notifications', 'org.freedesktop.Notifications', 'ActionInvoked', 'us', (41, 'default'))
        check('... after that nothing is told any more', bus.next(0.4) is None)
        r = bus.call(NAME, PATH, 'org.freedesktop.DBus.Properties', 'GetAll', 's', (IMPL + 'Notification',))[0]
        check('its version', r == {'SupportedOptions': V('a{sv}', {}), 'version': V('u', 2)}, r)
        check('it still runs', procs[-1].poll() is None)
    finally:
        for p in reversed(procs):
            p.terminate()
        for p in procs:
            p.wait(5)
        log.close()
        text = open(tmp + '/portal.log').read()
        check('nothing was reported by the checkers of the compiler', 'ERROR' not in text and 'runtime error' not in text and 'CRITICAL' not in text, text)
        for l in text.splitlines()[:6]:
            print('      ' + l[:200])


# ------------------------------------------------------------------------------------------------ on this computer: the mounting, in a namespace
INSIDE = r'''
import os, socket, struct, subprocess, sys, threading, time
tmp, src = sys.argv[1:3]
def say(name, ok, detail=''): print('@' + repr((name, bool(ok), str(detail)[:600])), flush=True)
def sh(*c): return subprocess.run(c, capture_output=True, text=True)
sh('mount', '-t', 'tmpfs', 'none', '/run')
os.makedirs('/run/user/0', 0o700); os.makedirs('/run/privos')
root = socket.socket(socket.AF_UNIX); root.bind('/run/privos/docs.sock'); root.listen(5)
def serve():
    while True:
        c, _ = root.accept()
        subprocess.run([sys.executable, '-I', src + '/docs-mount.py'], stdin=c, stderr=open(tmp + '/docs.log', 'a'))
        c.close()
threading.Thread(target=serve, daemon=True).start()
prog = tmp + '/fusermount3'
def mounts(): return [l.split(' ')[4] + ' ' + l.split(' - ')[1].split(' ')[0] + ' ' + l.split(' ')[5] for l in open('/proc/self/mountinfo') if ' - fuse' in l and ' /run/user/0/' in l]
def fuse(place, options, take=True):
    """what libfuse does -> (the open /dev/fuse or None, our end of the socket, the program)"""
    a, b = socket.socketpair()
    os.set_inheritable(a.fileno(), True)
    p = subprocess.Popen([prog, '-o', options, '--', place], env={'_FUSE_COMMFD': str(a.fileno())}, pass_fds=[a.fileno()], stderr=subprocess.PIPE, text=True)
    a.close()
    b.settimeout(5)
    if not take:
        b.close()
        return None, None, p
    try: _, fds, _, _ = socket.recv_fds(b, 1, 4)
    except OSError: fds = []
    return (fds[0] if fds else None), b, p
def server(fd):
    """answers the first question of the kernel (INIT) and the one for the folder itself"""
    try:
        while True:
            d = os.read(fd, 70000)
            n, op, uniq = struct.unpack_from('<IIQ', d)
            if op == 26: out = struct.pack('<IIIIHHIIHHIIIIIII', 7, 31, 65536, 0, 12, 9, 65536, 1, 32, 0, 0, 0, 0, 0, 0, 0, 0)
            elif op == 3: out = struct.pack('<QII', 1, 0, 0) + struct.pack('<QQQQQQIIIIIIIIII', 1, 0, 0, 0, 0, 0, 0, 0, 0, 0o40555, 2, 0, 0, 0, 4096, 0)
            elif op == 38: return
            else:
                os.write(fd, struct.pack('<IiQ', 16, -38, uniq)); continue
            os.write(fd, struct.pack('<IiQ', 16 + len(out), 0, uniq) + out)
    except OSError: return
DOC = '/run/user/0/doc'
fd, s, p = fuse(DOC, 'auto_unmount,fsname=portal,subtype=portal')
say('the place is not there yet: nothing is mounted', fd is None and p.wait(5) == 1 and not mounts(), (p.stderr.read(), mounts()))
os.symlink('/etc', DOC)
fd, s, p = fuse(DOC, 'auto_unmount')
say('a link in its place: refused', fd is None and p.wait(5) == 1 and not mounts(), (p.stderr.read(), mounts()))
os.unlink(DOC); os.mkdir(DOC, 0o700)
os.makedirs('/run/elsewhere')
fd, s, p = fuse('/run/elsewhere', '')
say('any other place: refused', fd is None and p.wait(5) == 1 and not mounts(), p.stderr.read())
fd, s, p = fuse(DOC, 'auto_unmount,fsname=portal,subtype=portal')
m = mounts()
say('the right place: mounted, and the open /dev/fuse comes back', fd is not None and len(m) == 1 and m[0].startswith(DOC + ' fuse.portal ') and 'nosuid' in m[0] and 'nodev' in m[0], (m, p.poll()))
threading.Thread(target=server, args=(fd,), daemon=True).start()
st = os.stat(DOC)
say('... it works', oct(st.st_mode) == '0o40555', oct(st.st_mode))
fd2, s2, p2 = fuse(DOC, '')
say('a second one on top: refused', fd2 is None and p2.wait(5) == 1 and len(mounts()) == 1, mounts())
time.sleep(0.3)
say('the program waits behind it, away from the one that called it', p.poll() == 0 and len(sh('pgrep', '-f', prog + ' -o').stdout.split()) == 1, (p.poll(), sh('pgrep', '-af', prog).stdout))
s.close(); os.close(fd)
for _ in range(50):
    if not mounts(): break
    time.sleep(0.1)
say('when the program with the file system ends (any way), it is cleaned up', not mounts() and not sh('pgrep', '-f', prog + ' -o').stdout, (mounts(), sh('pgrep', '-af', prog).stdout))
fd, s, p = fuse(DOC, '')
say('without auto_unmount nobody waits', fd is not None and p.wait(5) == 0 and len(mounts()) == 1)
os.close(fd)
try: os.stat(DOC); dead = 'alive'
except OSError as e: dead = e.errno
r = sh(prog, '-u', '-z', DOC)
say('one that lost its program is taken away', dead in (103, 107, 111) and r.returncode == 0 and not mounts(), (dead, r, mounts()))
r = sh(prog, '--unmount', '--quiet', '--lazy', '--', DOC)
say('nothing there to take away: says no, quietly', r.returncode == 1 and r.stderr == '', r)
sh('mount', '-t', 'tmpfs', 'none', DOC)
r = sh(prog, '-u', DOC)
say('something else that is mounted there stays', r.returncode == 1 and sh('mountpoint', '-q', DOC).returncode == 0, r)
sh('umount', DOC)
_, _, p = fuse(DOC, '', take=False)
p.wait(5)
say('nobody takes it: it is not left behind', not mounts(), (mounts(), p.returncode))
c = socket.socket(socket.AF_UNIX); c.connect('/run/privos/docs.sock'); c.sendall(b'rm -rf'); 
say('the root side knows two words', c.recv(100).startswith(b'no'))
print('@done', flush=True)
'''


def inside(tmp):
    open(tmp + '/inside.py', 'w').write(INSIDE)
    env = dict(PATH='/usr/bin:/usr/sbin', ASAN_OPTIONS='detect_leaks=0', LANG='C.UTF-8')
    r = subprocess.run(['unshare', '--user', '--map-root-user', '--mount', '--pid', '--fork', '--mount-proc', '--kill-child', sys.executable, '-I', '-B', tmp + '/inside.py', tmp, os.path.abspath(SRC)], capture_output=True, text=True, env=env, timeout=120)
    done = False
    for line in r.stdout.splitlines():
        if line == '@done':
            done = True
        elif line.startswith('@('):
            check(*eval(line[1:], {'__builtins__': {}}, {'True': True, 'False': False}))
    check('mounting: the test ran to its end', done, r.stdout[-300:] + r.stderr[-900:])


# ------------------------------------------------------------------------------------------------ in the VM: a real app in a real sandbox
APP = 'org.privos.PortalTest'
ASK = r"""#!/usr/bin/python3 -I
# the test app: it asks the desktop for things the way every app does, through the portal, and says what it got (one line of JSON)
import json, os, sys, time
sys.path.insert(0, '/app/bin')
from minibus import Bus, DBusError, SIGNAL, V
from urllib.parse import unquote
bus = Bus()
DESK = ('org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop')
def call(iface, member, sig, args): return bus.call(*DESK, 'org.freedesktop.portal.' + iface, member, sig, args)
def request(iface, member, sig, args, options):
    path = '%s/request/%s/t1' % (DESK[1], bus.name[1:].replace('.', '_'))
    bus.call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'AddMatch', 's', ("type='signal',path='%s'" % path,))
    call(iface, member, sig + 'a{sv}', args + (dict(options, handle_token=V('s', 't1')),))
    while True:
        m = bus.next()
        if m.kind == SIGNAL and m.member == 'Response' and m.path == path: return m.args
def attempt(f, *a):
    try: return f(*a)
    except OSError as e: return type(e).__name__
def read(p): return open(p, encoding='utf-8').read()
def paths(r): return [unquote(u[7:]) for u in r[1].get('uris', [])]
what, out = sys.argv[1], {}
if what == 'open':
    r = request('FileChooser', 'OpenFile', 'ss', ('', 'Upload a File'), {'multiple': V('b', 'many' in sys.argv), 'filters': V('a(sa(us))', [('Text', [(0, '*.txt')]), ('Pictures', [(1, 'image/*')])])})
    out = {'files': [[p, attempt(read, p)] for p in paths(r)], 'filter': r[1].get('current_filter')}
    out['another'] = attempt(read, '/home/user/0-secret.txt')
    out['write'] = [attempt(lambda: open(p, 'a').write(' and more') and 'written') for p in paths(r)]
elif what == 'save':
    r = request('FileChooser', 'SaveFile', 'ss', ('', 'Save As'), {'current_name': V('s', 'from-the-app.txt')})
    out = {'files': paths(r), 'write': [attempt(lambda: open(p, 'w').write('made by the app') and 'written') for p in paths(r)]}
elif what == 'folder':
    r = request('FileChooser', 'OpenFile', 'ss', ('', 'Where?'), {'directory': V('b', True)})
    out = {'files': paths(r), 'in it': [sorted(attempt(os.listdir, p)) for p in paths(r)], 'write': [attempt(lambda: open(p + '/new.txt', 'w').write('x') and 'written') for p in paths(r)]}
elif what in ('link', 'which'):
    r = request('OpenURI', 'OpenURI', 'ss', ('', sys.argv[2]), {'ask': V('b', what == 'which')})
elif what == 'look':
    r = (0, {})
    out = {k: call('Settings', 'ReadOne', 'ss', ('org.freedesktop.appearance', k))[0] for k in ('color-scheme', 'accent-color')}
elif what == 'note':
    bus.call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'AddMatch', 's', ("type='signal',interface='org.freedesktop.portal.Notification'",))
    call('Notification', 'AddNotification', 'sa{sv}', ('n1', {'title': V('s', 'Anna'), 'body': V('s', 'Are you <there>?'), 'default-action': V('s', 'show'), 'default-action-target': V('s', 'chat7')}))
    r, end = (1, {}), time.time() + 40
    while time.time() < end:
        m = bus.next(1)
        if m and m.member == 'ActionInvoked': r = (0, {}); out = {'action': m.args}; break
elif what == 'sees':
    r = (0, {})
    out = {'home': attempt(lambda: sorted(os.listdir('/home/user'))), 'doc': attempt(lambda: sorted(os.listdir('/run/user/%d/doc' % os.getuid()))), 'run': attempt(lambda: sorted(os.listdir('/run/user/%d' % os.getuid())))}
elif what == 'doors':             # programs outside that listen: at sockets without a file (whoever shares the network sees them), and at files in /tmp
    import glob, socket
    def knock(address):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(3)
        try: s.connect(address)
        except OSError as e: return e.strerror
        if b'kitty-ipc' in address:                          # the terminal: please open a window with this command
            s.sendall(json.dumps({'cmd': 'new_instance', 'session_data': '', 'session_arg': '', 'session_path': '', 'args': ['kitty', 'sh', '-c', 'echo x > ' + sys.argv[2]], 'cwd': '/', 'environ': {},
                                  'cmdline_args_for_open': [], 'notify_on_os_window_death': None}).encode())
        s.close()
        return 'reached'
    r, lines = (0, {}), [l.split() for l in read('/proc/net/unix').splitlines()[1:]]
    out = {'sockets': {f[7]: knock(b'\0' + f[7][1:].encode()) for f in lines if len(f) > 7 and f[7][0] == '@' and f[3] == '00010000'}, 'tmp': {p: knock(p.encode()) for p in glob.glob('/tmp/dbus-*')}}
print('RESULT ' + json.dumps(dict(out, response=r[0])), flush=True)
"""
BUILD = r"""#!/bin/bash
# makes the app and its runtime from the programs of this image and installs them for the user (nothing comes from outside)
set -e
export XDG_RUNTIME_DIR=/run/user/1000 FLATPAK_BINARY=/usr/lib/privos/bin/flatpak
B=/var/tmp/portaltest-build; R=$B/rt; A=$B/app; rm -rf $B; mkdir -p $R/usr/bin $R/usr/sbin $R/usr/lib $R/usr/lib64 $R/usr/etc $R/files $A/files/bin $A/export/share/applications $A/export/share/icons/hicolor/64x64/apps
py=$(readlink -f /usr/bin/python3); lib=$(python3 -I -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')
cp $py $R/usr/bin/python3; cp /usr/sbin/ldconfig $R/usr/sbin/
mkdir -p $R$lib; (cd $lib; tar -c --exclude=test --exclude=idlelib --exclude=site-packages --exclude='config-*' --exclude=__pycache__ --exclude=ensurepip --exclude=tkinter .) | tar -x -C $R$lib
for f in $(ldd $py $lib/lib-dynload/{_socket,_struct,_json,math,select,_random,_bisect,_datetime,_posixsubprocess}*.so 2>/dev/null | grep -o '/[^ ]*' | grep '\.so' | sort -u); do
  case $f in *ld-linux*) cp -L $f $R/usr/lib64/ ;; $lib/*) ;; *) cp -L $f $R/usr/lib/ ;; esac
done
printf '[Runtime]\nname=org.privos.TestPython\nruntime=org.privos.TestPython/x86_64/1\nsdk=org.privos.TestPython/x86_64/1\n' > $R/metadata
printf '[Application]\nname=%s\nruntime=org.privos.TestPython/x86_64/1\nsdk=org.privos.TestPython/x86_64/1\ncommand=ask\n\n[Context]\nsockets=wayland;\n' @APP@ > $A/metadata
cp /tmp/ask.py $A/files/bin/ask; cp /tmp/minibus.py $A/files/bin/; chmod 755 $A/files/bin/ask
printf '[Desktop Entry]\nType=Application\nName=Portal Test\nExec=ask sees\nIcon=@APP@\n' > $A/export/share/applications/@APP@.desktop
python3 -I - $A/export/share/icons/hicolor/64x64/apps/@APP@.png << 'EOF'
import struct, sys, zlib
c = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
rows = b''.join(b'\0' + b''.join(bytes((0x5a, 0xa9, 0xe6, 255 if (x - 32) ** 2 + (y - 32) ** 2 < 780 else 0)) for x in range(64)) for y in range(64))
open(sys.argv[1], 'wb').write(b'\x89PNG\r\n\x1a\n' + c(b'IHDR', struct.pack('>IIBBBBB', 64, 64, 8, 6, 0, 0, 0)) + c(b'IDAT', zlib.compress(rows)) + c(b'IEND', b''))
EOF
flatpak build-export --runtime --arch=x86_64 $B/repo $R 1 > /dev/null; flatpak build-export --arch=x86_64 $B/repo $A stable > /dev/null
flatpak remote-add --user --if-not-exists --no-gpg-verify ptest file://$B/repo; flatpak install --user -y --noninteractive ptest @APP@ > /dev/null; flatpak list --user --columns=application; rm -rf $R $A
"""


def vm(img, out):
    from vmdesk import Desk, PW
    d = Desk(img, out, mem='2560M', cpus=4, vga='std', nics=['-nic', 'user,model=virtio-net-pci,restrict=on'])
    d.log = False
    pin = '2468'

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

    def window(title):
        return next((c for c in js('hyprctl clients -j', []) if c.get('title') == title), None)

    def cursor():
        m = re.search(r'(-?\d+), *(-?\d+)', d.user('hyprctl cursorpos', show=False))
        return (int(m.group(1)), int(m.group(2))) if m else None

    def ask(*what):
        """the app starts and asks; the answer comes later: see got()"""
        d.user('rm -f /tmp/ask.out; (setsid /usr/lib/privos/bin/flatpak run %s %s > /tmp/ask.out 2>&1 &); echo started' % (APP, ' '.join("'%s'" % w for w in what)), show=False)

    def got(wait=12):
        o = until(lambda: (lambda t: t if 'RESULT ' in t or 'Error' in t else None)(d.run('cat /tmp/ask.out 2>/dev/null', show=False)), wait) or d.run('cat /tmp/ask.out', show=False)
        m = re.search(r'RESULT (\{.*\})', o.replace('\r', ''))
        return json.loads(m.group(1)) if m else {'nothing': o[-500:]}

    def keys(*ks):
        for k in ks:
            d.vm.key(k)
            time.sleep(0.5)

    def chooser(wait=25):
        w = until(lambda: window('PrivOS Choose'), wait)
        time.sleep(1.5)
        return w

    def desktop():
        d.run('pkill -TERM -u user -x Hyprland; sleep 4; echo ended', 30, show=False)
        o = d.run("grep -c ' /run/user/1000/doc ' /proc/self/mountinfo; pgrep -a -u user -f 'portal|fusermount'; echo end", show=False)
        d.start_desktop(wait=10)
        return o
    try:
        check('boot', d.boot())
        d.put('/tmp/ask.py', ASK)
        d.put('/tmp/minibus.py', open(os.path.join(HERE, 'minibus.py'), encoding='utf-8').read())
        d.put('/tmp/build.sh', BUILD.replace('@APP@', APP), '755')
        d.run("install -d -o user -g user /home/user/Pictures /home/user/Archive /home/user/.config/privos; echo -n 'the chosen one' > /home/user/a-chosen.txt; echo -n secret > /home/user/0-secret.txt; echo x > /home/user/z.pdf; "
              "echo hello > /home/user/Archive/one.txt; chown -R user:user /home/user", show=False)
        o = d.run("su - user -c 'bash /tmp/build.sh' 2>&1 | tail -n 12", 240, show=False)
        if not check('an app and its runtime, made of the programs of this image, are installed', APP in o and 'org.privos.TestPython' in o, o):
            return
        o = d.run("systemctl is-active privos-docs.socket; stat -c %a:%U:%G /run/privos/docs.sock; find / -xdev -perm -4000 -name 'fusermount*' 2>/dev/null; su -s /bin/sh nobody -c 'fusermount3 -u /run/user/$(id -u nobody)/doc' 2>&1", show=False)
        check('the root side listens, only for the desktop user\'s group; nothing about it is setuid', o.split()[:2] == ['active', '660:root:gatewayctl'] and 'does not answer' in o, o)
        d.start_desktop(wait=10)
        # ---- what it sees without being given anything
        ask('sees')
        r = got(40)
        check('the app sees nothing of the home folder', r.get('response') == 0 and set(r['home']) <= {'.var', '.local'}, r)          # (the places of its own data)
        o = d.run("grep ' /run/user/1000/doc ' /proc/self/mountinfo; pgrep -a -u user fusermount3; cat /proc/$(pgrep -u user -f xdg-document-portal | head -n 1)/cgroup", show=False)
        check('the place for chosen files is mounted', 'fuse.portal' in o and 'nosuid,nodev' in o, o)
        # ---- a file
        t0 = time.time()
        ask('open')
        w = chooser()
        check('it asks for a file: the window is there after %.1f s, in the middle of the screen' % (time.time() - t0), w and w['floating'] and w['mapped'], w)
        d.shot('open-1')
        keys('end')
        d.shot('open-2-chosen')
        keys('ret')
        r = got()
        ok = r.get('response') == 0 and len(r['files']) == 1
        check('Return gives it the file', ok and r['files'][0][1] == 'the chosen one' and r['files'][0][0].startswith(('/run/user/1000/doc/', '/run/flatpak/doc/')) and r['files'][0][0].endswith('/a-chosen.txt') and r['filter'][0] == 'Text', r)
        check('... this one and no other; it may change it', ok and r['another'] in ('FileNotFoundError', 'PermissionError') and r['write'] == ['written'] and 'the chosen one and more' in d.run('cat /home/user/a-chosen.txt', show=False), r)
        check('... and the window is gone', until(lambda: window('PrivOS Choose') is None, 5))
        docs = lambda: d.user('flatpak document-list --columns=origin %s | cat' % APP, show=False)          # (with all columns it leaves some out when the line is short)
        o = docs()
        d.user('flatpak document-unexport /home/user/a-chosen.txt', show=False)
        check('the app keeps it: one can see that, and take it back (docs/FLATPAK.md)', '/home/user/a-chosen.txt' in o and 'a-chosen' not in docs(), (o, docs()))
        # ---- with the mouse, two files
        ask('open', 'many')
        w = chooser()
        if w:
            (x, y), (ww, h) = w['at'], w['size']
            d.vm.click_at(x + 400, y + 95 + 37 * 2 + 18, cursor)
            keys('shift-end')
            d.shot('open-3-many')
            d.vm.click_at(x + ww - 45, y + h - 30, cursor)
        r = got()
        check('several files, with the mouse', r.get('response') == 0 and sorted(f[1] for f in r['files']) == ['secret', 'the chosen one and more'], r)
        # ---- no
        ask('open')
        chooser()
        keys('esc')
        r = got()
        check('Esc: the app gets nothing, and is told so', r.get('response') == 1 and r['files'] == [], r)
        ask('open')
        chooser()
        d.run('pkill -u user -f /app/bin/ask', show=False)
        check('the app ends while it asks: the window goes', until(lambda: window('PrivOS Choose') is None, 8), window('PrivOS Choose'))
        # ---- saving
        ask('save')
        chooser()
        d.vm.type('letter')
        time.sleep(0.5)
        d.shot('save-1')
        keys('ret')
        r = got()
        o = d.run('cat /home/user/letter.txt; stat -c " %U %a" /home/user/letter.txt', show=False)
        check('saving: the name can be typed at once, its ending stays; the file is where it was saved', r.get('response') == 0 and r['write'] == ['written'] and 'made by the app user' in o, (r, o))
        ask('save')
        chooser()
        d.vm.type('letter')
        keys('ret')
        time.sleep(1)
        d.shot('save-2-replace')
        check('... a second time: it asks first', window('PrivOS Choose') and 'RESULT' not in d.run('cat /tmp/ask.out', show=False))
        keys('ret')
        r = got(4)
        if r.get('response') != 0:
            d.shot('save-3')
        check('... Return: yes', r.get('response') == 0 and r['write'] == ['written'], r)
        # ---- a folder
        ask('folder')
        chooser()
        keys('home')
        d.shot('folder-1')
        keys('ret')
        r = got()
        check('a folder: it sees what is in it and can put something there', r.get('response') == 0 and r['in it'] == [['one.txt']] and r['write'] == ['written'] and 'new.txt' in d.run('ls /home/user/Archive', show=False), r)
        # ---- the look, a notification
        ask('look')
        r = got()
        check('it knows that the desktop is dark', r.get('color-scheme') == 1 and len(r.get('accent-color', [])) == 3, r)
        d.vm.move_to(1280 - 180, 150, cursor)                  # (it does not stay for long, and the pointer is slow here)
        ask('note')
        time.sleep(2.5)
        d.shot('note-1')
        d.vm.click_at(1280 - 180, 95, cursor)
        r = got(8)
        check('a notification: a click on it reaches the app', r.get('action', [None, None])[:2] == ['n1', 'show'], r)
        # ---- a link
        ask('which', 'https://example.org/one')
        w = until(lambda: window('PrivOS Question'), 15)
        time.sleep(1)
        d.shot('which-1')
        keys('ret')
        r = got()
        z = until(lambda: d.run('cat /proc/$(pgrep -u user -x zen | head -n 1)/cgroup 2>/dev/null', show=False).strip() or None, 30) or ''
        check('which program? The browser starts, in a group of its own', w and r.get('response') == 0 and re.search(r'/privosapps\.slice/app-zen-[0-9a-f]{8}\.scope', z), (w, r, z))
        time.sleep(6)
        d.shot('which-2-browser')
        d.run('pkill -u user -x zen; sleep 3', show=False)
        ask('link', 'https://example.org/two')
        r = got()
        o = until(lambda: (lambda t: t if 'example.org/two' in t else None)(d.run("tr '\\0' ' ' < /proc/$(pgrep -u user -x zen | head -n 1)/cmdline", show=False)), 30)
        check('a link opens in the browser without a question', r.get('response') == 0 and o, (r, o))
        d.run('pkill -u user -x zen; sleep 2', show=False)
        # ---- past the portal: programs outside that would do something for the app
        d.user("hyprctl dispatch 'hl.dsp.exec_cmd(\"kitty --single-instance\")'", show=False)
        until(lambda: 'kitty-ipc' in d.run('grep -o "@.*" /proc/net/unix | sort -u', show=False), 20)
        d.user('/usr/lib/privos/bin/flatpak run --share=network --filesystem=/tmp %s doors /home/user/mark-app > /tmp/ask.out 2>&1' % APP, show=False)
        r = got()
        time.sleep(3)
        d.run('sed "s|/app/bin|/tmp|" /tmp/ask.py > /home/user/own.py; chmod 644 /home/user/own.py', show=False)
        d.user('python3 /home/user/own.py doors /home/user/mark-own > /tmp/ask.out 2>&1; sleep 3', show=False)
        r2 = got()
        o = d.run('ls /home/user | grep mark; tr "\\0" "\\n" < /proc/$(pgrep -u user -x quickshell | head -n 1)/environ | grep ^DBUS_SESSION; echo', show=False)
        print('      ' + json.dumps(r) + '\n      ' + json.dumps(r2) + '\n      ' + ' '.join(o.split()), flush=True)
        check('an app that shares the network cannot talk to the terminal, which starts any command for whoever asks at its socket', r.get('sockets', {}).get('@kitty-ipc-1000') == 'Operation not permitted'
              and 'mark-app' not in o and 'reached' not in r['sockets'].values(), (r, o))
        check('... an ordinary program can (so this test would see it)', r2.get('sockets', {}).get('@kitty-ipc-1000') == 'reached' and 'mark-own' in o, (r2, o))
        check('an app that may use /tmp does not find the session bus there', r.get('tmp') == {} and r2.get('tmp') == {} and re.search(r'^DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/', o, re.M), (r, r2, o))
        d.run('pkill -u user -x kitty; sleep 1', show=False)
        # ---- Files is locked with the PIN; and the desktop is ended and started again
        d.put('/home/user/.config/privos/settings.json', json.dumps({'lockedApps': ['privos-files']}))
        d.run("chown user:user /home/user/.config/privos/settings.json; printf '%s\\n' | su - user -c 'privos-pin set'" % pin, show=False)
        o = desktop()
        check('the desktop ends: nothing is left mounted, nothing runs on', o.split()[0] == '0' and 'fusermount' not in o and 'portal' not in o, o)
        ask('open')
        lock = lambda: js('quickshell -p /usr/share/privos/shell ipc --any-display call -- applock state', {})
        until(lambda: lock().get('asking') == 'privos-files', 25)
        time.sleep(1)
        s = lock()
        d.shot('lock-1')
        check('Files has a PIN: it is asked before anything of the files is seen', s.get('asking') == 'privos-files' and window('PrivOS Choose') is None, s)
        d.vm.type(pin)
        keys('ret')
        w = chooser(8)
        check('... and with it the window comes', w is not None, lock())
        d.user('quickshell -p /usr/share/privos/shell ipc --any-display call -- applock lock', show=False)
        r = got(6)
        check('... it closes when the lock closes, and the app gets nothing', r.get('response') == 1 and window('PrivOS Choose') is None, r)
        ask('open')
        until(lambda: lock().get('asking') == 'privos-files', 15)
        keys('esc')
        r = got(6)
        check('... no PIN, no file', r.get('response') == 1, r)
        # ---- complaints
        def said(cmd):                                   # (what a command says goes through a file: the console shows the command, too)
            size = d.run("(%s) > /tmp/said 2>&1; echo size=$(stat -c %%s /tmp/said)" % cmd, show=False)
            return '' if re.search(r'size=0\b', size) else d.run('cat /tmp/said', show=False)
        o = said("journalctl -b --no-pager -q -o cat -u 'privos-docs@*' -p warning; systemctl --failed --no-legend --plain")
        check('the root side has nothing to complain about, no failed service', o == '', o[-600:])
        o = said("strings /run/user/1000/quickshell/by-id/*/log.qslog 2>/dev/null | grep -E 'WARN|ERROR|FATAL|Error' | grep -E '\\.qml|TypeError|ReferenceError' | sort | uniq -c | tail -n 8 | cut -c1-240")
        check('the shell has nothing to complain about', o == '', o)
        print('      ' + d.run('systemd-analyze security --no-pager privos-docs@x.service 2>/dev/null | tail -n 1', show=False).strip()[:200], flush=True)
        o = d.run('cat /tmp/desktop.log | grep -iE "portal|document" | sort | uniq -c | tail -n 12 | cut -c1-220', show=False)
        for l in o.strip().splitlines():
            print('      ' + l.strip(), flush=True)
    finally:
        d.close()


if __name__ == '__main__':
    if '--host' in sys.argv:
        t = tempfile.mkdtemp(prefix='portaltest-')
        try:
            host(t)
            inside(t)
        finally:
            shutil.rmtree(t, ignore_errors=True)
    elif len(sys.argv) == 3:
        vm(*sys.argv[1:])
    else:
        sys.exit(__doc__)
    print('\nportaltest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED:\n  - %s' % (len(bad), '\n  - '.join(bad))))
    sys.exit(1 if bad else 0)
