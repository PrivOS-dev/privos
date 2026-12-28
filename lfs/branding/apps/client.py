#!/usr/bin/python3 -I
"""privos-net - what the apps of the desktop may do in the network. Everything goes through Tor; an app can use the VPN instead.

    privos-net                         the apps with a rule, and the ones that run
    privos-net vpn APP [PROGRAM]       this app uses the VPN instead of Tor (asks for root's password). Without a VPN it has no internet
    privos-net tor APP                 back to Tor
    privos-net block APP | allow APP   no internet for this app | the way it was
    privos-net watch                   who talks to whom right now, and how much (Ctrl+C ends it; nothing is recorded)
    ... --json                         answers as lines of JSON; root's password is read from the standard input

APP is the name of its launcher entry (com.discordapp.Discord, zen); it can be shortened if only one fits (discord). A rule works at once, also for
an app that runs. PROGRAM: the full path, for something without a launcher entry; start it with: privos-run APP PROGRAM"""
import getpass, glob, json, os, re, socket, subprocess, sys

SOCKET = os.environ.get('PRIVOS_APPS_SOCKET') or '/run/privos/apps.sock'
def N_(text):
    """marks a text for the catalogue (branding/i18n/de.po); tr() looks it up later"""
    return text


WORDS = {
    'no-service': N_('the service for apps does not answer'), 'forbidden': N_('this user may not do that'),
    'gateway': N_('behind a Tor gateway VM everything goes through that VM'), 'bad-password': N_("that is not root's password"),
    'locked': N_('too many wrong passwords: wait a minute'), 'no-root-password': N_('root has no password yet'),
    'bad-request': N_('that is not the name of an app'), 'unknown-app': N_('there is no app with this name'), 'not-installed': N_('the program is not installed'),
    'unsafe-program': N_('the program can be changed by other users than root: it may not use the VPN'),
    'terminal': N_('programs for the terminal always go through Tor'), 'firewall': N_('the firewall did not take the rule'),
    'failed': N_('it did not work (journalctl -u "privos-apps@*" says why)'), 'which': N_('more than one app fits'),
}
# what privos-run says in a notification: title, text
STOPPED = N_('%s did not start')
SAY = {
    'no-service': (STOPPED, N_('The service for apps does not answer, and this app has a rule. Restart the computer.')),
    'vpn-off': (N_('%s has no internet'), N_('It is set to use the VPN, and no VPN is on (Settings > VPN).')),
    'other-program': (STOPPED, N_('Its program is not the one that was allowed to use the VPN. Choose Tor for it in Settings > Apps, then the VPN again.')),
    'not-found': (STOPPED, N_('Its program was not found.')),
    'firewall': (STOPPED, N_('The firewall did not take its rule.')),
    'failed': (STOPPED, N_('Something went wrong: journalctl -u "privos-apps@*" says what.')),
}


class Stop(Exception):
    pass


def tr(s):
    """in the language of the desktop"""
    try:
        import gettext
        return gettext.translation('privos', '/usr/share/locale').gettext(s)
    except (ImportError, OSError):
        return s


def connect():
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(60)
    try:
        s.connect(SOCKET)
    except OSError:
        raise Stop('no-service')
    return s


def ask(req):
    try:
        with connect() as s:
            s.sendall((json.dumps(req) + '\n').encode())
            r = json.loads(s.makefile().readline())
    except (OSError, ValueError):
        raise Stop('no-service')
    if not r.get('ok'):
        raise Stop(r.get('error') or 'failed')
    return r


