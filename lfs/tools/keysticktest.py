#!/usr/bin/env python3
"""keysticktest.py - the key stick (docs/INSTALL.md): what is written on it, the encrypted disk, the question at the start.

    python3 -I tools/keysticktest.py --host                on this computer, with files instead of disks (needs cryptsetup, sfdisk, mkfs.fat, a C compiler
                                                           and the headers of libcryptsetup, json-c and OpenSSL). Nothing real is opened or written
    python3 -I tools/keysticktest.py IMAGE OUTDIR          in a VM: an installation with a key stick, started with it, without it, with the code; the
                                                           settings (another stick, a new code, a lost stick, pulled out)"""
import hashlib
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, LFS + '/branding/keystick')
total, bad = 0, []


def check(what, ok, more=''):
    global total
    total += 1
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '   [%s]' % str(more)[:1500]), flush=True)
    if not ok:
        bad.append(what)
    return ok


# ==================================================================================================== on this computer
class World:
    """a made-up computer: files as disks, and the little of /sys that is looked at"""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix='keysticktest-')
        os.makedirs(self.root + '/dev')
        os.makedirs(self.root + '/sys/block')
        os.makedirs(self.root + '/sys/class/block')
        self.seq = 0

    def path(self, name):
        return self.root + '/dev/' + name

    def disk(self, name, mib=64, table=None, fat=None):
        """a disk that is plugged in; table: input for sfdisk; fat: 'part' or 'whole'"""
        p = self.path(name)
        with open(p, 'wb') as f:
            f.truncate(mib << 20)
        if table:
            subprocess.run(['sfdisk', '--quiet', p], input=table, text=True, check=True, capture_output=True)
        if fat == 'whole':
            subprocess.run(['mkfs.fat', '-F', '32', p], check=True, capture_output=True)
        if fat == 'part':
            t = json.loads(subprocess.run(['sfdisk', '-J', p], capture_output=True, text=True).stdout)['partitiontable']
            subprocess.run(['mkfs.fat', '-F', '32', '--offset', str(t['partitions'][0]['start']), p, str((mib - 4) << 10)], check=True, capture_output=True)
        self.plug(name)
        return p

    def plug(self, name):
        self.unplug(name)
        self.seq += 1
        p = self.path(name)
        for base in ('/sys/block/', '/sys/class/block/'):
            os.makedirs(self.root + base + name)
            self.put(base + name + '/size', os.path.getsize(p) // 512)
            self.put(base + name + '/diskseq', self.seq)
        try:
            t = json.loads(subprocess.run(['sfdisk', '-J', p], capture_output=True, text=True).stdout)['partitiontable']
        except ValueError:
            return
        for i, q in enumerate(t.get('partitions', [])):
            d = '/sys/class/block/%s/%s%d' % (name, name, i + 1)
            os.makedirs(self.root + d)
            self.put(d + '/start', q['start'])
            os.symlink(name + '/%s%d' % (name, i + 1), self.root + '/sys/class/block/%s%d' % (name, i + 1))

    def unplug(self, name):
        for base in ('/sys/block/', '/sys/class/block/'):
            shutil.rmtree(self.root + base + name, ignore_errors=True)
        for n in os.listdir(self.root + '/sys/class/block'):
            if n.startswith(name):
                os.unlink(self.root + '/sys/class/block/' + n)

    def put(self, path, text):
        with open(self.root + path, 'w') as f:
            f.write('%s\n' % text)

    def kernel(self, S):
        """stick.py with these files as disks: what the kernel does after a new partition table, and no slow guessing"""
        S.ROOT, real = self.root, subprocess.run

        def run(*cmd, input=None, check=True, fds=()):
            if cmd[0] in ('partx', 'blockdev', 'udevadm'):
                return subprocess.CompletedProcess(cmd, 0, b'', b'')
            r = real(cmd, input=input or b'', capture_output=True, pass_fds=fds)
            if check and r.returncode:
                raise S.StickError('failed', '%s: %s' % (cmd[0], (r.stderr or r.stdout).decode('utf-8', 'replace').strip()[-300:]))
            if cmd[0] == 'sfdisk' and '--wipe' in cmd:
                self.plug(os.path.basename(cmd[-1]))
                open(cmd[-1] + '1', 'wb').close()
            return r
        S._run = run
        S._cost = lambda kind: ['--pbkdf', 'pbkdf2', '--pbkdf-force-iterations', '1000'] if kind == 'stick' else \
            ['--pbkdf', 'argon2id', '--pbkdf-force-iterations', '4', '--pbkdf-memory', '1024', '--pbkdf-parallel', '1']

    names = {'sda': 'DataTraveler 3.0', 'sdb': 'Ultra Fit', 'sdc': '', 'mmcblk0': 'SC64G'}
    mounted, live = (), ()

    def disks(self):
        """like list_disks() of the installer"""
        out = []
        for n in sorted(os.listdir(self.root + '/sys/block')):
            p = self.path(n)
            out.append({'path': p, 'model': self.names.get(n, ''), 'size': os.path.getsize(p), 'tran': None if n.startswith('mmc') else 'nvme' if n.startswith('nvme') else 'usb',
                        'readonly': not os.access(p, os.W_OK), 'live': n in self.live, 'mounted': n in self.mounted or n in self.live, 'pttype': None, 'free': [],
                        'partitions': [{'path': self.path(q), 'parttype': '0C', 'fstype': 'vfat', 'label': ''} for q in sorted(os.listdir(self.root + '/sys/class/block/' + n)) if q.startswith(n)]})
        return out

    def helper(self, S, luks, number):
        """branding/keystick/keystick, for this computer (the password of root is: right)"""
        import importlib.machinery
        import importlib.util
        import types
        loader = importlib.machinery.SourceFileLoader('keystick_helper', LFS + '/branding/keystick/keystick')
        K = importlib.util.module_from_spec(importlib.util.spec_from_loader('keystick_helper', loader))
        loader.exec_module(K)
        import privos_install as pi
        assert K.stick is S and pi.stick is S
        pi.list_disks, pi.make_fat32 = self.disks, lambda dev, label: None
        K.disk = lambda: (luks, number)
        K.NAMES, K.CONFIG = self.root + '/keys.json', self.root + '/keystick.json'

        class Wrong(Exception):
            pass

        def right(pw):
            if pw != 'right':
                raise Wrong('bad-password')
        sys.modules['rootpw'] = types.SimpleNamespace(Wrong=Wrong, check=right)
        K.ran = []

        def ran(cmd, **kw):
            K.ran.append(' '.join(cmd))
            return subprocess.CompletedProcess(cmd, 0, b'', b'')
        K.subprocess = types.SimpleNamespace(run=ran, DEVNULL=subprocess.DEVNULL)
        return K


class Screen:
    """what a terminal of 80 x 24 shows after these bytes (only what privos-unlock uses)"""

    def __init__(self):
        self.rows, self.r, self.c, self.raw = [[' '] * 80 for _ in range(24)], 0, 0, b''

    def feed(self, data):
        self.raw += data
        for m in re.finditer(r'\033\[([\d;]*)([A-Za-z])|(\r)|(\n)|([^\033])', data.decode('utf-8', 'replace')):
            if m[2] == 'H':
                a = [int(x) for x in m[1].split(';')] if m[1] else [1, 1]
                self.r, self.c = min(a[0], 24) - 1, min(a[1], 80) - 1
            elif m[2] == 'J':
                self.rows = [[' '] * 80 for _ in range(24)]
            elif m[2] == 'K':
                self.rows[self.r] = [' '] * 80
            elif m[3]:
                self.c = 0
            elif m[4]:
                self.r = min(23, self.r + 1)
            elif m[5] and self.c < 80:
                self.rows[self.r][self.c] = m[5]
                self.c += 1

    text = property(lambda self: '\n'.join(''.join(r).strip() for r in self.rows if ''.join(r).strip()))


class Start:
    """privos-unlock on a terminal of its own"""

    def __init__(self, tool, world, disk, *opts, stdin=None):
        self.screen = Screen()
        self.stdin = stdin
        args = [tool, '--root', world.root, '--try', *opts, disk, 'privos-root']
        if stdin is not None:
            self.proc = subprocess.Popen(args, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.fd = self.proc.stdout.fileno()
            self.pid = 0
            return
        self.pid, self.fd = pty.fork()
        if not self.pid:
            os.environ['TERM'] = 'linux'
            import fcntl, struct, termios
            fcntl.ioctl(1, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
            os.execv(tool, args)

    def wait(self, what='', secs=10):
        """until the screen shows this (a regular expression), or the program has ended"""
        end = time.time() + secs
        while time.time() < end:
            if what and re.search(what, self.screen.text):
                return True
            r, _, _ = select.select([self.fd], [], [], 0.05)
            if r:
                try:
                    data = os.read(self.fd, 65536)
                except OSError:
                    data = b''
                if not data:
                    return bool(what and re.search(what, self.screen.text))
                self.screen.feed(data)
        return False

    def type(self, text, enter=True):
        os.write(self.fd, text.encode() + (b'\r' if enter else b''))

    def end(self, secs=15):
        """-> what it opened the disk with ('stick 0'), or ''"""
        self.wait(r'\bOPEN \w+ \d+', secs)
        m = re.search(r'\bOPEN (\w+ \d+)', self.screen.text)
        return m[1] if m else ''

    def stop(self):
        if self.pid:
            for _ in range(20):
                if os.waitpid(self.pid, os.WNOHANG)[0]:
                    break
                time.sleep(0.05)
            else:
                os.kill(self.pid, 9)
                os.waitpid(self.pid, 0)
            os.close(self.fd)
        else:
            if self.proc.poll() is None:
                self.proc.kill()
            self.proc.wait()
            self.proc.stdout.close()


def host():
    import stick as S
    w = World()
    S.ROOT = w.root
    w.kernel(S)
    try:
        records(S)
        sticks(S, w)
        disk = luks(S, w)
        unlock(S, w, disk)
        settings(S, World())
    finally:
        shutil.rmtree(w.root, ignore_errors=True)


U1, U2 = 'b9c8a2f0-1111-4222-8333-444455556666', '01234567-89ab-4cde-8f01-23456789abcd'


def records(S):
    k = os.urandom(64)
    r = S.record('stick', U1, k)
    check('a key on a stick: 96 bytes, found by the number of the disk and the kind, undamaged', len(r) == 96 and r[:16] == S.tag('stick', U1) and r[16:80] == k and
          S.is_record(r.ljust(4096, b'\0')) and len({S.tag(a, b) for a in ('stick', 'both') for b in (U1, U2)}) == 4)
    check('... one spoiled bit is noticed', not any(S.is_record((r[:i] + bytes([r[i] ^ 4]) + r[i + 1:]).ljust(4096, b'\0')) for i in range(96)))
    codes = {S.new_code() for _ in range(200)}
    check('the emergency code: 6 groups of 4 letters, never the same', len(codes) == 200 and all(re.fullmatch('([%s]{4}-){5}[%s]{4}' % (S.LETTERS, S.LETTERS), c) for c in codes))
    check('... without what looks alike or moves on other keyboards', not set(S.LETTERS) & set('01ilouaqzwym') and len(set(S.LETTERS)) == 24)
    c = S.new_code()
    check('... however it is typed', all(S.clean_code(x) == c for x in (c, c.upper(), c.replace('-', ''), c.replace('-', ' '), ' ' + c + '\n')))
    check('... and nothing else is taken for one', not any(S.clean_code(x) for x in ('', None, c[:-1], c + 'b', c[:-1] + '1', 'correct horse battery staple')))


def digest(path, holes=()):
    data = bytearray(open(path, 'rb').read())
    for a, b in holes:
        data[a:b] = bytes(b - a)
    return hashlib.sha256(data).hexdigest()


def sticks(S, w):
    mbr = 'label: dos\nstart=1MiB, type=c\n'
    p = w.disk('sda', table=mbr, fat='part')
    check('a stick as it is sold (one partition from 1 MiB on): its files can stay', S.why_not_keep(p) == '', S.why_not_keep(p))
    check('... with a modern partition table, too', S.why_not_keep(w.disk('sdb', table='label: gpt\nstart=1MiB, size=30MiB\nsize=20MiB\n')) == '')
    image = next((LFS + '/' + n for n in sorted(os.listdir(LFS), reverse=True) if re.fullmatch(r'privos-[\w.-]+\.img', n)), None)
    if image:
        t = subprocess.run(['sfdisk', '-J', image], capture_output=True, text=True).stdout
        os.symlink(image, w.path('sdc'))
        w.plug('sdc')
        check('... a stick with PrivOS on it, too', t and S.why_not_keep(w.path('sdc')) == '', S.why_not_keep(w.path('sdc')))
        w.unplug('sdc')
        os.unlink(w.path('sdc'))
    check('... not one whose first partition begins earlier', S.why_not_keep(w.disk('sdc', table='label: dos\nstart=63, type=c\n')) == 'early')
    check('... not one without a partition table', S.why_not_keep(w.disk('sdc', fat='whole')) == 'whole')
    check('... an empty one has nothing that could stay', S.why_not_keep(w.disk('sdc')) == 'empty')
    q = w.disk('sdc', table=mbr)
    with open(q, 'r+b') as f:
        f.seek(600 << 10)
        f.write(b'something of another program')
    check('... not one with something else in the gap', S.why_not_keep(q) == 'taken')
    with open(w.path('sdd'), 'wb') as f:
        f.truncate(900 << 10)
    w.plug('sdd')
    try:
        S.why_not_keep(w.path('sdd'))
        small = ''
    except S.StickError as e:
        small = e.what
    check('... nothing smaller than the gap', small == 'small', small)

    before = digest(p)
    k1, k2 = os.urandom(64), os.urandom(64)
    S.write_key(p, 'stick', U1, k1)
    S.write_key(p, 'both', U2, k2)
    check('two computers, one stick', S.read_key(p, U1) == ('stick', k1) and S.read_key(p, U2) == ('both', k2) and S.why_not_keep(p) == '')
    check('... nothing else on it has changed', digest(p, [(512 << 10, 1 << 20)]) == before and digest(p) != before)
    raw = open(p, 'rb').read(1 << 20)
    check('... and nothing on it says what this is', b'rivos' not in raw.lower() and b'luks' not in raw.lower() and U1.encode() not in raw)
    S.write_key(p, 'both', U1, k2)
    used = [i for i in range(64) if any(open(p, 'rb').read()[(512 << 10) + i * 4096:(516 << 10) + i * 4096])]
    check('a new key for the same computer takes the place of the old one', S.read_key(p, U1) == ('both', k2) and used == [0, 1] and k1 not in open(p, 'rb').read(), used)
    check('taken off the stick: only this one', S.forget_key(p, U1) and S.read_key(p, U1) is None and S.read_key(p, U2) == ('both', k2) and not S.forget_key(p, U1))
    for i in range(63):
        S.write_key(p, 'stick', 'disk-%d' % i, os.urandom(64))
    try:
        S.write_key(p, 'stick', 'one more', k1)
        full = ''
    except S.StickError as e:
        full = e.what
    check('64 computers, then it is full', full == 'full' and S.read_key(p, 'disk-62') and S.read_key(p, U2) == ('both', k2), full)
    os.chmod(p, 0o400)
    try:
        S.forget_key(p, U2)
        ro = ''
    except (S.StickError, PermissionError) as e:
        ro = 'no'
    check('a stick that cannot be written says so', ro == 'no')
    os.chmod(p, 0o600)

    made = []
    S.erase(q, lambda dev, label: made.append((dev, label)))
    t = json.loads(S._run('sfdisk', '-J', q).stdout)['partitiontable']
    check('a stick that is erased: one partition for files, an empty gap', made == [(q + '1', 'STICK')] and t['label'] == 'dos' and len(t['partitions']) == 1 and t['partitions'][0]['start'] == 2048 and
          S.why_not_keep(q) == '' and not any(open(q, 'rb').read(1 << 20)[512:]), (made, t))
    check('... an old BIOS that tries it goes on to the next disk', open(q, 'rb').read(2) == b'\xcd\x18')
    for n in ('sda', 'sdb', 'sdc', 'sdd'):
        w.unplug(n)


def luks(S, w):
    """an encrypted disk that a key stick opens, and a code"""
    p = w.disk('nvme0n1p3', 24)
    w.unplug('nvme0n1p3')
    key, code = os.urandom(64), S.new_code()
    S.format_disk(p, 'stick', S.secret('stick', key))
    slot = S.add(p, key, 'code', S.secret('code', phrase=code))
    h = S.header(p)
    check('an encrypted disk: slot 0 is the stick, slot 1 the code', slot == 1 and h['slots'] == {0: 'stick', 1: 'code'} and re.fullmatch(r'[0-9a-f-]{36}', h['uuid']), h)
    kdf = json.loads(subprocess.run(['cryptsetup', 'luksDump', '--dump-json-metadata', p], capture_output=True, text=True).stdout)['keyslots']
    check('... random bytes need no slow trying, a code does', kdf['0']['kdf']['type'] == 'pbkdf2' and kdf['1']['kdf']['type'] == 'argon2id')
    r = subprocess.run(['cryptsetup', 'open', '--test-passphrase', p], input=code + '\n', capture_output=True, text=True)
    check('... any Linux opens it with the code as it is shown', r.returncode == 0, r.stderr)
    check('... which key it is that opens', S.opens(p, key) == 0 and S.opens(p, code.encode()) == 1 and S.opens(p, b'wrong') is None)
    both = S.add(p, code.encode(), 'both', S.secret('both', key, 'Käse-Zahl 7'))
    check('one more way to open it', both == 2 and S.header(p)['slots'] == {0: 'stick', 1: 'code', 2: 'both'} and S.opens(p, key + 'Käse-Zahl 7'.encode()) == 2 and S.opens(p, b'x' * 64 + 'Käse-Zahl 7'.encode()) is None)
    try:
        S.add(p, b'nonsense', 'code', b'abc')
        wrong = ''
    except S.StickError as e:
        wrong = e.what
    check('... not without something that opens it now', wrong == 'wrong' and len(S.header(p)['slots']) == 3, wrong)
    S.remove(p, 2)
    h = S.header(p)
    q = w.disk('nvme0n1p9', 24)
    S.format_disk(q, 'code', code.encode())
    try:
        S.remove(q, 0)
        last = ''
    except S.StickError as e:
        last = e.what
    check('the last key of a disk stays', last == 'last' and S.opens(q, code.encode()) == 0, last)
    w.unplug('nvme0n1p9')
    check('... and away again, with its label', h['slots'] == {0: 'stick', 1: 'code'} and len(h['tokens']) == 2 and S.opens(p, key + 'Käse-Zahl 7'.encode()) is None, h)
    return p, key, code, h['uuid']


def unlock(S, w, disk):
    p, key, code, uuid = disk
    if not shutil.which('cc'):
        print('no C compiler: the question at the start is not tested')
        return
    tool = w.root + '/privos-unlock'
    r = subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', LFS + '/branding/src/privos-unlock.c', '-o', tool, '-lcryptsetup', '-ljson-c', '-lcrypto'], capture_output=True, text=True)
    if not check('privos-unlock is built', r.returncode == 0, r.stderr):
        return
    mbr = 'label: dos\nstart=1MiB, type=c\n'
    a, b = w.disk('sda', table=mbr), w.disk('sdb', table=mbr)
    S.write_key(a, 'stick', uuid, key)
    S.write_key(b, 'stick', U2, os.urandom(64))

    def start(*opts, disk=p, **kw):
        return Start(tool, w, disk, *opts, **kw)
    t0 = time.time()
    s = start()
    how = s.end()
    check('the stick is there: the disk opens at once, nothing to type', how == 'stick 0' and time.time() - t0 < 3 and 'PrivOS starts' in s.screen.text, (how, s.screen.text))
    s.stop()

    w.unplug('sda')
    s = start()
    check('no stick: it looks for it first', s.wait('Looking for the key stick') and 'emergency' not in s.screen.text, s.screen.text)
    check('... then it says what to do', s.wait(r'Plug in the key stick\.', 9) and 'No stick? Type the emergency code:' in s.screen.text and '____-____-____-____-____-____' in s.screen.text, s.screen.text)
    w.plug('sda')
    check('... plugged in: it opens', s.end() == 'stick 0', s.screen.text)
    s.stop()

    w.unplug('sda')
    s = start('--lang', 'de')
    s.wait('Suche den Schlüssel-Stick')
    s.type(code[:6].upper(), False)
    check('whoever types does not have to wait; the form fills up', s.wait('Kein Stick\\? Tippe den Notfall-Code:') and s.wait(code[:4] + '-' + code[5:6] + '___-____'), s.screen.text)
    check('... the cursor stands where the next letter goes', s.screen.c == s.screen.rows[s.screen.r].index('_'), (s.screen.r, s.screen.c, s.screen.text))
    s.type(code[6:].replace('-', '')[:-1] + ('b' if code[-1] != 'b' else 'c'))
    check('a wrong code', s.wait('Damit geht die Festplatte nicht auf') and '____-____-____-____-____-____' in s.screen.text, s.screen.text)
    s.type('\x1b[A\x1b[[A' + code[:3] + 'x\x7f' + code[3:].replace('-', ' ').upper())
    check('the right one, with spaces, a slip and an arrow key', s.end() == 'code 1', s.screen.text)
    s.stop()

    s = start(stdin=subprocess.DEVNULL)
    time.sleep(1)
    w.plug('sda')
    check('nobody can type there: the stick opens it all the same', s.end() == 'stick 0', s.screen.text)
    s.stop()

    # a damaged stick
    good = open(a, 'rb').read()
    with open(a, 'r+b') as f:
        f.seek(512 << 10)
        f.write(b'\xff' * 4096)
    w.plug('sda')
    s = start()
    check('the first copy of the key is spoiled: the second one does it', s.end() == 'stick 0', s.screen.text)
    s.stop()
    with open(a, 'r+b') as f:
        for at in (512 << 10, 768 << 10):
            f.seek(at)
            f.write(good[at:at + 40] + bytes([good[at + 40] ^ 1]) + good[at + 41:at + 4096])
    w.plug('sda')
    s = start()
    check('both are: it says so, and the code is asked for', s.wait('The key on this stick is damaged', 9), s.screen.text)
    s.type(code)
    check('... with it', s.end() == 'code 1', s.screen.text)
    s.stop()
    with open(a, 'wb') as f:
        f.write(good)

    # stick and passphrase
    phrase = 'Käse-Zahl 7 ß'
    slot = S.add(p, key, 'both', S.secret('both', key, phrase))
    S.remove(p, 0)
    w.plug('sda')
    s = start()
    check('a key that was taken away from the disk: the stick is refused, with the reason', s.wait('does not open the disk any more', 9) and s.wait('Plug in the key stick'), s.screen.text)
    S.write_key(a, 'both', uuid, key)
    w.plug('sda')
    check('stick and passphrase: with the stick it asks for the passphrase', s.wait(r'Key stick found\. Passphrase:\n.*or the emergency code'), s.screen.text)
    s.type(phrase, False)
    check('... nothing of it is shown', s.wait(r'\*{%d}' % len(phrase)) and 'se-Z' not in s.screen.text, s.screen.text)
    s.type('\t', False)
    check('... until Tab is pressed', s.wait(re.escape(phrase)), s.screen.text)
    s.type('\t', False)
    w.unplug('sda')
    check('... the stick is pulled out: back to the beginning, nothing typed is left', s.wait('____-____-____-____-____-____') and 'Passphrase' not in s.screen.text, s.screen.text)
    s.type(phrase)
    check('... the passphrase alone opens nothing', s.wait('That does not open the disk'), s.screen.text)
    w.plug('sda')
    s.wait('Passphrase:')
    s.type('something else')
    check('... a wrong one', s.wait('That does not open the disk') and 'Passphrase:' in s.screen.text, s.screen.text)
    s.type('oops\x15Kö\x7fäse' + phrase[4:])
    check('... the right one (after corrections)', s.end() == 'both %d' % slot, s.screen.text)
    s.stop()
    s = start()
    s.wait('Passphrase:')
    s.type(code)
    check('... the code works there, too', s.end() == 'code 1', s.screen.text)
    s.stop()

    # a passphrase only, as ever
    q = w.disk('nvme0n1p4', 24)
    w.unplug('nvme0n1p4')
    real = S._run
    real('cryptsetup', 'luksFormat', '--batch-mode', '--type', 'luks2', *S._cost('phrase'), '--key-file=-', q, input='alte Passphrase'.encode())
    s = start(disk=q)
    check('a disk with a passphrase only: no word about a stick', s.wait('Passphrase of the disk:') and 'stick' not in s.screen.text and 'code' not in s.screen.text, s.screen.text)
    s.type('nein')
    s.wait('That does not open the disk')
    s.type('alte Passphrase')
    check('... it opens with it', s.end() == 'phrase 0', s.screen.text)
    s.stop()
    s = start(disk=q, stdin=subprocess.DEVNULL)
    s.wait('', 3)
    check('... nobody can type there: it gives up at once', s.proc.wait(5) == 1, s.screen.text)
    s.stop()
    n = S.add(q, 'alte Passphrase'.encode(), 'stick', key)
    S.write_key(a, 'stick', S.header(q)['uuid'], key)
    w.plug('sda')
    s = start(disk=q)
    check('... a stick made later opens it as well', s.end() == 'stick %d' % n, s.screen.text)
    s.stop()
    w.unplug('sda')
    s = start(disk=q)
    s.wait('Passphrase of the disk')
    s.type('alte Passphrase')
    check('... and the passphrase, too (its slot has no label)', s.end() == 'phrase 0', s.screen.text)
    s.stop()
    r = subprocess.run([tool, p], capture_output=True, text=True)
    r2 = subprocess.run([tool, '--root', w.root, a, 'x'], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    check('used wrongly, or on something that is not encrypted: a word, no question', r.returncode == 64 and 'usage' in r.stderr and r2.returncode == 1 and r2.stderr, (r.stderr, r2.stderr))


def settings(S, w):
    """the root side of the settings (branding/keystick/keystick), with the encrypted disk of a finished installation"""
    import socket
    import threading
    try:
        w.kernel(S)
        mbr = 'label: dos\nstart=1MiB, type=c\n'
        disk, a, b = w.disk('nvme0n1p3', 24), w.disk('sda', table=mbr), w.disk('sdb')
        w.unplug('nvme0n1p3')
        key, code = os.urandom(64), S.new_code()
        S.format_disk(disk, 'stick', key)
        S.add(disk, key, 'code', code.encode())
        number = S.header(disk)['uuid']
        S.write_key(a, 'stick', number, key)
        K = w.helper(S, disk, number)
        K.store(K.NAMES, {'0': {'kind': 'stick', 'name': 'DataTraveler 3.0', 'id': S.key_id(key), 'made': 1798400000}, '1': {'kind': 'code', 'made': 1798400000}})
        me = K.Session()

        def ask(do, **kw):
            return me.answer({'do': do} | kw)

        def ways(r):
            return {x['slot']: x['kind'] for x in r.get('ways', [])}
        r = ask('state')
        check('settings: what opens the disk, which stick is in, without a password', r['ok'] and not r['unlocked'] and ways(r) == {0: 'stick', 1: 'code'} and r['ways'][0]['here'] and
              not r['ways'][1]['here'] and r['ready'] == [0] and r['pulled'] == 'nothing' and [(x['name'], x['why'], x['slot']) for x in r['sticks']] == [('DataTraveler 3.0', '', 0), ('Ultra Fit', 'empty', None)], r)
        check('... no key is in the answer', key.hex() not in json.dumps(r) and code not in json.dumps(r) and 'key' not in r['sticks'][0])
        seq = {x['path']: x['seq'] for x in r['sticks']}
        r = ask('make', path=b, seq=seq[b], kind='stick', erase=True)
        check('nothing is changed without root\'s password', r == {'ok': False, 'error': 'bad-password'} and ways(ask('state')) == {0: 'stick', 1: 'code'}, r)
        r = ask('make', path=b, seq=seq[b], kind='stick', password='right')
        check('an empty stick is only taken when it may be erased', r.get('error') == 'erase' and r['unlocked'], r)
        check('... not another one that has got the same name meanwhile', ask('make', path=b, seq='999', kind='stick', erase=True).get('error') == 'stick')
        check('... not something that is no stick', ask('make', path=disk, seq='', kind='stick', erase=True).get('error') == 'stick')
        r = ask('make', path=b, seq=seq[b], kind='stick', erase=True)
        k2 = S.read_key(b, number)
        check('another key stick, made with the first one', r['ok'] and ways(r) == {0: 'stick', 1: 'code', 2: 'stick'} and k2 and k2[0] == 'stick' and k2[1] != key and S.opens(disk, k2[1]) == 2 and
              sorted(r['ready']) == [0, 2] and r['ways'][2]['name'] == 'Ultra Fit' and time.time() - r['ways'][2]['made'] < 60, r)
        check('... the names are only for root', os.stat(K.NAMES).st_mode & 0o777 == 0o600 and k2[1].hex() not in open(K.NAMES).read())
        t = json.loads(subprocess.run(['sfdisk', '-J', b], capture_output=True, text=True).stdout)['partitiontable']
        check('... and the stick can be used for files', len(t['partitions']) == 1)
        seq = {x['path']: x['seq'] for x in r['sticks']}
        r = ask('make', path=b, seq=seq[b], kind='both', phrase='short')
        check('a passphrase of 5 letters is refused', r.get('error') == 'short')
        r = ask('make', path=b, seq=seq[b], kind='both', phrase='Käse-Zahl 7')
        k3 = S.read_key(b, number)
        check('the same stick again, now with a passphrase: the old key is gone', r['ok'] and ways(r) == {0: 'stick', 1: 'code', 3: 'both'} and k3[0] == 'both' and S.opens(disk, k2[1]) is None and
              S.opens(disk, k3[1] + 'Käse-Zahl 7'.encode()) == 3 and r['ready'] == [0] and next(x for x in r['sticks'] if x['path'] == b)['slot'] == 3, r)

        w.unplug('sda')
        c = w.disk('sdc', table=mbr)
        r = ask('state')
        seq = {x['path']: x['seq'] for x in r['sticks']}
        check('the first stick is away', r['ready'] == [] and not r['ways'][0]['here'])
        r = ask('make', path=c, seq=seq[c], kind='stick')
        check('then something that opens the disk has to be typed', r.get('error') == 'need', r)
        r = ask('make', path=c, seq=seq[c], kind='stick', have='not this')
        check('... not anything', r.get('error') == 'have' and len(ways(ask('state'))) == 3, r)
        r = ask('make', path=c, seq=seq[c], kind='stick', have='Käse-Zahl 7')
        check('... the passphrase of the stick that is plugged in', r['ok'] and ways(r) == {0: 'stick', 1: 'code', 3: 'both', 2: 'stick'} and S.read_key(c, number)[0] == 'stick', r)
        r = ask('remove', slot=0)
        check('a lost stick opens the disk no longer', r['ok'] and ways(r) == {1: 'code', 2: 'stick', 3: 'both'} and S.opens(disk, key) is None, r)
        w.plug('sda')
        r = ask('state')
        x = next(x for x in r['sticks'] if x['path'] == a)
        check('... when it is found again, it is an old key', x['old'] and x['slot'] is None and r['ready'] == [2], x)

        r = ask('code')
        new = r.get('code')
        check('a new emergency code is shown', r['ok'] and S.clean_code(new) == new and new != code and S.opens(disk, new.encode()) is None and S.opens(disk, code.encode()) == 1, r)
        check('... only once', 'code' not in ask('state'))
        r = ask('code-keep')
        check('... it counts when it is written down, and the old one does not any more', r['ok'] and S.opens(disk, code.encode()) is None and S.opens(disk, new.encode()) is not None and
              sorted(ways(r).values()) == ['both', 'code', 'stick'] and 'code' not in r, r)
        check('... keep what?', ask('code-keep').get('error') == 'what')
        w.unplug('sda'), w.unplug('sdb'), w.unplug('sdc')
        r = ask('phrase', new='long enough', have=new.upper().replace('-', ' '))
        old = next((n for n, k in ways(r).items() if k == 'phrase'), None)
        check('a passphrase, with the emergency code typed somehow and no stick', r['ok'] and old is not None and S.opens(disk, b'long enough') == old, r)
        r = ask('phrase', new='another one', slot=old, have='long enough')
        check('... another one instead of it', r['ok'] and S.opens(disk, b'long enough') is None and S.opens(disk, b'another one') is not None and sorted(ways(r).values()) == ['both', 'code', 'phrase', 'stick'], r)
        n = next(n for n, k in ways(r).items() if k == 'phrase')
        check('... it cannot open the door for its own removal', ask('remove', slot=n, have='another one').get('error') == 'have' and S.opens(disk, b'another one') == n)
        check('the emergency code cannot be removed, only made anew', ask('remove', slot=next(n for n, k in ways(r).items() if k == 'code'), have='another one').get('error') == 'what')
        r = ask('remove', slot=n, have=new)
        check('... the code can', r['ok'] and S.opens(disk, b'another one') is None, r)

        w.plug('sdc')
        n = next(n for n, k in ways(r).items() if k == 'stick')
        r = ask('remove', slot=n, have=new)
        check('a stick that is plugged in when it is removed forgets its key', r['ok'] and S.read_key(c, number) is None and n not in ways(r) and not any(x['old'] for x in r['sticks']), r)
        r = ask('make', path=c, seq=me.sticks[0]['seq'], kind='stick', have=new)
        os.unlink(K.NAMES)
        r = ask('state')
        check('the names are lost: a stick is recognized by trying it', r['sticks'][0]['slot'] == next(n for n, k in ways(r).items() if k == 'stick') and not r['sticks'][0]['old'] and r['ready'], r)
        os.chmod(c, 0o400)
        r = ask('state')
        check('a stick that is write-protected still opens the disk, but gets no new key', r['ready'] and r['sticks'][0]['why'] == 'readonly' and
              ask('make', path=c, seq=r['sticks'][0]['seq'], kind='stick').get('error') == 'stick', r)
        os.chmod(c, 0o600)
        write, S.write_key = S.write_key, lambda *a: (_ for _ in ()).throw(S.StickError('write'))
        before = ways(ask('state'))
        r = ask('make', path=c, seq=me.sticks[0]['seq'], kind='stick')
        S.write_key = write
        check('a stick that fails while it is written leaves nothing behind on the disk', r.get('error') == 'write' and ways(ask('state')) == before, r)

        # pulled out
        r = ask('pulled', what='lock')
        check('when the stick is pulled out: lock', r['ok'] and r['pulled'] == 'lock' and K.load(K.CONFIG) == {'pulled': 'lock'} and any('udevadm trigger' in x and c in x for x in K.ran), (r, K.ran))
        check('... an unknown wish is refused', ask('pulled', what='explode').get('error') == 'what')
        check('... which stick that is', K.seen(c) == 0 and K.seen(a) == 0 and K.seen(w.path('nothing')) == 1 and K.seen(w.disk('sdd', table=mbr)) == 1)
        w.unplug('sdd')
        del K.ran[:]
        K.gone()
        check('... another key stick is still in: nothing happens', K.ran == [], K.ran)
        w.unplug('sdc')
        K.gone()
        check('... none is: the screen is locked', K.ran == ['/usr/bin/privos-lock-all'], K.ran)
        del K.ran[:]
        ask('pulled', what='off')
        K.gone()
        check('... or it switches off, and is locked until then', [x for x in K.ran if 'udevadm' not in x] == ['/usr/bin/privos-lock-all', 'systemctl --no-block poweroff'], K.ran)
        del K.ran[:]
        r = ask('pulled', what='nothing')
        K.gone()
        check('... or nothing', r['pulled'] == 'nothing' and not os.path.exists(K.CONFIG) and K.ran == [], K.ran)

        # an installation from before there were key sticks: a passphrase without a label
        old = w.disk('nvme0n1p4', 24)
        w.unplug('nvme0n1p4')
        S._run('cryptsetup', 'luksFormat', '--batch-mode', '--type', 'luks2', *S._cost('phrase'), '--key-file=-', old, input=b'from long ago')
        os.path.exists(K.NAMES) and os.unlink(K.NAMES)
        num = S.header(old)['uuid']
        K.disk = lambda: (old, num)
        me = K.Session()
        r = ask('state')
        check('an older installation: a passphrase opens it', ways(r) == {0: 'phrase'}, r)
        w.plug('sdc')
        r = ask('make', path=c, seq=ask('state')['sticks'][0]['seq'], kind='stick', password='right', have='from long ago')
        check('... it gets a key stick', r['ok'] and ways(r) == {0: 'phrase', 1: 'stick'}, r)
        check('... without an emergency code the passphrase has to stay', ask('remove', slot=0).get('error') == 'spare')
        ask('code')
        ask('code-keep')
        r = ask('remove', slot=0)
        check('... with one it can go: only the stick and the code open the disk', r['ok'] and ways(r) == {1: 'stick', 2: 'code'} and S.opens(old, b'from long ago') is None, r)
        K.disk = lambda: ('', '')
        check('a disk that is not encrypted', ask('state') == {'ok': True, 'encrypted': False, 'unlocked': True} and ask('make').get('error') == 'what')

        # over the socket, with a stick that comes later
        K.disk = lambda: (disk, number)
        near, far = socket.socketpair()
        t = threading.Thread(target=lambda: K.session(far.makefile('rb', buffering=0), far.makefile('wb', buffering=0)), daemon=True)
        t.start()
        f = near.makefile('rwb')

        def say(o):
            f.write(o if isinstance(o, bytes) else (json.dumps(o) + '\n').encode())
            f.flush()
            return json.loads(f.readline())
        near.settimeout(8)
        r = say({'do': 'state'})
        check('over the socket: the state', r['ok'] and 'event' not in r and not r['unlocked'], r)
        check('... nonsense gets an answer, too', say(b'{"do"\n') == {'ok': False, 'error': 'what'} and say(b'[1]\n') == {'ok': False, 'error': 'what'})
        w.plug('sda')
        r = json.loads(f.readline())
        check('... a stick that is plugged in shows up by itself', r.get('event') is True and any(x['path'] == a for x in r['sticks']), r)
        near.shutdown(socket.SHUT_RDWR)
        t.join(5)
        check('... the window closes: the end', not t.is_alive())
    finally:
        shutil.rmtree(w.root, ignore_errors=True)


# ==================================================================================================== in a VM
CODE, PHRASE = '2345-6789-bcde-fghj-knpr-stvx', 'Käse-Zahl yz 7 ß'
CLIENT = """import json, socket, sys
s = socket.socket(socket.AF_UNIX)
s.settimeout(100)
s.connect('/run/privos/keystick.sock')
f = s.makefile('rwb')
for x in sys.argv[1:]:
    if x != 'event':
        f.write(x.encode() + b'\\n')
        f.flush()
    print('ANSWER ' + f.readline().decode().strip(), flush=True)
"""


def in_vm(image, out):
    """An installation with a key stick, from the installer to a computer that has seen a few sticks. Every start is one of a real computer: firmware, GRUB, initramfs."""
    import installtest as IT
    import stick as S
    from vmdesk import Desk, PW
    os.makedirs(out, exist_ok=True)
    live, tgt = [os.path.join(os.path.dirname(image), 'ks-%s.img' % n) for n in ('live', 'target')]
    one, two, vars_ = out + '/one.img', out + '/two.img', out + '/OVMF_VARS.fd'
    for f in (vars_, tgt):
        if os.path.exists(f):
            os.unlink(f)
    IT.make_stick(one, 'label: dos\nstart=1MiB, type=c\n', files=[('LETTER.TXT', 'my letter')])
    IT.make_stick(two, None, mib=64)
    gap = [(512 << 10, 1 << 20)]
    before = digest(one, gap)
    desk = None

    def login(d):
        return IT.Box(d.vm).login('root', PW)

    def start(what, sticks=(), extra=()):
        d = Desk(tgt, os.path.join(out, what), firmware='uefi', bus='nvme', vars_file=vars_, bootindex=False, mem='3G',
                 extra=[*IT.stick_args(one, two), *[x for n in sticks for x in ('-device', IT.plug(n))], *extra])
        d.vm.start()
        return d

    def ask(d, *reqs, extra=''):
        """the settings' questions, as the user of the desktop -> the answers"""
        t = d.run("su user -c \"python3 -I /tmp/client.py %s\" 2>&1 | cut -c1-3000 %s" % (' '.join("'%s'" % (r if isinstance(r, str) else json.dumps(r).replace('"', '\\"')) for r in reqs), extra),
                  150, show=False)
        got = []
        for l in t.replace('\n', '').split('ANSWER ')[1:]:
            try:
                got.append(json.loads(l))
            except ValueError:
                got.append({'broken': l})
        return got or [{'broken': t}]

    def kinds(a):
        return sorted(x['kind'] for x in a.get('ways', []))

    def console(serial):
        """the question on the serial line, where this test can read it, or on the screen, as on every computer"""
        res = {'problems': []}
        if serial:
            IT.console_to_serial(tgt, None, res)
        else:
            spec, tmp = '%s?offset=%d' % (tgt, IT.table(tgt)[2]['start'] * 512), tgt + '.cfg'
            cfg = subprocess.run(['debugfs', '-R', 'cat /grub/grub.cfg', spec], capture_output=True, text=True).stdout
            with open(tmp, 'w') as f:
                f.write(cfg.replace('console=tty0 console=ttyS0,115200', 'console=ttyS0,115200 console=tty0'))
            subprocess.run(['debugfs', '-w', '-f', '/dev/stdin', spec], input='rm /grub/grub.cfg\nwrite %s /grub/grub.cfg\n' % tmp, capture_output=True, text=True)
            os.unlink(tmp)
        return not res['problems']
    try:
        # ---- the installer
        subprocess.run(['cp', '--reflink=always', image, live], check=True)
        with open(tgt, 'wb') as f:
            f.truncate(12 << 30)
        plan = dict(layout='wipe', disk='/dev/nvme0n1', encrypt=True, unlock='stick', stick={'path': '@STICK@', 'erase': False}, code=CODE, language='de', keymap='de-latin1', kb_layout='de', kb_variant='',
                    timezone='Europe/Berlin', hostname='privos', root_password=PW, user_password=PW)
        IT.payload(out + '/payload.tar', plan)
        desk = d = Desk(live, out + '/live', firmware='uefi', vars_file=vars_, mem='3G', extra=[
            *IT.extra_drive(tgt, 't0', 'nvme', 'target0'), *IT.extra_drive(out + '/payload.tar', 'pl', 'virtio', 'payload', True), *IT.stick_args(one, two), '-device', IT.plug(1), '-device', IT.plug(2)])
        if not check('the live system starts', d.vm.boot() and d.vm.login_root(PW), d.vm.clean()[-800:]):
            return
        box = IT.Box(d.vm)
        box.sh('stty cols 250')
        names = IT.find_target(box)
        box.sh('tar -xf /dev/%s -C / && sed -i "s|@STICK@|/dev/%s|" /root/plan.json' % (names.get('payload'), names.get('keystick1')))
        text = box.sh('privos-install list | tr -d "\\n" | tr -s " "')
        try:
            state = {x['path'][5:]: x['stick'] for x in json.loads(text)['disks']}
        except ValueError:
            state = {}
        check('the installer sees two sticks: one with files that can stay, an empty one; nothing else', state.get(names.get('keystick1')) == {'why': '', 'boots': False} and
              state.get(names.get('keystick2')) == {'why': 'empty', 'boots': False} and state.get('nvme0n1', 1) is None and state.get('vda', 1) is None, (names, state, text[-300:]))
        said = box.sh('privos-install describe /root/plan.json | cut -c1-1500')
        check('... it says what it is about to do', 'starts only with the key stick' in said and 'files on this stick stay' in said and CODE not in said, said)
        ok, lines, secs = IT.run_install(box)
        check('the installation goes through', ok, lines[-5:])
        print('     (%d s)' % secs)
        d.close()
        desk = None
        if not ok:
            return
        r = subprocess.run(['mtype', '-i', '%s@@%d' % (one, 1 << 20), '::LETTER.TXT'], capture_output=True, text=True)
        check('the files on the stick are as they were, only the gap before them has changed', digest(one, gap) == before and r.stdout == 'my letter' and any(open(one, 'rb').read(1 << 20)[512 << 10:]), r)
        q = IT.table(tgt)[-1]
        with open(tgt, 'rb') as f, open(out + '/header.img', 'wb') as g:
            f.seek(q['start'] * 512)
            g.write(f.read(20 << 20))
        h = S.header(out + '/header.img')
        got = S.read_key(one, h['uuid'])
        check('the key on the stick opens slot 0 of the disk, the code slot 1', h['slots'] == {0: 'stick', 1: 'code'} and got and S.opens(out + '/header.img', got[1]) == 0 and
              S.opens(out + '/header.img', CODE.encode()) == 1, h)

        # ---- with the stick
        t0 = time.time()
        desk = d = start('1-stick', [1])
        ok = check('with the stick PrivOS starts, and nobody has to type anything', d.vm.expect(r'privos login:', 240) and login(d), d.vm.clean()[-800:])
        if not ok:
            d.shot('stuck')
            return
        print('     (%d s)' % (time.time() - t0))
        t = d.run("cat /proc/cmdline; findmnt -no SOURCE /; stat -c 'keys %a %U' /var/lib/privos/keys.json; cat /var/lib/privos/keys.json; systemctl --failed --no-legend --plain; echo; cat /etc/privos/nothing 2>&1 | tail -1")
        check('... the root is the encrypted disk, keyboard and language of the question are the chosen ones', 'rd.keymap=de-latin1 rd.lang=de' in t and '/dev/mapper/privos-root' in t and 'keys 600 root' in t, t)
        check('... no unit has failed', '.service' not in t and '.socket' not in t, t)
        d.put('/tmp/client.py', CLIENT)
        d.start_desktop()
        a = ask(d, {'do': 'state'})[0]
        check('the settings: a stick and the code open the disk; the stick is plugged in', kinds(a) == ['code', 'stick'] and a['ready'] == [0] and a['ways'][0]['here'] and a['ways'][0]['name'] and
              time.time() - a['ways'][0]['made'] < 7200 and a['pulled'] == 'nothing', a)
        d.user('quickshell -p /usr/share/privos/shell ipc --any-display call -- settings open privacy 2>&1; sleep 5')
        d.grim('settings')
        d.run("su user -c \"python3 -I /tmp/client.py '{\\\"do\\\": \\\"state\\\"}' event\" > /tmp/event 2>&1 &", show=False)
        time.sleep(3)
        d.vm.monitor('device_add ' + IT.plug(2))
        time.sleep(6)
        t = d.run('cat /tmp/event | tail -1 | cut -c1-2500', show=False)
        check('a second stick is plugged in: the settings are told by themselves', '"event": true' in t and t.count('"path"') == 2 and '"why": "empty"' in t, t)
        a = ask(d, {'do': 'state'})[0]
        new = next((x for x in a.get('sticks', []) if x['why'] == 'empty'), {})
        a = ask(d, {'do': 'make', 'path': new.get('path'), 'seq': new.get('seq'), 'kind': 'stick', 'erase': True, 'password': 'wrong'}, {'do': 'make', 'path': new.get('path'), 'seq': new.get('seq'), 'kind': 'stick', 'erase': True, 'password': PW})
        check('it becomes a key, too, with root\'s password', a[0].get('error') == 'bad-password' and kinds(a[-1]) == ['code', 'stick', 'stick'] and sorted(a[-1]['ready']) == [0, 2], a)
        t = d.run('mkdir -p /tmp/m; mount %s1 /tmp/m && echo hello > /tmp/m/x.txt && umount /tmp/m && mount %s1 /tmp/m && cat /tmp/m/x.txt; umount /tmp/m; lsblk -no FSTYPE,LABEL %s1' % ((new.get('path'),) * 3))
        check('... and is a stick for files', 'hello' in t and 'vfat' in t and 'STICK' in t, t)
        a = ask(d, {'do': 'pulled', 'what': 'lock', 'password': PW})[0]
        time.sleep(2)
        t = d.run('for x in /sys/block/sd*; do udevadm info -q property -n ${x##*/} | grep -c PRIVOS_KEY=1; done | tr "\\n" " "')
        check('when a key stick is pulled out: lock the screen. Both are marked', a.get('pulled') == 'lock' and re.search(r'^1 1\b', t, re.M), (a, t))

        def locked():
            return 'true' in d.user('quickshell -p /usr/share/privos/shell ipc --any-display call -- lock isLocked 2>&1', show=False)
        d.vm.monitor('device_del usbk1')
        time.sleep(4)
        t = d.run('journalctl -b -q -o cat -u privos-keystick-gone | tail -3')
        check('one of the two is pulled out: nothing happens', not locked() and 'another key stick is still plugged in' in t, t)
        d.vm.monitor('device_del usbk2')
        time.sleep(5)
        t = d.run('journalctl -b -q -o cat -u privos-keystick-gone | tail -3')
        check('the other one as well: the screen is locked', locked() and 'locking the screen' in t, t)
        d.shot('locked')
        d.vm.monitor('device_add ' + IT.plug(1))
        time.sleep(4)
        a = ask(d, {'do': 'pulled', 'what': 'off', 'password': PW})[0]
        time.sleep(2)
        d.vm.monitor('device_del usbk1')
        t0 = time.time()
        while d.vm.p.poll() is None and time.time() - t0 < 90:
            d.vm._read(1)
        check('or: switch off', a.get('pulled') == 'off' and d.vm.p.poll() is not None, (a, d.vm.clean()[-300:]))
        print('     (off after %d s)' % (time.time() - t0))
        d.close()
        desk = None

        # ---- without it
        check('(the question is put on the serial line)', console(True))
        desk = d = start('2-none')
        check('without the stick it asks, in the language of the installation', d.vm.expect('Suche den Schlüssel-Stick', 240) and d.vm.expect(r'Kein Stick\? Tippe den Notfall-Code', 20), d.vm.clean()[-600:])
        d.vm.buf = ''
        d.vm.send(CODE[:-1] + 'v\r')
        check('... a wrong code opens nothing', d.vm.expect('Damit geht die Festplatte nicht auf', 60), d.vm.clean()[-600:])
        d.vm.buf = ''
        d.vm.monitor('device_add ' + IT.plug(1))
        if not check('... the stick is plugged in now: it goes on', d.vm.expect('PrivOS startet', 60) and d.vm.expect(r'privos login:', 200) and login(d), d.vm.clean()[-800:]):
            return
        d.put('/tmp/client.py', CLIENT)
        d.vm.monitor('device_add ' + IT.plug(2))
        time.sleep(4)
        a = ask(d, {'do': 'state'})[0]
        mine = next((x for x in a.get('sticks', []) if x['slot'] == 2), {})
        a = ask(d, {'do': 'make', 'path': mine.get('path'), 'seq': mine.get('seq'), 'kind': 'both', 'phrase': PHRASE, 'password': PW}, {'do': 'pulled', 'what': 'nothing'})[0]
        check('the second stick gets a passphrase', kinds(a) == ['both', 'code', 'stick'], a)
        d.vm.monitor('device_del usbk1')
        time.sleep(3)
        a = ask(d, {'do': 'remove', 'slot': 0, 'password': PW}, {'do': 'remove', 'slot': 0, 'have': PHRASE})
        check('the first stick is lost and does not open the disk any more; that takes the other stick and its passphrase', a[0].get('error') == 'need' and kinds(a[-1]) == ['both', 'code'], a)
        a = ask(d, {'do': 'code', 'password': PW}, {'do': 'code-keep', 'have': PHRASE})
        fresh = a[0].get('code', '')
        check('a new emergency code', S.clean_code(fresh) == fresh and fresh != CODE and kinds(a[-1]) == ['both', 'code'], a)
        d.run('sync', show=False)
        d.close()
        desk = None

        # ---- the stick and the passphrase, typed on a German USB keyboard
        console(False)
        desk = d = start('3-both', [2], ['-device', 'usb-kbd,bus=xhci.0'])
        from PIL import Image
        last, t0 = b'', time.time()
        while time.time() - t0 < 200:                       # (the picture stands still, and there is writing on it)
            time.sleep(3)
            p = Image.open(d.shot('question')).convert('L')
            now = p.tobytes()
            if now == last and 50 < sum(v > 100 for v in now[::7]) < len(now) // 70:
                break
            last = now
        d.vm.type(PHRASE + '\n', layout='de')
        if not check('stick and passphrase, on a German USB keyboard, with umlauts', d.vm.expect(r'privos login:', 200) and login(d), d.vm.clean()[-600:]):
            d.shot('stuck')
            return
        d.close()
        desk = None

        # ---- a key that was taken away
        console(True)
        desk = d = start('4-old', [1])
        check('the lost stick is found: it says that it does not open the disk any more', d.vm.expect('Dieser Stick öffnet die Festplatte nicht mehr', 240), d.vm.clean()[-600:])
        d.vm.buf = ''
        d.vm.send(CODE + '\r')
        check('... nor does the old code', d.vm.expect('Damit geht die Festplatte nicht auf', 60), d.vm.clean()[-600:])
        d.vm.buf = ''
        d.vm.send(fresh.replace('-', '').upper() + '\r')
        check('... the new one does', d.vm.expect('PrivOS startet', 60) and d.vm.expect(r'privos login:', 200), d.vm.clean()[-600:])
        d.close()
        desk = None
        check('no code and no passphrase can be read on the disk or on the sticks', not any(IT.raw_count(f, x.encode()) for f in (tgt, one, two) for x in (CODE, fresh, PHRASE)))
    finally:
        if desk:
            desk.close()
        for f in (live, tgt):
            if os.path.exists(f) and not os.environ.get('IT_KEEP'):
                os.unlink(f)


def main():
    args = sys.argv[1:]
    if '--host' in args:
        host()
    elif len(args) < 2 or args[0].startswith('-'):
        print(__doc__)
        return 2
    else:
        in_vm(args[0], os.path.abspath(args[1]))
    print('keysticktest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED: %s' % (len(bad), '; '.join(bad))))
    return min(len(bad), 100)


if __name__ == '__main__':
    sys.exit(main())
