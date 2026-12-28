#!/usr/bin/python3 -I
"""privos-vpn - a WireGuard VPN in front of Tor: the network then sees a VPN instead of Tor, the VPN sees Tor but not what you do.

    privos-vpn                         what is set, and whether the tunnel is alive
    privos-vpn mullvad [PLACE] [...]   set up Mullvad: asks for the account number, makes a key, registers it (through Tor)
    privos-vpn places                  the places Mullvad has servers in
    privos-vpn server PLACE [...]      another server ("Sweden", "Malmö", the name of a server, or "any")
    privos-vpn import FILE.conf        a WireGuard file of any provider
    privos-vpn on | off                switch it (the settings stay)
    privos-vpn forget                  delete the settings and the key
    ... --json                         answers as one line of JSON; the secrets are read from the standard input, one per line:
                                       the account number (only for mullvad), then root's password

For "mullvad" and "server"; what is not given stays as it is:
    --entry PLACE | no                 two servers in a row (multihop): the first one is in this place
    --port NUMBER | auto               the port of the server, for a network that blocks the usual one (not with two servers)
    --block LIST | none                what the name server of Mullvad does not answer for: ads,trackers,malware,adult,gambling,social
                                       (for apps that use the VPN; the others ask Tor for names)
    --own                              only servers that belong to Mullvad; the others are rented
    --keep                             stay with the server of now if it fits

Everything that changes something asks for root's password. Nothing here needs root: the root side is /usr/lib/privos/vpn-handler.
The account number is used once and not stored. Mullvad is asked through Tor, so the first set-up needs a connection to Tor."""
import configparser, getpass, ipaddress, json, os, random, re, socket, ssl, sys, time, urllib.error, urllib.request

API = 'https://api.mullvad.net'
RELAYS = '/public/relays/wireguard/v2'
HOPS = '/www/relays/wireguard/'                # the list of the website: only it has the ports for two servers in a row
PLAIN_DNS = '10.64.0.1'                        # Mullvad's name server in the tunnel. One that blocks: 100.64.0.N, N is the sum of
BLOCKS = {'ads': 1, 'trackers': 2, 'malware': 4, 'adult': 8, 'gambling': 16, 'social': 32}
USUAL_PORT = 51820
CACHE = os.path.join(os.environ.get('XDG_CACHE_HOME') or os.path.expanduser('~/.cache'), 'privos', 'mullvad-relays.json')
WORDS = {
    'no-service': 'the VPN service does not answer', 'gateway': 'behind a gateway VM the VPN belongs into that VM', 'forbidden': 'this user may not do that',
    'bad-password': "that is not root's password", 'locked': 'too many wrong passwords: wait a minute', 'no-root-password': 'root has no password yet',
    'not-set': 'no VPN is set up', 'bad-endpoint': 'the address of the server is not valid', 'bad-address': 'the address of the tunnel is not valid',
    'bad-dns': 'the address of the DNS server is not valid', 'bad-key': 'a key is not valid', 'bad-port': 'the port is not valid', 'bad-name': 'the name is not valid',
    'failed': 'it did not work (journalctl -u "privos-vpn@*" says why)', 'no-net': 'Mullvad could not be reached through Tor', 'account': 'Mullvad does not know this account number',
    'devices': 'this Mullvad account already has five devices: remove one on mullvad.net', 'answer': 'Mullvad gave an answer this program does not understand',
    'no-place': 'there is no server in that place', 'no-file': 'the file cannot be read', 'not-wireguard': 'this is not a WireGuard file with one server',
    'split': 'this VPN does not carry everything (AllowedIPs has no 0.0.0.0/0)', 'no-host': 'the name of the server cannot be found', 'number': 'an account number has 16 digits',
    'no-entry': 'there is no other server in the place for the first one', 'port-range': 'Mullvad does not use this port', 'no-block': 'there is no such list to block: ' + ', '.join(BLOCKS),
    'not-mullvad': 'this VPN is not from Mullvad', 'no-time': 'this Mullvad account has no time left',
}


