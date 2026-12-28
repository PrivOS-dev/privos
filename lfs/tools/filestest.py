#!/usr/bin/env python3
"""Test of the helper of the Files window (branding/files, `privos-files backend`) and of the vault library it uses.

    python3 -u -I tools/filestest.py                 host tests: no VM, no root, no network; a throw-away home folder in /tmp, made-up files only

What is attacked: the JSON protocol (broken lines, unknown commands, huge lines, a window that goes away), both areas (list, make, rename,
remove, odd and hostile names and paths, names that are not UTF-8), the vault (make, unlock, wrong password, the recovery key, a second
helper on the same vault, files only readable through the helper, nothing plain on disk), copy and move in every direction with
read-back checks (open -> vault, vault -> open, inside the vault, inside the open area, folders, many small files, big files, links,
pipes, conflicts, a folder into itself), cancelling, the protected folder of the vault, previews (text, binary, picture; the plain
copy in memory exists only while the vault is unlocked), search, devices (a fake lsblk), opening with a program (a fake gio), and that the
password and the contents never appear in an error text, in stderr, or on disk. Exit status 1 when a check failed.
Nothing here touches the real home folder, the real vault or the network. Every path that is ever deleted lies inside the throw-away folder
(the checks that "the root and the home folder cannot be removed" run in this process against an area that only records what it is asked to
remove, never against a real one)."""
import io, json, os, queue, re, shutil, signal, stat, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
FILES = os.path.join(LFS, 'branding', 'files')
LAUNCH = os.path.join(FILES, 'bin', 'privos-files')
PVAULT = os.path.join(FILES, 'bin', 'pvault')
SHELL_CMD = os.path.join(LFS, 'branding', 'bin', 'privos-shell')
sys.dont_write_bytecode = True
sys.path.insert(0, FILES)

problems = []
passed = [0]
PASSWORD = 'correct horse battery staple 42'
SECRET = 'TOP-SECRET-MARKER-9f3a1c'          # content that must never be found on disk outside the vault


PY = os.environ.get('FILESTEST_PY') or sys.executable      # FILESTEST_PY=/path/to/a/python: run the helper with the image's own Python


def check(what, ok, extra=''):
    print(('ok   ' if ok else 'FAIL ') + what + ((' -- ' + str(extra)) if (extra and not ok) else ''), flush=True)
    if not ok:
        problems.append(what)
    else:
        passed[0] += 1
    return ok


