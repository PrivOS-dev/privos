"""The installed packages: the database, the transactions that change it, and the checks.

Where things are (all paths below are relative to Env.root, which is "/" on the real system and a temporary folder in the tests):

    /opt/NAME/                       the files of a package; the ONLY place outside /usr/local that a package writes to
    /usr/local/bin, share/...        links that point into /opt/NAME (only the places listed in core.LINK_PATTERNS)
    /var/lib/privos/pkg/db/NAME.json one record per installed package: the signed manifest, who signed it, the links made
    /var/lib/privos/pkg/journal.json the operation that is in progress (it exists only for a moment)
    /etc/privos/pkg/trusted/*.pub    the keys whose signatures are accepted; /etc/privos/pkg/repos.conf the repositories

How an operation survives a power cut: everything is checked and unpacked into a hidden folder next to the final one (/opt/.stage-...)
FIRST, and nothing visible has changed until then. Then one journal file is written (it holds the complete new record), and from that
moment the operation is a fixed list of steps that can each be repeated safely: swap the folder in (one atomic rename; for an upgrade
the old folder is exchanged with the new one in one step and stays until the very end), make the links, write the record, delete the
old folder, delete the journal. After a crash the next privos-pkg command (or `privos-pkg repair`) finds the journal and carries on.
Whatever the moment of the crash, the result is the old state (no journal yet) or the new one (journal there)."""
import ctypes
import errno
import fcntl
import glob
import json
import os
import re
import shutil
import stat
import time

from .core import (ARCH, NAME_RE, SYSTEM_BIN, VERSION_RE, Limits, Key, PackageFile, TrustStore, dep_ok, parse_dep, parse_public_pem,
                   public_pem, unpack, validate_manifest, vercmp, KEYNAME_RE)
from .errors import PkgError

SCHEMA = 1
HEX = '0123456789abcdef'


class SimulatedCrash(BaseException):
    """only the tests raise this: the machine loses power at this moment"""


class Env:
    """where the system is. root='' is the real system; a folder makes a complete fake one for the tests (no chown, any user)."""

    def __init__(self, root='', fake=None):
        self.root = root.rstrip('/')
        self.fake = bool(self.root) if fake is None else fake
        r = self.root
        self.opt = r + '/opt'
        self.local = r + '/usr/local'
        self.state = r + '/var/lib/privos/pkg'
        self.dbdir = self.state + '/db'
        self.indexdir = self.state + '/index'
        self.tmp = self.state + '/tmp'
        self.cache = self.state + '/cache'
        self.journal_path = self.state + '/journal.json'
        self.lock_path = self.state + '/lock'
        self.conf = r + '/etc/privos/pkg'
        self.trust_dir = self.conf + '/trusted'
        self.repos_path = self.conf + '/repos.conf'
        self.machine = ARCH
        self.wait = 30                  # seconds to wait for another package operation
        self.fault = None               # tests: the name of the step at which the "power" fails
        self.hook = None                # tests: a function called at every step (it may sleep, or kill the whole process)
        self.hits = []                  # tests: the steps that were passed

    def p(self, virtual):
        return self.root + virtual

    def step(self, name):
        self.hits.append(name)
        if self.hook is not None:
            self.hook(name)
        if self.fault == name:
            raise SimulatedCrash(name)

    def ensure_dirs(self):
        for d, m in ((self.state, 0o755), (self.dbdir, 0o755), (self.indexdir, 0o755), (self.tmp, 0o700), (self.cache, 0o700),
                     (self.conf, 0o755), (self.trust_dir, 0o755), (self.opt, 0o755)):
            os.makedirs(d, exist_ok=True)
            if d in (self.tmp, self.cache):
                os.chmod(d, m)

    def trust(self):
        return TrustStore(self.trust_dir, strict_owner=not self.fake)

    def scratch(self):
        """a folder for the temporary files of a signature check: ours (private to root) when we may write there, otherwise the system's
        (the desktop user only looks at a package before asking the helper to install it)"""
        return self.tmp if os.access(self.tmp, os.W_OK | os.X_OK) else None


# ------------------------------------------------------------------------------------------------------------- helpers
_libc = None


def renameat2(a, b, flags):
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(None, use_errno=True)
    if _libc.renameat2(-100, os.fsencode(a), -100, os.fsencode(b), flags) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e), a)