class Stop(Exception):
    """a reason from WORDS"""


def ask(req):
    """one request to the root side"""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(150)
            s.connect(os.environ.get('PRIVOS_VPN_SOCKET') or '/run/privos/vpn.sock')
            s.sendall((json.dumps(req) + '\n').encode())
            data = b''
            while b'\n' not in data:
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
        r = json.loads(data)
    except (OSError, ValueError):
        raise Stop('no-service')
    if not r.get('ok'):
        raise Stop(r.get('error') or 'failed')
    return r


# ------------------------------------------------------------------------------------------------------- Mullvad
def http(path, body=None, token=None):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': 'curl/8'})
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    try:
        with urllib.request.urlopen(req, timeout=60, context=ssl.create_default_context()) as r:
            return json.loads(r.read(8 << 20))
    except urllib.error.HTTPError as e:
        try:
            o = json.loads(e.read(65536))
            code = str(o.get('code') or o.get('type') or '')
        except (ValueError, AttributeError):
            code = ''
        if 'ACCOUNT' in code or (e.code in (400, 401) and path.endswith('/token')):
            raise Stop('account')
        if 'DEVICE' in code:
            raise Stop('devices')
        raise Stop('answer' if e.code < 500 else 'no-net')
    except (OSError, urllib.error.URLError):
        raise Stop('no-net')
    except ValueError:
        raise Stop('answer')


def read_relays(o):
    """the list of servers -> [{"name", "country", "city", "ip", "peer", "own": it belongs to Mullvad, "hop": its port as the second one of two, or 0}]"""
    out = []
    try:
        places = o['locations']
        hops = o.get('hops') or {}
        for r in o['wireguard']['relays']:
            if not r.get('active', True):
                continue
            where = places.get(r.get('location')) or {}
            ip = str(ipaddress.IPv4Address(r['ipv4_addr_in']))
            if re.fullmatch(r'[a-z0-9-]{1,60}', r['hostname']) and re.fullmatch(r'[A-Za-z0-9+/]{43}=', r['public_key']) and where.get('country'):
                out.append({'name': r['hostname'], 'country': str(where['country'])[:40], 'city': str(where.get('city') or '')[:40], 'ip': ip, 'peer': r['public_key'],
                            'weight': max(1, int(r.get('weight') or 1)), 'own': r.get('owned') is True, 'hop': hops.get(r['hostname'], 0)})
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Stop('answer')
    if not out:
        raise Stop('answer')
    return out


def read_hops(o):
    """the list of the website -> {name of a server: its port as the second one of two}"""
    try:
        return {r['hostname']: r['multihop_port'] for r in o if type(r.get('multihop_port')) is int and 0 < r['multihop_port'] < 65536}
    except (KeyError, TypeError, AttributeError):
        raise Stop('answer')


def lists(hops=False, cached=False):
    """what Mullvad says about its servers; asked for once a day. `hops`: it has to say which of them can be the second one of two; `cached`: what is there, however old"""
    try:
        old = time.time() - os.stat(CACHE).st_mtime
        with open(CACHE) as f:
            o = json.load(f)
        read_relays(o)
        if cached or (0 <= old < 86400 and (o['hops'] or not hops)):
            return o
    except (OSError, ValueError, KeyError, TypeError, Stop):
        pass
    if cached:
        raise Stop('no-net')
    o = http(RELAYS)
    read_relays(o)
    o = {'locations': o['locations'], 'wireguard': {'relays': o['wireguard']['relays'], 'port_ranges': o['wireguard'].get('port_ranges')}, 'hops': {}}
    try:
        o['hops'] = read_hops(http(HOPS))
    except Stop:
        if hops:
            raise                                            # (without two servers in a row everything else still works)
    try:
        os.makedirs(os.path.dirname(CACHE), mode=0o700, exist_ok=True)
        with open(CACHE + '.new', 'w') as f:
            json.dump(o, f)
        os.replace(CACHE + '.new', CACHE)
    except OSError:
        pass
    return o


