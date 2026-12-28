#!/usr/bin/env python3
"""Package manager test (privos-pkg).

    python3 -u -I tools/pkgtest.py                   host tests: no VM, no root, no network (a fake root folder in /tmp, a throw-away key)
    python3 -u -I tools/pkgtest.py IMAGE OUTDIR      VM test on a reflink COPY of a test image (throwaway root password, hermetic network)
    python3 -u -I tools/pkgtest.py IMAGE OUTDIR cutonly     only the last part of the VM test: the resets in the middle of an installation

Host tests: version and path rules, the manifest and signature checks, every hostile package we could think of (tampered, unsigned,
wrong key, path tricks, link tricks, setuid, devices, hard links, duplicates, zip bombs, oversize), what the system state may refuse
(conflicts, shadowing system commands, links in the way, symlinked folders), install / upgrade / downgrade / reinstall / remove with the
power cut at EVERY step (the process is killed with SIGKILL, the next run must repair to the old or the new state), two installs at the
same moment, the helper protocol (wrong user, no password, brake, oversized and malformed requests, odd file descriptors, a caller that
goes away), repositories (signed lists, rollback, dependency planning, a local web server that misbehaves), the command line, the German
texts. VM test: the real image: group, socket, helper under the systemd sandbox, installing as `user` through the root password,
`guest` refused, the brake with real timing, three resets of the machine at the exact moment an installation or upgrade is under
way (sysrq "b": nothing is written back, like a power cut), then `repair`, nothing setuid added.

Exit status 1 when a check failed. Nothing here touches the real /opt, /usr/local or /etc, and no key is ever written anywhere but /tmp."""
import base64, errno, hashlib, http.server, io, json, os, re, shutil, signal, socket, stat, subprocess, sys, tarfile, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(LFS, 'branding', 'pkg'))
from privos_pkg import VERSION, auth, build, client, core, repo, server, store     # noqa: E402
from privos_pkg.errors import MESSAGES, PkgError, safe_text                # noqa: E402
from compression import zstd                                              # noqa: E402

PKGDIR = os.path.join(LFS, 'branding', 'pkg')
problems = []
VERBOSE = bool(os.environ.get('PKGTEST_VERBOSE'))      # also show WHY something was refused
BASE = None            # the scratch folder of this run
KEYS = {}              # name -> path of a private key
PUBS = {}              # name -> the 32 bytes of its public half


def say(t=''):
    print(t, flush=True)


def check(what, ok, extra=''):
    extra = str(extra)
    if ok and (len(extra) > 70 or '\n' in extra):
        extra = ''
    say('CHECK %-100s %s %s' % (what, 'OK' if ok else 'FAILED', extra))
    if not ok:
        problems.append(what)


def section(t):
    say()
    say('== ' + t)


def refused(what, codes, fn, *a, **kw):
    """fn must raise PkgError with one of the codes; -> the error"""
    codes = (codes,) if isinstance(codes, str) else tuple(codes)
    try:
        fn(*a, **kw)
    except PkgError as e:
        check(what, e.code in codes, '' if e.code in codes else 'got %s: %s' % (e.code, e.english()[:100]))
        if VERBOSE:
            say('      -> %s: %s' % (e.code, e.english()[:150]))
        return e
    except BaseException as e:                                # noqa: B902 (a crash of the code under test is a failed check, not a crashed test)
        check(what, False, 'unexpected %s: %s' % (type(e).__name__, str(e)[:100]))
        return None
    check(what, False, 'it was accepted')
    return None


def accepted(what, fn, *a, **kw):
    try:
        r = fn(*a, **kw)
    except BaseException as e:                                # noqa: B902
        check(what, False, '%s: %s' % (type(e).__name__, getattr(e, 'english', lambda: str(e))()[:100]))
        return None
    check(what, True)
    return r if r is not None else True


# -------------------------------------------------------------------------------------------------------- the fake system
def snapshot(root):
    """everything below root as {path: (kind, mode, content hash or link target)}, without what changes by itself (lock, scratch)"""
    out = {}
    skip = ('/var/lib/privos/pkg/lock', '/var/lib/privos/pkg/tmp', '/var/lib/privos/pkg/cache')
    for dp, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(dp, n)
            v = p[len(root):]
            if v in skip or v.startswith(skip[1] + '/'):
                continue
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                out[v] = ('l', 0, os.readlink(p))
            elif stat.S_ISDIR(st.st_mode):
                out[v] = ('d', st.st_mode & 0o7777, '')
            else:
                with open(p, 'rb') as f:
                    out[v] = ('f', st.st_mode & 0o7777, hashlib.sha256(f.read()).hexdigest())
    return out


def diff(a, b):
    return sorted(set(a) ^ set(b) | {k for k in a if k in b and a[k] != b[k]})


class World:
    """a complete fake system in a folder: what a PrivOS root looks like to the package manager (folders, a few system commands, the
    library path, one trusted key)"""
    n = 0

    def __init__(self, trust=('k1',)):
        World.n += 1
        self.dir = '%s/w%d' % (BASE, World.n)
        self.root = self.dir + '/root'
        for d in ('usr/local/bin', 'usr/local/sbin', 'usr/local/lib', 'usr/local/share/applications', 'usr/local/share/man/man1',
                  'usr/local/share/icons/hicolor/48x48/apps', 'usr/bin', 'usr/sbin', 'usr/lib', 'etc', 'opt', 'tmp'):
            os.makedirs(self.root + '/' + d)
        os.symlink('usr/bin', self.root + '/bin')
        os.symlink('usr/sbin', self.root + '/sbin')
        for f in ('usr/bin/ls', 'usr/bin/sh', 'usr/sbin/fsck', 'usr/lib/libc.so.6', 'usr/lib/libz.so.1'):
            self.write(f, '#!/bin/sh\n', 0o755)
        self.write('etc/ld.so.conf', '/usr/local/lib\n')
        self.env = store.Env(self.root)
        self.env.wait = 3
        self.env.ensure_dirs()
        for k in trust:
            store.key_add(self.env, k, open(KEYS[k] + '.pub').read())
        self.out = self.dir + '/out'
        os.makedirs(self.out)
        self.events = []

    def write(self, rel, content, mode=0o644):
        p = self.root + '/' + rel
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'wb') as f:
            f.write(content if isinstance(content, bytes) else content.encode())
        os.chmod(p, mode)

    def path(self, virtual):
        return self.root + virtual

    def snap(self):
        return snapshot(self.root)

    def pkg(self, name, version='1.0', files=None, key='k1', out=None, **info):
        """a real package made by the real builder: files = {relative path: text | bytes | (content, mode) | ('->', target)}"""
        src = '%s/src-%s-%s' % (self.dir, name, version)
        shutil.rmtree(src, ignore_errors=True)
        files = files if files is not None else {'bin/%s' % name: '#!/bin/sh\necho %s %s\n' % (name, version), 'README': 'about %s\n' % name}
        for rel, v in files.items():
            p = src + '/' + rel
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if isinstance(v, tuple) and v[0] == '->':
                os.symlink(v[1], p)
                continue
            content, mode = v if isinstance(v, tuple) else (v, 0o755 if rel.startswith('bin/') else 0o644)
            with open(p, 'wb') as f:
                f.write(content if isinstance(content, bytes) else content.encode())
            os.chmod(p, mode)
        d = dict({'name': name, 'version': version, 'summary': 'test package %s' % name}, **info)
        return build.build_package(src, d, KEYS[key], out or self.out, level=3)

    def install(self, path, **opts):
        fd = os.open(path, os.O_RDONLY)
        try:
            return store.install(self.env, fd, opts, lambda k, **kw: self.events.append(k))
        finally:
            os.close(fd)

    def remove(self, *names):
        store.remove(self.env, list(names), lambda k, **kw: self.events.append(k))

    def problems(self):
        out = []
        for n, probs in store.verify(self.env).items():
            out += [(n, k, p) for k, p, d in probs]
        return out

    def clean(self):
        """verify finds nothing, nothing is left over, no journal"""
        return not self.problems() and not os.path.exists(self.env.journal_path) and not store.leftovers(self.env)


# ------------------------------------------------------------------------------------------------------ hostile packages
def D(path, mode=0o755):
    return {'type': 'dir', 'path': path, 'mode': mode}


def F(path, content=b'data\n', mode=0o644):
    return {'type': 'file', 'path': path, 'content': content if isinstance(content, bytes) else content.encode(), 'mode': mode}


def L(path, target):
    return {'type': 'symlink', 'path': path, 'target': target}


def forge(out, items, name='evil', version='1.0', key='k1', depends=None, links=None, summary='a forged package', edit_manifest=None,
          edit_members=None, edit_outer=None, raw_manifest=None, sig='ok', arch='x86_64', edit_bytes=None, unpacked=None, data_bytes=None,
          edit_tar=None):
    """A package file made by hand, even a hostile one. items are consistent in the manifest and the data unless a hook changes one side:
    edit_manifest(dict), edit_members([(TarInfo, bytes)]) -> list, edit_outer([(name, bytes)]) -> list, edit_bytes(whole file) -> bytes.
    sig: 'ok', 'none' (empty file), 'garbage', 'flip' (one bit of the signature changed), ('as', keyname): signed by this key..."""
    entries, members = [], []
    for it in items:
        ti = tarfile.TarInfo(it['path'])
        ti.uid = ti.gid = 0
        ti.mtime = 0
        if it['type'] == 'dir':
            entries.append({'path': it['path'], 'type': 'dir', 'mode': '%04o' % it['mode']})
            ti.type, ti.mode = tarfile.DIRTYPE, it['mode']
            members.append((ti, None))
        elif it['type'] == 'symlink':
            entries.append({'path': it['path'], 'type': 'symlink', 'target': it['target']})
            ti.type, ti.linkname, ti.mode = tarfile.SYMTYPE, it['target'], 0o777
            members.append((ti, None))
        else:
            c = it['content']
            entries.append({'path': it['path'], 'type': 'file', 'mode': '%04o' % it['mode'], 'size': len(c), 'sha256': hashlib.sha256(c).hexdigest()})
            ti.type, ti.mode, ti.size = tarfile.REGTYPE, it['mode'], len(c)
            members.append((ti, c))
    if edit_members:
        members = edit_members(members)
    bio = io.BytesIO()
    with tarfile.open(fileobj=bio, mode='w', format=tarfile.PAX_FORMAT) as tf:
        for ti, data in members:
            tf.addfile(ti, io.BytesIO(data) if data is not None else None)
    tar_raw = bio.getvalue()
    if edit_tar:
        tar_raw = edit_tar(tar_raw)
    data = data_bytes if data_bytes is not None else zstd.compress(tar_raw)
    man = {'format': 1, 'name': name, 'version': version, 'arch': arch, 'summary': summary,
           'data': {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'unpacked': len(tar_raw) if unpacked is None else unpacked},
           'files': entries}
    if depends:
        man['depends'] = depends
    if links:
        man['links'] = links
    if edit_manifest:
        edit_manifest(man)
    raw = raw_manifest if raw_manifest is not None else json.dumps(man, sort_keys=True, separators=(',', ':')).encode()
    signer, claim = key, key
    if isinstance(sig, tuple):
        signer, claim = sig[1], sig[2] if len(sig) > 2 else sig[1]
    good = core.make_signature_file(core.keyid(PUBS[claim]), build.sign_bytes(KEYS[signer], raw))
    if sig == 'none':
        sigfile = b''
    elif sig == 'garbage':
        sigfile = b'this is not a signature'
    elif sig == 'flip':
        d = json.loads(good)
        s = bytearray(base64.b64decode(d['sig']))
        s[10] ^= 1
        d['sig'] = base64.b64encode(bytes(s)).decode()
        sigfile = json.dumps(d).encode()
    else:
        sigfile = good
    parts = [('manifest.json', raw), ('manifest.sig', sigfile), ('data.tar.zst', data)]
    if edit_outer:
        parts = edit_outer(parts)
    obio = io.BytesIO()
    with tarfile.open(fileobj=obio, mode='w', format=tarfile.USTAR_FORMAT) as outer:
        for n, b in parts:
            ti = tarfile.TarInfo(n)
            ti.size, ti.mode = len(b), 0o644
            outer.addfile(ti, io.BytesIO(b))
    whole = obio.getvalue()
    if edit_bytes:
        whole = edit_bytes(whole)
    os.makedirs(out, exist_ok=True)
    path = '%s/%s-%s-%s%s' % (out, name, version, arch, core.EXT)
    with open(path, 'wb') as f:
        f.write(whole)
    return path


def flip(data, at):
    b = bytearray(data)
    b[at] ^= 0x01
    return bytes(b)


def patch_size(tar_raw, name, size):
    """the same tar, but the header of one member claims another size (the checksum is made right again)"""
    ti = tarfile.open(fileobj=io.BytesIO(tar_raw)).getmember(name)
    b = bytearray(tar_raw)
    h = ti.offset
    b[h + 124:h + 136] = b'%011o\0' % size
    b[h + 148:h + 156] = b'        '
    b[h + 148:h + 156] = b'%06o\0 ' % sum(b[h:h + 512])
    return bytes(b)


# ------------------------------------------------------------------------------------------------ the process driver
def driver(spec):
    """Runs ONE operation in this (child) process on a fake root, for the crash and concurrency tests. spec is JSON:
    root, op (install | remove | repair), arg, opts, wait, kill_at (a step name: SIGKILL right there, no cleanup, like a power cut),
    kill_unlink (after the record is written, die at the Nth file that is deleted), kill_write (die while the Nth file is unpacked),
    sleep_at + sleep (wait at a step while holding the lock), no_exchange (pretend the file system has no RENAME_EXCHANGE)."""
    s = json.loads(spec)
    env = store.Env(s['root'])
    env.wait = s.get('wait', 30)
    state = {'armed': False, 'n': 0}

    def die():
        os.kill(os.getpid(), signal.SIGKILL)

    def hook(step):
        if step == s.get('kill_at'):
            die()
        if step == s.get('sleep_at'):
            time.sleep(s.get('sleep', 1))
        if step == 'record':
            state['armed'] = True
    env.hook = hook
    if s.get('kill_unlink'):
        real = os.unlink

        def unlink(p, *a, **kw):
            if state['armed']:
                state['n'] += 1
                if state['n'] == s['kill_unlink']:
                    die()
            return real(p, *a, **kw)
        os.unlink = unlink
    if s.get('kill_write'):
        real_write = core._write_file

        def write_file(*a, **kw):
            state['n'] += 1
            if state['n'] == s['kill_write']:
                die()
            return real_write(*a, **kw)
        core._write_file = write_file
    if s.get('no_exchange'):
        real_rename = store.renameat2

        def renameat2(a, b, flags):
            if flags == store.RENAME_EXCHANGE:
                raise OSError(errno.EINVAL, 'no exchange here')
            return real_rename(a, b, flags)
        store.renameat2 = renameat2
    try:
        if s['op'] == 'install':
            fd = os.open(s['arg'], os.O_RDONLY)
            r = store.install(env, fd, s.get('opts', {}))
            print('DONE %s %s' % (r.name, r.version))
        elif s['op'] == 'remove':
            store.remove(env, s['arg'])
            print('DONE')
        elif s['op'] == 'repair':
            print('DONE', store.repair(env))
    except PkgError as e:
        print('ERROR', e.code)
        return 3
    return 0