def entries():
    """-> {id: name} of the launcher entries"""
    out = {}
    lang = (os.environ.get('LANG') or '')[:2]
    dirs = [os.path.join(d, 'applications') for d in (os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share').split(':')]
    for d in reversed(dirs + [os.path.expanduser('~/.local/share/flatpak/exports/share/applications')]):
        for f in glob.glob(d + '/*.desktop'):
            try:
                text = open(f, encoding='utf-8').read().split('\n[')[0]
            except (OSError, UnicodeDecodeError):
                continue
            names = dict(re.findall(r'^Name(\[%s\])?=(.*)$' % re.escape(lang), text, re.M))
            if names:
                out[os.path.basename(f)[:-8]] = names.get('[%s]' % lang) or names.get('') or ''
    return out


def app(word, known):
    if word in known or word in ENTRIES:
        return word
    fit = [i for i in set(ENTRIES) | set(known) if word.lower() in i.lower() or word.lower() in ENTRIES.get(i, '').lower()]
    if len(fit) == 1:
        return fit[0]
    raise Stop('which' if fit else 'unknown-app')


def size(n):
    for unit in ('B', 'KB', 'MB'):
        if n < 1000:
            return '%d %s' % (n, unit) if unit == 'B' or n >= 100 else '%.1f %s' % (n, unit)
        n /= 1000
    return '%.1f GB' % n


def show(r):
    if not r['apps'] and not r['running']:
        return tr('No app has a rule and none runs: everything goes through Tor.')
    lines = []
    for i in sorted(set(r['apps']) | set(r['running']), key=lambda i: (ENTRIES.get(i) or i).lower()):
        a = r['apps'].get(i, {'net': 'tor', 'blocked': False})
        way = tr('no internet') if a['blocked'] else 'VPN' if a['net'] == 'vpn' else 'Tor'
        lines.append('%-24.24s %-12s %-9s %s' % (ENTRIES.get(i) or i, way, tr('runs') if i in r['running'] else '', i))
    return '\n'.join(lines + ([] if r['vpn'] or not any(a['net'] == 'vpn' for a in r['apps'].values()) else ['', tr('No VPN is on: apps that use it have no internet.')]))


def watch(as_json):
    with connect() as s:
        s.sendall(b'{"op": "watch"}\n')
        for line in s.makefile():
            if as_json:
                sys.stdout.write(line)
                sys.stdout.flush()
                continue
            r = json.loads(line)
            if not r.get('ok'):
                raise Stop(r.get('error') or 'failed')
            out = []
            for a in r['apps']:
                if a['running'] or a['servers']:
                    way = tr('no internet') if a['blocked'] else 'VPN' if a['net'] == 'vpn' else 'Tor'
                    out.append('\033[1m%-30.30s\033[0m %-12s %s %9s/s  %s %9s/s' % (ENTRIES.get(a['id']) or a['id'] or tr('the desktop itself'), way, '↓', size(a['down_rate']), '↑', size(a['up_rate'])))
                    out += ['    %-44.44s %10s ↓ %10s ↑%s' % ('%s:%d' % (v['name'] or v['ip'] or '?', v['port']), size(v['down']), size(v['up']), '' if v['live'] else '  ' + tr('ended')) for v in a['servers'][:8]]
            print('\033[H\033[J' + '\n'.join(out or [tr('Nobody talks to anybody.')]), flush=True)


def say(what, i):
    title, text = SAY.get(what) or SAY['failed']
    name = ENTRIES.get(i) or i
    subprocess.run(['busctl', '--user', 'call', 'org.freedesktop.Notifications', '/org/freedesktop/Notifications', 'org.freedesktop.Notifications', 'Notify', 'susssasa{sv}i',
                    'PrivOS', '0', 'dialog-warning', tr(title) % name, tr(text), '0', '0', '8000'], capture_output=True)


def main(argv):
    as_json = '--json' in argv
    args = [a for a in argv if a != '--json']
    op = args[0] if args else 'list'
    if op in ('-h', '--help', 'help') or op not in ('list', 'vpn', 'tor', 'block', 'allow', 'watch', 'say') or len(args) != {'list': 1, 'watch': 1, 'say': 3}.get(op, 2) + (op == 'vpn' and len(args) == 3) + (not args and -1):
        print(__doc__)
        return 0 if op in ('-h', '--help', 'help') else 1
    if op == 'say':
        say(args[1], args[2])
        return 0
    try:
        if op == 'watch':
            watch(as_json)
            return 0
        if op == 'list':
            r = ask({'op': 'list'})
            text = show(r)
        else:
            i = args[1] if as_json or len(args) == 3 else app(args[1], ask({'op': 'list'})['apps'])
            if op == 'vpn':
                pw = sys.stdin.readline().rstrip('\n') if as_json or not sys.stdin.isatty() else getpass.getpass(tr("root's password") + ': ')
                r = ask({'op': 'set', 'id': i, 'net': 'vpn', 'password': pw, **({'program': args[2]} if len(args) == 3 else {})})
            elif op == 'tor':
                r = ask({'op': 'set', 'id': i, 'net': 'tor'})
            else:
                r = ask({'op': 'block', 'id': i, 'on': op == 'block'})
            text = show(ask({'op': 'list'}))
    except Stop as e:
        r = {'ok': False, 'error': str(e)}
        text = 'privos-net: ' + tr(WORDS.get(str(e), str(e)))
    except (KeyboardInterrupt, BrokenPipeError):
        return 130
    print(json.dumps(r) if as_json else text)
    return 0 if r.get('ok') else 1


ENTRIES = {}
if __name__ == '__main__':
    ENTRIES = entries()
    sys.exit(main(sys.argv[1:]))
