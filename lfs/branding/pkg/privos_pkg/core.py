"""The package format of PrivOS: what a package file is, how it is checked, and how it is unpacked.

A package is ONE file, `NAME-VERSION-ARCH.pkg.tar`, a plain tar with exactly three members in this order:

    manifest.json    the signed list: name, version, what it needs, EVERY file with its type, mode and SHA-256
    manifest.sig     {"alg": "ed25519", "keyid": "...", "sig": "<base64>"}: the signature of the bytes of manifest.json
    data.tar.zst     the files, a tar compressed with zstd; its SHA-256 and sizes are in the manifest

Nothing in a package is believed before the signature of the manifest has been checked against a key in /etc/privos/pkg/trusted/.
Only the (small) manifest is read until then: the compressed data is not even opened. After that the manifest is the truth: the
data must contain exactly the files it lists, nothing more, and every file is hashed while it is written.

Everything here is plain Python 3.14 (compression.zstd) and the OpenSSL command that is in the image; no other program is used."""
import base64
import binascii
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import tarfile
import tempfile
import unicodedata

from .errors import PkgError

FORMAT = 1
ARCH = 'x86_64'
EXT = '.pkg.tar'
MEMBERS = ('manifest.json', 'manifest.sig', 'data.tar.zst')

NAME_RE = re.compile(r'[a-z0-9][a-z0-9+._-]{0,47}\Z')
VERSION_RE = re.compile(r'[0-9][0-9A-Za-z.+_~-]{0,47}\Z')
SHA_RE = re.compile(r'[0-9a-f]{64}\Z')
KEYID_RE = re.compile(r'[0-9a-f]{16}\Z')
DEP_RE = re.compile(r'([a-z0-9][a-z0-9+._-]{0,47})(?:\s*(>=|<=|=|>|<)\s*([0-9][0-9A-Za-z.+_~-]{0,47}))?\Z')
SONAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9+._-]{1,100}\.so(?:\.[0-9A-Za-z_-]+)*\Z')
KEYNAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,47}\Z')
HOMEPAGE_RE = re.compile(r'https?://[^\s\\]{1,200}\Z')
MODE_RE = re.compile(r'[0-7]{3,4}\Z')

# Where a package may put a link outside of its own folder /opt/NAME. Nothing else is ever written outside /opt/NAME: the files
# of the system (/usr/bin, /usr/lib, /etc, ...) cannot be touched by a package, whatever it says.
LINK_PATTERNS = (
    re.compile(r'/usr/local/bin/[A-Za-z0-9][A-Za-z0-9._+-]{0,63}\Z'),
    re.compile(r'/usr/local/share/applications/[A-Za-z0-9][A-Za-z0-9._+-]{0,95}\.desktop\Z'),
    re.compile(r'/usr/local/share/icons/hicolor/(?:[0-9]{1,4}x[0-9]{1,4}|scalable)/apps/[A-Za-z0-9][A-Za-z0-9._+-]{0,95}\.(?:png|svg)\Z'),
    re.compile(r'/usr/local/share/man/man[1-8]/[A-Za-z0-9][A-Za-z0-9._+-]{0,95}\Z'),
)
# a command of the same name in one of these folders belongs to the system: a package may not hide it
SYSTEM_BIN = ('/usr/bin', '/usr/sbin', '/bin', '/sbin')


class Limits:
    manifest = 16 << 20                 # the signed list, bytes
    signature = 4096
    package = 4 << 30                   # the package file
    files = 200000                      # entries in a package
    file_size = 4 << 30                 # one file
    total = 16 << 30                    # all files together
    path = 1024                         # a path inside the package, bytes
    component = 200
    depth = 40
    target = 1024                       # the target of a symlink
    depends = 64
    libs = 256
    links = 256
    key_file = 4096


# ---------------------------------------------------------------------------------------------------------- versions
def _order(ch):
    if ch.isdigit():
        return 0
    if ch.isalpha():
        return ord(ch)
    if ch == '~':
        return -1
    return ord(ch) + 256


def _cmp_part(a, b):
    """the dpkg way: letters and symbols are compared one by one (~ sorts before everything, even the end), numbers by value"""
    i = j = 0
    while i < len(a) or j < len(b):
        first = 0
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            ca = _order(a[i]) if i < len(a) and not a[i].isdigit() else 0
            cb = _order(b[j]) if j < len(b) and not b[j].isdigit() else 0
            if ca != cb:
                return -1 if ca < cb else 1
            i += 1 if i < len(a) and not a[i].isdigit() else 0
            j += 1 if j < len(b) and not b[j].isdigit() else 0
        while i < len(a) and a[i] == '0':
            i += 1
        while j < len(b) and b[j] == '0':
            j += 1
        while i < len(a) and a[i].isdigit() and j < len(b) and b[j].isdigit():
            if not first:
                first = (ord(a[i]) > ord(b[j])) - (ord(a[i]) < ord(b[j]))
            i += 1
            j += 1
        if i < len(a) and a[i].isdigit():
            return 1
        if j < len(b) and b[j].isdigit():
            return -1
        if first:
            return first
    return 0


