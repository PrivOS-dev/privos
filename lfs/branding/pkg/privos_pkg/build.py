"""Making packages and repositories: runs on the computer of whoever builds software (and on PrivOS itself, which has the compilers).

    build_package(SRCDIR, info, KEYFILE, OUTDIR)   a folder (what `make install DESTDIR=...` made, below the prefix) -> a signed package
    build_index(REPODIR, KEYFILE)                  index.json + index.json.sig for all the packages in a folder
    make_key(PATH)                                 a new signing key (the private half stays with you)

The private key is read by the openssl program only; it is never copied anywhere, and nothing here writes it into a package."""
import hashlib
import io
import json
import os
import stat
import struct
import subprocess
import tarfile
import tempfile

from . import core
from .core import (ARCH, EXT, SPKI_PREFIX, Limits, PackageFile, TrustStore, keyid, make_signature_file, public_pem, validate_manifest)
from .errors import PkgError

OPENSSL = '/usr/bin/openssl'


class BuildError(Exception):
    pass


def _openssl(args, input_bytes=None):
    try:
        r = subprocess.run([OPENSSL] + args, input=input_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
                           env={'PATH': '/usr/bin', 'OPENSSL_CONF': os.devnull, 'LC_ALL': 'C'})
    except (OSError, subprocess.TimeoutExpired) as e:
        raise BuildError('the openssl program cannot be run (%s)' % e)
    if r.returncode != 0:
        raise BuildError('openssl: %s' % r.stderr.decode('utf-8', 'replace').strip()[-300:])
    return r.stdout


def make_key(path):
    """a new Ed25519 signing key in the file `path` (mode 600, refuses to overwrite) and its public half in path.pub -> keyid"""
    if os.path.lexists(path) or os.path.lexists(path + '.pub'):
        raise BuildError('%s exists already; a key is never overwritten' % path)
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, mode=0o700, exist_ok=True)
    pem = _openssl(['genpkey', '-algorithm', 'ED25519'])
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(pem)
    raw = public_key(path)
    with open(path + '.pub', 'w') as f:
        f.write(public_pem(raw))
    return keyid(raw)


def public_key(keyfile):
    """the 32 bytes of the public half of a private key file"""
    der = _openssl(['pkey', '-in', keyfile, '-pubout', '-outform', 'DER'])
    if len(der) != len(SPKI_PREFIX) + 32 or not der.startswith(SPKI_PREFIX):
        raise BuildError('%s is not an Ed25519 key' % keyfile)
    return der[len(SPKI_PREFIX):]


def sign_bytes(keyfile, message):
    with tempfile.TemporaryDirectory(prefix='sign') as d:
        m = os.path.join(d, 'm')
        with open(m, 'wb') as f:
            f.write(message)
        _openssl(['pkeyutl', '-sign', '-inkey', keyfile, '-rawin', '-in', m, '-out', os.path.join(d, 's')])
        sig = open(os.path.join(d, 's'), 'rb').read()
    if len(sig) != 64:
        raise BuildError('the signature has a wrong size')
    return sig


# --------------------------------------------------------------------------------------------------------- the files
def elf_needed(path):
    """the DT_NEEDED names of an ELF program or library (64-bit, little endian), or []"""
    try:
        with open(path, 'rb') as f:
            head = f.read(64)
            if len(head) < 64 or head[:4] != b'\x7fELF' or head[4] != 2 or head[5] != 1:
                return []
            phoff, = struct.unpack_from('<Q', head, 32)
            phentsize, phnum = struct.unpack_from('<HH', head, 54)
            f.seek(phoff)
            ph = f.read(phentsize * phnum)
            loads, dyn = [], None
            for i in range(phnum):
                p_type, _flags, p_off, p_vaddr, _pa, p_filesz = struct.unpack_from('<IIQQQQ', ph, i * phentsize)
                if p_type == 1:
                    loads.append((p_vaddr, p_off, p_filesz))
                elif p_type == 2:
                    dyn = (p_off, p_filesz)
            if dyn is None:
                return []
            f.seek(dyn[0])
            blob = f.read(min(dyn[1], 1 << 20))
            needed, strtab = [], None
            for i in range(0, len(blob) - 15, 16):
                tag, val = struct.unpack_from('<qQ', blob, i)
                if tag == 0:
                    break
                if tag == 1:
                    needed.append(val)
                elif tag == 5:
                    strtab = val
            if strtab is None or not needed:
                return []
            off = next((o + strtab - v for v, o, sz in loads if v <= strtab < v + sz), None)
            if off is None:
                return []
            names = []
            for n in needed:
                f.seek(off + n)
                names.append(f.read(256).split(b'\0', 1)[0].decode('ascii', 'replace'))
            return names
    except (OSError, struct.error):
        return []