class Helper:
    """one `privos-files backend` process"""

    def __init__(self, home, runtime, env=None, path=None):
        e = {'HOME': home, 'XDG_RUNTIME_DIR': runtime, 'PATH': path if path is not None else os.environ.get('PATH', '/usr/bin:/bin'),
             'LANG': 'C.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1'}
        e.update(env or {})
        self.p = subprocess.Popen([PY, '-I', '-B', LAUNCH, 'backend'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=e)
        self.q = queue.Queue()
        self.events, self.err, self.seq = [], [], 0
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=lambda: [self.err.append(l) for l in self.p.stderr], daemon=True).start()
        self.ready = self.wait_event('ready')

    def _read(self):
        for line in self.p.stdout:
            try:
                self.q.put(json.loads(line))
            except ValueError:
                self.q.put({'garbage': line})
        self.q.put(None)

    def wait_event(self, name, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            try:
                o = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            if o is None:
                return None
            if o.get('event') == name:
                return o
            self.events.append(o)
        return None

    def send(self, obj):
        self.p.stdin.write((json.dumps(obj) + '\n').encode('utf-8'))
        self.p.stdin.flush()

    def raw(self, data: bytes):
        self.p.stdin.write(data)
        self.p.stdin.flush()

    def call(self, cmd, timeout=90, **kw):
        """-> (ok, data-or-error-object); events that arrive meanwhile are kept in self.events"""
        self.seq += 1
        rid = self.seq
        self.send(dict(kw, id=rid, cmd=cmd))
        return self.wait_reply(rid, timeout)

    def wait_reply(self, rid, timeout=90):
        end = time.time() + timeout
        while time.time() < end:
            try:
                o = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            if o is None:
                return False, {'code': 'exited', 'error': 'the helper ended'}
            if o.get('id') == rid:
                return (True, o.get('data')) if o.get('ok') else (False, o)
            self.events.append(o)
        return False, {'code': 'timeout', 'error': 'no reply'}

    def wait_exit(self, timeout=15):
        try:
            return self.p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            return None

    def close(self):
        if self.p.poll() is None:
            try:
                self.p.stdin.close()
            except OSError:
                pass
            if self.wait_exit(10) is None:
                self.p.kill()
                self.p.wait()

    def code(self, cmd, **kw):
        ok, d = self.call(cmd, **kw)
        return None if ok else d.get('code')


def rd(path, mode='rb'):
    with open(path, mode) as f:
        return f.read()


def wr(path, data, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    if mode is not None:
        os.chmod(path, mode)


def tree(root):
    """{relative path: bytes or None for a folder} of a plain folder"""
    out = {}
    for d, dirs, files in os.walk(root):
        for n in dirs:
            out[os.path.relpath(os.path.join(d, n), root)] = None
        for n in files:
            p = os.path.join(d, n)
            out[os.path.relpath(p, root)] = ('link', os.readlink(p)) if os.path.islink(p) else rd(p) if stat.S_ISREG(os.lstat(p).st_mode) else ('special',)
    return out


def names(data):
    return sorted(e['name'] for e in data['entries'])


class Ctx:
    """what the groups of checks share"""


def t_protocol(c):
    h, home = c.h, c.home
    check('the helper says ready', bool(h.ready) and h.ready.get('protocol') == 1, h.ready)
    ok, d = h.call('hello')
    check('hello: protocol, home, library, no vault yet', ok and d['protocol'] == 1 and d['home'] == home and d['library'] and d['vault']['state'] == 'none', d)
    h.raw(b'this is not json\n')
    h.raw(b'[1, 2]\n')
    h.raw(b'\n')
    ok, d = h.call('no_such_command')
    check('a broken line, a non-object and an empty line do not hurt; an unknown command is refused', (not ok) and d['code'] == 'invalid', d)
    check('the broken lines were answered with error events, the process lives', sum(1 for e in h.events if e.get('event') == 'error') == 2 and h.p.poll() is None, h.events)
    h.send({'id': 900, 'cmd': '__class__'})
    h.send({'id': 901, 'cmd': 'cmd_hello'})
    h.send({'id': 902})
    r = [h.wait_reply(i, 10) for i in (900, 901, 902)]
    check('private names and a missing command are refused', all((not ok) and d['code'] == 'invalid' for ok, d in r), r)
    h.raw(b'{"id": 5, "cmd": "hello", "pad": "' + b'x' * (9 << 20) + b'"}\n')
    ok, d = h.call('hello')
    check('a line over the limit is dropped (an error event), the next request works', ok and any(e.get('error') == 'line too long' for e in h.events), h.events[-3:])
    ok, d = h.call('places')
    check('places: home and the standard folders that exist', ok and d['home'] == home and sorted(f['id'] for f in d['folders']) == ['documents', 'downloads', 'pictures'], d)
    wr(os.path.join(home, '.config', 'user-dirs.dirs'), 'XDG_DOCUMENTS_DIR="$HOME/Papers"\nXDG_MUSIC_DIR="$HOME"\n')
    os.makedirs(os.path.join(home, 'Papers'))
    ok, d = h.call('places')
    check('places: user-dirs.dirs is read; a folder that is the home folder itself is ignored',
          ok and {f['id']: f['path'] for f in d['folders']}.get('documents') == os.path.join(home, 'Papers') and 'music' not in {f['id'] for f in d['folders']}, d)


def t_open_area(c):
    h, home, docs = c.h, c.home, c.docs
    wr(os.path.join(docs, 'a.txt'), 'hello\n', 0o640)
    wr(os.path.join(docs, 'sub', 'deep', 'b.bin'), os.urandom(3000))
    os.mkfifo(os.path.join(docs, 'pipe'))
    os.symlink('a.txt', os.path.join(docs, 'link-to-a'))
    os.symlink('sub', os.path.join(docs, 'link-to-sub'))
    os.symlink('nowhere', os.path.join(docs, 'broken'))
    ok, d = h.call('list', area='open', path=docs)
    e = {x['name']: x for x in d['entries']} if ok else {}
    check('list: files, folders, links and pipes are told apart',
          ok and e['a.txt']['kind'] == 'file' and e['a.txt']['size'] == 6 and e['sub']['kind'] == 'dir' and e['pipe']['kind'] == 'special'
          and e['link-to-a']['link'] and e['link-to-sub']['kind'] == 'dir' and e['link-to-sub']['link'] and e['broken']['link']
          and e['a.txt']['mode'] == 0o640 and abs(e['a.txt']['mtime'] - os.stat(os.path.join(docs, 'a.txt')).st_mtime) < 1 and 'mtime_ns' not in e['a.txt'], d)
    check('list: errors are codes', h.code('list', area='open', path=os.path.join(docs, 'nope')) == 'notfound'
          and h.code('list', area='open', path=os.path.join(docs, 'a.txt')) == 'notdir'
          and h.code('list', area='open', path='Documents') == 'invalid'
          and h.code('list', area='open', path='/etc\0/x') == 'invalid'
          and h.code('list', area='nowhere', path='/') == 'invalid'
          and h.code('list', area='open') == 'invalid')
    ok, d = h.call('list', area='open', path=docs + '/sub/../sub//deep/')
    check('list: the path is tidied (.., //, trailing slash)', ok and d['path'] == docs + '/sub/deep' and names(d) == ['b.bin'], d)
    ok, d = h.call('list', area='open', path='//' + home.lstrip('/'))
    check('list: a double slash at the start is the same folder', ok and d['path'] == home, d)
    ok, d = h.call('stat', area='open', path=docs + '/a.txt')
    check('stat', ok and d['entry']['name'] == 'a.txt' and d['entry']['size'] == 6, d)

    bad = os.path.join(docs, b'caf\xe9-\xff.txt'.decode('utf-8', 'surrogateescape'))
    with open(os.fsencode(bad), 'wb') as f:
        f.write(b'latin1 name')
    ok, d = h.call('list', area='open', path=docs)
    be = [x for x in d['entries'] if x.get('bad')] if ok else []
    check('a name that is not UTF-8 is listed and marked', len(be) == 1, d)
    if be:
        ok1, d1 = h.call('rename', area='open', path=docs + '/' + be[0]['name'], name='latin1.txt')
        check('... and can be renamed with the name the helper gave', ok1 and os.path.exists(docs + '/latin1.txt'), d1)

    check('mkdir: new folder', h.call('mkdir', area='open', path=docs, name='New folder')[0] and os.path.isdir(docs + '/New folder'))
    check('mkdir: a name that is taken is refused', h.code('mkdir', area='open', path=docs, name='New folder') == 'exists')
    check('mkdir: bad names are refused', all(h.code('mkdir', area='open', path=docs, name=n) == 'invalid' for n in ('', '.', '..', 'a/b', 'x\0y', 'z' * 256)))
    check('mkdir: 255 bytes is fine, 255 two-byte letters are not', h.call('mkdir', area='open', path=docs, name='y' * 255)[0]
          and h.code('mkdir', area='open', path=docs, name='é' * 255) == 'invalid')
    check('rename', h.call('rename', area='open', path=docs + '/New folder', name='Renamed')[0] and os.path.isdir(docs + '/Renamed'))
    check('rename: onto an existing name is refused, nothing replaced', h.code('rename', area='open', path=docs + '/Renamed', name='a.txt') == 'exists' and rd(docs + '/a.txt') == b'hello\n')
    check('rename: a name with a slash is refused', h.code('rename', area='open', path=docs + '/Renamed', name='../x') == 'invalid')
    ok, d = h.call('delete', area='open', paths=[docs + '/Renamed', docs + '/nope', docs + '/' + 'y' * 255])
    check('delete: several; one that is not there is an error entry, the rest still goes', ok and d['removed'] == 2 and len(d['errors']) == 1 and d['errors'][0]['code'] == 'notfound', d)
    os.makedirs(os.path.join(c.T, 'outside', 'target'))
    wr(os.path.join(c.T, 'outside', 'target', 'precious'), 'keep me')
    os.symlink(os.path.join(c.T, 'outside', 'target'), os.path.join(docs, 'link-out'))
    ok, d = h.call('delete', area='open', paths=[docs + '/link-out'])
    check('delete: a link to a folder removes the link, never what it points to', ok and d['removed'] == 1 and rd(os.path.join(c.T, 'outside', 'target', 'precious')) == b'keep me' and not os.path.lexists(docs + '/link-out'), d)
    ok, d = h.call('delete', area='open', paths=[home, docs + '/..'])
    check('delete: the home folder (here the throw-away one) is refused, also written as "x/.."', ok and d['removed'] == 0 and len(d['errors']) == 2 and os.path.isdir(docs), d)

    # the root can never be removed: checked in this process against an area that only records what it is asked to remove
    from privos_files import areas, backend as B
    class Recorder(areas.OpenArea):
        def __init__(self):
            self.asked = []
        def remove(self, path):
            self.asked.append(path)
        def rename(self, src, dst):
            self.asked.append(('rename', src, dst))
    old_home = os.environ.get('HOME')
    os.environ['HOME'] = home
    try:
        be = B.Backend(io.StringIO())
        be.open_area = rec = Recorder()
        res = be.cmd_delete({'area': 'open', 'paths': ['/', '//', '/.', home, home + '/Documents/..']})
        try:
            be.cmd_rename({'area': 'open', 'path': '/', 'name': 'x'})
            renamed = True
        except areas.FilesError as e:
            renamed = e.code != 'invalid'
    finally:
        os.environ['HOME'] = old_home
    check('delete: the root and the home folder are refused before anything is asked of the file system', rec.asked == [] and res['removed'] == 0 and len(res['errors']) == 5 and not renamed, (rec.asked, res))


def t_open_to_open(c):
    h, docs = c.h, c.docs
    dest = os.path.join(c.home, 'Downloads')
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': docs + '/a.txt'}, {'area': 'open', 'path': docs + '/sub'}], dest={'area': 'open', 'path': dest}, move=False)
    check('copy open -> open: a file and a folder', ok and d['files'] == 2 and d['dirs'] == 2 and not d['errors'] and rd(dest + '/a.txt') == b'hello\n'
          and rd(dest + '/sub/deep/b.bin') == rd(docs + '/sub/deep/b.bin'), d)
    check('... mode and time are kept', stat.S_IMODE(os.stat(dest + '/a.txt').st_mode) == 0o640 and os.stat(dest + '/a.txt').st_mtime_ns == os.stat(docs + '/a.txt').st_mtime_ns)
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': docs + '/a.txt'}], dest={'area': 'open', 'path': dest}, move=False)
    check('copy again: nothing is replaced, the new one is "a (2).txt"', ok and d['names'] == ['a (2).txt'] and rd(dest + '/a (2).txt') == b'hello\n', d)
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': docs + '/sub'}], dest={'area': 'open', 'path': dest}, move=False)
    check('a folder of a taken name becomes "sub (2)"', ok and d['names'] == ['sub (2)'] and os.path.isdir(dest + '/sub (2)/deep'), d)
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': docs}], dest={'area': 'open', 'path': docs + '/sub'}, move=False)
    check('a folder into itself is refused (an error entry, nothing made)', ok and d['errors'] and d['errors'][0]['code'] == 'invalid' and not os.path.exists(docs + '/sub/Documents'), d)
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': docs + '/pipe'}, {'area': 'open', 'path': docs + '/link-to-a'}, {'area': 'open', 'path': docs + '/link-to-sub'}],
                   dest={'area': 'open', 'path': dest}, move=False)
    check('a pipe is skipped (not opened: that would hang); links are copied as links', ok and len(d['skipped']) == 1 and os.path.islink(dest + '/link-to-a')
          and os.readlink(dest + '/link-to-a') == 'a.txt' and os.path.islink(dest + '/link-to-sub') and not os.path.exists(dest + '/pipe'), d)
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': dest + '/sub (2)'}], dest={'area': 'open', 'path': docs}, move=True)
    check('move open -> open: the folder is renamed over, no copy', ok and os.path.isdir(docs + '/sub (2)/deep') and not os.path.exists(dest + '/sub (2)'), d)
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': docs + '/sub (2)'}], dest={'area': 'open', 'path': docs}, move=True)
    check('move into the folder it is in: nothing happens', ok and not d['errors'] and os.path.isdir(docs + '/sub (2)'), d)
    check('no temporary file is left in the open area', not [n for r_, _, fs in os.walk(c.home) for n in fs if n.endswith('.part')])
    check('a source that is not there is an error', h.code('transfer', items=[{'area': 'open', 'path': docs + '/gone'}], dest={'area': 'open', 'path': dest}, move=False) == 'notfound')
    check('a destination that is not a folder is refused', h.code('transfer', items=[{'area': 'open', 'path': docs + '/a.txt'}], dest={'area': 'open', 'path': docs + '/a.txt'}, move=False) == 'notdir')
    check('nothing to copy / malformed items', h.code('transfer', items=[], dest={'area': 'open', 'path': dest}) == 'invalid'
          and h.code('transfer', items=[{'area': 'open'}], dest={'area': 'open', 'path': dest}) == 'invalid')


def t_vault_make(c):
    h, docs = c.h, c.docs
    check('the vault is locked: every vault command says so', all(h.code(cmd, area='vault', path='/', **k) == 'locked' for cmd, k in
          (('list', {}), ('stat', {}), ('preview', {}), ('mkdir', {'name': 'x'}), ('search', {'query': 'x'}))))
    check('unlock without a vault: novault', h.code('unlock', password=PASSWORD) == 'novault')
    check('unlock without a password: invalid', h.code('unlock') == 'invalid')
    check('create: a short password is refused, nothing is made', h.code('create', password='short') == 'short' and not os.path.exists(c.vault_dir))
    t0 = time.time()
    ok, d = h.call('create', password=PASSWORD, recovery=True)
    c.key = d.get('recovery_key') if ok else None
    check('create: the vault is made and open, the recovery key comes back once', ok and isinstance(c.key, str) and len(c.key) >= 40, d if not ok else len(str(c.key)))
    print('     (creating took %.1f s)' % (time.time() - t0))
    check('the vault folder is private', os.path.isdir(c.vault_dir) and stat.S_IMODE(os.stat(c.vault_dir).st_mode) & 0o077 == 0)
    check('create again: refused', h.code('create', password=PASSWORD) == 'exists')
    ok, d = h.call('hello')
    check('hello now says the vault is open', ok and d['vault']['state'] == 'open')
    ok, d = h.call('list', area='vault', path='/')
    check('the new vault is empty', ok and d['entries'] == [], d)
    check('mkdir in the vault', h.call('mkdir', area='vault', path='/', name='Letters')[0] and h.call('mkdir', area='vault', path='/', name='Photos')[0])
    check('mkdir twice: exists', h.code('mkdir', area='vault', path='/', name='Letters') == 'exists')
    check('vault paths are tidied and cannot climb out', h.call('list', area='vault', path='/Letters/../Photos/')[1]['path'] == '/Photos'
          and h.call('list', area='vault', path='/../../..')[1]['path'] == '/')


def t_vault_transfers(c):
    h, docs, home = c.h, c.docs, c.home
    c.big = big = os.urandom(5 * 1024 * 1024 + 123)
    wr(os.path.join(docs, 'secret.txt'), 'plan: ' + SECRET + '\n', 0o600)
    wr(os.path.join(docs, 'big.bin'), big, 0o644)
    wr(os.path.join(docs, 'ünï cödé', 'dëep', 'naïve file.txt'), 'unicode ' + SECRET)
    for i in range(120):
        wr(os.path.join(docs, 'many', 'f%03d.txt' % i), ('file %d ' % i) + SECRET)
    before = tree(docs)
    t0 = time.time()
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': docs + '/secret.txt'}, {'area': 'open', 'path': docs + '/big.bin'},
                                      {'area': 'open', 'path': docs + '/ünï cödé'}, {'area': 'open', 'path': docs + '/many'}],
                   dest={'area': 'vault', 'path': '/Letters'}, move=False)
    check('copy open -> vault: files, a big file, unicode names, 120 small files', ok and not d['errors'] and not d['skipped'] and d['files'] == 1 + 1 + 1 + 120, d)
    print('     (took %.1f s)' % (time.time() - t0))
    check('... the originals are untouched', tree(docs) == before)
    ok, d = h.call('list', area='vault', path='/Letters')
    check('... and the vault lists them', ok and names(d) == ['big.bin', 'many', 'secret.txt', 'ünï cödé'], d)
    ok, d = h.call('list', area='vault', path='/Letters/many')
    check('... all 120 small files are in the vault', ok and len(d['entries']) == 120, d if not ok else len(d['entries']))
    check('progress events came while it ran', any(e.get('event') == 'progress' and e.get('total_files') == 123 for e in h.events), h.events[-2:])
    ok, d = h.call('stat', area='vault', path='/Letters/secret.txt')
    check('vault entries keep mode and size', ok and d['entry']['mode'] == 0o600 and d['entry']['size'] == len(rd(docs + '/secret.txt')), d)

    leaks = []
    for r_, ds, fs in os.walk(c.vault_dir):
        for n in fs:
            data = rd(os.path.join(r_, n))
            if SECRET.encode() in data or b'secret.txt' in data or 'naïve'.encode() in data or PASSWORD.encode() in data:
                leaks.append(os.path.join(r_, n))
        for n in ds + fs:
            if any(w in n for w in ('secret', 'Letters', 'Photos', 'big', 'many')):
                leaks.append(n)
    check('on disk the vault holds no name, no content and no password in plain form', not leaks, leaks[:3])

    out = os.path.join(home, 'Pictures')
    ok, d = h.call('transfer', items=[{'area': 'vault', 'path': '/Letters/big.bin'}, {'area': 'vault', 'path': '/Letters/ünï cödé'}, {'area': 'vault', 'path': '/Letters/many'}],
                   dest={'area': 'open', 'path': out}, move=False)
    got = tree(out)
    check('copy vault -> open: the same bytes come out', ok and not d['errors'] and got['big.bin'] == big and got['ünï cödé/dëep/naïve file.txt'] == before['ünï cödé/dëep/naïve file.txt']
          and all(got['many/f%03d.txt' % i] == before['many/f%03d.txt' % i] for i in range(120)), d)
    check('... and the file has the time it had', os.stat(out + '/big.bin').st_mtime_ns == os.stat(docs + '/big.bin').st_mtime_ns)

    ok, d = h.call('transfer', items=[{'area': 'vault', 'path': '/Letters/secret.txt'}], dest={'area': 'vault', 'path': '/Photos'}, move=False)
    check('copy inside the vault', ok and d['files'] == 1 and not d['errors'], d)
    ok, d = h.call('transfer', items=[{'area': 'vault', 'path': '/Letters/secret.txt'}], dest={'area': 'vault', 'path': '/Photos'}, move=False)
    check('... a taken name gets "(2)" in the vault, too', ok and d['names'] == ['secret (2).txt'], d)
    ok, d = h.call('transfer', items=[{'area': 'vault', 'path': '/Letters/ünï cödé'}], dest={'area': 'vault', 'path': '/Photos'}, move=True)
    check('move inside the vault is a rename', ok and not d['errors'] and h.call('list', area='vault', path='/Photos/ünï cödé/dëep')[0] and h.code('stat', area='vault', path='/Letters/ünï cödé') == 'notfound', d)
    check('a vault folder into itself is refused', h.call('transfer', items=[{'area': 'vault', 'path': '/Photos'}], dest={'area': 'vault', 'path': '/Photos/ünï cödé'}, move=False)[1]['errors'][0]['code'] == 'invalid')
    check('rename in the vault', h.call('rename', area='vault', path='/Photos/secret (2).txt', name='other.txt')[0] and h.call('stat', area='vault', path='/Photos/other.txt')[0])
    check('rename onto a taken name in the vault is refused', h.code('rename', area='vault', path='/Photos/other.txt', name='secret.txt') == 'exists')
    ok, d = h.call('delete', area='vault', paths=['/Photos/other.txt', '/Photos/ünï cödé'])
    check('delete in the vault: a file and a folder with content', ok and d['removed'] == 2 and not d['errors'], d)
    check('the root of the vault cannot be deleted', h.call('delete', area='vault', paths=['/'])[1]['errors'][0]['code'] == 'invalid')

    wr(os.path.join(docs, 'mv', 'x.txt'), 'moving ' + SECRET)
    wr(os.path.join(docs, 'mv', 'inner', 'y.txt'), 'moving too')
    os.symlink('x.txt', os.path.join(docs, 'mv', 'ln'))
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': docs + '/mv'}], dest={'area': 'vault', 'path': '/Photos'}, move=True)
    check('move open -> vault: a link cannot go in, it is reported', ok and len(d['skipped']) == 1 and d['files'] == 2, d)
    check('... the copied files are gone from the open area, the link and its folder stay (not everything moved)',
          not os.path.exists(docs + '/mv/x.txt') and not os.path.exists(docs + '/mv/inner/y.txt') and os.path.islink(docs + '/mv/ln'))
    check('... and what moved is in the vault, complete', h.call('list', area='vault', path='/Photos/mv/inner')[1]['entries'][0]['name'] == 'y.txt')
    wr(os.path.join(docs, 'mv2', 'z.txt'), 'all of it')
    ok, d = h.call('transfer', items=[{'area': 'open', 'path': docs + '/mv2'}], dest={'area': 'vault', 'path': '/Photos'}, move=True)
    check('move open -> vault: a complete folder leaves nothing behind', ok and not d['errors'] and not os.path.exists(docs + '/mv2'), d)
    ok, d = h.call('transfer', items=[{'area': 'vault', 'path': '/Photos/mv2'}], dest={'area': 'open', 'path': out}, move=True)
    check('move vault -> open: the folder comes out, the vault one is gone', ok and rd(out + '/mv2/z.txt') == b'all of it' and h.code('stat', area='vault', path='/Photos/mv2') == 'notfound', d)