def vercmp(a, b):
    """-1, 0 or 1. 1.10 > 1.9, 1.0 > 1.0~rc1, 1.0 < 1.0.1"""
    return _cmp_part(a, b)


def parse_dep(text):
    """'name', 'name>=1.2' -> (name, op, version) or raises"""
    m = DEP_RE.match(text) if isinstance(text, str) else None
    if not m:
        raise PkgError('bad-manifest', why='a dependency that cannot be read: %s' % text)
    return m.group(1), m.group(2), m.group(3)


def dep_ok(op, want, have):
    if op is None:
        return True
    c = vercmp(have, want)
    return {'>=': c >= 0, '<=': c <= 0, '=': c == 0, '>': c > 0, '<': c < 0}[op]


# ------------------------------------------------------------------------------------------------------------- paths
def printable(s, newline_ok=False):
    """no control characters, no invisible text-direction tricks, no lone surrogates"""
    if not isinstance(s, str):
        return False
    try:
        s.encode('utf-8')
    except UnicodeEncodeError:
        return False
    for ch in s:
        if unicodedata.category(ch)[0] == 'C' and not (newline_ok and ch == '\n'):
            return False
    return True


def check_relpath(path, what='path'):
    """a path inside a package -> its components; raises for everything that could point elsewhere"""
    if not isinstance(path, str) or not path:
        raise PkgError('unsafe-entry', why='%s is empty' % what)
    if not printable(path) or '\\' in path:
        raise PkgError('unsafe-entry', why='%s has characters that are not allowed: %s' % (what, path))
    if path.startswith('/') or path.endswith('/') or '//' in path:
        raise PkgError('unsafe-entry', why='%s is not a clean relative path: %s' % (what, path))
    raw = path.encode('utf-8')
    if len(raw) > Limits.path:
        raise PkgError('unsafe-entry', why='%s is too long' % what)
    parts = path.split('/')
    if len(parts) > Limits.depth:
        raise PkgError('unsafe-entry', why='%s is nested too deep: %s' % (what, path))
    for p in parts:
        if p in ('.', '..') or len(p.encode('utf-8')) > Limits.component:
            raise PkgError('unsafe-entry', why='%s has a part that is not allowed: %s' % (what, path))
    return parts


def resolve_inside(by_path, link_path, target):
    """Follow a symlink of the package the way the kernel would, through the other symlinks of the package too.
    Raises when the way ever leaves the folder of the package (a `..` at the top). A way that ends in something that is not in the
    package (it cannot be there at run time) is fine: it stays inside."""
    stack = link_path.split('/')[:-1]
    pending = target.split('/')
    hops = 0
    while pending:
        comp = pending.pop(0)
        if comp in ('', '.'):
            continue
        if comp == '..':
            if not stack:
                raise PkgError('unsafe-entry', why='the link %s points out of the package' % link_path)
            stack.pop()
            continue
        cur = '/'.join(stack + [comp])
        ent = by_path.get(cur)
        if ent is None:
            return
        if ent['type'] == 'symlink':
            hops += 1
            if hops > 40:
                raise PkgError('unsafe-entry', why='the link %s goes round in circles' % link_path)
            pending = ent['target'].split('/') + pending
            continue
        if ent['type'] == 'file' and pending and any(p not in ('', '.') for p in pending):
            return
        stack.append(comp)


# ---------------------------------------------------------------------------------------------------------- manifest
def strict_json(raw):
    """JSON with no duplicate keys, no NaN, no floats: a manifest is read the same way by every program"""
    def pairs(items):
        d = {}
        for k, v in items:
            if k in d:
                raise ValueError('duplicate key %s' % k)
            d[k] = v
        return d

    def refuse(_):
        raise ValueError('numbers with a fraction are not used')
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=pairs, parse_float=refuse, parse_constant=refuse)
    except (ValueError, UnicodeDecodeError, RecursionError) as e:
        raise PkgError('bad-manifest', why='it is not valid JSON (%s)' % str(e)[:80])


def _bad(why):
    return PkgError('bad-manifest', why=why)


