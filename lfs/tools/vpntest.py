#!/usr/bin/env python3
"""The VPN in front of Tor (branding/vpn, Settings > VPN), hermetic: nothing leaves the machine and no VPN company is asked.

    python3 -u -I tools/vpntest.py --host            the rules, the checks of the root side, reading WireGuard files, the talk with Mullvad (a stand-in)
    python3 -u -I tools/vpntest.py IMAGE OUTDIR      the same, then a VM (changes the image: give it a copy)
    ... IMAGE OUTDIR --vm                            without the part on the host;  --window: only the part with the Settings window

The VM has no network card at all. Its "internet" is a veth pair into a network namespace inside the VM, where a small Python program plays
the rest of the world: a DHCP server, a real WireGuard server (the kernel's), servers on 203.0.113.7, DNS servers, and two sniffers: one on
the wire, where the network and the provider would be, and one inside the tunnel, where the VPN company would be. The question is always the
same: what does the wire see? With the VPN on that has to be WireGuard packets to one address and port, DHCP and ARP, and nothing else: while
it works, while its server is silent, while its tunnel is gone, right after the start of the computer, and while it is switched."""
import base64, http.server, importlib.machinery, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
sys.path[:0] = [HERE, LFS + '/branding/gateway']
PW = 'privos-test-only-1'
bad, total = [], 0


def check(what, ok, detail=''):
    global total
    total += 1
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '   [%s]' % str(detail)[:900]), flush=True)
    if not ok:
        bad.append(what)
    return ok


def keypair():
    der = subprocess.run(['openssl', 'genpkey', '-algorithm', 'X25519', '-outform', 'DER'], capture_output=True, check=True).stdout
    pub = subprocess.run(['openssl', 'pkey', '-inform', 'DER', '-pubout', '-outform', 'DER'], input=der, capture_output=True, check=True).stdout
    return base64.b64encode(der[-32:]).decode(), base64.b64encode(pub[-32:]).decode()


def load(name, path):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, path))
    m = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(m)
    return m


# ================================================================================================================== on the host
def host_rules(tmp):
    root = os.path.join(tmp, 'root')
    os.makedirs(root + '/etc/privos', exist_ok=True)
    os.makedirs(root + '/usr/share/privos', exist_ok=True)
    recipe = open(LFS + '/stage2/60-netmode.sh', encoding='utf-8').read()
    open(root + '/usr/share/privos/nft-standalone.conf', 'w').write(re.search(r"nft-standalone\.conf <<'EOT'\n(.*?)\nEOT\n", recipe, re.S).group(1) + '\n')
    priv, pub = keypair()
    GOOD = {'ON': 'yes', 'ENDPOINT': '198.51.100.9', 'PORT': '51820', 'PEER': pub, 'ADDRESS': '10.0.0.2', 'KEY': priv}

    def net(conf, *args):
        open(root + '/etc/privos/vpn.conf', 'w').write(''.join('%s=%s\n' % kv for kv in conf.items()))
        return subprocess.run([LFS + '/branding/vpn/vpn-net', *args], capture_output=True, text=True, env={'PATH': os.environ['PATH'], 'PRIVOS_ROOT': root})

    def chain(text):
        """the rules of the output chain, without comments"""
        body = re.search(r'chain output \{\n(.*?)\n  \}', text, re.S).group(1)
        return [re.sub(r'\s*#.*', '', l).strip() for l in body.splitlines() if re.sub(r'\s*#.*', '', l).strip()]
    can = shutil.which('nft') and subprocess.run(['unshare', '--map-root-user', '--net', 'nft', 'list', 'ruleset'], capture_output=True).returncode == 0
    off, on, broken = (net(c, 'rules').stdout for c in ({}, GOOD, dict(GOOD, KEY='')))
    for name, text in (('without', off), ('with', on), ('with a damaged', broken)):
        r = subprocess.run(['unshare', '--map-root-user', '--net', 'nft', '-c', '-f', '-'], input=text, capture_output=True, text=True) if can else None
        check('%s VPN: the rules are complete and nft takes them' % name, len(re.findall(r'^ *chain ', text, re.M)) == 10 and '@V' not in text and 'policy drop' in text and (r is None or r.returncode == 0),
              (r.stderr if r else '') + text[-300:])
    check('switched off is the same as never set up', net(dict(GOOD, ON='no'), 'rules').stdout == off)
    o, n, b = chain(off), chain(on), chain(broken)
    check('without VPN: Tor may leave by any card, and vpn0 is not mentioned', 'meta skuid 105 accept' in o and 'vpn0' not in ''.join(o) and '0x5056' not in ''.join(o), o)
    # with the VPN every rule that lets something out names the tunnel, the loopback, DHCP or the marked packets to the one server, or it only answers a
    # device in the own network that has opened a connection to a door of this moment (photos from the phone: the set is empty when nothing is open)
    fine = ('oif lo accept', 'ip daddr 127.0.0.0/8 accept', 'udp sport 68 udp dport 67 accept', 'meta mark 0x5056 ip daddr 198.51.100.9 udp dport 51820 accept',
            'oifname . ip daddr . ip saddr . tcp sport @lan_open ct state established ct direction reply accept')
    rest = [l for l in n if l.endswith('accept') and l not in fine and not l.startswith('oifname "vpn0" ')]
    check('with VPN: whatever may leave has to go into the tunnel (or is the tunnel, DHCP or the loopback)', not rest, rest)
    check('with a damaged VPN: not even the packets of a tunnel may leave', not [l for l in b if '0x5056' in l] and not [l for l in b if l == 'meta skuid 105 accept'], b)
    r = net(GOOD, 'network')
    netdev, network = (open(root + '/run/systemd/network/20-privos-vpn.' + e).read() for e in ('netdev', 'network'))
    check('the tunnel is described: server, mark, every address', 'Endpoint=198.51.100.9:51820' in netdev and 'FirewallMark=0x5056' in netdev and 'AllowedIPs=0.0.0.0/0' in netdev
          and priv not in netdev and 'Address=10.0.0.2/32' in network and 'SuppressPrefixLength=0' in network, netdev + r.stderr)
    check('the key is in a file of its own that others cannot read', open(root + '/run/privos-vpn/key').read().strip() == priv and os.stat(root + '/run/privos-vpn/key').st_mode & 0o777 == 0o640)
    net(dict(GOOD, PORT='99999'), 'network')
    check('a damaged file takes the tunnel and the key away and says so', open(root + '/run/privos/vpn').read() == 'broken\n' and not os.path.exists(root + '/run/privos-vpn/key')
          and not os.path.exists(root + '/run/systemd/network/20-privos-vpn.netdev'))
    for what, c in (('a name instead of an address', {'ENDPOINT': 'vpn.example'}), ('a rule hidden in the address', {'ENDPOINT': '1.2.3.4 accept'}), ('no port', {'PORT': ''}), ('port 0', {'PORT': '0'}),
                    ('a short key', {'PEER': 'abc='}), ('an address with a line of its own', {'ADDRESS': '10.0.0.2/32'}), ('a bad extra key', {'PSK': 'x'}), ('300 in the address', {'ENDPOINT': '300.1.1.1'})):
        rules = chain(net({**GOOD, **c}, 'rules').stdout)
        check('damaged (%s): nothing gets out' % what, len(rules) > 5 and not [l for l in rules if '0x5056' in l] and 'meta skuid 105 accept' not in rules, rules)
    net({}, 'network')
    check('without a VPN nothing is left in /run', not os.path.exists(root + '/run/privos/vpn') and not os.path.exists(root + '/run/privos-vpn/key'))


