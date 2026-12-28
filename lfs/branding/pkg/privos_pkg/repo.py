"""Repositories: a folder (or a USB stick) or a web address that holds packages and a signed list of them.

    index.json        {"format": 1, "repo": "main", "serial": 7, "packages": [{"name", "version", "arch", "file", "size", "sha256", ...}]}
    index.json.sig    the signature of index.json (the same kind as the one of a package, by a key in /etc/privos/pkg/trusted/)
    NAME-VERSION-ARCH.pkg.tar ...

Nothing here depends on a server: a folder is a repository. A web address works the same way and is fetched through Tor like all the
traffic of the computer. The list is only a convenience (names, versions, what a package needs): every package that is installed is
checked by ITS OWN signature, whatever the list says. The serial of a list can only go up, so a mirror cannot hand back an old list.

State: /etc/privos/pkg/repos.conf (one `NAME LOCATION` per line) and /var/lib/privos/pkg/index/NAME.json(.sig): the lists that were
checked at `repo update`."""
import functools
import hashlib
import http.client
import os
import re
import stat
import urllib.error
import urllib.parse
import urllib.request

from .core import (ARCH, EXT, NAME_RE, SHA_RE, SONAME_RE, VERSION_RE, Limits, dep_ok, parse_dep, printable, strict_json,
                   verify_manifest_signature, vercmp)
from .errors import PkgError
from .store import Lock, atomic_write, fsync_dir, installed

REPO_NAME_RE = re.compile(r'[a-z0-9][a-z0-9._-]{0,31}\Z')
FILE_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+~-]{0,180}' + re.escape(EXT) + r'\Z')
MAX_INDEX = 8 << 20
MAX_PACKAGES = 20000


class Repo:
    def __init__(self, name, location):
        self.name, self.location = name, location


def check_location(loc):
    """a directory (absolute path or file:///path) or an http(s) address -> the normalised text"""
    if not isinstance(loc, str) or not loc or len(loc) > 1000 or not printable(loc) or any(c in loc for c in ' \t\\'):
        raise PkgError('bad-repo', name='?', why='the location is not usable')
    if loc.startswith('/'):
        return os.path.normpath(loc)
    u = urllib.parse.urlsplit(loc)
    if u.scheme == 'file' and u.netloc in ('', 'localhost') and u.path.startswith('/'):
        return os.path.normpath(urllib.parse.unquote(u.path))
    if u.scheme in ('http', 'https') and u.netloc and not u.query and not u.fragment and not u.username:
        return loc.rstrip('/')
    raise PkgError('bad-repo', name='?', why='use a folder (/mnt/stick/repo) or an http(s) address')


def read_repos(env):
    out = []
    try:
        lines = open(env.repos_path, encoding='utf-8', errors='replace').read().splitlines()
    except FileNotFoundError:
        return out
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith('#'):
            continue
        parts = ln.split(None, 1)
        if len(parts) == 2 and REPO_NAME_RE.match(parts[0]):
            out.append(Repo(parts[0], parts[1].strip()))
    return out


def _write_repos(env, repos):
    text = '# Package repositories: NAME LOCATION (a folder, or an http(s) address). Change with: privos-pkg repo add|remove\n'
    text += ''.join('%s %s\n' % (r.name, r.location) for r in repos)
    atomic_write(env.repos_path, text.encode('utf-8'), 0o644)


def repo_add(env, name, location):
    if not isinstance(name, str) or not REPO_NAME_RE.match(name):
        raise PkgError('bad-name', name=name)
    loc = check_location(location)
    env.ensure_dirs()
    with Lock(env):
        repos = read_repos(env)
        if any(r.name == name for r in repos):
            raise PkgError('repo-exists', name=name)
        _write_repos(env, repos + [Repo(name, loc)])


def repo_remove(env, name):
    env.ensure_dirs()
    with Lock(env):
        repos = read_repos(env)
        if not any(r.name == name for r in repos):
            raise PkgError('no-such-repo', name=name)
        _write_repos(env, [r for r in repos if r.name != name])
        for suffix in ('.json', '.json.sig'):
            try:
                os.unlink('%s/%s%s' % (env.indexdir, name, suffix))
            except FileNotFoundError:
                pass