def _is_int(v, lo=0, hi=1 << 62):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def _text(d, key, limit, required=False, newline_ok=False):
    v = d.get(key)
    if v is None:
        if required:
            raise _bad('"%s" is missing' % key)
        return None
    ok = isinstance(v, str) and len(v) <= limit and printable(v, newline_ok) and (v.strip() or not required)
    if not ok:
        raise _bad('"%s" is not usable' % key)
    return v


def _str_list(d, key, limit, check):
    v = d.get(key, [])
    if not isinstance(v, list) or len(v) > limit:
        raise _bad('"%s" must be a list of at most %d entries' % (key, limit))
    out = []
    for item in v:
        check(item)
        if item in out:
            raise _bad('"%s" lists %s twice' % (key, item))
        out.append(item)
    return out


class Manifest:
    """a manifest that has been checked completely (see validate_manifest)"""

    def __init__(self, raw, d):
        self.raw = raw
        self.d = d
        self.name = d['name']
        self.version = d['version']
        self.arch = d['arch']
        self.summary = d['summary']
        self.description = d.get('description') or ''
        self.license = d.get('license') or ''
        self.homepage = d.get('homepage') or ''
        self.depends = list(d.get('depends', []))
        self.conflicts = list(d.get('conflicts', []))
        self.libs = list(d.get('libs', []))
        self.data = d['data']
        self.files = d['files']
        self.links = list(d.get('links', []))
        self.by_path = {e['path']: e for e in self.files}
        self.total_size = sum(e['size'] for e in self.files if e['type'] == 'file')

    @property
    def sha256(self):
        return hashlib.sha256(self.raw).hexdigest()


