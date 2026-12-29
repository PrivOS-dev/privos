#!/usr/bin/python3 -I
"""privos apps handler (runs as root): which process belongs to which app, and what each app may do in the network.
One request per connection on /run/privos/apps.sock; only the group "gatewayctl" (the desktop user) can connect. systemd starts one copy per
connection: fd 0 is the connection. A request is one line:

  start ID                          from privos-run, before it turns into the app: the caller gets a control group (scope) of its own in
                                    privosapps.slice. Answer: "ok tor", "ok vpn", "ok vpn-off", "ok blocked" or "no REASON"
  {"op": "list"}                    what is set, and which apps run
  {"op": "set", "id": "...", "net": "vpn", "password": "<root's>", ["program": "/opt/game/run"]}
  {"op": "set", "id": "...", "net": "tor"}
  {"op": "block", "id": "...", "on": true | false}
  {"op": "watch"}                   the net watcher: a line every two seconds, until the caller goes away (apps_watch.py)

Everything goes through Tor. An app can be set to the VPN instead (that needs root's password, once per app); there is no third way: without a
VPN such an app has no internet. The list is /etc/privos/apps.conf, one app per line:  ID [vpn] [blocked] [program=/path]

How the firewall knows the app: by the control group of the socket (the sets app_vpn and app_blocked in the table inet privos). A process of the
user cannot leave its group. What keeps a program from pretending to be an app that may use the VPN: only the real privos-run is let in
(/proc/PID/exe), the command must be `flatpak run ID` or the program that was noted when root's password was given (it and every folder around it
belong to root; in front of it only what the system's own launcher entry has there), and privos-run then drops everything from the environment that
could load other code. An app may start parts of itself through Flatpak's portal (Spawn), as it likes: the portal looks itself which app it is that
asks. What does not: a Flatpak app is installed in the user's own folder, and so are the settings and add-ons of every app, and
whoever runs as the user can change them there. It would get the VPN's address, never the real one.

vpn-net, which makes the rules, calls `apps-handler elements` (prints the apps of the list that run, for the same step in which the rules are loaded) and
then `apps-handler sync` (the rest)."""
import json, os, pwd, re, secrets, shlex, shutil, socket, struct, subprocess, sys, time

sys.path.insert(0, '/usr/lib/privos')

RUN = '/run/privos'
CONF = '/etc/privos/apps.conf'
STARTER = '/usr/bin/privos-run'
PORTAL = '/usr/libexec/flatpak-portal'
SLICE = 'privosapps.slice'
CGROUP = '/sys/fs/cgroup'
ENTRIES = '/usr/share/applications'
APP_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z')
FLATPAK_ID = re.compile(r'[A-Za-z_][A-Za-z0-9_-]*(\.[A-Za-z_][A-Za-z0-9_-]*){2,}\Z')
SCOPE = re.compile(r'app-(.+)-[0-9a-f]{8}\.scope\Z')
FLATPAK_OPTION = re.compile(r'--(user|file-forwarding|no-a11y-bus|no-documents-portal|(branch|arch|command)=[A-Za-z0-9._/-]{1,80})\Z')


class Refuse(Exception):
    pass


def read(path, default=''):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            return f.read().strip()
    except OSError:
        return default


# ------------------------------------------------------------------------------------------------------- the list
def policy():
    """-> {id: {"vpn": bool, "blocked": bool, "program": path or ""}}"""
    out = {}
    for line in read(CONF).splitlines():
        words = line.split('#', 1)[0].split()
        if words and APP_ID.match(words[0]):
            out[words[0]] = {'vpn': 'vpn' in words[1:], 'blocked': 'blocked' in words[1:],
                             'program': next((w[8:] for w in words[1:] if w.startswith('program=/')), '')}
    return out


def save(p):
    text = ('# What the apps of the desktop may do in the network (Settings > Apps, the net watcher, privos-net). Not listed: through Tor.\n'
            '#   ID vpn        through the VPN instead of Tor; without a VPN it has no internet\n#   ID blocked    no internet\n')
    for app in sorted(p):
        a = p[app]
        words = [w for w, on in (('vpn', a['vpn']), ('blocked', a['blocked'])) if on]
        if words:
            text += ' '.join([app] + words + (['program=' + a['program']] if a['vpn'] and a['program'] else [])) + '\n'
    tmp = CONF + '.new'
    with open(tmp, 'w') as f:
        f.write(text)
        os.fchmod(f.fileno(), 0o644)
        os.fsync(f.fileno())
    os.replace(tmp, CONF)


