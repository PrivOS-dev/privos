#!/usr/bin/python3 -I
"""privos gateway-client: talks to the gateway handler (the desktop user's side).

    gateway-client status | circuits | newnym | restart-tor | log | bridges-get | bridges-clear
    gateway-client bridges-set [line ...]       (the lines as arguments, or one per line on stdin)
Prints the handler's JSON answer on one line; exit status 0 if "ok" is true, else 1."""
import json, socket, sys

OPS = ('status', 'circuits', 'newnym', 'restart-tor', 'log', 'bridges-get', 'bridges-set', 'bridges-clear')
USAGE = 'usage: gateway-client ' + ' | '.join(OPS)
argv = sys.argv[1:]
if not argv or argv[0] not in OPS:
    sys.exit(USAGE)
op = argv[0]
req = {'op': op}
if op == 'bridges-set':
    req['lines'] = argv[1:] if len(argv) > 1 else sys.stdin.read().splitlines()
elif len(argv) != 1:
    sys.exit(USAGE)
try:
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(40)
    s.connect('/run/privos/gateway.sock')
    s.sendall((json.dumps(req) + '\n').encode())
    data = b''
    while b'\n' not in data:
        chunk = s.recv(65536)
        if not chunk:
            break
        data += chunk
    line = data.split(b'\n', 1)[0].decode()
    reply = json.loads(line)
except (OSError, ValueError):
    print(json.dumps({'ok': False, 'error': 'no-service'}))
    sys.exit(1)
print(line)
sys.exit(0 if reply.get('ok') else 1)