def validate_manifest(raw):
    """the bytes of manifest.json -> Manifest. Strict: an unknown key, a wrong type, a path with a trick in it: refused."""
    if not isinstance(raw, bytes) or len(raw) > Limits.manifest:
        raise PkgError('too-big', why='the list of files')
    d = strict_json(raw)
    if not isinstance(d, dict):
        raise _bad('it is not an object')
    known = {'format', 'name', 'version', 'arch', 'summary', 'description', 'license', 'homepage', 'depends', 'libs', 'conflicts',
             'links', 'built', 'data', 'files'}
    for k in d:
        if k not in known:
            raise _bad('unknown key "%s"' % k)
    if d.get('format') != FORMAT or isinstance(d.get('format'), bool):
        raise _bad('the format is not %d' % FORMAT)
    name = d.get('name')
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise _bad('the name is not valid (small letters, digits and + . _ -, at most 48)')
    version = d.get('version')
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise _bad('the version is not valid (it starts with a digit)')
    arch = d.get('arch')
    if arch not in (ARCH, 'any'):
        raise _bad('the architecture must be %s or any' % ARCH)
    _text(d, 'summary', 200, required=True)
    _text(d, 'description', 4000, newline_ok=True)
    _text(d, 'license', 100)
    _text(d, 'built', 40)
    hp = _text(d, 'homepage', 200)
    if hp is not None and not HOMEPAGE_RE.match(hp):
        raise _bad('the homepage is not a web address')

    def dep_check(item):
        parse_dep(item)

    def name_check(item):
        if not isinstance(item, str) or not NAME_RE.match(item):
            raise _bad('a package name in "conflicts" is not valid')

    def lib_check(item):
        if not isinstance(item, str) or not SONAME_RE.match(item):
            raise _bad('a library name in "libs" is not valid')
    d['depends'] = _str_list(d, 'depends', Limits.depends, dep_check)
    for dep in d['depends']:
        if parse_dep(dep)[0] == name:
            raise _bad('the package needs itself')
    d['conflicts'] = _str_list(d, 'conflicts', Limits.depends, name_check)
    d['libs'] = _str_list(d, 'libs', Limits.libs, lib_check)

    data = d.get('data')
    if not isinstance(data, dict) or set(data) != {'size', 'sha256', 'unpacked'}:
        raise _bad('"data" must have exactly size, sha256 and unpacked')
    if not _is_int(data['size'], 1, Limits.package) or not _is_int(data['unpacked'], 0, Limits.total + (1 << 30)) \
            or not isinstance(data['sha256'], str) or not SHA_RE.match(data['sha256']):
        raise _bad('"data" is not valid')

    files = d.get('files')
    if not isinstance(files, list) or not files or len(files) > Limits.files:
        raise _bad('"files" must be a list of 1 to %d entries' % Limits.files)
    by_path = {}
    total = 0
    for e in files:
        if not isinstance(e, dict) or not isinstance(e.get('type'), str):
            raise _bad('a file entry is not an object with a type')
        t = e['type']
        want = {'file': {'path', 'type', 'mode', 'size', 'sha256'}, 'dir': {'path', 'type', 'mode'}, 'symlink': {'path', 'type', 'target'}}.get(t)
        if want is None:
            raise PkgError('unsafe-entry', why='a file of the kind "%s" (only plain files, folders and symlinks are allowed)' % t)
        if set(e) != want:
            raise _bad('the entry for %s has the wrong keys' % e.get('path'))
        check_relpath(e['path'])
        if e['path'] in by_path:
            raise PkgError('unsafe-entry', why='%s is listed twice' % e['path'])
        if t in ('file', 'dir'):
            if not isinstance(e['mode'], str) or not MODE_RE.match(e['mode']):
                raise _bad('the mode of %s is not an octal number' % e['path'])
            mode = int(e['mode'], 8)
            if mode & 0o7000:
                raise PkgError('unsafe-entry', why='%s has a setuid, setgid or sticky bit' % e['path'])
            if mode & 0o022:
                raise PkgError('unsafe-entry', why='%s can be written by group or others' % e['path'])
            if t == 'dir' and (mode & 0o500) != 0o500:
                raise PkgError('unsafe-entry', why='the folder %s cannot be read and entered by its owner' % e['path'])
            e['mode'] = mode
        if t == 'file':
            if not _is_int(e['size'], 0, Limits.file_size) or not isinstance(e['sha256'], str) or not SHA_RE.match(e['sha256']):
                raise _bad('the size or hash of %s is not valid' % e['path'])
            total += e['size']
            if total > Limits.total:
                raise PkgError('too-big', why='the files together are more than %d GiB' % (Limits.total >> 30))
        if t == 'symlink':
            tg = e['target']
            if not isinstance(tg, str) or not tg or len(tg.encode('utf-8', 'replace')) > Limits.target or not printable(tg) or '\\' in tg:
                raise PkgError('unsafe-entry', why='the target of the link %s is not usable' % e['path'])
            if tg.startswith('/'):
                raise PkgError('unsafe-entry', why='the link %s points to an absolute path' % e['path'])
        by_path[e['path']] = e
    # the parents of every entry are folders of the package (never a file, never a symlink: nothing is ever written through a link)
    for path in by_path:
        parts = path.split('/')
        for i in range(1, len(parts)):
            parent = by_path.get('/'.join(parts[:i]))
            if parent is None or parent['type'] != 'dir':
                raise PkgError('unsafe-entry', why='%s is not inside a folder of the package' % path)
    for path, e in by_path.items():
        if e['type'] == 'symlink':
            resolve_inside(by_path, path, e['target'])
    if data['unpacked'] < total or data['unpacked'] > total + 4096 * (len(files) + 8) + (2 << 20):
        raise _bad('the unpacked size does not fit the files')

    links = d.get('links', [])
    if not isinstance(links, list) or len(links) > Limits.links:
        raise _bad('"links" must be a list of at most %d entries' % Limits.links)
    seen = set()
    for lk in links:
        if not isinstance(lk, dict) or set(lk) != {'link', 'to'} or not isinstance(lk['link'], str) or not isinstance(lk['to'], str):
            raise _bad('a link entry needs exactly "link" and "to"')
        if not any(p.match(lk['link']) for p in LINK_PATTERNS):
            raise PkgError('unsafe-entry', why='the link %s is in a place that packages may not use' % lk['link'])
        if lk['link'] in seen:
            raise PkgError('unsafe-entry', why='the link %s is listed twice' % lk['link'])
        seen.add(lk['link'])
        check_relpath(lk['to'], 'the target of a link')
        ent = by_path.get(lk['to'])
        if ent is None or ent['type'] not in ('file', 'symlink'):
            raise _bad('the link %s points to %s, which is not a file of the package' % (lk['link'], lk['to']))
    return Manifest(raw, d)


# ----------------------------------------------------------------------------------------------------- keys, signatures
SPKI_PREFIX = bytes.fromhex('302a300506032b6570032100')       # DER of an Ed25519 public key: this, then the 32 bytes of the key
OPENSSL = '/usr/bin/openssl'


