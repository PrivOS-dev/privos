#!/usr/bin/env python3
"""privos-update (branding/update): a newer PrivOS over an older one.

    updatetest.py --host               made-up systems in a folder: what happens to every kind of file, the boot menu, the exchange in the
                                       initramfs, and the power cut after every single step
    updatetest.py OLD NEW OUTDIR       two real images in a VM (both are only read)
    updatetest.py IMAGE OUTDIR         the same with one image: the older version is a copy of it with a smaller number
    updatetest.py --installed DISK NEW OUTDIR PASSPHRASE ROOTPASSWORD
                                       a disk that installtest.py made (IT_KEEP=1, bios-crypt): encrypted, with a /boot of its own

The exit code is the number of failed checks."""
import importlib.machinery, importlib.util, mmap, os, re, shutil, subprocess, sys, tempfile, time
LFS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(LFS, 'tools'))
UP = os.path.join(LFS, 'branding/update')
bad, total = [], 0


def check(what, ok, detail=''):
    global total
    total += 1
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '   [%s]' % str(detail)[:900]), flush=True)
    if not ok:
        bad.append(what)
    return ok


def load():
    l = importlib.machinery.SourceFileLoader('update', os.path.join(UP, 'privos-update'))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader('update', l))
    l.exec_module(m)
    return m


class Cut(BaseException):
    """the power goes"""


def put(root, files):
    """{path: text | (text, mode) | '-> target' | None (a folder)}"""
    for p, v in files.items():
        f = os.path.join(root, p)
        os.makedirs(os.path.dirname(f), exist_ok=True)
        text, mode = v if isinstance(v, tuple) else (v, 0o644)
        if text is None:
            os.makedirs(f, exist_ok=True)
        elif text.startswith('-> '):
            os.symlink(text[3:], f)
        else:
            with open(f, 'w') as h:
                h.write(text)
            os.chmod(f, mode)
        if not os.path.islink(f):
            os.utime(f, (1700000000, 1700000000))


def snap(tree):
    out = {}
    for top, dirs, files in os.walk(tree):
        for n in dirs + files:
            p = os.path.join(top, n)
            s = os.lstat(p)
            out[os.path.relpath(p, tree)] = ('%o' % s.st_mode, os.readlink(p) if os.path.islink(p) else '' if os.path.isdir(p) else open(p, 'rb').read())
    return out


OLD, NEW = '1700000000', '1800000000'
PASSWD = 'root:x:0:0::/root:/bin/bash\n%suser:x:1000:1000::/home/user:/bin/bash\n'


def template(old=False):
    now, then = os.path.join(LFS, 'branding/install/grub.cfg.in'), os.path.join(UP, 'grub.cfg.in.next')
    text = open(then if os.path.exists(then) else now).read()
    if old:                                                # what the menu looked like before there was privos-update
        text = text.replace('source "${prefix}/builds.cfg"', 'true').replace('builds.cfg', 'nothing')
    return text


def menu(boot='', root='root=UUID=11-22', extra='menuentry "Windows" {\n    chainloader /x\n}\n', text=None):
    return (text or template()).replace('@BOOT@', boot).replace('@ROOT@', root).replace('@TIMEOUT@', '5').replace('@STYLE@', 'menu').replace('@EXTRA@', extra)