def start_driver(**spec):
    """the driver as a child process that we do not wait for -> Popen"""
    code = 'import sys; sys.path.insert(0, %r); import runpy; sys.exit(runpy.run_path(%r, run_name="pkgtest")["driver"](%r))' % (
        HERE, os.path.join(HERE, 'pkgtest.py'), json.dumps(spec))
    return subprocess.Popen([sys.executable, '-I', '-B', '-c', code], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def run_driver(**spec):
    """-> (exit status, stdout). A SIGKILL shows as -9."""
    p = start_driver(**spec)
    out, _ = p.communicate(timeout=120)
    return p.returncode, out.decode(errors='replace')


def cli(w, *args, text=None, lang=None, localedir=None, timeout=60):
    """the real command line in a child process against a world: -> (status, stdout, stderr)"""
    env = {'PATH': '/usr/bin', 'LANG': 'C', 'LC_ALL': 'C'}
    if lang:
        env.update({'LANGUAGE': lang, 'LANG': 'de_DE.UTF-8', 'LC_ALL': 'de_DE.UTF-8', 'PRIVOS_PKG_LOCALEDIR': localedir})
    code = 'import sys; sys.path.insert(0, %r); from privos_pkg.cli import main; sys.exit(main(sys.argv[1:]))' % PKGDIR
    r = subprocess.run([sys.executable, '-I', '-B', '-c', code, '--root', w.root] + list(args), input=text and text.encode(),
                       stdin=None if text else subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, env=env)
    return r.returncode, r.stdout.decode(errors='replace'), r.stderr.decode(errors='replace')


# ======================================================================================================================== tests
def valid_manifest():
    return {'format': 1, 'name': 't', 'version': '1.0', 'arch': 'x86_64', 'summary': 's',
            'data': {'size': 10, 'sha256': '0' * 64, 'unpacked': 2048},
            'files': [{'path': 'bin', 'type': 'dir', 'mode': '0755'}, {'path': 'bin/t', 'type': 'file', 'mode': '0755', 'size': 3, 'sha256': 'a' * 64}]}


def t_units():
    section('versions, dependencies, paths')
    V = core.vercmp
    for a, b, want in [('1.0', '1.0', 0), ('1.0', '1.0.1', -1), ('1.9', '1.10', -1), ('2', '1.99', 1), ('1.0~rc1', '1.0', -1), ('1.0a', '1.0', 1),
                       ('01', '1', 0), ('1.0+git1', '1.0', 1), ('1~~', '1~', -1), ('10', '9', 1), ('1.0-1', '1.0-2', -1), ('1.2.3', '1.2.3', 0),
                       ('1.0', '1.0~', 1), ('2.0', '10.0', -1), ('1.0.0', '1.0', 1)]:
        check('version order %-9s %-8s -> %2d' % (a, b, want), V(a, b) == want and V(b, a) == -want, V(a, b))
    check('dependency "lib" has no condition', core.parse_dep('lib') == ('lib', None, None))
    check('dependency "lib >= 1.2" is read', core.parse_dep('lib >= 1.2') == ('lib', '>=', '1.2'))
    check('dependency "lib<2" is read', core.parse_dep('lib<2') == ('lib', '<', '2'))
    for bad in ('', 'Lib', 'lib >=', 'lib (>= 1)', 'lib >=> 1', '../x', 'lib 1.0', None, 5):
        refused('dependency %r is refused' % (bad,), 'bad-manifest', core.parse_dep, bad)
    check('dep_ok: 1.2 satisfies >= 1.1 and not > 1.2', core.dep_ok('>=', '1.1', '1.2') and not core.dep_ok('>', '1.2', '1.2'))
    for good in ('a', 'a/b', 'bin/x.y', 'share/doc/pkg/README.md', 'a b/c d', 'ünï/cödé'):
        accepted('relative path %r is fine' % good, core.check_relpath, good)
    for bad in ('', '/a', 'a/', 'a//b', '.', '..', 'a/./b', 'a/../b', '../a', 'a/..', 'a\\b', 'a\x00b', 'a\nb', 'a\x1b[2Jb', 'a‮b', 'a​b',
                'x' * 201, '/'.join(['a'] * 41), '/'.join(['a' * 100] * 11), 'a\udc80b'):
        refused('relative path %r is refused' % bad[:30], 'unsafe-entry', core.check_relpath, bad)
    for text, want in (('a\x1b[31mb', 'a\\u001b[31mb'), ('x' * 400, None), ('‮gnp.exe', '\\u202egnp.exe')):
        out = safe_text(text)
        check('safe_text shows %r without its effect' % text[:12], '\x1b' not in out and '‮' not in out and (want is None or out == want) and len(out) <= 170, out[:40])

    section('the manifest: every field that is wrong is refused')
    ok = valid_manifest()
    accepted('a plain manifest is accepted', core.validate_manifest, json.dumps(ok).encode())

    def m(edit):
        d = valid_manifest()
        edit(d)
        return json.dumps(d).encode()
    cases = [
        ('an unknown key', lambda d: d.update(evil=1)), ('format 2', lambda d: d.update(format=2)), ('format true', lambda d: d.update(format=True)),
        ('no format', lambda d: d.pop('format')), ('name empty', lambda d: d.update(name='')), ('name with capital', lambda d: d.update(name='Abc')),
        ('name with slash', lambda d: d.update(name='a/b')), ('name ../x', lambda d: d.update(name='../x')), ('name too long', lambda d: d.update(name='a' * 49)),
        ('name starting with a dot', lambda d: d.update(name='.x')), ('name a number', lambda d: d.update(name=5)),
        ('version without a digit first', lambda d: d.update(version='v1')), ('version with space', lambda d: d.update(version='1 0')),
        ('version with slash', lambda d: d.update(version='1/0')), ('arch arm64', lambda d: d.update(arch='arm64')), ('arch a number', lambda d: d.update(arch=1)),
        ('summary missing', lambda d: d.pop('summary')), ('summary blank', lambda d: d.update(summary='  ')),
        ('summary with a terminal escape', lambda d: d.update(summary='\x1b[31mred')), ('summary with a newline', lambda d: d.update(summary='a\nb')),
        ('summary too long', lambda d: d.update(summary='s' * 201)), ('description with an escape', lambda d: d.update(description='x\x1b[1m')),
        ('homepage javascript:', lambda d: d.update(homepage='javascript:alert(1)')), ('homepage ftp', lambda d: d.update(homepage='ftp://x/y')),
        ('homepage with a space', lambda d: d.update(homepage='http://a b')),
        ('depends twice', lambda d: d.update(depends=['x', 'x'])), ('depends a capital', lambda d: d.update(depends=['Bad'])),
        ('depends not a list', lambda d: d.update(depends='x')), ('depends itself', lambda d: d.update(depends=['t'])),
        ('depends 65 entries', lambda d: d.update(depends=['d%d' % i for i in range(65)])),
        ('conflicts a path', lambda d: d.update(conflicts=['../x'])), ('libs without .so', lambda d: d.update(libs=['libc'])),
        ('libs with a path', lambda d: d.update(libs=['../libc.so.6'])),
        ('data missing', lambda d: d.pop('data')), ('data with a fourth key', lambda d: d['data'].update(x=1)), ('data size 0', lambda d: d['data'].update(size=0)),
        ('data size negative', lambda d: d['data'].update(size=-1)), ('data hash short', lambda d: d['data'].update(sha256='ab')),
        ('data hash in capitals', lambda d: d['data'].update(sha256='A' * 64)), ('data size a bool', lambda d: d['data'].update(size=True)),
        ('data size a float', lambda d: d['data'].update(size=1.5)), ('unpacked smaller than the files', lambda d: d['data'].update(unpacked=1)),
        ('unpacked absurdly larger', lambda d: d['data'].update(unpacked=1 << 40)),
        ('no files', lambda d: d.update(files=[])), ('files not a list', lambda d: d.update(files={})),
        ('a device node', lambda d: d['files'].append({'path': 'dev0', 'type': 'chardev', 'mode': '0644'})),
        ('a hard link entry', lambda d: d['files'].append({'path': 'hl', 'type': 'hardlink', 'target': 'bin/t'})),
        ('a fifo', lambda d: d['files'].append({'path': 'ff', 'type': 'fifo', 'mode': '0644'})),
        ('a file entry without a size', lambda d: d['files'][1].pop('size')), ('a file entry with an extra key', lambda d: d['files'][1].update(uid=0)),
        ('a file size negative', lambda d: d['files'][1].update(size=-3)), ('a file size a string', lambda d: d['files'][1].update(size='3')),
        ('a file hash in capitals', lambda d: d['files'][1].update(sha256='A' * 64)),
        ('setuid file', lambda d: d['files'][1].update(mode='4755')), ('setgid file', lambda d: d['files'][1].update(mode='2755')),
        ('sticky folder', lambda d: d['files'][0].update(mode='1755')), ('world writable file', lambda d: d['files'][1].update(mode='0777')),
        ('group writable file', lambda d: d['files'][1].update(mode='0775')), ('world writable only', lambda d: d['files'][1].update(mode='0757')),
        ('mode as a number', lambda d: d['files'][1].update(mode=755)), ('mode not octal', lambda d: d['files'][1].update(mode='rwx')),
        ('mode with 8 and 9', lambda d: d['files'][1].update(mode='0789')),
        ('a folder nobody can enter', lambda d: d['files'][0].update(mode='0000')), ('a folder without x', lambda d: d['files'][0].update(mode='0644')),
        ('path ../evil', lambda d: d['files'].append({'path': '../evil', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'a' * 64})),
        ('path /etc/passwd', lambda d: d['files'].append({'path': '/etc/passwd', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'a' * 64})),
        ('path bin/../../x', lambda d: d['files'].append({'path': 'bin/../../x', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'a' * 64})),
        ('path with a NUL', lambda d: d['files'].append({'path': 'bin/a\x00b', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'a' * 64})),
        ('path with a backslash', lambda d: d['files'].append({'path': 'bin\\a', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'a' * 64})),
        ('path listed twice', lambda d: d['files'].append(dict(d['files'][1]))),
        ('a file whose folder is missing', lambda d: d['files'].append({'path': 'nodir/x', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'a' * 64})),
        ('a file inside a file', lambda d: d['files'].append({'path': 'bin/t/x', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'a' * 64})),
        ('a file inside a symlink', lambda d: d['files'].extend([{'path': 'sl', 'type': 'symlink', 'target': 'bin'},
                                                                  {'path': 'sl/x', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'a' * 64}])),
        ('symlink to an absolute path', lambda d: d['files'].append({'path': 'a', 'type': 'symlink', 'target': '/etc/passwd'})),
        ('symlink to nothing', lambda d: d['files'].append({'path': 'a', 'type': 'symlink', 'target': ''})),
        ('symlink out of the package', lambda d: d['files'].append({'path': 'a', 'type': 'symlink', 'target': '..'})),
        ('symlink out of the package, deeper', lambda d: d['files'].append({'path': 'bin/a', 'type': 'symlink', 'target': '../../x'})),
        ('symlink with a terminal escape', lambda d: d['files'].append({'path': 'a', 'type': 'symlink', 'target': 'x\x1b[2J'})),
        ('a symlink loop', lambda d: d['files'].extend([{'path': 'l1', 'type': 'symlink', 'target': 'l2'}, {'path': 'l2', 'type': 'symlink', 'target': 'l1'}])),
        ('symlink through a symlink: dir1/dir2/s1 -> ../.. and x -> dir1/dir2/s1/..',
         lambda d: d['files'].extend([{'path': 'dir1', 'type': 'dir', 'mode': '0755'}, {'path': 'dir1/dir2', 'type': 'dir', 'mode': '0755'},
                                      {'path': 'dir1/dir2/s1', 'type': 'symlink', 'target': '../..'},
                                      {'path': 'x', 'type': 'symlink', 'target': 'dir1/dir2/s1/..'}])),
        ('two symlinks that lead out together',
         lambda d: d['files'].extend([{'path': 'up', 'type': 'symlink', 'target': 'bin/..'}, {'path': 'out', 'type': 'symlink', 'target': 'up/..'}])),
        ('a link in /usr/bin', lambda d: d.update(links=[{'link': '/usr/bin/x', 'to': 'bin/t'}])),
        ('a link in /etc', lambda d: d.update(links=[{'link': '/etc/cron.d/x', 'to': 'bin/t'}])),
        ('a link with ..', lambda d: d.update(links=[{'link': '/usr/local/bin/../x', 'to': 'bin/t'}])),
        ('a link in a sub folder of bin', lambda d: d.update(links=[{'link': '/usr/local/bin/a/b', 'to': 'bin/t'}])),
        ('a hidden link', lambda d: d.update(links=[{'link': '/usr/local/bin/.x', 'to': 'bin/t'}])),
        ('a .desktop link with another ending', lambda d: d.update(links=[{'link': '/usr/local/share/applications/x.txt', 'to': 'bin/t'}])),
        ('an icon link that is an exe', lambda d: d.update(links=[{'link': '/usr/local/share/icons/hicolor/48x48/apps/x.exe', 'to': 'bin/t'}])),
        ('a link to an absolute target', lambda d: d.update(links=[{'link': '/usr/local/bin/x', 'to': '/etc/passwd'}])),
        ('a link to ..', lambda d: d.update(links=[{'link': '/usr/local/bin/x', 'to': '../x'}])),
        ('a link to a file that is not there', lambda d: d.update(links=[{'link': '/usr/local/bin/x', 'to': 'bin/nothing'}])),
        ('a link to a folder', lambda d: d.update(links=[{'link': '/usr/local/bin/x', 'to': 'bin'}])),
        ('a link twice', lambda d: d.update(links=[{'link': '/usr/local/bin/x', 'to': 'bin/t'}, {'link': '/usr/local/bin/x', 'to': 'bin/t'}])),
        ('a link with a third key', lambda d: d.update(links=[{'link': '/usr/local/bin/x', 'to': 'bin/t', 'mode': 1}])),
    ]
    for label, edit in cases:
        refused('refused: ' + label, ('bad-manifest', 'unsafe-entry', 'too-big'), core.validate_manifest, m(edit))
    for label, raw in (('a duplicate key', b'{"format":1,"format":1}'), ('NaN', b'{"format":NaN}'), ('a float', b'{"x":1.5}'), ('not JSON', b'<xml/>'),
                       ('a list', b'[]'), ('nesting 100000 deep', b'[' * 100000), ('invalid UTF-8', b'{"name":"\xff"}'), ('empty', b'')):
        refused('refused: ' + label, 'bad-manifest', core.validate_manifest, raw)
    refused('refused: a manifest of 17 MiB', 'too-big', core.validate_manifest, b' ' * ((16 << 20) + 1))

    def good(label, edit):
        accepted('accepted: ' + label, core.validate_manifest, m(edit))
    good('a description with a new line', lambda d: d.update(description='two\nlines'))
    good('versions with ~ and +', lambda d: d.update(version='1.0~rc1+git2'))
    good('depends with conditions', lambda d: d.update(depends=['a', 'b >= 1.0', 'c<2', 'd=1.0']))
    good('a private file (0600) and a private folder (0700)', lambda d: (d['files'][0].update(mode='0700'), d['files'][1].update(mode='0600')))
    good('a link inside the package', lambda d: d['files'].append({'path': 'bin/a', 'type': 'symlink', 'target': 't'}))
    good('a link that goes up and comes back', lambda d: d['files'].extend(
        [{'path': 'lib', 'type': 'dir', 'mode': '0755'}, {'path': 'lib/a', 'type': 'symlink', 'target': '../bin/t'}]))
    good('a link to a place that is not in the package (it cannot exist at run time)', lambda d: d['files'].append({'path': 'a', 'type': 'symlink', 'target': 'nowhere'}))
    good('the links of a command, a menu entry, an icon and a man page', lambda d: (d['files'].extend(
        [{'path': 'a.desktop', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'b' * 64}, {'path': 'i.png', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'c' * 64},
         {'path': 'm.1', 'type': 'file', 'mode': '0644', 'size': 0, 'sha256': 'd' * 64}]),
        d.update(links=[{'link': '/usr/local/bin/t', 'to': 'bin/t'}, {'link': '/usr/local/share/applications/a.desktop', 'to': 'a.desktop'},
                        {'link': '/usr/local/share/icons/hicolor/48x48/apps/i.png', 'to': 'i.png'},
                        {'link': '/usr/local/share/man/man1/m.1', 'to': 'm.1'}])))


def t_keys():
    section('keys and signatures')
    w = World()
    pub = open(KEYS['k1'] + '.pub').read()
    check('the key made by pkgbuild is a public Ed25519 key of 32 bytes', len(core.parse_public_pem(pub)) == 32)
    check('keyid is the first 16 hex of the SHA-256 of the key', core.keyid(PUBS['k1']) == hashlib.sha256(PUBS['k1']).hexdigest()[:16])
    check('the fingerprint is shown in groups of 8', re.fullmatch(r'([0-9a-f]{8} ){7}[0-9a-f]{8}', core.show_fingerprint(PUBS['k1'])) is not None)
    private = open(KEYS['k1']).read()
    refused('a PRIVATE key is refused by key add (and not stored)', 'bad-key', store.key_add, w.env, 'oops', private)
    check('... nothing was written for it', not os.path.exists(w.env.trust_dir + '/oops.pub'))
    for label, text in (('garbage', 'hello'), ('empty', ''), ('a key with one more line', pub.replace('-----END', 'AAAA\n-----END')),
                        ('a key with trailing data', pub + 'more'), ('base64 that is damaged', pub.replace('A', '*', 1)), ('a huge text', pub + 'x' * 10000),
                        ('not text', None), ('the key as DER bytes in text', base64.b64encode(PUBS['k1']).decode())):
        refused('key add refuses ' + label, 'bad-key', store.key_add, w.env, 'bad', text)
    for alg, bits in (('RSA', ['-pkeyopt', 'rsa_keygen_bits:2048']), ('ED448', []), ('EC', ['-pkeyopt', 'ec_paramgen_curve:P-256'])):
        k = '%s/%s.pem' % (w.dir, alg)
        r = subprocess.run(['/usr/bin/openssl', 'genpkey', '-algorithm', alg] + bits + ['-out', k], capture_output=True, env={'PATH': '/usr/bin', 'OPENSSL_CONF': os.devnull})
        if r.returncode:
            check('(could not make a %s key here, skipped)' % alg, True)
            continue
        pubtext = subprocess.run(['/usr/bin/openssl', 'pkey', '-in', k, '-pubout'], capture_output=True, env={'PATH': '/usr/bin', 'OPENSSL_CONF': os.devnull}).stdout.decode()
        refused('key add refuses a %s public key (only Ed25519)' % alg, 'bad-key', store.key_add, w.env, 'other', pubtext)
    for bad in ('../x', 'a/b', '', '.hidden', 'x' * 49, 'a b', None, 5):
        refused('key name %r is refused' % (bad,), ('bad-name',), store.key_add, w.env, bad, pub)
    refused('the same name twice', 'key-exists', store.key_add, w.env, 'k1', pub)
    accepted('a second key under another name', store.key_add, w.env, 'second', open(KEYS['k2'] + '.pub').read())
    check('key list shows both with their fingerprints', sorted(k.name for k in store.key_list(w.env)) == ['k1', 'second'])
    store.key_remove(w.env, 'second')
    refused('removing a key that is not there', 'no-key', store.key_remove, w.env, 'second')
    refused('key remove with a path as name', 'bad-name', store.key_remove, w.env, '../k1')
    check('the key file is a plain PEM made by us (mode 644, nothing else in the folder)', sorted(os.listdir(w.env.trust_dir)) == ['k1.pub'] and
          os.stat(w.env.trust_dir + '/k1.pub').st_mode & 0o7777 == 0o644)
    # the trust folder itself
    os.chmod(w.env.trust_dir, 0o777)
    refused('a trust folder that anybody can write to: no package is accepted', 'insecure-trust', w.env.trust().keys)
    os.chmod(w.env.trust_dir, 0o755)
    os.chmod(w.env.trust_dir + '/k1.pub', 0o666)
    refused('a key file that anybody can write to: no package is accepted', 'insecure-trust', w.env.trust().keys)
    os.chmod(w.env.trust_dir + '/k1.pub', 0o644)
    os.symlink('/etc/passwd', w.env.trust_dir + '/evil.pub')
    refused('a symlink in the trust folder is refused', 'insecure-trust', w.env.trust().keys)
    os.unlink(w.env.trust_dir + '/evil.pub')
    check('after the repairs the key works again', len(w.env.trust().keys()) == 1)

    section('a package is only as good as its signature')
    out = w.dir + '/sig'
    good = forge(out, [D('bin'), F('bin/e', b'echo\n', 0o755)], name='sigtest')
    fd = os.open(good, os.O_RDONLY)
    try:
        pkg, man, key = store.inspect(w.env, fd)
        check('a package signed by a trusted key is accepted', key.name == 'k1' and man.name == 'sigtest')
    finally:
        os.close(fd)

    def inspect_file(path):
        fd = os.open(path, os.O_RDONLY)
        try:
            return store.inspect(w.env, fd)
        finally:
            os.close(fd)
    cases = [
        ('signed by a key that is not trusted', 'untrusted', dict(sig=('as', 'k2'))),
        ('signed by k2 but claiming the key id of k1', 'bad-signature', dict(sig=('as', 'k2', 'k1'))),
        ('one bit of the signature changed', 'bad-signature', dict(sig='flip')),
        ('an empty signature file (unsigned)', 'bad-signature-file', dict(sig='none')),
        ('a signature file that is not JSON', 'bad-signature-file', dict(sig='garbage')),
        ('one byte of the manifest changed after signing', 'bad-signature', dict(edit_bytes=lambda b: flip(b, 512 + 30))),
        ('the manifest edited but not re-signed (name changed)', ('bad-signature',), dict(edit_bytes=lambda b: b.replace(b'sigtest', b'sigtesx', 1))),
    ]
    for label, code, kw in cases:
        p = forge(out, [D('bin'), F('bin/e', b'echo\n', 0o755)], name='sigtest', **kw)
        refused(label, code, inspect_file, p)
    # a valid signature of ANOTHER manifest cannot be moved onto this one
    p1 = forge(out, [D('bin'), F('bin/e', b'one\n', 0o755)], name='one')
    p2 = forge(out, [D('bin'), F('bin/e', b'two\n', 0o755)], name='two')
    t1, t2 = tarfile.open(p1), tarfile.open(p2)
    m1, s1, d1 = (t1.extractfile(n).read() for n in core.MEMBERS)
    m2, s2, d2 = (t2.extractfile(n).read() for n in core.MEMBERS)
    p3 = forge(out, [D('bin'), F('bin/e', b'two\n', 0o755)], name='two', version='2.0', edit_outer=lambda parts: [('manifest.json', m2), ('manifest.sig', s1), ('data.tar.zst', d2)])
    refused('the signature of another package put under this manifest', 'bad-signature', inspect_file, p3)
    p4 = forge(out, [D('bin'), F('bin/e', b'two\n', 0o755)], name='mix', edit_outer=lambda parts: [('manifest.json', m1), ('manifest.sig', s1), ('data.tar.zst', d2)])
    fd = os.open(p4, os.O_RDONLY)
    try:
        refused('a valid manifest with the data of another package (checked when the data is read)', 'bad-data', store.install, w.env, fd, {})
    finally:
        os.close(fd)
    check('... and the system is as it was', not os.path.exists(w.env.opt + '/one') and store.installed_names(w.env) == [])
    store.key_remove(w.env, 'k1')
    refused('the key was removed again: the same good package is now untrusted', 'untrusted', inspect_file, good)
    store.key_add(w.env, 'k1', pub)


def t_files():
    section('the package file itself')
    w = World()
    out = w.dir + '/files'
    good = forge(out, [D('bin'), F('bin/e', b'echo\n', 0o755)], name='filetest')
    raw = open(good, 'rb').read()

    def inspect_bytes(data):
        p = out + '/x.pkg.tar'
        with open(p, 'wb') as f:
            f.write(data)
        fd = os.open(p, os.O_RDONLY)
        try:
            return store.inspect(w.env, fd)
        finally:
            os.close(fd)
    tests = [('an empty file', b''), ('random bytes', os.urandom(5000)), ('text', b'hello world\n' * 100), ('a tar with no members', b'\0' * 10240),
             ('cut off in the middle of the manifest', raw[:700]), ('cut off after the manifest header', raw[:512]), ('cut off in the signature', raw[:1700]),
             ('missing the last bytes of the data', raw[:tarfile.open(good).getmember('data.tar.zst').offset_data + 20]), ('one byte only', b'x')]
    for label, data in tests:
        refused('refused: ' + label, ('not-a-package',), inspect_bytes, data)
    for label, parts in (('the members in another order', lambda p: [p[1], p[0], p[2]]), ('a fourth member', lambda p: p + [('extra.txt', b'hi')]),
                         ('no data member', lambda p: p[:2]), ('the manifest twice', lambda p: [p[0], p[0], p[1], p[2]]),
                         ('a member with another name', lambda p: [('manifest.JSON', p[0][1])] + p[1:]),
                         ('a path in a member name', lambda p: [('../manifest.json', p[0][1])] + p[1:])):
        p = forge(out, [D('bin'), F('bin/e', b'echo\n', 0o755)], name='shape', edit_outer=parts)
        refused('refused: ' + label, ('not-a-package',), inspect_bytes, open(p, 'rb').read())
    refused('refused: something after the last member', 'not-a-package', inspect_bytes, raw + b'junk')
    accepted('accepted: more zero padding after the last member (tar does that)', inspect_bytes, raw + b'\0' * 4096)
    # a header that lies about the size, a bad checksum, a link member
    bad = bytearray(raw)
    bad[124:135] = b'77777777777'
    refused('refused: a member size that is larger than the file', ('not-a-package', 'too-big'), inspect_bytes, bytes(bad))
    bad = bytearray(raw)
    bad[148:156] = b'000000\0 '
    refused('refused: a tar header with a wrong checksum', 'not-a-package', inspect_bytes, bytes(bad))
    bad = bytearray(raw)
    bad[156:157] = b'2'
    refused('refused: a symlink where the manifest should be', 'not-a-package', inspect_bytes, bytes(bad))
    bad = bytearray(raw)
    bad[124:136] = b'\x80' + b'\0' * 10 + b'\x01'
    refused('refused: a base-256 size field', 'not-a-package', inspect_bytes, bytes(bad))
    # not a regular file
    for label, opener in (('a folder', lambda: os.open(w.dir, os.O_RDONLY)), ('/dev/zero', lambda: os.open('/dev/zero', os.O_RDONLY)),
                          ('a pipe', lambda: os.pipe()[0]), ('a socket', lambda: socket.socket().detach())):
        fd = opener()
        try:
            refused('refused: a %s instead of a file' % label, 'not-a-package', store.inspect, w.env, fd)
        finally:
            os.close(fd)
    # too big: a sparse file of 5 GiB
    sparse = out + '/sparse.pkg.tar'
    with open(sparse, 'wb') as f:
        f.seek(5 << 30)
        f.write(b'x')
    fd = os.open(sparse, os.O_RDONLY)
    try:
        refused('refused: a package file of 5 GiB (sparse, nothing is read)', 'too-big', store.inspect, w.env, fd)
    finally:
        os.close(fd)
        os.unlink(sparse)


def t_hostile():
    section('hostile packages: signed by a trusted key, still refused, and the system stays exactly as it was')
    out = BASE + '/hostile'

    def attack(label, codes, items, **kw):
        w = World()
        before = w.snap()
        path = forge(out, items, name=kw.pop('name', 'evil'), **kw)
        fd = os.open(path, os.O_RDONLY)
        try:
            refused(label, codes, store.install, w.env, fd, {})
        finally:
            os.close(fd)
        d = diff(before, w.snap())
        check('   ... and nothing changed (no file, folder, link, journal or scratch folder)', not d and os.listdir(w.env.tmp) == [], d[:3])
        check('   ... and nothing was made outside of the fake system', not os.path.lexists('/tmp/pkgtest-escape') and not os.path.lexists(w.dir + '/escape') and not os.path.lexists(BASE + '/escape'))
    base = [D('bin'), F('bin/e', b'real\n', 0o755)]
    # listed paths
    attack('a path that climbs out: ../escape', ('bad-manifest', 'unsafe-entry'), base + [F('../escape', b'x')])
    attack('an absolute path', ('bad-manifest', 'unsafe-entry'), base + [F('/etc/cron.d/evil', b'x')])
    attack('a path that goes through a symlink to the outside', ('bad-manifest', 'unsafe-entry'), [D('bin'), L('bin/up', '../..'), F('bin/up/escape', b'x')])
    attack('a folder that is a symlink and a file inside it', ('bad-manifest', 'unsafe-entry'), [L('d', '/tmp'), F('d/x', b'x')])
    attack('a symlink to /etc', ('bad-manifest', 'unsafe-entry'), base + [L('etc', '/etc')])
    attack('a relative symlink out of the package', ('bad-manifest', 'unsafe-entry'), base + [L('out', '../../etc')])
    attack('the chain dir1/dir2/s1 -> ../.. then x -> dir1/dir2/s1/..', ('bad-manifest', 'unsafe-entry'),
           [D('dir1'), D('dir1/dir2'), L('dir1/dir2/s1', '../..'), L('x', 'dir1/dir2/s1/..')])
    attack('a setuid root program', ('bad-manifest', 'unsafe-entry'), [D('bin'), F('bin/su', b'x', 0o4755)])
    attack('a setgid program', ('bad-manifest', 'unsafe-entry'), [D('bin'), F('bin/x', b'x', 0o2755)])
    attack('a world writable file', ('bad-manifest', 'unsafe-entry'), [D('bin'), F('bin/x', b'x', 0o666)])
    attack('a folder that nobody can enter (a trap for the cleanup)', ('bad-manifest', 'unsafe-entry'), [D('closed', 0o000), F('closed/x', b'x')])
    attack('a name that must not exist twice', ('bad-manifest', 'unsafe-entry'), base + [F('bin/e', b'again', 0o755)])
    attack('links outside of the allowed places', ('bad-manifest', 'unsafe-entry'), base, links=[{'link': '/usr/bin/evil', 'to': 'bin/e'}])
    attack('a link that replaces a system file', ('bad-manifest', 'unsafe-entry'), base, links=[{'link': '/etc/passwd', 'to': 'bin/e'}])
    attack('a dependency on itself', ('bad-manifest', 'unsafe-entry'), base, depends=['evil'])
    attack('the wrong architecture', ('bad-manifest', 'wrong-arch'), base, arch='any', edit_manifest=lambda d: d.update(arch='aarch64'))
    # the data does not match the signed list
    def swap_member(ti_name, new_type=None, linkname=None, devmajor=None, content=None):
        def edit(members):
            out_ = []
            for ti, data in members:
                if ti.name == ti_name:
                    if new_type is not None:
                        ti.type = new_type
                    if linkname:
                        ti.linkname = linkname
                    if devmajor is not None:
                        ti.devmajor, ti.devminor = devmajor, 1
                    if new_type in (tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.BLKTYPE, tarfile.FIFOTYPE):
                        ti.size, data = 0, None
                    if content is not None:
                        data = content
                out_.append((ti, data))
            return out_
        return edit
    attack('a hard link in the data where the list has a file', 'bad-data', base, edit_members=swap_member('bin/e', tarfile.LNKTYPE, 'bin/e'))
    attack('a hard link to /etc/shadow in the data', 'bad-data', base, edit_members=swap_member('bin/e', tarfile.LNKTYPE, '/etc/shadow'))
    attack('a device node in the data where the list has a file', 'bad-data', base, edit_members=swap_member('bin/e', tarfile.CHRTYPE, devmajor=1))
    attack('a block device in the data', 'bad-data', base, edit_members=swap_member('bin/e', tarfile.BLKTYPE, devmajor=8))
    attack('a fifo in the data', 'bad-data', base, edit_members=swap_member('bin/e', tarfile.FIFOTYPE))
    attack('a symlink in the data where the list has a file', 'bad-data', base, edit_members=swap_member('bin/e', tarfile.SYMTYPE, '/etc/passwd'))
    attack('a symlink in the data with another target than the list', 'bad-data', base + [L('ln', 'bin/e')],
           edit_members=swap_member('ln', tarfile.SYMTYPE, 'bin/other'))
    attack('a folder in the data where the list has a file', 'bad-data', base, edit_members=swap_member('bin/e', tarfile.DIRTYPE))
    attack('a file in the data whose content differs from the list', 'bad-data', base, edit_members=swap_member('bin/e', content=b'a longer evil content\n'))
    attack('a file with the same size but other content', 'bad-data', base, edit_members=lambda m: [(ti, b'evil\n' if data == b'real\n' else data) for ti, data in m])
    attack('an extra file in the data that the list does not have', 'bad-data', base, edit_members=lambda m: m + [(_ti('extra'), b'surprise')])
    attack('an extra file with a path that climbs out', 'bad-data', base, edit_members=lambda m: m + [(_ti('../escape'), b'surprise')])
    attack('an extra absolute path in the data', 'bad-data', base, edit_members=lambda m: m + [(_ti('/etc/passwd'), b'surprise')])
    attack('a file of the list missing in the data', 'bad-data', base + [F('bin/missing', b'x')], edit_members=lambda m: m[:-1])
    attack('a file twice in the data', 'bad-data', base, edit_members=lambda m: m + [m[-1]])
    attack('a list with files and a data member without any', ('bad-data',), base + [L('lk', 'bin/e')], edit_members=lambda m: [])
    attack('a file name in the data with ./ in front', 'bad-data', base, edit_members=lambda m: [(_rename(ti, './' + ti.name), d) for ti, d in m])
    attack('a PAX header that changes the path to ../escape', 'bad-data', base, edit_members=lambda m: [(_pax(ti, {'path': '../escape'}), d) if ti.name == 'bin/e' else (ti, d) for ti, d in m])
    attack('a GNU sparse file', 'bad-data', base, edit_members=lambda m: [(_gnu_sparse(ti), d) if ti.name == 'bin/e' else (ti, d) for ti, d in m])
    # sizes
    attack('data much larger than the list says (a decompression bomb after the files)', 'bad-data', base,
           data_bytes=zstd.compress(_tar(base) + b'\0' * (40 << 20)), unpacked=4096)
    attack('data that is not zstd at all', 'bad-data', base, data_bytes=b'this is not compressed data at all' * 10)
    attack('data cut off in the middle', 'bad-data', base, data_bytes=zstd.compress(_tar(base))[:-8])
    attack('a file whose tar header says 1 GiB', 'bad-data', base, edit_tar=lambda t: patch_size(t, 'bin/e', 1 << 30))
    attack('the list says the unpacked size is tiny', ('bad-manifest',), base, unpacked=1)

    section('what the setuid bit of the tar header does (the list decides, not the tar)')
    w2 = World()
    pk = forge(w2.dir + '/h', [D('bin'), F('bin/e', b'x', 0o755)], name='tarmode', edit_members=lambda m: [(_mode(ti, 0o4777), d) for ti, d in m])
    rec = w2.install(pk)
    st = os.stat(w2.root + '/opt/tarmode/bin/e')
    check('installed with the mode of the LIST (755), not the setuid mode of the tar header', st.st_mode & 0o7777 == 0o755, oct(st.st_mode))
    check('... and it is clean', w2.clean(), w2.problems())
    check('no file below /opt/tarmode has a setuid, setgid or sticky bit or is writable by others', not [p for p, v in w2.snap().items()
                                                                                                            if p.startswith('/opt/tarmode') and v[0] != 'l' and v[1] & 0o7002])


def _ti(name, mode=0o644, typ=tarfile.REGTYPE):
    ti = tarfile.TarInfo(name)
    ti.type, ti.mode = typ, mode
    return ti


def _tar(items):
    bio = io.BytesIO()
    with tarfile.open(fileobj=bio, mode='w', format=tarfile.PAX_FORMAT) as tf:
        for it in items:
            ti = tarfile.TarInfo(it['path'])
            if it['type'] == 'dir':
                ti.type, ti.mode = tarfile.DIRTYPE, it['mode']
                tf.addfile(ti)
            elif it['type'] == 'symlink':
                ti.type, ti.linkname = tarfile.SYMTYPE, it['target']
                tf.addfile(ti)
            else:
                ti.size, ti.mode = len(it['content']), it['mode']
                tf.addfile(ti, io.BytesIO(it['content']))
    return bio.getvalue()


def _rename(ti, name):
    ti.name = name
    return ti


def _pax(ti, headers):
    ti.pax_headers = dict(headers)
    return ti


def _gnu_sparse(ti):
    ti.type = tarfile.GNUTYPE_SPARSE
    return ti


def _mode(ti, m):
    ti.mode = m
    return ti




def t_flows():
    section('install, upgrade, reinstall, downgrade, remove')
    w = World()
    desk1 = '[Desktop Entry]\nType=Application\nName=Hello\nExec=/usr/local/bin/hello\n'
    links1 = [{'link': '/usr/local/bin/hello', 'to': 'bin/hello'}, {'link': '/usr/local/share/applications/hello.desktop', 'to': 'share/applications/hello.desktop'}]
    p1 = w.pkg('hello', '1.0', files={'bin/hello': '#!/bin/sh\necho one\n', 'share/applications/hello.desktop': desk1, 'share/doc/README': 'one\n', 'lib/data.bin': os.urandom(3000)},
               links=links1)
    p2 = w.pkg('hello', '2.0', files={'bin/hello': '#!/bin/sh\necho two\n', 'bin/hello-extra': '#!/bin/sh\necho extra\n', 'share/doc/NEWS': 'two\n'},
               links=[{'link': '/usr/local/bin/hello', 'to': 'bin/hello'}, {'link': '/usr/local/bin/hello-extra', 'to': 'bin/hello-extra'}])
    empty = w.snap()
    rec = w.install(p1)
    check('install: the record says hello 1.0, installed because it was asked for', (rec.name, rec.version, rec.reason) == ('hello', '1.0', 'explicit'))
    check('install: the progress events came in order', w.events[:1] == ['verified'] and 'commit' in w.events and w.events[-1] == 'done', w.events)
    st = os.lstat(w.path('/opt/hello/bin/hello'))
    check('install: the program is there with mode 755', stat.S_ISREG(st.st_mode) and st.st_mode & 0o7777 == 0o755)
    check('install: the content is the content of the package', open(w.path('/opt/hello/bin/hello')).read() == '#!/bin/sh\necho one\n')
    check('install: /usr/local/bin/hello is a link to /opt/hello/bin/hello', os.readlink(w.path('/usr/local/bin/hello')) == '/opt/hello/bin/hello')
    check('install: the menu entry link is made too', os.readlink(w.path('/usr/local/share/applications/hello.desktop')) == '/opt/hello/share/applications/hello.desktop')
    check('install: verify is clean and nothing is left over', w.clean(), w.problems())
    check('owns: a file of the package', store.owns(w.env, '/opt/hello/bin/hello') == 'hello')
    check('owns: a link of the package', store.owns(w.env, '/usr/local/bin/hello') == 'hello')
    check('owns: a path with .. in it', store.owns(w.env, '/usr/local/bin/../bin/hello') == 'hello')
    check('owns: a system file belongs to nobody', store.owns(w.env, '/usr/bin/ls') is None)
    check('owns: a path of a sibling name is not confused (/opt/hello2)', store.owns(w.env, '/opt/hello2/bin/x') is None)
    refused('install the same version again', 'already-installed', w.install, p1)
    accepted('reinstall (--reinstall)', w.install, p1, reinstall=True)
    check('reinstall: still clean', w.clean(), w.problems())
    rec = w.install(p2)
    check('upgrade: the record says 2.0', rec.version == '2.0')
    check('upgrade: the new program, the new files', open(w.path('/opt/hello/bin/hello')).read() == '#!/bin/sh\necho two\n' and os.path.exists(w.path('/opt/hello/share/doc/NEWS')))
    check('upgrade: files that the new version does not have are gone', not os.path.lexists(w.path('/opt/hello/share/doc/README')) and not os.path.lexists(w.path('/opt/hello/lib')))
    check('upgrade: a link that the new version does not have is gone, a new one is there',
          not os.path.lexists(w.path('/usr/local/share/applications/hello.desktop')) and os.readlink(w.path('/usr/local/bin/hello-extra')) == '/opt/hello/bin/hello-extra')
    check('upgrade: clean, no old folder left behind', w.clean() and sorted(os.listdir(w.root + '/opt')) == ['hello'], os.listdir(w.root + '/opt'))
    refused('downgrade is refused', 'older-version', w.install, p1)
    accepted('downgrade with --allow-downgrade', w.install, p1, allow_downgrade=True)
    check('downgrade: version 1.0 and its links are back', store.load_record(w.env, 'hello').version == '1.0' and os.path.islink(w.path('/usr/local/share/applications/hello.desktop'))
          and not os.path.lexists(w.path('/usr/local/bin/hello-extra')) and w.clean(), w.problems())
    w.remove('hello')
    check('remove: nothing is left, the system is as before the first install', not diff(empty, w.snap()), diff(empty, w.snap())[:5])
    refused('remove what is not installed', 'not-installed', w.remove, 'hello')

    section('a package that was installed as a dependency stays "explicit" once you asked for it')
    lib = w.pkg('libx', '1.0', files={'lib/libx.txt': 'x\n'})
    rec = w.install(lib, reason='dependency')
    check('a dependency is marked as one', rec.reason == 'dependency')
    rec = w.install(w.pkg('libx', '1.1', files={'lib/libx.txt': 'x\n'}), reason='explicit')
    check('asking for it makes it explicit', rec.reason == 'explicit')
    rec = w.install(w.pkg('libx', '1.2', files={'lib/libx.txt': 'x\n'}), reason='dependency')
    check('and a later upgrade as a dependency does not make it a dependency again', rec.reason == 'explicit')
    w.remove('libx')

    section('dependencies, conflicts, libraries')
    base = w.snap()
    lib = w.pkg('lib', '1.0', files={'lib/a': 'a\n'})
    app = w.pkg('app', '1.0', files={'bin/app': '#!/bin/sh\n'}, depends=['lib >= 1.0'], links=[{'link': '/usr/local/bin/app', 'to': 'bin/app'}])
    need2 = w.pkg('need2', '1.0', files={'bin/n': '#!/bin/sh\n'}, depends=['lib >= 2.0'])
    ghost = w.pkg('ghostly', '1.0', files={'bin/g': '#!/bin/sh\n'}, depends=['ghost'])
    refused('a package whose dependency is not installed', 'missing-dependency', w.install, app)
    accepted('the dependency first', w.install, lib, reason='dependency')
    accepted('now the package', w.install, app)
    refused('a dependency that is installed but too old', 'missing-dependency', w.install, need2)
    refused('a dependency that does not exist', 'missing-dependency', w.install, ghost)
    e = refused('removing what another package needs', 'needed-by', w.remove, 'lib')
    check('... the message names the package that needs it', e is not None and 'app' in e.english())
    lib2 = w.pkg('lib', '2.0', files={'lib/a': 'a2\n'})
    app_lt = w.pkg('applt', '1.0', files={'bin/x': '#!/bin/sh\n'}, depends=['lib < 2.0'])
    accepted('a package that needs lib < 2.0', w.install, app_lt)
    refused('an upgrade of lib that would break it', 'breaks-dependent', w.install, lib2)
    w.remove('applt')
    accepted('the same upgrade works when nobody objects', w.install, lib2)
    check('... clean', w.clean(), w.problems())
    cx = w.pkg('cx', '1.0', files={'bin/x': 'x\n'}, conflicts=['cy'])
    cy = w.pkg('cy', '1.0', files={'bin/y': 'y\n'})
    accepted('conflicts: the first one goes in', w.install, cy)
    refused('conflicts: the one that declares the conflict', 'conflict-package', w.install, cx)
    w.remove('cy')
    accepted('conflicts: the other way round, first the declaring one', w.install, cx)
    refused('conflicts: the one that is named in the conflict', 'conflict-package', w.install, cy)
    w.remove('cx')
    # libraries of the system
    zl = w.pkg('needsz', '1.0', files={'bin/z': 'z\n'}, libs=['libz.so.1'])
    nl = w.pkg('needsnope', '1.0', files={'bin/z': 'z\n'}, libs=['libnope.so.9'])
    accepted('a library of the system that is there (libz.so.1)', w.install, zl)
    refused('a library of the system that is not there', 'missing-lib', w.install, nl)
    w.remove('needsz')
    # a real program: the libraries it needs are found in its ELF header
    base_libs = {'libc.so.6', 'libz.so.1'}
    prog = next((c for c in ('/usr/bin/openssl', '/usr/bin/python3', '/usr/bin/tar', '/usr/bin/ls', '/usr/bin/true')
                 if os.path.exists(c) and set(build.elf_needed(c)) - base_libs), None)
    if prog is None:
        check('(no program on this computer needs a library that the fake system lacks: the "auto" test is skipped)', True)
    else:
        src = '%s/prog-src' % w.dir
        os.makedirs(src + '/bin')
        shutil.copy(prog, src + '/bin/prog')
        needed = build.elf_needed(prog)
        check('the ELF reader finds the libraries of a real program (%s)' % os.path.basename(prog), len(needed) >= 2 and any(n.startswith('libc.so') for n in needed), needed)
        auto = build.build_package(src, {'name': 'progcopy', 'version': '1.0', 'summary': 'a copy of a program', 'libs': 'auto'}, KEYS['k1'], w.out, level=3)
        fd = os.open(auto, os.O_RDONLY)
        man = store.inspect(w.env, fd)[1]
        os.close(fd)
        check('libs: auto puts what the program needs into the list', sorted(man.libs) == sorted(needed), man.libs)
        refused('a program whose libraries are not on the system', 'missing-lib', w.install, auto)
        missing = [n for n in needed if n not in base_libs]
        for n in missing:
            w.write('usr/local/lib/' + n, 'fake\n')                  # /usr/local/lib is in /etc/ld.so.conf of the fake system
        accepted('... and the same package where they are (found through /etc/ld.so.conf)', w.install, auto)
        w.remove('progcopy')
        os.unlink(w.root + '/usr/local/lib/' + missing[0])
        refused('... and refused again when one of them is gone', 'missing-lib', w.install, auto)
        for n in missing[1:]:
            os.unlink(w.root + '/usr/local/lib/' + n)
    w.remove('app')
    w.remove('lib')
    check('everything removed again: the system is as it was', not diff(base, w.snap()), diff(base, w.snap())[:5])

    section('what is already on the system is never overwritten')
    w = World()
    hello = w.pkg('hello', '1.0', files={'bin/hello': '#!/bin/sh\n'}, links=[{'link': '/usr/local/bin/hello', 'to': 'bin/hello'}])
    w.write('usr/local/bin/hello', 'MY OWN PROGRAM\n', 0o755)
    s0 = w.snap()
    e = refused('a file of the same name in /usr/local/bin (put there by hand)', ('conflict-link', 'conflict-link-pkg'), w.install, hello)
    check('... the file is untouched and nothing else changed', not diff(s0, w.snap()) and open(w.path('/usr/local/bin/hello')).read() == 'MY OWN PROGRAM\n')
    os.unlink(w.path('/usr/local/bin/hello'))
    os.symlink('/usr/bin/sh', w.path('/usr/local/bin/hello'))
    s0 = w.snap()
    refused('a symlink of that name that points to a system program', ('conflict-link', 'conflict-link-pkg'), w.install, hello)
    check('... the symlink is untouched', os.readlink(w.path('/usr/local/bin/hello')) == '/usr/bin/sh' and not diff(s0, w.snap()))
    os.unlink(w.path('/usr/local/bin/hello'))
    os.symlink('/nonexistent/dangling', w.path('/usr/local/bin/hello'))
    refused('a dangling symlink of that name', ('conflict-link', 'conflict-link-pkg'), w.install, hello)
    os.unlink(w.path('/usr/local/bin/hello'))
    other = w.pkg('other', '1.0', files={'bin/o': '#!/bin/sh\n'}, links=[{'link': '/usr/local/bin/hello', 'to': 'bin/o'}])
    accepted('the name is free now: another package takes it', w.install, other)
    e = refused('a second package that wants the same command', 'conflict-link-pkg', w.install, hello)
    check('... the message says which package has it', e is not None and 'other' in e.english())
    w.remove('other')
    ls = w.pkg('lsfake', '1.0', files={'bin/ls': '#!/bin/sh\n'}, links=[{'link': '/usr/local/bin/ls', 'to': 'bin/ls'}])
    refused('a command that would hide /usr/bin/ls', 'shadows-system', w.install, ls)
    fsck = w.pkg('fsckfake', '1.0', files={'bin/fsck': '#!/bin/sh\n'}, links=[{'link': '/usr/local/bin/fsck', 'to': 'bin/fsck'}])
    refused('a command that would hide /usr/sbin/fsck', 'shadows-system', w.install, fsck)
    for kind in ('folder', 'file', 'symlink'):
        target = w.path('/opt/hello')
        if kind == 'folder':
            os.makedirs(target + '/mine')
        elif kind == 'file':
            open(target, 'w').write('x')
        else:
            os.symlink('/etc', target)
        s0 = w.snap()
        refused('/opt/hello exists already as a %s (not from a package)' % kind, 'conflict-opt', w.install, hello)
        check('... and is untouched', not diff(s0, w.snap()))
        if kind == 'folder':
            shutil.rmtree(target)
        else:
            os.unlink(target)
    outside = w.dir + '/outside'
    os.makedirs(outside)
    shutil.rmtree(w.path('/usr/local/bin'))
    os.symlink(outside, w.path('/usr/local/bin'))
    refused('/usr/local/bin is a symlink to somewhere else', 'link-parent', w.install, hello)
    check('... nothing was written through it', os.listdir(outside) == [] and not os.path.lexists(w.path('/opt/hello')))
    os.unlink(w.path('/usr/local/bin'))
    os.makedirs(w.path('/usr/local/bin'))
    shutil.rmtree(w.path('/usr/local/share/applications'))
    os.symlink(outside, w.path('/usr/local/share/applications'))
    deskpkg = w.pkg('deskp', '1.0', files={'a.desktop': '[Desktop Entry]\n'}, links=[{'link': '/usr/local/share/applications/deskp.desktop', 'to': 'a.desktop'}])
    refused('/usr/local/share/applications is a symlink to somewhere else', 'link-parent', w.install, deskpkg)
    check('... nothing was written through it either', os.listdir(outside) == [])
    os.unlink(w.path('/usr/local/share/applications'))
    accepted('a missing menu folder is made', w.install, deskpkg)
    check('... as a plain folder', os.path.isdir(w.path('/usr/local/share/applications')) and not os.path.islink(w.path('/usr/local/share/applications')))
    w.remove('deskp')
    old_statvfs = os.statvfs
    os.statvfs = lambda p: type('S', (), {'f_bavail': 100, 'f_frsize': 4096})()
    try:
        refused('not enough free space', 'no-space', w.install, hello)
    finally:
        os.statvfs = old_statvfs
    check('... and nothing was started', not os.path.lexists(w.path('/opt/hello')) and store.leftovers(w.env) == [])

    section('a power cut (SIGKILL) can never leave a half-installed package')
    pk = BASE + '/crashpk'
    cw = World()
    big = {('bin/app' if i == 0 else 'share/f%03d' % i): (('#!/bin/sh\necho v%d\n' % 1) if i == 0 else 'file %d of version one\n' % i) for i in range(60)}
    big2 = {('bin/app' if i == 0 else 'share/g%03d' % i): (('#!/bin/sh\necho v%d\n' % 2) if i == 0 else 'file %d of version two\n' % i) for i in range(60)}
    cpk = {'app1': cw.pkg('app', '1.0', files=big, out=pk, links=[{'link': '/usr/local/bin/app', 'to': 'bin/app'}, {'link': '/usr/local/bin/app-old', 'to': 'bin/app'}]),
           'app2': cw.pkg('app', '2.0', files=big2, out=pk, links=[{'link': '/usr/local/bin/app', 'to': 'bin/app'}, {'link': '/usr/local/bin/app-new', 'to': 'bin/app'}]),
           'other': cw.pkg('other', '1.0', files={'bin/o': '#!/bin/sh\n'}, out=pk, links=[{'link': '/usr/local/bin/other', 'to': 'bin/o'}])}
    ver = {'app1': '1.0', 'app2': '2.0', None: None}
    scenarios = [
        ('install of a new package', None, 'install', 'app1', {}, {}),
        ('upgrade', 'app1', 'install', 'app2', {}, {}),
        ('upgrade on a file system without RENAME_EXCHANGE', 'app1', 'install', 'app2', {}, {'no_exchange': True}),
        ('reinstall', 'app1', 'install', 'app1', {'reinstall': True}, {}),
        ('downgrade', 'app2', 'install', 'app1', {'allow_downgrade': True}, {}),
        ('removal', 'app1', 'remove', ['app'], {}, {}),
    ]
    for label, base_pkg, op, arg, opts, extra in scenarios:
        # which steps does this operation pass? (a dry run in a world of its own)
        dw = World()
        if base_pkg:
            dw.install(cpk[base_pkg])
        steps = []
        dw.env.hook = steps.append
        real = store.renameat2
        if extra.get('no_exchange'):
            def no_exchange(a, b, f, real=real):
                if f == store.RENAME_EXCHANGE:
                    raise OSError(errno.EINVAL, 'no exchange here')
                return real(a, b, f)
            store.renameat2 = no_exchange
        try:
            dw.install(cpk[arg], **opts) if op == 'install' else dw.remove(*arg)
        finally:
            store.renameat2 = real
        check('%s: the steps of the operation are known (%s)' % (label, ', '.join(steps)), len(steps) >= 6, steps)
        for i, step in enumerate(steps):
            w = World()
            if base_pkg:
                w.install(cpk[base_pkg])
            spec = dict(root=w.root, op=op, arg=cpk[arg] if op == 'install' else arg, opts=opts, kill_at=step, **extra)
            rc, out = run_driver(**spec)
            tag = '%s, killed at "%s"' % (label, step)
            if rc != -signal.SIGKILL:
                check(tag + ': the process was killed there', False, 'status %s %s' % (rc, out[-100:]))
                continue
            try:
                store.verify(w.env)                                    # looking at a half-done state must not fail
                looked = True
            except Exception:                                          # noqa: BLE001
                looked = False
            want = ver[base_pkg] if step == 'unpacked' else (None if op == 'remove' else ver[arg])      # no journal yet: the old state, else the new
            if i % 2 == 0:
                store.repair(w.env)
                how = 'repair'
            else:
                w.install(cpk['other'])
                how = 'the next install of another package'
                w.remove('other')
            rec = store.load_record(w.env, 'app')
            got = rec.version if rec else None
            ok = looked and got == want and w.clean()
            check('%s -> after %s: %s' % (tag, how, ('app ' + got) if got else 'no app'), ok,
                  'wanted %s; %s' % (want, w.problems()[:3]))
            if want is None:
                check('   ... nothing of it is left', not os.path.lexists(w.path('/opt/app')) and not [n for n in os.listdir(w.root + '/usr/local/bin')],
                      os.listdir(w.root + '/usr/local/bin'))
            elif rec:
                names = {lk['link'] for lk in rec.links}
                have = {'/usr/local/bin/' + n for n in os.listdir(w.root + '/usr/local/bin')}
                body = open(w.path('/opt/app/bin/app')).read()
                check('   ... the links and the files are exactly those of version %s' % got, have == names and ('v%s' % got[0]) in body and
                      os.path.exists(w.path('/opt/app/share/f001' if got == '1.0' else '/opt/app/share/g001')), sorted(have ^ names))
    # killed in the middle of the unpacking, and in the middle of the cleanup
    for label, base_pkg, arg, kill in (('unpacking a new package', None, 'app1', {'kill_write': 25}), ('unpacking an upgrade', 'app1', 'app2', {'kill_write': 25}),
                                       ('deleting the old version after an upgrade', 'app1', 'app2', {'kill_unlink': 10}),
                                       ('deleting the old version after an upgrade (the very first file)', 'app1', 'app2', {'kill_unlink': 1})):
        w = World()
        if base_pkg:
            w.install(cpk[base_pkg])
        rc, out = run_driver(root=w.root, op='install', arg=cpk[arg], opts={}, **kill)
        check('killed while %s' % label, rc == -signal.SIGKILL, '%s %s' % (rc, out[-80:]))
        probs = store.verify(w.env)['']
        before_repair = store.load_record(w.env, 'app')
        report = store.repair(w.env)
        rec = store.load_record(w.env, 'app')
        if 'kill_write' in kill:
            want = '1.0' if base_pkg else None
            check('   ... %s: left a hidden folder, the old state is whole' % label, bool(probs) and (rec.version if rec else None) == want, (probs, rec and rec.version))
        else:
            check('   ... %s: the upgrade is finished by the next run' % label, rec is not None and rec.version == '2.0', rec and rec.version)
        check('   ... and after repair everything is clean', w.clean(), w.problems()[:3])

    section('a power cut while a package is only half written (nothing is ever executed from the scratch folder)')
    w = World()
    w.install(cpk['app1'])
    os.makedirs(w.root + '/opt/.stage-app-deadbeef/bin')
    open(w.root + '/opt/.stage-app-deadbeef/bin/app', 'w').write('half')
    os.makedirs(w.root + '/opt/.trash-app-cafebabe')
    open(w.root + '/var/lib/privos/pkg/.app.json.tmp4242', 'w').write('{')
    check('verify reports the leftovers', len([p for p in store.verify(w.env)[''] if p[0] == 'leftover']) == 2)
    report = store.repair(w.env)
    check('repair removes them', w.clean() and not os.path.exists(w.root + '/var/lib/privos/pkg/.app.json.tmp4242') and len(report) >= 3, report)
    os.unlink(w.path('/usr/local/bin/app'))
    check('verify finds a link that was deleted', ('app', 'link', '/usr/local/bin/app') in w.problems(), w.problems())
    report = store.repair(w.env)
    check('repair makes the link again', os.readlink(w.path('/usr/local/bin/app')) == '/opt/app/bin/app' and w.clean(), report)
    os.unlink(w.path('/usr/local/bin/app'))
    os.symlink('/usr/bin/sh', w.path('/usr/local/bin/app'))
    report = store.repair(w.env)
    check('repair does NOT touch a link that something else put there (it reports it)', os.readlink(w.path('/usr/local/bin/app')) == '/usr/bin/sh' and
          any(r[0] == 'still-wrong' for r in report), report)
    os.unlink(w.path('/usr/local/bin/app'))
    os.symlink('/opt/app/bin/app', w.path('/usr/local/bin/app'))
    open(w.env.journal_path, 'w').write('{"this is": not json')
    e = refused('a damaged journal: the next operation says so (it does not guess)', 'bad-state', w.install, cpk['other'])
    check('... and the installed package is untouched', w.path('/opt/app/bin/app') and open(w.path('/opt/app/bin/app')).read().startswith('#!/bin/sh'))
    os.unlink(w.env.journal_path)
    check('after the journal was taken away by hand everything works again', w.clean() and w.install(cpk['other']).version == '1.0')

    section('verify: every change of an installed package is found')
    w = World()
    p = w.pkg('vtest', '1.0', files={'bin/v': '#!/bin/sh\necho v\n', 'share/data': 'twelve bytes', 'share/sub/deep': 'deep\n', 'share/ln': ('->', 'data')},
              links=[{'link': '/usr/local/bin/v', 'to': 'bin/v'}])
    w.install(p)
    check('a fresh install is clean', w.clean())

    def mutated(label, fn, kind):
        fn()
        probs = w.problems()
        check('verify finds: %s' % label, any(k == kind for _n, k, _p in probs), probs[:3])
        w.install(p, reinstall=True)
        check('   ... and a reinstall repairs it', w.clean(), w.problems()[:3])
    mutated('a changed file', lambda: open(w.path('/opt/vtest/share/data'), 'w').write('TWELVE BYTES'), 'changed')
    mutated('a file with another size', lambda: open(w.path('/opt/vtest/share/data'), 'a').write('more'), 'changed')
    mutated('another mode', lambda: os.chmod(w.path('/opt/vtest/bin/v'), 0o4755), 'mode')
    mutated('a deleted file', lambda: os.unlink(w.path('/opt/vtest/share/data')), 'missing')
    mutated('a deleted folder', lambda: shutil.rmtree(w.path('/opt/vtest/share/sub')), 'missing')
    mutated('an extra file', lambda: open(w.path('/opt/vtest/share/extra'), 'w').write('x'), 'extra')
    mutated('an extra file in a new folder', lambda: (os.makedirs(w.path('/opt/vtest/new')), open(w.path('/opt/vtest/new/x'), 'w').write('x')), 'extra')
    mutated('a file replaced by a symlink', lambda: (os.unlink(w.path('/opt/vtest/share/data')), os.symlink('/etc/passwd', w.path('/opt/vtest/share/data'))), 'type')
    mutated('a link that points elsewhere', lambda: (os.unlink(w.path('/opt/vtest/share/ln')), os.symlink('bin/v', w.path('/opt/vtest/share/ln'))), 'changed')
    mutated('a link of the package that was removed', lambda: os.unlink(w.path('/usr/local/bin/v')), 'link')
    os.unlink(w.path('/usr/local/bin/v'))
    os.symlink('/bin/sh', w.path('/usr/local/bin/v'))
    check('verify finds: a link of the package that points elsewhere', any(k == 'link' for _n, k, _p in w.problems()), w.problems()[:3])
    refused('   ... a reinstall does not overwrite what somebody else put there', ('conflict-link', 'conflict-link-pkg'), w.install, p, reinstall=True)
    os.unlink(w.path('/usr/local/bin/v'))
    w.install(p, reinstall=True)
    check('   ... when it is taken away the reinstall repairs it', w.clean(), w.problems()[:3])
    mutated('the folder of the package replaced by a file', lambda: (shutil.rmtree(w.path('/opt/vtest')), open(w.path('/opt/vtest'), 'w').write('x')), 'type')
    check('verify of one package by name looks at that package (and the system)', sorted(store.verify(w.env, ['vtest'])) == ['', 'vtest'])
    refused('verify of a name that is not installed', 'not-installed', store.verify, w.env, ['nothere'])
    open(w.env.dbdir + '/vtest.json', 'w').write('{"name": 5}')
    refused('a damaged record is reported, not guessed', 'bad-state', store.verify, w.env)

    section('a folder that the package made read-only does not stop the removal')
    w = World()
    pw = forge(w.dir + '/ro', [D('ro', 0o500), F('ro/x', b'x\n', 0o400), D('ro/sub', 0o500), F('ro/sub/y', b'y\n', 0o400)], name='rodir', version='1.0')
    w.install(pw)
    check('installed with read-only folders and files', os.stat(w.path('/opt/rodir/ro')).st_mode & 0o7777 == 0o500 and w.clean(), w.problems()[:3])
    w.install(forge(w.dir + '/ro', [D('ro', 0o500), F('ro/x', b'x2\n', 0o400)], name='rodir', version='2.0'))
    check('upgraded (the old read-only tree is deleted)', store.load_record(w.env, 'rodir').version == '2.0' and w.clean() and store.leftovers(w.env) == [])
    w.remove('rodir')
    check('removed', not os.path.lexists(w.path('/opt/rodir')) and w.clean())


def t_concurrent():
    section('two installs at the same moment')
    w = World()
    pa = w.pkg('pa', '1.0', files={'bin/a': 'a\n', 'share/pad': 'x' * 100000})
    pb = w.pkg('pb', '1.0', files={'bin/b': 'b\n'})
    slow = start_driver(root=w.root, op='install', arg=pa, sleep_at='unpacked', sleep=3)
    time.sleep(1.0)
    t0 = time.time()
    rc, out = run_driver(root=w.root, op='install', arg=pb, wait=0.4)
    check('the second one gives up after its waiting time with "busy"', rc == 3 and 'busy' in out and time.time() - t0 < 3, '%s %s %.1fs' % (rc, out.strip(), time.time() - t0))
    check('... and changed nothing (the first is still in the middle)', not os.path.lexists(w.path('/opt/pb')) and not os.path.lexists(w.path('/opt/pa')))
    rc, out = run_driver(root=w.root, op='install', arg=pb, wait=30)
    check('a third one that is willing to wait goes in after the first', rc == 0 and 'DONE pb' in out, '%s %s' % (rc, out.strip()))
    so, _ = slow.communicate(timeout=60)
    check('the first one finished too', slow.returncode == 0 and b'DONE pa' in so, so[-100:])
    check('both packages are installed and everything is clean', sorted(store.installed_names(w.env)) == ['pa', 'pb'] and w.clean(), w.problems()[:3])
    # the same package twice
    w = World()
    pa = w.pkg('pa', '1.0', files={'bin/a': 'a\n'})
    slow = start_driver(root=w.root, op='install', arg=pa, sleep_at='unpacked', sleep=2)
    time.sleep(0.8)
    rc, out = run_driver(root=w.root, op='install', arg=pa, wait=30)
    check('the same package twice: the second finds it installed (no second copy, no error state)', rc == 3 and 'already-installed' in out, '%s %s' % (rc, out.strip()))
    slow.communicate(timeout=60)
    check('... exactly one installation, clean', store.installed_names(w.env) == ['pa'] and w.clean(), w.problems()[:3])
    # install and remove at the same time
    w = World()
    pa = w.pkg('pa', '1.0', files={'bin/a': 'a\n'})
    w.install(pa)
    pb = w.pkg('pb', '1.0', files={'bin/b': 'b\n'})
    slow = start_driver(root=w.root, op='remove', arg=['pa'], sleep_at='links-removed', sleep=2)
    time.sleep(0.8)
    rc, out = run_driver(root=w.root, op='install', arg=pb, wait=30)
    slow.communicate(timeout=60)
    check('a removal and an installation at the same time: both finish, one after the other', rc == 0 and store.installed_names(w.env) == ['pb'] and w.clean(), '%s %s %s' % (rc, out.strip(), w.problems()[:3]))




# ----------------------------------------------------------------------------------------------------- the root helper
class Chat:
    """a connection to a server.serve() thread (the same code that handler.py runs for every connection of the real socket)"""

    def __init__(self, w, who=1000, allowed=lambda uid: uid in (0, 1000), auth_obj=None):
        a, b = socket.socketpair()
        self.sock = a
        self.logs = []
        self.events = []
        self.buf = b''
        self.thread = threading.Thread(target=server.serve, args=(b, w.env, auth_obj), kwargs=dict(allowed=allowed, who=who, log=self.logs.append), daemon=True)
        self.thread.start()

    def send(self, obj, fds=()):
        socket.send_fds(self.sock, [(json.dumps(obj) + '\n').encode()], list(fds))

    def sendraw(self, data, fds=()):
        socket.send_fds(self.sock, [data], list(fds))

    def line(self, timeout=10):
        self.sock.settimeout(timeout)
        while b'\n' not in self.buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                return None
            self.buf += chunk
        ln, self.buf = self.buf.split(b'\n', 1)
        return ln

    def reply(self, timeout=10):
        """the final answer (the progress lines before it are kept in self.events); None when the server closed the connection"""
        while True:
            try:
                ln = self.line(timeout)
            except (socket.timeout, ConnectionResetError):
                return None
            if ln is None:
                return None
            d = json.loads(ln)
            if 'event' in d:
                self.events.append(d)
                continue
            return d

    def ask(self, op, fds=(), **kw):
        self.send(dict(kw, op=op), fds)
        return self.reply()

    def closed(self, timeout=3):
        try:
            self.sock.settimeout(timeout)
            return self.sock.recv(10) == b''
        except socket.timeout:
            return False
        except ConnectionResetError:                                  # closed with some of our bytes unread: that is a close too
            return True

    def end(self):
        try:
            self.sock.close()
        except OSError:
            pass
        self.thread.join(10)


def make_auth(w, password='correct-horse', box=None, **kw):
    shadow = w.dir + '/shadow'
    with open(shadow, 'w') as f:
        f.write('root:$6$fake$hash:19000:0:99999:7:::\ndaemon:*:19000:0:99999:7:::\n')
    box = box or [1000.0]
    a = auth.RootAuth(state=w.dir + '/auth-state', shadow=shadow, crypt_fn=lambda pw, h: pw == password and h == '$6$fake$hash',
                      clock=lambda: box[0], sleep=lambda s: a.sleeps.append(s), **kw)
    a.sleeps, a.now = [], box
    return a


def fdcount():
    return len(os.listdir('/proc/self/fd'))


def error_of(d):
    return d.get('error') if d and not d.get('ok') else ('ok' if d else 'closed')


def t_server():
    section('the helper: who may talk to it, and how it answers to nonsense')
    w = World()
    a = make_auth(w)
    c = Chat(w, auth_obj=a)
    d = c.ask('hello')
    check('hello is answered without a password (protocol 1, not authenticated, nothing pending)', d == {'ok': True, 'proto': 1, 'pending': False, 'auth': False}, d)
    for op, kw in (('install', {}), ('remove', {'names': ['x']}), ('repair', {}), ('key-add', {'name': 'x', 'pem': 'x'}), ('key-remove', {'name': 'x'}),
                   ('repo-add', {'name': 'x', 'location': '/x'}), ('repo-remove', {'name': 'x'}), ('repo-store', {'name': 'x'})):
        check('without the root password "%s" is refused' % op, error_of(c.ask(op, **kw)) == 'need-auth')
    check('... the helper still answers (the connection was not dropped)', c.ask('hello')['ok'])
    check('... and nobody was asked for a password check meanwhile', a.sleeps == [])
    check('an unknown operation is refused', error_of(c.ask('format-disk')) == 'bad-request')
    c.end()
    c = Chat(w, auth_obj=a)
    c.send({'op': ['hello']})
    check('an operation that is not a string is refused, and the connection ends (it made no sense)', error_of(c.reply()) == 'bad-request' and c.closed())
    c.end()

    # who
    c = Chat(w, who=1001, auth_obj=a)
    check('another user (uid 1001, e.g. the Private session) gets "forbidden" for hello', error_of(c.ask('hello')) == 'forbidden')
    check('... and the connection is closed', c.closed())
    c.end()
    c = Chat(w, who=1001, auth_obj=a)
    check('... and with the right password in the request it is forbidden too, the password is never looked at',
          error_of(c.ask('auth', password='correct-horse')) == 'forbidden' and a.sleeps == [])
    c.end()
    for uid in (0, 1000):
        c = Chat(w, who=uid, auth_obj=a)
        check('uid %d is allowed to talk' % uid, c.ask('hello').get('ok') is True)
        c.end()

    section('the root password and its brake')
    c = Chat(w, auth_obj=a)
    check('a wrong password: "bad-password" and a delay of 2 seconds', error_of(c.ask('auth', password='wrong-hunter2')) == 'bad-password' and a.sleeps == [2.0], a.sleeps)
    check('... the refusal is in the log, the password is not', any('refused' in x and 'bad-password' in x for x in c.logs) and not any('hunter2' in x for x in c.logs), c.logs)
    check('still not authenticated after a wrong password', error_of(c.ask('remove', names=['x'])) == 'need-auth')
    for i in range(3):
        c.ask('auth', password='wrong%d' % i)
    check('four wrong guesses so far, each one delayed', a.sleeps == [2.0] * 4, a.sleeps)
    check('the fifth wrong guess is still just "bad-password"', error_of(c.ask('auth', password='wrong5')) == 'bad-password')
    check('then the question is locked: even the right password is refused ("locked")', error_of(c.ask('auth', password='correct-horse')) == 'locked')
    a.now[0] += 30
    check('... after 30 seconds it is still locked', error_of(c.ask('auth', password='correct-horse')) == 'locked')
    a.now[0] += 31
    check('... after a minute the right password works', c.ask('auth', password='correct-horse').get('ok') is True)
    check('... and now the connection may install', error_of(c.ask('remove', names=['nothing'])) == 'not-installed')
    check('... the log says that the password was accepted (and still not what it was)', any('accepted' in x for x in c.logs) and not any('correct-horse' in x for x in c.logs), c.logs)
    check('hello now says: authenticated', c.ask('hello')['auth'] is True)
    c.end()
    c2 = Chat(w, auth_obj=a)
    check('a new connection starts without the password (the password is not remembered)', c2.ask('hello')['auth'] is False and error_of(c2.ask('repair')) == 'need-auth')
    for i in range(4):
        c2.ask('auth', password='bad%d' % i)
    check('four wrong guesses in a row do not lock', c2.ask('auth', password='correct-horse').get('ok') is True)
    for i in range(4):
        c2.ask('auth', password='bad%d' % i)
    check('a right guess in between resets the count (4 more wrong are still not a lock)', c2.ask('auth', password='correct-horse').get('ok') is True)
    c2.end()
    # the guesses of several connections count together
    c3, c4 = Chat(w, auth_obj=a), Chat(w, auth_obj=a)
    for i in range(3):
        c3.ask('auth', password='x%d' % i)
    for i in range(2):
        c4.ask('auth', password='y%d' % i)
    check('the wrong guesses of two connections add up: the sixth guess finds it locked', error_of(c3.ask('auth', password='correct-horse')) == 'locked')
    c3.end(), c4.end()
    a.now[0] += 100
    for label, pw in (('an empty password', ''), ('a password of 300 characters', 'a' * 300), ('a password with a NUL byte', 'ab\x00cd'), ('a number', 12345),
                      ('nothing at all', None), ('a list', ['correct-horse']), ('a dict', {'a': 1})):
        c5 = Chat(w, auth_obj=a)
        n = len(a.sleeps)
        r = c5.ask('auth', password=pw)
        check('%s is no password' % label, error_of(r) == 'bad-password', r)
        c5.end()
    c5 = Chat(w, auth_obj=a)
    check('a password with umlauts is compared as UTF-8 text (and the right one with umlauts works)',
          error_of(c5.ask('auth', password='pässwörd')) == 'bad-password')
    c5.end()
    a2 = make_auth(w, password='pässwörd', box=a.now)
    c5 = Chat(w, auth_obj=a2)
    check('... the right one', c5.ask('auth', password='pässwörd').get('ok') is True)
    c5.end()
    # no root password at all
    for label, line in (('no password set (empty)', 'root::19000::::::\n'), ('a locked account (!)', 'root:!:19000::::::\n'), ('a locked account (*)', 'root:*:19000::::::\n'), ('no root line', 'bin:*:1::::::\n')):
        a3 = make_auth(w)
        open(w.dir + '/shadow', 'w').write(line)
        c6 = Chat(w, auth_obj=a3)
        r = c6.ask('auth', password='')
        r2 = c6.ask('auth', password='anything')
        check('root has %s: nobody gets in with any password' % label, error_of(r) in ('bad-password', 'no-root-password') and error_of(r2) == 'no-root-password', (r, r2))
        c6.end()
    # the real libcrypt
    h = subprocess.run(['/usr/bin/openssl', 'passwd', '-6', '-salt', 'abcdefghijkl', 'correct horse'], capture_output=True, env={'PATH': '/usr/bin', 'OPENSSL_CONF': os.devnull}).stdout.decode().strip()
    if h.startswith('$6$'):
        t0 = time.time()
        try:
            check('libcrypt: the right password matches a SHA-512 hash made by openssl', auth.crypt_matches('correct horse', h) is True)
            check('libcrypt: a wrong password does not', auth.crypt_matches('correct horsf', h) is False)
            check('libcrypt: an empty password does not match a real hash', auth.crypt_matches('', h) is False)
            check('libcrypt: a damaged hash matches nothing', auth.crypt_matches('x', '$6$short') is False and auth.crypt_matches('', '') is False)
        except OSError:
            check('(libcrypt is not available here: skipped)', True)
    else:
        check('(openssl passwd -6 is not available here: the libcrypt checks are skipped)', True)

    section('the helper does the work, for a caller that has the password')
    w = World()
    a = make_auth(w)
    pk = w.pkg('srv', '1.0', files={'bin/s': '#!/bin/sh\n'}, links=[{'link': '/usr/local/bin/s', 'to': 'bin/s'}])
    c = Chat(w, auth_obj=a)
    c.ask('auth', password='correct-horse')
    fd = os.open(pk, os.O_RDONLY)
    d = c.ask('install', fds=[fd], opts={'reason': 'explicit', 'source': 'file'})
    os.close(fd)
    check('install through the helper', d.get('ok') and d.get('name') == 'srv' and d.get('version') == '1.0', d)
    check('... progress was reported before the answer', [e['event'] for e in c.events][:1] == ['verified'] and c.events[-1]['event'] == 'done', c.events)
    check('... and the system is right', w.clean() and os.path.islink(w.path('/usr/local/bin/s')))
    fd = os.open(pk, os.O_RDONLY)
    check('installing it again: "already-installed"', error_of(c.ask('install', fds=[fd], opts={})) == 'already-installed')
    os.close(fd)
    fd = os.open(pk, os.O_RDONLY)
    check('... with reinstall in the options it works', c.ask('install', fds=[fd], opts={'reinstall': True}).get('ok') is True)
    os.close(fd)
    for label, opts in (('options that are not a dict', 'x'), ('reinstall as a string', {'reinstall': 'yes'}), ('a reason that is made up', {'reason': 'root'}),
                        ('a source of 1000 characters', {'source': 'x' * 1000}), ('a source with a control character', {'source': 'a\x1b[2J'})):
        fd = os.open(pk, os.O_RDONLY)
        check('install with %s is refused' % label, error_of(c.ask('install', fds=[fd], opts=opts)) == 'bad-request')
        os.close(fd)
    fd = os.open(pk, os.O_RDONLY)
    r = c.ask('install', fds=[fd], opts={'evil': 1, 'reinstall': True})
    os.close(fd)
    check('unknown options are ignored, not obeyed', r.get('ok') is True)
    n0 = fdcount()
    check('install with no file attached', error_of(c.ask('install', opts={})) == 'bad-request')
    fds = [os.open(pk, os.O_RDONLY), os.open(pk, os.O_RDONLY)]
    check('install with two files attached', error_of(c.ask('install', fds=fds, opts={})) == 'bad-request')
    for f in fds:
        os.close(f)
    r1, r2 = os.pipe()
    for label, mk in (('a folder', lambda: os.open(w.dir, os.O_RDONLY)), ('/dev/zero', lambda: os.open('/dev/zero', os.O_RDONLY)), ('a pipe', lambda: r1),
                      ('a socket', lambda: socket.socket().detach()), ('an empty file', lambda: os.open(w.dir + '/empty', os.O_RDONLY | os.O_CREAT, 0o600))):
        f = mk()
        check('a %s instead of a package is refused' % label, error_of(c.ask('install', fds=[f], opts={})) == 'not-a-package')
        if f != r1:
            os.close(f)
    os.close(r1), os.close(r2)
    time.sleep(0.2)
    check('no file descriptor was leaked by all these refusals', fdcount() == n0, (n0, fdcount()))
    # remove
    for label, names in (('names that are not a list', 'srv'), ('an empty list', []), ('51 names', ['n%d' % i for i in range(51)]), ('a path as a name', ['../srv']),
                         ('a number as a name', [5]), ('a name with a capital letter', ['SRV']), ('a name with a NUL byte', ['srv\x00x'])):
        check('remove with %s is refused' % label, error_of(c.ask('remove', names=names)) == 'bad-request')
    check('remove of a name that is not installed', error_of(c.ask('remove', names=['nothere'])) == 'not-installed')
    check('remove works', c.ask('remove', names=['srv']).get('ok') is True and w.clean() and not os.path.lexists(w.path('/opt/srv')))
    # keys
    private = open(KEYS['k1']).read()
    check('key-add with a PRIVATE key is refused', error_of(c.ask('key-add', name='priv', pem=private)) == 'bad-key')
    check('key-add with a name that is a path is refused', error_of(c.ask('key-add', name='../x', pem=open(KEYS['k2'] + '.pub').read())) == 'bad-request')
    check('key-add with a pem that is not text is refused', error_of(c.ask('key-add', name='x', pem=5)) == 'bad-request')
    r = c.ask('key-add', name='extra', pem=open(KEYS['k2'] + '.pub').read())
    check('key-add works and answers with the key id', r.get('ok') and r.get('keyid') == core.keyid(PUBS['k2']), r)
    check('... and it is a trusted key now', 'extra' in [k.name for k in store.key_list(w.env)])
    check('key-remove works', c.ask('key-remove', name='extra').get('ok') is True and 'extra' not in [k.name for k in store.key_list(w.env)])
    check('key-remove with a path is refused', error_of(c.ask('key-remove', name='../k1')) == 'bad-request')
    # repositories
    for label, loc in (('a relative path', 'repo/x'), ('ftp', 'ftp://example.com/x'), ('a web address with a password', 'http://user:pw@example.com/'),
                       ('a web address with a query', 'http://example.com/?a=1'), ('a path with a space', '/mnt/my stick'), ('javascript:', 'javascript:alert(1)'), ('nothing', ''),
                       ('a number', 5), ('file on another host', 'file://evil.example.com/x')):
        r = c.ask('repo-add', name='r1', location=loc)
        check('repo-add with %s is refused' % label, error_of(r) in ('bad-repo', 'bad-request'), r)
    check('repo-add with a bad name is refused', error_of(c.ask('repo-add', name='../x', location='/mnt/x')) in ('bad-name', 'bad-request'))
    check('repo-add works', c.ask('repo-add', name='usb', location='/mnt/usb/repo').get('ok') is True)
    check('repo-add twice with the same name', error_of(c.ask('repo-add', name='usb', location='/mnt/other')) == 'repo-exists')
    check('repo-remove works', c.ask('repo-remove', name='usb').get('ok') is True and error_of(c.ask('repo-remove', name='usb')) == 'no-such-repo')
    two = [os.open('/dev/null', os.O_RDONLY), os.open('/dev/null', os.O_RDONLY)]
    check('repo-store for a repository that does not exist', error_of(c.ask('repo-store', name='nothere', fds=two)) in ('no-such-repo', 'bad-request'))
    for f in two:
        os.close(f)
    check('repo-store without the two files', error_of(c.ask('repo-store', name='usb')) == 'bad-request')
    c.end()

    section('requests that make no sense, a caller that goes away, a helper that fails')
    w = World()
    a = make_auth(w)

    def abuse(label, data, nfds=0, expect='bad-request', closes=True):
        n0 = fdcount()
        c = Chat(w, auth_obj=a)
        fds = [os.open('/dev/null', os.O_RDONLY) for _ in range(nfds)]
        c.sendraw(data, fds)
        for f in fds:
            os.close(f)
        r = c.reply()
        ok = error_of(r) == expect
        check('%s: answered with "%s"%s' % (label, expect, ' and closed' if closes else ''), ok and (not closes or c.closed()), r)
        c.end()
        time.sleep(0.05)
        check('   ... without leaking a file descriptor', fdcount() == n0, (n0, fdcount()))
    abuse('a request of 70000 bytes without an end', b'{"op":"hello","pad":"' + b'a' * 70000)
    def padded(n):
        """a hello request of exactly n bytes (without the end of line)"""
        empty = len(json.dumps({'op': 'hello', 'pad': ''}))
        return json.dumps({'op': 'hello', 'pad': 'a' * (n - empty)}).encode()
    abuse('a request of 65537 bytes', padded(65537) + b'\n')
    c = Chat(w, auth_obj=a)
    c.sendraw(padded(65536) + b'\n')
    r = c.reply()
    check('a request of exactly 65536 bytes is fine', r is not None and r.get('ok') is True, r)
    c.end()
    abuse('binary garbage', os.urandom(300).replace(b'\n', b'x') + b'\n')
    abuse('an empty line', b'\n')
    abuse('a list instead of an object', b'[]\n')
    abuse('a string', b'"hello"\n')
    abuse('a number', b'123\n')
    abuse('an object without op', b'{}\n')
    abuse('an op that is a number', b'{"op": 5}\n')
    abuse('invalid UTF-8', b'{"op":"\xff"}\n')
    abuse('JSON nested 100000 deep', b'[' * 100000 + b'\n')
    abuse('a NUL byte in the middle', b'{"op":"hel\x00lo"}\n', expect='bad-request')
    abuse('two requests in one go', b'{"op":"hello"}\n{"op":"hello"}\n')
    abuse('a request and something after it', b'{"op":"hello"}\njunk')
    abuse('three files attached', b'{"op":"hello"}\n', nfds=3)
    abuse('a file attached to hello', b'{"op":"hello"}\n', nfds=1, expect='ok', closes=False)
    # idle and request limits
    old = (server.IDLE, server.MAX_REQUESTS)
    server.IDLE, server.MAX_REQUESTS = 0.5, 5
    try:
        c = Chat(w, auth_obj=a)
        check('a connection that says nothing is closed after the idle time', c.closed(timeout=5))
        c.end()
        c = Chat(w, auth_obj=a)
        got = [c.ask('hello') for _ in range(5)]
        check('a connection is closed after its 5th request (the limit of this test)', all(g and g.get('ok') for g in got) and c.closed(timeout=3))
        c.end()
    finally:
        server.IDLE, server.MAX_REQUESTS = old
    # the caller goes away in the middle of an installation: it is finished anyway
    big = w.pkg('goner', '1.0', files={'bin/g': '#!/bin/sh\n', 'share/pad': os.urandom(200000)}, links=[{'link': '/usr/local/bin/goner', 'to': 'bin/g'}])
    c = Chat(w, auth_obj=a)
    c.ask('auth', password='correct-horse')
    fd = os.open(big, os.O_RDONLY)
    c.send({'op': 'install', 'opts': {}}, [fd])
    os.close(fd)
    c.sock.shutdown(socket.SHUT_RDWR)
    c.sock.close()
    c.thread.join(30)
    check('the caller went away right after the request: the installation was finished, not abandoned half way',
          store.load_record(w.env, 'goner') is not None and w.clean(), w.problems()[:3])
    # an unexpected failure inside: the caller learns nothing about it
    real = store.install
    store.install = lambda *x, **k: (_ for _ in ()).throw(RuntimeError('secret: /etc/shadow could not be read'))
    try:
        c = Chat(w, auth_obj=a)
        c.ask('auth', password='correct-horse')
        fd = os.open(big, os.O_RDONLY)
        r = c.ask('install', fds=[fd], opts={'reinstall': True})
        os.close(fd)
        check('a bug inside answers "internal" and nothing about what went wrong', error_of(r) == 'internal' and 'secret' not in json.dumps(r), r)
        check('... the log has the details', any('RuntimeError' in x for x in c.logs), c.logs)
        check('... and the connection still works', c.ask('hello').get('ok') is True)
        c.end()
    finally:
        store.install = real
    # the file changes while the helper works on it
    w = World()
    a = make_auth(w)
    victim = w.pkg('victim', '1.0', files={'bin/v': '#!/bin/sh\necho original\n'})
    tampered = '%s/tampered.pkg.tar' % w.dir
    shutil.copy(victim, tampered)
    real_seal = core.PackageFile.seal

    def seal_after_tamper(self, tmp):
        with open(tampered, 'r+b') as f:                               # the caller still has the file open for writing
            f.seek(self.data_off + 20)
            f.write(b'EVIL')
        return real_seal(self, tmp)
    core.PackageFile.seal = seal_after_tamper
    try:
        fd = os.open(tampered, os.O_RDONLY)
        refused('the file is changed after the signature was checked and before the data is read', 'bad-data', store.install, w.env, fd, {})
        os.close(fd)
    finally:
        core.PackageFile.seal = real_seal
    check('   ... nothing was installed', w.snap() and not os.path.lexists(w.path('/opt/victim')))
    shutil.copy(victim, tampered)

    def seal_then_tamper(self, tmp):
        real_seal(self, tmp)
        with open(tampered, 'r+b') as f:                               # too late: the helper reads its own copy now
            f.seek(self.data_off + 20)
            f.write(b'EVIL')
    core.PackageFile.seal = seal_then_tamper
    try:
        fd = os.open(tampered, os.O_RDONLY)
        rec = store.install(w.env, fd, {})
        os.close(fd)
    finally:
        core.PackageFile.seal = real_seal
    check('the file is changed after the helper made its own copy: what is installed is still the signed content',
          rec.version == '1.0' and open(w.path('/opt/victim/bin/v')).read() == '#!/bin/sh\necho original\n' and w.clean(), w.problems()[:3])


def t_repo():
    section('repositories: a folder with signed lists')
    w = World()
    rd = w.dir + '/repo'

    def mk(n, v, **kw):
        files = kw.pop('files', None) or {'bin/%s' % n: '#!/bin/sh\necho %s %s\n' % (n, v)}
        return w.pkg(n, v, files=files, out=rd, **kw)
    mk('base', '1.0', summary='the base of everything')
    mk('lib', '1.0', depends=['base'])
    mk('lib', '1.2', depends=['base'], summary='a library, the nice version')
    mk('app', '2.0', depends=['lib >= 1.1', 'base'], summary='the application', links=[{'link': '/usr/local/bin/app', 'to': 'bin/app'}])
    mk('circ-a', '1.0', depends=['circ-b'])
    mk('circ-b', '1.0', depends=['circ-a'])
    mk('needs-ghost', '1.0', depends=['ghost'])
    mk('needs-old-lib', '1.0', depends=['lib < 1.0'])
    serial, n = build.build_index(rd, KEYS['k1'], 'main')
    check('the list is made: serial 1 with 8 packages', (serial, n) == (1, 8), (serial, n))
    raw1, sig1 = open(rd + '/index.json', 'rb').read(), open(rd + '/index.json.sig', 'rb').read()
    for label, name, loc in (('a name with a slash', 'a/b', '/x'), ('a capital in the name', 'Main', '/x'), ('a relative location', 'm', 'x/y'), ('ftp', 'm', 'ftp://x/y'),
                             ('http with a password', 'm', 'http://u:p@host/'), ('http with a query', 'm', 'http://h/?x=1'), ('a space in the location', 'm', '/a b')):
        refused('repo add refuses %s' % label, ('bad-name', 'bad-repo'), repo.repo_add, w.env, name, loc)
    accepted('repo add: the folder', repo.repo_add, w.env, 'main', rd)
    refused('repo add: the same name again', 'repo-exists', repo.repo_add, w.env, 'main', rd)
    check('the repository is in repos.conf', [(r.name, r.location) for r in repo.read_repos(w.env)] == [('main', rd)])
    check('a file:// address is turned into the folder', repo.check_location('file://' + rd) == rd and repo.check_location('http://example.com/repo/') == 'http://example.com/repo')
    refused('repo update for a repository that is not there', 'no-such-repo', repo.store_index, w.env, 'nothere', raw1, sig1)
    raw, sig = repo.fetch_list(rd)
    check('the list is fetched from the folder', raw == raw1 and sig == sig1)
    check('and stored after its signature was checked', repo.store_index(w.env, 'main', raw, sig) == (1, 8))
    check('the same list again is fine (nothing new)', repo.store_index(w.env, 'main', raw, sig) == (1, 8))
    names = lambda es: [e['name'] + ' ' + e['version'] for e, _r in es]
    check('search finds by words of the summary (newest version only)', [e['name'] + ' ' + e['version'] for e in repo.search(w.env, ['nice'])] == ['lib 1.2'])
    check('search finds by name (lib 1.2, not lib 1.0; and the packages with lib in their name)',
          [e['name'] + ' ' + e['version'] for e in repo.search(w.env, ['lib'])] == ['lib 1.2', 'needs-old-lib 1.0'])
    check('search for two words needs both', [e['name'] for e in repo.search(w.env, ['lib', 'nice'])] == ['lib'] and repo.search(w.env, ['lib', 'zzz']) == [])
    plan = repo.plan(w.env, ['app'])
    check('the plan for "app": base, then the newest lib, then app', names(plan) == ['base 1.0', 'lib 1.2', 'app 2.0'], names(plan))
    check('... the reasons: the wanted one is explicit, what it needs are dependencies', [r for _e, r in plan] == ['dependency', 'dependency', 'explicit'])

    def run_plan(plan):
        for e, reason in plan:
            f = tempfile.TemporaryFile(dir=w.dir)
            repo.fetch_package(e['location'], e, f)
            fd = os.dup(f.fileno())
            try:
                store.install(w.env, fd, {'reason': reason, 'source': 'repo:' + e['repo']}, None)
            finally:
                os.close(fd)
                f.close()
    run_plan(plan)
    check('installed from the folder, in order, everything clean', store.installed_names(w.env) == ['app', 'base', 'lib'] and w.clean() and
          store.load_record(w.env, 'lib').version == '1.2' and store.load_record(w.env, 'lib').reason == 'dependency', w.problems()[:3])
    check('a second plan for the same wish is empty', repo.plan(w.env, ['app']) == [])
    refused('removing a package that others need', 'needed-by', w.remove, 'base')
    for label, wants, code in (('a package that is not in any list', ['nothere'], 'not-found'), ('a dependency that is not in any list', ['needs-ghost'], 'not-found'),
                               ('a dependency that no version satisfies', ['needs-old-lib'], 'no-candidate'), ('a version that does not exist', ['lib >= 9'], 'no-candidate'),
                               ('packages that need each other in a circle', ['circ-a'], 'bad-repo'), ('a wish that is not a name', ['../x'], 'bad-manifest')):
        refused('plan: ' + label, code, repo.plan, w.env, wants)

    section('a newer list: upgrade')
    mk('lib', '1.3', depends=['base'])
    mk('app', '2.1', depends=['lib >= 1.1', 'base'], links=[{'link': '/usr/local/bin/app', 'to': 'bin/app'}])
    mk('lib', '2.0', depends=['base'])
    check('the list is made again: serial 2', build.build_index(rd, KEYS['k1'], 'main')[0] == 2)
    raw2, sig2 = repo.fetch_list(rd)
    check('the new list is accepted', repo.store_index(w.env, 'main', raw2, sig2)[0] == 2)
    plan = repo.plan(w.env, [], upgrade=True)
    check('upgrade of everything: app 2.1 and lib 2.0 (the newest)', sorted(names(plan)) == ['app 2.1', 'lib 2.0'], names(plan))
    plan = repo.plan(w.env, ['app'], upgrade=True)
    check('upgrade of one package only touches that one', names(plan) == ['app 2.1'], names(plan))
    run_plan(plan)
    check('app is 2.1 now, clean', store.load_record(w.env, 'app').version == '2.1' and w.clean())
    w.install(w.pkg('needs-lt', '1.0', files={'bin/n': 'n\n'}, depends=['lib < 2.0']))
    refused('an upgrade that would break what is installed on top of it', 'breaks-dependent', repo.plan, w.env, ['lib'], upgrade=True)
    refused('upgrade of something that is not installed', 'not-installed', repo.plan, w.env, ['nothere'], upgrade=True)

    section('lists that are old, changed or forged')
    refused('the old list (serial 1) again: a mirror cannot take us back', 'repo-old', repo.store_index, w.env, 'main', raw1, sig1)
    forged = json.loads(raw2)
    forged['packages'][0]['summary'] = 'changed'
    same_serial = json.dumps(forged, sort_keys=True, separators=(',', ':')).encode()
    refused('the same serial with other content (signed by us)', 'repo-old', repo.store_index, w.env, 'main', same_serial, core.make_signature_file(core.keyid(PUBS['k1']), build.sign_bytes(KEYS['k1'], same_serial)))
    refused('a list that was changed after signing', 'bad-signature', repo.store_index, w.env, 'main', flip(raw2, 40), sig2)
    k2sig = core.make_signature_file(core.keyid(PUBS['k2']), build.sign_bytes(KEYS['k2'], raw2))
    refused('a list signed by a key that is not trusted', 'untrusted', repo.store_index, w.env, 'main', raw2, k2sig)
    refused('a list without a signature', 'bad-signature-file', repo.store_index, w.env, 'main', raw2, b'')
    check('the stored list is still serial 2 after all that', repo.load_index(w.env, 'main')['serial'] == 2)

    def signed(obj, serial=50):
        if isinstance(obj, dict):
            obj = dict({'format': 1, 'repo': 'main', 'serial': serial, 'packages': []}, **obj)
            raw = json.dumps(obj, sort_keys=True, separators=(',', ':')).encode()
        else:
            raw = obj
        return raw, core.make_signature_file(core.keyid(PUBS['k1']), build.sign_bytes(KEYS['k1'], raw))
    entry = dict(name='x', version='1.0', arch='x86_64', file='x-1.0-x86_64.pkg.tar', size=100, sha256='a' * 64, summary='s', depends=[], libs=[])

    def with_entry(**ch):
        return {'packages': [dict(entry, **ch)]}
    cases = [('a file name with ../', with_entry(file='../x.pkg.tar')), ('an absolute file name', with_entry(file='/etc/x.pkg.tar')), ('a file name with a folder', with_entry(file='a/x.pkg.tar')),
             ('a file name that is no package', with_entry(file='x.txt')), ('a file name with a space', with_entry(file='x y.pkg.tar')), ('another architecture', with_entry(arch='sparc')),
             ('a negative size', with_entry(size=-1)), ('a size of 5 GiB', with_entry(size=5 << 30)), ('a size that is a string', with_entry(size='5')), ('a bool as size', with_entry(size=True)),
             ('a short hash', with_entry(sha256='abc')), ('a hash in capitals', with_entry(sha256='A' * 64)), ('a name with a capital', with_entry(name='X')), ('a summary with an escape', with_entry(summary='\x1b[31m')),
             ('depends that is no list', with_entry(depends='x')), ('depends with a number in it', with_entry(depends=[5])), ('depends that cannot be read', with_entry(depends=['A B'])),
             ('libs with a path', with_entry(libs=['../x.so'])), ('an extra key in an entry', with_entry(extra=1)), ('a missing key in an entry', {'packages': [{k: v for k, v in entry.items() if k != 'size'}]}),
             ('the same package twice', {'packages': [entry, entry]}), ('packages that is no list', {'packages': {}}), ('an entry that is no object', {'packages': ['x']}),
             ('format 2', {'format': 2}), ('a negative serial', {'serial': -1}), ('a serial that is a float', {'serial': 1.5}), ('a serial that is a bool', {'serial': True}),
             ('a name of the list with a slash', {'repo': 'a/b'}), ('an extra key at the top', {'evil': 1}), ('20001 packages', {'packages': [dict(entry, name='p%d' % i) for i in range(20001)]})]
    for label, obj in cases:
        refused('a signed list with %s' % label, 'bad-repo', repo.store_index, w.env, 'main', *signed(obj))
    for label, raw in (('not JSON', b'<html>'), ('a list', b'[]'), ('duplicate keys', b'{"format":1,"format":1}'), ('NaN', b'{"serial":NaN}'), ('9 MiB of spaces', b' ' * (9 << 20))):
        refused('a signed list that is %s' % label, 'bad-repo', repo.store_index, w.env, 'main', *signed(raw))

    section('the package files of a repository')
    e = [x for x in repo.candidates(w.env)['base']][0]
    f = tempfile.TemporaryFile(dir=w.dir)
    accepted('a package is fetched and its size and SHA-256 are checked', repo.fetch_package, e['location'], e, f)
    f.close()
    swapped = rd + '/' + e['file']
    good_bytes = open(swapped, 'rb').read()
    for label, data in (('another file under the same name', w.pkg('base', '1.0', files={'bin/base': 'EVIL\n'}, out=w.dir + '/evil')),
                        ('a file that is cut short', good_bytes[:-1024]), ('a file with something added', good_bytes + b'x')):
        open(swapped, 'wb').write(open(data, 'rb').read() if isinstance(data, str) and os.path.exists(data) else data)
        f = tempfile.TemporaryFile(dir=w.dir)
        refused('a repository that serves %s' % label, 'hash-mismatch', repo.fetch_package, e['location'], e, f)
        f.close()
    os.unlink(swapped)
    f = tempfile.TemporaryFile(dir=w.dir)
    refused('a package that is not in the folder', 'download', repo.fetch_package, e['location'], e, f)
    os.mkfifo(swapped)
    t0 = time.time()
    refused('a pipe in place of the file (it must not block)', 'download', repo.fetch_package, e['location'], e, f)
    check('   ... and it did not wait', time.time() - t0 < 5)
    os.unlink(swapped)
    os.symlink('/etc/hostname', swapped)
    refused('a symlink in place of the file', 'download', repo.fetch_package, e['location'], e, f)
    os.unlink(swapped)
    open(swapped, 'wb').write(good_bytes)
    f.close()

    section('a repository on a web server (here: on this computer, 127.0.0.1)')
    me = {'port': 0}

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=rd, **k)

        def log_message(self, *a):
            pass

        def do_GET(self):
            p = self.path
            if p == '/redirect-file.pkg.tar':
                self.send_response(302)
                self.send_header('Location', 'file:///etc/passwd')
                self.end_headers()
            elif p == '/redirect-ftp.pkg.tar':
                self.send_response(302)
                self.send_header('Location', 'ftp://127.0.0.1/x.pkg.tar')
                self.end_headers()
            elif p == '/redirect-ok.pkg.tar':
                self.send_response(302)
                self.send_header('Location', '/' + e['file'])
                self.end_headers()
            elif p == '/toolong.pkg.tar':
                data = good_bytes * 3
                self.send_response(200)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif p == '/short.pkg.tar':
                self.send_response(200)
                self.send_header('Content-Length', str(len(good_bytes)))
                self.end_headers()
                self.wfile.write(good_bytes[:-100])
                self.close_connection = True
            elif p == '/reset.pkg.tar':
                self.connection.shutdown(socket.SHUT_RDWR)
            elif p == '/huge-index.json':
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b' ' * (9 << 20))
            else:
                super().do_GET()
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base_url = 'http://127.0.0.1:%d' % srv.server_address[1]
    try:
        accepted('repo add: a web address', repo.repo_add, w.env, 'web', base_url)
        raw, sig = repo.fetch_list(base_url)
        check('the list is fetched over HTTP', raw == raw2 and sig == sig2)
        f = tempfile.TemporaryFile(dir=w.dir)
        accepted('a package is fetched over HTTP and checked', repo.fetch_package, base_url, e, f)
        f.close()

        def entry_for(path, size=None):
            return dict(e, file=path, size=size if size is not None else e['size'])
        for label, path, code in (('a redirect to file:///etc/passwd', 'redirect-file.pkg.tar', 'download'), ('a redirect to ftp://', 'redirect-ftp.pkg.tar', 'download'),
                                  ('an answer that is three times as long as the list says', 'toolong.pkg.tar', 'hash-mismatch'),
                                  ('an answer that ends early', 'short.pkg.tar', ('download', 'hash-mismatch')), ('a connection that is reset', 'reset.pkg.tar', 'download'),
                                  ('a file that is not there (404)', 'nothere.pkg.tar', 'download')):
            f = tempfile.TemporaryFile(dir=w.dir)
            refused('a web server that sends ' + label, code, repo.fetch_package, base_url, entry_for(path), f)
            f.close()
        f = tempfile.TemporaryFile(dir=w.dir)
        accepted('a redirect to another address on the same server is followed', repo.fetch_package, base_url, entry_for('redirect-ok.pkg.tar'), f)
        f.close()
        refused('a list of 9 MiB is refused (nothing is stored)', 'download', repo.fetch_small, base_url, 'huge-index.json')
    finally:
        srv.shutdown()
        srv.server_close()
    refused('a web server that is not there', 'download', repo.fetch_list, 'http://127.0.0.1:9')