def host_handler(tmp):
    h = load('vpnhandler', LFS + '/branding/vpn/handler.py')
    h.CONF, h.NEW_KEY, h.RUN = tmp + '/vpn.conf', tmp + '/vpn-new.key', tmp + '/run'
    os.makedirs(h.RUN, exist_ok=True)
    open(h.RUN + '/mode', 'w').write('standalone\n')
    done, asked = [], []
    h.apply = lambda on: (done.append(on), {'ok': True})[1]

    def pw(p):
        asked.append(p)
        if p != 'right':
            raise h.rootpw.Wrong('bad-password')
    h.rootpw.check = pw
    priv, pub = keypair()
    OK = {'op': 'set', 'password': 'right', 'name': 'se-mma-wg-001', 'place': 'Malmö, Sweden', 'endpoint': '198.51.100.9', 'port': 51820, 'peer': pub, 'address': '10.0.0.2', 'dns': '10.64.0.1', 'key': priv}

    def ask(**kw):
        try:
            return h.handle({**OK, **kw})
        except h.Refuse as e:
            return str(e)
    check('root side: nothing set yet', h.status()['set'] is False and ask(op='on') == 'not-set' and ask(op='server') == 'not-set' and ask(op='forget') == 'not-set')
    k = h.new_key()['public']
    mine = open(h.NEW_KEY).read().strip()
    der = bytes.fromhex('302e020100300506032b656e04220420') + base64.b64decode(mine)
    want = subprocess.run(['openssl', 'pkey', '-inform', 'DER', '-pubout', '-outform', 'DER'], input=der, capture_output=True).stdout[-32:]
    check('root side: a new key: the public half is handed out and fits the private one, which stays in a file for root', base64.b64decode(k) == want and os.stat(h.NEW_KEY).st_mode & 0o777 == 0o600)
    check('root side: a wrong password changes nothing', ask(password='wrong') == 'bad-password' and not os.path.exists(h.CONF) and not done)
    n = len(asked)
    tries = [('endpoint', '300.1.1.1', 'bad-endpoint'), ('endpoint', 'vpn.example', 'bad-endpoint'), ('endpoint', '127.0.0.1', 'bad-endpoint'), ('endpoint', None, 'bad-endpoint'), ('endpoint', '1.2.3.4\nON=no', 'bad-endpoint'),
             ('port', 0, 'bad-port'), ('port', 65536, 'bad-port'), ('port', '51820', 'bad-port'), ('port', True, 'bad-port'), ('peer', 'x', 'bad-key'), ('peer', pub + '\n', 'bad-key'), ('key', 'x' * 44, 'bad-key'),
             ('psk', 'nonsense', 'bad-key'), ('address', '10.0.0.2/32', 'bad-address'), ('address', '224.0.0.1', 'bad-address'), ('dns', 'one', 'bad-dns'), ('name', '', 'bad-name'), ('name', 'a\nON=no', 'bad-name'),
             ('name', 'x' * 61, 'bad-name'), ('place', 'a\nKEY=', 'bad-name'), ('place', 5, 'bad-name'), ('entry', 'a\nON=no', 'bad-name'), ('entry', 5, 'bad-name'),
             ('entry_place', 'a\nKEY=', 'bad-name'), ('until', 'soon', 'bad-request'), ('until', '2027-01-31\nON=no', 'bad-request'), ('until', 20270131, 'bad-request'), ('op', 'rules', 'bad-request'), ('op', None, 'bad-request')]
    wrong = [(k, v, ask(**{k: v})) for k, v, e in tries if ask(**{k: v}) != e]
    check('root side: %d kinds of nonsense are refused, before the password is looked at' % len(tries), not wrong and len(asked) == n and not os.path.exists(h.CONF), wrong)
    check('root side: set writes the file for root only and switches on', ask() == {'ok': True} and done == [True] and os.stat(h.CONF).st_mode & 0o777 == 0o600 and h.config()['KEY'] == priv, done)
    check('root side: the unused key is gone', not os.path.exists(h.NEW_KEY))
    s = h.status()
    check('root side: the status has no secret in it', s['on'] and s['set'] and s['name'] == 'se-mma-wg-001' and priv not in json.dumps(s) and s['tunnel'] is False, s)
    ask(op='off')
    check('root side: off keeps the settings', done[-1] is False and h.config()['ON'] == 'no' and h.config()['KEY'] == priv)
    h.new_key()
    k2 = open(h.NEW_KEY).read().strip()
    ask(op='server', name='fi-hel-wg-201', place='Helsinki, Finland', endpoint='198.51.100.10')
    c = h.config()
    check('root side: another server keeps key and address and switches on', c['ENDPOINT'] == '198.51.100.10' and c['KEY'] == priv and c['ADDRESS'] == '10.0.0.2' and c['ON'] == 'yes' and done[-1] is True, c)
    ask(op='server', name='fi-hel-wg-201', place='Helsinki, Finland', port=3494, entry='se-mma-wg-001', entry_place='Malmö, Sweden', dns='100.64.0.3')
    c, s = h.config(), h.status()
    check('root side: two servers in a row, and another name server', c['ENTRY'] == s['entry'] == 'se-mma-wg-001' and c['ENTRY_PLACE'] == s['entry_place'] == 'Malmö, Sweden' and c['DNS'] == s['dns'] == '100.64.0.3' and c['ENDPOINT'] == '198.51.100.9'
          and c['PORT'] == '3494' and c['KEY'] == priv, c)
    ask(op='server', dns='')
    c = h.config()
    check('root side: ... and one again; the name server stays when nothing is said about it', 'ENTRY' not in c and 'ENTRY_PLACE' not in c and c['DNS'] == '100.64.0.3' and c['PORT'] == '51820', c)
    ask(until='2027-01-31')
    check('root side: the day the account is paid to is kept', h.status()['until'] == '2027-01-31' and h.config()['UNTIL'] == '2027-01-31')
    ask(op='off')
    h.new_key()
    k2 = open(h.NEW_KEY).read().strip()
    ask(key='', dns='')
    c = h.config()
    check('root side: without a key in the request the new pair is used', c['KEY'] == k2 and 'DNS' not in c, c)
    ask(op='forget')
    check('root side: forget deletes the file', not os.path.exists(h.CONF) and done[-1] is False)
    open(h.RUN + '/mode', 'w').write('gateway\n')
    check('root side: behind a gateway VM it changes nothing', ask() == 'gateway' and ask(op='key') == 'gateway' and h.status()['mode'] == 'gateway' and not os.path.exists(h.CONF))