def t_cancel(c):
    from privos_files import areas, transfer
    T = c.T

    class Slow(areas.OpenArea):
        def open_read(self, path, follow=False):
            f = super().open_read(path, follow)

            class R:
                def read(s, n=-1):
                    time.sleep(0.01)
                    return f.read(65536)
                def __enter__(s):
                    return s
                def __exit__(s, *a):
                    f.close()
            return R()

    srcdir, dstdir = os.path.join(T, 'cancel-src'), os.path.join(T, 'cancel-dst')
    wr(srcdir + '/one.bin', os.urandom(4 << 20))
    wr(srcdir + '/two.bin', b'2' * 1000)
    os.makedirs(dstdir)
    slow = Slow()
    job = transfer.Job(1, lambda o: o.get('bytes', 0) > 300000 and job.cancel.set())
    rep = transfer.run(job, [(slow, srcdir + '/one.bin'), (slow, srcdir + '/two.bin')], areas.OpenArea(), dstdir, False)
    check('cancel: the job ends, says so, leaves no half file and no temporary file', rep['cancelled'] and os.listdir(dstdir) == [] and os.path.exists(srcdir + '/one.bin'), (rep, os.listdir(dstdir)))
    job = transfer.Job(2, lambda o: None)
    job.cancel.set()
    rep = transfer.run(job, [(areas.OpenArea(), srcdir + '/two.bin')], areas.OpenArea(), dstdir, True)
    check('cancel before anything: nothing is copied and the original stays', rep['cancelled'] and os.listdir(dstdir) == [] and os.path.exists(srcdir + '/two.bin'))
    ok, d = c.h.call('cancel', target=424242)
    check('cancel: an unknown job is "not found", not an error', ok and d['found'] is False, d)