def word_of(app, p):
    a = p.get(app)
    return 'tor' if not a else 'blocked' if a['blocked'] else 'vpn' if a['vpn'] else 'tor'


def take_apart(argv):
    """a command line -> (what `env` sets in front of the program, [the program, its arguments ...]). privos-box is left out: it only takes rights away"""
    env, argv, boxed = [], list(argv), False
    while argv:
        if argv[0] in ('env', '/usr/bin/env'):
            argv.pop(0)
            while argv and re.match(r'[A-Za-z_][A-Za-z0-9_]*=', argv[0]):
                env.append(argv.pop(0))
        elif argv[0] in ('privos-box', '/usr/bin/privos-box') and '--' in argv and not boxed:
            argv, boxed = argv[argv.index('--') + 1:], True
        else:
            break
    return env, argv


def real_program(word):
    """-> the file behind it, when only root can change it: it, and every folder around it"""
    found = word if '/' in word else shutil.which(word, path='/usr/local/bin:/usr/bin:/usr/sbin')
    if not found or not found.startswith('/') or not os.path.isfile(found) or not os.access(found, os.X_OK):
        raise Refuse('not-installed')
    path = os.path.realpath(found)
    if any(c.isspace() for c in path):
        raise Refuse('unsafe-program')
    p = path
    while True:
        st = os.stat(p)
        if st.st_uid != 0 or st.st_mode & 0o022:
            raise Refuse('unsafe-program')
        if p == '/':
            return path
        p = os.path.dirname(p)


def entry_command(app):
    """the command of a launcher entry that belongs to the system, or None"""
    text = read('%s/%s.desktop' % (ENTRIES, app)).split('\n[')[0]                  # (what follows are other ways to start it)
    if re.search(r'(?mi)^Terminal\s*=\s*true\s*$', text):
        raise Refuse('terminal')                              # (all terminal windows are one program)
    line = re.search(r'(?m)^Exec\s*=(.*)$', text)
    try:
        return shlex.split(line[1]) if line else None
    except ValueError:
        return None


def note_program(app, given):
    """What will be allowed to use the VPN as this app: "" for a Flatpak app, else the program"""
    if given:
        return real_program(given)
    cmd = take_apart(entry_command(app) or [])[1]
    if cmd:
        return real_program(cmd[0])
    if FLATPAK_ID.match(app):
        return ''
    raise Refuse('unknown-app')


def started_by(pid):
    """the program that has started a process (privos-run and the scripts before it take each other's place: it is still the same process)"""
    m = re.search(r'(?m)^PPid:\s*(\d+)$', read('/proc/%d/status' % pid))
    try:
        return os.readlink('/proc/%s/exe' % m[1]) if m else ''
    except OSError:
        return ''


def is_the_app(app, argv, program, portal=False):
    """Is this the command of the app that root's password was given for? portal: Flatpak's portal starts it, a part of the app"""
    if program:
        env, cmd = take_apart(argv)
        try:
            if not cmd or real_program(cmd[0]) != program:
                return False
        except Refuse:
            return False
        try:
            its_env, own = take_apart(entry_command(app) or [])                    # the entry that root installed: not the user's copy of it
            if own and real_program(own[0]) != program:
                own = []
        except Refuse:
            its_env, own = [], []
        if any(w not in its_env for w in env):
            return False                                       # (env LD_PRELOAD=... would load other code into it)
        fixed = own[1:]
        fixed = fixed[:next((i for i, w in enumerate(fixed) if '%' in w), len(fixed))]
        # an entry like "python3 /opt/x/x.py": the program alone says nothing about what it runs, so all the words have to be the same
        return all(w.startswith('-') for w in fixed) or cmd[1:1 + len(fixed)] == fixed
    if len(argv) < 3 or argv[0] not in ('flatpak', '/usr/bin/flatpak', '/usr/lib/privos/bin/flatpak') or argv[1] != 'run':
        return False
    rest = argv[2:]
    while rest and (rest[0].startswith('-') if portal else FLATPAK_OPTION.match(rest[0])):
        rest = rest[1:]
    return bool(rest) and (rest[0].split('/')[0] if portal else rest[0]) == app