def worlds(t, u):
    """a system that somebody uses, and a new image"""
    sys_, img = os.path.join(t, 'sys'), os.path.join(t, 'img')
    for d in (sys_, img):
        shutil.rmtree(d, ignore_errors=True)
    usr = {'usr/bin/same': ('S' * 9000, 0o755), 'usr/bin/tool': ('old tool', 0o755), 'usr/bin/su': ('su', 0o4755), 'usr/bin/alias': '-> same', 'usr/lib/gone.so': 'gone',
           'usr/lib/time.py': 'same text', 'usr/lib/deep/er/file': 'x', 'usr/share/empty': None, 'usr/bin/stripped': ('\x7fELF same', 0o755)}
    etc = {'etc/plain': 'one', 'etc/mine': 'default', 'etc/both': 'default', 'etc/deleted': 'default', 'etc/dropped': 'default', 'etc/dropped-mine': 'default', 'etc/d/gone/a': 'a',
           'etc/d/kept/a': 'a', 'etc/fstab': 'LABEL=1', 'etc/link': '-> plain', 'etc/mode': 'm', 'etc/passwd': PASSWD % '', 'etc/group': 'root:x:0:\naudio:x:63:\nuser:x:1000:\n', 'etc/udev/hwdb.bin': 'hw old',
           'etc/shadow': ('root::1::::::\nuser::1::::::\n', 0o600), 'etc/gshadow': ('root:::\naudio:::\nuser:::\n', 0o600),
           'etc/skel/.config/hypr/hyprland.lua': 'lua 1', 'etc/skel/.bashrc': 'rc 1', 'etc/skel/.gone': 'gone', 'etc/skel/.mine': 'mine 1',
           'etc/shadow-': ('one', 0o600)}
    put(sys_, usr | etc | {'usr/share/privos/build-epoch': OLD + '\n', 'boot/vmlinuz-privos': 'kernel old', 'boot/initramfs-privos.img': 'initramfs old', 'boot/ucode.img': 'u1',
                           'boot/grub/grub.cfg': menu(), 'boot/grub/grubenv': '', 'var/lib/here/db': 'user data', 'home/user/letter': 'dear', 'opt/app/x': 'x', 'usr/local/bin/own': ('own', 0o755),
                           u.TEMPLATE: template(), u.TOOL[-1]: 'the tool', 'home/user/.config/hypr/hyprland.lua': ('lua 1', 0o600), 'home/user/.bashrc': 'my own', 'home/user/.gone': 'gone'})
    for top, dirs, names in os.walk(sys_ + '/home/user'):
        for n in ['.'] + names:
            os.lchown(os.path.join(top, n), 1000, 1000)
    os.symlink('/etc/shadow', sys_ + '/home/user/.mine')
    put(sys_, {'usr/share/privos/etc.list': u.as_text(u.listing(sys_ + '/etc'))})
    # what somebody did with it
    put(sys_, {'etc/mine': 'changed', 'etc/both': 'changed', 'etc/dropped-mine': 'changed', 'etc/own/file': 'own', 'etc/d/kept/b': 'own', 'etc/wifi': ('secret', 0o600), 'etc/shadow-': ('before', 0o600),
               'etc/shadow': ('root:$y$r:1::::::\nuser:$y$u:1::::::\n', 0o600), 'etc/group': 'root:x:0:\naudio:x:63:user\nuser:x:1000:\nfriends:x:1001:user\n'})
    os.unlink(sys_ + '/etc/deleted')
    new = dict(usr) | {'usr/bin/tool': ('new tool', 0o755), 'usr/bin/newtool': ('n', 0o755), 'usr/share/privos/build-epoch': NEW + '\n', u.TEMPLATE: template(), u.TOOL[-1]: 'the tool', 'usr/local/bin/own': 'not this one'}
    del new['usr/lib/gone.so']
    netc = dict(etc) | {'etc/plain': 'two', 'etc/both': 'new default', 'etc/deleted': 'default', 'etc/added/x': 'added', 'etc/fstab': 'LABEL=2', 'etc/udev/hwdb.bin': 'hw new', 'etc/mode': ('m', 0o600), 'etc/link': '-> mine', 'etc/shadow-': ('two', 0o600),
                        'etc/skel/.config/hypr/hyprland.lua': 'lua 2', 'etc/skel/.bashrc': 'rc 2', 'etc/skel/.mine': 'mine 2', 'etc/skel/.config/added/x': 'added 2',
                        'etc/passwd': PASSWD % 'filed:x:77:77::/:/bin/false\n', 'etc/group': 'root:x:0:\naudio:x:63:\nfiled:x:77:user\nuser:x:1000:\n',
                        'etc/shadow': ('root::1::::::\nfiled:!:1::::::\nuser::1::::::\n', 0o600), 'etc/gshadow': ('root:::\naudio:::\nfiled:!::\nuser:::\n', 0o600)}
    for p in ('etc/dropped', 'etc/dropped-mine', 'etc/d/gone/a', 'etc/d/kept/a', 'etc/skel/.gone'):
        del netc[p]
    put(img, new | netc | {'boot/vmlinuz-privos': 'kernel new', 'boot/initramfs-privos.img': 'initramfs new', 'boot/ucode.img': 'u2', 'var/lib/here/db': 'image', 'var/lib/there/x': 'image'})
    for p in ('/usr/lib/time.py', '/usr/bin/stripped'):
        os.utime(img + p, (1750000000, 1750000000))
    os.link(img + '/usr/bin/newtool', img + '/usr/bin/newtool2')
    return sys_, img