PNG = bytes.fromhex('89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63f8cfc0f01f0005000201a5f645400000000049454e44ae426082')


def t_preview_search(c):
    h, docs, runtime = c.h, c.docs, c.runtime
    wr(docs + '/note.txt', 'line one\nlíne two\n')
    wr(docs + '/long.txt', 'x' * 200000)
    wr(docs + '/data.bin', b'\x00\x01\x02' * 3000)
    wr(docs + '/latin.txt', b'caf\xe9 ' * 20000)
    wr(docs + '/pic.png', PNG)
    ok, d = h.call('preview', area='open', path=docs + '/note.txt')
    check('preview: text', ok and d['kind'] == 'text' and d['text'] == 'line one\nlíne two\n' and not d['truncated'], d)
    ok, d = h.call('preview', area='open', path=docs + '/long.txt')
    check('preview: a long text is cut', ok and d['kind'] == 'text' and len(d['text']) == 65536 and d['truncated'], d if not ok else len(d['text']))
    check('preview: a binary file is not shown as text', h.call('preview', area='open', path=docs + '/data.bin')[1]['kind'] == 'binary')
    check('preview: bytes that are not UTF-8 are not shown as text', h.call('preview', area='open', path=docs + '/latin.txt')[1]['kind'] == 'binary')
    ok, d = h.call('preview', area='open', path=docs + '/pic.png')
    check('preview: a picture in the open area is shown where it is', ok and d['kind'] == 'image' and d['path'] == docs + '/pic.png', d)
    check('preview: a folder has none', h.call('preview', area='open', path=docs)[1]['kind'] == 'none')
    ok, d = h.call('preview', area='open', path=docs + '/pipe', timeout=15)
    check('preview: a pipe is never opened for reading (that would hang)', ok and d['kind'] == 'none' or (not ok and d.get('code') != 'timeout'), d)
    h.call('transfer', items=[{'area': 'open', 'path': docs + '/pic.png'}, {'area': 'open', 'path': docs + '/note.txt'}], dest={'area': 'vault', 'path': '/Photos'}, move=False)
    ok, d = h.call('preview', area='vault', path='/Photos/pic.png')
    tmpdir_ = os.path.join(runtime, 'privos-files')
    check('preview: a picture from the vault is a plain copy in the private place in memory', ok and d['kind'] == 'image' and d['path'].startswith(tmpdir_ + '/') and rd(d['path']) == PNG, d)
    c.plain_copy = None
    if ok:
        st = os.stat(d['path'])
        check('... readable only by you, in a folder only you can enter', stat.S_IMODE(st.st_mode) == 0o600 and stat.S_IMODE(os.stat(os.path.dirname(d['path'])).st_mode) == 0o700 and stat.S_IMODE(os.stat(tmpdir_).st_mode) == 0o700)
        c.plain_copy = d['path']
    check('preview: text from the vault comes inline, no file is made', h.call('preview', area='vault', path='/Photos/note.txt')[1]['text'] == 'line one\nlíne two\n')

    ok, d = h.call('search', area='open', path=c.home, query='B.BIN')
    check('search: finds by part of the name, any case, in all folders below', ok and d['results'] and all(r['path'].endswith('b.bin') for r in d['results']), d)
    ok, d = h.call('search', area='vault', path='/', query='F01')
    check('search in the vault', ok and len(d['results']) >= 1 and all('f01' in r['name'] for r in d['results']) and all(r['dir'] for r in d['results']), d if not ok else len(d['results']))
    ok, d = h.call('search', area='vault', path='/', query='f0', limit=5)
    check('search: the limit holds and says it was cut', ok and len(d['results']) == 5 and d['truncated'], d)
    # an app asks for a file (Portal.qml): only what it wants is shown, and new files get names that are free
    pick = docs + '/pick'
    os.makedirs(pick + '/folder/more')
    for n in ('A.PNG', 'b.jpeg', 'c.txt', 'd.TAR.GZ', 'e.py', 'noend', 'f.svg', 'folder/deep.png', 'folder/deep.txt', 'read me.txt', '.hidden.png', 'x[1].odt'):
        wr(pick + '/' + n, 'x')

    def shown(rules, cmd='list', **kw):
        ok, d = h.call(cmd, area='open', path=pick, rules=rules, **kw)
        return sorted(e['name'] for e in d['entries' if cmd == 'list' else 'results']) if ok else d
    check('wanted: by the end of the name, large or small letters', shown([[0, '*.png'], [0, '*.tar.gz']]) == ['.hidden.png', 'A.PNG', 'd.TAR.GZ', 'folder'], shown([[0, '*.png'], [0, '*.tar.gz']]))
    check('wanted: by the kind of file, also all of a sort', shown([[1, 'image/*']]) == ['.hidden.png', 'A.PNG', 'b.jpeg', 'f.svg', 'folder'], shown([[1, 'image/*']]))
    check('wanted: source code and the like are text', {'c.txt', 'e.py', 'read me.txt'} <= set(shown([[1, 'text/plain']])) and 'A.PNG' not in shown([[1, 'text/plain']]), shown([[1, 'text/plain']]))
    check('wanted: an old name for a kind, another way to write a rule', shown([[1, 'image/jpg']]) == ['b.jpeg', 'folder'] and shown([[0, 'x[[]1].*']]) == ['folder', 'x[1].odt'], (shown([[1, 'image/jpg']]), shown([[0, 'x[[]1].*']])))
    check('wanted: only folders, everything, and nonsense', shown([]) == ['folder'] and len(shown([[0, '*']])) == len(shown([[1, 'application/octet-stream']])) == len(shown(None)) == 11 and shown([5, [1], [0, 7], 'x']) == ['folder'],
          (shown([]), shown([[0, '*']]), shown([5])))
    check('wanted: a search finds only that, and folders', shown([[1, 'image/png']], 'search', query='e') == ['.hidden.png', 'deep.png', 'folder', 'more'], shown([[1, 'image/png']], 'search', query='e'))
    ok, d = h.call('fresh', area='open', path=pick, names=['c.txt', 'c.txt', 'new.txt', 'folder', 'd.TAR.GZ'])
    check('new names: the ones that are taken get a number', ok and [os.path.basename(p) for p in d['paths']] == ['c (2).txt', 'c (3).txt', 'new.txt', 'folder (2)', 'd.TAR (2).GZ'], d)
    check('new names: a path is no name', h.code('fresh', area='open', path=pick, names=['../x']) == 'invalid' and h.code('fresh', area='open', path=pick + '/c.txt', names=['x']) == 'notdir')
    shutil.rmtree(pick)
    check('search: an empty query finds nothing', h.call('search', area='open', path=c.home, query='')[1]['results'] == [])