def parse_public_pem(text):
    """the PEM text of an Ed25519 public key -> its 32 bytes. Nothing else is accepted (not RSA, not a private key)."""
    if not isinstance(text, str) or len(text) > Limits.key_file:
        raise PkgError('bad-key', why='too long or not text')
    if 'PRIVATE KEY' in text:
        raise PkgError('bad-key', why='this is a PRIVATE key: give the public half (openssl pkey -in KEY -pubout)')
    lines = [ln.strip() for ln in text.strip().splitlines()]
    if len(lines) < 3 or lines[0] != '-----BEGIN PUBLIC KEY-----' or lines[-1] != '-----END PUBLIC KEY-----':
        raise PkgError('bad-key', why='it is not a PEM public key')
    try:
        der = base64.b64decode(''.join(lines[1:-1]), validate=True)
    except (binascii.Error, ValueError):
        raise PkgError('bad-key', why='the base64 text is damaged')
    if len(der) != len(SPKI_PREFIX) + 32 or not der.startswith(SPKI_PREFIX):
        raise PkgError('bad-key', why='it is not an Ed25519 key')
    return der[len(SPKI_PREFIX):]


def public_pem(raw):
    b = base64.b64encode(SPKI_PREFIX + raw).decode('ascii')
    return '-----BEGIN PUBLIC KEY-----\n%s\n-----END PUBLIC KEY-----\n' % b


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def keyid(raw):
    return fingerprint(raw)[:16]


def show_fingerprint(raw):
    f = fingerprint(raw)
    return ' '.join(f[i:i + 8] for i in range(0, 64, 8))


class Key:
    def __init__(self, name, raw):
        self.name, self.raw = name, raw
        self.keyid = keyid(raw)
        self.fingerprint = fingerprint(raw)


def parse_signature(data):
    if not isinstance(data, bytes) or len(data) > Limits.signature:
        raise PkgError('bad-signature-file')
    try:
        d = strict_json(data)
    except PkgError:
        raise PkgError('bad-signature-file')
    if not isinstance(d, dict) or set(d) != {'alg', 'keyid', 'sig'} or d['alg'] != 'ed25519' or not isinstance(d['keyid'], str) \
            or not KEYID_RE.match(d['keyid']) or not isinstance(d['sig'], str):
        raise PkgError('bad-signature-file')
    try:
        sig = base64.b64decode(d['sig'], validate=True)
    except (binascii.Error, ValueError):
        raise PkgError('bad-signature-file')
    if len(sig) != 64:
        raise PkgError('bad-signature-file')
    return d['keyid'], sig


def make_signature_file(keyid_hex, sig):
    return json.dumps({'alg': 'ed25519', 'keyid': keyid_hex, 'sig': base64.b64encode(sig).decode('ascii')}, sort_keys=True).encode('ascii')


def openssl_verify(raw_key, message, sig, tmp_dir=None):
    """True when sig is a valid Ed25519 signature of message under the key. Uses the image's own OpenSSL, with nothing but files in a
    private folder, no shell, and no configuration file."""
    if len(sig) != 64 or len(raw_key) != 32:
        return False
    d = tempfile.mkdtemp(prefix='v', dir=tmp_dir)
    try:
        for name, data in (('key.pem', public_pem(raw_key).encode('ascii')), ('msg', message), ('sig', sig)):
            with open(os.path.join(d, name), 'wb') as f:
                f.write(data)
        try:
            r = subprocess.run([OPENSSL, 'pkeyutl', '-verify', '-pubin', '-inkey', os.path.join(d, 'key.pem'), '-rawin',
                                '-in', os.path.join(d, 'msg'), '-sigfile', os.path.join(d, 'sig')],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
                               env={'PATH': '/usr/bin', 'OPENSSL_CONF': os.devnull, 'LC_ALL': 'C'})
        except (OSError, subprocess.TimeoutExpired):
            raise PkgError('io', why='the openssl program could not be run')
        return r.returncode == 0 and b'Verified Successfully' in r.stdout
    finally:
        for name in os.listdir(d):
            os.unlink(os.path.join(d, name))
        os.rmdir(d)


