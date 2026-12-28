"""privos-pkg: the command line. As root (su -) it does the work itself; as the desktop user it asks the root helper (see server.py), after the
root password. Reading (list, info, files, owns, verify, search) never needs either."""
import argparse
import datetime
import getpass
import gettext
import json
import os
import sys
import tempfile

from . import VERSION, build, core, repo, store
from .client import Helper
from .errors import MESSAGES, N_, PkgError, safe_text

_t = gettext.translation('privos-pkg', os.environ.get('PRIVOS_PKG_LOCALEDIR', '/usr/share/locale'), fallback=True)
_ = _t.gettext


def say(text=''):
    print(text, flush=True)


def human(n):
    for unit in ('B', 'KiB', 'MiB', 'GiB'):
        if n < 1024 or unit == 'GiB':
            return ('%d %s' % (n, unit)) if unit == 'B' else ('%.1f %s' % (n, unit))
        n /= 1024.0


def when(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')


def message(e):
    """the text of a PkgError in the language of the user"""
    template = MESSAGES.get(e.code)
    if template is None:
        return e.code
    try:
        return _(template) % e.params
    except (KeyError, TypeError, ValueError):
        return e.english()


class Quit(Exception):
    def __init__(self, text, code=1):
        super().__init__(text)
        self.text, self.code = text, code


# ---------------------------------------------------------------------------------------------------------- progress
class Progress:
    def __init__(self):
        self.line = False

    def __call__(self, kind, **kw):
        tty = sys.stdout.isatty()
        if kind in ('unpack', 'download'):
            if tty:
                done, total = kw.get('done', 0), kw.get('total', 0)
                if kind == 'unpack':
                    print('\r' + _('Unpacking: %(done)d of %(total)d files') % {'done': done, 'total': total}, end='', flush=True)
                else:
                    print('\r' + _('Downloading %(name)s: %(done)s of %(total)s') % {'name': kw.get('name', ''), 'done': human(done), 'total': human(total)},
                          end='', flush=True)
                self.line = True
            return
        if self.line:
            print('\r' + ' ' * 70 + '\r', end='')
            self.line = False
        if kind == 'verified':
            say(_('Checked %(name)s %(version)s: signed by the key "%(key)s".') % kw)
        elif kind == 'commit':
            say(_('Installing %(name)s ...') % kw)
        elif kind == 'done':
            say(_('Installed %(name)s %(version)s.') % kw)
        elif kind == 'removed':
            say(_('Removed %(name)s %(version)s.') % kw)
        elif kind == 'recovered':
            say(_('Finished an interrupted %(op)s of %(name)s.') % kw)


# --------------------------------------------------------------------------------------------------------- backends
class Direct:
    """what a root shell does: the work happens in this very process"""

    def __init__(self, env):
        self.env = env

    def install(self, fd, opts, on_event):
        rec = store.install(self.env, fd, opts, on_event)
        return {'name': rec.name, 'version': rec.version}

    def remove(self, names, on_event):
        store.remove(self.env, names, on_event)

    def repair(self, on_event):
        return store.repair(self.env, on_event)

    def key_add(self, name, pem):
        store.key_add(self.env, name, pem)

    def key_remove(self, name):
        store.key_remove(self.env, name)

    def repo_add(self, name, location):
        repo.repo_add(self.env, name, location)

    def repo_remove(self, name):
        repo.repo_remove(self.env, name)

    def repo_store(self, name, raw, sig):
        return repo.store_index(self.env, name, raw, sig)


class ViaHelper:
    """what the desktop user does: the root helper does it, after root's password (asked once per run, never kept)"""

    def __init__(self):
        self.h = Helper()
        self.ready = False
        self.authed = False

    def _connect(self):
        if not self.ready:
            self.h.connect()
            self.ready = True

    def _priv(self):
        self._connect()
        if self.authed:
            return
        for attempt in range(3):
            try:
                pw = getpass.getpass(_('Root password (installing software needs it): '))
            except (EOFError, KeyboardInterrupt):
                raise Quit(_('Cancelled.'))
            try:
                self.h.authenticate(pw)
                self.authed = True
                return
            except PkgError as e:
                if e.code == 'bad-password' and attempt < 2:
                    say(message(e))
                    continue
                raise

    def install(self, fd, opts, on_event):
        self._priv()
        return self.h.call('install', fds=[fd], opts=opts, on_event=on_event)

    def remove(self, names, on_event):
        self._priv()
        self.h.call('remove', names=names, on_event=on_event)

    def repair(self, on_event):
        self._priv()
        return [tuple(x) for x in self.h.call('repair', on_event=on_event)['report']]

    def key_add(self, name, pem):
        self._priv()
        self.h.call('key-add', name=name, pem=pem)

    def key_remove(self, name):
        self._priv()
        self.h.call('key-remove', name=name)

    def repo_add(self, name, location):
        self._priv()
        self.h.call('repo-add', name=name, location=location)

    def repo_remove(self, name):
        self._priv()
        self.h.call('repo-remove', name=name)

    def repo_store(self, name, raw, sig):
        self._priv()
        fds = []
        try:
            for data in (raw, sig):
                fd = os.memfd_create('privos-pkg')
                os.write(fd, data)
                fds.append(fd)
            r = self.h.call('repo-store', fds=fds, name=name)
        finally:
            for fd in fds:
                os.close(fd)
        return r['serial'], r['packages']

    def close(self):
        self.h.close()


class Context:
    def __init__(self, args):
        root = args.root or ''
        self.args = args
        self.env = store.Env(root, fake=bool(root) and os.geteuid() != 0)
        self.direct = os.geteuid() == 0 or bool(root)
        self._backend = None
        self.progress = Progress()

    @property
    def backend(self):
        if self._backend is None:
            self._backend = Direct(self.env) if self.direct else ViaHelper()
        return self._backend

    def confirm(self, question):
        if self.args.yes:
            return True
        if not sys.stdin.isatty():
            raise Quit(_('This needs a yes: run it in a terminal, or add --yes.'))
        try:
            ans = input(question + ' ' + _('[y/N]') + ' ')
        except (EOFError, KeyboardInterrupt):
            ans = ''
        return ans.strip().lower() in ('y', 'yes', 'j', 'ja')

    def download_dir(self):
        if self.direct:
            self.env.ensure_dirs()
            return self.env.cache
        base = os.environ.get('XDG_CACHE_HOME') or os.path.join(os.path.expanduser('~'), '.cache')
        d = os.path.join(base, 'privos-pkg')
        os.makedirs(d, mode=0o700, exist_ok=True)
        return d


# ------------------------------------------------------------------------------------------------------------ helpers
def is_file_arg(a):
    return '/' in a or a.endswith(core.EXT) or os.path.isfile(a)


def open_package(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except OSError as e:
        raise Quit(_('%(path)s cannot be opened: %(why)s') % {'path': safe_text(path), 'why': e.strerror})
    return fd


def show_manifest(man, key=None, indent='  '):
    say('%s %s (%s), %s %s' % (man.name, man.version, man.arch, human(man.total_size), _('in %d files') % len(man.files)))
    say(indent + man.summary)
    if key is not None:
        say(indent + _('Signed by the key "%(name)s" (%(id)s).') % {'name': key.name, 'id': key.keyid})
    if man.depends:
        say(indent + _('Needs: %s') % ', '.join(man.depends))
    if man.libs:
        say(indent + _('Libraries of the system: %s') % ', '.join(man.libs))
    cmds = [lk['link'].rsplit('/', 1)[1] for lk in man.links if lk['link'].startswith('/usr/local/bin/')]
    if cmds:
        say(indent + _('Adds the commands: %s') % ', '.join(cmds))
    say(indent + _('Goes into /opt/%s; it is only copied there: its programs run with your rights, never as root.') % man.name)


def item_opts(args, reason, source):
    o = {'reason': reason, 'source': source}
    if reason == 'explicit':
        if getattr(args, 'reinstall', False):
            o['reinstall'] = True
        if getattr(args, 'allow_downgrade', False):
            o['allow_downgrade'] = True
    return o


def fetch_entry(ctx, entry):
    """download (or open) the package of a repository entry -> an open file descriptor, checked against the list"""
    d = ctx.download_dir()
    f = tempfile.TemporaryFile(dir=d)
    try:
        repo.fetch_package(entry['location'], entry, f, ctx.progress)
    except BaseException:
        f.close()
        raise
    return os.dup(f.fileno()), f


# -------------------------------------------------------------------------------------------------------------- install
def run_install(ctx, steps):
    """steps: [('file', fd, man, key, opts) | ('repo', entry, opts)] in the order they have to go in"""
    for st in steps:
        keep = None
        if st[0] == 'file':
            fd, opts = st[1], st[4]
        else:
            fd, keep = fetch_entry(ctx, st[1])
            opts = st[2]
        try:
            ctx.backend.install(fd, opts, ctx.progress)
        finally:
            if st[0] == 'repo':
                os.close(fd)
                keep.close()


def cmd_install(ctx, args):
    env = ctx.env
    files, names = [], []
    for a in args.targets:
        (files if is_file_arg(a) else names).append(a)
    steps = []
    wants = list(names)
    infos = []
    needed_by = {}                                                # a dependency of a file -> the file's package
    try:
        for path in files:
            fd = open_package(path)
            pkg, man, key = store.inspect(env, fd)
            infos.append((fd, man, key))
            store.check_install(env, man, dict(item_opts(args, 'explicit', 'file'), skip_deps=True))
            for dep in man.depends:                               # what is missing is taken from the repositories
                n, op, v = core.parse_dep(dep)
                r = store.load_record(env, n)
                if r is None or not core.dep_ok(op, v, r.version):
                    wants.append(dep)
                    needed_by.setdefault(n, (man.name, dep))
        try:
            planned = repo.plan(env, wants) if wants else []
        except PkgError as e:
            if e.code in ('not-found', 'no-candidate') and e.params.get('name') in needed_by and e.params.get('name') not in names:
                who, dep = needed_by[e.params['name']]
                raise PkgError('missing-dependency', name=who, need=dep)
            raise
    except BaseException:
        for fd, _m, _k in infos:
            os.close(fd)
        raise
    already = [n for n in names if store.load_record(env, n) is not None and not any(e['name'] == n for e, _r in planned)]
    for n in already:
        say(_('%s is installed already.') % n)
    if not planned and not infos:
        return 0
    say(_('To be installed:'))
    for fd, man, key in infos:
        show_manifest(man, key)
    for e, reason in planned:
        say('%s %s (%s), %s - %s' % (e['name'], e['version'], e['repo'], human(e['size']), e['summary']))
    if not ctx.confirm(_('Install it?')):
        say(_('Nothing was changed.'))
        return 1
    for e, reason in planned:
        if e['name'] in [m.name for _fd, m, _k in infos]:
            continue
        steps.append(('repo', e, item_opts(args, 'explicit' if e['name'] in names else 'dependency', 'repo:' + e['repo'])))
    for fd, man, key in infos:
        steps.append(('file', fd, man, key, item_opts(args, 'explicit', 'file')))
    steps.sort(key=lambda s: 1 if s[0] == 'file' else 0)       # what files need comes first
    try:
        run_install(ctx, steps)
    finally:
        for fd, _m, _k in infos:
            os.close(fd)
    return 0


def cmd_upgrade(ctx, args):
    planned = repo.plan(ctx.env, args.names, upgrade=True)
    if not planned:
        say(_('Everything is up to date (as far as the repository lists you fetched say).'))
        return 0
    say(_('To be upgraded or installed:'))
    for e, reason in planned:
        old = store.load_record(ctx.env, e['name'])
        say('%s %s -> %s (%s), %s' % (e['name'], old.version if old else '-', e['version'], e['repo'], human(e['size'])))
    if not ctx.confirm(_('Go on?')):
        say(_('Nothing was changed.'))
        return 1
    run_install(ctx, [('repo', e, item_opts(args, reason, 'repo:' + e['repo'])) for e, reason in planned])
    return 0


def cmd_remove(ctx, args):
    recs = store.installed(ctx.env)
    for n in args.names:
        if n not in recs:
            raise PkgError('not-installed', name=n)
    say(_('To be removed: %s') % ', '.join('%s %s' % (n, recs[n].version) for n in args.names))
    if not ctx.confirm(_('Remove it?')):
        say(_('Nothing was changed.'))
        return 1
    ctx.backend.remove(args.names, ctx.progress)
    return 0


# ------------------------------------------------------------------------------------------------------------ reading
def cmd_list(ctx, args):
    recs = store.installed(ctx.env)
    if args.json:
        say(json.dumps([{'name': r.name, 'version': r.version, 'summary': r.summary, 'reason': r.reason, 'size': r.size,
                         'installed': r.installed} for r in recs.values()]))
        return 0
    if not recs:
        say(_('No packages are installed.'))
        return 0
    width = max(len(n) for n in recs)
    for n, r in recs.items():
        say('%-*s %-12s %s%s' % (width, n, r.version, r.summary, ' ' + _('(needed by another package)') if r.reason == 'dependency' else ''))
    return 0


def cmd_info(ctx, args):
    t = args.target
    if is_file_arg(t):
        fd = open_package(t)
        try:
            pkg, man, key = store.inspect(ctx.env, fd)
        finally:
            os.close(fd)
        if args.json:
            say(json.dumps({'name': man.name, 'version': man.version, 'arch': man.arch, 'summary': man.summary, 'depends': man.depends,
                            'libs': man.libs, 'size': man.total_size, 'files': len(man.files), 'key': key.keyid, 'links': man.links}))
        else:
            show_manifest(man, key)
        return 0
    r = store.load_record(ctx.env, t)
    if r is None:
        entries = repo.candidates(ctx.env).get(t)
        if not entries:
            raise PkgError('not-found', name=t)
        e = repo.newest(entries)
        say('%s %s (%s) - %s' % (e['name'], e['version'], e['repo'], e['summary']))
        say('  ' + _('Not installed. Size of the package: %s') % human(e['size']))
        return 0
    m = r.manifest
    if args.json:
        say(json.dumps({'name': r.name, 'version': r.version, 'summary': r.summary, 'depends': r.depends, 'libs': m.libs, 'size': r.size,
                        'files': r.nfiles, 'key': r.keyid, 'installed': r.installed, 'reason': r.reason, 'source': r.source, 'links': r.links}))
        return 0
    show_manifest(m)
    say('  ' + _('Installed %(when)s, %(why)s.') % {'when': when(r.installed),
                                                    'why': _('as a dependency of another package') if r.reason == 'dependency' else _('because you asked for it')})
    say('  ' + _('Signed by the key %s.') % r.keyid)
    return 0


def cmd_files(ctx, args):
    r = store.load_record(ctx.env, args.name)
    if r is None:
        raise PkgError('not-installed', name=args.name)
    for path, e in sorted(r.manifest.by_path.items()):
        if e['type'] == 'symlink':
            say('/opt/%s/%s -> %s' % (r.name, safe_text(path), safe_text(e['target'])))
        elif e['type'] == 'file':
            say('/opt/%s/%s' % (r.name, safe_text(path)))
    for lk in r.links:
        say('%s -> %s' % (lk['link'], lk['target']))
    return 0


def cmd_owns(ctx, args):
    n = store.owns(ctx.env, args.path)
    if n is None:
        say(_('%s does not belong to any package.') % safe_text(args.path))
        return 1
    say(_('%(path)s belongs to %(name)s.') % {'path': safe_text(args.path), 'name': n})
    return 0


KIND_TEXT = {
    'missing': N_('is missing'),
    'changed': N_('has been changed'),
    'mode': N_('has other permissions than when it was installed'),
    'type': N_('is another kind of file than when it was installed'),
    'extra': N_('is not part of the package'),
    'owner': N_('does not belong to root'),
    'link': N_('the link is missing or is not the one of this package'),
    'unreadable': N_('cannot be read (look again as root)'),
    'journal': N_('an operation was cut short (privos-pkg repair finishes it)'),
    'leftover': N_('left over from an operation that was cut short'),
}


def cmd_verify(ctx, args):
    result = store.verify(ctx.env, args.names or None)
    bad = 0
    if args.json:
        say(json.dumps({n or '(system)': [list(p) for p in probs] for n, probs in result.items()}))
        return 1 if any(result.values()) else 0
    for n, probs in result.items():
        for kind, path, detail in probs:
            bad += 1
            say('%s: %s %s' % (n or _('system'), safe_text(path), _(KIND_TEXT.get(kind, kind))))
    if bad:
        say(_('%d problems. `privos-pkg repair` finishes what was cut short and puts links back; a changed file needs the package again (privos-pkg install --reinstall).') % bad)
        return 1
    say(_('All %d packages are as they were installed.') % (len(result) - 1))
    return 0


def cmd_repair(ctx, args):
    words = {'finished': N_('Finished'), 'removed': N_('Removed'), 'link': N_('Link made again'), 'still-wrong': N_('Still wrong')}
    report = ctx.backend.repair(ctx.progress)
    for what, text in report:
        say('%s: %s' % (_(words.get(what, what)), safe_text(text)))
    if not report:
        say(_('Nothing to repair.'))
    return 1 if any(w == 'still-wrong' for w, _x in report) else 0


def cmd_search(ctx, args):
    found = repo.search(ctx.env, args.words)
    if args.json:
        say(json.dumps(found))
        return 0
    if not found:
        say(_('Nothing found in the repository lists you fetched (privos-pkg repo update).'))
        return 1
    for e in found:
        mark = ' [' + _('installed') + ']' if store.load_record(ctx.env, e['name']) else ''
        say('%s %s (%s) - %s%s' % (e['name'], e['version'], e['repo'], e['summary'], mark))
    return 0


# ---------------------------------------------------------------------------------------------------- repos and keys
def cmd_repo(ctx, args):
    a = args.action
    if a == 'list':
        repos = repo.read_repos(ctx.env)
        if args.json:
            say(json.dumps([{'name': r.name, 'location': r.location, 'serial': (repo.load_index(ctx.env, r.name) or {}).get('serial')}
                            for r in repos]))
            return 0
        if not repos:
            say(_('No repositories. Add one with: privos-pkg repo add NAME /mnt/stick/repo'))
        for r in repos:
            idx = repo.load_index(ctx.env, r.name)
            say('%s %s (%s)' % (r.name, r.location, (_('list %(serial)d, %(n)d packages') % {'serial': idx['serial'], 'n': len(idx['packages'])}) if idx else _('not fetched yet')))
        return 0
    if a == 'add':
        if len(args.rest) != 2:
            raise Quit(_('Usage: privos-pkg repo add NAME LOCATION'), 2)
        ctx.backend.repo_add(args.rest[0], args.rest[1])
        say(_('Added the repository %s. Fetch its list with: privos-pkg repo update') % args.rest[0])
        return 0
    if a == 'remove':
        if len(args.rest) != 1:
            raise Quit(_('Usage: privos-pkg repo remove NAME'), 2)
        ctx.backend.repo_remove(args.rest[0])
        return 0
    if a == 'update':
        repos = [r for r in repo.read_repos(ctx.env) if not args.rest or r.name in args.rest]
        for n in args.rest:
            if not any(r.name == n for r in repos):
                raise PkgError('no-such-repo', name=n)
        if not repos:
            say(_('No repositories. Add one with: privos-pkg repo add NAME /mnt/stick/repo'))
            return 1
        failed = 0
        for r in repos:
            try:
                raw, sig = repo.fetch_list(r.location)
                serial, n = ctx.backend.repo_store(r.name, raw, sig)
                say(_('%(name)s: list %(serial)d, %(n)d packages.') % {'name': r.name, 'serial': serial, 'n': n})
            except PkgError as e:
                failed += 1
                say('%s: %s' % (r.name, message(e)))
        return 1 if failed else 0
    raise Quit(_('Usage: privos-pkg repo list | add NAME LOCATION | remove NAME | update [NAME]'), 2)


def cmd_key(ctx, args):
    a = args.action
    if a == 'list':
        keys = store.key_list(ctx.env)
        if args.json:
            say(json.dumps([{'name': k.name, 'keyid': k.keyid, 'fingerprint': k.fingerprint} for k in keys]))
            return 0
        if not keys:
            say(_('No keys are trusted: no package can be installed. Add your own with: privos-pkg key add FILE.pub'))
        for k in keys:
            say('%s  %s  %s' % (k.name, k.keyid, core.show_fingerprint(k.raw)))
        return 0
    if a == 'add':
        if not args.rest or len(args.rest) > 2:
            raise Quit(_('Usage: privos-pkg key add FILE.pub [NAME]'), 2)
        path = args.rest[0]
        name = args.rest[1] if len(args.rest) == 2 else os.path.basename(path).rsplit('.', 1)[0]
        try:
            with open(path, 'r', encoding='ascii', errors='replace') as f:
                pem = f.read(core.Limits.key_file + 1)
        except OSError as e:
            raise Quit(_('%(path)s cannot be read: %(why)s') % {'path': safe_text(path), 'why': e.strerror})
        raw = core.parse_public_pem(pem)
        say(_('The key "%s" has this fingerprint:') % name)
        say('  ' + core.show_fingerprint(raw))
        say(_('Software signed with this key will be accepted on this computer. Compare the fingerprint with the one the owner of the key gave you.'))
        if not ctx.confirm(_('Trust this key?')):
            say(_('Nothing was changed.'))
            return 1
        ctx.backend.key_add(name, pem)
        say(_('The key "%s" is trusted now.') % name)
        return 0
    if a == 'remove':
        if len(args.rest) != 1:
            raise Quit(_('Usage: privos-pkg key remove NAME'), 2)
        if not ctx.confirm(_('Stop trusting the key "%s"?') % args.rest[0]):
            say(_('Nothing was changed.'))
            return 1
        ctx.backend.key_remove(args.rest[0])
        return 0
    raise Quit(_('Usage: privos-pkg key list | add FILE.pub [NAME] | remove NAME'), 2)


# --------------------------------------------------------------------------------------------------------- packagers
def cmd_make_key(ctx, args):
    try:
        kid = build.make_key(args.path)
    except build.BuildError as e:
        raise Quit(str(e))
    say(_('Made the signing key %(path)s (private: keep it secret and safe) and %(path)s.pub (public: give this one to the computers).') % {'path': args.path})
    say(_('Key id: %s') % kid)
    return 0


def cmd_build(ctx, args):
    info = {}
    if args.info:
        try:
            with open(args.info, encoding='utf-8') as f:
                info = json.load(f)
        except (OSError, ValueError) as e:
            raise Quit(_('%(path)s cannot be read: %(why)s') % {'path': args.info, 'why': str(e)})
    for k in ('name', 'version', 'summary', 'description', 'license', 'homepage', 'arch'):
        if getattr(args, k, None):
            info[k] = getattr(args, k)
    if args.depends:
        info['depends'] = args.depends
    if args.libs:
        info['libs'] = 'auto' if args.libs == ['auto'] else args.libs
    if args.link:
        links = info.get('links', [])
        for spec in args.link:
            if '=' not in spec:
                raise Quit(_('A link looks like /usr/local/bin/hello=bin/hello'), 2)
            link, to = spec.split('=', 1)
            links.append({'link': link, 'to': to})
        info['links'] = links
    try:
        path = build.build_package(args.srcdir, info, args.key, args.out)
    except build.BuildError as e:
        raise Quit(str(e))
    say(_('Made %s') % path)
    return 0


def cmd_index(ctx, args):
    try:
        serial, n = build.build_index(args.repodir, args.key, args.name)
    except build.BuildError as e:
        raise Quit(str(e))
    say(_('Wrote index.json and index.json.sig: list %(serial)d, %(n)d packages.') % {'serial': serial, 'n': n})
    return 0


# --------------------------------------------------------------------------------------------------------------- main
def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--root', default=argparse.SUPPRESS)
    common.add_argument('--yes', '-y', action='store_true', default=argparse.SUPPRESS)
    common.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    p = argparse.ArgumentParser(prog='privos-pkg', add_help=False)
    p.add_argument('--root', default='')
    p.add_argument('--yes', '-y', action='store_true')
    p.add_argument('--json', action='store_true')
    p.add_argument('--help', '-h', action='store_true')
    sub = p.add_subparsers(dest='cmd')
    _add = sub.add_parser

    def add_parser(name):
        return _add(name, parents=[common], add_help=False)
    sub.add_parser = add_parser
    s = sub.add_parser('install')
    s.add_argument('--reinstall', action='store_true')
    s.add_argument('--allow-downgrade', action='store_true')
    s.add_argument('targets', nargs='+')
    s = sub.add_parser('remove')
    s.add_argument('names', nargs='+')
    s = sub.add_parser('upgrade')
    s.add_argument('names', nargs='*')
    sub.add_parser('list')
    s = sub.add_parser('info')
    s.add_argument('target')
    s = sub.add_parser('files')
    s.add_argument('name')
    s = sub.add_parser('owns')
    s.add_argument('path')
    s = sub.add_parser('verify')
    s.add_argument('names', nargs='*')
    sub.add_parser('repair')
    s = sub.add_parser('search')
    s.add_argument('words', nargs='+')
    s = sub.add_parser('repo')
    s.add_argument('action', choices=['list', 'add', 'remove', 'update'])
    s.add_argument('rest', nargs='*')
    s = sub.add_parser('key')
    s.add_argument('action', choices=['list', 'add', 'remove'])
    s.add_argument('rest', nargs='*')
    s = sub.add_parser('make-key')
    s.add_argument('path')
    s = sub.add_parser('build')
    s.add_argument('srcdir')
    s.add_argument('--key', required=True)
    s.add_argument('--out', default='.')
    s.add_argument('--info')
    s.add_argument('--name')
    s.add_argument('--version')
    s.add_argument('--summary')
    s.add_argument('--description')
    s.add_argument('--license')
    s.add_argument('--homepage')
    s.add_argument('--arch')
    s.add_argument('--depends', nargs='*')
    s.add_argument('--libs', nargs='*')
    s.add_argument('--link', action='append')
    s = sub.add_parser('index')
    s.add_argument('repodir')
    s.add_argument('--key', required=True)
    s.add_argument('--name', default='main')
    sub.add_parser('version')
    return p


COMMANDS = {'install': cmd_install, 'remove': cmd_remove, 'upgrade': cmd_upgrade, 'list': cmd_list, 'info': cmd_info, 'files': cmd_files,
            'owns': cmd_owns, 'verify': cmd_verify, 'repair': cmd_repair, 'search': cmd_search, 'repo': cmd_repo, 'key': cmd_key,
            'make-key': cmd_make_key, 'build': cmd_build, 'index': cmd_index}


def usage():
    say(_('privos-pkg: install and remove software'))
    say()
    say('  ' + _('privos-pkg install FILE | NAME ...    install packages (a file, or a name from a repository)'))
    say('  ' + _('privos-pkg remove NAME ...            remove packages'))
    say('  ' + _('privos-pkg upgrade [NAME ...]         newer versions from the repositories'))
    say('  ' + _('privos-pkg list                       what is installed'))
    say('  ' + _('privos-pkg info NAME | FILE           about a package'))
    say('  ' + _('privos-pkg files NAME                 the files of a package'))
    say('  ' + _('privos-pkg owns PATH                  which package a file belongs to'))
    say('  ' + _('privos-pkg verify [NAME ...]          are the files still as installed?'))
    say('  ' + _('privos-pkg repair                     finish what was cut short'))
    say('  ' + _('privos-pkg search WORD ...            look in the repository lists'))
    say('  ' + _('privos-pkg repo list | add | remove | update'))
    say('  ' + _('privos-pkg key list | add | remove    whose signatures are accepted'))
    say('  ' + _('privos-pkg make-key PATH | build DIR --key KEY | index DIR --key KEY    for those who make packages'))
    say()
    say(_('Installing and removing needs the root password (or: su -). The manual is the file PACKAGES.md of the PrivOS documentation.'))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        args = parser().parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if args.help or not args.cmd:
        usage()
        return 0 if args.help or not argv else 2
    if args.cmd == 'version':
        say('privos-pkg ' + VERSION)
        return 0
    ctx = Context(args)
    try:
        try:
            return COMMANDS[args.cmd](ctx, args)
        except OSError as e:                                          # a folder that is not there, no rights, a full disk: in words, not a traceback
            raise PkgError('io', why=(safe_text(e.filename) + ': ' if isinstance(e.filename, str) else '') + (e.strerror or type(e).__name__))
    except PkgError as e:
        if args.json:
            say(json.dumps({'ok': False, 'error': e.code, 'params': e.params, 'message': e.english()}))
        else:
            print('privos-pkg: ' + message(e), file=sys.stderr)
        return 1
    except Quit as e:
        print('privos-pkg: ' + e.text, file=sys.stderr)
        return e.code
    except KeyboardInterrupt:
        print(file=sys.stderr)
        return 130
    finally:
        if isinstance(ctx._backend, ViaHelper):
            ctx._backend.close()