# -------------------------------------------------------------------------------------------------------------- lists
def validate_index(raw, name=None):
    if not isinstance(raw, bytes) or len(raw) > MAX_INDEX:
        raise PkgError('bad-repo', name=name or '?', why='the list is too large')
    try:
        d = strict_json(raw)
    except PkgError as e:
        raise PkgError('bad-repo', name=name or '?', why=e.params.get('why', 'unreadable'))

    def bad(why):
        return PkgError('bad-repo', name=name or '?', why=why)
    if not isinstance(d, dict) or set(d) != {'format', 'repo', 'serial', 'packages'} or d['format'] != 1 or isinstance(d['format'], bool):
        raise bad('the list has the wrong shape')
    if not isinstance(d['serial'], int) or isinstance(d['serial'], bool) or not 0 <= d['serial'] < 1 << 40:
        raise bad('the serial number is not valid')
    if not isinstance(d['repo'], str) or not REPO_NAME_RE.match(d['repo']):
        raise bad('the name of the list is not valid')
    pk = d['packages']
    if not isinstance(pk, list) or len(pk) > MAX_PACKAGES:
        raise bad('too many packages')
    seen = set()
    for e in pk:
        if not isinstance(e, dict) or set(e) != {'name', 'version', 'arch', 'file', 'size', 'sha256', 'summary', 'depends', 'libs'}:
            raise bad('an entry has the wrong keys')
        if not (isinstance(e['name'], str) and NAME_RE.match(e['name']) and isinstance(e['version'], str) and VERSION_RE.match(e['version'])
                and e['arch'] in (ARCH, 'any') and isinstance(e['file'], str) and FILE_RE.match(e['file'])
                and isinstance(e['size'], int) and not isinstance(e['size'], bool) and 0 < e['size'] <= Limits.package
                and isinstance(e['sha256'], str) and SHA_RE.match(e['sha256']) and isinstance(e['summary'], str) and printable(e['summary'])
                and len(e['summary']) <= 200 and isinstance(e['depends'], list) and len(e['depends']) <= 200
                and isinstance(e['libs'], list) and len(e['libs']) <= 200
                and all(isinstance(x, str) and SONAME_RE.match(x) for x in e['libs'])):
            raise bad('an entry is not valid (%s)' % str(e.get('name'))[:40])
        for dep in e['depends']:
            try:
                parse_dep(dep)
            except PkgError:
                raise bad('an entry is not valid (%s)' % e['name'])
        if (e['name'], e['version'], e['arch']) in seen:
            raise bad('%s %s is listed twice' % (e['name'], e['version']))
        seen.add((e['name'], e['version'], e['arch']))
    return d


def _index_paths(env, name):
    return '%s/%s.json' % (env.indexdir, name), '%s/%s.json.sig' % (env.indexdir, name)


def load_index(env, name):
    p, _ = _index_paths(env, name)
    try:
        return validate_index(open(p, 'rb').read(MAX_INDEX + 1), name)
    except FileNotFoundError:
        return None


def store_index(env, name, raw, sig):
    """check a list that was fetched (signature by a trusted key, shape, serial not older than the one stored) and keep it
    -> (serial, number of packages)"""
    if not any(r.name == name for r in read_repos(env)):
        raise PkgError('no-such-repo', name=name)
    env.ensure_dirs()
    with Lock(env):
        verify_manifest_signature(raw, sig, env.trust(), env.tmp)
        d = validate_index(raw, name)
        old = load_index(env, name)
        if old is not None and (d['serial'] < old['serial'] or (d['serial'] == old['serial'] and raw != open(_index_paths(env, name)[0], 'rb').read())):
            raise PkgError('repo-old', name=name, new=d['serial'], old=old['serial'])
        p, ps = _index_paths(env, name)
        atomic_write(ps, sig, 0o644)
        atomic_write(p, raw, 0o644)
        fsync_dir(env.indexdir)
        return d['serial'], len(d['packages'])


# ------------------------------------------------------------------------------------------------------------ fetching
USER_AGENT = 'privos-pkg/0.1'