RENAME_NOREPLACE, RENAME_EXCHANGE = 1, 2


def fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, data, mode=0o644):
    """a file that is either the old one or the complete new one, also after a power cut"""
    d = os.path.dirname(path)
    tmp = os.path.join(d, '.%s.tmp%d' % (os.path.basename(path), os.getpid()))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, mode)
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fchmod(fd, mode)
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.close(fd)
    os.replace(tmp, path)
    fsync_dir(d)


def ident(path):
    """(device, inode) of what is at path (a link is not followed), or None"""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    return (st.st_dev, st.st_ino)


def rmtree(path):
    """delete a folder with everything in it; links are never followed, folders without write permission are opened up first"""
    def onexc(func, p, exc):
        if isinstance(exc, PermissionError):
            try:
                os.chmod(os.path.dirname(p), 0o700)
                os.chmod(p, 0o700)
            except OSError:
                pass
            func(p)
        elif not isinstance(exc, FileNotFoundError):
            raise exc
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return
    if not stat.S_ISDIR(mode):
        os.unlink(path)
        return
    os.chmod(path, 0o700)
    for dirpath, dirs, files in os.walk(path):                      # os.walk does not enter links to folders
        for d in dirs:
            p = os.path.join(dirpath, d)
            if not os.path.islink(p):
                os.chmod(p, 0o700)
    shutil.rmtree(path, onexc=onexc)


def rand_suffix():
    return os.urandom(4).hex()


class Lock:
    """one package operation at a time (also between two programs started at the same moment)"""

    def __init__(self, env, wait=None):
        self.env, self.wait, self.fd = env, env.wait if wait is None else wait, None

    def __enter__(self):
        self.env.ensure_dirs()
        fd = os.open(self.env.lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        end = time.time() + self.wait
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN):
                    os.close(fd)
                    raise
                if time.time() >= end:
                    os.close(fd)
                    raise PkgError('busy')
                time.sleep(0.2)
        self.fd = fd
        return self

    def __exit__(self, *a):
        if self.fd is not None:
            os.close(self.fd)            # closing releases the lock
            self.fd = None


# ------------------------------------------------------------------------------------------------------------ database
class Record:
    """what is known about an installed package (one file in db/). The big part, the signed manifest, is only parsed when it is needed."""

    def __init__(self, d):
        try:
            self.d = d
            self.name, self.version = d['name'], d['version']
            if not (isinstance(self.name, str) and NAME_RE.match(self.name) and isinstance(self.version, str) and VERSION_RE.match(self.version)):
                raise ValueError('name or version')
            self.links = [{'link': str(x['link']), 'target': str(x['target'])} for x in d['links']]
            self.depends = [str(x) for x in d['depends']]
            self.conflicts = [str(x) for x in d['conflicts']]
            self.summary = str(d['summary'])
            self.size = int(d['size'])
            self.nfiles = int(d['nfiles'])
            self.reason = d.get('reason', 'explicit')
            self.keyid = d.get('keyid', '')
            self.keyname = d.get('keyname', '')
            self.installed = int(d.get('installed', 0))
            self.source = d.get('source', '')
            if not isinstance(d['manifest'], str):
                raise ValueError('manifest')
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise PkgError('bad-state', why='a record is damaged (%s)' % e)
        self._manifest = None

    @property
    def manifest(self):
        if self._manifest is None:
            try:
                m = validate_manifest(self.d['manifest'].encode('utf-8'))
            except PkgError as e:
                raise PkgError('bad-state', why='the record of %s is damaged (%s)' % (self.name, e.english()))
            if m.name != self.name or m.version != self.version:
                raise PkgError('bad-state', why='the record of %s does not match its manifest' % self.name)
            self._manifest = m
        return self._manifest


def _record_dict(man, key, links, reason, source):
    return {'schema': SCHEMA, 'name': man.name, 'version': man.version, 'arch': man.arch, 'installed': int(time.time()), 'reason': reason,
            'keyid': key.keyid if key else '', 'keyname': key.name if key else '', 'source': source,
            'summary': man.summary, 'depends': man.depends, 'conflicts': man.conflicts, 'size': man.total_size, 'nfiles': len(man.files),
            'manifest': man.raw.decode('utf-8'), 'links': links}


def record_path(env, name):
    if not NAME_RE.match(name):
        raise PkgError('bad-name', name=name)
    return '%s/%s.json' % (env.dbdir, name)


