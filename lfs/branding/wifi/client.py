#!/usr/bin/python3 -I
"""privos-wifi - Wi-Fi from the command line (the desktop's Settings > Network and Tor does the same).

    privos-wifi status                      is Wi-Fi on, which network, how strong
    privos-wifi list                        the networks in range (strongest first); * = connected, + = saved
    privos-wifi scan                        look for networks again (then wait a few seconds for `list`)
    privos-wifi connect NAME [--hidden]     connect; a new network asks for its password (nothing is shown while you type it,
                                            nothing goes onto a command line)
    privos-wifi disconnect
    privos-wifi saved                       the saved networks
    privos-wifi forget NAME                 remove a saved network and its password
    privos-wifi on | off                    switch Wi-Fi on or off
    privos-wifi raw                         (for programs) one JSON request on standard input, the JSON answer on standard output

Add --json to any command for the raw answer of the handler (what the desktop reads). With --json, `connect` reads the password from
the first line of standard input (empty line or nothing: use the saved one). Needs the group "wifictl" (the desktop user is in it)."""
import getpass, json, socket, sys

SOCK = '/run/privos/wifi.sock'


def ask(req, timeout=60):
    try:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(timeout)
        s.connect(SOCK)
        s.sendall((json.dumps(req) + '\n').encode('utf-8'))
        data = b''
        while b'\n' not in data:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        return json.loads(data.split(b'\n', 1)[0].decode('utf-8'))
    except (OSError, ValueError):
        return {'ok': False, 'error': 'no-service', 'message': 'The Wi-Fi helper does not answer (are you in the group wifictl?).'}


def bars(signal):
    n = 0 if signal is None else min(4, 1 + signal // 26)
    return '#' * n + '.' * (4 - n)


def main():
    args = [a for a in sys.argv[1:] if a != '--json']
    as_json = '--json' in sys.argv[1:]
    if not args:
        print(__doc__)
        return 2
    cmd, rest = args[0], args[1:]
    if cmd == 'raw' and not rest:
        try:
            req = json.loads(sys.stdin.readline())
            if not isinstance(req, dict):
                raise ValueError
        except ValueError:
            print(json.dumps({'ok': False, 'error': 'bad-request', 'message': 'Unreadable request.'}))
            return 1
        reply = ask(req, 90)
        print(json.dumps(reply))
        return 0 if reply.get('ok') else 1
    if cmd in ('status', 'list', 'scan', 'saved', 'disconnect') and not rest:
        req = {'op': {'list': 'networks', 'saved': 'known'}.get(cmd, cmd)}
    elif cmd in ('on', 'off') and not rest:
        req = {'op': 'radio', 'on': cmd == 'on'}
    elif cmd == 'forget' and len(rest) == 1:
        req = {'op': 'forget', 'ssid': rest[0]}
    elif cmd == 'connect' and rest and rest[0] != '--hidden' and rest[1:] in ([], ['--hidden']):
        req = {'op': 'connect', 'ssid': rest[0], 'hidden': rest[1:] == ['--hidden']}
        if as_json:
            line = '' if sys.stdin.isatty() else sys.stdin.readline().rstrip('\n')
            if line:
                req['passphrase'] = line
        else:
            first = ask({'op': 'networks'})
            known = any(n['ssid'] == rest[0] and (n['known'] or n['security'] == 'open') for n in first.get('networks', []))
            if not known:
                try:
                    pw = getpass.getpass('Password for %s: ' % rest[0])
                except (EOFError, KeyboardInterrupt):
                    return 130
                if pw:
                    req['passphrase'] = pw
    else:
        print(__doc__)
        return 2
    reply = ask(req, 90 if cmd == 'connect' else 30)
    if as_json:
        print(json.dumps(reply))
        return 0 if reply.get('ok') else 1
    if not reply.get('ok'):
        print('privos-wifi: ' + reply.get('message', reply.get('error', 'failed')), file=sys.stderr)
        return 1
    if cmd == 'status':
        if not reply.get('present'):
            print('No Wi-Fi device.')
        elif reply.get('rfkill') == 'hard':
            print('Wi-Fi is switched off by a switch on the computer.')
        elif not reply.get('powered'):
            print('Wi-Fi is off.')
        elif reply.get('ssid'):
            print('Connected to %s  %s  (%s)' % (reply['ssid'], bars(reply.get('signal')), reply.get('device')))
        else:
            print('Not connected (%s).' % reply.get('state'))
    elif cmd == 'list':
        for n in reply['networks']:
            print('%s%s %s  %-8s %s' % ('*' if n['connected'] else ' ', '+' if n['known'] else ' ', bars(n['signal']), n['security'], n['ssid']))
        if not reply['networks']:
            print('No networks found (try `privos-wifi scan` and wait a few seconds).')
    elif cmd == 'saved':
        for n in reply['known']:
            print('%-8s %s' % (n['security'], n['ssid']))
    elif cmd == 'connect':
        print('Connected.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