def collect(srcdir):
    """every file, folder and link under srcdir -> manifest entries (modes made plain: 755 or 644), plus a list of (path, absolute path).
    A setuid file, a device, a socket or a pipe is refused, not silently changed: whoever packs should know."""
    entries, sources = [], []
    root = os.path.abspath(srcdir)
    if not os.path.isdir(root) or os.path.islink(root):
        raise BuildError('%s is not a folder' % srcdir)

    def walk(abs_dir, rel):
        for de in sorted(os.scandir(abs_dir), key=lambda d: d.name.encode('utf-8', 'surrogateescape')):
            r = (rel + '/' + de.name) if rel else de.name
            try:
                r.encode('utf-8')
            except UnicodeEncodeError:
                raise BuildError('%s: a file name that is not valid UTF-8' % rel)
            st = os.lstat(de.path)
            if stat.S_ISLNK(st.st_mode):
                entries.append({'path': r, 'type': 'symlink', 'target': os.readlink(de.path)})
            elif stat.S_ISDIR(st.st_mode):
                entries.append({'path': r, 'type': 'dir', 'mode': '0755'})
                walk(de.path, r)
            elif stat.S_ISREG(st.st_mode):
                if st.st_mode & 0o6000:
                    raise BuildError('%s has a setuid or setgid bit: packages cannot carry those' % r)
                h = hashlib.sha256()
                with open(de.path, 'rb') as f:
                    for block in iter(lambda: f.read(1 << 20), b''):
                        h.update(block)
                entries.append({'path': r, 'type': 'file', 'mode': '0755' if st.st_mode & 0o111 else '0644', 'size': st.st_size,
                                'sha256': h.hexdigest()})
                sources.append((r, de.path))
            else:
                raise BuildError('%s is a device, socket or pipe: packages cannot carry those' % r)
    walk(root, '')
    return entries, sources


class _Count:
    def __init__(self, f):
        self.f, self.n = f, 0

    def write(self, b):
        self.n += len(b)
        return self.f.write(b)

    def flush(self):
        pass


def _zstd():
    try:
        from compression import zstd
        return zstd
    except ImportError:
        raise BuildError('this Python has no zstd support (needs Python 3.14)')