def load_record(env, name):
    try:
        with open(record_path(env, name), 'rb') as f:
            raw = f.read(Limits.manifest * 2 + (1 << 20))
    except FileNotFoundError:
        return None
    try:
        return Record(json.loads(raw.decode('utf-8')))
    except ValueError as e:
        raise PkgError('bad-state', why='the record of %s cannot be read (%s)' % (name, str(e)[:60]))


def installed_names(env):
    try:
        return sorted(f[:-5] for f in os.listdir(env.dbdir) if f.endswith('.json') and NAME_RE.match(f[:-5]))
    except FileNotFoundError:
        return []


def installed(env):
    """{name: Record}"""
    out = {}
    for n in installed_names(env):
        r = load_record(env, n)
        if r:
            out[n] = r
    return out


# ------------------------------------------------------------------------------------------------------ system checks
def lib_dirs(env):
    dirs = ['/lib', '/usr/lib', '/lib64', '/usr/lib64']
    seen = set()

    def read(path, depth=0):
        try:
            lines = open(env.p(path), encoding='utf-8', errors='replace').read().splitlines()
        except OSError:
            return
        for ln in lines:
            ln = ln.split('#', 1)[0].strip()
            if ln.startswith('include ') and depth < 3:
                for g in sorted(glob.glob(env.p(ln.split(None, 1)[1].strip()))):
                    read(g[len(env.root):], depth + 1)
            elif ln.startswith('/') and ln not in seen:
                seen.add(ln)
                dirs.append(ln)
    read('/etc/ld.so.conf')
    return dirs


def find_lib(env, soname):
    return any(os.path.exists(env.p(d) + '/' + soname) for d in lib_dirs(env))


def owner_of_path(env, path, recs=None):
    """the package a path belongs to ('hello' for /opt/hello/bin/x or /usr/local/bin/x made by it), or None"""
    recs = installed(env) if recs is None else recs
    for name, r in recs.items():
        if any(lk['link'] == path for lk in r.links):
            return name
    m = re.match(r'/opt/([^/]+)(?:/|\Z)', path)
    if m and m.group(1) in recs:
        return m.group(1)
    return None


def ensure_link_parent(env, link):
    """make the folders for a link under /usr/local, one real folder at a time (a link in the way is refused)"""
    parts = link.split('/')[1:-1]                                  # ['usr', 'local', 'share', 'applications']
    cur = env.root
    for i, p in enumerate(parts):
        cur = cur + '/' + p
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            if i < 2:
                raise PkgError('link-parent', path=link, folder=cur[len(env.root):])
            os.mkdir(cur, 0o755)
            continue
        if stat.S_ISLNK(st.st_mode) and i < 2:
            continue
        if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
            raise PkgError('link-parent', path=link, folder=cur[len(env.root):])


def _check_link_parent(env, link):
    parts = link.split('/')[1:-1]
    cur = env.root
    for i, p in enumerate(parts):
        cur = cur + '/' + p
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            return                                              # it will be made, from here on nothing can be in the way
        if stat.S_ISLNK(st.st_mode) and i < 2:
            continue
        if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
            raise PkgError('link-parent', path=link, folder=cur[len(env.root):])