def t_protected_and_lock(c):
    h, home, docs, vault_dir, runtime = c.h, c.home, c.docs, c.vault_dir, c.runtime
    check('the vault folder cannot be deleted, renamed, written into or moved from the open area',
          h.call('delete', area='open', paths=[vault_dir])[1]['errors'][0]['code'] == 'protected'
          and h.call('delete', area='open', paths=[os.path.dirname(vault_dir)])[1]['errors'][0]['code'] == 'protected'
          and h.code('rename', area='open', path=vault_dir, name='x') == 'protected'
          and h.code('mkdir', area='open', path=vault_dir, name='x') == 'protected'
          and h.code('transfer', items=[{'area': 'open', 'path': docs + '/a.txt'}], dest={'area': 'open', 'path': vault_dir}, move=False) == 'protected'
          and h.code('transfer', items=[{'area': 'open', 'path': vault_dir}], dest={'area': 'open', 'path': docs}, move=True) == 'protected')
    check('... it is still whole', os.path.exists(vault_dir + '/pvault.hdr'))

    h2 = Helper(home, runtime)
    check('a second helper cannot open the vault while the first has it: busy', h2.code('unlock', password=PASSWORD) == 'busy')
    check('... but its open area works', h2.call('list', area='open', path=docs)[0])
    h2.close()
    ok, d = h.call('lock')
    code = h.wait_exit(20)
    check('lock: the reply comes and the process ends with 0 (the key is gone with it)', ok and code == 0, (d, code))
    check('lock: the plain copies in memory are gone', c.plain_copy is None or not os.path.exists(c.plain_copy))
    check('lock: the private folder in memory is empty', not os.path.isdir(os.path.join(runtime, 'privos-files')) or not os.listdir(os.path.join(runtime, 'privos-files')))
    h.close()
    c.h = h = Helper(home, runtime)
    ok, d = h.call('hello')
    check('a new helper sees a locked vault', ok and d['vault']['state'] == 'locked', d)
    t0 = time.time()
    check('wrong password: refused with a code', h.code('unlock', password='wrong password here') == 'wrongpassword')
    ok, d = h.call('unlock', password=PASSWORD)
    check('right password: open', ok, d)
    print('     (unlock took %.1f s each)' % ((time.time() - t0) / 2))
    ok, d = h.call('list', area='vault', path='/Letters')
    check('after unlocking, the data is all there', ok and 'big.bin' in names(d), d)
    ok, d = h.call('preview', area='vault', path='/Letters/big.bin')
    check('preview: a big binary file in the vault: no text', ok and d['kind'] == 'binary', d)
    h.call('lock')
    h.wait_exit(20)
    h.close()
    c.h = h = Helper(home, runtime)
    ok, d = h.call('unlock', recovery_key=c.key)
    check('the recovery key opens the vault', ok, d)
    h.call('lock')
    h.wait_exit(20)
    h.close()
    c.h = h = Helper(home, runtime)
    # (the FIRST letter: all its five bits are key bits. The last letter of the text carries two bits that mean nothing, so changing it
    # between A, B, C and D leaves the same key, and a test that did that would fail one run in eight.)
    check('a damaged recovery key is refused', h.code('unlock', recovery_key=('A' if c.key[0] != 'A' else 'B') + c.key[1:]) in ('wrongpassword', 'invalid', 'damaged'))
    check('the same key with other letters is refused as well (a typo in the middle)', h.code('unlock', recovery_key=c.key[:20] + ('A' if c.key[20] != 'A' else 'B') + c.key[21:]) in ('wrongpassword', 'invalid', 'damaged'))
    h.close()