def relays(hops=False):
    return read_relays(lists(hops))


def ports(o):
    """the ports every server listens on -> [[first, last], ...]"""
    try:
        out = [[a, b] for a, b in o['wireguard']['port_ranges'] if type(a) is int and type(b) is int and 0 < a <= b < 65536]
    except (KeyError, TypeError, ValueError):
        out = []
    return out or [[USUAL_PORT, USUAL_PORT]]


def place_of(r):
    return ', '.join(w for w in (r['city'], r['country']) if w)


def places(rel):
    n = {}
    for r in rel:
        k = (r['country'], r['city'])
        n[k] = n.get(k, 0) + 1
    return [{'country': c, 'city': t, 'servers': n[(c, t)]} for c, t in sorted(n)]


def pick(rel, want, own=False, hop=False, but='', keep=''):
    """a server for "Sweden", "Malmö", "Malmö, Sweden" or "se-mma-wg-001"; for "any" or nothing: one of all. own: it belongs to Mullvad, hop: it can be the
    second one of two, but: not this one, keep: this one if it fits"""
    w = (want or '').strip().casefold()
    fit = [r for r in rel if (w in ('', 'any') or w in (r['name'], r['country'].casefold(), r['city'].casefold(), place_of(r).casefold()))
           and (r['own'] or not own) and (r['hop'] or not hop) and r['name'] != but]
    if not fit:
        raise Stop('no-place')
    return next((r for r in fit if r['name'] == keep), None) or random.SystemRandom().choices(fit, [x['weight'] for x in fit])[0]


def route(want, entry='', port=0, own=False, keep=('', '')):
    """the server(s) -> what the root side wants to know. Two in a row: the packets go to the first one, at a port that belongs to the second one, whose key they have:
    the first one passes them on and cannot open them"""
    o = lists(hops=bool(entry))
    rel = read_relays(o)
    last = pick(rel, want, own, hop=bool(entry), keep=keep[0])
    out = {'name': last['name'], 'place': place_of(last)[:60], 'peer': last['peer']}
    if entry:
        try:
            first = pick(rel, entry, own, but=last['name'], keep=keep[1])
        except Stop:
            raise Stop('no-entry')
        return dict(out, endpoint=first['ip'], port=last['hop'], entry=first['name'], entry_place=place_of(first)[:60])
    port = port or USUAL_PORT
    if not any(a <= port <= b for a, b in ports(o)):
        raise Stop('port-range')
    return dict(out, endpoint=last['ip'], port=port)


def dns_of(words):
    """what to block -> the address of the name server that does it"""
    if not set(words) <= set(BLOCKS):
        raise Stop('no-block')
    n = sum(BLOCKS[w] for w in set(words))
    return '100.64.0.%d' % n if n else PLAIN_DNS


def blocks(dns):
    """... and back; None: this is no name server of Mullvad"""
    if dns == PLAIN_DNS:
        return []
    m = re.fullmatch(r'100\.64\.0\.(\d{1,2})', dns or '')
    return [w for w, bit in BLOCKS.items() if int(m[1]) & bit] if m and 0 < int(m[1]) < 64 else None


def mullvad(account, password, want, entry='', port=0, block=(), own=False):
    number = re.sub(r'[\s-]', '', account)
    if not re.fullmatch(r'\d{16}', number):
        raise Stop('number')
    dns = dns_of(block)
    where = route(want, entry, port, own)
    token = http('/auth/v1/token', {'account_number': number}).get('access_token')
    if not isinstance(token, str) or not token:
        raise Stop('answer')
    until = paid_until(token)
    if until and until < time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime()):
        raise Stop('no-time')
    d = http('/accounts/v1/devices', {'pubkey': ask({'op': 'key'})['public'], 'hijack_dns': False}, token)
    try:
        address = str(ipaddress.IPv4Interface(d['ipv4_address']).ip)
    except (KeyError, ValueError, TypeError):
        raise Stop('answer')
    return ask({'op': 'set', 'password': password, **where, 'address': address, 'dns': dns, 'until': until[:10]})