def check_install(env, man, opts):
    """Everything about the system that decides whether this package may go in. -> the Record that it replaces, or None."""
    if man.arch not in ('any', env.machine):
        raise PkgError('wrong-arch', arch=man.arch, mine=env.machine)
    recs = installed(env)
    old = recs.get(man.name)
    if old is not None:
        c = vercmp(man.version, old.version)
        if c == 0 and not opts.get('reinstall'):
            raise PkgError('already-installed', name=man.name, version=man.version)
        if c < 0 and not opts.get('allow_downgrade'):
            raise PkgError('older-version', name=man.name, installed=old.version, version=man.version)
    elif os.path.lexists(env.opt + '/' + man.name):
        raise PkgError('conflict-opt', path='/opt/' + man.name)
    for dep in ([] if opts.get('skip_deps') else man.depends):
        n, op, v = parse_dep(dep)
        r = recs.get(n)
        if r is None or not dep_ok(op, v, r.version):
            raise PkgError('missing-dependency', name=man.name, need=dep)
    for lib in man.libs:
        if not find_lib(env, lib):
            raise PkgError('missing-lib', name=man.name, lib=lib)
    for c in man.conflicts:
        if c in recs and c != man.name:
            raise PkgError('conflict-package', name=man.name, other=c)
    for n, r in recs.items():
        if n == man.name:
            continue
        if man.name in r.conflicts:
            raise PkgError('conflict-package', name=man.name, other=n)
        for dep in r.depends:                                    # an upgrade must not break what is installed on top of it
            dn, op, v = parse_dep(dep)
            if dn == man.name and not dep_ok(op, v, man.version):
                raise PkgError('breaks-dependent', other=n, need=dep, name=man.name, version=man.version)
    mine = {lk['link']: lk['target'] for lk in old.links} if old else {}
    for lk in man.links:
        path = lk['link']
        real = env.p(path)
        if os.path.lexists(real) and not (path in mine and os.path.islink(real) and os.readlink(real) == mine[path]):
            owner = owner_of_path(env, path, recs)
            raise PkgError('conflict-link-pkg', path=path, owner=owner) if owner else PkgError('conflict-link', path=path)
        if path.startswith('/usr/local/bin/') and any(os.path.lexists(env.p(d) + '/' + path.rsplit('/', 1)[1]) for d in SYSTEM_BIN):
            raise PkgError('shadows-system', path=path)
        _check_link_parent(env, path)
    return old