def t_devices_open(c):
    home, docs, runtime, T = c.home, c.docs, c.runtime, c.T
    fake = os.path.join(T, 'fakebin')
    os.makedirs(fake)
    wr(fake + '/lsblk', '#!/bin/sh\ncat <<EOF\n' + json.dumps({'blockdevices': [
        {'name': 'sda', 'label': None, 'size': 500107862016, 'rm': False, 'hotplug': False, 'type': 'disk', 'fstype': None, 'mountpoints': ['/'], 'model': 'SSD', 'children': [
            {'name': 'sda1', 'label': None, 'size': 500000000000, 'rm': False, 'hotplug': False, 'type': 'part', 'fstype': 'ext4', 'mountpoints': ['/']}]},
        {'name': 'sdb', 'label': None, 'size': 16000000000, 'rm': True, 'hotplug': True, 'type': 'disk', 'fstype': None, 'mountpoints': [None], 'model': 'USB Stick', 'children': [
            {'name': 'sdb1', 'label': 'HOLIDAY', 'size': 15999000000, 'rm': True, 'hotplug': True, 'type': 'part', 'fstype': 'vfat', 'mountpoints': ['/run/media/user/HOLIDAY']},
            {'name': 'sdb2', 'label': None, 'size': 1000000, 'rm': True, 'hotplug': True, 'type': 'part', 'fstype': 'ext4', 'mountpoints': [None], 'model': None}]}]}) + '\nEOF\n', 0o755)
    env_path = fake + ':' + os.environ.get('PATH', '')
    h = Helper(home, runtime, path=env_path)
    ok, d = h.call('devices')
    dv = {x['device']: x for x in d['devices']} if ok else {}
    check('devices: removable partitions with a file system; mounted or not; the system disk is left out',
          ok and sorted(dv) == ['sdb1', 'sdb2'] and dv['sdb1']['name'] == 'HOLIDAY' and dv['sdb1']['mounted'] and dv['sdb1']['path'] == '/run/media/user/HOLIDAY'
          and not dv['sdb2']['mounted'] and dv['sdb2']['name'] == 'USB Stick' and dv['sdb1']['size'] == 15999000000, d)
    h.close()
    h = Helper(home, runtime, path='/nonexistent')
    check('devices: no lsblk, no devices, no error', h.call('devices') == (True, {'devices': []}))
    check('open: no gio, a clear error', h.code('open', area='open', path=docs + '/a.txt') == 'noopener')
    h.close()
    log = os.path.join(T, 'gio.log')
    wr(fake + '/gio', '#!/bin/sh\ncase "$1" in\n'
       'info) echo "attributes:"; echo "  standard::content-type: ${GIO_TYPE:-application/x-test}"; exit 0;;\n'
       'mime) if [ -n "$GIO_APP" ]; then echo "Default application for \\"$2\\": $GIO_APP"; else echo "No default applications for \\"$2\\""; fi; exit 0;;\n'
       'esac\necho "$@" >> %s\nif [ -n "$GIO_FAIL" ]; then exit 2; fi\ncat "$2" >> %s.content\nexit 0\n' % (log, log), 0o755)
    h = Helper(home, runtime, path=env_path)
    ok, d = h.call('open', area='open', path=docs + '/a.txt')
    check('open: a file in the open area is handed to gio as it is', ok and d['started'] and not d['plain_copy'] and rd(log, 'r').strip() == 'open ' + docs + '/a.txt', (d, os.path.exists(log)))
    h.call('unlock', password=PASSWORD)
    os.unlink(log)
    os.unlink(log + '.content')
    ok, d = h.call('open', area='vault', path='/Photos/note.txt')
    line = rd(log, 'r').strip() if os.path.exists(log) else ''
    check('open: a vault file is first copied (plain, in memory) with its own name, then handed over', ok and d['plain_copy'] and line.startswith('open ' + runtime + '/privos-files/') and line.endswith('/note.txt')
          and rd(log + '.content') == 'line one\nlíne two\n'.encode(), (d, line))
    check('open: a folder cannot be opened', h.code('open', area='open', path=docs) == 'invalid')
    h.call('lock')
    h.wait_exit(20)
    h.close()
    h = Helper(home, runtime, path=env_path, env={'GIO_FAIL': '1'})
    check('open: gio finds no program: noopener', h.code('open', area='open', path=docs + '/a.txt') == 'noopener')
    h.close()
    # a file of the vault opens in our own programs in a way that leaves nothing about it on the disk; every other program is said to be one
    # that may (the window warns), and files outside the vault are opened the normal way
    olog = os.path.join(T, 'open.log')
    wr(fake + '/zen', '#!/bin/sh\necho "zen $@" >> %s\nsleep 3\n' % olog, 0o755)                         # goes on running, as a browser does
    wr(fake + '/xdg-terminal-exec', '#!/bin/sh\necho "term $@" >> %s\n' % olog, 0o755)

    mode = [0]

    def opened(app, area, path, kind='text/plain', search=None):
        for f in (log, log + '.content', olog):
            if os.path.exists(f):
                os.unlink(f)
        h = Helper(home, runtime, path=search or env_path, env={'GIO_APP': app, 'GIO_TYPE': kind, 'XDG_DATA_DIRS': home + '/.local/share/flatpak/exports/share:/usr/share'})
        h.call('unlock', password=PASSWORD)
        r = h.call('open', area=area, path=path)
        time.sleep(0.3)
        said = [rd(f, 'r').strip() if os.path.exists(f) else '' for f in (olog, log)]
        mode[0] = os.stat(said[1][5:]).st_mode & 0o777 if said[1] else 0
        h.call('lock')
        h.wait_exit(20)
        h.close()
        return r, said[0], said[1]
    plain = runtime + '/privos-files/'
    (ok, d), quiet, gio = opened('vim.desktop', 'vault', '/Photos/note.txt')
    check('open: a vault text goes to vim read-only, without swap file, history and undo file', ok and d['plain_copy'] and not d['traces'] and gio == ''
          and quiet.startswith('term vim -R -n -i NONE --cmd set noundofile nobackup -- ' + plain) and quiet.endswith('/note.txt'), (d, quiet, gio))
    (ok, d), quiet, gio = opened('zen-open.desktop', 'vault', '/Photos/note.txt', 'text/html')
    check('open: a vault file for Zen goes to a private window', ok and d['plain_copy'] and not d['traces'] and gio == ''
          and quiet.startswith('zen --private-window file://' + plain) and quiet.endswith('/note.txt'), (d, quiet, gio))
    (ok, d), quiet, gio = opened('org.example.Viewer.desktop', 'vault', '/Photos/note.txt')
    check('open: a vault file for any other program: opened, and the answer says that it may leave traces', ok and d['traces'] and quiet == ''
          and gio.startswith('open ' + plain), (d, quiet, gio))
    check('open: ... and it cannot save into the copy, which would be gone with the vault', oct(mode[0]) == '0o400', mode)
    (ok, d), quiet, gio = opened('vim.desktop', 'open', docs + '/a.txt')
    check('open: outside the vault our own programs are started the normal way', ok and not d['traces'] and quiet == '' and gio == 'open ' + docs + '/a.txt', (d, quiet, gio))
    bare = os.path.join(T, 'bare')
    os.mkdir(bare)
    shutil.copy(fake + '/gio', bare + '/gio')
    os.symlink(shutil.which('cat'), bare + '/cat')
    (ok, d), quiet, gio = opened('zen-open.desktop', 'vault', '/Photos/note.txt', 'text/html', search=bare)
    check('open: the program is not there: noopener', not ok and d['code'] == 'noopener', d)