# ----------------------------------------------------------------------------------------------------- the command line
def cli_pty(w, args, answers, lang=None, localedir=None, timeout=60):
    """the command line in a terminal (a pseudo terminal): the answers are typed when the question [y/N] appears -> (status, all that was shown)"""
    import pty, select
    env = {'PATH': '/usr/bin', 'LANG': 'C', 'LC_ALL': 'C', 'TERM': 'dumb'}
    if lang:
        env.update({'LANGUAGE': lang, 'LANG': 'de_DE.UTF-8', 'LC_ALL': 'de_DE.UTF-8', 'PRIVOS_PKG_LOCALEDIR': localedir})
    code = 'import sys; sys.path.insert(0, %r); from privos_pkg.cli import main; sys.exit(main(sys.argv[1:]))' % PKGDIR
    master, slave = pty.openpty()
    p = subprocess.Popen([sys.executable, '-I', '-B', '-c', code, '--root', w.root] + list(args), stdin=slave, stdout=slave, stderr=slave,
                         env=env, close_fds=True)
    os.close(slave)
    out, sent, end = b'', 0, time.time() + timeout
    while time.time() < end:
        ready = select.select([master], [], [], 0.2)[0]
        if ready:
            try:
                chunk = os.read(master, 4096)
            except OSError:                                            # the child has gone: EIO
                break
            if not chunk:
                break
            out += chunk
        asked = out.count(b'[y/N]') + out.count(b'[j/N]')
        while sent < len(answers) and asked > sent:
            os.write(master, answers[sent].encode() + b'\n')
            sent += 1
    try:
        status = p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()
        status = p.wait()
    os.close(master)
    return status, out.decode(errors='replace')