def host_client(tmp):
    c = load('vpnclient', LFS + '/branding/vpn/client.py')
    c.CACHE = tmp + '/cache/relays.json'
    priv, pub = keypair()
    _, pub2 = keypair()
    _, psk = keypair()
    base = '[Interface]\nPrivateKey = %s\nAddress = 10.0.0.2/32, fc00:bbbb::2/128\nDNS = 10.64.0.1\n\n[Peer]\nPublicKey = %s\nAllowedIPs = 0.0.0.0/0, ::/0\nEndpoint = 198.51.100.9:51820\n' % (priv, pub)

    def f(text, name='se-mma-wg-001'):
        try:
            return c.wireguard_file(text, name)
        except c.Stop as e:
            return str(e)
    r = f(base)
    check('a WireGuard file is read', isinstance(r, dict) and r['endpoint'] == '198.51.100.9' and r['port'] == 51820 and r['address'] == '10.0.0.2' and r['dns'] == '10.64.0.1' and r['key'] == priv and r['peer'] == pub
          and 'psk' not in r and r['name'] == 'se-mma-wg-001', r)
    r = f('# made by somebody\n; or not\n' + base.replace('\n\n', '\r\n\r\n').replace('PublicKey', 'PresharedKey = %s\nPublicKey' % psk).replace('AllowedIPs = 0.0.0.0/0, ::/0', 'AllowedIPs=0.0.0.0/0  # all\nPersistentKeepalive = 25'), 'My VPN (home)!')
    check('... with comments, a shared key and an odd file name too', isinstance(r, dict) and r['psk'] == psk and re.fullmatch(r'[A-Za-z0-9._ -]{1,60}', r['name']), r)
    check('... without DNS too', isinstance(f(base.replace('DNS = 10.64.0.1\n', '')), dict) and 'dns' not in f(base.replace('DNS = 10.64.0.1\n', '')))
    for what, text, want in (('no text', '', 'not-wireguard'), ('something else', 'hello\nworld', 'not-wireguard'), ('two servers', base + base[base.index('[Peer]'):], 'not-wireguard'),
                             ('only some addresses', base.replace('0.0.0.0/0, ::/0', '10.0.0.0/8'), 'split'), ('no server address', base.replace('Endpoint', 'Endpunkt'), 'not-wireguard'),
                             ('no IPv4 address', base.replace('10.0.0.2/32, ', ''), 'bad-address'), ('no port', base.replace(':51820', ''), 'not-wireguard'), ('far too long', base + '#' * 30000, 'not-wireguard')):
        check('a file with %s is refused' % what, f(text) == want, f(text))
    check('a file that is not there', c_stop(c, lambda: c.import_file(tmp + '/none.conf')) == 'no-file')

    # ---- Mullvad: a stand-in that speaks as its public list and the source of its app say
    RELAYS = {'locations': {'se-mma': {'country': 'Sweden', 'city': 'Malmö', 'latitude': 55.6, 'longitude': 13.0}, 'fi-hel': {'country': 'Finland', 'city': 'Helsinki', 'latitude': 60.1, 'longitude': 24.9}},
              'wireguard': {'relays': [
                  {'hostname': 'se-mma-wg-001', 'location': 'se-mma', 'active': True, 'owned': True, 'provider': 'x', 'ipv4_addr_in': '198.51.100.9', 'include_in_country': True, 'weight': 100, 'public_key': pub, 'ipv6_addr_in': '2001:db8::1'},
                  {'hostname': 'se-mma-wg-002', 'location': 'se-mma', 'active': False, 'owned': True, 'provider': 'x', 'ipv4_addr_in': '198.51.100.8', 'include_in_country': True, 'weight': 100, 'public_key': pub, 'ipv6_addr_in': '2001:db8::2'},
                  {'hostname': 'fi-hel-wg-201', 'location': 'fi-hel', 'active': True, 'owned': False, 'provider': 'y', 'ipv4_addr_in': '198.51.100.10', 'include_in_country': True, 'weight': 500, 'public_key': pub2, 'ipv6_addr_in': '2001:db8::3'}],
                  'port_ranges': [[53, 53], [4000, 33433], [33565, 51820]], 'ipv4_gateway': '10.64.0.1', 'ipv6_gateway': 'fc00::1'}}
    # (the list of the website; one of its entries is odd)
    HOPS = [{'hostname': 'se-mma-wg-001', 'country_code': 'se', 'multihop_port': 3001, 'owned': True, 'pubkey': pub}, {'hostname': 'fi-hel-wg-201', 'multihop_port': 3494, 'pubkey': pub2}, {'hostname': 'xx-odd', 'multihop_port': None}]
    seen, mode = [], {'account': 'ok', 'device': 'ok', 'relays': RELAYS, 'hops': HOPS, 'until': '2999-01-31T10:00:00+00:00'}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def out(self, code, o, kind='application/json'):
            b = json.dumps(o).encode() if not isinstance(o, bytes) else o
            self.send_response(code); self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)

        def do_GET(self):
            seen.append(('GET', self.path, None, dict(self.headers)))
            if self.path == '/accounts/v1/accounts/me':
                return self.out(200, {'id': 'x', 'expiry': mode['until']}) if self.headers.get('Authorization') == 'Bearer mva_token' and mode['until'] else self.out(500, b'<html>', 'text/html')
            if self.path == '/www/relays/wireguard/':
                return self.out(200, mode['hops']) if mode['hops'] is not None else self.out(404, {'error': 'gone'})
            self.out(200 if self.path == '/public/relays/wireguard/v2' else 404, mode['relays'])

        def do_POST(self):
            o = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            seen.append(('POST', self.path, o, dict(self.headers)))
            if self.path == '/auth/v1/token':
                if mode['account'] == 'unknown':
                    return self.out(400, {'code': 'INVALID_ACCOUNT', 'detail': 'no'})
                if mode['account'] == 'problem':
                    return self.out(401, {'type': 'INVALID_ACCOUNT', 'title': 'x'}, 'application/problem+json')
                if mode['account'] == 'busy':
                    return self.out(503, b'<html>', 'text/html')
                return self.out(200, {'access_token': 'mva_token', 'expiry': '2999-01-01T00:00:00Z'})
            if mode['device'] == 'many':
                return self.out(400, {'type': 'MAX_DEVICES_REACHED'}, 'application/problem+json')
            if mode['device'] == 'odd':
                return self.out(201, {'id': 'x'})
            self.out(201, {'id': 'x', 'name': 'clever mole', 'pubkey': o['pubkey'], 'hijack_dns': False, 'created': '2026-12-27T00:00:00Z', 'ipv4_address': '10.0.0.2/32', 'ipv6_address': 'fc00::2/128'})
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    c.API = 'http://127.0.0.1:%d' % srv.server_port
    told, now = [], {}

    def root_side(req):
        told.append(req)
        return {'ok': True, 'public': pub} if req['op'] == 'key' else dict(now, ok=True) if req['op'] == 'status' else {'ok': True}
    c.ask = root_side
    ACC = '1234 5678 9012 3456'
    r = c.mullvad(ACC, 'root-pw', 'sweden')
    posts = [s for s in seen if s[0] == 'POST']
    check('Mullvad: the set-up ends in one request to the root side', r == {'ok': True} and [t['op'] for t in told] == ['key', 'set'] and told[1]['name'] == 'se-mma-wg-001' and told[1]['place'] == 'Malmö, Sweden'
          and told[1]['endpoint'] == '198.51.100.9' and told[1]['address'] == '10.0.0.2' and told[1]['dns'] == '10.64.0.1' and told[1]['port'] == 51820 and told[1]['password'] == 'root-pw' and 'key' not in told[1]
          and told[1]['until'] == '2999-01-31' and 'entry' not in told[1], told)
    check('Mullvad: the account number goes to the token request only, the key to the device request', posts[0][1:3] == ('/auth/v1/token', {'account_number': '1234567890123456'})
          and posts[1][1:3] == ('/accounts/v1/devices', {'pubkey': pub, 'hijack_dns': False}) and posts[1][3].get('Authorization') == 'Bearer mva_token' and len(posts) == 2, posts)
    left = b''.join(open(os.path.join(d, n), 'rb').read() for d, _, ns in os.walk(tmp + '/cache') for n in ns)
    check('Mullvad: neither the account number nor a password is stored', b'1234567890123456' not in left and b'root-pw' not in left and len(left) > 100)
    n = len([s for s in seen if s[0] == 'GET'])
    check('Mullvad: the list is asked for once a day only', [p['country'] for p in c.places(c.relays())] == ['Finland', 'Sweden'] and len([s for s in seen if s[0] == 'GET']) == n)
    names = {c.pick(c.relays(), w)['name'] for w in ('Malmö', 'malmö, sweden', 'SE-MMA-WG-001', 'Sweden')}
    check('Mullvad: a place can be a city, a country or a server; one that is switched off is never taken', names == {'se-mma-wg-001'} and {c.pick(c.relays(), 'any')['name'] for _ in range(80)} == {'se-mma-wg-001', 'fi-hel-wg-201'}, names)
    check('Mullvad: a place without a server', c_stop(c, lambda: c.pick(c.relays(), 'Atlantis')) == 'no-place')
    # ---- two in a row, ports, what is blocked
    r = c.route('Finland', 'Sweden')
    check('two in a row: the packets go to the first server, at the port of the second one, whose key they have', r == {'name': 'fi-hel-wg-201', 'place': 'Helsinki, Finland', 'peer': pub2, 'endpoint': '198.51.100.9', 'port': 3494,
                                                                                                                         'entry': 'se-mma-wg-001', 'entry_place': 'Malmö, Sweden'}, r)
    check('... never the same one twice', c_stop(c, lambda: c.route('Sweden', 'Sweden')) == 'no-entry' and {c.route('any', 'any')['name'] != c.route('any', 'any')['entry'] or 1 for _ in range(3)} == {1}
          and all(x['name'] != x['entry'] for x in (c.route('any', 'any') for _ in range(40))))
    check('a port of theirs is taken, another one is refused', c.route('Sweden', port=53)['port'] == 53 and c.route('Sweden', port=4000)['port'] == 4000 and c.route('Sweden')['port'] == 51820
          and c_stop(c, lambda: c.route('Sweden', port=443)) == 'port-range')
    check('only servers that belong to Mullvad', {c.route('any', own=True)['name'] for _ in range(40)} == {'se-mma-wg-001'} and c_stop(c, lambda: c.route('Finland', own=True)) == 'no-place')
    check('the server of now stays if it fits', {c.route('any', keep=('fi-hel-wg-201', ''))['name'] for _ in range(20)} == {'fi-hel-wg-201'} and c.route('Sweden', keep=('fi-hel-wg-201', ''))['name'] == 'se-mma-wg-001')
    check('what is blocked is in the address of the name server', c.dns_of([]) == '10.64.0.1' and c.dns_of(['ads']) == '100.64.0.1' and c.dns_of(['trackers', 'ads', 'ads']) == '100.64.0.3' and c.dns_of(c.BLOCKS) == '100.64.0.63'
          and c_stop(c, lambda: c.dns_of(['ads', 'cats'])) == 'no-block' and c.blocks('100.64.0.5') == ['ads', 'malware'] and c.blocks('10.64.0.1') == [] and c.blocks('100.64.0.64') is None and c.blocks('100.64.0.0') is None
          and c.blocks('9.9.9.9') is None and c.blocks('') is None)
    now.update(set=True, on=True, name='fi-hel-wg-201', place='Helsinki, Finland', dns='100.64.0.3', port=53, entry='', entry_place='')
    r = c.another('Sweden', {})
    check('another server: the port and what is blocked stay as they are', r['op'] == 'server' and r['name'] == 'se-mma-wg-001' and r['port'] == 53 and r['dns'] == '100.64.0.3' and 'entry' not in r, r)
    now.update(entry='se-mma-wg-001', entry_place='Malmö, Sweden', port=3494)
    r = c.another('Finland', {'block': []})
    check('... two in a row stay two in a row', r['entry'] == 'se-mma-wg-001' and r['name'] == 'fi-hel-wg-201' and r['port'] == 3494 and r['dns'] == '10.64.0.1', r)
    r = c.another('any', {'entry': '', 'keep': True})
    check('... and one again when that is said, with the usual port', 'entry' not in r and r['name'] == 'fi-hel-wg-201' and r['port'] == 51820 and r['endpoint'] == '198.51.100.10', r)
    now.update(dns='9.9.9.9')
    check('a VPN of another provider: it is said, nothing is changed', c_stop(c, lambda: c.another('Sweden', {})) == 'not-mullvad')
    now.update(set=False, dns='')
    check('... and without a VPN too', c_stop(c, lambda: c.another('Sweden', {})) == 'not-set')
    check('the options of the command line', c.options(['server', 'Malmö', '--entry', 'Finland', '--port', 'auto', '--block', 'ads, Trackers', '--own', '--keep']) == (['server', 'Malmö'], {'entry': 'Finland', 'port': 0, 'block': ['ads', 'trackers'], 'own': True, 'keep': True})
          and c.options(['server', 'x', '--entry', 'no', '--block', 'none', '--port', '53']) == (['server', 'x'], {'entry': '', 'block': [], 'port': 53}) and c.options(['server', 'x', '--port', '0']) is None
          and c.options(['server', 'x', '--port']) is None and c.options(['server', '--hello']) is None)
    import contextlib, io
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        codes = [c.main(a) for a in (['--help'], ['server'], ['server', 'x', '--cached'], ['on', '--port', '53'], ['places', '--own'], ['import', 'x', 'y'], ['nonsense'], ['server', 'x', '--port', 'abc'])]
    check('... and wrong ones only get the explanation', codes == [0] + [1] * 7 and said.getvalue().count('privos-vpn - a WireGuard VPN') == 8 and not [t for t in told if t['op'] == 'server'], codes)
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        c.main(['places', '--json'])
    r = json.loads(said.getvalue())
    check('the list for Settings: places, servers, ports', r['ok'] and [s['name'] for s in r['servers']] == ['fi-hel-wg-201', 'se-mma-wg-001'] and r['servers'][1] == {'name': 'se-mma-wg-001', 'country': 'Sweden', 'city': 'Malmö', 'own': True, 'hop': True}
          and r['ports'] == [[53, 53], [4000, 33433], [33565, 51820]], r)
    told.clear()
    c.mullvad(ACC, 'root-pw', 'Finland', entry='Malmö', block=['ads', 'malware'])
    check('Mullvad: set up with two servers and lists at once', told[-1]['entry'] == 'se-mma-wg-001' and told[-1]['name'] == 'fi-hel-wg-201' and told[-1]['dns'] == '100.64.0.5' and told[-1]['port'] == 3494, told[-1])
    told.clear()
    mode['until'] = '2020-01-01T00:00:00+00:00'
    check('Mullvad: an account without time is said, no key is registered', c_stop(c, lambda: c.mullvad(ACC, 'root-pw', '')) == 'no-time' and not told, told)
    for what, v in (('says nothing about the time', None), ('says it in another way', 'soon')):
        mode['until'] = v
        told.clear()
        check('Mullvad: an account that %s is set up all the same' % what, c.mullvad(ACC, 'root-pw', '') == {'ok': True} and told[-1]['until'] == '', told)
    # the list of the website is not there: everything else works, two in a row does not
    os.unlink(c.CACHE)
    mode['hops'] = None
    check('without the ports for two in a row: one server works, two are refused, nothing is stored that would stay wrong', c.route('Sweden')['name'] == 'se-mma-wg-001' and c_stop(c, lambda: c.route('Sweden', 'Finland')) == 'answer')
    mode['hops'] = HOPS
    check('... and as soon as it is there again, they work', c.route('Sweden', 'Finland')['entry'] == 'fi-hel-wg-201')
    os.utime(c.CACHE, (1, 1))
    n = len(seen)
    check('an old list is good enough to look at', len(c.read_relays(c.lists(cached=True))) == 2 and len(seen) == n)
    os.unlink(c.CACHE)
    check('... but nobody is asked for that', c_stop(c, lambda: c.lists(cached=True)) == 'no-net' and len(seen) == n)
    c.relays()
    mode['until'] = '2999-01-31T10:00:00+00:00'
    told.clear()
    for what, k, v, want in (('an unknown account', 'account', 'unknown', 'account'), ('an unknown account (the newer form of the answer)', 'account', 'problem', 'account'), ('a server in trouble', 'account', 'busy', 'no-net'),
                             ('five devices already', 'device', 'many', 'devices'), ('an answer without an address', 'device', 'odd', 'answer')):
        mode[k] = v
        got = c_stop(c, lambda: c.mullvad(ACC, 'root-pw', ''))
        check('Mullvad: %s is said clearly, nothing is set' % what, got == want and not [t for t in told if t['op'] == 'set'], got)
        mode[k] = 'ok'
    check('Mullvad: a number that cannot be one is not even sent', c_stop(c, lambda: c.mullvad('12345', 'x', '')) == 'number')
    os.unlink(c.CACHE)
    for what, o in (('is not JSON', b'<html>hello'), ('has other fields', {'countries': []}), ('is empty', {'locations': {}, 'wireguard': {'relays': []}}), ('has a bad address', {'locations': RELAYS['locations'], 'wireguard': {'relays': [
            dict(RELAYS['wireguard']['relays'][0], ipv4_addr_in='nonsense')]}})):
        mode['relays'] = o
        check('Mullvad: a list that %s is refused' % what, c_stop(c, lambda: c.relays()) == 'answer')
    srv.shutdown()
    srv.server_close()
    check('Mullvad: not reachable', c_stop(c, lambda: c.relays()) == 'no-net')
    texts = open(LFS + '/branding/shell/Vpn.qml', encoding='utf-8').read()
    codes = set(re.findall(r"Stop\('([a-z-]+)'", open(LFS + '/branding/vpn/client.py').read())) | set(re.findall(r"Refuse\('([a-z-]+)'", open(LFS + '/branding/vpn/handler.py').read())) - {'bad-', 'bad-request'}
    check('every reason has its words in the terminal and in Settings', not [k for k in codes if k not in c.WORDS] and not [k for k in codes if '"%s"' % k not in texts and k != 'not-set'],
          [k for k in codes if k not in c.WORDS or '"%s"' % k not in texts])