def t_leaving_and_leaks(c):
    home, runtime, T, vault_dir = c.home, c.runtime, c.T, c.vault_dir
    os.makedirs(os.path.join(runtime, 'privos-files', '99999999'))
    wr(os.path.join(runtime, 'privos-files', '99999999', 'old.txt'), 'left by a helper that was killed')
    h = Helper(home, runtime)
    h.call('unlock', password=PASSWORD)
    ok, d = h.call('preview', area='vault', path='/Photos/pic.png')
    mine = os.path.dirname(os.path.dirname(d['path'])) if ok else ''
    check('a stale plain copy of a helper that is gone is removed when the next one makes its own', ok and not os.path.exists(os.path.join(runtime, 'privos-files', '99999999')), d)
    h.p.send_signal(signal.SIGTERM)
    code = h.wait_exit(20)
    check('SIGTERM: the helper ends and wipes its plain copies', code == 0 and bool(mine) and not os.path.exists(mine), (code, mine))
    h.close()
    h = Helper(home, runtime)
    h.call('unlock', password=PASSWORD)
    d = h.call('preview', area='vault', path='/Photos/pic.png')[1]
    mine = os.path.dirname(os.path.dirname(d['path']))
    h.p.stdin.close()
    code = h.wait_exit(20)
    check('the window goes away (stdin closes): the helper ends and wipes its plain copies', code == 0 and not os.path.exists(mine), (code, mine))
    h.close()

    h = Helper(home, runtime)
    r = [h.call('unlock', password=PASSWORD + 'x'), h.call('list', area='open', path=home + '/nope-' + SECRET), h.call('create', password=PASSWORD)]
    check('error texts hold no password and no path or name', all(PASSWORD not in json.dumps(x) and SECRET not in json.dumps(x) and home not in json.dumps(x) for x in r), r)
    err = b''.join(h.err)
    h.close()
    check('stderr of the helper held nothing', not err.strip(), err[:200])
    found = []
    for r_, ds, fs in os.walk(T):
        for n in fs:
            p = os.path.join(r_, n)
            if p.startswith(vault_dir) or '/Documents/' in p or '/Pictures/' in p or '/Downloads/' in p or p.startswith(os.path.join(T, 'cancel')) or '/outside/' in p or p.endswith('.content'):
                continue
            try:
                data = rd(p)
            except OSError:
                continue
            if PASSWORD.encode() in data or SECRET.encode() in data:
                found.append(p)
    check('the password and the secret are in no file outside the vault and the plain files that were copied out', not found, found[:3])