def paid_until(token):
    """-> "2027-01-31T..." (UTC), or "" when Mullvad does not say it in a way this program understands"""
    try:
        t = http('/accounts/v1/accounts/me', token=token).get('expiry')
        return t if re.match(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', t) else ''
    except (Stop, TypeError, AttributeError):
        return ''


# ------------------------------------------------------------------------------------------------------- a WireGuard file
def wireguard_file(text, name):
    """the text of a .conf -> what the root side wants to know"""
    if len(text) > 20000 or len(re.findall(r'(?im)^\s*\[peer\]', text)) != 1:
        raise Stop('not-wireguard')
    c = configparser.ConfigParser(strict=False, interpolation=None, comment_prefixes=('#', ';'), inline_comment_prefixes=('#',))
    try:
        c.read_string(text)
        i, p = c['Interface'], c['Peer']
        host, port = p['Endpoint'].rsplit(':', 1)
        req = {'key': i['PrivateKey'].strip(), 'peer': p['PublicKey'].strip(), 'port': int(port)}
        four = [a.split('/')[0].strip() for a in i['Address'].split(',') if '.' in a]
        dns = [a.strip() for a in i.get('DNS', '').split(',') if re.fullmatch(r'\s*[0-9.]+\s*', a)]
        allowed = [a.strip() for a in p.get('AllowedIPs', '').split(',')]
    except (configparser.Error, KeyError, ValueError):
        raise Stop('not-wireguard')
    if not four:
        raise Stop('bad-address')
    if '0.0.0.0/0' not in allowed:
        raise Stop('split')
    host = host.strip().strip('[]')
    try:
        ip = str(ipaddress.IPv4Address(host))
    except ValueError:
        try:                                                 # a name: it is looked up now, through Tor, and stays this address
            ip = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_DGRAM)[0][4][0]
        except (OSError, UnicodeError):
            raise Stop('no-host')
    req.update(name=re.sub(r'[^A-Za-z0-9._ -]', '-', name).strip()[:60] or 'VPN', place='', endpoint=ip, address=four[0])
    if dns:
        req['dns'] = dns[0]
    if p.get('PresharedKey', '').strip():
        req['psk'] = p['PresharedKey'].strip()
    return req


def import_file(path):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            text = f.read(20001)
    except OSError:
        raise Stop('no-file')
    return wireguard_file(text, os.path.splitext(os.path.basename(path))[0])


# ------------------------------------------------------------------------------------------------------- the command
def show(s):
    if s['mode'] == 'gateway':
        return 'This computer sits behind a Tor gateway VM: a VPN belongs into that VM.'
    if not s['set']:
        return 'No VPN is set up. `privos-vpn mullvad` or `privos-vpn import FILE.conf` does that.'
    where = s['name'] + (' in ' + s['place'] if s['place'] else '')
    if s.get('entry'):
        where += ', by way of %s in %s' % (s['entry'], s['entry_place'])
    if blocks(s['dns']):
        where += ', its name server blocks ' + ', '.join(blocks(s['dns']))
    if not s['on']:
        return 'The VPN is off (%s). Tor connects directly.' % where
    if not s['handshake']:
        return 'The VPN is on (%s), but the server has not answered yet. Until it does, nothing gets out.' % where
    age = max(0, s['now'] - s['handshake'])
    return 'The VPN is on: %s. Last sign of life %d seconds ago, %.1f MB in, %.1f MB out.%s' % (
        where, age, s['rx'] / 1e6, s['tx'] / 1e6, ' That is long: the connection may be gone.' if age > 200 else '')