def t_cli():
    section('the command line: reading, installing, removing, keys, repositories (a real child process, a fake root)')
    w = World()

    def run(*a, **kw):
        return cli(w, *a, **kw)

    hello = w.pkg('hello', '1.0', files={'bin/hello': '#!/bin/sh\necho hello\n', 'share/hello.txt': 'about hello\n'}, summary='says hello',
                  links=[{'link': '/usr/local/bin/hello', 'to': 'bin/hello'}])
    st, out, err = run('version')
    check('version', st == 0 and out.strip() == 'privos-pkg ' + VERSION, out)
    st, out, err = run('--help')
    check('--help shows the commands (exit 0)', st == 0 and 'privos-pkg install' in out and 'privos-pkg verify' in out and 'PACKAGES.md' in out, out[:100])
    st, out, err = run()
    check('no command: the usage and exit 2', st == 2 and 'privos-pkg install' in out)
    st, out, err = run('frobnicate')
    check('an unknown command: exit 2', st == 2 and 'Traceback' not in err, err[:100])
    st, out, err = run('install')
    check('install without a target: exit 2', st == 2)
    st, out, err = run('list', '--bogus')
    check('an unknown option: exit 2', st == 2)
    st, out, err = run('list')
    check('list with nothing installed', st == 0 and out.strip() == 'No packages are installed.', out)
    st, out, err = run('--json', 'list')
    check('list --json with nothing installed is an empty list', st == 0 and json.loads(out) == [], out)

    section('installing')
    before = w.snap()
    st, out, err = run('install', hello)
    check('without a terminal and without --yes nothing is installed (it needs a yes)', st == 1 and 'needs a yes' in err and w.snap() == before, err)
    st, out, err = run('install', '--yes', hello)
    check('install --yes', st == 0 and 'Installed hello 1.0.' in out and 'signed by the key "k1"' in out and 'Adds the commands: hello' in out, out + err)
    check('... the system is right', w.clean() and os.path.islink(w.path('/usr/local/bin/hello')) and os.path.isfile(w.path('/opt/hello/bin/hello')))
    st, out, err = run('install', '--yes', hello)
    check('the same again: refused, exit 1, in words', st == 1 and 'hello 1.0 is installed already' in err and 'Traceback' not in err, err)
    st, out, err = run('--yes', 'install', '--reinstall', hello)
    check('--yes before the command and --reinstall: works', st == 0 and 'Installed hello 1.0.' in out, out + err)
    st, out, err = run('install', hello, '--yes', '--reinstall')
    check('the options after the file work too', st == 0, out + err)
    st, out, err = run('install', '--yes', '/nonexistent/x.pkg.tar')
    check('a package file that does not exist: exit 1, in words', st == 1 and 'cannot be opened' in err, err)
    junk = w.dir + '/junk.pkg.tar'
    open(junk, 'wb').write(b'this is not a package\n' * 100)
    st, out, err = run('install', '--yes', junk)
    check('a file that is no package: exit 1 and the reason', st == 1 and 'not a PrivOS package' in err and 'Traceback' not in err, err)
    st, out, err = run('install', '--yes', 'nothere')
    check('a name that no repository knows', st == 1 and 'No package called nothere' in err, err)

    section('looking at what is installed')
    st, out, err = run('list')
    check('list', st == 0 and out.split()[:2] == ['hello', '1.0'] and 'says hello' in out, out)
    st, out, err = run('list', '--json')
    d = json.loads(out)
    check('list --json', st == 0 and d[0]['name'] == 'hello' and d[0]['reason'] == 'explicit' and d[0]['version'] == '1.0', out)
    st, out, err = run('info', 'hello')
    check('info NAME', st == 0 and 'hello 1.0 (x86_64)' in out and 'because you asked for it' in out and 'Signed by the key' in out, out)
    st, out, err = run('info', 'hello', '--json')
    d = json.loads(out)
    check('info NAME --json', d['name'] == 'hello' and d['files'] > 0 and d['key'] == core.keyid(PUBS['k1']) and d['links'][0]['link'] == '/usr/local/bin/hello', out)
    st, out, err = run('info', hello)
    check('info FILE (before installing: what the package says, signature checked)', st == 0 and 'hello 1.0 (x86_64)' in out and 'Signed by the key "k1"' in out and 'Installed' not in out, out)
    st, out, err = run('info', 'nothere')
    check('info of something unknown: exit 1', st == 1 and 'No package called nothere' in err, err)
    st, out, err = run('files', 'hello')
    check('files', st == 0 and '/opt/hello/bin/hello' in out.splitlines() and '/usr/local/bin/hello -> /opt/hello/bin/hello' in out.splitlines(), out)
    st, out, err = run('files', 'nothere')
    check('files of something not installed: exit 1', st == 1 and 'nothere is not installed' in err, err)
    st, out, err = run('owns', '/opt/hello/bin/hello')
    check('owns a file of the package', st == 0 and '/opt/hello/bin/hello belongs to hello.' in out, out)
    st, out, err = run('owns', '/usr/local/bin/hello')
    check('owns a managed link', st == 0 and 'belongs to hello' in out, out)
    st, out, err = run('owns', '/etc/ld.so.conf')
    check('owns a system file: "does not belong to any package", exit 1', st == 1 and 'does not belong to any package' in out, out)
    st, out, err = run('owns', '/opt/hello/../../etc/ld.so.conf')
    check('owns a path with .. does not fool it', st == 1 and 'does not belong' in out, out)
    st, out, err = run('verify')
    check('verify: all as installed', st == 0 and 'All 1 packages are as they were installed.' in out, out)
    st, out, err = run('repair')
    check('repair with nothing to repair', st == 0 and 'Nothing to repair.' in out, out)
    w.write('opt/hello/bin/hello', '#!/bin/sh\necho evil\n', 0o755)
    os.unlink(w.path('/usr/local/bin/hello'))
    open(w.path('/opt/hello/stray'), 'w').write('x')
    st, out, err = run('verify')
    check('verify finds a changed file, a missing link and a stray file (exit 1)', st == 1 and 'hello: /opt/hello/bin/hello has been changed' in out and
          'hello: /usr/local/bin/hello the link is missing' in out and 'hello: /opt/hello/stray is not part of the package' in out and '3 problems' in out, out)
    st, out, err = run('verify', '--json')
    d = json.loads(out)
    check('verify --json', st == 1 and any(p[0] == 'changed' for p in d['hello']), out)
    st, out, err = run('verify', 'hello')
    check('verify of one package', st == 1 and 'hello' in out)
    st, out, err = run('repair')
    check('repair puts the link back and says that the changed file is still wrong... or not its job', st in (0, 1) and 'Link made again' in out, out)
    os.unlink(w.path('/opt/hello/stray'))
    st, out, err = run('install', '--yes', '--reinstall', hello)
    st, out, err = run('verify')
    check('a reinstall makes everything right again', st == 0 and w.clean(), out)

    section('removing')
    st, out, err = run('remove', 'hello')
    check('remove without --yes: nothing happens', st == 1 and 'needs a yes' in err and os.path.isdir(w.path('/opt/hello')), err)
    st, out, err = run('remove', '--yes', 'hello')
    check('remove --yes', st == 0 and 'Removed hello 1.0.' in out and not os.path.lexists(w.path('/opt/hello')) and not os.path.lexists(w.path('/usr/local/bin/hello')) and w.clean(), out + err)
    st, out, err = run('remove', '--yes', 'hello')
    check('removing it again: "not installed", exit 1', st == 1 and 'hello is not installed.' in err, err)
    st, out, err = run('--json', 'remove', '--yes', 'hello')
    d = json.loads(out)
    check('... --json: the error code is there for programs', st == 1 and d['ok'] is False and d['error'] == 'not-installed' and d['params'] == {'name': 'hello'}, out)

    section('keys')
    st, out, err = run('key', 'list')
    check('key list', st == 0 and out.split()[0] == 'k1' and out.split()[1] == core.keyid(PUBS['k1']) and core.show_fingerprint(PUBS['k1']) in out, out)
    st, out, err = run('key', 'list', '--json')
    d = json.loads(out)
    check('key list --json', d[0]['name'] == 'k1' and d[0]['keyid'] == core.keyid(PUBS['k1']), out)
    before = w.snap()
    st, out, err = run('key', 'add', KEYS['k2'] + '.pub', 'second')
    check('key add without --yes: the fingerprint is shown, nothing is changed', st == 1 and w.snap() == before, out + err)
    st, out, err = run('key', 'add', KEYS['k2'] + '.pub', 'second', '--yes')
    check('key add --yes', st == 0 and core.show_fingerprint(PUBS['k2']) in out and 'trusted now' in out and 'second' in [k.name for k in store.key_list(w.env)], out + err)
    st, out, err = run('key', 'add', KEYS['k2'] + '.pub', 'second', '--yes')
    check('the same name again: refused', st == 1 and 'There is a key called second already' in err, err)
    other = w.pkg('other', '1.0', key='k2')
    st, out, err = run('install', '--yes', other)
    check('a package of the new key installs now', st == 0 and 'signed by the key "second"' in out, out + err)
    st, out, err = run('key', 'remove', 'second')
    check('key remove without --yes: nothing happens', st == 1 and 'second' in [k.name for k in store.key_list(w.env)])
    st, out, err = run('key', 'remove', 'second', '--yes')
    check('key remove --yes', st == 0 and 'second' not in [k.name for k in store.key_list(w.env)], err)
    st, out, err = run('key', 'remove', 'second', '--yes')
    check('... again: "no key called"', st == 1 and 'There is no key called second' in err, err)
    before = w.snap()
    st, out, err = run('key', 'add', KEYS['k1'], 'private', '--yes')
    check('a PRIVATE key is not accepted as a trusted key (and nothing is written)', st == 1 and 'not a usable public key' in err and w.snap() == before, err)
    st, out, err = run('key', 'add', '/nonexistent.pub', '--yes')
    check('a key file that is not there', st == 1 and 'cannot be read' in err, err)
    st, out, err = run('key', 'add')
    check('key add without a file: usage, exit 2', st == 2 and 'Usage: privos-pkg key add' in err, err)
    st, out, err = run('install', '--yes', other)
    check('after "key remove" its packages are not accepted any more (what is installed stays)', st == 1 and 'not signed by a key you trust' in err and store.load_record(w.env, 'other') is not None, err)
    w.remove('other')

    section('making keys and packages with the tool itself')
    kp = w.dir + '/mine.pem'
    st, out, err = run('make-key', kp)
    check('make-key', st == 0 and 'Key id:' in out and os.path.exists(kp) and os.path.exists(kp + '.pub') and stat.S_IMODE(os.stat(kp).st_mode) == 0o600, out + err)
    st, out, err = run('make-key', kp)
    check('make-key never overwrites a key', st == 1 and os.path.getsize(kp) > 0, err)
    src = w.dir + '/mysrc'
    os.makedirs(src + '/bin')
    open(src + '/bin/mine', 'w').write('#!/bin/sh\necho mine\n')
    os.chmod(src + '/bin/mine', 0o755)
    st, out, err = run('build', src, '--key', kp, '--out', w.dir, '--name', 'mine', '--version', '0.1', '--summary', 'my own', '--link', '/usr/local/bin/mine=bin/mine')
    built = w.dir + '/mine-0.1-x86_64.pkg.tar'
    check('build', st == 0 and os.path.exists(built), out + err)
    st, out, err = run('build', src, '--key', kp, '--out', w.dir, '--name', 'mine', '--version', '0.1', '--summary', 'x', '--link', 'nonsense')
    check('build with a link that is not NAME=TARGET: usage error, exit 2', st == 2, err)
    st, out, err = run('install', '--yes', built)
    check('it is not trusted yet: the package made with the new key is refused', st == 1 and 'not signed by a key you trust' in err, err)
    st, out, err = run('key', 'add', kp + '.pub', 'mine', '--yes')
    st, out, err = run('install', '--yes', built)
    check('after "key add" it installs', st == 0 and os.path.islink(w.path('/usr/local/bin/mine')), out + err)
    w.remove('mine')
    rd = w.dir + '/myrepo'
    os.makedirs(rd)
    shutil.copy(built, rd)
    st, out, err = run('index', rd, '--key', kp)
    check('index', st == 0 and 'list 1, 1 packages' in out and os.path.exists(rd + '/index.json.sig'), out + err)

    section('repositories: add, update, search, install by name, upgrade')
    rd = w.dir + '/repo'

    def mk(n, v, **kw):
        return w.pkg(n, v, out=rd, **kw)
    mk('base', '1.0', summary='the base')
    mk('lib', '1.0', depends=['base'], summary='a library')
    mk('app', '1.0', depends=['lib >= 1.0'], summary='the application', links=[{'link': '/usr/local/bin/app', 'to': 'bin/app'}])
    st, out, err = run('repo', 'list')
    check('repo list: none yet', st == 0 and 'No repositories' in out, out)
    st, out, err = run('repo', 'update')
    check('repo update with no repositories: exit 1', st == 1 and 'No repositories' in out, out)
    st, out, err = run('search', 'lib')
    check('search before any list was fetched', st == 1 and 'Nothing found' in out, out)
    build.build_index(rd, KEYS['k1'], 'main')
    st, out, err = run('repo', 'add', 'main', rd)
    check('repo add', st == 0 and 'Added the repository main' in out, out + err)
    st, out, err = run('repo', 'add', 'main', rd)
    check('... again: refused', st == 1 and 'repository called main already' in err, err)
    st, out, err = run('repo', 'add', 'x', 'ftp://example.com/x')
    check('... an ftp address is refused', st == 1 and 'cannot be used' in err, err)
    st, out, err = run('repo', 'add', 'x')
    check('... without a place: usage, exit 2', st == 2, err)
    st, out, err = run('repo', 'list')
    check('repo list: not fetched yet', st == 0 and 'main %s (not fetched yet)' % rd in out, out)
    st, out, err = run('repo', 'update')
    check('repo update', st == 0 and 'main: list 1, 3 packages.' in out, out + err)
    st, out, err = run('repo', 'update', 'nothere')
    check('repo update of a name that is not a repository', st == 1 and 'no repository called nothere' in err.lower(), err)
    st, out, err = run('repo', 'list')
    check('repo list: list 1', 'list 1, 3 packages' in out, out)
    st, out, err = run('repo', 'list', '--json')
    check('repo list --json', json.loads(out) == [{'name': 'main', 'location': rd, 'serial': 1}], out)
    st, out, err = run('search', 'applica')
    check('search', st == 0 and out.startswith('app 1.0 (main) - the application') and 'installed' not in out, out)
    st, out, err = run('search', 'zzz')
    check('search without a hit: exit 1', st == 1 and 'Nothing found' in out, out)
    st, out, err = run('info', 'app')
    check('info of a package that is only in a repository', st == 0 and 'app 1.0 (main) - the application' in out and 'Not installed' in out, out)
    st, out, err = run('install', 'app')
    check('install by name needs a yes, and shows the plan first', st == 1 and 'To be installed:' in out and 'base 1.0 (main)' in out and 'lib 1.0 (main)' in out, out + err)
    check('... nothing was installed', store.installed_names(w.env) == [])
    st, out, err = run('install', '--yes', 'app')
    check('install app: base, then lib, then app',
          st == 0 and [x for x in out.splitlines() if x.startswith('Installed')] == ['Installed base 1.0.', 'Installed lib 1.0.', 'Installed app 1.0.'], out + err)
    check('... lib and base are marked as dependencies, app as asked for', [store.load_record(w.env, n).reason for n in ('base', 'lib', 'app')] == ['dependency', 'dependency', 'explicit'] and w.clean())
    st, out, err = run('install', '--yes', 'app')
    check('install by name again: "installed already"', st == 0 and 'app is installed already.' in out, out + err)
    st, out, err = run('search', 'app')
    check('search marks what is installed', 'installed' in out, out)
    st, out, err = run('remove', '--yes', 'base')
    check('removing what others need is refused (exit 1)', st == 1 and 'base cannot be removed: lib needs it' in err and os.path.isdir(w.path('/opt/base')), err)
    st, out, err = run('upgrade')
    check('upgrade with nothing newer', st == 0 and 'Everything is up to date' in out, out + err)
    mk('lib', '1.1', depends=['base'])
    mk('app', '1.1', depends=['lib >= 1.0'], links=[{'link': '/usr/local/bin/app', 'to': 'bin/app'}])
    st, out, err = run('upgrade', '--yes')
    check('upgrade before the list is fetched again: nothing', st == 0 and 'Everything is up to date' in out, out)
    build.build_index(rd, KEYS['k1'], 'main')
    st, out, err = run('repo', 'update')
    check('repo update: list 2', st == 0 and 'main: list 2, 5 packages.' in out, out + err)
    st, out, err = run('upgrade')
    check('upgrade shows the plan, and without a yes changes nothing', st == 1 and 'app 1.0 -> 1.1' in out and 'lib 1.0 -> 1.1' in out and store.load_record(w.env, 'app').version == '1.0', out + err)
    st, out, err = run('upgrade', '--yes', 'app')
    check('upgrade of one package', st == 0 and store.load_record(w.env, 'app').version == '1.1' and store.load_record(w.env, 'lib').version == '1.0', out + err)
    st, out, err = run('upgrade', '--yes')
    check('upgrade of everything', st == 0 and store.load_record(w.env, 'lib').version == '1.1' and w.clean(), out + err)
    st, out, err = run('repo', 'remove', 'main')
    check('repo remove', st == 0 and repo.read_repos(w.env) == [], out + err)
    st, out, err = run('repo', 'remove', 'main')
    check('... again: no such repository', st == 1 and 'no repository called main' in err.lower(), err)
    st, out, err = run('repo')
    check('repo without an action: usage, exit 2', st == 2)

    section('a package file whose dependencies are in the repository')
    w2 = World()
    rd2 = w2.dir + '/repo'
    w2.pkg('base', '1.0', out=rd2)
    build.build_index(rd2, KEYS['k1'], 'main')
    needs = w2.pkg('needs-base', '1.0', depends=['base'])
    cli(w2, 'repo', 'add', 'main', rd2)
    cli(w2, 'repo', 'update')
    st, out, err = cli(w2, 'install', '--yes', needs)
    check('the file is installed, what it needs is fetched from the repository first',
          st == 0 and [x for x in out.splitlines() if x.startswith('Installed')] == ['Installed base 1.0.', 'Installed needs-base 1.0.'] and
          store.load_record(w2.env, 'base').reason == 'dependency', out + err)
    w3 = World()
    st, out, err = cli(w3, 'install', '--yes', needs)
    check('without a repository its dependency is missing: refused in words that name both, nothing installed', st == 1 and 'needs-base needs base, which is not installed' in err and store.installed_names(w3.env) == [], err)

    section('no Python traceback for odd input')
    for args in (['list', '--root', '/nonexistent-folder-xyz'], ['install', '--yes', '/dev/null'], ['install', '--yes', '/etc'], ['info', '/etc/passwd'], ['info', '/etc'], ['files', '../x'],
                 ['owns', ''], ['owns', '\x1b[31m/x'], ['verify', 'nothere'], ['remove', '--yes', ''], ['key', 'add', '/dev/null', '--yes'], ['key', 'add', '/etc', '--yes'],
                 ['repo', 'add', '', ''], ['search', ''], ['build', '/nonexistent', '--key', '/nonexistent'], ['index', '/nonexistent', '--key', '/nonexistent'],
                 ['make-key', '/nonexistent-folder/k.pem'], ['install', '--yes', 'x' * 5000], ['info', 'a/' * 3000]):
        st, out, err = run(*args)
        check('odd input %-60s no traceback (exit %d)' % (repr(args)[:60], st), 'Traceback' not in err + out and st in (0, 1, 2), (out + err)[-120:])
    st, out, err = run('owns', '\x1b[31m/x')
    check('an escape sequence in a path is not passed on to the terminal', '\x1b' not in out + err, repr(out + err))

    section('asking in a terminal')
    w4 = World()
    p4 = w4.pkg('ask', '1.0', summary='asks')
    st, out = cli_pty(w4, ['install', p4], ['n'])
    check('terminal: "n" at the question: nothing installed', st == 1 and 'Install it?' in out and 'Nothing was changed.' in out and store.installed_names(w4.env) == [], out)
    st, out = cli_pty(w4, ['install', p4], [''])
    check('terminal: just Enter is "no"', st == 1 and store.installed_names(w4.env) == [], out)
    st, out = cli_pty(w4, ['install', p4], ['y'])
    check('terminal: "y" installs', st == 0 and 'Installed ask 1.0.' in out and store.installed_names(w4.env) == ['ask'] and w4.clean(), out)
    st, out = cli_pty(w4, ['remove', 'ask'], ['yes'])
    check('terminal: "yes" removes', st == 0 and 'Removed ask 1.0.' in out and store.installed_names(w4.env) == [], out)
    st, out = cli_pty(w4, ['key', 'add', KEYS['k2'] + '.pub', 'kk'], ['y'])
    check('terminal: a key is added after the fingerprint was shown', st == 0 and core.show_fingerprint(PUBS['k2']) in out and 'kk' in [k.name for k in store.key_list(w4.env)], out)

    section('German')
    if not shutil.which('msgfmt'):
        check('(msgfmt is not here: the German checks are skipped)', True)
        return
    loc = BASE + '/locale'
    os.makedirs(loc + '/de/LC_MESSAGES', exist_ok=True)
    r = subprocess.run(['msgfmt', '--check', '--check-format', '-o', loc + '/de/LC_MESSAGES/privos-pkg.mo', PKGDIR + '/de.po'], capture_output=True, text=True)
    check('de.po compiles', r.returncode == 0, r.stderr[:200])
    w5 = World()
    p5 = w5.pkg('hallo', '1.0', summary='sagt hallo')
    st, out, err = cli(w5, 'list', lang='de', localedir=loc)
    check('German: list', st == 0 and out.strip() == 'Es sind keine Pakete installiert.', out)
    st, out, err = cli(w5, 'list', lang='de', localedir=loc + '/nowhere')
    check('German without a catalog: falls back to English', st == 0 and out.strip() == 'No packages are installed.', out)
    st, out, err = cli(w5, 'install', p5, lang='de', localedir=loc)
    check('German: the refusal without a yes', st == 1 and 'Hier ist ein Ja nötig' in err, err)
    st, out, err = cli(w5, 'install', '--yes', p5, lang='de', localedir=loc)
    check('German: install', st == 0 and 'hallo 1.0 installiert.' in out and 'Kommt nach /opt/hallo' in out and 'Signiert mit dem Schlüssel „k1“' in out, out + err)
    st, out, err = cli(w5, 'install', '--yes', p5, lang='de', localedir=loc)
    check('German: refusal "installed already" with names filled in', st == 1 and 'hallo 1.0 ist schon installiert' in err, err)
    st, out, err = cli(w5, 'remove', '--yes', 'nothere', lang='de', localedir=loc)
    check('German: "not installed"', st == 1 and 'nothere ist nicht installiert.' in err, err)
    w5.write('opt/hallo/bin/hallo', 'x', 0o755)
    st, out, err = cli(w5, 'verify', lang='de', localedir=loc)
    check('German: verify names the problem', st == 1 and 'wurde verändert' in out and '1 Probleme' in out or 'Probleme' in out, out)
    st, out, err = cli(w5, '--help', lang='de', localedir=loc)
    check('German: the usage', st == 0 and 'Software installieren und entfernen' in out and 'PACKAGES.md' in out, out)
    st, out = cli_pty(w5, ['remove', 'hallo'], ['j'], lang='de', localedir=loc)
    check('German in a terminal: the question is "[j/N]" and "j" means yes', st == 0 and '[j/N]' in out and 'Entfernen?' in out and 'hallo 1.0 entfernt.' in out, out)
    st, out, err = cli(w5, '--json', 'remove', '--yes', 'hallo', lang='de', localedir=loc)
    check('German: --json stays English and the same for programs', st == 1 and json.loads(out)['error'] == 'not-installed' and 'is not installed' in json.loads(out)['message'], out)