# ------------------------------------------------------------------------------------------------------- control groups and the firewall
def scopes(empty=False):
    """-> [(name, app, number)]: every app that runs. The number (it marks the app's connections) is the group's own"""
    out = []
    try:
        names = sorted(os.listdir('%s/%s' % (CGROUP, SLICE)))
    except OSError:
        return out
    for name in names:
        m = SCOPE.match(name)
        if m and (empty or 'populated 1' in read('%s/%s/%s/cgroup.events' % (CGROUP, SLICE, name))):
            try:
                out.append((name, m.group(1), os.stat('%s/%s/%s' % (CGROUP, SLICE, name)).st_ino & 0x3fffffff))
            except OSError:
                pass
    return out


def elements(only=None, listed=False):
    """the members of the sets as nft wants them. only: the group of one app; listed: the apps that are on the list"""
    p = policy()
    vpn, blocked, marks = [], [], []
    for name, app, number in scopes():
        if only and name != only or listed and app not in p:
            continue
        path = '"%s/%s"' % (SLICE, name)
        a = p.get(app)
        if a and a['blocked']:
            blocked.append(path)
        if a and a['vpn']:
            vpn.append(path)
            number |= 0x80000000
        marks.append('%s : 0x%08x' % (path, number))
    return ''.join('add element inet privos %s { %s }\n' % (s, ', '.join(e)) for s, e in (('app_vpn', vpn), ('app_blocked', blocked), ('app_mark', marks)) if e)


def nft(make, tries):
    """loads what make() gives in one step -> did it work? (An app can end between looking and loading, and nft does not take a group that is gone.)"""
    for _ in range(tries):
        r = subprocess.run(['/usr/sbin/nft', '-f', '-'], input=make(), capture_output=True, text=True)
        if r.returncode == 0:
            return True
        time.sleep(0.03)
    nft.error = r.stderr.strip()[:300]
    return False


def sync(only=None):
    """tells the firewall about everything (the list has changed, the rules are new), or about the group of an app that just starts. (The groups
    of apps that have ended stay in the sets until the next time; their numbers are never used again.)"""
    if read(RUN + '/mode') != 'standalone':
        return                                                 # behind a Tor gateway VM: that VM is the only way out, for every app
    flush = 'flush set inet privos app_vpn\nflush set inet privos app_blocked\nflush map inet privos app_mark\n'
    if nft(lambda: elements(only=only) if only else flush + elements(), 20 if only else 5):
        return
    # apps start and end all the time: first the ones on the list, then the others one by one (only the net watcher needs those)
    if only or not nft(lambda: flush + elements(listed=True), 20):
        print('apps-handler: nft: ' + nft.error, file=sys.stderr)
        raise Refuse('firewall')
    listed = policy()
    for name, app, _ in scopes():
        if app not in listed:
            nft(lambda: elements(only=name), 1)


def cgroup_of(pid):
    return read('/proc/%d/cgroup' % pid).rpartition('::')[2]


def make_scope(pid, app):
    unit = 'app-%s-%s.scope' % (app, secrets.token_hex(4))
    r = subprocess.run(['/usr/bin/busctl', 'call', 'org.freedesktop.systemd1', '/org/freedesktop/systemd1', 'org.freedesktop.systemd1.Manager', 'StartTransientUnit',
                        'ssa(sv)a(sa(sv))', unit, 'fail', '5', 'PIDs', 'au', '1', str(pid), 'Slice', 's', SLICE, 'Description', 's', 'PrivOS app: ' + app,
                        'CollectMode', 's', 'inactive-or-failed', 'TimeoutStopUSec', 't', '5000000', '0'], capture_output=True, text=True, timeout=10)
    if r.returncode != 0:
        print('apps-handler: %s: %s' % (unit, r.stderr.strip()), file=sys.stderr)
        raise Refuse('failed')
    for _ in range(200):
        if cgroup_of(pid) == '/%s/%s' % (SLICE, unit):
            return unit
        time.sleep(0.01)
    raise Refuse('failed')