def check_space(env, man):
    st = os.statvfs(env.opt)
    have = st.f_bavail * st.f_frsize
    need = man.data['unpacked'] + man.data['size'] + max(64 << 20, man.data['unpacked'] // 20)
    if have < need:
        raise PkgError('no-space', need='%d MiB' % (need >> 20), have='%d MiB' % (have >> 20))


# ------------------------------------------------------------------------------------------------------------- links
def _link_target(name, to):
    return '/opt/%s/%s' % (name, to)


def make_links(man):
    return [{'link': lk['link'], 'target': _link_target(man.name, lk['to'])} for lk in man.links]


def _remove_link(env, link, target):
    real = env.p(link)
    try:
        if os.path.islink(real) and os.readlink(real) == target:
            os.unlink(real)
    except FileNotFoundError:
        pass


def _make_link(env, link, target, name, old_targets):
    real = env.p(link)
    ensure_link_parent(env, link)
    try:
        os.symlink(target, real)
        return
    except FileExistsError:
        pass
    cur = os.readlink(real) if os.path.islink(real) else None
    if cur == target:
        return
    if cur is not None and (cur.startswith('/opt/%s/' % name) or cur in old_targets):
        tmp = '%s.privos-%s' % (real, rand_suffix())
        os.symlink(target, tmp)
        os.replace(tmp, real)
        return
    raise PkgError('conflict-link', path=link)


def _apply_links(env, name, links_old, links_new):
    new = {lk['link']: lk['target'] for lk in links_new}
    for lk in links_old:
        if lk['link'] not in new:
            _remove_link(env, lk['link'], lk['target'])
    old_targets = {lk['target'] for lk in links_old}
    for link, target in new.items():
        _make_link(env, link, target, name, old_targets)


# ------------------------------------------------------------------------------------------------------------ journal
def read_journal(env):
    try:
        with open(env.journal_path, 'rb') as f:
            raw = f.read(Limits.manifest * 3)
    except FileNotFoundError:
        return None
    try:
        j = json.loads(raw.decode('utf-8'))
        if j['v'] != 1 or j['op'] not in ('install', 'remove') or not NAME_RE.match(j['name']):
            raise ValueError('unknown journal')
        return j
    except (ValueError, KeyError, TypeError) as e:
        raise PkgError('bad-state', why='the journal cannot be read (%s)' % e)


def _write_journal(env, j):
    atomic_write(env.journal_path, json.dumps(j).encode('utf-8'), 0o600)
    env.step('journal-written')


def _drop_journal(env):
    try:
        os.unlink(env.journal_path)
    except FileNotFoundError:
        pass
    fsync_dir(env.state)
    env.step('journal-removed')


def _redo_install(env, j, progress=None):
    name = j['name']
    opt, stage, trash = env.opt + '/' + name, j['stage'], j['trash']
    new_id = tuple(j['stage_id'])
    old_id = tuple(j['old_id']) if j['old_id'] else None
    where = {}
    for path in (opt, stage, trash):
        i = ident(path)
        if i is not None:
            where.setdefault(i, path)
    new_at = where.get(new_id)
    old_at = where.get(old_id) if old_id else None
    if new_at is None:
        # the new files are gone (somebody removed them): if the old state is still complete this operation just did not happen
        if old_id is None and ident(opt) is None or old_at == opt:
            return False
        raise PkgError('bad-state', why='the new files of %s are gone' % name)
    env.step('swap')
    if new_at != opt:
        if old_at == opt:                                       # an upgrade: old and new folder change places in ONE step
            try:
                renameat2(new_at, opt, RENAME_EXCHANGE)
            except OSError as e:
                if e.errno not in (errno.EINVAL, errno.ENOSYS, errno.EOPNOTSUPP):
                    raise
                os.rename(opt, trash)                           # a file system without it: two steps, the journal covers the gap
                env.step('between-renames')
                os.rename(new_at, opt)
        elif not os.path.lexists(opt):
            if old_id is None:
                renameat2(new_at, opt, RENAME_NOREPLACE)
            else:
                os.rename(new_at, opt)
        else:
            raise PkgError('bad-state', why='%s has changed while it was being replaced' % opt)
        fsync_dir(env.opt)
    env.step('after-swap')
    _apply_links(env, name, j['links_old'], j['links_new'])
    env.step('links')
    atomic_write(record_path(env, name), json.dumps(j['record']).encode('utf-8'), 0o644)
    env.step('record')
    for path in (stage, trash):
        if ident(path) is not None and ident(path) != new_id:
            rmtree(path)
    env.step('cleanup')
    return True


def _redo_remove(env, j, progress=None):
    name = j['name']
    opt, trash = env.opt + '/' + name, j['trash']
    for lk in j['links']:
        _remove_link(env, lk['link'], lk['target'])
    env.step('links-removed')
    if ident(opt) == tuple(j['tree_id']) and ident(trash) is None:
        os.rename(opt, trash)
        fsync_dir(env.opt)
    env.step('tree-moved')
    try:
        os.unlink(record_path(env, name))
    except FileNotFoundError:
        pass
    fsync_dir(env.dbdir)
    env.step('record-removed')
    if ident(trash) is not None:
        rmtree(trash)
    env.step('cleanup')
    return True


def run_journal(env, j, progress=None):
    ok = _redo_install(env, j, progress) if j['op'] == 'install' else _redo_remove(env, j, progress)
    _drop_journal(env)
    return ok


def recover(env, progress=None):
    """finish an operation that was cut short. -> the journal that was finished, or None. Call with the lock held."""
    j = read_journal(env)
    if j is None:
        return None
    run_journal(env, j, progress)
    if progress:
        progress('recovered', name=j['name'], op=j['op'])
    return j


# ----------------------------------------------------------------------------------------------------------- operations
def inspect(env, fd):
    """read and check a package file without changing anything -> (PackageFile, Manifest, Key)"""
    pkg = PackageFile.open(fd)
    man = pkg.verify(env.trust(), env.scratch())
    return pkg, man, pkg.key


def install(env, fd, opts=None, progress=None):
    """Install (or upgrade, or reinstall) the package in the open file fd. Everything is checked before the first change. -> Record."""
    opts = opts or {}
    progress = progress or (lambda *a, **k: None)
    env.ensure_dirs()
    with Lock(env):
        recover(env, progress)
        pkg, man, key = inspect(env, fd)
        try:
            progress('verified', name=man.name, version=man.version, key=key.name)
            old = check_install(env, man, opts)
            check_space(env, man)
            for lk in man.links:                               # whatever can go wrong with the links goes wrong now, before the first change
                ensure_link_parent(env, lk['link'])
            pkg.seal(env.tmp)
            sfx = rand_suffix()
            stage = '%s/.stage-%s-%s' % (env.opt, man.name, sfx)
            trash = '%s/.trash-%s-%s' % (env.opt, man.name, sfx)
            os.mkdir(stage, 0o700)
            try:
                unpack(pkg, stage, progress)
                os.sync()
            except BaseException:
                rmtree(stage)
                raise
        finally:
            pkg.close()
        env.step('unpacked')
        links = make_links(man)
        reason = 'explicit' if old is not None and old.reason == 'explicit' else opts.get('reason', 'explicit')
        record = _record_dict(man, key, links, reason, opts.get('source', 'file'))
        old_id = ident(env.opt + '/' + man.name) if old else None
        j = {'v': 1, 'op': 'install', 'name': man.name, 'version': man.version, 'stage': stage, 'trash': trash,
             'stage_id': list(ident(stage)), 'old_id': list(old_id) if old_id else None,
             'links_old': [dict(lk) for lk in old.links] if old else [], 'links_new': links, 'record': record}
        _write_journal(env, j)
        progress('commit', name=man.name)
        run_journal(env, j, progress)
        progress('done', name=man.name, version=man.version)
        return load_record(env, man.name)


def remove(env, names, progress=None):
    progress = progress or (lambda *a, **k: None)
    env.ensure_dirs()
    with Lock(env):
        recover(env, progress)
        recs = installed(env)
        for n in names:
            if n not in recs:
                raise PkgError('not-installed', name=n)
        for n in names:
            others = sorted(o for o, r in recs.items() if o not in names and any(parse_dep(d)[0] == n for d in r.depends))
            if others:
                raise PkgError('needed-by', name=n, others=', '.join(others))
        for n in names:
            r = recs[n]
            j = {'v': 1, 'op': 'remove', 'name': n, 'version': r.version, 'trash': '%s/.trash-%s-%s' % (env.opt, n, rand_suffix()),
                 'tree_id': list(ident(env.opt + '/' + n) or [0, 0]), 'links': [dict(lk) for lk in r.links]}
            _write_journal(env, j)
            run_journal(env, j, progress)
            progress('removed', name=n, version=r.version)


# --------------------------------------------------------------------------------------------------------------- checks
def _sha_of(path):
    import hashlib
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        h = hashlib.sha256()
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                return h.hexdigest()
            h.update(chunk)
    finally:
        os.close(fd)


def verify_one(env, rec):
    """-> [(kind, path, detail)] for one installed package: everything that is not as it was installed"""
    out = []
    base = env.opt + '/' + rec.name
    try:
        st = os.lstat(base)
    except FileNotFoundError:
        return [('missing', '/opt/' + rec.name, 'the folder of the package is gone')]
    if not stat.S_ISDIR(st.st_mode):
        return [('type', '/opt/' + rec.name, 'it is not a folder')]
    if not env.fake and (st.st_uid != 0 or st.st_gid != 0):
        out.append(('owner', '/opt/' + rec.name, 'it does not belong to root'))
    if st.st_mode & 0o7777 != 0o755:
        out.append(('mode', '/opt/' + rec.name, 'mode %o instead of 755' % (st.st_mode & 0o7777)))
    want = rec.manifest.by_path
    for path, e in sorted(want.items()):
        real = base + '/' + path
        shown = '/opt/%s/%s' % (rec.name, path)
        try:
            st = os.lstat(real)
        except FileNotFoundError:
            out.append(('missing', shown, 'not there'))
            continue
        kind = stat.S_IFMT(st.st_mode)
        if e['type'] == 'symlink':
            if kind != stat.S_IFLNK:
                out.append(('type', shown, 'it is not a link any more'))
            elif os.readlink(real) != e['target']:
                out.append(('changed', shown, 'the link points elsewhere'))
            continue
        if kind != (stat.S_IFREG if e['type'] == 'file' else stat.S_IFDIR):
            out.append(('type', shown, 'it is not a %s any more' % ('file' if e['type'] == 'file' else 'folder')))
            continue
        if not env.fake and (st.st_uid != 0 or st.st_gid != 0):
            out.append(('owner', shown, 'it does not belong to root'))
        if st.st_mode & 0o7777 != e['mode']:
            out.append(('mode', shown, 'mode %o instead of %o' % (st.st_mode & 0o7777, e['mode'])))
        if e['type'] == 'file':
            if st.st_size != e['size']:
                out.append(('changed', shown, 'the size is %d instead of %d' % (st.st_size, e['size'])))
            else:
                try:
                    if _sha_of(real) != e['sha256']:
                        out.append(('changed', shown, 'the content is different'))
                except OSError as ex:
                    out.append(('unreadable', shown, ex.strerror or 'cannot be read'))
    # anything in the folder that the package does not have
    for dirpath, dirs, files in os.walk(base, followlinks=False):
        rel = os.path.relpath(dirpath, base)
        for n in dirs + files:
            sub = n if rel == '.' else rel + '/' + n
            if sub not in want:
                out.append(('extra', '/opt/%s/%s' % (rec.name, sub), 'not part of the package'))
    for lk in rec.links:
        real = env.p(lk['link'])
        if not os.path.lexists(real):
            out.append(('link', lk['link'], 'the link is missing'))
        elif not os.path.islink(real) or os.readlink(real) != lk['target']:
            out.append(('link', lk['link'], 'it is not the link of this package'))
    return out


def leftovers(env):
    try:
        return sorted(f for f in os.listdir(env.opt) if re.match(r'\.(stage|trash)-[a-z0-9+._-]+-[0-9a-f]{8}\Z', f))
    except FileNotFoundError:
        return []


def verify(env, names=None):
    """-> {name: [(kind, path, detail)]} for the packages (all, or the named ones), plus '' for the problems of the system itself"""
    result = {}
    recs = installed(env)
    if names:
        for n in names:
            if n not in recs:
                raise PkgError('not-installed', name=n)
    for n, r in recs.items():
        if names and n not in names:
            continue
        result[n] = verify_one(env, r)
    sysprob = []
    if os.path.exists(env.journal_path):
        sysprob.append(('journal', '/var/lib/privos/pkg/journal.json', 'an operation was cut short (privos-pkg repair finishes it)'))
    for f in leftovers(env):
        sysprob.append(('leftover', '/opt/' + f, 'left over from an operation that was cut short'))
    result[''] = sysprob
    return result


def repair(env, progress=None):
    """finish a cut-short operation, delete what it left, make missing links again. -> [(what, text)] done / still wrong"""
    progress = progress or (lambda *a, **k: None)
    env.ensure_dirs()
    report = []
    with Lock(env):
        j = recover(env, progress)
        if j:
            report.append(('finished', 'the %s of %s' % (j['op'], j['name'])))
        for f in leftovers(env):
            rmtree(env.opt + '/' + f)
            report.append(('removed', '/opt/' + f))
        for name, rec in installed(env).items():
            if not os.path.isdir(env.opt + '/' + name):
                continue
            for lk in rec.links:
                real = env.p(lk['link'])
                if not os.path.lexists(real):
                    _make_link(env, lk['link'], lk['target'], name, set())
                    report.append(('link', lk['link']))
        for f in os.listdir(env.tmp) if os.path.isdir(env.tmp) else []:
            p = os.path.join(env.tmp, f)
            if os.path.isdir(p) and not os.path.islink(p):
                rmtree(p)
            else:
                os.unlink(p)
        for d in (env.state, env.dbdir, env.indexdir, env.conf, env.trust_dir):      # the half-written copies that atomic_write leaves
            for f in os.listdir(d) if os.path.isdir(d) else []:
                if re.match(r'\..+\.tmp\d+\Z', f) and os.path.isfile(os.path.join(d, f)):
                    os.unlink(os.path.join(d, f))
                    report.append(('removed', os.path.join(d, f)[len(env.root):]))
    after = verify(env)
    for n, probs in after.items():
        for kind, path, detail in probs:
            report.append(('still-wrong', '%s: %s (%s)' % (n or 'system', path, detail)))
    return report


def owns(env, path):
    """-> (package name, what) for a path, or None"""
    recs = installed(env)
    path = os.path.normpath(path)
    n = owner_of_path(env, path, recs)
    if n:
        return n
    try:
        real = os.path.realpath(env.p(path))[len(env.root):]
    except OSError:
        return None
    return owner_of_path(env, real, recs)


# ------------------------------------------------------------------------------------------------------- trusted keys
def key_list(env):
    return list(env.trust().keys().values())


def key_add(env, name, pem):
    if not isinstance(name, str) or not KEYNAME_RE.match(name):
        raise PkgError('bad-name', name=name)
    raw = parse_public_pem(pem)
    env.ensure_dirs()
    with Lock(env):
        have = env.trust().keys()
        if name in have:
            raise PkgError('key-exists', name=name)
        atomic_write('%s/%s.pub' % (env.trust_dir, name), public_pem(raw).encode('ascii'), 0o644)
    return Key(name, raw)


def key_remove(env, name):
    if not isinstance(name, str) or not KEYNAME_RE.match(name):
        raise PkgError('bad-name', name=name)
    env.ensure_dirs()
    with Lock(env):
        if name not in env.trust().keys():
            raise PkgError('no-key', name=name)
        os.unlink('%s/%s.pub' % (env.trust_dir, name))
        fsync_dir(env.trust_dir)