def c_stop(c, fn):
    try:
        return fn()
    except c.Stop as e:
        return str(e)


def host():
    tmp = tempfile.mkdtemp(prefix='vpntest-')
    try:
        host_rules(tmp)
        host_handler(tmp)
        host_client(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ================================================================================================================== in the VM
WORLD = r'''
# the rest of the world, inside the network namespace "world": DHCP, a WireGuard server, servers, DNS, two sniffers
import base64, collections, json, os, socket, struct, subprocess, sys, threading, time
PRIV, CLIENT, PORT = sys.argv[1], sys.argv[2], int(sys.argv[3])
def sh(c): return subprocess.run(c, shell=True, capture_output=True, text=True)
sh('ip link set lo up; ip addr add 192.168.77.1/24 dev w0; ip link set w0 up; ip addr add 198.51.100.9/32 dev lo; ip addr add 203.0.113.7/32 dev lo; ip addr add 10.9.9.9/32 dev lo')
sh('ip link del wg0; ip link add wg0 type wireguard; ip addr add 10.64.0.1/32 dev wg0; ip addr add 100.64.0.5/32 dev wg0')
def at(t, d): return struct.pack('HH', 4 + len(d), t) + d + b'\0' * (-len(d) % 4)
def genl(s, fam, cmd, body, flags):
    b = struct.pack('BBH', cmd, 1, 0) + body
    s.send(struct.pack('IHHII', 16 + len(b), fam, flags, 1, 0) + b); return s.recv(65536)
s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 16); s.bind((0, 0))
r = genl(s, 16, 3, at(2, b'wireguard\0'), 1)
i, fam = 20, None
while i + 4 <= len(r):
    n, t = struct.unpack_from('HH', r, i)
    if t == 1: fam = struct.unpack_from('H', r, i + 4)[0]
    i += (n + 3) & ~3
def server(client):
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 16); s.bind((0, 0))
    allowed = at(0x8000, at(1, struct.pack('H', 2)) + at(2, socket.inet_aton('10.0.0.2')) + at(3, b'\x20'))
    peer = at(0x8000, at(1, base64.b64decode(client)) + at(3, struct.pack('I', 2)) + at(0x8009, allowed))
    r = genl(s, fam, 1, at(2, b'wg0\0') + at(3, base64.b64decode(PRIV)) + at(5, struct.pack('I', 1)) + at(6, struct.pack('H', PORT)) + at(0x8008, peer), 5)
    print('wireguard:', struct.unpack_from('i', r, 16)[0], flush=True)
server(CLIENT)
sh('ip link set wg0 up; ip route add 10.0.0.2/32 dev wg0')
seen = {'wire': collections.Counter(), 'tunnel': collections.Counter(), 'served': collections.Counter()}
lock = threading.Lock()
def note(where, what):
    with lock: seen[where][what] += 1
def ip(b, where):
    ihl = (b[0] & 15) * 4; proto = b[9]; a, z = socket.inet_ntoa(b[12:16]), socket.inet_ntoa(b[16:20])
    if proto in (6, 17) and len(b) >= ihl + 4:
        sp, dp = struct.unpack_from('!HH', b, ihl)
        if where == 'wire' and proto == 17 and sp == 68 and dp == 67: return note(where, 'DHCP')
        note(where, '%s %s > %s:%d' % ({6: 'TCP', 17: 'UDP'}[proto], a, z, dp))
    else: note(where, 'IP protocol %d %s > %s' % (proto, a, z))
def sniff(dev, where, raw):
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW if raw else socket.SOCK_DGRAM, socket.htons(3)); s.bind((dev, 3))
    while True:
        b, a = s.recvfrom(65535)
        if a[2] == 4: continue                             # (what the world itself sends)
        t = a[1]
        if raw: b = b[14:]
        if t == 0x0806: note(where, 'ARP')
        elif t == 0x0800 and len(b) >= 20: ip(b, where)
        else: note(where, 'ethertype %04x' % t)
def dhcp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1); s.setsockopt(socket.SOL_SOCKET, 25, b'w0\0'); s.bind(('', 67))
    while True:
        d, _ = s.recvfrom(2000); i, kind = 240, 0
        while i < len(d) and d[i] != 255:
            if d[i] == 0: i += 1; continue
            if d[i] == 53: kind = d[i + 2]
            i += 2 + d[i + 1]
        if kind not in (1, 3): continue
        me = socket.inet_aton('192.168.77.1')
        o = bytes([53, 1, {1: 2, 3: 5}[kind], 54, 4]) + me + bytes([51, 4]) + struct.pack('!I', 600) + bytes([1, 4, 255, 255, 255, 0, 3, 4]) + me + bytes([6, 4]) + me + b'\xff'
        s.sendto(bytes([2, 1, 6, 0]) + d[4:8] + b'\0\0' + d[10:12] + b'\0' * 4 + socket.inet_aton('192.168.77.10') + me + b'\0' * 4 + d[28:44] + b'\0' * 192 + d[236:240] + o, ('255.255.255.255', 68))
def tcp(port):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('203.0.113.7', port)); s.listen(8)
    while True:
        c, a = s.accept(); note('served', 'tcp from ' + a[0]); note('served', 'tcp %d from %s' % (port, a[0]))
        try: c.sendall(b'hello\n')
        except OSError: pass
        c.close()
def answer(d, what):
    """a real question to a name server: every name is 203.0.113.7"""
    i, name = 12, []
    while i < len(d) and 0 < d[i] < 64: name.append(d[i + 1:i + 1 + d[i]].decode('latin-1')); i += 1 + d[i]
    if len(d) < i + 5: return b'hello'
    note('served', '%s: %s' % (what, '.'.join(name).lower())); a = d[i + 1:i + 3] == b'\0\1'
    return d[:2] + b'\x81\x80\0\1' + bytes([0, a]) + b'\0' * 4 + d[12:i + 5] + (b'\xc0\x0c\0\1\0\1\0\0\0\x1e\0\4' + socket.inet_aton('203.0.113.7') if a else b'')
def udp(addr, port, what):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind((addr, port))
    while True:
        d, a = s.recvfrom(2000); note('served', '%s from %s' % (what, a[0])); s.sendto(answer(d, what) if port == 53 and len(d) > 16 else b'hello', a)
def dump():
    while True:
        time.sleep(0.3)
        with lock: t = json.dumps({k: dict(v) for k, v in seen.items()})
        open('/tmp/world.new', 'w').write(t); os.replace('/tmp/world.new', '/tmp/world.json')
        if os.path.exists('/tmp/world.reset'):
            with lock:
                for v in seen.values(): v.clear()
            os.unlink('/tmp/world.reset')
        if os.path.exists('/tmp/world.client'):            # from now on the server knows this key, and no other
            server(open('/tmp/world.client').read().strip()); os.unlink('/tmp/world.client')
for f, a in ((sniff, ('w0', 'wire', True)), (sniff, ('wg0', 'tunnel', False)), (dhcp, ()), (tcp, (9001,)), (tcp, (7777,)), (tcp, (80,)), (tcp, (443,)), (udp, ('203.0.113.7', 7778, 'udp')), (udp, ('10.64.0.1', 53, 'dns of the VPN')), (udp, ('100.64.0.5', 53, 'dns with a list')),
             (udp, ('192.168.77.1', 53, 'dns of the network')), (udp, ('10.9.9.9', 53, 'dns of root')), (dump, ())):
    threading.Thread(target=f, args=a, daemon=True).start()
while True: time.sleep(60)
'''
# Mullvad, where Tor would be: HTTPS, one account, a list with the server of the world and one that is nowhere: as the second one of two in a row that one
# belongs to a port of the first. What arrives is written down, but not the number
MULLVAD = r'''
import http.server, json, ssl, sys
PEER, ACCOUNT = sys.argv[1], sys.argv[2]
LIST = {'locations': {'se-mma': {'country': 'Sweden', 'city': 'Malm\u00f6'}, 'ch-zrh': {'country': 'Switzerland', 'city': 'Zurich'}}, 'wireguard': {'port_ranges': [[53, 53], [4000, 51820]], 'relays': [
        {'hostname': n, 'location': n[:6], 'active': True, 'owned': n[0] == 's', 'weight': 100, 'ipv4_addr_in': ip, 'public_key': PEER} for n, ip in (('se-mma-wg-001', '198.51.100.9'), ('ch-zrh-wg-001', '198.51.100.77'))]}}
HOPS = [{'hostname': 'se-mma-wg-001', 'multihop_port': 3100}, {'hostname': 'ch-zrh-wg-001', 'multihop_port': 51820}]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def note(self, what):
        rows = [l.split() for l in open('/proc/net/tcp').read().splitlines()[1:]]
        uid = next((int(f[7]) for f in rows if int(f[1].split(':')[1], 16) == self.client_address[1] and f[3] == '01'), -1)
        open('/tmp/mullvad.log', 'a').write(json.dumps([uid, self.headers.get('Host'), self.path, what]) + '\n')
    def out(self, code, o):
        b = json.dumps(o).encode()
        self.send_response(code); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        self.note('')
        o = {'/public/relays/wireguard/v2': LIST, '/www/relays/wireguard/': HOPS, '/accounts/v1/accounts/me': {'id': 'x', 'expiry': '2999-01-01T00:00:00+00:00'}}.get(self.path)
        if '/accounts/' in self.path and self.headers.get('Authorization') != 'Bearer mva_token': o = None
        self.out(200, o) if o else self.out(404, {})
    def do_POST(self):
        o = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path == '/auth/v1/token':
            good = o == {'account_number': ACCOUNT}
            self.note('the account' if good else 'something else')
            return self.out(200, {'access_token': 'mva_token', 'expiry': '2999-01-01T00:00:00Z'}) if good else self.out(400, {'code': 'INVALID_ACCOUNT'})
        good = self.path == '/accounts/v1/devices' and self.headers.get('Authorization') == 'Bearer mva_token'
        self.note(o.get('pubkey') if good else 'something else')
        self.out(201, {'id': 'x', 'name': 'clever mole', 'pubkey': o['pubkey'], 'hijack_dns': False, 'ipv4_address': '10.0.0.2/32', 'ipv6_address': 'fc00::2/128'}) if good else self.out(404, {})
s = http.server.ThreadingHTTPServer(('127.0.0.1', 9040), H)
c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain('/tmp/mullvad.pem')
s.socket = c.wrap_socket(s.socket, server_side=True)
s.serve_forever()
'''
PROBE = r'''
import os, socket, sys
uid, gid, kind, addr, port, wait = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], sys.argv[4], int(sys.argv[5]), float(sys.argv[6])
if gid: os.setgroups([]); os.setgid(gid)
if uid: os.setuid(uid)
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM if kind == 'tcp' else socket.SOCK_DGRAM); s.settimeout(wait)
try:
    if kind == 'tcp': s.connect((addr, port))
    else: s.sendto(b'x', (addr, port))
    print('GOT', s.recv(100).decode().strip())
except Exception as e: print('NOT', type(e).__name__)
'''


class T:
    """a VM with a world of its own behind a network card that is made inside of it (veth). Other tests use it too: T(desk=...).connect()"""
    def __init__(self, img=None, out=None, desk=None):
        from vmdesk import Desk
        self.d = desk or Desk(img, out, nics=['-nic', 'none'], mem='3G')
        self.priv, self.pub = keypair()                       # of the server
        self.client = None

    def sh(self, cmd, timeout=60):
        """what the command prints, without the echo of the command itself"""
        out = self.d.run("printf '@%%s@\\n' '<'; { %s; }; printf '\\n@%%s@\\n' '>'" % cmd, timeout=timeout, show=False).replace('\r', '')
        return out.partition('@<@\n')[2].partition('\n@>@')[0]

    def boot(self):
        ok = self.d.boot()
        self.sh('echo "root:%s" | chpasswd; rm -f /run/privos/gateway-auth' % PW)
        self.d.put('/tmp/world.py', WORLD)
        self.d.put('/tmp/probe.py', PROBE)
        return ok

    def new_key(self):
        """a key pair made by the root side -> the public half"""
        key = self.sh("su - user -c 'python3 -I -c \"import socket; s=socket.socket(socket.AF_UNIX); s.connect(\\\"/run/privos/vpn.sock\\\"); s.sendall(b\\\"{\\\\\\\"op\\\\\\\": \\\\\\\"key\\\\\\\"}\\\\n\\\"); print(s.recv(999).decode())\"'")
        m = re.search(r'"public": "([^"]+)"', key)
        return m.group(1) if m else ''

    def address(self):
        """waits until the network card has one"""
        return any('192.168.77.10' in self.sh('ip -4 addr show en7') or time.sleep(1) for _ in range(30))

    def put_conf(self):
        self.d.put('/home/user/world.conf', '[Interface]\nPrivateKey = %s\nAddress = 10.0.0.2/32\nDNS = 10.64.0.1\n\n[Peer]\nPublicKey = %s\nAllowedIPs = 0.0.0.0/0\nEndpoint = 198.51.100.9:51820\n' % (
            self.sh('cat /etc/privos/vpn-new.key').strip(), self.pub), '644')

    def connect(self):
        """for other tests, in a VM that has started: the world, and the VPN on -> does it work?"""
        self.sh('echo "root:%s" | chpasswd; rm -f /run/privos/gateway-auth; for d in /sys/class/net/*; do case ${d##*/} in lo) ;; *) ip link set ${d##*/} down;; esac; done' % PW)
        self.d.put('/tmp/world.py', WORLD)
        self.d.put('/tmp/probe.py', PROBE)
        self.client = self.new_key()
        log = self.world(self.client)
        there = self.address()
        self.put_conf()
        r = self.vpn('import', 'world.conf')
        return 'wireguard: 0' in log and there and r.get('ok') and any(self.vpn('status').get('handshake') or time.sleep(1) for _ in range(30))

    def world(self, client, port=51820):
        self.sh('ip netns add world; ip link add en7 type veth peer name w0; ip link set w0 netns world; ip link set en7 up; '
                'rm -f /tmp/world.json; (ip netns exec world setsid python3 -I /tmp/world.py %s %s %d > /tmp/world.log 2>&1 &); sleep 2' % (self.priv, client, port))
        return self.sh('cat /tmp/world.log')

    def seen(self, reset=False):
        time.sleep(0.8)
        t = self.sh('cat /tmp/world.json')
        if reset:
            self.sh('touch /tmp/world.reset; sleep 0.7')
        try:
            return json.loads(t[t.index('{'):t.rindex('}') + 1])
        except ValueError:
            return {'wire': {'?': 1}, 'tunnel': {}, 'served': {}}

    def probe(self, uid, kind='tcp', addr='203.0.113.7', port=9001, gid=0, wait=4):
        out = self.sh('python3 -I /tmp/probe.py %d %d %s %s %d %s' % (uid, gid, kind, addr, port, wait), 30)
        return 'GOT' if 'GOT' in out else 'NOT' if 'NOT' in out else out

    def app(self, *what):
        """can the app "vt" reach that? (It has a group of its own; privos-net says which way it goes)"""
        return 'GOT' if 'GOT' in self.sh("su - user -c 'privos-run vt -- /usr/bin/python3 -I /opt/vt/probe.py 0 0 %s' 2>&1" % ' '.join(map(str, what))) else 'NOT'

    def app_uses_vpn(self):
        self.sh('mkdir -p /opt/vt; cp /tmp/probe.py /opt/vt/; chmod -R go+rX /opt/vt')
        return self.sh("printf '%s\\n' | su - user -c 'privos-net vpn vt /usr/bin/python3 --json'" % PW)

    def vpn(self, *args, secret=PW, user='user'):
        out = self.sh("printf '%%s\\n' '%s' | su - %s -c 'privos-vpn %s --json' 2>&1 | tail -n 1" % (secret, user, ' '.join(args)), 200)
        try:
            return json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {'ok': None, 'text': out}


def clean_wire(t, seen, what, port=51820):
    allowed = ('ARP', 'DHCP', 'UDP 192.168.77.10 > 198.51.100.9:%d' % port)
    odd = {k: v for k, v in seen['wire'].items() if k not in allowed}
    return check(what, not odd, odd)


def vm(img, out, window_only=False):
    t = T(img, out)
    try:
        check('the VM starts without a network card', t.boot())
        r = t.vpn('status')
        check('nothing is set up', r.get('ok') and not r['set'] and r['mode'] == 'standalone', r)
        # ---- the key is made on the root side; the world gets its public half
        client = t.new_key()
        check('the root side makes a key pair and hands out the public half', len(client) == 44 and t.sh('stat -c %a%U /etc/privos/vpn-new.key').strip() == '600root', client)
        log = t.world(client)
        check('the world of the test is there (DHCP, a real WireGuard server, servers, sniffers)', 'wireguard: 0' in log, log)
        t.address()
        t.put_conf()
        if not window_only:
            network(t, client)
            mullvad(t, client)
        ui(t, client)
        out = t.sh('journalctl -b -p err --no-pager -o cat | grep -iE "vpn|networkd|nft" | head -n 5')
        check('no error in the journal', not out.strip(), out)
        out = t.sh('systemctl --failed --no-legend --plain')
        check('no failed service', not out.strip(), out)
    finally:
        t.d.close()


def network(t, client):
    """what the wire sees, in every state"""
    # ---- without a VPN: the sniffer sees what it has to see, or the rest of the test would mean nothing
    t.seen(reset=True)
    check('without VPN: Tor\'s user reaches a server directly', t.probe(105) == 'GOT')
    s = t.seen(reset=True)
    check('without VPN: the wire sees that server\'s address, so the sniffer works', any('203.0.113.7:9001' in k for k in s['wire']) and s['served'].get('tcp from 192.168.77.10'), s)
    # ---- refusals
    r = t.vpn('import', 'world.conf', secret='not-it')
    check('a wrong root password: refused, nothing is written', r.get('error') == 'bad-password' and 'No such' in t.sh('ls /etc/privos/vpn.conf 2>&1'), r)
    # ---- on
    r = t.vpn('import', 'world.conf')
    check('a WireGuard file is imported by the desktop user with root\'s password', r.get('ok') is True, r)
    check('the settings are for root only', t.sh('stat -c %a%U /etc/privos/vpn.conf').strip() == '600root' and t.sh('stat -c %a%U%G /run/privos-vpn/key').strip() == '640rootsystemd-network')
    for _ in range(20):
        r = t.vpn('status')
        if r.get('handshake'):
            break
        time.sleep(1)
    check('the tunnel is up: the server has answered', r.get('on') and r.get('tunnel') and r.get('handshake', 0) > 0 and r.get('rx', 0) > 0, r)
    t.seen(reset=True)
    check('with VPN: Tor\'s user reaches the server', t.probe(105) == 'GOT')
    time.sleep(3)
    s = t.seen(reset=True)
    check('with VPN: it arrives from inside the tunnel', s['served'].get('tcp from 10.0.0.2') and not s['served'].get('tcp from 192.168.77.10'), s)
    clean_wire(t, s, 'with VPN: the wire sees nothing but WireGuard packets to the one server (and DHCP, ARP)')
    dirs = [k for k in s['tunnel'] if k.startswith('TCP 10.0.0.2 > ') and '203.0.113.7' not in k]
    check('with VPN: the real Tor of the system goes through the tunnel by itself', t.sh('systemctl is-active tor').strip() == 'active' and (dirs or t.torwait(s)), s['tunnel'])
    # ---- everybody else
    t.seen(reset=True)
    a, b = t.probe(1000, wait=3), t.probe(0, 'udp', port=7778, wait=2)
    c, e = t.probe(0, 'tcp', wait=3), t.probe(1000, 'udp', '192.168.77.1', 9999, wait=1)
    s = t.seen(reset=True)
    check('with VPN: a program of the user and a program of root reach nothing past Tor, inside the tunnel or outside', not s['served'] and 'GOT' not in (a, b, c, e), (a, b, c, e, s['served']))
    clean_wire(t, s, 'with VPN: and nothing of it shows on the wire')
    out = t.sh('privos-check 2>&1 | grep -i vpn')
    check('privos-check says that the VPN is on and the firewall lets nothing else out', out.count('VPN') >= 2 and 'FAIL' not in out, out)
    check('the bar has what it shows', t.sh('head -n 2 /run/privos/vpn').split() == ['on', 'world'], t.sh('cat /run/privos/vpn'))
    # ---- the server falls silent
    t.sh('ip netns exec world ip link set wg0 down')
    t.seen(reset=True)
    r = [t.probe(105, wait=5) for _ in range(3)]
    t.sh('systemctl restart tor; sleep 5')
    s = t.seen(reset=True)
    check('the VPN server is silent: nothing gets through', r == ['NOT'] * 3 and not s['served'], (r, s['served']))
    clean_wire(t, s, 'the VPN server is silent: the wire still sees only packets to it, also while Tor starts again')
    t.sh('ip netns exec world ip link set wg0 up; ip netns exec world ip route replace 10.0.0.2/32 dev wg0')
    ok = any(t.probe(105, wait=5) == 'GOT' for _ in range(12))
    check('the server is back: it goes on by itself', ok)
    # ---- the tunnel is gone (somebody deleted it, networkd died)
    t.sh('ip link del vpn0')
    t.seen(reset=True)
    r = t.probe(105, wait=4)
    s = t.seen(reset=True)
    check('the tunnel is gone: nothing gets out past it', r == 'NOT' and not s['served'], (r, s))
    clean_wire(t, s, 'the tunnel is gone: the wire sees nothing of it')
    out = t.sh('privos-check 2>&1 | grep -i vpn')
    check('... and privos-check says so', 'FAIL' in out, out)
    r = t.vpn('on')
    check('switching it on again brings the tunnel back', r.get('ok') and any(t.probe(105, wait=5) == 'GOT' for _ in range(8)), r)
    # ---- an app that uses the VPN instead of Tor (Settings > Apps). Much more about that: tools/appnettest.py
    out = t.app_uses_vpn()
    check('an app may use the VPN after root\'s password', '"ok": true' in out, out)
    t.seen(reset=True)
    out = t.app('tcp', '203.0.113.7', 9001, 5)
    s = t.seen(reset=True)
    check('such an app goes through the VPN, not past it', out == 'GOT' and s['served'].get('tcp from 10.0.0.2') and not s['served'].get('tcp from 192.168.77.10'), (out, s))
    r = t.app('udp', '10.64.0.1', 53, 3), t.app('udp', '192.168.77.1', 53, 3), t.app('udp', '192.168.77.1', 9999, 1)
    s = t.seen(reset=True)
    check('it asks the name server of the VPN, whatever it was told, and reaches nobody on the local network', r == ('GOT', 'GOT', 'NOT') and not s['served'].get('dns of the network'), (r, s))
    clean_wire(t, s, 'the wire sees only the VPN')
    t.sh("su - user -c 'privos-net tor vt'")
    # ---- the next start of the computer
    t.sh('sync')
    t.d.vm.send('reboot\r')
    time.sleep(8)
    t.d.vm.buf = ''
    check('it starts again with the VPN on', t.d.vm.expect(r'privos login:', 150) and t.d.vm.login_root(PW))
    rules = t.sh('nft list chain inet privos output')
    check('after the start: the rules of the VPN are loaded before there is a network', 'oifname "vpn0" meta skuid 105 accept' in rules and '\n\t\tmeta skuid 105 accept' not in rules.replace('\r', ''), rules)
    t.d.put('/tmp/world.py', WORLD)
    t.d.put('/tmp/probe.py', PROBE)
    t.world(client)
    ok = any(t.probe(105, wait=5) == 'GOT' for _ in range(15))
    s = t.seen(reset=True)
    check('after the start: the tunnel comes up by itself when the network is there', ok and s['served'].get('tcp from 10.0.0.2'), s)
    clean_wire(t, s, 'after the start: from the first packet on, the wire has seen only the VPN')
    # ---- a damaged file
    t.sh('cp -p /etc/privos/vpn.conf /root/keep; sed -i "s/^PEER=.*/PEER=damaged/" /etc/privos/vpn.conf; ip link del vpn0; /usr/lib/privos/netmode; nft -f /run/privos/nftables.conf; networkctl reload; sleep 2')
    t.seen(reset=True)
    r = t.probe(105, wait=4)
    s = t.seen(reset=True)
    check('a damaged settings file: nothing gets out, and it is said', r == 'NOT' and not s['served'] and t.sh('cat /run/privos/vpn').strip() == 'broken' and 'FAIL' in t.sh('privos-check 2>&1 | grep -i vpn'), (r, s))
    clean_wire(t, s, 'a damaged settings file: the wire sees nothing')
    t.sh('mv /root/keep /etc/privos/vpn.conf')
    # ---- the brake for wrong passwords
    codes = [t.vpn('off', secret='wrong-%d' % i).get('error') for i in range(6)]
    check('wrong passwords: refused five times, then a pause of a minute', codes == ['bad-password'] * 5 + ['locked'], codes)
    t.sh('rm -f /run/privos/gateway-auth')
    # ---- off, forget
    r = t.vpn('off')
    t.seen(reset=True)
    got = t.probe(105)
    s = t.seen(reset=True)
    check('switched off: Tor connects directly again', r.get('ok') and got == 'GOT' and s['served'].get('tcp from 192.168.77.10') and t.sh('ls /sys/class/net').find('vpn0') < 0, (r, got, s))
    check('switched off: the settings are kept', t.vpn('status').get('set') is True and t.vpn('on').get('ok') is True)
    r = t.vpn('forget')
    check('deleted: no file, no key, no tunnel', r.get('ok') and 'vpn.conf' not in t.sh('ls /etc/privos') and 'privos-vpn/key' not in t.sh('find /run/privos-vpn 2>/dev/null') and t.vpn('status').get('set') is False, r)
    # ---- who may ask
    out = t.sh("printf 'x\\n' | su -s /bin/sh nobody -c 'privos-vpn off --json' 2>&1; printf 'x\\n' | su -s /bin/sh tor -c 'privos-vpn status --json' 2>&1")
    check('nobody but the desktop user can ask', out.count('no-service') == 2, out)


def mullvad(t, client):
    """signing in as a user does it, over HTTPS and with nothing told about certificates: a stand-in sits where Tor's door is"""
    from updatenettest import NAMES, certificates
    account, log = '1234567890123456', lambda: [json.loads(l) for l in t.sh('cat /tmp/mullvad.log 2>/dev/null').splitlines() if l.startswith('[')]
    both = "%s' '%s" % (account, PW)                          # (the number, then root's password: a line each)
    d = tempfile.mkdtemp(prefix='vpntest-')
    try:
        ca, pem = (open(p).read() for p in certificates(d, ['api.mullvad.net']))
    finally:
        shutil.rmtree(d)
    t.sh('systemctl stop tor')
    for path, text in (('/tmp/mullvad.py', MULLVAD), ('/tmp/mullvad.pem', pem), ('/tmp/mullvad-ca.pem', ca), ('/tmp/names.py', NAMES)):
        t.d.put(path, text)
    t.sh('(setsid python3 -I /tmp/mullvad.py %s %s > /tmp/mullvad.err 2>&1 &); (setsid python3 -I /tmp/names.py > /tmp/names.err 2>&1 &); sleep 2' % (t.pub, account))
    t.seen(reset=True)
    r = t.vpn('mullvad', 'Sweden', secret=both)
    check('Mullvad: a server with a certificate that nobody vouches for is refused, and it gets no account number', r.get('error') == 'no-net' and not log(), (r, log(), t.sh('cat /tmp/mullvad.err /tmp/names.err')))
    t.sh('cp /etc/ssl/certs/ca-bundle.crt /tmp/bundle; cat /tmp/mullvad-ca.pem >> /etc/ssl/certs/ca-bundle.crt')
    r = t.vpn('places')
    check('Mullvad: the places, over HTTPS and with the certificates of the system', r.get('places') == [{'country': 'Sweden', 'city': 'Malm\u00f6', 'servers': 1},
          {'country': 'Switzerland', 'city': 'Zurich', 'servers': 1}] and r.get('ports') == [[53, 53], [4000, 51820]], r)
    r = t.vpn('mullvad', 'Sweden', secret=both)
    asked = log()
    key = str(asked[-1][3]) if asked else ''
    t.sh("echo '%s' > /tmp/world.client; sleep 1" % key)

    def alive():
        """the status, as soon as the server has answered"""
        for _ in range(25):
            s = t.vpn('status')
            if s.get('handshake'):
                break
            time.sleep(1)
        return s
    s = alive()
    check('Mullvad: signed in with the account number, the new key is registered, and the tunnel to the server of the list is up', r.get('ok') and len(key) == 44 and s.get('on') and s.get('handshake')
          and (s['name'], s['place'], s['until']) == ('se-mma-wg-001', 'Malm\u00f6, Sweden', '2999-01-01'), (r, s, asked))
    check('Mullvad: asked by the desktop user, under one name, in this order', [a[:3] for a in asked] == [[1000, 'api.mullvad.net', p] for p in ('/public/relays/wireguard/v2', '/www/relays/wireguard/', '/auth/v1/token',
                                                                                                                                                         '/accounts/v1/accounts/me', '/accounts/v1/devices')], asked)
    clean_wire(t, t.seen(reset=True), 'Mullvad: the wire saw nothing of the sign-in, only the tunnel afterwards')
    out = t.sh('grep -rlF %s /home /etc /var /run /tmp 2>/dev/null' % account)
    check('Mullvad: the account number is in no file afterwards', not out.strip(), out)
    # ---- the finer settings. The first one of two servers gets the packets, at a port that belongs to the second one
    r, n = t.vpn('server', 'Zurich', '--entry', 'Malm\u00f6', '--block', 'ads,malware'), len(log())
    s = alive()
    check('Mullvad: two servers in a row: the tunnel goes to the first one and is up', r.get('ok') and s.get('handshake') and (s['name'], s['entry'], s['endpoint'], s['port'], s['dns'])
          == ('ch-zrh-wg-001', 'se-mma-wg-001', '198.51.100.9', 51820, '100.64.0.5'), (r, s))
    out = t.app_uses_vpn()
    t.seen(reset=True)
    r = t.app('udp', '10.64.0.1', 53, 4), t.app('tcp', '203.0.113.7', 9001, 5)
    s = t.seen(reset=True)
    check('Mullvad: an app that uses the VPN asks the name server with the lists', r == ('GOT', 'GOT') and s['served'].get('dns with a list from 10.0.0.2') and not s['served'].get('dns of the VPN'), (out, r, s))
    clean_wire(t, s, 'Mullvad: the wire sees the first server, nothing else')
    t.sh("su - user -c 'privos-net tor vt'; ip netns exec world nft 'add table ip w; add chain ip w p { type nat hook prerouting priority -100; }; add rule ip w p udp dport 53 ip daddr 198.51.100.9 redirect to :51820'")
    r = t.vpn('server', 'Sweden', '--entry', 'no', '--port', '53', '--own')
    t.seen(reset=True)
    s = alive()
    w = t.seen(reset=True)
    check('Mullvad: one server, at another port', r.get('ok') and s.get('handshake') and (s['name'], s['entry'], s['port'], s['dns']) == ('se-mma-wg-001', '', 53, '100.64.0.5'), (r, s))
    clean_wire(t, w, 'Mullvad: the wire sees this port, nothing else', 53)
    check('Mullvad: a port it does not use, a place without a server of its own: refused, and nothing changes', t.vpn('server', 'any', '--port', '54').get('error') == 'port-range'
          and t.vpn('server', 'Zurich', '--own').get('error') == 'no-place' and t.vpn('status').get('port') == 53)
    check('Mullvad: for all this nobody asked it anything', len(log()) == n, log()[n:])
    t.sh('ip netns exec world nft delete table ip w')
    r = t.vpn('forget')
    t.sh("pkill -f /tmp/mullvad.py; pkill -f /tmp/names.py; cp /tmp/bundle /etc/ssl/certs/ca-bundle.crt; echo '%s' > /tmp/world.client; systemctl start tor" % client)


def ui(t, client):
    """import a file in the Settings window, with the mouse and the keyboard, and look at the bar"""
    from PIL import Image
    import theme
    d = t.d
    t.sh('mkdir -p /home/user/Downloads; mv /home/user/world.conf /home/user/Downloads/; chown -R user:user /home/user/Downloads')
    d.start_desktop()
    d.user('privos-shell settings vpn')
    time.sleep(5)
    win = next((c for c in json.loads(d.user('hyprctl clients -j', timeout=20) or '[]') if c.get('title') == 'PrivOS Settings'), None)
    if not check('Settings > VPN: the window is there', win is not None):
        return
    x0 = win['at'][0] + 280

    def cursor():
        m = re.search(r'(-?\d+), *(-?\d+)', d.user('hyprctl cursorpos'))
        return (int(m.group(1)), int(m.group(2))) if m else None

    away = lambda: d.vm.move_to(win['at'][0] + 100, win['at'][1] + win['size'][1] - 40, cursor)       # (the pointer must not lie on a field)
    away()
    d.shot('vpn-page')
    d.vm.move_to(x0 + 300, win['at'][1] + 400, cursor)
    d.vm.wheel(25)
    away()
    f = theme.fields(d.shot('vpn-page-end'), x0, win['at'][1], win['at'][1] + win['size'][1])
    if not check('Settings > VPN: account number, its password, the password for the file: three fields', len(f) == 3, f):
        return
    there = d.vm.click_at(x0 + 60, f[-1], cursor)
    time.sleep(0.5)
    d.vm.type(PW)
    d.vm.key('ret')
    r = {}
    for _ in range(30):
        time.sleep(1)
        r = t.vpn('status')
        if r.get('on') and r.get('handshake'):
            break
    check('Settings > VPN: the file from Downloads is imported with root\'s password', r.get('on') and r.get('name') == 'world' and r.get('handshake'), (there, r))
    time.sleep(6)
    png = d.shot('vpn-on')
    items = theme.bar_items(png)
    w = Image.open(png).width
    check('Settings > VPN: the bar shows Tor\'s state (here: no Tor network behind the VPN)', theme.status(png, (w - 420, 0, w - 120, 22)) in ('green', 'amber'), items)
    d.user('privos-shell settings toggle')
    time.sleep(1)
    d.shot('vpn-desktop')


T.torwait = lambda t, s: any(any(k.startswith('TCP 10.0.0.2 > ') and '203.0.113.7' not in k for k in t.seen()['tunnel']) or time.sleep(3) for _ in range(12))

if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if '--window' not in sys.argv and '--vm' not in sys.argv:
        host()
    if '--host' not in sys.argv:
        vm(args[0], args[1], '--window' in sys.argv)
    print('\nvpntest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED:\n  - %s' % (len(bad), '\n  - '.join(bad))))
    sys.exit(1 if bad else 0)