class TrustStore:
    """the public keys in /etc/privos/pkg/trusted/NAME.pub: whoever signed with one of them may put software on this computer"""

    def __init__(self, directory, strict_owner=True):
        self.directory = directory
        self.strict_owner = strict_owner

    def _safe(self, st, what):
        bad = None
        if st.st_mode & 0o022:
            bad = '%s can be changed by others' % what
        elif self.strict_owner and st.st_uid != 0:
            bad = '%s does not belong to root' % what
        if bad:
            raise PkgError('insecure-trust', why=bad)

    def keys(self):
        """-> {name: Key}"""
        out = {}
        try:
            st = os.lstat(self.directory)
        except FileNotFoundError:
            return out
        if not stat.S_ISDIR(st.st_mode):
            raise PkgError('insecure-trust', why='it is not a folder')
        self._safe(st, 'the folder')
        for fn in sorted(os.listdir(self.directory)):
            if not fn.endswith('.pub') or not KEYNAME_RE.match(fn[:-4]):
                continue
            p = os.path.join(self.directory, fn)
            fst = os.lstat(p)
            if not stat.S_ISREG(fst.st_mode) or fst.st_size > Limits.key_file:
                raise PkgError('insecure-trust', why='%s is not a plain small file' % fn)
            self._safe(fst, fn)
            with open(p, 'r', encoding='ascii', errors='replace') as f:
                text = f.read(Limits.key_file + 1)
            out[fn[:-4]] = Key(fn[:-4], parse_public_pem(text))
        return out

    def by_id(self):
        d = {}
        for k in self.keys().values():
            d.setdefault(k.keyid, []).append(k)
        return d


def verify_manifest_signature(raw_manifest, sig_bytes, trust, tmp_dir=None):
    """-> the Key that signed. Raises 'untrusted' (a key that is not in the trust folder) or 'bad-signature'."""
    kid, sig = parse_signature(sig_bytes)
    cands = trust.by_id().get(kid, [])
    if not cands:
        raise PkgError('untrusted', keyid=kid)
    for k in cands:
        if openssl_verify(k.raw, raw_manifest, sig, tmp_dir):
            return k
    raise PkgError('bad-signature')


# ---------------------------------------------------------------------------------------------------- the package file
def _tar_number(field):
    if field[0] & 0x80:
        raise PkgError('not-a-package', why='a size in an unsupported form')
    txt = field.split(b'\0', 1)[0].strip(b' ')
    if txt == b'':
        return 0
    if not re.fullmatch(rb'[0-7]{1,12}', txt):
        raise PkgError('not-a-package', why='a damaged tar header')
    return int(txt, 8)


def _tar_header(block):
    """one 512-byte tar header -> (name, size) of a plain file, or None for the zero blocks that end the archive"""
    if block == b'\0' * 512:
        return None
    if len(block) != 512:
        raise PkgError('not-a-package', why='it ends too early')
    if _tar_number(block[148:156]) != sum(block[:148]) + 8 * 32 + sum(block[156:]):
        raise PkgError('not-a-package', why='a tar header has the wrong checksum')
    if block[156:157] not in (b'0', b'\0'):
        raise PkgError('not-a-package', why='a member that is not a plain file')
    if block[257:262] != b'ustar' or block[345:500].strip(b'\0'):
        raise PkgError('not-a-package', why='not the tar layout of a package')
    name = block[:100].split(b'\0', 1)[0]
    try:
        return name.decode('ascii'), _tar_number(block[124:136])
    except UnicodeDecodeError:
        raise PkgError('not-a-package', why='a damaged name')


def _pread(fd, off, n):
    out = b''
    while len(out) < n:
        chunk = os.pread(fd, n - len(out), off + len(out))
        if not chunk:
            raise PkgError('not-a-package', why='it ends too early')
        out += chunk
    return out


class DataReader:
    """reads the data member of the package once, with its own position (pread: a program that holds the same file open cannot move
    it), and hashes everything that passes through"""

    def __init__(self, fd, start, size):
        self.fd, self.start, self.size, self.pos = fd, start, size, 0
        self.hash = hashlib.sha256()
        self.closed = False

    def readable(self):
        return True

    def seekable(self):
        return False

    def close(self):
        self.closed = True

    def read(self, n=-1):
        left = self.size - self.pos
        if n is None or n < 0 or n > left:
            n = left
        n = min(n, 1 << 20)
        if n <= 0:
            return b''
        chunk = os.pread(self.fd, n, self.start + self.pos)
        if not chunk:
            raise PkgError('bad-data', why='the package file ends too early')
        self.pos += len(chunk)
        self.hash.update(chunk)
        return chunk

    def drain(self):
        while self.pos < self.size:
            self.read(1 << 20)


class LimitReader:
    """what a decompressor hands over, but never more than the manifest announced (a zip-bomb stops here)"""

    def __init__(self, f, limit):
        self.f, self.limit, self.count = f, limit, 0
        self.closed = False

    def readable(self):
        return True

    def seekable(self):
        return False

    def close(self):
        self.closed = True

    def read(self, n=-1):
        if n is None or n < 0:
            n = 1 << 20
        n = min(n, self.limit - self.count + 1)
        chunk = self.f.read(n)
        self.count += len(chunk)
        if self.count > self.limit:
            raise PkgError('bad-data', why='there is more data than the list says')
        return chunk