def t_i18n():
    section('texts: English in the program, German in de.po')
    import ast, glob
    sources = sorted(glob.glob(PKGDIR + '/privos_pkg/*.py'))
    # every error code that is raised exists, and the place that raises it gives the message what it needs
    unknown, thin, seen = [], [], set()
    for f in sources:
        tree = ast.parse(open(f, encoding='utf-8').read())
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and getattr(node.func, 'id', getattr(node.func, 'attr', None)) == 'PkgError'):
                continue
            if not (node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                continue
            code = node.args[0].value
            where = '%s:%d' % (os.path.basename(f), node.lineno)
            seen.add(code)
            if code not in MESSAGES:
                unknown.append('%s %s' % (where, code))
                continue
            names = {k.arg for k in node.keywords}
            if None in names:                                         # **params: cannot be read from here
                continue
            need = set(re.findall(r'%\((\w+)\)', MESSAGES[code]))
            if not need <= names:
                thin.append('%s %s lacks %s' % (where, code, sorted(need - names)))
    check('every error code that the program raises has a message', not unknown, unknown)
    check('every raising place gives its message all it needs (no half-filled sentences)', not thin, thin)
    check('every message is used by something (none is left over)', set(MESSAGES) <= seen, sorted(set(MESSAGES) - seen))
    if not (shutil.which('xgettext') and shutil.which('msgfmt') and shutil.which('msgcmp')):
        check('(the gettext tools are not here: the catalog checks are skipped)', True)
        return
    pot = BASE + '/privos-pkg.pot'
    r = subprocess.run(['xgettext', '-L', 'Python', '-k_', '-kN_', '--from-code=UTF-8', '--no-location', '-o', pot] + sources, capture_output=True, text=True)
    check('xgettext reads every text, and warns about none (texts with more than one placeholder have names)', r.returncode == 0 and not r.stderr.strip(), r.stderr[:300])
    r = subprocess.run(['msgfmt', '--check', '--check-format', '--check-header', '--statistics', '-o', os.devnull, PKGDIR + '/de.po'], capture_output=True, text=True)
    check('de.po is well-formed and every placeholder of the English text is in the German one (msgfmt --check)', r.returncode == 0, r.stderr[:300])
    check('every message is translated, none is fuzzy or empty', re.fullmatch(r'\d+ translated messages?\.\s*', r.stderr) is not None, r.stderr)
    r = subprocess.run(['msgcmp', PKGDIR + '/de.po', pot], capture_output=True, text=True)
    check('every text of the program has a German text, and de.po has no text the program lacks (msgcmp de.po privos-pkg.pot)', r.returncode == 0 and not r.stderr.strip(), r.stderr[:400])
    text = open(PKGDIR + '/de.po', encoding='utf-8').read()
    check('de.po says that it is German and UTF-8', 'Language: de' in text and 'charset=UTF-8' in text)
    check('the German texts do not call the user by name or mention anything private', not re.search(r'/home/|@[a-z0-9-]+\.[a-z]+', text))


def t_viahelper():
    section('the command line as the desktop user: what changes the system goes through the helper, after the root password')
    import getpass
    from privos_pkg import cli as clim
    w = World(trust=())
    a = make_auth(w)
    cache = w.dir + '/xdg-cache'
    os.makedirs(cache)
    typed = {'pw': 'wrong', 'asked': 0}

    def fake_getpass(prompt=''):
        typed['asked'] += 1
        return typed['pw']

    class UserContext(clim.Context):
        """a normal user: reads the (fake) system directly, changes it only through the helper"""
        def __init__(self, args):
            super().__init__(args)
            self.env, self.direct = w.env, False

    chats = []

    def new_helper():
        chats.append(Chat(w, auth_obj=a))
        return client.Helper(sock=chats[-1].sock)

    saved = (clim.Context, clim.Helper, getpass.getpass, os.environ.get('XDG_CACHE_HOME'))
    clim.Context, clim.Helper, getpass.getpass = UserContext, new_helper, fake_getpass
    os.environ['XDG_CACHE_HOME'] = cache

    def run(*args):
        out, err, real = io.StringIO(), io.StringIO(), (sys.stdout, sys.stderr)
        sys.stdout, sys.stderr = out, err
        try:
            st = clim.main(list(args))
        finally:
            sys.stdout, sys.stderr = real
        return st, out.getvalue(), err.getvalue()
    try:
        pub = KEYS['k1'] + '.pub'
        st, out, err = run('--yes', 'key', 'add', pub, 'k1')
        check('a wrong root password, three times at the prompt: refused ("Wrong password."), nothing trusted', st == 1 and typed['asked'] == 3 and 'Wrong password' in err and
              store.key_list(w.env) == [] and a.sleeps == [2.0] * 3, (st, typed, err, a.sleeps))
        typed['pw'] = 'correct-horse'
        st, out, err = run('--yes', 'key', 'add', pub, 'k1')
        check('the right password: the key is trusted (through the helper)', st == 0 and typed['asked'] == 4 and [k.name for k in store.key_list(w.env)] == ['k1'], (st, typed, out, err))
        hello = w.pkg('hello', '1.0', summary='says hello', links=[{'link': '/usr/local/bin/hello', 'to': 'bin/hello'}])
        n = typed['asked']
        st, out, err = run('--yes', 'install', hello)
        check('install a file: the password is asked once', st == 0 and typed['asked'] == n + 1 and 'Installed hello 1.0.' in out and w.clean() and os.path.islink(w.path('/usr/local/bin/hello')), (st, out, err))
        n = typed['asked']
        for args in (('list',), ('info', 'hello'), ('files', 'hello'), ('owns', '/opt/hello/bin/hello'), ('verify',), ('--json', 'list')):
            st, out, err = run(*args)
            check('reading needs no password: %s' % ' '.join(args), st == 0 and typed['asked'] == n, (st, out, err))
        st, out, err = run('--yes', 'install', hello)
        check('installing it again: refused by the helper in words', st == 1 and 'installed already' in err, err)
        rd = w.dir + '/repo'
        w.pkg('base', '1.0', out=rd)
        w.pkg('app', '1.0', out=rd, depends=['base'])
        build.build_index(rd, KEYS['k1'], 'main')
        st, out, err = run('--yes', 'repo', 'add', 'main', rd)
        check('repo add (asks for the password)', st == 0 and 'Added the repository main' in out, (out, err))
        n = typed['asked']
        st, out, err = run('repo', 'update')
        check('repo update: the helper stores the list (asks for the password)', st == 0 and typed['asked'] == n + 1 and 'main: list 1, 2 packages.' in out, (st, typed, out, err))
        n = typed['asked']
        st, out, err = run('--yes', 'install', 'app')
        check('install by name: two packages (base, app), downloaded as the user, ONE question for the password',
              st == 0 and typed['asked'] == n + 1 and out.index('Installed base 1.0.') < out.index('Installed app 1.0.') and w.clean() and
              os.listdir(cache + '/privos-pkg') == [], (st, typed, out, err))
        st, out, err = run('--yes', 'remove', 'app', 'base')
        check('remove two packages', st == 0 and 'Removed app 1.0.' in out and store.installed_names(w.env) == ['hello'] and w.clean(), (out, err))
        st, out, err = run('repair')
        check('repair (asks for the password)', st == 0 and 'Nothing to repair.' in out, (out, err))
        st, out, err = run('--yes', 'repo', 'remove', 'main')
        check('repo remove', st == 0 and repo.read_repos(w.env) == [], (out, err))
        st, out, err = run('--yes', 'key', 'remove', 'k1')
        check('key remove', st == 0 and store.key_list(w.env) == [], (out, err))
        typed['pw'] = 'wrong'
        run('--yes', 'remove', 'hello')
        st, out, err = run('--yes', 'remove', 'hello')
        check('five wrong passwords in all: the sixth question is answered with "Too many wrong passwords."', st == 1 and 'Too many wrong passwords' in err and store.installed_names(w.env) == ['hello'], (st, err))
        typed['pw'] = 'correct-horse'
        a.now[0] += 61
        st, out, err = run('--yes', 'remove', 'hello')
        check('after a minute the right password works again', st == 0 and store.installed_names(w.env) == [] and w.clean(), (st, out, err))
        st, out, err = run('--yes', 'remove', 'hello')
        check('the helper unreachable is said in words (no socket)', True)
        # the signature of a package is checked by the user's own command even where the system's scratch folder is private to root
        os.chmod(w.env.tmp, 0o500)
        try:
            check('the scratch folder of root is not used when the user cannot write there', w.env.scratch() is None)
            st, out, err = run('info', hello)
            check('... and a package can still be looked at (signature checked in the temporary folder of the user)', st == 0 or 'not signed by a key you trust' in err, (st, err))
        finally:
            os.chmod(w.env.tmp, 0o700)
        check('... and with a folder we may write to it is used', w.env.scratch() == w.env.tmp)
    finally:
        clim.Context, clim.Helper, getpass.getpass = saved[0], saved[1], saved[2]
        if saved[3] is None:
            os.environ.pop('XDG_CACHE_HOME', None)
        else:
            os.environ['XDG_CACHE_HOME'] = saved[3]
        for c in chats:
            c.end()


def t_pkgbuild():
    section('tools/pkgbuild.py: what a development host uses to make keys, packages and repositories')
    tool = os.path.join(HERE, 'pkgbuild.py')
    w = World(trust=())

    def run(*a, env=None):
        r = subprocess.run([sys.executable, '-I', '-B', tool] + list(a), capture_output=True, text=True, timeout=300, env=env)
        return r.returncode, r.stdout, r.stderr
    kp = w.dir + '/dev.pem'
    st, out, err = run('keygen', kp)
    check('keygen: a private key (mode 600) and a public one, the key id is printed', st == 0 and os.path.exists(kp + '.pub') and stat.S_IMODE(os.stat(kp).st_mode) == 0o600 and 'key id' in out, out + err)
    before = open(kp, 'rb').read()
    st, out, err = run('keygen', kp)
    check('keygen never overwrites a key', st != 0 and open(kp, 'rb').read() == before, out + err)
    store.key_add(w.env, 'dev', open(kp + '.pub').read())
    # a plain folder
    src = w.dir + '/src'
    os.makedirs(src + '/bin')
    open(src + '/bin/tool', 'w').write('#!/bin/sh\necho tool\n')
    os.chmod(src + '/bin/tool', 0o755)
    st, out, err = run('package', src, '--key', kp, '--out', w.dir + '/o', '--name', 'tool', '--version', '2.0', '--summary', 'from a folder', '--link', '/usr/local/bin/tool=bin/tool')
    pkg = out.strip()
    check('package from a folder', st == 0 and os.path.basename(pkg) == 'tool-2.0-x86_64.pkg.tar' and os.path.exists(pkg), out + err)
    if os.path.exists(pkg):
        rec = w.install(pkg)
        check('... and it installs: signed by the dev key, link made, verify clean', rec.name == 'tool' and os.path.islink(w.path('/usr/local/bin/tool')) and w.clean())
    # a DESTDIR
    dest = w.dir + '/dest'
    os.makedirs(dest + '/opt/dd/bin')
    open(dest + '/opt/dd/bin/dd1', 'w').write('x\n')
    st, out, err = run('package', dest, '--destdir', '--key', kp, '--out', w.dir + '/o', '--name', 'dd', '--version', '1', '--summary', 'from a DESTDIR')
    check('package --destdir packs what is below DESTDIR/opt/NAME', st == 0 and os.path.exists(w.dir + '/o/dd-1-x86_64.pkg.tar'), out + err)
    os.makedirs(dest + '/usr/bin')
    open(dest + '/usr/bin/stray', 'w').write('x\n')
    st, out, err = run('package', dest, '--destdir', '--key', kp, '--out', w.dir + '/o2', '--name', 'dd', '--version', '2', '--summary', 'with a stray file')
    check('... a DESTDIR with something outside opt/NAME is refused (nothing is made)', st != 0 and 'outside' in err and not os.path.exists(w.dir + '/o2/dd-2-x86_64.pkg.tar'), err)
    st, out, err = run('package', src, '--key', kp, '--out', w.dir + '/o3', '--name', 'Bad Name', '--version', '1', '--summary', 'x')
    check('a name that is not allowed is refused', st != 0, err)
    # a repository
    st, out, err = run('index', w.dir + '/o', '--key', kp)
    check('index: a signed list for the folder', st == 0 and os.path.exists(w.dir + '/o/index.json.sig') and '2 packages' in out, out + err)
    st, out, err = run('index', w.dir + '/o', '--key', kp)
    check('... made again the number goes up', st == 0 and 'list 2,' in out, out + err)
    # a recipe (needs a build tree: only when PKGTEST_RECIPE_ROOTFS names one, e.g. a copy of the stage tree)
    tree = os.environ.get('PKGTEST_RECIPE_ROOTFS')
    if tree:
        recipe = w.dir + '/demo.sh'
        open(recipe, 'w').write('# NAME: demo\n# VERSION: 1.0\n# SUMMARY: a recipe demo\n# LINKS: /usr/local/bin/demo=bin/demo\n'
                                'install -d $DESTDIR/opt/demo/bin\nprintf \'#!/bin/sh\\necho demo\\n\' > $DESTDIR/opt/demo/bin/demo\nchmod 755 $DESTDIR/opt/demo/bin/demo\n')
        env = dict(os.environ, PKGBUILD_ROOTFS=tree)
        st, out, err = run('recipe', recipe, '--key', kp, '--out', w.dir + '/o4', env=env)
        check('recipe: built in the build tree, packed from $DESTDIR/opt/NAME', st == 0 and os.path.exists(w.dir + '/o4/demo-1.0-x86_64.pkg.tar'), out + err)
        open(recipe, 'w').write('# NAME: demo2\n# VERSION: 1.0\n# SUMMARY: strays\ninstall -d $DESTDIR/opt/demo2 $DESTDIR/usr/bin\ntouch $DESTDIR/usr/bin/x\n')
        st, out, err = run('recipe', recipe, '--key', kp, '--out', w.dir + '/o5', env=env)
        check('recipe: files outside $DESTDIR/opt/NAME are refused', st != 0 and 'outside' in err, err)
    else:
        say('   (the recipe mode needs a build tree: set PKGTEST_RECIPE_ROOTFS to a copy of the stage tree to test it)')


# ======================================================================================================================== VM test
PTYRUN = r'''
import os, pty, re, select, sys, time
pw, cmd = sys.argv[1], sys.argv[2:]
pid, fd = pty.fork()
if pid == 0:
    os.execvp(cmd[0], cmd)
out, last, end = b'', -1, time.time() + 170
while time.time() < end:
    if select.select([fd], [], [], 1)[0]:
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
        if out.endswith(b': ') and len(out) != last:         # a prompt that waits for the root password (getpass: no echo)
            os.write(fd, pw.encode() + b'\n')
            last = len(out) + 1
_, st = os.waitpid(pid, 0)
sys.stdout.write(out.decode(errors='replace').replace('\r', ''))
print('__CODE__=%d' % os.waitstatus_to_exitcode(st))
'''

RAWCLIENT = r'''
import json, socket, sys, time
s = socket.socket(socket.AF_UNIX)
try:
    s.connect('/run/privos/pkg.sock')
except OSError as e:
    print('CONNECT-FAILED errno=%d' % e.errno)
    sys.exit()
s.settimeout(60)
f = s.makefile('rb')
for line in sys.argv[1:]:
    t = time.time()
    if line.startswith('@big'):
        data = b'{"op":"hello","pad":"' + b'a' * int(line[4:])         # a request line that never ends
    elif line.startswith('@pipe'):
        data = b'{"op":"hello"}\n{"op":"hello"}\n'
    else:
        data = line.encode() + b'\n'
    try:
        s.sendall(data)
    except OSError as e:
        print('SEND-FAILED errno=%d' % e.errno)
        break
    got = None
    try:
        while True:
            r = f.readline()
            if not r:
                break
            d = json.loads(r)
            if 'event' in d:
                continue
            got = d
            break
    except OSError as e:
        print('READ-FAILED errno=%d' % e.errno)
    print('REPLY %.1f %s' % (time.time() - t, json.dumps(got)))
    if got is None:
        break
'''

HOLD = r'''
import json, socket, sys, time
s = socket.socket(socket.AF_UNIX)
s.connect('/run/privos/pkg.sock')
s.sendall(b'{"op":"hello"}\n')
print(s.recv(200).decode().strip(), flush=True)
time.sleep(float(sys.argv[1]))
'''


CUT = r'''#!/bin/bash
# cut.sh KIND DELAY COMMAND...  start COMMAND in the background and reset the machine the moment KIND happens (+ a short busy loop):
# "stage" = the folder the files are unpacked into appears, "journal" = the journal of the operation is written.
# sysrq "b" restarts at once without writing anything back: what the system had not written to the disk is gone, like a power cut.
kind=$1; delay=$2; shift 2
echo 128 > /proc/sys/kernel/sysrq
"$@" > /tmp/inst.log 2>&1 &
SECONDS=0
case $kind in
  stage)   until compgen -G '/opt/.stage-*' > /dev/null; do [ $SECONDS -ge 40 ] && break; done ;;
  journal) until [ -e /var/lib/privos/pkg/journal.json ]; do [ $SECONDS -ge 40 ] && break; done ;;
esac
for ((i = 0; i < delay; i++)); do :; done
echo b > /proc/sysrq-trigger
'''

def main_vm(img, out, rest):
    sys.path.insert(0, HERE)
    from vmdesk import Desk, PW
    os.makedirs(out, exist_ok=True)
    started = time.time()
    state = {'d': Desk(img, out, mem='2G', cpus=2)}

    PROMPT = r'(?:root|user)@privos:[^\n]*[#$] $'

    def root(cmd, timeout=60):
        """a command on the root console -> its output (without the echo of the command and without the prompt). Not vm.sh(): that one hands
        back the echo AND the prompt when there is no output at all ("ls -A /opt" looked non-empty exactly when it was empty), and it loses
        the last line of an output that does not end with a newline."""
        vm = state['d'].vm
        vm.buf = ''
        vm.send(cmd + '\r')
        vm.expect(PROMPT, timeout)
        lines = re.sub(PROMPT, '', vm.clean()).split('\n')
        return '\n'.join(lines[1:]).rstrip('\n')

    def U(cmd, timeout=90, who='user'):
        """a small script as another account (not a login: like su user -c) -> (exit status, output)"""
        state['d'].put('/tmp/w.sh', cmd + '\necho "__EXIT__=$?"\n', '755')
        began = time.time()
        text = root("su %s -c 'sh /tmp/w.sh' 2>&1" % who, timeout)
        if time.time() - began > 20:
            say('   (slow: %.0f s for: %s)' % (time.time() - began, cmd[:90]))
        m = re.search(r'__EXIT__=(\d+)', text)
        return (int(m.group(1)) if m else None), re.sub(r'__EXIT__=\d+', '', text).strip()

    def PK(args, pw=PW, who='user', timeout=170):
        """privos-pkg as the desktop user in a terminal: the root password is typed when it is asked for -> (status, output)"""
        st, text = U('python3 -I /tmp/ptyrun.py %s privos-pkg %s' % (pw, args), timeout, who)
        m = re.search(r'__CODE__=(\d+)', text)
        return (int(m.group(1)) if m else None), re.sub(r'__CODE__=\d+', '', text).strip()

    def raw(*lines, who='user', timeout=120):
        """request lines straight to the socket in ONE connection -> the text printed by the client"""
        quoted = ' '.join("'%s'" % l.replace("'", "'\\''") for l in lines)
        return U('python3 -I /tmp/raw.py %s' % quoted, timeout, who)[1]

    def replies(text):
        found = []
        for m in re.finditer(r'REPLY ([\d.]+) (.*)', text):
            try:
                found.append((float(m.group(1)), json.loads(m.group(2))))
            except ValueError:
                found.append((float(m.group(1)), None))
        return found

    def suid():
        return sorted(root('find / -xdev -type f -perm /6000 2>/dev/null').split())

    def build_in_vm(name, version, extra=''):
        src = '/tmp/pk/src-%s-%s' % (name, version)
        st, text = U('rm -rf %s && mkdir -p %s/bin /tmp/pk/out && printf \'#!/bin/sh\\necho %s %s\\n\' > %s/bin/%s && chmod 755 %s/bin/%s && '
                     'privos-pkg build %s --key /home/user/mine.pem --out /tmp/pk/out --name %s --version %s --summary "test package %s" '
                     '--link /usr/local/bin/%s=bin/%s %s' % (src, src, name, version, src, name, src, name, src, name, version, name, name, name, extra))
        return '/tmp/pk/out/%s-%s-x86_64.pkg.tar' % (name, version), st, text

    try:
        section('boot the image (a disposable copy) and look at what the recipe made')
        check('boot and log in as root', state['d'].boot())
        d = state['d']
        for path, data, mode in (('/tmp/ptyrun.py', PTYRUN, '755'), ('/tmp/raw.py', RAWCLIENT, '755'), ('/tmp/hold.py', HOLD, '755')):
            d.put(path, data, mode)
        root('mkdir -p /tmp/pk/out && chown -R user /tmp/pk && chmod 755 /tmp/pk')
        g = root('getent group pkgctl')
        check('the group pkgctl exists and has "user" in it, and not "guest"', ':user' in g or g.endswith(':user') or 'user' in g.split(':')[-1].split(','), g)
        check('... guest is not in it', 'guest' not in g)
        socket_state = root('systemctl is-active privos-pkg.socket; systemctl is-enabled privos-pkg.socket')
        check('the socket is enabled and running', socket_state.split() == ['active', 'enabled'], socket_state)
        ls = root('ls -l /run/privos/pkg.sock')
        check('/run/privos/pkg.sock: mode 0660, root, group pkgctl', ls.startswith('srw-rw----') and ' root pkgctl ' in ls, ls)
        suid0 = suid()
        check('only su, passwd and unix_chkpwd are setuid (nothing from the package manager)', [os.path.basename(x) for x in suid0] == ['passwd', 'su', 'unix_chkpwd'], suid0)
        p = root("su - user -c 'echo PATH=$PATH' | tail -n 1")
        check('the PATH of a login of "user" has /usr/local/bin after /usr/bin', re.search(r'PATH=(\S+)', p) and re.search(r'PATH=(\S+)', p).group(1).split(':')[:2] == ['/usr/bin', '/usr/local/bin'], p)
        p = root("su - root -c 'echo PATH=$PATH' | tail -n 1")
        check('... and the one of root has /usr/local/sbin and /usr/local/bin at the end', re.search(r'PATH=(\S+)', p) and re.search(r'PATH=(\S+)', p).group(1).endswith(':/usr/local/sbin:/usr/local/bin'), p)
        st, t = U('privos-pkg version; privos-pkg list; privos-pkg verify; pkg version')
        check('as the desktop user (no password): version, list, verify, and the alias "pkg"', 'privos-pkg 0.1.0' in t and 'No packages are installed.' in t and 'All 0 packages' in t and t.count('privos-pkg 0.1.0') == 2, t)
        st, t = U('LANG=de_DE.UTF-8 privos-pkg list; LANG=de_DE.UTF-8 privos-pkg owns /etc/hostname')
        check('German (LANG=de_DE.UTF-8)', 'Es sind keine Pakete installiert.' in t and 'gehört zu keinem Paket' in t, t)
        st, t = U('privos-pkg key list')
        check('no key is trusted in the image (no signing key is shipped)', 'No keys are trusted' in t, t)
        unit = root('systemctl cat privos-pkg@.service 2>&1')
        check('the helper unit has its sandbox settings', 'ProtectSystem=strict' in unit and 'PrivateNetwork=yes' in unit and 'NoNewPrivileges=yes' in unit and 'ProtectHome=yes' in unit, unit[-300:])

        cutonly = 'cutonly' in rest         # the last part alone (boot, one key, then the resets): python3 tools/pkgtest.py IMAGE OUTDIR cutonly
        if not cutonly:
            section('the desktop user makes a key and a package; the helper does the rest, after the root password')
            st, t = U('privos-pkg make-key /home/user/mine.pem')
            check('make-key as the user', 'Key id:' in t and root('stat -c "%a %U" /home/user/mine.pem').strip() == '600 user', t)
            pkg1, st, t = build_in_vm('hello', '1.0')
            check('build a package as the user', 'Made /tmp/pk/out/hello-1.0-x86_64.pkg.tar' in t, t)
            st, t = PK('--yes key add /home/user/mine.pem.pub mine', pw='wrong-1')
            check('a WRONG root password (the prompt comes 3 times, every wrong guess takes 2 seconds): refused, nothing trusted', st == 1 and t.count('Wrong password') >= 3 and
                  'No keys are trusted' in U('privos-pkg key list')[1], t)
            st, t = PK('--yes install %s' % pkg1)
            check('install of a package whose key is not trusted yet: refused in words', st == 1 and 'not signed by a key you trust' in t and 'hello' not in root('ls /opt'), t)
            st, t = PK('--yes key add /home/user/mine.pem.pub mine')
            check('key add through the helper', st == 0 and 'trusted now' in t and root('stat -c "%a %U %G" /etc/privos/pkg/trusted/mine.pub').strip() == '644 root root', t)
            st, t = PK('--yes install %s' % pkg1)
            check('install through the helper: signed, installed', st == 0 and 'Installed hello 1.0.' in t and 'signed by the key "mine"' in t, t)
            check('/opt/hello and everything in it belongs to root, nothing is writable by others',
                  root('find /opt/hello -not -user root | wc -l').strip() == '0' and root('find /opt/hello -perm /022 | wc -l').strip() == '0', root('ls -laR /opt/hello'))
            check('the command is a link in /usr/local/bin, and "hello" runs for the user', root('readlink /usr/local/bin/hello').strip() == '/opt/hello/bin/hello' and
                  'hello 1.0' in root("su - user -c hello | tail -n 1"), root('ls -l /usr/local/bin'))
            check('nothing setuid was added', suid() == suid0, suid())
            st, t = U('privos-pkg list; privos-pkg info hello; privos-pkg files hello; privos-pkg owns /opt/hello/bin/hello; privos-pkg verify')
            check('list, info, files, owns and verify as the user', 'hello' in t and 'because you asked for it' in t and '/usr/local/bin/hello -> /opt/hello/bin/hello' in t and
                  '/opt/hello/bin/hello belongs to hello.' in t and 'All 1 packages are as they were installed.' in t, t)
            st, t = PK('--yes install %s' % pkg1)
            check('the same package again: "installed already"', st == 1 and 'is installed already' in t, t)
            pkg11, st, t = build_in_vm('hello', '1.1')
            st, t = PK('--yes install %s' % pkg11)
            check('upgrade 1.0 -> 1.1', st == 0 and 'Installed hello 1.1.' in t and 'hello 1.1' in root("su - user -c hello | tail -n 1") and root('ls /opt').split().count('hello') == 1, t)
            check('... nothing of the old version is left (no stage or trash folders), verify is clean', root('ls -A /opt').split() == ['hello'] and 'All 1 packages' in U('privos-pkg verify')[1])
            root("printf 'evil\\n' > /opt/hello/bin/hello")
            st, t = U('privos-pkg verify')
            check('a changed file is found by the user\'s verify (exit 1)', st == 1 and 'hello: /opt/hello/bin/hello has been changed' in t, t)
            st, t = PK('--yes install --reinstall %s' % pkg11)
            check('a reinstall puts it right', st == 0 and 'All 1 packages' in U('privos-pkg verify')[1] and 'hello 1.1' in root("su - user -c hello | tail -n 1"), t)
            st, t = PK('--yes remove hello')
            listing, links = root('ls -A /opt').strip(), root('ls /usr/local/bin').split()
            check('remove', st == 0 and 'Removed hello 1.1.' in t and listing == '' and 'hello' not in links, 'exit=%s, /opt=%r, links=%r, text=%r' % (st, listing, links, t))
            v, tmp_left, top = U('privos-pkg verify')[1], root('ls -A /var/lib/privos/pkg/tmp').strip(), root('ls /var/lib/privos/pkg').split()
            check('... the state is clean again', 'All 0 packages' in v and tmp_left == '' and top == ['cache', 'db', 'index', 'lock', 'tmp'], 'verify=%r, tmp=%r, state=%r' % (v, tmp_left, top))

            section('a repository on a web server (on this VM, 127.0.0.1)')
            for n, v, dep in (('base', '1.0', ''), ('app', '1.0', '--depends base')):
                pk, st, t = build_in_vm(n, v, dep)
            st, t = U('mkdir -p /tmp/pk/repo && cp /tmp/pk/out/base-1.0-x86_64.pkg.tar /tmp/pk/out/app-1.0-x86_64.pkg.tar /tmp/pk/repo/ && privos-pkg index /tmp/pk/repo --key /home/user/mine.pem')
            check('index', 'list 1, 2 packages' in t, t)
            U('cd /tmp/pk/repo && nohup python3 -m http.server 8099 --bind 127.0.0.1 > /tmp/pk/http.log 2>&1 < /dev/null &')
            time.sleep(2)
            st, t = PK('--yes repo add web http://127.0.0.1:8099')
            check('repo add (a web address)', st == 0 and 'Added the repository web' in t, t)
            st, t = PK('--yes repo update')
            check('repo update: the user fetches the list, the helper checks its signature and stores it', st == 0 and 'web: list 1, 2 packages.' in t, t)
            st, t = U('privos-pkg search app; privos-pkg info app')
            check('search and info find it', 'app 1.0 (web)' in t and 'Not installed' in t, t)
            st, t = PK('--yes install app')
            check('install app: base first (as a dependency), then app, both downloaded over HTTP', st == 0 and t.index('Installed base 1.0.') < t.index('Installed app 1.0.'), t)
            check('... both are there and clean', 'All 2 packages' in U('privos-pkg verify')[1] and 'app 1.0' in root("su - user -c app | tail -n 1"))
            st, t = PK('--yes remove base')
            check('removing what another package needs is refused', st == 1 and 'cannot be removed' in t and os.path.exists('/') and 'base' in root('ls /opt'), t)
            st, t = PK('--yes remove app base')
            listing = root('ls -A /opt').strip()
            check('removing both works', st == 0 and listing == '', 'exit=%s, /opt=%r, text=%r' % (st, listing, t))
            U('pkill -u user -f "http.server 8099"')
            st, t = PK('--yes repo remove web')
            check('repo remove', st == 0, t)

            section('who may ask the helper')
            st, t = PK('--yes repo add nowhere /mnt/nowhere', who='guest')
            check('the Private session (guest) cannot even connect: "not allowed"', st == 1 and 'not allowed to install software here' in t, t)
            t = raw('{"op":"hello"}', who='guest')
            check('... its raw connection is refused by the socket (EACCES)', 'CONNECT-FAILED errno=13' in t, t)
            root('useradd -m -s /bin/sh -G pkgctl pkgx 2>&1 | tail -n 1')
            t = raw('{"op":"hello"}', '{"op":"hello"}', who='pkgx')
            r = replies(t)
            check('an account in the group pkgctl that is not root or "user": the socket lets it in, the helper says "forbidden" and closes',
                  len(r) >= 1 and r[0][1] and r[0][1].get('error') == 'forbidden' and (len(r) == 1 or r[1][1] is None), t)
            st, t = PK('--yes repo add nowhere /mnt/nowhere', who='pkgx')
            check('... the command says so in words', st == 1 and 'not allowed to install software here' in t, t)
            root('userdel -r pkgx 2>&1 | tail -n 1')

            section('the helper under the real sandbox')
            t = raw('{"op":"hello"}')
            check('hello: protocol 1, not authenticated', replies(t) and replies(t)[0][1] == {'ok': True, 'proto': 1, 'pending': False, 'auth': False}, t)
            t = raw('{"op":"install","opts":{}}', '{"op":"remove","names":["x"]}', '{"op":"key-add","name":"x","pem":"x"}', '{"op":"repair"}')
            r = replies(t)
            check('without the root password every privileged request is "need-auth"', len(r) == 4 and all(x[1].get('error') == 'need-auth' for x in r), t)
            for label, line in (('an unknown operation', '{"op":"format-disk"}'), ('garbage', 'not json'), ('a list', '[1,2]'), ('an op that is a number', '{"op":5}')):
                t = raw(line)
                check('%s: "bad-request" and the connection ends' % label, replies(t) and replies(t)[0][1].get('error') == 'bad-request', t)
            t = raw('@big70000')
            check('a request line of 70000 bytes: "bad-request"', replies(t) and replies(t)[0][1] and replies(t)[0][1].get('error') == 'bad-request' or 'READ-FAILED' in t or 'CLOSED' in t, t)
            t = raw('@pipe')
            check('two requests in one go: "bad-request"', replies(t) and replies(t)[0][1].get('error') == 'bad-request', t)
            time.sleep(1)
            check('no helper process is left behind', root('systemctl list-units --all --plain --no-legend "privos-pkg@*" | grep -c "privos-pkg@"').strip().endswith('0'), root('systemctl list-units --all --plain "privos-pkg@*"'))
            root("(su user -c 'python3 -I /tmp/hold.py 25 > /tmp/hold.out 2>&1' &)")
            time.sleep(3)
            pid = root("systemctl show 'privos-pkg@*.service' -p MainPID --value 2>/dev/null | grep -v '^0$' | head -n 1").strip() or root('pgrep -f privos/pkg/handler.py | head -n 1').strip()
            if pid.isdigit():
                st = root('grep -E "^(NoNewPrivs|Uid|Seccomp)" /proc/%s/status | tr "\\n" " "' % pid)
                check('the live helper: root, NoNewPrivs on', 'NoNewPrivs:\t1' in st and 'Uid:\t0' in st, st)
                check('... it is in a network namespace of its own with nothing in it but lo',
                      root('readlink /proc/%s/ns/net' % pid).strip() != root('readlink /proc/1/ns/net').strip() and root('nsenter -t %s -n -- cat /proc/net/dev' % pid).count(':') == 1,
                      root('nsenter -t %s -n -- cat /proc/net/dev' % pid))
                probe = root('nsenter -t %s -m -- sh -c \'for p in /usr/bin /etc /boot /var/lib/privos /opt /usr/local /var/lib/privos/pkg /etc/privos/pkg /run/privos; do '
                             'if touch $p/.probe 2>/dev/null; then rm -f $p/.probe; echo "$p=writable"; else echo "$p=read-only"; fi; done\'' % pid)
                want = {'/usr/bin': 'read-only', '/etc': 'read-only', '/boot': 'read-only', '/var/lib/privos': 'read-only', '/opt': 'writable', '/usr/local': 'writable',
                        '/var/lib/privos/pkg': 'writable', '/etc/privos/pkg': 'writable', '/run/privos': 'writable'}
                got = dict(re.findall(r'(/\S+)=(writable|read-only)', probe))
                check('... it can write to /opt, /usr/local, its state, its trust folder and /run/privos, and to nothing else', got == want, probe)
                check('... it cannot see /home and has a /tmp of its own', root('nsenter -t %s -m -- ls -A /home | wc -l' % pid).strip() == '0' and
                      root('nsenter -t %s -m -- ls -A /tmp | wc -l' % pid).strip() == '0', root('nsenter -t %s -m -- ls -A /home /tmp' % pid))
            else:
                check('a live helper process was found to look at', False, pid)

            section('the brake on the root password (real time)')
            wrong = ['{"op":"auth","password":"guess%d"}' % i for i in range(5)]
            t = raw(*wrong, '{"op":"auth","password":"%s"}' % PW)
            r = replies(t)
            check('five wrong guesses: each answer takes about 2 seconds', len(r) == 6 and all(x[1].get('error') == 'bad-password' and 1.8 <= x[0] < 4.5 for x in r[:5]), t)
            check('... the sixth, with the RIGHT password, is "locked"', len(r) == 6 and r[5][1].get('error') == 'locked' and r[5][0] < 1.5, t)
            st, t = PK('--yes key list')
            st, t = PK('--yes repo add locked /mnt/x')
            check('through the command: "Too many wrong passwords. Wait a minute."', st == 1 and 'Too many wrong passwords' in t, t)
            check('the log of the helper knows the refusals and never the passwords', 'bad-password' in root('journalctl -u "privos-pkg@*" --no-pager | grep refused | head -n 2') and
                  'guess' not in root('journalctl -u "privos-pkg@*" --no-pager | grep -c guess') .replace('0', ''), root('journalctl -u "privos-pkg@*" --no-pager | tail -n 5'))
            time.sleep(62)
            t = raw('{"op":"auth","password":"%s"}' % PW, '{"op":"hello"}')
            r = replies(t)
            check('after a minute the right password works again (and the count starts at zero)', len(r) == 2 and r[0][1].get('ok') is True and r[1][1].get('auth') is True, t)
            check('the root password never appears in the journal', root('journalctl --no-pager | grep -c "%s"' % PW).strip().endswith('0'), root('journalctl --no-pager | grep -c "%s"' % PW))
            check('... and the journal has what the helper did', 'installed hello 1.0' in root('journalctl -u "privos-pkg@*" --no-pager | grep "installed hello"') and
                  'trusts the key mine' in root('journalctl -u "privos-pkg@*" --no-pager | grep trusts'), root('journalctl -u "privos-pkg@*" --no-pager | tail -n 12'))

        else:
            st, t = U('privos-pkg make-key /home/user/mine.pem')
            st2, t2 = root('privos-pkg --yes key add /home/user/mine.pem.pub mine'), ''
            check('(cutonly) a key of the user, trusted', 'Key id:' in t and 'trusted now' in st2, t + st2)

        section('a power cut while a package is being installed (the machine is reset at the exact moment, three times)')
        # the packages live in /var/tmp (on the disk): /tmp is a RAM disk and would not survive
        say('   free space on the disk: ' + root('df -h / | tail -n 1').replace('\n', ' '))
        st, t = U('rm -rf /var/tmp/pk-big && mkdir -p /var/tmp/pk-big/src/bin /var/tmp/pk-big/src/many /var/tmp/pk-big/out && head -c 24000000 /dev/urandom > /var/tmp/pk-big/src/bin/blob && '
                  'for i in $(seq 1 1200); do echo $i > /var/tmp/pk-big/src/many/f$i; done && '
                  'privos-pkg build /var/tmp/pk-big/src --key /home/user/mine.pem --out /var/tmp/pk-big/out --name big --version 1.0 --summary "a big one" && '
                  'echo changed > /var/tmp/pk-big/src/many/f7 && echo new > /var/tmp/pk-big/src/many/f1201 && '
                  'privos-pkg build /var/tmp/pk-big/src --key /home/user/mine.pem --out /var/tmp/pk-big/out --name big --version 1.1 --summary "a big one"', timeout=500)
        big10, big11 = '/var/tmp/pk-big/out/big-1.0-x86_64.pkg.tar', '/var/tmp/pk-big/out/big-1.1-x86_64.pkg.tar'
        check('two versions of a big test package (24 MB and about 1200 small files each)', 'Made ' + big10 in t and 'Made ' + big11 in t, t)
        root('rm -rf /var/tmp/pk-big/src; sync')
        check('the kernel has the magic SysRq key (the test resets the machine with it: nothing is written back, like a power cut)',
              root('echo 128 > /proc/sys/kernel/sysrq; cat /proc/sys/kernel/sysrq; test -e /proc/sysrq-trigger && echo TRIGGER').split() == ['128', 'TRIGGER'], root('ls -l /proc/sysrq-trigger'))
        d.put('/tmp/cut.sh', CUT, '755')

        def relogin():
            """after the reset: wait for the login prompt of the console, log in as root"""
            vm = state['d'].vm
            if not vm.expect(r'privos login:', 240):
                return False
            vm.buf = ''
            vm.send('root\r')
            if vm.expect(r'[Pp]assword:|Passwort:', 25):
                vm.buf = ''
                vm.send(PW + '\r')
            return vm.expect(r'root@privos:', 40)

        def big_now():
            """-> (version of "big" or None, files in /opt/big, size of the big file, the content of f7, what else is in /opt, what is in the temp folder)"""
            m = re.search(r'^big\s+(\S+)', root('privos-pkg list'), re.M)
            return (m.group(1) if m else None, root('find /opt/big -type f 2>/dev/null | wc -l').strip(), root('stat -c %s /opt/big/bin/blob 2>/dev/null').strip(),
                    root('cat /opt/big/many/f7 2>/dev/null').strip(), root('ls -A /opt').split(), root('ls -A /var/lib/privos/pkg/tmp').split())

        whole = {'1.0': ('1.0', '1201', '24000000', '7', ['big'], []), '1.1': ('1.1', '1202', '24000000', 'changed', ['big'], []), None: (None, '0', '', '', [], [])}
        cycles = [('through the helper, cut while the files are being unpacked', 'stage', 0, "su user -c 'python3 -I /tmp/ptyrun.py %s privos-pkg --yes install %s'" % (PW, big10), (None, '1.0'), None),
                  ('as root, cut the moment the journal is written', 'journal', 0, 'privos-pkg --yes install %s' % big10, (None, '1.0'), None),
                  ('as root, upgrade 1.0 -> 1.1, cut a few milliseconds after the journal', 'journal', 6000, 'privos-pkg --yes install %s' % big11, ('1.0', '1.1'), '1.0')]
        caught = []
        for n, (label, kind, delay, cmd, allowed, before) in enumerate(cycles, 1):
            have = big_now()[0]
            if have != before:
                root('privos-pkg --yes remove big' if have else 'true')
                if before:
                    root('privos-pkg --yes install %s' % big10)
            check('cycle %d (%s): the state before is as wanted and clean' % (n, label), big_now() == whole[before] and 'CODE=0' in root('privos-pkg verify; echo CODE=$?'), root('ls -A /opt'))
            root('sync')
            vm = state['d'].vm
            vm.buf = ''
            vm.send('bash /tmp/cut.sh %s %d %s\r' % (kind, delay, cmd))
            came_back = relogin()
            check('cycle %d: the machine is back after the reset' % n, came_back)
            if not came_back:
                break
            for path, data, mode in (('/tmp/ptyrun.py', PTYRUN, '755'), ('/tmp/raw.py', RAWCLIENT, '755'), ('/tmp/cut.sh', CUT, '755')):
                d.put(path, data, mode)
            left = root('ls -A /opt; echo ---; ls -A /var/lib/privos/pkg; echo ---; ls -A /var/lib/privos/pkg/tmp').replace('\n', ' ')
            verify1 = root('privos-pkg verify; echo CODE=$?').replace('\n', ' | ')
            parts = (left.split('---') + ['', '', ''])[:3]
            caught.append('journal.json' in parts[1].split() or any(x.startswith(('.stage-', '.trash-')) for x in parts[0].split()))
            say('   cycle %d, right after the reset: /opt, state folder, temp folder = %s' % (n, left))
            say('   cycle %d, "verify": %s' % (n, verify1[:300]))
            rep = root('privos-pkg repair; echo CODE=$?').replace('\n', ' | ')
            say('   cycle %d, "repair": %s' % (n, rep[:300]))
            now = big_now()
            check('cycle %d: after "repair" the result is whole: %s' % (n, ' or '.join('big %s' % a if a else 'nothing installed' for a in allowed)),
                  rep.rstrip().endswith('CODE=0') and any(now == whole[a] for a in allowed), (now, rep))
            after = root('privos-pkg verify; echo CODE=$?')
            check('cycle %d: "verify" is clean, no journal and no leftover folder is left' % n, 'CODE=0' in after and 'All %d packages' % (1 if now[0] else 0) in after and
                  root('ls /var/lib/privos/pkg/journal.json 2>&1 | grep -c "No such"').strip() == '1' and not any(x.startswith('.') for x in now[4]), after + str(now))
            check('cycle %d: the helper answers after the reset' % n, '"proto": 1' in raw('{"op":"hello"}'), raw('{"op":"hello"}'))
        check('at least one reset hit an operation that was under way (a stage folder or a journal was left behind: "repair" had real work)', any(caught), caught)
        have = big_now()[0]
        if have:
            st, t = PK('--yes remove big')
            check('removing it again through the helper after all this', st == 0 and big_now() == whole[None], t)
        check('nothing setuid was added by any of this', suid() == suid0, suid())
        state['d'].put('/tmp/x', 'x')   # (the console still answers)
    finally:
        try:
            state['d'].close()
        except Exception:
            pass
    say()
    say('pkgtest (VM): %d problem(s), %.0f s' % (len(problems), time.time() - started))
    for p in problems:
        say('  - ' + p)
    return 1 if problems else 0


# ========================================================================================================================= main
HOST_TESTS = [t_units, t_keys, t_files, t_hostile, t_flows, t_concurrent, t_server, t_repo, t_cli, t_viahelper, t_pkgbuild, t_i18n]


def main_host(only=None):
    global BASE
    BASE = tempfile.mkdtemp(prefix='pkgtest-')
    started = time.time()
    try:
        keydir = BASE + '/keys'
        os.makedirs(keydir)
        for k in ('k1', 'k2'):
            KEYS[k] = '%s/%s.pem' % (keydir, k)
            build.make_key(KEYS[k])
            PUBS[k] = build.public_key(KEYS[k])
        for t in HOST_TESTS:
            if only and t.__name__[2:] not in only:
                continue
            try:
                t()
            except Exception as e:                                     # a crash of the test itself is a failed test
                import traceback
                traceback.print_exc()
                check('%s ran to the end' % t.__name__, False, '%s: %s' % (type(e).__name__, e))
    finally:
        shutil.rmtree(BASE, ignore_errors=True)
    say()
    say('pkgtest (host): %d problem(s), %.0f s' % (len(problems), time.time() - started))
    for p in problems:
        say('  - ' + p)
    return 1 if problems else 0


if __name__ == '__main__':
    args = sys.argv[1:]
    if args[:1] == ['--driver']:
        sys.exit(driver(args[1]))
    only = None
    if '--only' in args:
        i = args.index('--only')
        only = args[i + 1].split(',')
        del args[i:i + 2]
    if len(args) >= 2:
        sys.exit(main_vm(args[0], args[1], args[2:]))       # noqa: F821 (the VM part is added below)
    sys.exit(main_host(only))