def t_launchers(c):
    home, runtime, T, vault_dir = c.home, c.runtime, c.T, c.vault_dir
    base = {'PATH': os.environ['PATH'], 'HOME': home, 'XDG_RUNTIME_DIR': runtime}
    r = subprocess.run([PY, '-I', '-B', LAUNCH, 'selftest'], capture_output=True, text=True, timeout=120, env=base)
    check('privos-files selftest', r.returncode == 0 and 'ok' in r.stdout, r.stderr[-300:])
    r = subprocess.run([PY, '-I', '-B', LAUNCH, '--help'], capture_output=True, text=True, timeout=30, env=base)
    check('privos-files --help', r.returncode == 0 and 'backend' in r.stdout)
    r = subprocess.run([PY, '-I', '-B', LAUNCH, home], capture_output=True, text=True, timeout=30, env={'PATH': '/nonexistent', 'HOME': home})
    check('privos-files PATH without the shell: a clear message, status 1', r.returncode == 1 and 'privos-shell' in r.stderr, r)
    fake = os.path.join(T, 'fakebin')
    wr(fake + '/privos-shell', '#!/bin/sh\necho "$@" > %s\n' % (T + '/shell.args'), 0o755)
    subprocess.run([PY, '-I', '-B', LAUNCH, 'relative/dir'], capture_output=True, timeout=30, env={'PATH': fake + ':/usr/bin:/bin', 'HOME': home}, cwd=home)
    check('privos-files PATH passes the full path to the shell', rd(T + '/shell.args', 'r').strip() == 'files ' + home + '/relative/dir', rd(T + '/shell.args', 'r'))
    # the shell command of the window: `privos-shell files [PATH]` -> quickshell ipc ... call files open PATH | toggle (quickshell itself is a recorder here)
    qs = os.path.join(T, 'qsbin')
    wr(qs + '/quickshell', '#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done > ' + T + '/qs.args\n', 0o755)

    def shell_files(*args):
        subprocess.run(['/bin/sh', SHELL_CMD, 'files'] + list(args), capture_output=True, timeout=30, cwd=home,
                       env={'PATH': qs + ':/usr/bin:/bin', 'HOME': home, 'PRIVOS_SHELL_DIR': '/the/shell dir'})
        return rd(T + '/qs.args', 'r').split('\n')[:-1]
    head = ['-p', '/the/shell dir', 'ipc', '--any-display', 'call', '--', 'files']
    check('privos-shell files: no path toggles the window', shell_files() == head + ['toggle'], shell_files())
    check('privos-shell files: a full path (with a space in it) arrives as one argument', shell_files('/srv/my folder/x.txt') == head + ['open', '/srv/my folder/x.txt'])
    check('privos-shell files: a relative path is made a full one', shell_files('rel/dir') == head + ['open', home + '/rel/dir'])
    check('privos-shell files: a path that looks like an option never is one', shell_files('-x') == head + ['open', home + '/-x'])
    desk = {}
    for line in rd(os.path.join(FILES, 'privos-files.desktop'), 'r').splitlines():
        if '=' in line and not line.startswith('['):
            k, v = line.split('=', 1)
            desk[k] = v
    check('the launcher entry starts the shell command, has an icon, and offers itself for folders',
          desk.get('Exec') == 'privos-shell files %f' and desk.get('Icon') == 'privos-files' and desk.get('Type') == 'Application'
          and desk.get('MimeType') == 'inode/directory;' and 'FileManager' in desk.get('Categories', '') and desk.get('Name[de]') == 'Dateien', desk)
    lua = rd(os.path.join(LFS, 'branding', 'session', 'hyprland.lua'), 'r')
    check('the session binds Super+E to the Files window and floats it', 'hl.bind(mod .. " + E",      hl.dsp.exec_cmd("privos-shell files"))' in lua
          and '"^PrivOS Files$"' in lua and lua.count('" + E"') == 1)
    r = subprocess.run([PY, '-I', '-B', PVAULT, 'version'], capture_output=True, text=True, timeout=30, env=base)
    check('pvault launcher runs', r.returncode == 0, r.stderr)
    r = subprocess.run([PY, '-I', '-B', PVAULT, 'fsck', vault_dir, '--quick', '--password-fd', '0'], input=PASSWORD + '\n', capture_output=True, text=True, timeout=120, env=base)
    check('the vault the window made passes fsck of the command line (the same format as the desktop version)', r.returncode == 0, (r.stdout + r.stderr)[-300:])


def run_tests():
    c = Ctx()
    c.T = T = tempfile.mkdtemp(prefix='privos-files-test-')
    assert T.startswith(os.path.join(tempfile.gettempdir(), 'privos-files-test-'))
    os.chmod(T, 0o700)
    c.home = os.path.join(T, 'home')
    c.runtime = os.path.join(T, 'run')
    os.makedirs(c.home)
    os.makedirs(c.runtime, mode=0o700)
    for d in ('Documents', 'Pictures', 'Downloads'):
        os.makedirs(os.path.join(c.home, d))
    c.docs = os.path.join(c.home, 'Documents')
    c.vault_dir = os.path.join(c.home, '.local', 'share', 'privos-files', 'vault')
    c.h = None
    try:
        c.h = Helper(c.home, c.runtime)
        for group in (t_protocol, t_open_area, t_open_to_open, t_vault_make, t_vault_transfers, t_cancel, t_preview_search, t_protected_and_lock, t_devices_open, t_leaving_and_leaks, t_launchers):
            print('--', group.__name__, flush=True)
            group(c)
    finally:
        if c.h is not None:
            c.h.close()
        shutil.rmtree(T, ignore_errors=True)       # T was made by mkdtemp above and checked to lie in the temporary folder


if __name__ == '__main__':
    run_tests()
    print()
    if problems:
        print('%d check(s) FAILED:' % len(problems))
        for p in problems:
            print('  -', p)
        sys.exit(1)
    print('filestest: all %d checks passed, 0 problem(s)' % passed[0])