class PackageFile:
    """A package file that was opened but not trusted yet. open() reads the three headers and the two small members; verify() checks the
    signature of the list; seal() copies the data into a file of our own and checks it against the signed list; only after that may the
    data be unpacked. So the decompressor and the tar reader, which run as root, never see a byte that the key holder did not sign, and
    the caller cannot change the data between the check and the use."""

    def __init__(self, fd, size):
        self.fd, self.size = fd, size
        self.manifest_raw = self.sig_raw = None
        self.data_off = self.data_size = 0
        self.key = None
        self.manifest = None
        self.sealed = None

    @classmethod
    def open(cls, fd):
        """fd: an open file (the caller keeps it open; it is only read through pread)"""
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PkgError('not-a-package', why='it is not a plain file')
        if st.st_size > Limits.package:
            raise PkgError('too-big', why='%d GiB' % (st.st_size >> 30))
        self = cls(fd, st.st_size)
        off = 0
        sizes = []
        for i, want in enumerate(MEMBERS):
            hdr = _tar_header(_pread(fd, off, 512))
            if hdr is None or hdr[0] != want:
                raise PkgError('not-a-package', why='the member %d should be %s' % (i + 1, want))
            name, size = hdr
            off += 512
            limit = (Limits.manifest, Limits.signature, Limits.package)[i]
            if size > limit or off + size > st.st_size:
                raise PkgError('too-big' if size > limit else 'not-a-package', why=want)
            sizes.append((off, size))
            off += (size + 511) // 512 * 512
        self.manifest_raw = _pread(fd, *sizes[0]) if sizes[0][1] else b''
        self.sig_raw = _pread(fd, *sizes[1]) if sizes[1][1] else b''
        self.data_off, self.data_size = sizes[2]
        # what follows is the end of the tar: zero blocks, nothing else
        tail = off
        while tail < st.st_size:
            chunk = os.pread(fd, min(1 << 16, st.st_size - tail), tail)
            if not chunk or chunk.count(0) != len(chunk):
                raise PkgError('not-a-package', why='there is something after the last member')
            tail += len(chunk)
            if tail - off > (4 << 20):
                raise PkgError('not-a-package', why='too much padding at the end')
        return self

    def verify(self, trust, tmp_dir=None):
        """check the signature, then the manifest; -> Manifest. Sets .key and .manifest."""
        self.key = verify_manifest_signature(self.manifest_raw, self.sig_raw, trust, tmp_dir)
        man = validate_manifest(self.manifest_raw)
        if man.data['size'] != self.data_size:
            raise PkgError('bad-data', why='the size of the data is not the one in the list')
        self.manifest = man
        return man

    def seal(self, tmp_dir):
        """Copy the data member into an unnamed file of our own in tmp_dir and check its SHA-256 against the signed list. Nothing that the
        caller does to his file afterwards can change what is unpacked."""
        if self.manifest is None:
            raise PkgError('internal')
        f = tempfile.TemporaryFile(dir=tmp_dir)
        try:
            h = hashlib.sha256()
            pos = 0
            while pos < self.data_size:
                chunk = os.pread(self.fd, min(1 << 20, self.data_size - pos), self.data_off + pos)
                if not chunk:
                    raise PkgError('bad-data', why='the package file ends too early')
                h.update(chunk)
                f.write(chunk)
                pos += len(chunk)
            f.flush()
            if h.hexdigest() != self.manifest.data['sha256']:
                raise PkgError('bad-data', why='the checksum of the data is not the one in the list')
        except BaseException:
            f.close()
            raise
        self.close()
        self.sealed = f

    def close(self):
        if self.sealed is not None:
            self.sealed.close()
            self.sealed = None

    def data_reader(self):
        if self.sealed is None:
            raise PkgError('internal')
        return DataReader(self.sealed.fileno(), 0, self.data_size)


# ---------------------------------------------------------------------------------------------------------- unpacking
def _open_dir(parent_fd, name):
    return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)


def _walk_dirs(root_fd, parts):
    """a new descriptor for root/parts[0]/parts[1]/..., never following a link (the caller closes it)"""
    fd = os.dup(root_fd)
    try:
        for p in parts:
            nxt = _open_dir(fd, p)
            os.close(fd)
            fd = nxt
    except BaseException:
        os.close(fd)
        raise
    return fd


class _Dirs:
    """the folder that the files of the moment are in (files come sorted, so the same one again and again)"""

    def __init__(self, root_fd):
        self.root = root_fd
        self.key = None
        self.fd = None

    def get(self, parts):
        key = tuple(parts)
        if not key:
            return self.root
        if key != self.key:
            self.close()
            self.fd = _walk_dirs(self.root, key)
            self.key = key
        return self.fd

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
        self.fd = self.key = None