def options(argv):
    """the words and the options behind "mullvad" and "server" -> (words, {option: value}), or None"""
    words, opt, i = [], {}, 0
    while i < len(argv):
        a, i = argv[i], i + 1
        if a in ('--own', '--keep', '--cached'):
            opt[a[2:]] = True
        elif a in ('--entry', '--port', '--block') and i < len(argv):
            v, i = argv[i], i + 1
            if a == '--port':
                if v != 'auto' and not re.fullmatch(r'[1-9]\d{0,4}', v):
                    return None
                v = 0 if v == 'auto' else int(v)
            elif a == '--block':
                v = [] if v == 'none' else [w.strip().lower() for w in v.split(',')]
            elif v in ('no', ''):
                v = ''
            opt[a[2:]] = v
        elif a.startswith('--'):
            return None
        else:
            words.append(a)
    return words, opt


def another(want, opt):
    """another server of the Mullvad that is set up -> the request; what is not said in the options stays"""
    now = ask({'op': 'status'})
    have = blocks(now['dns'])
    if not now['set']:
        raise Stop('not-set')
    if have is None:
        raise Stop('not-mullvad')
    entry = opt.get('entry', now.get('entry') or '')
    port = opt.get('port', 0 if now.get('entry') else now['port'])
    return {'op': 'server', 'dns': dns_of(opt.get('block', have)),
            **route(want, entry, port, opt.get('own', False), keep=(now['name'] if opt.get('keep') else '', now.get('entry') if opt.get('keep') or 'entry' not in opt else ''))}


def main(argv):
    if argv and argv[0] in ('-h', '--help', 'help'):
        print(__doc__)
        return 0
    as_json = '--json' in argv
    args, opt = options([a for a in argv if a != '--json']) or (['?'], {})
    op = args[0] if args else 'status'
    words = {'status': (1,), 'mullvad': (1, 2), 'places': (1,), 'server': (2,), 'import': (2,), 'on': (1,), 'off': (1,), 'forget': (1,)}
    known = {'mullvad': {'entry', 'port', 'block', 'own'}, 'server': {'entry', 'port', 'block', 'own', 'keep'}, 'places': {'cached'}}
    if len(args or [op]) not in words.get(op, ()) or not set(opt) <= known.get(op, set()):
        print(__doc__)
        return 1

    def secret(what):
        return sys.stdin.readline().rstrip('\n') if as_json or not sys.stdin.isatty() else getpass.getpass(what + ': ')
    try:
        if op == 'status':
            r = ask({'op': 'status'})
            text = show(r)
        elif op == 'places':
            o = lists(cached='cached' in opt)
            rel = read_relays(o)
            r = {'ok': True, 'places': places(rel), 'ports': ports(o),
                 'servers': [{'name': s['name'], 'country': s['country'], 'city': s['city'], 'own': s['own'], 'hop': s['hop'] > 0} for s in sorted(rel, key=lambda s: s['name'])]}
            text = '\n'.join('%-28s %-24s %d' % (p['country'], p['city'], p['servers']) for p in r['places'])
        else:
            if op == 'mullvad':
                account = secret('Mullvad account number')
                r = mullvad(account, secret("root's password"), args[1] if len(args) > 1 else '', **opt)
            elif op == 'import':
                req = import_file(args[1])
                r = ask({'op': 'set', 'password': secret("root's password"), **req})
            elif op == 'server':
                req = another(args[1], opt)
                r = ask({**req, 'password': secret("root's password")})
            else:
                r = ask({'op': op, 'password': secret("root's password")})
            text = 'The settings are deleted. Tor connects directly.' if op == 'forget' else show(ask({'op': 'status'}))
    except Stop as e:
        r = {'ok': False, 'error': str(e)}
        text = 'privos-vpn: ' + WORDS.get(str(e), str(e))
    except KeyboardInterrupt:
        return 130
    print(json.dumps(r) if as_json else text)
    return 0 if r.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