class _SameKindRedirects(urllib.request.HTTPRedirectHandler):
    """a redirect may go to another http(s) address, never to ftp: or file:"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme not in ('http', 'https'):
            raise urllib.error.HTTPError(newurl, code, 'redirect to a address that is not http(s)', headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener():
    """http and https only (no ftp:, no file:, no data:), no proxy settings from the environment: the whole computer goes through Tor"""
    op = urllib.request.OpenerDirector()
    for h in (urllib.request.ProxyHandler({}), urllib.request.UnknownHandler(), urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(),
              urllib.request.HTTPDefaultErrorHandler(), _SameKindRedirects(), urllib.request.HTTPErrorProcessor()):
        op.add_handler(h)
    return op


def _open_url(url, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    try:
        return _opener().open(req, timeout=timeout)
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise PkgError('download', why=str(getattr(e, 'reason', e))[:100])


def _read_all(r, limit):
    try:
        return r.read(limit + 1)
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise PkgError('download', why=str(getattr(e, 'reason', e))[:100])


def _open_local(path):
    """a regular file of a folder repository (not a pipe that would block, not a device)"""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as e:
        raise PkgError('download', why=e.strerror or str(e))
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise PkgError('download', why='%s is not a plain file' % os.path.basename(path))
    return os.fdopen(fd, 'rb')


def fetch_small(location, name, limit=MAX_INDEX):
    """one small file of a repository (the list, its signature) -> bytes"""
    loc = check_location(location)
    if loc.startswith('/'):
        with _open_local(os.path.join(loc, name)) as f:
            data = _read_all(f, limit)
    else:
        with _open_url(loc + '/' + name) as r:
            data = _read_all(r, limit)
    if len(data) > limit:
        raise PkgError('download', why='the file is larger than %d MiB' % max(1, limit >> 20))
    return data


def fetch_list(location):
    return fetch_small(location, 'index.json'), fetch_small(location, 'index.json.sig', 4096)


def fetch_package(location, entry, dest, progress=None):
    """Write the package of a list entry into the open file object `dest` and check its size and SHA-256 against the list."""
    loc = check_location(location)
    h = hashlib.sha256()
    n = 0
    src = _open_local(os.path.join(loc, entry['file'])) if loc.startswith('/') else _open_url(loc + '/' + entry['file'], 60)
    with src:
        while True:
            chunk = _read_chunk(src)
            if not chunk:
                break
            n += len(chunk)
            if n > entry['size']:
                raise PkgError('hash-mismatch', name=entry['name'])
            h.update(chunk)
            dest.write(chunk)
            if progress:
                progress('download', name=entry['name'], done=n, total=entry['size'])
    dest.flush()
    if n != entry['size'] or h.hexdigest() != entry['sha256']:
        raise PkgError('hash-mismatch', name=entry['name'])


def _read_chunk(src):
    try:
        return src.read(1 << 20)
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise PkgError('download', why=str(getattr(e, 'reason', e))[:100])


# ----------------------------------------------------------------------------------------------------------- planning
def candidates(env, arch=ARCH):
    """{package name: [entry, ...]} from every checked list (an entry gets its repository in 'repo')"""
    out = {}
    for r in read_repos(env):
        idx = load_index(env, r.name)
        if not idx:
            continue
        for e in idx['packages']:
            if e['arch'] in (arch, 'any'):
                out.setdefault(e['name'], []).append(dict(e, repo=r.name, location=r.location))
    return out


def newest(entries):
    return max(entries, key=functools.cmp_to_key(lambda a, b: vercmp(a['version'], b['version'])))


def search(env, words):
    """entries whose name or summary contains every word (newest version of each package)"""
    out = []
    low = [w.lower() for w in words]
    for name, entries in sorted(candidates(env).items()):
        e = newest(entries)
        text = (e['name'] + ' ' + e['summary']).lower()
        if all(w in text for w in low):
            out.append(e)
    return out


def plan(env, wants, upgrade=False):
    """What has to be installed so that the packages in `wants` are there with everything they need -> [(entry, reason)] with the
    packages that are needed first. A want is 'name' or 'name>=1.2'; with upgrade=True the wanted packages are put on their newest
    version (all installed packages when wants is empty)."""
    recs = installed(env)
    cands = candidates(env)
    chosen, order, visiting = {}, [], set()

    def have(name):
        if name in chosen:
            return chosen[name]['version']
        return recs[name].version if name in recs else None

    def pick(name, op, ver):
        entries = [e for e in cands.get(name, []) if dep_ok(op, ver, e['version'])]
        if not entries:
            if name not in cands:
                raise PkgError('not-found', name=name)
            raise PkgError('no-candidate', name=name, need=('%s %s' % (op, ver)) if op else '')
        return newest(entries)

    def need(name, op, ver, reason, force=False):
        cur = have(name)
        if cur is not None and not force and dep_ok(op, ver, cur):
            return
        if name in visiting:
            raise PkgError('bad-repo', name=name, why='the packages need each other in a circle')
        e = pick(name, op, ver)
        if cur is not None and vercmp(e['version'], cur) <= 0:
            return                                           # nothing better than what there is (the check at the end complains if needed)
        visiting.add(name)
        for dep in e['depends']:
            dn, dop, dv = parse_dep(dep)
            need(dn, dop, dv, 'dependency')
        visiting.discard(name)
        chosen[name] = e
        order.append((e, reason))

    if upgrade:
        names = [parse_dep(w)[0] for w in wants] if wants else sorted(recs)
        for n in names:
            if n not in recs:
                raise PkgError('not-installed', name=n)
            if n in cands:
                best = newest(cands[n])
                if vercmp(best['version'], recs[n].version) > 0:
                    need(n, None, None, recs[n].reason, force=True)
    else:
        for w in wants:
            n, op, v = parse_dep(w)
            need(n, op, v, 'explicit')
    # what is installed must still be satisfied after the changes
    final = {n: r.version for n, r in recs.items()}
    final.update({n: e['version'] for n, e in chosen.items()})
    deps_of = {n: r.depends for n, r in recs.items()}
    deps_of.update({n: e['depends'] for n, e in chosen.items()})
    for n, deps in deps_of.items():
        for dep in deps:
            dn, op, v = parse_dep(dep)
            if dn not in final or not dep_ok(op, v, final[dn]):
                raise PkgError('breaks-dependent', other=n, need=dep, name=dn, version=final.get(dn, '?'))
    return order