def start(app, pid):
    if not APP_ID.match(app):
        raise Refuse('bad-request')
    p = policy()
    net = word_of(app, p)
    here = SCOPE.match(cgroup_of(pid).rpartition('/')[2])
    if here and here.group(1) != app and word_of(here.group(1), p) == 'blocked':
        return 'ok blocked'                                    # what a blocked app starts stays blocked, whatever it says it is
    if here and here.group(1) == app and net != 'vpn':
        return 'ok ' + net                                     # (a starter that is started by another one)
    if net == 'vpn':
        try:
            exe = os.readlink('/proc/%d/exe' % pid)
            with open('/proc/%d/cmdline' % pid, 'rb') as f:
                argv = f.read().decode(errors='replace').split('\0')[:-1]
        except OSError:
            raise Refuse('failed')
        argv = argv[3:] if argv[2:3] == ['--'] else argv[2:]
        if exe != STARTER or not is_the_app(app, argv, p[app]['program'], started_by(pid) == PORTAL):
            raise Refuse('other-program')
    sync(make_scope(pid, app))
    if net == 'vpn' and read(RUN + '/mode') != 'standalone':
        net = 'tor'
    return 'ok ' + ('vpn-off' if net == 'vpn' and not os.path.exists(RUN + '/vpn') else net)


# ------------------------------------------------------------------------------------------------------- requests of Settings and privos-net
def handle(req, conn):
    op, app = req.get('op'), req.get('id')
    if op == 'list':
        running = {}
        for _, a, _ in scopes():
            running[a] = running.get(a, 0) + 1
        return {'ok': True, 'mode': read(RUN + '/mode'), 'vpn': os.path.exists(RUN + '/vpn'), 'running': running,
                'apps': {a: {'net': 'vpn' if v['vpn'] else 'tor', 'blocked': v['blocked']} for a, v in policy().items()}}
    if op == 'watch':
        import apps_watch
        apps_watch.run(conn, sys.modules[__name__])
        return None
    if op not in ('set', 'block') or not isinstance(app, str) or not APP_ID.match(app):
        raise Refuse('bad-request')
    p = policy()
    a = p.setdefault(app, {'vpn': False, 'blocked': False, 'program': ''})
    if op == 'block':
        if not isinstance(req.get('on'), bool):
            raise Refuse('bad-request')
        a['blocked'] = req['on']
    elif req.get('net') == 'tor':
        a.update(vpn=False, program='')
    elif req.get('net') == 'vpn':
        if read(RUN + '/mode') != 'standalone':
            raise Refuse('gateway')
        given = req.get('program') or ''
        if not isinstance(given, str) or len(given) > 300:
            raise Refuse('bad-request')
        program = note_program(app, given)
        import rootpw
        try:
            rootpw.check(req.get('password'))
        except rootpw.Wrong as e:
            raise Refuse(str(e))
        a.update(vpn=True, program=program)
    else:
        raise Refuse('bad-request')
    save(p)
    sync()                                                     # (also for the apps that run already)
    return {'ok': True}


def main():
    if sys.argv[1:] == ['elements']:
        sys.stdout.write(elements(listed=True))
        return
    if sys.argv[1:] == ['sync']:
        sync()
        return
    conn = socket.fromfd(0, socket.AF_UNIX, socket.SOCK_STREAM)
    conn.settimeout(5)
    plain = False
    try:
        pid, uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i')))
        try:
            allowed = uid == 0 or uid == pwd.getpwnam('user').pw_uid
        except KeyError:
            allowed = False
        data = b''
        while b'\n' not in data and len(data) < 8192:
            chunk = conn.recv(4096)
            if not chunk:
                break
            data += chunk
        line = data.split(b'\n', 1)[0].decode(errors='replace')
        plain = line.startswith('start ')
        if not allowed:
            raise Refuse('forbidden')
        if plain:
            reply = start(line[6:], pid)
        else:
            try:
                req = json.loads(line)
                if not isinstance(req, dict):
                    raise ValueError
            except ValueError:
                raise Refuse('bad-request')
            reply = handle(req, conn)
    except Refuse as e:
        reply = 'no %s' % e if plain else {'ok': False, 'error': str(e)}
    except Exception as e:                                     # never leave the caller waiting
        print('apps-handler: %r' % e, file=sys.stderr)
        reply = 'no failed' if plain else {'ok': False, 'error': 'failed'}
    if reply is not None:
        try:
            conn.sendall(((reply if plain else json.dumps(reply)) + '\n').encode())
        except OSError:
            pass


if __name__ == '__main__':
    main()