def build_package(srcdir, info, keyfile, outdir, level=19, progress=None):
    """-> the path of the new package. info: name, version, summary, and optionally arch, description, license, homepage, depends,
    conflicts, libs ('auto' = read them from the programs), links ([{"link": "/usr/local/bin/x", "to": "bin/x"}])."""
    zstd = _zstd()
    for k in ('name', 'version', 'summary'):
        if not info.get(k):
            raise BuildError('"%s" is missing' % k)
    entries, sources = collect(srcdir)
    if not entries:
        raise BuildError('%s is empty' % srcdir)
    libs = info.get('libs', [])
    if libs == 'auto':
        have = {e['path'].rsplit('/', 1)[-1] for e in entries}
        found = set()
        for rel, ap in sources:
            found.update(n for n in elf_needed(ap) if n not in have)
        libs = sorted(found)
    os.makedirs(outdir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix='.build-', dir=outdir)
    try:
        datafile = os.path.join(tmp, 'data.tar.zst')
        by_src = dict(sources)
        with open(datafile, 'wb') as out:
            zf = zstd.ZstdFile(out, 'wb', level=level)
            counter = _Count(zf)
            mtime = int(os.environ.get('SOURCE_DATE_EPOCH', '0'))
            with tarfile.open(fileobj=counter, mode='w|', format=tarfile.PAX_FORMAT) as tf:
                for e in entries:
                    ti = tarfile.TarInfo(e['path'])
                    ti.uid = ti.gid = 0
                    ti.uname = ti.gname = ''
                    ti.mtime = mtime
                    if e['type'] == 'dir':
                        ti.type, ti.mode = tarfile.DIRTYPE, int(e['mode'], 8)
                        tf.addfile(ti)
                    elif e['type'] == 'symlink':
                        ti.type, ti.linkname, ti.mode = tarfile.SYMTYPE, e['target'], 0o777
                        tf.addfile(ti)
                    else:
                        ti.type, ti.mode, ti.size = tarfile.REGTYPE, int(e['mode'], 8), e['size']
                        with open(by_src[e['path']], 'rb') as f:
                            tf.addfile(ti, f)
            zf.close()
        unpacked = counter.n
        with open(datafile, 'rb') as f:
            h = hashlib.sha256()
            for block in iter(lambda: f.read(1 << 20), b''):
                h.update(block)
        dsize = os.path.getsize(datafile)
        links = info.get('links', [])
        if isinstance(links, dict):
            links = [{'link': k, 'to': v} for k, v in sorted(links.items())]
        manifest = {'format': core.FORMAT, 'name': info['name'], 'version': info['version'], 'arch': info.get('arch', ARCH),
                    'summary': info['summary'], 'data': {'size': dsize, 'sha256': h.hexdigest(), 'unpacked': unpacked},
                    'files': entries}
        for k in ('description', 'license', 'homepage', 'built'):
            if info.get(k):
                manifest[k] = info[k]
        for k, v in (('depends', info.get('depends', [])), ('conflicts', info.get('conflicts', [])), ('libs', libs), ('links', links)):
            if v:
                manifest[k] = v
        raw = json.dumps(manifest, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        try:
            validate_manifest(raw)
        except PkgError as e:
            raise BuildError('the package would be refused: %s' % e.english())
        pub = public_key(keyfile)
        sig = make_signature_file(keyid(pub), sign_bytes(keyfile, raw))
        name = '%s-%s-%s%s' % (info['name'], info['version'], manifest['arch'], EXT)
        final = os.path.join(outdir, name)
        part = os.path.join(tmp, name)
        with tarfile.open(part, 'w', format=tarfile.USTAR_FORMAT) as outer:
            for member, data in (('manifest.json', raw), ('manifest.sig', sig)):
                ti = tarfile.TarInfo(member)
                ti.size, ti.mode, ti.mtime = len(data), 0o644, mtime
                outer.addfile(ti, io.BytesIO(data))
            ti = tarfile.TarInfo('data.tar.zst')
            ti.size, ti.mode, ti.mtime = dsize, 0o644, mtime
            with open(datafile, 'rb') as f:
                outer.addfile(ti, f)
        _selfcheck(part, pub, tmp)
        if os.path.lexists(final):
            os.unlink(final)
        os.rename(part, final)
        return final
    finally:
        for f in os.listdir(tmp):
            os.unlink(os.path.join(tmp, f))
        os.rmdir(tmp)


def _selfcheck(path, pub, scratch):
    """read the package back the way the installer does: signature, list, the checksum of the data, and a full unpacking into a scratch
    folder (below `scratch`: a big package must not fill the RAM disk that /tmp may be)"""
    from .core import unpack
    with tempfile.TemporaryDirectory(prefix='.check-', dir=scratch) as d:
        trust = os.path.join(d, 'trusted')
        os.mkdir(trust)
        with open(os.path.join(trust, 'self.pub'), 'w') as f:
            f.write(public_pem(pub))
        fd = os.open(path, os.O_RDONLY)
        try:
            pkg = PackageFile.open(fd)
            pkg.verify(TrustStore(trust, strict_owner=False), d)
            pkg.seal(d)
            try:
                out = os.path.join(d, 'out')
                os.mkdir(out, 0o700)
                unpack(pkg, out)
            finally:
                pkg.close()
        except PkgError as e:
            raise BuildError('the package that was just made does not pass the check: %s' % e.english())
        finally:
            os.close(fd)


# ------------------------------------------------------------------------------------------------------- repositories
def build_index(repodir, keyfile, name='main', serial=None):
    """index.json and index.json.sig for every package in repodir. serial = one more than the old index unless given."""
    pkgs = []
    for fn in sorted(os.listdir(repodir)):
        if not fn.endswith(EXT):
            continue
        p = os.path.join(repodir, fn)
        fd = os.open(p, os.O_RDONLY)
        try:
            pf = PackageFile.open(fd)
            man = validate_manifest(pf.manifest_raw)
            h = hashlib.sha256()
            os.lseek(fd, 0, os.SEEK_SET)
            for block in iter(lambda: os.read(fd, 1 << 20), b''):
                h.update(block)
            size = os.fstat(fd).st_size
        except PkgError as e:
            raise BuildError('%s: %s' % (fn, e.english()))
        finally:
            os.close(fd)
        pkgs.append({'name': man.name, 'version': man.version, 'arch': man.arch, 'file': fn, 'size': size, 'sha256': h.hexdigest(),
                     'summary': man.summary, 'depends': man.depends, 'libs': man.libs})
    old = 0
    ip = os.path.join(repodir, 'index.json')
    if serial is None:
        try:
            old = int(json.load(open(ip))['serial'])
        except (OSError, ValueError, KeyError, TypeError):
            old = 0
        serial = old + 1
    raw = json.dumps({'format': 1, 'repo': name, 'serial': serial, 'packages': pkgs}, sort_keys=True, separators=(',', ':'),
                     ensure_ascii=False).encode('utf-8')
    pub = public_key(keyfile)
    sig = make_signature_file(keyid(pub), sign_bytes(keyfile, raw))
    for fn, data in (('index.json', raw), ('index.json.sig', sig)):
        tmp = os.path.join(repodir, '.' + fn + '.new')
        with open(tmp, 'wb') as f:
            f.write(data)
        os.replace(tmp, os.path.join(repodir, fn))
    return serial, len(pkgs)