def unpack(pkg, stage_path, progress=None):
    """Unpack the data of a VERIFIED package into the empty folder stage_path. The manifest decides: a member that it does not list,
    a member twice, a missing member, another kind of file, a size or a hash that differs: all refuse, and the caller removes the folder."""
    man = pkg.manifest
    root_fd = os.open(stage_path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    dirs = _Dirs(root_fd)
    reader = pkg.data_reader()
    try:
        from compression import zstd
    except ImportError:
        raise PkgError('io', why='this Python has no zstd support')
    try:
        folders = sorted((e for e in man.files if e['type'] == 'dir'), key=lambda e: (e['path'].count('/'), e['path']))
        for e in folders:                                   # all folders first, so that nothing is ever made through a link
            parts = e['path'].split('/')
            os.mkdir(parts[-1], 0o700, dir_fd=dirs.get(parts[:-1]))
        pending = {e['path']: e for e in man.files}
        symlinks = []
        done = 0
        try:
            raw = zstd.ZstdFile(reader, mode='rb')
            tf = tarfile.open(fileobj=LimitReader(raw, man.data['unpacked']), mode='r|')
            for m in tf:
                e = pending.pop(m.name, None)
                if e is None:
                    raise PkgError('bad-data', why='%s is not in the list (or is in the data twice)' % m.name)
                t = e['type']
                if t == 'dir':
                    if m.type != tarfile.DIRTYPE:
                        raise PkgError('bad-data', why='%s is not a folder' % m.name)
                elif t == 'symlink':
                    if m.type != tarfile.SYMTYPE or m.linkname != e['target']:
                        raise PkgError('bad-data', why='%s is not the link it should be' % m.name)
                    symlinks.append(e)
                else:
                    if m.type not in (tarfile.REGTYPE, tarfile.AREGTYPE) or m.size != e['size']:
                        raise PkgError('bad-data', why='%s is not the plain file it should be' % m.name)
                    parts = e['path'].split('/')
                    _write_file(dirs.get(parts[:-1]), parts[-1], tf.extractfile(m), e)
                    done += 1
                    if progress and done % 200 == 0:
                        progress('unpack', done=done, total=len(man.files))
            # the end of the tar is zeros; everything must be consumed so that the hash covers the whole data
            while True:
                chunk = raw.read(1 << 16)
                if not chunk:
                    break
                if chunk.count(0) != len(chunk):
                    raise PkgError('bad-data', why='there is something after the last file')
        except OSError as e:
            raise PkgError('io', why=str(e)[:120])
        except (tarfile.TarError, EOFError, zstd.ZstdError) as e:
            raise PkgError('bad-data', why='the data cannot be read (%s)' % str(e)[:80])
        if pending:
            raise PkgError('bad-data', why='%s is in the list but not in the data' % next(iter(pending)))
        reader.drain()
        if reader.hash.hexdigest() != man.data['sha256']:
            raise PkgError('bad-data', why='the checksum of the data is not the one in the list')
        for e in symlinks:
            parts = e['path'].split('/')
            os.symlink(e['target'], parts[-1], dir_fd=dirs.get(parts[:-1]))
        dirs.close()
        for e in sorted(folders, key=lambda e: (-e['path'].count('/'), e['path'])):     # the real modes last, deepest first
            fd = _walk_dirs(root_fd, e['path'].split('/'))
            try:
                os.fchmod(fd, e['mode'])
            finally:
                os.close(fd)
        os.fchmod(root_fd, 0o755)
    finally:
        dirs.close()
        os.close(root_fd)


def _write_file(parent_fd, name, src, e):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent_fd)
    try:
        h = hashlib.sha256()
        left = e['size']
        while left:
            chunk = src.read(min(left, 1 << 20))
            if not chunk:
                raise PkgError('bad-data', why='%s is shorter than the list says' % e['path'])
            h.update(chunk)
            view = memoryview(chunk)
            while view:
                n = os.write(fd, view)
                view = view[n:]
            left -= len(chunk)
        if h.hexdigest() != e['sha256']:
            raise PkgError('bad-data', why='%s has another checksum than the list says' % e['path'])
        os.fchmod(fd, e['mode'])
    finally:
        os.close(fd)


def sha256_fd(fd, size_hint=None):
    h = hashlib.sha256()
    while True:
        chunk = os.read(fd, 1 << 20)
        if not chunk:
            return h.hexdigest()
        h.update(chunk)