def start(root, entry):
    """what the boot menu and the initramfs do: entry 'privos' or 'privos-other' -> kernel"""
    env = open(root + '/boot/grub/grubenv').read()
    m = re.search(r'^next_entry=(.+)$', env, re.M)
    if m:
        entry = m.group(1)
        open(root + '/boot/grub/grubenv', 'w').write(re.sub(r'(?m)^next_entry=.*\n', '', env))
    f = root + '/boot/grub/builds.cfg'
    b = dict(re.findall(r'^set privos_(\w+)="(.*)"$', open(f).read(), re.M)) if os.path.exists(f) else {}
    want, files = (b.get('other', ''), b.get('other_files', '')) if entry == 'privos-other' and b.get('other') else (b.get('build', ''), b.get('files', ''))
    r = subprocess.run(['bash', '-c', '. "$0"; use_build "$1" "$2"', os.path.join(UP, 'use-build.sh'), root, want], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return open(root + '/boot/vmlinuz-privos' + files).read(), open(root + '/boot/initramfs-privos%s.img' % files).read()


def host(t):
    u = load()

    def fake(*cmd):
        if cmd[0] == sys.executable:                       # privos-mkinitramfs
            made.append(cmd[-1])
            put('/', {cmd[-1]: 'initramfs made here'})
        elif cmd[0] == 'grub-editenv':
            text = re.sub(r'(?m)^next_entry=.*\n', '', u.read(cmd[1]))
            u.write(cmd[1], text + (cmd[3] + '\n' if cmd[2] == 'set' else ''))
        else:
            assert cmd == ('ldconfig',), cmd
        return ''
    made = []
    u.run = fake
    u.SPARE = 0
    root, img = worlds(t, u)
    before = snap(root)
    s = u.System(root)
    remarks = s.install(img, 'built today')
    o = root + '/.privos-other'
    now = snap(root)
    check('install: the running system is as it was, but for the mark of its /etc', all(now.get(p) == v for p, v in before.items() if not p.startswith('boot') and p != 'etc'), [p for p, v in before.items() if now.get(p) != v])
    n = snap(o + '/usr')
    i = snap(img + '/usr')
    check('install: the new /usr is that of the image, without /usr/local', n == {p: v for p, v in i.items() if p.split('/')[0] != 'local'}, set(n) ^ set(i))
    st = lambda p: os.stat(p).st_ino
    check('install: a file that is the same is stored once (a program also with another time); one with another content or time is not',
          st(o + '/usr/bin/same') == st(root + '/usr/bin/same') and st(o + '/usr/bin/stripped') == st(root + '/usr/bin/stripped') and st(o + '/usr/bin/tool') != st(root + '/usr/bin/tool') and st(o + '/usr/lib/time.py') != st(root + '/usr/lib/time.py')
          and st(o + '/usr/bin/newtool') == st(o + '/usr/bin/newtool2'))
    check('install: the disk is not read or written by others through the new folder', os.stat(o).st_mode & 0o777 == 0o700)
    e = snap(o + '/etc')
    txt = lambda p: e[p][1].decode() if p in e and isinstance(e[p][1], bytes) else e.get(p, ('', None))[1]
    want = {'shadow-': 'before', 'shadow-.privos-new': None, 'plain': 'two', 'mine': 'changed', 'both': 'changed', 'both.privos-new': 'new default', 'deleted': None, 'dropped': None, 'dropped-mine': 'changed', 'd/gone': None, 'd/kept/b': 'own',
            'd/kept/a': None, 'own/file': 'own', 'fstab': 'LABEL=1', 'fstab.privos-new': None, 'wifi': 'secret', 'added/x': 'added', 'udev/hwdb.bin': 'hw new', 'link': 'mine', 'privos/build': NEW + '\n', 'privos/build.privos-new': None, 'mine.privos-new': None}
    got = {p: txt(p) for p in want}
    check('settings: every line of the table in DESIGN.md', got == want, {p: got[p] for p in want if got[p] != want[p]})
    check('settings: modes: a new default is taken, a secret stays a secret', e['mode'][0] == '100600' and e['wifi'][0] == '100600' and e['shadow'][0] == '100600')
    check('settings: accounts: passwords and groups of the user stay, the new system account is added everywhere',
          'root:$y$r:' in txt('shadow') and 'user:$y$u:' in txt('shadow') and 'filed:!:' in txt('shadow') and 'filed:x:77:' in txt('passwd') and txt('passwd').count('\nuser:') == 1
          and 'audio:x:63:user\n' in txt('group') and 'friends:x:1001:user\n' in txt('group') and 'filed:x:77:user\n' in txt('group') and 'filed:!::' in txt('gshadow'), (txt('group'), txt('shadow')))
    check('settings: one remark, about the file that both sides changed', len(remarks) == 1 and '/etc/both' in remarks[0], remarks)
    check('/var: what is missing is added, what is there stays', now['var/lib/here/db'][1] == b'user data' and now['var/lib/there/x'][1] == b'image')
    g = open(root + '/boot/grub/grub.cfg').read()
    check('the boot menu: timeout, root and the other systems are kept', 'set timeout=5\n' in g and 'root=UUID=11-22' in g and g.count('chainloader /x') == 1 and '@' not in re.sub('@(?=[^A-Z])', '', g), g[-300:])
    # somebody changes a setting after the installation, then shuts down
    put(root, {'etc/wifi': ('newer secret', 0o600), 'etc/late': 'late'})
    s.settle(s.other)
    check('a setting that is changed before the restart comes along', open(o + '/etc/wifi').read() == 'newer secret' and open(o + '/etc/late').read() == 'late')
    # the first start of the new version
    k = start(root, 'privos')
    check('the first start: the new kernel with the new /usr and /etc, /usr/local is there', k == ('kernel new', 'initramfs new') and open(root + '/usr/bin/tool').read() == 'new tool'
          and open(root + '/etc/plain').read() == 'two' and open(root + '/usr/local/bin/own').read() == 'own' and not os.path.exists(o + '/usr/local'), k)
    # it hangs: off and on
    home = lambda: {p: open(root + '/home/user/' + p).read() if os.path.exists(root + '/home/user/' + p) else None for p in ('.config/hypr/hyprland.lua', '.bashrc', '.gone', '.config/added/x', 'letter')}
    first = home()
    s.homes()
    st_ = os.stat(root + '/home/user/.config/hypr/hyprland.lua')
    check('home folders: a default becomes the new default (owner and mode stay), a changed file stays, one that is dropped goes, a new one comes',
          home() == {'.config/hypr/hyprland.lua': 'lua 2', '.bashrc': 'my own', '.gone': None, '.config/added/x': 'added 2', 'letter': 'dear'} and (st_.st_uid, st_.st_mode & 0o777) == (1000, 0o600)
          and os.stat(root + '/home/user/.config/added').st_uid == 1000, home())
    check('home folders: a link is left alone', os.readlink(root + '/home/user/.mine') == '/etc/shadow')
    k = start(root, 'privos')
    check('it does not come up, off and on: the old version, complete, with its settings', k == ('kernel old', 'initramfs old') and open(root + '/usr/bin/tool').read() == 'old tool'
          and open(root + '/etc/plain').read() == 'one' and open(root + '/usr/local/bin/own').read() == 'own')
    told = s.started()
    check('... and it says so, once', 'did not get as far as a login' in told and s.started() == '' and s.keep() == '' and s.builds()['build'] == OLD, told)
    check('... and the home folders are as they were', home() == first, home())
    s.settle(s.other)
    # another try
    s.next_entry('privos-other')
    start(root, 'privos')
    check('a second try: nothing to tell when it starts', s.started() == '')
    told = s.keep()
    check('somebody logs in: it stays', 'starts from now on' in told and not os.path.exists(o + '/etc.new') and not os.path.exists(s.trial) and s.builds()['build'] == NEW and s.builds()['other'] == OLD and start(root, 'privos')[0] == 'kernel new', (told, s.builds()))
    s.next_entry('privos-other')
    k = start(root, 'privos')
    check('going back: the old version with its settings', k[0] == 'kernel old' and open(root + '/etc/plain').read() == 'one' and 'starts from now on' in s.keep() and s.keep() == '')
    s.forget_other()
    check('clean: the other version is gone, with its kernel', not os.path.exists(o) and sorted(f for f in os.listdir(root + '/boot') if 'privos' in f) == ['initramfs-privos.img', 'vmlinuz-privos']
          and s.builds()['other'] == '' and start(root, 'privos')[0] == 'kernel old')
    # an old version from before privos-update: its list comes with the new one, and it learns to come back
    root, img = worlds(t, u)
    lst = open(root + '/usr/share/privos/etc.list').read()
    os.unlink(root + '/usr/share/privos/etc.list')
    os.unlink(root + '/' + u.TOOL[-1])
    put(root, {'usr/lib/privos/initramfs/programs.list': 'cat\nsync\n', 'usr/lib/privos/initramfs/init': 'old init', u.TEMPLATE: template(True), 'boot/grub/grub.cfg': menu(text=template(True))})
    put(img, {name: '-> ../' + os.path.basename(name) if '.wants/' in name else 'new ' + name for name in u.TOOL} | {'usr/share/privos/etc-lists/' + OLD: lst})
    s = u.System(root)
    s.install(img, 'x')
    check('from before privos-update: the running version gets the tool, its services and a new initramfs; the settings are merged with the list that the new version brings',
          all(os.readlink(root + '/' + n) == '../' + os.path.basename(n) if '.wants/' in n else open(root + '/' + n).read() == 'new ' + n for n in u.TOOL) and made[-1:] == [root + '/boot/initramfs-privos.img.tmp']
          and open(root + '/usr/lib/privos/initramfs/programs.list').read() == 'cat\nsync\nmv\n' and open(root + '/boot/initramfs-privos.img').read() == 'initramfs made here'
          and open(o + '/etc/plain').read() == 'two' and open(o + '/etc/mine').read() == 'changed' and 'builds.cfg' in open(root + '/boot/grub/grub.cfg').read(), made)
    k = start(root, 'privos')
    k2 = start(root, 'privos')
    check('... it starts, and comes back', k[0] == 'kernel new' and k2 == ('kernel old', 'initramfs made here') and open(root + '/etc/plain').read() == 'one', (k, k2))
    # the image itself as a system
    root, img = worlds(t, u)
    put(root, {'boot/grub/grub.cfg': menu('/boot', 'root=LABEL=privos', '')})
    s = u.System(root)
    s.install(img, 'x')
    g = open(root + '/boot/grub/grub.cfg').read()
    check('a disk that is found by its label keeps it', 'set privos_root="root=LABEL=privos"' in g and '/boot/vmlinuz-privos${privos_files}' in g, g[:900])
    # the installer copies a system with two versions
    for entry, build, kern in (('privos', OLD, 'kernel old'), ('privos-other', NEW, 'kernel new')):
        s.next_entry('')
        start(root, entry)
        copy = t + '/copy'
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(root, copy, symlinks=True, ignore=lambda d, n: ['.privos-other'] if d == root else [])
        c = u.System(copy)
        c.alone()
        check('a copy made by the installer holds one version (%s)' % kern, c.builds()['build'] == build == c.running() and c.builds()['other'] == '' and start(copy, 'privos')[0] == kern
              and len([f for f in os.listdir(copy + '/boot') if 'privos' in f]) == 2, (c.builds(), os.listdir(copy + '/boot')))
    for what, change, word in (('a boot menu that PrivOS did not make', {'boot/grub/grub.cfg': 'menuentry "mine" { }\n'}, 'boot menu'), ('a version whose list nobody has', {'usr/share/privos/etc.list': ''}, 'no list'),
                               ('/usr and /etc of two versions', {'etc/privos/build': '1600000000\n'}, 'two different versions')):
        root, img = worlds(t, u)
        put(root, change)
        a = snap(root)
        try:
            u.System(root).install(img, 'x')
            r = 'installed'
        except u.Stop as x:
            r = str(x)
        check(what + ': refused, nothing changed', word in r and snap(root) == a, r)
    root, img = worlds(t, u)
    u.SPARE = 1 << 60
    a = snap(root)
    try:
        u.System(root).install(img, 'x')
        r = 'installed'
    except u.Stop as x:
        r = str(x)
    check('not enough room: refused, nothing changed', 'not enough room' in r and snap(root) == a, r)
    u.SPARE = 0
    # the power goes after every single step
    names = ['replace', 'rename', 'link', 'mkdir', 'symlink', 'unlink', 'chmod', 'utime', 'rmdir']
    real = {n: getattr(os, n) for n in names}
    count, limit = [0], [0]

    def cutting(f):
        def g(*a, **kw):
            count[0] += 1
            if count[0] == limit[0]:
                raise Cut()
            return f(*a, **kw)
        return g
    ref = None
    wrong, n = [], 0
    root, img = worlds(t, u)
    u.System(root).install(img, 'x')                       # there is an older "other version" already
    keep = t + '/keep'
    shutil.copytree(root, keep, symlinks=True)
    old_usr, old_etc = snap(root + '/usr'), snap(root + '/etc')
    while True:
        n += 1
        shutil.rmtree(root)
        subprocess.run(['cp', '-a', keep, root], check=True)
        count[0], limit[0] = 0, n
        for x in names:
            setattr(os, x, cutting(real[x]))
        try:
            u.System(root).install(img, 'x')
            cut = False
        except Cut:
            cut = True
        except Exception as x:
            wrong.append((n, repr(x)))
            cut = True
        finally:
            for x in names:
                setattr(os, x, real[x])
        env = open(root + '/boot/grub/grubenv').read()
        try:
            b = u.System(root).builds()
            if b['other']:                                  # what the menu offers has to be complete
                assert u.number(root + '/.privos-other/usr/' + u.EPOCH) == b['other'] and os.path.exists(root + '/boot/vmlinuz-privos' + b['other_files']), 'an incomplete version in the menu'
            for entry in ('privos-other', 'privos'):
                open(root + '/boot/grub/grubenv', 'w').write('')
                k = start(root, entry)
            assert k == ('kernel old', 'initramfs old') and snap(root + '/usr') == old_usr and snap(root + '/etc') == old_etc, 'the old version is not what it was'
            u.System(root).install(img, 'x')
            assert start(root, 'privos')[0] == 'kernel new' and open(root + '/usr/bin/tool').read() == 'new tool', 'the next try does not work'
        except (AssertionError, u.Stop, OSError) as x:
            wrong.append((n, repr(x)))
        if not cut:
            break
    check('the power goes after each of %d steps of an installation: the old version starts, the menu offers nothing incomplete, and the next try works' % (n - 1), n > 100 and not wrong, (len(wrong), wrong[:4]))
    # ... and in the middle of the exchange
    ok = True
    for half in ('usr', 'etc', 'local'):
        root, img = worlds(t, u)
        s = u.System(root)
        s.install(img, 'x')
        if half in ('usr', 'local'):
            subprocess.run(['mv', '--exchange', '-T', root + '/.privos-other/usr', root + '/usr'], check=True)
        if half in ('etc', 'local'):
            subprocess.run(['mv', '--exchange', '-T', root + '/.privos-other/etc', root + '/etc'], check=True)
        s.next_entry('')
        k = start(root, 'privos')
        ok = ok and k[0] == 'kernel old' and open(root + '/usr/bin/tool').read() == 'old tool' and open(root + '/etc/plain').read() == 'one' and open(root + '/usr/local/bin/own').read() == 'own'
    check('the power goes in the middle of the exchange: the next start puts it right', ok)


PW = 'privos-test-only-1'


def epoch(img):
    return subprocess.run(['debugfs', '-R', 'cat /usr/share/privos/build-epoch', '%s?offset=%d' % (img, load().root_start(img))], capture_output=True, text=True).stdout.strip()


def older(img, out):
    os.makedirs(out, exist_ok=True)
    old, n = os.path.join(out, 'older.img'), os.path.join(out, 'number')
    subprocess.run(['cp', '--reflink=auto', img, old], check=True)
    os.chmod(old, 0o644)
    put('/', {n: '%d\n' % (int(epoch(img)) - 86400), n + '.do': 'cd /usr/share/privos\nrm build-epoch\nwrite %s build-epoch\ncd /etc/privos\nrm build\nwrite %s build\n' % (n, n)})
    label, mine, fs = b'privos' + epoch(img).encode(), b'privos%d' % (int(epoch(img)) - 86400), '%s?offset=%d' % (old, load().root_start(img))
    subprocess.run(['debugfs', '-w', '-f', n + '.do', fs], capture_output=True, check=True)
    subprocess.run(['tune2fs', '-L', mine.decode(), fs], capture_output=True, check=True)        # (debugfs refuses a label of 16 characters)
    with open(old, 'r+b') as f, mmap.mmap(f.fileno(), 0) as m:      # the boot loader, grub.cfg and fstab
        at = m.find(label)
        while at >= 0:
            if m[at - 0x40:at - 0x3e] != b'\x53\xef':       # not in a copy of the superblock: it has a checksum
                m[at:at + len(label)] = mine
            at = m.find(label, at + 1)
    return old


def vm(old, new, out, passphrase='', pw=PW):
    from vmdrive import VM
    os.makedirs(out, exist_ok=True)
    disk = os.path.join(out, 'disk.img')
    subprocess.run(['cp', '--reflink=auto', old, disk], check=True)
    os.chmod(disk, 0o644)
    if not passphrase:
        os.truncate(disk, 9 << 30)                         # like a stick or a disk that is larger than the image: the first start grows into it
    now = [None]

    def on(firmware='bios', second=True, wait=True, vga='std'):
        extra = ['-drive', 'file=%s,if=none,id=d1,format=raw,readonly=on' % new, '-device', 'virtio-blk-pci,drive=d1,serial=NEWIMAGE'] if second else []
        now[0] = v = VM(disk, os.path.join(out, 'vm'), mem='2G', cpus=2, direct=False, firmware=firmware, extra=extra, vga=vga)
        v.start()
        return at_login() if wait else True

    def at_login(t=240):
        if passphrase:
            if not now[0].expect(r'Passphrase of the disk:|Enter passphrase for', t):          # (the second one: images from before 29 December 2026)
                return False
            time.sleep(1)
            now[0].buf = ''
            now[0].send(passphrase + '\r')
        return bool(now[0].expect(r'[\w-]+ login: $', t))              # (an installed one has a name of its own)

    def login():
        v = now[0]
        v.buf = ''
        v.send('root\r')
        v.expect(r'[Pp]assword: ?$', 30)
        v.buf = ''
        v.send(pw + '\r')
        return bool(v.expect(r'root@[\w-]+:', 40))

    sh = lambda c, t=60: now[0].run(c, t, prompt=r'(?:root|user)@[\w-]+:[^\n]*[#$] $')

    def restart():
        now[0].buf = ''
        now[0].send('systemctl reboot\r')
        return at_login()

    def off():
        now[0].close()

    state = lambda: sh('echo $(cat /usr/share/privos/build-epoch) $(cat /etc/privos/build 2>/dev/null) $(grep -o "privos.build=[0-9]*" /proc/cmdline)')
    menu_ = lambda: sh('grep -hE "privos_(build|other)=" /boot/grub/builds.cfg | tr -d \'"\' | sed "s/set privos_//" | tr "\\n" " "')
    failed = lambda: sh('systemctl --failed --no-legend --plain | cut -d" " -f1 | tr "\\n" " "')

    a, b = '' if passphrase else epoch(old), epoch(new)
    print('old build %s, new build %s' % (a, b), flush=True)
    get = 'N=$(readlink -f /dev/disk/by-id/virtio-NEWIMAGE); mount -o ro ${N}3 /mnt && /mnt/usr/sbin/privos-update install $N --unchecked; echo "exit $?"; umount /mnt'
    try:
        if passphrase:
            check('the installed system starts', on() and login())
            if bad:
                return
            a = state().split()[0]
            sh('echo own > /etc/own.conf; echo x > /home/user/x')
            t = sh(get, 1500)
            check('an encrypted disk with a /boot of its own: installing', 'exit 0' in t and 'Ready.' in t, t)
            print('    ' + sh('findmnt -no SOURCE,FSTYPE / /boot | tr -s " \\n" " "; ls /boot | tr "\\n" " "; df -m --output=avail / /boot | tr "\\n" " "'), flush=True)
            check('the restart asks for the passphrase', restart())
            off()
            check('no login, power off: the old version is back', on() and login() and state().split()[:2] == [a, a], state())
            sh('privos-update back')
            check('the new version starts, and somebody logs in', restart() and login() and state().split()[:2] == [b, b] and sh('sleep 3; cat /etc/own.conf /home/user/x').split() == ['own', 'x'], state())
            check('no failed service, and it is the default', failed().strip() == '' and menu_().split() == ['build=' + b, 'other=' + a], failed() + menu_())
            check('... also after a restart', restart() and login() and state().split()[0] == b, state())
            sh('privos-update back')
            check('going back', restart() and login() and state().split()[:2] == [a, a] and sh('sleep 3; cat /etc/own.conf').strip() == 'own' and menu_().split() == ['build=' + a, 'other=' + b], state() + menu_())
            return
        check('the old version starts', on() and now[0].login_root(pw))
        if bad:
            return
        sh('echo "user:%s" | chpasswd; groupadd -g 1500 friends; gpasswd -a user friends >/dev/null' % pw)
        sh('echo "# mine" >> /etc/profile; echo own > /etc/own.conf; rm /etc/systemd/system/multi-user.target.wants/privos-hwinfo.service; printf "%s\\n" \'#!/bin/sh\' "echo by hand" > /usr/local/bin/own')
        sh('chmod 755 /usr/local/bin/own; mkdir -p /opt/app; echo x > /opt/app/x; echo dear > /home/user/letter; echo secret > /root/r; echo "-- mine" >> /home/user/.config/hypr/hyprland.lua')
        size = sh('df -m --output=used,avail / | tail -n 1')
        t = sh('time (%s)' % get, 1500)
        check('installing, with the tool out of the new image (the old version has none)', 'exit 0' in t and 'Ready.' in t, t)
        print('    ' + '\n    '.join(l for l in t.splitlines() if l.startswith(('*', 'real', 'New', 'This'))) + '\n    used and free MB before %s, after %s' % (size, sh('df -m --output=used,avail / | tail -n 1')), flush=True)
        check('settings: only what both sides changed is reported', all('/etc/profile' in l for l in t.splitlines() if l.startswith('*')), t)
        sh('echo late > /etc/late.conf')
        check('the restart', restart())
        off()                                              # nobody has logged in, and the plug is pulled
        check('no login, power off: the old version is back', on() and login() and state().split()[:2] == [a, a], state())
        r = sh('privos-update; journalctl -b -o cat -u privos-update.service | grep "as far as"')
        check('... and says so', 'did not get as far as a login' in r and 'Other version:  built' in r, r)
        r = sh('cat /etc/late.conf /etc/own.conf; own')
        check('... with its settings and no failed service', r.split() == ['late', 'own', 'by', 'hand'] and failed().strip() == '', r + failed())
        sh('privos-update back')
        check('the new version starts, and somebody logs in', restart() and login() and state().split() == [b, b, 'privos.build=' + b], state())
        r = sh('sleep 3; cat /etc/late.conf /etc/own.conf /opt/app/x /home/user/letter /root/r; own; tail -n 1 /etc/profile; id user | grep -c friends; ls /etc/systemd/system/multi-user.target.wants | grep -c hwinfo')
        check('accounts, files and settings are there; what was deleted stays deleted', r.split() == ['late', 'own', 'x', 'dear', 'secret', 'by', 'hand', '#', 'mine', '1', '0'], r)
        r = sh('find /etc -name "*.privos-new" | tr "\\n" " "; stat -c "%U %a" /etc/shadow /usr/bin/su | tr "\\n" " "; find /usr /etc -xdev \\( -nouser -o -nogroup \\) | wc -l; grep -c mine /home/user/.config/hypr/hyprland.lua; systemctl is-active privos-boot-done tor | tr "\\n" " "')
        print('    ' + r.replace('\n', ' | '), flush=True)
        check('no failed service in the new version', failed().strip() == '', failed())
        check('from now on it is the default', menu_().split() == ['build=' + b, 'other=' + a], menu_())
        check('... also after a restart', restart() and login() and state().split()[0] == b)
        sh('privos-update back')
        check('going back: the old version with its settings, and it stays', restart() and login() and state().split()[:2] == [a, a] and sh('sleep 3; own; cat /etc/own.conf').split() == ['by', 'hand', 'own'] and menu_().split() == ['build=' + a, 'other=' + b], state() + menu_())
        # the first login is the one on the start screen: nobody touches the serial line, and then the plug is pulled
        for private in (False, True):
            sh('sleep 3; privos-update back')
            up = restart()
            time.sleep(10)
            now[0].key('v' if private else 'd')
            time.sleep(1)
            now[0].key('ret')
            time.sleep(3)
            if not private:
                now[0].type(pw, fast=True)
                now[0].key('ret')
            time.sleep(30)
            now[0].shot('private' if private else 'desktop')
            off()
            check('a login on the start screen%s counts: the new version is the default, also after a power cut' % (' (a Private session)' if private else ''), up and on() and login() and state().split()[:2] == [b, b], state())
            sh('sleep 3; privos-update back')
            check('... and back', restart() and login() and state().split()[:2] == [a, a], state())
        sh('sleep 3')
        # a new version that has no picture restarts by itself (nobody could log in on its start screen). The card is one whose driver fails,
        # so the old version has none either, and starts once more with "safe graphics": three starts without a hand on the computer
        sh('privos-update back')
        now[0].buf = ''
        now[0].send('systemctl poweroff\r')
        now[0].expect('never comes', 25)
        off()
        up = on(vga='vmware')
        for _ in range(2):
            now[0].buf = ''
            up = up and at_login(240)
        r = state() + sh('grep -o nomodeset /proc/cmdline') if up and login() else 'three starts: no'
        check('a new version without a picture restarts by itself, and the old one is back', r.split()[:2] == [a, a] and r.endswith('nomodeset'), r)
        off()
        check('... and with a picture, too', on() and login() and state().split()[:2] == [a, a], state())
        sh('sleep 3; privos-gfxmode auto')
        # a new version that does not start
        sh('privos-update back; rm /.privos-other/usr/lib/systemd/systemd; sync')
        now[0].buf = ''
        now[0].send('systemctl reboot\r')
        up = at_login(75)
        off()
        check('a new version that cannot start: power off and on, the old one is back and whole', not up and on() and login() and state().split()[:2] == [a, a] and failed().strip() == '', (up, state()))
        check('clean: one version is left', 'only this version is left' in sh('privos-update clean', 200) and sh('ls -d /.privos* 2>/dev/null; ls /boot | grep -c privos').split() == ['4'], sh('ls -a / /boot | tr "\\n" " "'))
        # the plug is pulled during the installation (it takes 10 to 20 seconds; one that was complete already starts the new version, rightly)
        halves = 0
        for sec in (1, 3, 5, 7, 10):
            v = now[0]
            v.buf = ''
            v.send('N=$(readlink -f /dev/disk/by-id/virtio-NEWIMAGE); privos-update install $N --unchecked\r')
            v.expect('never comes', sec)
            off()
            up = on() and login()
            st, left = state().split()[:2], sh('ls -d /.privos-* 2>/dev/null | tr "\\n" " "').strip()
            halves += st == [a, a]
            check('the power goes %d s into the installation: the %s version starts, whole (left behind: %s)' % (sec, 'old' if st == [a, a] else 'new', left or 'nothing'),
                  up and st in ([a, a], [b, b]) and failed().strip() == '' and sh('own').strip() == 'by hand', (st, failed()))
            if st == [b, b]:
                sh('sleep 3; privos-update back')
                check('... and back', restart() and login() and state().split()[:2] == [a, a], state())
                sh('sleep 3')
        check('at least three of them were in the middle of it', halves >= 3, halves)
        t = sh('N=$(readlink -f /dev/disk/by-id/virtio-NEWIMAGE); privos-update install $N --unchecked; echo "exit $?"', 1500)
        check('the next try works', 'exit 0' in t, t)
        off()
        check('UEFI, with the new image still attached: this disk starts, with the new version', on('uefi') and login() and state().split() == [b, b, 'privos.build=' + b] and sh('own').strip() == 'by hand', state())
        check('UEFI: ... and it stays', restart() and login() and state().split()[0] == b and menu_().split()[0] == 'build=' + b, state())
        r = sh('privos-update install /dev/vda --unchecked 2>&1 | tail -n 1')
        check('a system that is in use is not taken for a new version', 'has been set up already' in r or 'runs already' in r, r)
        sh('sync')
    finally:
        off()
        for f in ('disk.img', 'older.img'):
            if os.path.exists(os.path.join(out, f)) and not bad:
                os.unlink(os.path.join(out, f))


if __name__ == '__main__':
    if '--host' in sys.argv:
        if os.geteuid():
            sys.exit(subprocess.run(['unshare', '--map-root-user', '--map-auto', sys.executable, '-u', '-I', '-B', os.path.abspath(__file__), '--host']).returncode)
        t = tempfile.mkdtemp(prefix='updatetest-')
        os.chmod(t, 0o755)                                 # the home folders are changed with the rights of their user
        try:
            host(t)
        finally:
            shutil.rmtree(t, ignore_errors=True)
    else:
        if '--installed' in sys.argv:
            vm(*map(os.path.abspath, sys.argv[2:5]), *sys.argv[5:7])
        else:
            paths = [os.path.abspath(p) for p in sys.argv[1:]]
            vm(*([older(*paths)] + paths if len(paths) == 2 else paths))
    print('updatetest: %d checks, %d failed' % (total, len(bad)))
    sys.exit(min(len(bad), 100))
