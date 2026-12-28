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
    check('without VPN: Tor may leave by any card, and the tunnels are not mentioned', 'meta skuid 105 accept' in o and 'vpn' not in ''.join(o).replace('app_vpn', '') and '0x5' not in ''.join(o).replace('0x5001', '')
          and 'skuid 106' not in off, o)
    # with the VPN every rule that lets something out names the tunnel, the loopback, DHCP or the marked packets to the one server, or it only answers a
    # device in the own network that has opened a connection to a door of this moment (photos from the phone: the set is empty when nothing is open)
    fine = ('oif lo accept', 'ip daddr 127.0.0.0/8 accept', 'udp sport 68 udp dport 67 accept', 'oifname . ip daddr . ip saddr . tcp sport @lan_open ct state established ct direction reply accept',
            'oifname "vpn0" meta skuid 105 accept', 'oifname "vpn0" ct state established,related accept')
    rest = lambda rules: [l for l in rules if l.endswith('accept') and l not in fine]
    check('with VPN: whatever may leave has to go into the tunnel (or is the tunnel, DHCP or the loopback)', rest(n) == ['oifname != "vpn*" meta mark 0x5056 ip daddr 198.51.100.9 udp dport 51820 accept'], rest(n))
    check('with a damaged VPN: not even the packets of a tunnel may leave', not rest(b), b)
    # ---- several servers in a row, with and without DAITA: each tunnel only to its server, and only through the one before it
    for tunnels in (2, 3, 8):
        for daita in (False, True):
            way = [('203.0.113.%d' % i, 3000 + i, keypair()[1]) for i in range(1, tunnels)]
            c = dict(GOOD, WAY=' '.join('%s:%d:%s' % w for w in way), DAITA='yes' if daita else '')
            text = net(c, 'rules').stdout
            r = subprocess.run(['unshare', '--map-root-user', '--net', 'nft', '-c', '-f', '-'], input=text, capture_output=True, text=True) if can else None
            want = ['oifname "vpn1" meta skuid 106 ip daddr 10.64.0.1 tcp dport 1337 accept', 'oifname != "vpn*" meta skuid 106 ip daddr 203.0.113.1 udp dport 3001 accept'] if daita \
                else ['oifname != "vpn*" meta mark 0x5056 ip daddr 203.0.113.1 udp dport 3001 accept']
            for i, (ip, port, _) in enumerate(way[1:] + [('198.51.100.9', 51820, '')], 2):
                want.append('oifname "vpn%d" meta mark 0x%x ip daddr %s udp dport %d accept' % (i - 1, 0x5100 + i, ip, port))
            check('%d tunnels%s: each only to its server, through the one before it, and nothing else' % (tunnels, ' with DAITA' if daita else ''),
                  rest(chain(text)) == want and '@V' not in text and (r is None or r.returncode == 0), (rest(chain(text)), r and r.stderr))
            r = net(c, 'network')
            d = root + '/run/systemd/network/'
            names = ['vpn%d' % i for i in range(1, tunnels)] + ['vpn0']
            dev, files = {n: open('%s20-privos-%s.netdev' % (d, n)).read() for n in names}, {n: open('%s20-privos-%s.network' % (d, n)).read() for n in names}
            at = [w[0] for w in way] + ['198.51.100.9']
            size = [int(re.search(r'MTUBytes=(\d+)', dev[n] + files[n]).group(1)) for n in names]
            check('... %s described for systemd-networkd: size of the packets %s' % ('they are' if tunnels > 2 else 'both are', '%d to %d' % (size[0], size[-1])), sorted(os.listdir(d)) == sorted('20-privos-%s.%s' % (n, e) for n in names for e in ('netdev', 'network'))
                  and size == [1380 - 60 * i for i in range(tunnels)] and size[-1] >= 960 and [n for n in names if 'MTUBytes' in files[n]] == ([names[0]] if daita else []) and all('AllowedIPs=%s/32' % at[i + 1] in dev[n] or (daita and i == 0) for i, n in enumerate(names[:-1]))
                  and 'AllowedIPs=0.0.0.0/0' in dev['vpn0'] and all('To=%s/32' % at[i + 1] in files[n] and 'Table=%d' % (5101 + i) in files[n] for i, n in enumerate(names[:-1]))
                  and 'To=203.0.113.1/32' in files['vpn1'] and priv not in ''.join([*dev.values(), *files.values()]) and all('FirewallMark=0x%x' % (0x5100 + i) in dev[n] for i, n in enumerate(names, 1) if i > 1)
                  and len({l for f in files.values() for l in re.findall(r'To=.*', f)}) == tunnels + daita, (size, dev, files))
            given = root + '/run/privos-vpn/daita'
            if daita:
                check('... the first one is a device for the user privos-vpn, and what it needs is in a file for root', 'Kind=tun' in dev['vpn1'] and 'User=privos-vpn' in dev['vpn1'] and os.stat(given).st_mode & 0o777 == 0o600
                      and open(given).read().split() == ['vpn1', '203.0.113.1', '3001', way[0][2], priv, at[1] + '/32'] and 'IPv4ReversePathFilter=loose' in files['vpn1'] and 'IPv4ReversePathFilter' not in files['vpn0'], dev['vpn1'])
            else:
                check('... all of them the kernel\'s', all('Kind=wireguard' in x for x in dev.values()) and not os.path.exists(given))
    net(dict(GOOD, DAITA='yes'), 'network')
    check('DAITA with one server: the tunnel is vpn0, and it carries everything', open(root + '/run/privos-vpn/daita').read().split() == ['vpn0', '198.51.100.9', '51820', pub, priv, '0.0.0.0/0']
          and 'Kind=tun' in open(root + '/run/systemd/network/20-privos-vpn0.netdev').read() and os.listdir(root + '/run/systemd/network').__len__() == 2)
    k = keypair()[1]
    for what, w in (('no port', '203.0.113.1::' + k), ('a rule in it', '203.0.113.1;accept:51820:' + k), ('a short key', '203.0.113.1:51820:abc='), ('a port that is none', '203.0.113.1:70000:' + k), ('the last server once more', '198.51.100.9:53:' + k),
                    ('the same server twice', ' '.join(['203.0.113.1:51820:' + k] * 2)), ('nine tunnels', ' '.join('203.0.113.%d:51820:%s' % (i, k) for i in range(1, 9))), ('something else', '*')):
        text = net(dict(GOOD, WAY=w), 'rules').stdout
        net(dict(GOOD, WAY=w), 'network')
        check('a damaged way (%s): nothing gets out' % what, not rest(chain(text)) and len(chain(text)) > 5 and open(root + '/run/privos/vpn').read() == 'broken\n' and not os.listdir(root + '/run/systemd/network')
              and not os.listdir(root + '/run/privos-vpn'), rest(chain(text)))
    r = net(GOOD, 'network')
    netdev, network = (open(root + '/run/systemd/network/20-privos-vpn0.' + e).read() for e in ('netdev', 'network'))
    check('the tunnel is described: server, mark, every address', 'Endpoint=198.51.100.9:51820' in netdev and 'FirewallMark=0x5056' in netdev and 'AllowedIPs=0.0.0.0/0' in netdev
          and priv not in netdev and 'Address=10.0.0.2/32' in network and 'SuppressPrefixLength=0' in network, netdev + r.stderr)
    check('the key is in a file of its own that others cannot read', open(root + '/run/privos-vpn/key').read().strip() == priv and os.stat(root + '/run/privos-vpn/key').st_mode & 0o777 == 0o640)
    net(dict(GOOD, PORT='99999'), 'network')
    check('a damaged file takes the tunnel and the key away and says so', open(root + '/run/privos/vpn').read() == 'broken\n' and not os.path.exists(root + '/run/privos-vpn/key')
          and not os.listdir(root + '/run/systemd/network'))
    for what, c in (('a name instead of an address', {'ENDPOINT': 'vpn.example'}), ('a rule hidden in the address', {'ENDPOINT': '1.2.3.4 accept'}), ('no port', {'PORT': ''}), ('port 0', {'PORT': '0'}),
                    ('a short key', {'PEER': 'abc='}), ('an address with a line of its own', {'ADDRESS': '10.0.0.2/32'}), ('a bad extra key', {'PSK': 'x'}), ('300 in the address', {'ENDPOINT': '300.1.1.1'})):
        rules = chain(net({**GOOD, **c}, 'rules').stdout)
        check('damaged (%s): nothing gets out' % what, len(rules) > 5 and not rest(rules), rules)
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

    T, N = {'endpoint': '203.0.113.1', 'port': 443, 'peer': keypair()[1]}, {'name': 'de-ber-wg-001', 'place': 'Berlin, Germany', 'tunnel': 0}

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
             ('name', 'x' * 61, 'bad-name'), ('place', 'a\nKEY=', 'bad-name'), ('place', 5, 'bad-name'), ('way', 'x', 'bad-request'), ('way', ['x'], 'bad-request'), ('way', [T], 'bad-request'), ('hops', [dict(N, tunnel=1)], 'bad-request'),
             ('hops', {'a': 1}, 'bad-request'), ('until', 'soon', 'bad-request'), ('until', '2027-01-31\nON=no', 'bad-request'), ('until', 20270131, 'bad-request'), ('op', 'rules', 'bad-request'), ('op', None, 'bad-request')]
    wrong = [(k, v, ask(**{k: v})) for k, v, e in tries if ask(**{k: v}) != e]
    # (a way of two tunnels, and one thing wrong with it)
    for w, n1, e in ((dict(T, endpoint='198.51.100.9'), N, 'bad-endpoint'), (dict(T, endpoint='x'), N, 'bad-endpoint'), (dict(T, port=0), N, 'bad-port'), (dict(T, peer='x'), N, 'bad-key'), (T, dict(N, name='a\nON=no'), 'bad-name'),
                    (T, dict(N, place='a\nKEY='), 'bad-name'), (T, dict(N, tunnel=1), 'bad-request'), (T, dict(N, tunnel=2), 'bad-request'), (T, dict(N, tunnel=True), 'bad-request'), (T, dict(N, tunnel='0'), 'bad-request'), (T, {}, 'bad-request')):
        tries.append(0)
        if ask(way=[w], hops=[n1]) != e:
            wrong.append((w, n1, ask(way=[w], hops=[n1])))
    tries += [0] * 3
    wrong += [x for x in (ask(way=[dict(T, endpoint='203.0.113.%d' % i) for i in range(8)], hops=[dict(N, tunnel=i) for i in range(8)]), ask(hops=[N, N]), ask(way=[T], hops=[N, N, N])) if x != 'bad-request']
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
    M = dict(N, name='se-mma-wg-001', place='Malmö, Sweden')
    ask(op='server', name='fi-hel-wg-201', place='Helsinki, Finland', port=3494, hops=[M], dns='100.64.0.3')
    c, s = h.config(), h.status()
    check('root side: two servers in a row in one tunnel, and another name server', s['hops'] == [M] and s['name'] == 'fi-hel-wg-201' and 'WAY' not in c and c['DNS'] == s['dns'] == '100.64.0.3' and c['ENDPOINT'] == s['endpoint'] == '198.51.100.9'
          and c['PORT'] == '3494' and s['port'] == 3494 and s['chosen_port'] == 0 and c['KEY'] == priv and s['tunnels'] == [0] and s['daita'] == '', (c, s))
    ask(op='server', name='fi-hel-wg-201', place='Helsinki, Finland', port=3494, way=[T], hops=[N, dict(M, tunnel=1)], daita=True, dns='100.64.0.3')
    c, s = h.config(), h.status()
    check('root side: three in a row, two tunnels, with DAITA', c['WAY'] == '203.0.113.1:443:' + T['peer'] and s['hops'] == [N, dict(M, tunnel=1)] and (s['endpoint'], s['port'], s['chosen_port']) == ('203.0.113.1', 443, 443)
          and s['tunnels'] == [0, 0] and s['daita'] == 'asking' and c['DAITA'] == 'yes' and '\n' not in c['HOPS'], (c, s))
    h.DAITA_STATE = tmp + '/daita-state'
    for text, want in (('{"what": "on", "handshake": 5, "rx": 7, "tx": 8, "extra": 9}', ('on', [5, 0], 9)), ('{"what": "refused"}', ('asking', [0, 0], 0)), ('[]', ('asking', [0, 0], 0)), ('', ('asking', [0, 0], 0))):
        open(h.DAITA_STATE, 'w').write(text)
        s = h.status()
        check('root side: what vpn-daita says (%s) is in the status' % (text[:14] or 'nothing'), (s['daita'], s['tunnels'], s['extra']) == want, s)
    ask(op='off')
    check('root side: ... switched off it is remembered', h.status()['daita'] == 'off' and h.status()['tunnels'] == [])
    ask(op='server', dns='', port=53)
    c, s = h.config(), h.status()
    check('root side: ... and one again, without; the name server stays when nothing is said about it', not {'HOPS', 'WAY', 'DAITA'} & set(c) and c['DNS'] == '100.64.0.3' and s['hops'] == [] and s['daita'] == '' and s['chosen_port'] == s['port'] == 53, c)
    # (what an older PrivOS has written)
    open(h.CONF, 'w').write('ON=yes\nNAME=se-mma-wg-001\nPLACE=Malmö, Sweden\nENTRY=x\nENDPOINT=198.51.100.9\nPORT=51820\nPEER=%s\nADDRESS=10.0.0.2\nDNS=10.64.0.1\nKEY=%s\n' % (pub, priv))
    s = h.status()
    check('root side: the settings of an older PrivOS go on working', s['on'] and s['set'] and (s['name'], s['endpoint'], s['port'], s['chosen_port'], s['hops']) == ('se-mma-wg-001', '198.51.100.9', 51820, 0, []), s)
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
    FAR = 40                                                  # so many servers are in Tokyo; the half of them has DAITA, and the last ten have no port as the second one of two
    RELAYS = {'locations': {'jp-tyo': {'country': 'Japan', 'city': 'Tokyo'}, 'se-mma': {'country': 'Sweden', 'city': 'Malmö', 'latitude': 55.6, 'longitude': 13.0}, 'fi-hel': {'country': 'Finland', 'city': 'Helsinki', 'latitude': 60.1, 'longitude': 24.9}},
              'wireguard': {'relays': [
                  {'hostname': 'se-mma-wg-001', 'location': 'se-mma', 'active': True, 'owned': True, 'provider': 'x', 'ipv4_addr_in': '198.51.100.9', 'include_in_country': True, 'weight': 100, 'public_key': pub, 'ipv6_addr_in': '2001:db8::1'},
                  {'hostname': 'se-mma-wg-002', 'location': 'se-mma', 'active': False, 'owned': True, 'provider': 'x', 'ipv4_addr_in': '198.51.100.8', 'include_in_country': True, 'weight': 100, 'public_key': pub, 'ipv6_addr_in': '2001:db8::2'},
                  {'hostname': 'fi-hel-wg-201', 'location': 'fi-hel', 'active': True, 'owned': False, 'provider': 'y', 'ipv4_addr_in': '198.51.100.10', 'include_in_country': True, 'weight': 500, 'public_key': pub2, 'ipv6_addr_in': '2001:db8::3'},
                  *({'hostname': 'jp-tyo-wg-%03d' % i, 'location': 'jp-tyo', 'active': True, 'owned': False, 'ipv4_addr_in': '203.0.113.%d' % i, 'weight': 1, 'public_key': pub2} for i in range(1, FAR + 1))],
                  'port_ranges': [[53, 53], [4000, 33433], [33565, 51820]], 'ipv4_gateway': '10.64.0.1', 'ipv6_gateway': 'fc00::1'}}
    # (the list of the website; one of its entries is odd)
    HOPS = [{'hostname': 'se-mma-wg-001', 'country_code': 'se', 'multihop_port': 3001, 'owned': True, 'pubkey': pub, 'daita': True}, {'hostname': 'fi-hel-wg-201', 'multihop_port': 3494, 'pubkey': pub2, 'daita': False},
            {'hostname': 'xx-odd', 'multihop_port': None}, *({'hostname': 'jp-tyo-wg-%03d' % i, 'multihop_port': 4000 + i if i <= FAR - 10 else 0, 'daita': i % 2 == 0} for i in range(1, FAR + 1))]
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
    r = c.mullvad(ACC, 'root-pw', ['sweden'])
    posts = [s for s in seen if s[0] == 'POST']
    check('Mullvad: the set-up ends in one request to the root side', r == {'ok': True} and [t['op'] for t in told] == ['key', 'set'] and told[1]['name'] == 'se-mma-wg-001' and told[1]['place'] == 'Malmö, Sweden'
          and told[1]['endpoint'] == '198.51.100.9' and told[1]['address'] == '10.0.0.2' and told[1]['dns'] == '10.64.0.1' and told[1]['port'] == 51820 and told[1]['password'] == 'root-pw' and 'key' not in told[1]
          and told[1]['until'] == '2999-01-31' and told[1]['hops'] == told[1]['way'] == [] and told[1]['daita'] is False, told)
    check('Mullvad: the account number goes to the token request only, the key to the device request', posts[0][1:3] == ('/auth/v1/token', {'account_number': '1234567890123456'})
          and posts[1][1:3] == ('/accounts/v1/devices', {'pubkey': pub, 'hijack_dns': False}) and posts[1][3].get('Authorization') == 'Bearer mva_token' and len(posts) == 2, posts)
    left = b''.join(open(os.path.join(d, n), 'rb').read() for d, _, ns in os.walk(tmp + '/cache') for n in ns)
    check('Mullvad: neither the account number nor a password is stored', b'1234567890123456' not in left and b'root-pw' not in left and len(left) > 100)
    n = len([s for s in seen if s[0] == 'GET'])
    relays = lambda: c.read_relays(c.lists())
    pick = lambda *wants, **kw: [r['name'] for r in c.pick(relays(), wants, **kw)]
    check('Mullvad: the list is asked for once a day only', [p['country'] for p in c.places(relays())] == ['Finland', 'Japan', 'Sweden'] and len([s for s in seen if s[0] == 'GET']) == n)
    names = {pick(w)[0] for w in ('Malmö', 'malmö, sweden', 'SE-MMA-WG-001', 'Sweden')}
    check('Mullvad: a place can be a city, a country or a server; one that is switched off is never taken', names == {'se-mma-wg-001'} and not [n for _ in range(80) for n in pick('any') if n not in {r['name'] for r in relays()}], names)
    names = [pick('any')[0] for _ in range(400)]
    check('Mullvad: which one is chance, and those that can carry more come more often', len(set(names)) > 4 and names.count('fi-hel-wg-201') > names.count('se-mma-wg-001') > 10, {n: names.count(n) for n in set(names)})
    check('Mullvad: a place without a server', c_stop(c, lambda: pick('Atlantis')) == 'no-place' == c_stop(c, lambda: pick('any', 'Atlantis', 'any')))
    # ---- two in a row, ports, what is blocked
    r = c.route(['Sweden', 'Finland'])
    MALMO, HEL = {'name': 'se-mma-wg-001', 'place': 'Malmö, Sweden'}, {'name': 'fi-hel-wg-201', 'place': 'Helsinki, Finland'}
    check('two in a row share a tunnel: the packets go to the first server, at the port of the second one, whose key they have', r == {
        **HEL, 'peer': pub2, 'endpoint': '198.51.100.9', 'port': 3494, 'hops': [dict(MALMO, tunnel=0)], 'way': [], 'daita': False}, r)
    r = c.route(['Sweden', 'Finland', 'jp-tyo-wg-007'])
    check('three in a row: the third one has a tunnel in the tunnel', r == {'name': 'jp-tyo-wg-007', 'place': 'Tokyo, Japan', 'peer': pub2, 'endpoint': '203.0.113.7', 'port': 51820, 'daita': False,
                                                                              'hops': [dict(MALMO, tunnel=0), dict(HEL, tunnel=0)], 'way': [{'endpoint': '198.51.100.9', 'port': 3494, 'peer': pub2}]}, r)
    r = c.route(['Sweden', 'Finland', 'jp-tyo-wg-007'], port=4000)
    check('... with a port of one\'s own, the first server has a tunnel for itself', r['way'] == [{'endpoint': '198.51.100.9', 'port': 4000, 'peer': pub}] and (r['endpoint'], r['port'], r['peer']) == ('198.51.100.10', 4007, pub2)
          and [h['tunnel'] for h in r['hops']] == [0, 1] and r['name'] == 'jp-tyo-wg-007', r)
    r = c.route(['Sweden', 'Finland'], daita=True)
    check('... with DAITA too', r['way'] == [{'endpoint': '198.51.100.9', 'port': 51820, 'peer': pub}] and (r['endpoint'], r['port'], r['daita']) == ('198.51.100.10', 51820, True) and [h['tunnel'] for h in r['hops']] == [0], r)
    r = c.route(['Tokyo'], daita=True)
    check('DAITA with one server: one that has it', r['way'] == r['hops'] == [] and all(int(c.route(['Tokyo'], daita=True)['name'][-3:]) % 2 == 0 for _ in range(30))
          and all(int(c.route(['Tokyo', 'any'], daita=True)['hops'][0]['name'][-3:]) % 2 == 0 for _ in range(30)))
    check('... a place that has none', c_stop(c, lambda: c.route(['Finland'], daita=True)) == 'no-daita' == c_stop(c, lambda: c.route(['Finland', 'any'], daita=True)) and c.route(['any', 'Finland'], daita=True)['name'] == HEL['name']
          and c_stop(c, lambda: c.route(['Atlantis'], daita=True)) == 'no-place')
    check('a server without a port as the second one has a tunnel for itself', [h['tunnel'] for h in c.route(['Sweden', 'jp-tyo-wg-039', 'Finland'])['hops']] == [0, 1] and c.route(['Sweden', 'jp-tyo-wg-039'])['port'] == 51820)
    many = [c.route(['any'] * 8) for _ in range(40)]
    check('never the same one twice', c_stop(c, lambda: c.route(['Sweden', 'Sweden'])) == 'no-place' and all(len({h['name'] for h in r['hops']} | {r['name']}) == 8 for r in many))
    check('... and if there is a way to give every place a server, it is found', all([h['name'] for h in r['hops']][1::2] + [r['name']] == ['se-mma-wg-001', 'fi-hel-wg-201', 'jp-tyo-wg-001']
          for r in (c.route(['any', 'Sweden', 'any', 'Finland', 'Tokyo', 'jp-tyo-wg-001']) for _ in range(30))) and c_stop(c, lambda: c.route(['any', 'Finland', 'Sweden', 'Finland'])) == 'no-place'
          and len(c.route(['Tokyo'] * 8)['hops']) == 7)
    r = c.route(['jp-tyo-wg-%03d' % i for i in range(1, 17)])
    check('as many as fit: 16 servers in 8 tunnels, and one more is too many', len(r['way']) == 7 and len(r['hops']) == 15 and [h['tunnel'] for h in r['hops']] == [i // 2 for i in range(15)]
          and c_stop(c, lambda: c.route(['jp-tyo-wg-%03d' % i for i in range(1, 18)])) == 'too-many' and len(c.route(['jp-tyo-wg-%03d' % i for i in range(1, 16)], port=4000)['way']) == 7
          and c_stop(c, lambda: c.route(['jp-tyo-wg-%03d' % i for i in range(1, 17)], daita=False, port=4000)) == 'too-many')
    check('a port of theirs is taken, another one is refused', c.route(['Sweden'], port=53)['port'] == 53 and c.route(['Sweden'], port=4000)['port'] == 4000 and c.route(['Sweden'])['port'] == 51820
          and c_stop(c, lambda: c.route(['Sweden'], port=443)) == 'port-range')
    check('only servers that belong to Mullvad', {c.route(['any'], own=True)['name'] for _ in range(40)} == {'se-mma-wg-001'} and c_stop(c, lambda: c.route(['Finland'], own=True)) == 'no-place')
    names = lambda r: [h['name'] for h in r['hops']] + [r['name']]
    keep = ['jp-tyo-wg-005', 'fi-hel-wg-201', 'jp-tyo-wg-020']
    check('the servers of now stay where they fit', {names(c.route(['any'], keep=['fi-hel-wg-201']))[0] for _ in range(20)} == {'fi-hel-wg-201'} and c.route(['Sweden'], keep=keep)['name'] == 'se-mma-wg-001'
          and all(names(c.route(['any'] * 4, keep=keep))[:3] == keep for _ in range(20)) and all(names(c.route(['Tokyo', 'Sweden', 'any'], keep=keep)) == [keep[0], 'se-mma-wg-001', keep[2]] for _ in range(20))
          and names(c.route(['any', 'any'], keep=['-', 'fi-hel-wg-201', 'x']))[1] == 'fi-hel-wg-201')
    check('... and give way when another place has only this one', names(c.route(['any', 'Finland'], keep=['fi-hel-wg-201']))[1] == 'fi-hel-wg-201' and names(c.route(['any', 'any'], daita=True, keep=['fi-hel-wg-201', 'se-mma-wg-001']))[1] == 'se-mma-wg-001')
    check('what is blocked is in the address of the name server', c.dns_of([]) == '10.64.0.1' and c.dns_of(['ads']) == '100.64.0.1' and c.dns_of(['trackers', 'ads', 'ads']) == '100.64.0.3' and c.dns_of(c.BLOCKS) == '100.64.0.63'
          and c_stop(c, lambda: c.dns_of(['ads', 'cats'])) == 'no-block' and c.blocks('100.64.0.5') == ['ads', 'malware'] and c.blocks('10.64.0.1') == [] and c.blocks('100.64.0.64') is None and c.blocks('100.64.0.0') is None
          and c.blocks('9.9.9.9') is None and c.blocks('') is None)
    now.update(set=True, on=True, name='fi-hel-wg-201', place='Helsinki, Finland', dns='100.64.0.3', port=53, chosen_port=53, hops=[], daita='')
    r = c.another(['Sweden'], {})
    check('another server: the port and what is blocked stay as they are', r['op'] == 'server' and r['name'] == 'se-mma-wg-001' and r['port'] == 53 and r['dns'] == '100.64.0.3' and r['hops'] == [] and not r['daita'], r)
    now.update(hops=[dict(MALMO, tunnel=0)], port=51820, chosen_port=0, daita='on')
    r = c.another(['any', 'any'], {'block': [], 'keep': True})
    check('... DAITA too, and with --keep the servers', r['daita'] and r['hops'] == [dict(MALMO, tunnel=0)] and r['name'] == 'fi-hel-wg-201' and len(r['way']) == 1 and r['port'] == 51820 and r['dns'] == '10.64.0.1', r)
    r = c.another(['Finland'], {'daita': False})
    check('... and one server without it, when that is said', not r['daita'] and r['hops'] == r['way'] == [] and r['name'] == 'fi-hel-wg-201' and r['port'] == 51820 and r['endpoint'] == '198.51.100.10', r)
    now.update(dns='9.9.9.9')
    check('a VPN of another provider: it is said, nothing is changed', c_stop(c, lambda: c.another(['Sweden'], {})) == 'not-mullvad')
    now.update(set=False, dns='')
    check('... and without a VPN too', c_stop(c, lambda: c.another(['Sweden'], {})) == 'not-set')
    check('the options of the command line', c.options(['server', 'Malmö', 'any', '--port', 'auto', '--block', 'ads, Trackers', '--own', '--keep', '--daita', 'on']) == (['server', 'Malmö', 'any'],
          {'port': 0, 'block': ['ads', 'trackers'], 'own': True, 'keep': True, 'daita': True}) and c.options(['server', 'x', '--daita', 'off', '--block', 'none', '--port', '53']) == (['server', 'x'], {'daita': False, 'block': [], 'port': 53})
          and c.options(['server', 'x', '--now', 'a,-,b'])[1] == {'keep': ['a', '-', 'b']} and c.options(['server', 'x', '--port', '0']) is None and c.options(['server', 'x', '--port']) is None and c.options(['server', '--hello']) is None and c.options(['server', 'x', '--daita', 'maybe']) is None)
    show = lambda **kw: c.show({'mode': 'standalone', 'set': True, 'on': True, 'now': 1000, 'handshake': 990, 'rx': 1, 'tx': 1, 'dns': '10.64.0.1', 'hops': [MALMO], **HEL, 'daita': '', **kw})
    check('what the command says about it', 'se-mma-wg-001 in Malmö, Sweden > fi-hel-wg-201 in Helsinki, Finland. Last sign of life 10 seconds' in show() and 'with DAITA' in show(daita='on') and 'gives no DAITA' in show(daita='refused')
          and 'has not answered' in show(handshake=0, daita='asking') and 'is off' in show(on=False) and 'blocks ads' in show(dns='100.64.0.1'), (show(), show(daita='refused')))
    import contextlib, io
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        codes = [c.main(a) for a in (['--help'], ['server'], ['server', 'x', '--cached'], ['on', '--port', '53'], ['places', '--own'], ['import', 'x', 'y'], ['nonsense'], ['server', 'x', '--port', 'abc'])]
    check('... and wrong ones only get the explanation', codes == [0] + [1] * 7 and said.getvalue().count('privos-vpn - a WireGuard VPN') == 8 and not [t for t in told if t['op'] == 'server'], codes)
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        c.main(['places', '--json'])
    r = json.loads(said.getvalue())
    check('the list for Settings: places, servers, ports', r['ok'] and len(r['servers']) == FAR + 2 and r['servers'][0]['name'] == 'fi-hel-wg-201' and not r['servers'][0]['daita']
          and r['servers'][-1] == {'name': 'se-mma-wg-001', 'country': 'Sweden', 'city': 'Malmö', 'own': True, 'daita': True}
          and r['ports'] == [[53, 53], [4000, 33433], [33565, 51820]], r)
    told.clear()
    c.mullvad(ACC, 'root-pw', ['Malmö', 'Finland'], block=['ads', 'malware'])
    check('Mullvad: set up with two servers and lists at once', told[-1]['hops'] == [dict(MALMO, tunnel=0)] and told[-1]['name'] == 'fi-hel-wg-201' and told[-1]['dns'] == '100.64.0.5' and told[-1]['port'] == 3494, told[-1])
    told.clear()
    mode['until'] = '2020-01-01T00:00:00+00:00'
    check('Mullvad: an account without time is said, no key is registered', c_stop(c, lambda: c.mullvad(ACC, 'root-pw', ['any'])) == 'no-time' and not told, told)
    for what, v in (('says nothing about the time', None), ('says it in another way', 'soon')):
        mode['until'] = v
        told.clear()
        check('Mullvad: an account that %s is set up all the same' % what, c.mullvad(ACC, 'root-pw', ['any']) == {'ok': True} and told[-1]['until'] == '', told)
    # the list of the website is not there: everything else works, DAITA does not
    os.unlink(c.CACHE)
    mode['hops'] = None
    r = c.route(['Sweden', 'Finland'])
    check('without the list of the website: two in a row are two tunnels, and DAITA is refused; nothing is stored that would stay wrong', r['hops'] == [dict(MALMO, tunnel=0)] and len(r['way']) == 1 and r['port'] == 51820
          and c_stop(c, lambda: c.route(['Sweden'], daita=True)) == 'answer', r)
    mode['hops'] = HOPS
    check('... and as soon as it is there again, it works', c.route(['Sweden'], daita=True)['daita'] and c.route(['Sweden', 'Finland'])['way'] == [])
    os.utime(c.CACHE, (1, 1))
    n = len(seen)
    check('an old list is good enough to look at', len(c.read_relays(c.lists(cached=True))) == FAR + 2 and len(seen) == n)
    old = json.load(open(c.CACHE))
    del old['daita']
    json.dump(old, open(c.CACHE, 'w'))
    check('... but not one from an older PrivOS, which says nothing about DAITA', c_stop(c, lambda: c.lists(cached=True)) == 'no-net' and len(seen) == n)
    os.unlink(c.CACHE)
    check('... but nobody is asked for that', c_stop(c, lambda: c.lists(cached=True)) == 'no-net' and len(seen) == n)
    relays()
    mode['until'] = '2999-01-31T10:00:00+00:00'
    told.clear()
    for what, k, v, want in (('an unknown account', 'account', 'unknown', 'account'), ('an unknown account (the newer form of the answer)', 'account', 'problem', 'account'), ('a server in trouble', 'account', 'busy', 'no-net'),
                             ('five devices already', 'device', 'many', 'devices'), ('an answer without an address', 'device', 'odd', 'answer')):
        mode[k] = v
        got = c_stop(c, lambda: c.mullvad(ACC, 'root-pw', ['any']))
        check('Mullvad: %s is said clearly, nothing is set' % what, got == want and not [t for t in told if t['op'] == 'set'], got)
        mode[k] = 'ok'
    check('Mullvad: a number that cannot be one is not even sent', c_stop(c, lambda: c.mullvad('12345', 'x', ['any'])) == 'number')
    os.unlink(c.CACHE)
    for what, o in (('is not JSON', b'<html>hello'), ('has other fields', {'countries': []}), ('is empty', {'locations': {}, 'wireguard': {'relays': []}}), ('has a bad address', {'locations': RELAYS['locations'], 'wireguard': {'relays': [
            dict(RELAYS['wireguard']['relays'][0], ipv4_addr_in='nonsense')]}})):
        mode['relays'] = o
        check('Mullvad: a list that %s is refused' % what, c_stop(c, relays) == 'answer')
    srv.shutdown()
    srv.server_close()
    check('Mullvad: not reachable', c_stop(c, relays) == 'no-net')
    texts = open(LFS + '/branding/shell/Vpn.qml', encoding='utf-8').read()
    codes = set(re.findall(r"Stop\('([a-z-]+)'", open(LFS + '/branding/vpn/client.py').read())) | set(re.findall(r"Refuse\('([a-z-]+)'", open(LFS + '/branding/vpn/handler.py').read())) - {'bad-', 'bad-request'}
    check('every reason has its words in the terminal and in Settings', not [k for k in codes if k not in c.WORDS] and not [k for k in codes if '"%s"' % k not in texts and k != 'not-set'],
          [k for k in codes if k not in c.WORDS or '"%s"' % k not in texts])


# DAITA: the program and its service (vpn-daita, as a user without rights) in a network of their own; at the other end the same program plays Mullvad's server
MACHINE = r'''
import base64, struct, subprocess, sys, threading, time, zlib
def machine(low, high):
    """what a server of Mullvad hands out: when to send dummies (maybenot 2: "02", then base64 of zlib of bincode). This one: from the first packet on, one every low..high microseconds"""
    num = lambda n: bytes([n]) if n < 251 else b'\xfd' + struct.pack('<Q', n)
    state = lambda action, moves: action + b'\0\0' + b''.join(b'\1' + num(1) + num(moves[e]) + struct.pack('<f', 1) if e in moves else b'\0' for e in range(13))
    send = b'\1' + num(1) + b'\0\0' + num(0) + struct.pack('<4d', low, high, 0, 0) + b'\0'
    raw = num(1 << 40) + struct.pack('<d', 0) + num(0) + struct.pack('<d', 0) + num(2) + state(b'\0', {0: 1, 3: 1}) + state(send, {4: 1})
    return '02' + base64.b64encode(zlib.compress(raw, 9)).decode()
def answer(*machines, most=(0.5, 0.5)):
    """... in the answer of its service (protobuf)"""
    n = lambda x: bytes([x]) if x < 128 else bytes([x & 127 | 128]) + n(x >> 7)
    b = b''.join(b'\x0a' + n(len(m)) + m.encode() for m in machines) + b'\x11' + struct.pack('<d', most[0]) + b'\x19' + struct.pack('<d', most[1])
    return b'\x12' + n(len(b)) + b
M = machine(1000, 20000)
class Server:
    """the WireGuard of a server that has DAITA, in a network of its own (keys in hexadecimal digits). It knows the computer's own key; new ones it learns from its service"""
    new = None
    def __init__(self, tool, net, private, client):
        self.net, self.client, self.lock = net, client, threading.Lock()
        self.p = subprocess.Popen(['ip', 'netns', 'exec', net, tool, 'wg0'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.ask('set=1', 'private_key=' + private, 'listen_port=51820', 'public_key=' + client, 'allowed_ip=10.0.0.2/32')
        sh('ip -n {0} addr add 10.64.0.1/24 dev wg0; ip -n {0} link set wg0 mtu 1380 up; ip -n {0} route add 10.0.0.2/32 dev wg0'.format(net))
    def ask(self, *lines):
        for _ in range(50):                                  # (for a moment the port can still belong to the connection before)
            with self.lock:
                self.p.stdin.write('\n'.join(lines) + '\n\n'); out = []
                while (l := self.p.stdout.readline().strip()): out.append(l)
            if out[-1:] != ['errno=22']: return out
            time.sleep(0.1)
        sys.exit('the server does not take it')
    def knows(self, key=None):
        """from now on it knows this new key; without one: only the computer's own"""
        if self.new: self.ask('set=1', 'public_key=' + self.new, 'remove=true')
        self.new = key
        who = ['public_key=' + (key or self.client), 'replace_allowed_ips=true', 'allowed_ip=10.0.0.2/32']
        self.ask('set=1', *who, *(('daita_enable=1', 'daita_machine=' + M, 'daita_max_delayed_packets=1024', 'daita_min_delay_capacity=50') if key else ()))
    def own(self):
        """when the computer last shook hands with its own key"""
        who, at = '', 0
        for line in self.ask('get=1'):
            k, _, v = line.partition('=')
            if k == 'public_key': who = v
            if k.startswith('last_handshake') and who == self.client: at += int(v) / (1e9 if k.endswith('nsec') else 1)
        return at
    def stop(self): self.p.kill(); self.p.wait(); sh('ip -n %s link del wg0' % self.net, False)
'''
DAITA = MACHINE + r'''
import collections, json, os, socket
HERE = sys.argv[1]
TOOL = '/run/t/privos-daita'
def sh(c, must=True):
    r = subprocess.run(c, shell=True, capture_output=True, text=True)
    if must and r.returncode: sys.exit('%s: %s%s' % (c, r.stdout, r.stderr))
    return r.stdout
def say(what, ok, detail=''): print(json.dumps([what, bool(ok), str(detail)]), flush=True)
sh('mount -t tmpfs none /run; mkdir -p /run/t /run/privos-daita /run/cred /run/netns; install -m755 %s/privos-daita %s/daita.py %s/daita-service /run/t/; chown 106:106 /run/privos-daita' % (HERE, HERE, HERE))
sh('ip link set lo up; ip netns add srv; ip -n srv link set lo up; ip link add eth0 type veth peer name eth0 netns srv; ip addr add 192.0.2.2/24 dev eth0; ip link set eth0 up; '
   'ip -n srv addr add 192.0.2.1/24 dev eth0; ip -n srv link set eth0 up')
# (as systemd-networkd makes it)
sh('ip tuntap add dev vpn0 mode tun user 106; ip addr add 10.0.0.2/32 dev vpn0; ip link set vpn0 mtu 1380 up; ip route add default dev vpn0 table 5056; ip rule add to 192.0.2.1 table main priority 80; ip rule add table 5056 priority 100')
key = lambda: subprocess.run([TOOL, '--key'], capture_output=True, text=True).stdout.split()
b64 = lambda h: base64.b64encode(bytes.fromhex(h)).decode()
mine, its, seen, lock = key(), key(), [], threading.Lock()
mode, questions = {'answer': answer(M)}, []
def service():
    s = socket.socket(socket.AF_UNIX); s.bind('/run/t/ask'); s.listen()
    while True:
        c, _ = s.accept(); q = c.recv(65536); questions.append(q); a = mode['answer']
        c.sendall(b'+' + a if a is not None else b'-'); c.close()
        if a is not None:
            time.sleep(0.2)
            server.knows(q[36:68].hex())
threading.Thread(target=service, daemon=True).start()
HAND = "import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect('/run/t/ask'); s.sendall(sys.stdin.buffer.read()); a=s.makefile('rb').read(); sys.stdout.buffer.write(a[1:]); sys.exit(a[:1] != b'+')"
def serve():
    global server, web
    server = Server(TOOL, 'srv', its[0], mine[1])
    web = subprocess.Popen(['ip', 'netns', 'exec', 'srv', '/run/t/daita-service', '10.64.0.1:1337', sys.executable, '-I', '-c', HAND])
serve()
def listen():
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)); s.bind(('eth0', 0))
    while True:
        p, a = s.recvfrom(65536)
        if p[12:14] == b'\x08\x00':
            with lock: seen.append((a[2] == 4, len(p) - 14, p[23], p[14 + 20 + 8:14 + 20 + 9]))
threading.Thread(target=listen, daemon=True).start()
def wire(seconds, do=''):
    """what goes over the line meanwhile"""
    with lock: seen.clear()
    end = time.monotonic() + seconds; out = sh(do, False) if do else ''
    time.sleep(max(0, end - time.monotonic()))
    with lock: return list(seen), out
def go(peer=None):
    server.knows()                                           # (Mullvad\'s do that by themselves when they hear from this key again)
    open('/run/cred/settings', 'w').write('vpn0 192.0.2.1 51820 %s %s 0.0.0.0/0\n' % (b64((peer or its)[1]), b64(mine[0]))); sh('chmod 755 /run/cred; chmod 644 /run/cred/settings; rm -f /run/privos-daita/state')
    return subprocess.Popen(['setpriv', '--reuid=106', '--regid=106', '--clear-groups', '--inh-caps=-all', '--bounding-set=-all', '--no-new-privs', sys.executable, '-I', '/run/t/daita.py'],
                            env={'CREDENTIALS_DIRECTORY': '/run/cred', 'PATH': '/usr/bin'}, stderr=open('/run/t/log', 'w'))
def state():
    try: return json.load(open('/run/privos-daita/state'))
    except (OSError, ValueError): return {}
def until(what, wait):
    began = time.monotonic()
    while time.monotonic() - began < wait:
        if state().get('what') == what: return round(time.monotonic() - began, 1)
        time.sleep(0.05)
def end(p): p.kill(); p.wait(); time.sleep(0.3)
UP = 'ping -c 5 -i 0.2 -W 1 10.64.0.1; ping -c 3 -i 0.2 -W 1 -s 1300 10.64.0.1'
p = go(); took = until('on', 30); q = questions[-1] if questions else b''
say('DAITA: a program without any rights has the tunnel up after %s seconds' % took, took, (state(), open('/run/t/log').read()))
say('DAITA: it asks as Mullvad\'s own app does: its key, a new one, version 2', len(q) == 74 and q[:2] == b'\x0a\x20' and q[2:34].hex() == mine[1] and q[34:36] == b'\x12\x20' and q[68:] == b'\x2a\4\x08\2\x10\2' and len(questions) == 1, q.hex())
w, out = wire(4, UP)
sizes = [collections.Counter(n for o, n, proto, kind in w if o == way and proto == 17 and kind == b'\4') for way in (True, False)]
say('DAITA: everything goes through it, small and big packets', out.count('ttl=') == 8, out)
say('DAITA: every packet on the line has the same size, in both directions', all(set(s) == {1440} for s in sizes), sizes)
quiet = [len([1 for o, n, proto, kind in wire(3)[0] if o == way and n == 1440]) for way in (True, False)]
say('DAITA: ... and there are dummies when nobody does anything (%d out, %d in, in 3 seconds)' % tuple(quiet), min(quiet) > 60, quiet)
time.sleep(5); s = state()
say('DAITA: what it says about itself', s.get('what') == 'on' and abs(time.time() - s['handshake']) < 60 and 0 < s['extra'] <= s['rx'] + s['tx'], s)
say('DAITA: nobody else can look into it', oct(os.stat('/proc/%d' % p.pid).st_uid) == oct(106) and mine[0] not in sh('cat /proc/*/cmdline', False))
# the server starts anew and has forgotten the new key
server.stop(); web.kill(); web.wait(); serve(); n = len(questions); began = time.monotonic()
sh('ping -c 60 -i 0.2 -s 200 -W 1 10.64.0.1 | tail -n 1', False)
while len(questions) == n and time.monotonic() - began < 90: time.sleep(0.2)
took = time.monotonic() - began
while state().get('what') != 'on' and time.monotonic() - began < 120: time.sleep(0.1)
say('DAITA: the server has forgotten the key: it asks again after %d seconds, and goes on' % took, len(questions) > n and state().get('what') == 'on' and 'ttl=' in sh(UP, False), (state(), open('/run/t/log').read()))
end(p)
# the server does not want to, or says something odd: nothing goes through, and it is said
for what, a in (('refuses', None), ('says nothing about DAITA', b''), ('hides a line of its own in the answer', answer(M + '\nprivate_key=' + '0' * 64)), ('sends something else', b'\x12\x7f'), ('wants to hold back everything', answer(M, most=(0.5, 7.0))),
                ('sends a thousand machines', answer(*[M] * 1000))):
    mode['answer'] = a; p = go(); took = until('refused', 20); w, out = wire(1.5, 'ping -c 3 -i 0.2 -W 1 10.64.0.1')
    say('DAITA: a server that %s: that is said, and nothing goes through' % what, took and 'ttl=' not in out and not [x for x in w if x[0] and x[3] == b'\4'], (state(), out, open('/run/t/log').read()))
    end(p)
mode['answer'] = answer(M); web.kill(); web.wait(); p = go(); took = until('silent', 25)
say('DAITA: nobody answers the question: that is said', took, state()); end(p)
p = go(key()); took = until('silent', 25)
say('DAITA: the server has another key: that is said', took, state()); end(p)
sh('ip link del vpn0'); p = go(); took = until('broken', 40)
say('DAITA: there is no device: that is said', took, (state(), open('/run/t/log').read())); end(p)
r = subprocess.run([TOOL, 'vpn9'], input='', capture_output=True, text=True, preexec_fn=lambda: (os.setgid(106), os.setuid(106)))
say('DAITA: the program cannot make a device by itself', r.returncode != 0, r)
'''


def host_daita(tmp):
    """(needs the tools that are built into the image: without them it is left out)"""
    root, d = LFS + '/rootfs', tmp + '/daita'
    tool, go = root + '/usr/lib/privos/privos-daita', root + '/opt/go/bin/go'
    if not os.path.exists(tool) or not os.path.exists(go) or not os.path.exists('/dev/net/tun'):
        return print('--    DAITA is left out: privos-daita or Go is not there')
    os.makedirs(d + '/cache')
    r = subprocess.run([go, 'build', '-ldflags=-s -w', '-o', d + '/daita-service', HERE + '/daita-service.go'], capture_output=True, text=True, cwd=d,
                       env={'HOME': d, 'PATH': '/usr/bin', 'GOROOT': root + '/opt/go', 'GOCACHE': d + '/cache', 'CGO_ENABLED': '0', 'GOTOOLCHAIN': 'local', 'GOFLAGS': '-trimpath'})
    if not check('the stand-in for the service of a server is built', r.returncode == 0, r.stderr):
        return
    shutil.copy(tool, d)
    text = open(LFS + '/branding/vpn/daita.py').read()
    open(d + '/daita.py', 'w').write(text.replace("'/usr/lib/privos/privos-daita'", "'/run/t/privos-daita'"))
    open(d + '/world.py', 'w').write(DAITA)
    p = subprocess.Popen(['unshare', '--map-root-user', '--map-auto', '--net', '--mount', '--pid', '--fork', '--kill-child', '--mount-proc', 'python3', '-I', d + '/world.py', d], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    said = 0
    for line in p.stdout:
        check(*json.loads(line))
        said += 1
    check('... to the end', p.wait() == 0 and said == 18, (said, p.stderr.read()[-600:]))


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
        host_daita(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ================================================================================================================== in the VM
# what every stand-in in the VM needs: WireGuard by netlink, sniffers, a name server, and a file with what was seen
COMMON = r'''
import base64, collections, json, os, socket, struct, subprocess, sys, threading, time
def sh(c, _=0): return subprocess.run(c, shell=True, capture_output=True, text=True)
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
def server(priv, port, client):
    """wg0 of this network namespace: a server with this key, which knows one computer"""
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 16); s.bind((0, 0))
    allowed = at(0x8000, at(1, struct.pack('H', 2)) + at(2, socket.inet_aton('10.0.0.2')) + at(3, b'\x20'))
    peer = at(0x8000, at(1, base64.b64decode(client)) + at(3, struct.pack('I', 2)) + at(0x8009, allowed))
    r = genl(s, fam, 1, at(2, b'wg0\0') + at(3, base64.b64decode(priv)) + at(5, struct.pack('I', 1)) + at(6, struct.pack('H', port)) + at(0x8008, peer), 5)
    print('wireguard: %d\n' % struct.unpack_from('i', r, 16)[0], end='', flush=True)
seen = collections.defaultdict(collections.Counter)
lock = threading.Lock()
def note(where, what):
    with lock: seen[where][what] += 1
def ip(b, where):
    ihl = (b[0] & 15) * 4; proto = b[9]; a, z = socket.inet_ntoa(b[12:16]), socket.inet_ntoa(b[16:20])
    if proto in (6, 17) and len(b) >= ihl + 4:
        sp, dp = struct.unpack_from('!HH', b, ihl)
        if where == 'wire' and proto == 17 and sp == 68 and dp == 67: return note(where, 'DHCP')
        if where == 'wire' and proto == 17: note('sizes', '%d of kind %d' % (len(b), b[ihl + 8]))       # (kind 4: WireGuard's data)
        note(where, '%s %s > %s:%d' % ({6: 'TCP', 17: 'UDP'}[proto], a, z, dp))
    else: note(where, 'IP protocol %d %s > %s' % (proto, a, z))
def sniff(dev, where, raw):
    while True:
        s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW if raw else socket.SOCK_DGRAM, 0)
        try:
            s.bind((dev, 3))
            while True:
                b, a = s.recvfrom(65535)
                if a[2] == 4: continue                     # (what the world itself sends)
                t = a[1]
                if raw: b = b[14:]
                if t == 0x0806: note(where, 'ARP')
                elif t == 0x0800 and len(b) >= 20: ip(b, where)
                else: note(where, 'ethertype %04x' % t)
        except OSError as e:
            if e.errno != 100: raise                       # (it is not up yet, or was down for a moment: once more)
            time.sleep(0.02)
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
def big(port, size):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('203.0.113.7', port)); s.listen(8)
    while True:
        c, a = s.accept()
        try: c.sendall(bytes(size))
        except OSError: pass
        c.close()
def big_udp(port, size):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('203.0.113.7', port))
    while True: d, a = s.recvfrom(65535); s.sendto(str(len(d)).encode().ljust(size, b'.'), a)
def reply(d, what):
    """a real question to a name server: every name is 203.0.113.7"""
    i, name = 12, []
    while i < len(d) and 0 < d[i] < 64: name.append(d[i + 1:i + 1 + d[i]].decode('latin-1')); i += 1 + d[i]
    if len(d) < i + 5: return b'hello'
    note('served', '%s: %s' % (what, '.'.join(name).lower())); a = d[i + 1:i + 3] == b'\0\1'
    return d[:2] + b'\x81\x80\0\1' + bytes([0, a]) + b'\0' * 4 + d[12:i + 5] + (b'\xc0\x0c\0\1\0\1\0\0\0\x1e\0\4' + socket.inet_aton('203.0.113.7') if a else b'')
def udp(addr, port, what):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind((addr, port))
    while True:
        d, a = s.recvfrom(2000); note('served', '%s from %s' % (what, a[0])); s.sendto(reply(d, what) if port == 53 and len(d) > 16 else b'hello', a)
def dump(path):
    while True:
        time.sleep(0.3)
        with lock: t = json.dumps({k: dict(v) for k, v in seen.items()})
        open(path + '.new', 'w').write(t); os.replace(path + '.new', path + '.json')
        if os.path.exists(path + '.reset'):
            with lock:
                for v in seen.values(): v.clear()
            os.unlink(path + '.reset')
'''
WORLD = COMMON + r'''
# the rest of the world, inside the network namespace "world": DHCP, a WireGuard server, servers, DNS, two sniffers
PRIV, CLIENT, PORT = sys.argv[1], sys.argv[2], int(sys.argv[3])
sh('ip link set lo up; ip addr add 192.168.77.1/24 dev w0; ip link set w0 up; ip addr add 198.51.100.9/32 dev lo; ip addr add 203.0.113.7/32 dev lo; ip addr add 10.9.9.9/32 dev lo')
sh('ip link del wg0; ip link add wg0 type wireguard; ip addr add 10.64.0.1/32 dev wg0; ip addr add 100.64.0.5/32 dev wg0')
server(PRIV, PORT, CLIENT)
sh('ip link set wg0 up; ip route add 10.0.0.2/32 dev wg0')
def other():
    while True:                                            # from now on the server knows this key, and no other
        time.sleep(0.3)
        if os.path.exists('/tmp/world.client'): server(PRIV, PORT, open('/tmp/world.client').read().strip()); os.unlink('/tmp/world.client')
for k in ('wire', 'tunnel', 'served'): seen[k]
for f, a in ((sniff, ('w0', 'wire', True)), (sniff, ('wg0', 'tunnel', False)), (dhcp, ()), (tcp, (9001,)), (tcp, (7777,)), (tcp, (80,)), (tcp, (443,)), (udp, ('203.0.113.7', 7778, 'udp')), (udp, ('10.64.0.1', 53, 'dns of the VPN')), (udp, ('100.64.0.5', 53, 'dns with a list')),
             (udp, ('192.168.77.1', 53, 'dns of the network')), (udp, ('10.9.9.9', 53, 'dns of root')), (dump, ('/tmp/world',)), (other, ()), (big, (9002, 4 << 20)), (big_udp, (7779, 1200))):
    threading.Thread(target=f, args=a, daemon=True).start()
while True: time.sleep(60)
'''
# a whole row of servers, as Mullvad has them: each in a network of its own (s1, s2 ...) behind "world", with a key of its own and the address 198.51.100.100 + N.
# What comes out of its tunnel goes on under its address, and what arrives at its port 3000 + M goes on to server M, unopened: that is how two servers share a tunnel.
# Inside they all have the same 10.64.0.1. Sniffers sit at both ends of each: at its network card (eN) and behind its tunnel (tN). The first one can be GotaTun, with DAITA
CHAIN = COMMON + MACHINE + r'''
W = json.load(open('/tmp/chain.json')); N = len(W['keys']); address = lambda i: '198.51.100.%d' % (100 + i)
def inside(net, f, *a):
    """f runs in this network"""
    def go():
        with open('/run/netns/' + net) as n: os.setns(n.fileno(), os.CLONE_NEWNET)
        f(*a)
    t = threading.Thread(target=go, daemon=True); t.start(); return t
def do(c):
    r = sh(c)
    if r.returncode or r.stderr: print(c[:300], r.stderr[:600], flush=True)
def router():
    for what, n in (('ipv4/ip_forward', '1'), ('ipv4/conf/all/arp_ignore', '0'), ('ipv6/conf/all/disable_ipv6', '1')):
        if os.path.exists('/proc/sys/net/' + what): open('/proc/sys/net/' + what, 'w').write(n)             # (the kernel of PrivOS has no IPv6 at all)
def middle():
    router()
    do('ip link set lo up; ip addr add 203.0.113.7/32 dev lo; ip addr add 192.168.77.1/24 dev w0; ip link set w0 up; for i in $(seq %d); do ip addr add 10.200.0.1/32 dev p$i; ip link set p$i up; '
       'ip route add 198.51.100.$((100 + i))/32 dev p$i; done' % N)
def one(i, key):
    router(); hexed = lambda k: base64.b64decode(k).hex()
    do('ip link set lo up; ip addr add %s/32 dev e0; ip link set e0 up; ip route add default via 10.200.0.1 dev e0 onlink' % address(i))
    if i == 1 and W['daita']:
        global first; first = Server('/usr/lib/privos/privos-daita', 's1', hexed(key), hexed(W['client']))
        do('ip addr add 100.64.0.5/32 dev wg0')
    else:
        do('ip link add wg0 type wireguard; ip addr add 10.64.0.1/32 dev wg0; ip addr add 100.64.0.5/32 dev wg0')
        server(key, 51820, W['client'])
        do('ip link set wg0 up; ip route add 10.0.0.2/32 dev wg0')
    do("nft -f - <<'E'\ntable ip w {\n chain a { type nat hook prerouting priority -100; iifname e0 udp dport 53 redirect to :51820\n" + ''.join(
        '  iifname e0 udp dport %d dnat to %s:51820\n' % (3000 + j, address(j)) for j in range(1, N + 1) if j != i) + " }\n chain b { type nat hook postrouting priority 100; oifname e0 snat to %s\n }\n}\nE" % address(i))
def service():
    """the service of the first server: as much HTTP/2 as one question needs"""
    frame = lambda kind, flags, stream, b=b'': struct.pack('>I', len(b))[1:] + bytes([kind, flags]) + struct.pack('>I', stream) + b
    l = socket.create_server(('10.64.0.1', 1337))
    while True:
        c, _ = l.accept(); f, q, h = c.makefile('rb'), b'', b'\0' * 9
        try:
            hello = f.read(24)
            if not hello: continue                           # (only a look whether somebody is there)
            if hello != b'PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n': raise ValueError
            while not (h[3] in (0, 1) and h[4] & 1):
                h = f.read(9); b = f.read(int.from_bytes(h[:3], 'big'))
                if h[3] == 0: q += b
            no = os.path.exists('/tmp/chain.no'); a = b'' if no else answer(M); note('served', 'DAITA refused' if no else 'DAITA')
            c.sendall(frame(4, 0, 0) + frame(4, 1, 0) + frame(1, 4, 1, b'\x88') + (frame(0, 0, 1, b'\0' + struct.pack('>I', len(a)) + a) if a else b'') + frame(1, 5, 1, b'\x88'))
            time.sleep(0.2)
            if a: first.asked = first.own(); first.knows(q[5 + 36:5 + 68].hex())
        except (OSError, ValueError, IndexError) as e: print('service:', repr(e), flush=True)
        finally: c.close()
def forget():
    """when the computer comes back with its own key, the new one is forgotten (Mullvad's do that too)"""
    while True:
        time.sleep(0.3)
        if first.new and first.own() > first.asked + 0.3: first.knows()       # (it says the same moment a little differently every time)
do("ip -batch - <<'E'\n" + ''.join('netns add s%d\nlink add p%d netns world type veth peer name e0 netns s%d\n' % (i, i, i) for i in range(1, N + 1)) + 'E')
inside('world', middle).join()
for t in [inside('s%d' % i, one, i, k) for i, k in enumerate(W['keys'], 1)]: t.join()
for f, a in ((sniff, ('w0', 'wire', True)), (dhcp, ()), (tcp, (9001,)), (big, (9002, 1 << 20)), (big_udp, (7779, 1200))): inside('world', f, *a)
for i in range(1, N + 1):
    for f, a in ((sniff, ('e0', 'e%d' % i, True)), (sniff, ('wg0', 't%d' % i, False)), (udp, ('10.64.0.1', 53, 'dns of server %d' % i)), (udp, ('100.64.0.5', 53, 'dns with a list of server %d' % i))): inside('s%d' % i, f, *a)
if W['daita']: inside('s1', service); inside('s1', forget)
print('there are %d servers' % N, flush=True)
dump('/tmp/world')
'''
# Mullvad, where Tor would be: HTTPS, one account, the lists of T.lists(). What arrives is written down, but not the number
MULLVAD = r'''
import http.server, json, ssl, sys
ACCOUNT = sys.argv[1]; LIST, HOPS = json.load(open('/tmp/lists.json'))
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
    if kind == 'load':                                       # all of it has to come: a megabyte
        s = socket.create_connection((addr, port), wait); n = 0
        while (b := s.recv(65536)): n += len(b)
        print('GOT' if n == 1 << 20 else 'NOT', n)
    elif kind == 'big':                                      # there and back, more than fits into a tunnel in one piece
        s.sendto(b'x' * 1200, (addr, port)); b = s.recv(65535); print('GOT' if len(b) == 1200 and b[:5] == b'1200.' else 'NOT', len(b))
    else:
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
        self.row = [keypair() for _ in range(18)]             # of those in the row (CHAIN)
        self.client = None

    def sh(self, cmd, timeout=60):
        """what the command prints, without the echo of the command itself"""
        out = self.d.run("printf '@%%s@\\n' '<'; { %s; }; printf '\\n@%%s@\\n' '>'" % cmd, timeout=timeout, show=False).replace('\r', '')
        return out.partition('@<@\n')[2].partition('\n@>@')[0]

    def boot(self):
        ok = self.d.boot()
        self.sh('echo "root:%s" | chpasswd; rm -f /run/privos/gateway-auth' % PW)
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
        self.d.put('/tmp/probe.py', PROBE)
        self.client = self.new_key()
        log = self.world(self.client)
        there = self.address()
        self.put_conf()
        r = self.vpn('import', 'world.conf')
        return 'wireguard: 0' in log and there and r.get('ok') and any(self.vpn('status').get('handshake') or time.sleep(1) for _ in range(30))

    def world(self, client, port=51820):
        self.d.put('/tmp/world.py', WORLD)                     # (/tmp is empty after a start of the computer)
        self.sh('ip netns add world; ip link add en7 type veth peer name w0; ip link set w0 netns world; ip link set en7 up; '
                'rm -f /tmp/world.json; (ip netns exec world setsid python3 -I /tmp/world.py %s %s %d > /tmp/world.log 2>&1 &); sleep 2' % (self.priv, client, port))
        return self.sh('cat /tmp/world.log')

    def chain_world(self, client, daita=False):
        """... the other world: 18 servers"""
        self.sh('pkill -f /tmp/chain.py; pkill -f /tmp/world.py; ip link del en7; for n in $(ls /run/netns); do ip netns del $n; done; rm -f /tmp/world.json /tmp/chain.no')
        self.d.put('/tmp/chain.py', CHAIN)
        self.d.put('/tmp/chain.json', json.dumps({'keys': [priv for priv, _ in self.row], 'client': client, 'daita': daita}))
        self.sh('ip netns add world; ip link add en7 type veth peer name w0; ip link set w0 netns world; ip link set en7 up; (setsid python3 -I /tmp/chain.py > /tmp/world.log 2>&1 &); '
                'for i in $(seq 60); do grep -q "^there are" /tmp/world.log && break; sleep 0.5; done; sleep 1')
        return self.sh('cat /tmp/world.log')

    def lists(self):
        """what Mullvad's two lists say: the server of WORLD and one that is nowhere (as the second one of two it belongs to a port of the first), and the row of CHAIN"""
        two = [('se-mma-wg-001', '198.51.100.9', self.pub, 3100, True, False), ('ch-zrh-wg-001', '198.51.100.77', self.pub, 51820, False, False)]
        row = [('no-osl-wg-%03d' % i, '198.51.100.%d' % (100 + i), pub, 3000 + i, False, i == 1) for i, (_, pub) in enumerate(self.row, 1)]
        return [{'locations': {'se-mma': {'country': 'Sweden', 'city': 'Malm\u00f6'}, 'ch-zrh': {'country': 'Switzerland', 'city': 'Zurich'}, 'no-osl': {'country': 'Norway', 'city': 'Oslo'}},
                 'wireguard': {'port_ranges': [[53, 53], [4000, 51820]], 'relays': [{'hostname': n, 'location': n[:6], 'active': True, 'owned': own, 'weight': 100, 'ipv4_addr_in': ip,
                                                                                    'public_key': pub} for n, ip, pub, _, own, _ in two + row]}},
                [{'hostname': n, 'multihop_port': port, 'daita': daita} for n, _, _, port, _, daita in two + row]]

    def alive(self, wait=25):
        """the status, as soon as every server in the row has answered"""
        end = time.monotonic() + wait
        while True:
            r = self.vpn('status')
            if (r.get('handshake') and all(r['tunnels']) and r['daita'] in ('', 'on')) or time.monotonic() > end:
                return r
            time.sleep(1)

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
        return 'GOT' if 'GOT' in self.sh("su - user -c 'privos-run vt -- /usr/bin/python3 -I /opt/vt/probe.py 0 0 %s' 2>&1" % ' '.join(map(str, what)), 90) else 'NOT'

    def app_uses_vpn(self):
        self.sh('mkdir -p /opt/vt; cp /tmp/probe.py /opt/vt/; chmod -R go+rX /opt/vt')
        return self.sh("printf '%s\\n' | su - user -c 'privos-net vpn vt /usr/bin/python3 --json'" % PW)

    def vpn(self, *args, secret=PW, user='user'):
        out = self.sh("printf '%%s\\n' '%s' | su - %s -c 'privos-vpn %s --json' 2>&1 | tail -n 1" % (secret, user, ' '.join(args)), 200)
        try:
            return json.loads(out.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {'ok': None, 'text': out}


def clean_wire(t, seen, what, port=51820, server='198.51.100.9'):
    allowed = ('ARP', 'DHCP', 'UDP 192.168.77.10 > %s:%d' % (server, port))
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
    malmo = {'name': 'se-mma-wg-001', 'place': 'Malm\u00f6, Sweden', 'tunnel': 0}
    d = tempfile.mkdtemp(prefix='vpntest-')
    try:
        ca, pem = (open(p).read() for p in certificates(d, ['api.mullvad.net']))
    finally:
        shutil.rmtree(d)
    t.sh('systemctl stop tor')
    for path, text in (('/tmp/mullvad.py', MULLVAD), ('/tmp/mullvad.pem', pem), ('/tmp/mullvad-ca.pem', ca), ('/tmp/names.py', NAMES), ('/tmp/lists.json', json.dumps(t.lists()))):
        t.d.put(path, text)
    t.sh('(setsid python3 -I /tmp/mullvad.py %s > /tmp/mullvad.err 2>&1 &); (setsid python3 -I /tmp/names.py > /tmp/names.err 2>&1 &); sleep 2' % account)
    t.seen(reset=True)
    r = t.vpn('mullvad', 'Sweden', secret=both)
    check('Mullvad: a server with a certificate that nobody vouches for is refused, and it gets no account number', r.get('error') == 'no-net' and not log(), (r, log(), t.sh('cat /tmp/mullvad.err /tmp/names.err')))
    t.sh('cp /etc/ssl/certs/ca-bundle.crt /root/bundle; cat /tmp/mullvad-ca.pem >> /etc/ssl/certs/ca-bundle.crt')
    r = t.vpn('places')
    check('Mullvad: the places, over HTTPS and with the certificates of the system', r.get('places') == [{'country': 'Norway', 'city': 'Oslo', 'servers': 18},
          {'country': 'Sweden', 'city': 'Malm\u00f6', 'servers': 1}, {'country': 'Switzerland', 'city': 'Zurich', 'servers': 1}] and r.get('ports') == [[53, 53], [4000, 51820]], r)
    r = t.vpn('mullvad', 'Sweden', secret=both)
    asked = log()
    key = str(asked[-1][3]) if asked else ''
    t.sh("echo '%s' > /tmp/world.client; sleep 1" % key)
    s = t.alive()
    check('Mullvad: signed in with the account number, the new key is registered, and the tunnel to the server of the list is up', r.get('ok') and len(key) == 44 and s.get('on') and s.get('handshake')
          and (s['name'], s['place'], s['until']) == ('se-mma-wg-001', 'Malm\u00f6, Sweden', '2999-01-01'), (r, s, asked))
    check('Mullvad: asked by the desktop user, under one name, in this order', [a[:3] for a in asked] == [[1000, 'api.mullvad.net', p] for p in ('/public/relays/wireguard/v2', '/www/relays/wireguard/', '/auth/v1/token',
                                                                                                                                                         '/accounts/v1/accounts/me', '/accounts/v1/devices')], asked)
    clean_wire(t, t.seen(reset=True), 'Mullvad: the wire saw nothing of the sign-in, only the tunnel afterwards')
    out = t.sh('grep -rlF %s /home /etc /var /run /tmp 2>/dev/null' % account)
    check('Mullvad: the account number is in no file afterwards', not out.strip(), out)
    # ---- the finer settings. The first one of two servers gets the packets, at a port that belongs to the second one
    r, n = t.vpn('server', 'Malm\u00f6', 'Zurich', '--block', 'ads,malware'), len(log())
    s = t.alive()
    check('Mullvad: two servers in a row: the tunnel goes to the first one and is up', r.get('ok') and s.get('handshake') and (s['name'], s['hops'], s['endpoint'], s['port'], s['dns'])
          == ('ch-zrh-wg-001', [malmo], '198.51.100.9', 51820, '100.64.0.5') and len(s['tunnels']) == 1, (r, s))
    out = t.app_uses_vpn()
    t.seen(reset=True)
    r = t.app('udp', '10.64.0.1', 53, 4), t.app('tcp', '203.0.113.7', 9001, 5)
    s = t.seen(reset=True)
    check('Mullvad: an app that uses the VPN asks the name server with the lists', r == ('GOT', 'GOT') and s['served'].get('dns with a list from 10.0.0.2') and not s['served'].get('dns of the VPN'), (out, r, s))
    clean_wire(t, s, 'Mullvad: the wire sees the first server, nothing else')
    t.sh("su - user -c 'privos-net tor vt'; ip netns exec world nft 'add table ip w; add chain ip w p { type nat hook prerouting priority -100; }; add rule ip w p udp dport 53 ip daddr 198.51.100.9 redirect to :51820'")
    r = t.vpn('server', 'Sweden', '--port', '53', '--own')
    t.seen(reset=True)
    s = t.alive()
    w = t.seen(reset=True)
    check('Mullvad: one server, at another port', r.get('ok') and s.get('handshake') and (s['name'], s['hops'], s['port'], s['dns']) == ('se-mma-wg-001', [], 53, '100.64.0.5'), (r, s))
    clean_wire(t, w, 'Mullvad: the wire sees this port, nothing else', 53)
    check('Mullvad: a port it does not use, a place without a server of its own: refused, and nothing changes', t.vpn('server', 'Sweden', '--port', '54').get('error') == 'port-range'
          and t.vpn('server', 'Zurich', '--own').get('error') == 'no-place' and t.vpn('status').get('port') == 53)
    check('Mullvad: for all this nobody asked it anything', len(log()) == n, log()[n:])
    t.sh('ip netns exec world nft delete table ip w')
    chain(t, key)
    daita(t, key)
    r = t.vpn('forget')
    check('Mullvad: deleted: no tunnel is left, no program and no key', r.get('ok') and not re.search(r'vpn\d', t.sh('ls /sys/class/net')) and 'inactive' in t.sh('systemctl is-active privos-daita')
          and not t.sh('find /run/privos-vpn /run/privos-daita -type f 2>/dev/null').strip(), r)
    t.sh('pkill -f /tmp/chain.py; ip link del en7; for n in $(ls /run/netns); do ip netns del $n; done')
    t.world(client)
    t.address()
    t.sh("pkill -f /tmp/mullvad.py; pkill -f /tmp/names.py; mv /root/bundle /etc/ssl/certs/ca-bundle.crt; systemctl start tor")


def neighbours(w, row, status):
    """-> what is wrong when `row` (numbers of servers) is the way: at its network card a server sees the one before it and the one behind it, nobody else. What comes out of a tunnel at
    its end goes to the next server; only the last one sees where it is meant to go"""
    at = lambda i: '192.168.77.10' if i < 0 else '203.0.113.7' if i == len(row) else '198.51.100.%d' % (100 + row[i])
    of = [h['tunnel'] for h in status['hops']] + [len(status['tunnels']) - 1]
    wrong = {}
    for i, n in enumerate(row):
        card = {k.split()[1] for k in w.get('e%d' % n, {}) if k[:4] in ('UDP ', 'TCP ')}
        out = {k.split()[3].split(':')[0] for k in w.get('t%d' % n, {}) if k[:4] in ('UDP ', 'TCP ')}
        ends = i == len(row) - 1 or of[i + 1] != of[i]
        want = {'203.0.113.7', '10.64.0.1', '100.64.0.5'} if i == len(row) - 1 else {at(i + 1)} if ends else set()
        if card != {at(i - 1), at(i + 1)} or not out <= want | ({'10.64.0.1'} if i == 0 and status['daita'] else set()) or (ends and not out):
            wrong[n] = (sorted(card), sorted(out))
    # the other servers: those of the row before go on speaking to each other for a while, but nothing of this computer's gets there
    others = [k for k in w if re.fullmatch(r'[et]\d+', k) and int(k[1:]) not in row and not all(re.fullmatch(r'ARP|UDP 198\.51\.100\.\d+ > 198\.51\.100\.\d+:\d+', x) for x in w[k])]
    return wrong or others


def oslo(n):
    return 'no-osl-wg-%03d' % n


def way(t, row, *more, tunnels, port=51820, wait=60, what=''):
    """this row of servers: is it up, does everything go through it, and who sees what? -> the status, what the sniffers saw"""
    began = time.monotonic()
    r = t.vpn('server', *map(oslo, row), *more)
    t.seen(reset=True)
    s = t.alive(wait)
    took = time.monotonic() - began
    what = 'Mullvad: %d server%s in a row%s: ' % (len(row), 's' if len(row) > 1 else '', what)
    check(what + '%d tunnel%s, all of them up after %d seconds' % (tunnels, 's' if tunnels > 1 else '', took), r.get('ok') and s.get('handshake') and all(s['tunnels']) and len(s['tunnels']) == tunnels
          and [h['name'] for h in s['hops']] + [s['name']] == [oslo(n) for n in row] and s['port'] == port, (r, s))
    got = [t.probe(105, wait=8), t.app('tcp', '203.0.113.7', 9001, 8), t.app('udp', '10.64.0.1', 53, 8), t.app('big', '203.0.113.7', 7779, 8), t.app('load', '203.0.113.7', 9002, 60)]
    w = t.seen(reset=True)
    last = '198.51.100.%d' % (100 + row[-1])
    check(what + 'Tor and an app get through: names, big packets, a megabyte', got == ['GOT'] * 5, got)
    check(what + 'what they reach sees the last server, whose name server is asked', set(w['served']) - {'DAITA'} == {'tcp from ' + last, 'tcp 9001 from ' + last, 'dns with a list of server %d from 10.0.0.2' % row[-1]}, w['served'])
    check(what + 'each server sees the one before it and the one behind it, nobody else', not neighbours(w, row, s), neighbours(w, row, s))
    clean_wire(t, w, what + 'the wire sees the first one, nothing else', port, '198.51.100.%d' % (100 + row[0]))
    return s, w


def chain(t, client):
    """many servers in a row, each of them a real one, and DAITA with the first. They are 18, no-osl-wg-001 and so on"""
    log = t.chain_world(client)
    check('Mullvad: a world with 18 servers is there, each with a network and a key of its own', log.count('wireguard: 0') == 18 and log.strip().endswith('there are 18 servers') and len(log.splitlines()) == 19, log[:1500])
    t.address()
    t.app_uses_vpn()
    way(t, [1, 2], '--port', 'auto', tunnels=1, port=3002)
    way(t, [5, 3, 9], tunnels=2, port=3003)
    way(t, [7, 10, 11, 4, 6], '--port', '53', tunnels=3, port=53, what=', with a port of one\'s own')
    # (those that were next to each other stay so: servers go on speaking for a while to the ones they had before)
    row = [1, 2, 5, 3, 9, 7, 10, 11, 4, 6, 8, 12, 13, 14, 15, 16]
    way(t, row, '--port', 'auto', tunnels=8, port=3002)
    out = t.sh('privos-check 2>&1 | grep -i vpn')
    check('... privos-check is content with that', out.count('VPN') >= 2 and 'FAIL' not in out, out)
    check('... one more does not fit: that is said, and nothing changes', t.vpn('server', *map(oslo, row), 'Zurich').get('error') == 'too-many' and len(t.vpn('status')['hops']) == 15)
    # ---- one of them dies
    t.sh("ip netns exec world nft 'add table ip w; add chain ip w f { type filter hook forward priority 0; }; add rule ip w f ip daddr 198.51.100.107 drop; add rule ip w f ip saddr 198.51.100.107 drop'")
    t.seen(reset=True)
    got = [t.probe(105, wait=6), t.app('tcp', '203.0.113.7', 9001, 6)]
    w = t.seen(reset=True)
    check('... one in the middle dies: nothing gets through, and nothing gets past it', got == ['NOT'] * 2 and not w['served'], (got, w['served']))
    clean_wire(t, w, '... the wire still sees the first one only', 3002, '198.51.100.101')
    t.sh('ip netns exec world nft delete table ip w')
    check('... it is back: it goes on by itself', any(t.probe(105, wait=8) == 'GOT' for _ in range(8)))
    # ---- the next start of the computer
    t.sh('sync')
    t.d.vm.send('reboot\r')
    time.sleep(8)
    t.d.vm.buf = ''
    check('... the computer starts again', t.d.vm.expect(r'privos login:', 150) and t.d.vm.login_root(PW))
    t.d.put('/tmp/probe.py', PROBE)
    t.sh('systemctl stop tor')
    log = t.chain_world(client)
    ok = any(t.probe(105, wait=8) == 'GOT' for _ in range(10))
    s, w = t.alive(), t.seen(reset=True)
    check('... all the tunnels come up by themselves', ok and len(s['tunnels']) == 8 and all(s['tunnels']), (s, log[-300:]))
    clean_wire(t, w, '... and from the first packet on, the wire has seen the first server only', 3002, '198.51.100.101')


def daita(t, client):
    """DAITA in the running system: the unit and its box, systemd-networkd's device, the firewall; the first server is GotaTun too"""
    t.vpn('server', oslo(17), '--port', 'auto')                 # (or the long row of before would make the new servers speak to each other, and they go on for a while)
    log = t.chain_world(client, daita=True)
    check('DAITA: a world whose first server has it', log.strip().endswith('there are 18 servers') and len(log.splitlines()) == 18, log[:1500])
    t.address()
    same = lambda w: {k.split()[0] for k in w.get('sizes', {}) if k.endswith(' of kind 4')}
    for row, tunnels in (([1], 1), ([1, 2, 3], 2), (list(range(1, 16)), 8)):
        s, w = way(t, row, '--daita', 'on', tunnels=tunnels, what=', the first one with DAITA')
        t.seen(reset=True)
        got = [t.probe(105, wait=8), t.app('udp', '10.64.0.1', 53, 8), t.app('load', '203.0.113.7', 9002, 60)]
        w = t.seen(reset=True)
        # (60 bytes: an empty one, with which WireGuard says that it is there, after every handshake)
        check('... every packet to it that carries something has the same size', got == ['GOT'] * 3 and same(w) - {'60'} == {'1440'}, (got, w.get('sizes')))
        time.sleep(3)
        w = t.seen()
        n = w['sizes'].get('1440 of kind 4', 0)
        check('... and when nobody does anything, dummies still go out (%d in 4 seconds)' % n, n > 80 and s['daita'] == 'on' and s['extra'] > 0, (s, w['sizes']))
    pid = t.sh('systemctl show -p MainPID --value privos-daita').strip()
    out = t.sh("grep -hE '^(Uid|CapEff|CapPrm|CapBnd|NoNewPrivs|Seccomp):' /proc/%s/status | tr -s '\\t' ' '; cat /sys/fs/cgroup$(cut -d: -f3 /proc/%s/cgroup)/cgroup.procs | wc -l" % (pid, pid)).split('\n')
    check('DAITA: the program has no rights at all', out[:6] == ['Uid: 106 106 106 106', 'CapPrm: 0000000000000000', 'CapEff: 0000000000000000', 'CapBnd: 0000000000000000', 'NoNewPrivs: 1', 'Seccomp: 2'] and out[6] == '2', out)
    out = t.sh("su - user -c 'cat /run/privos-vpn/daita /run/privos-daita/state /run/credentials/privos-daita.service/settings' 2>&1; cat /run/privos-daita/state")
    check('DAITA: its settings are for root only, and its state has no secret in it', out.count('Permission denied') == 3 and '"what": "on"' in out and 'key' not in out, out)
    out = t.sh('privos-check 2>&1 | grep -i vpn')
    check('DAITA: privos-check is content with that', out.count('VPN') >= 2 and 'FAIL' not in out, out)
    # ---- the program dies
    t.sh('systemctl stop privos-daita')
    t.seen(reset=True)
    got = [t.probe(105, wait=4), t.app('tcp', '203.0.113.7', 9001, 4)]
    w = t.seen(reset=True)
    check('DAITA: the program is not there: nothing gets out, not even past it', got == ['NOT'] * 2 and not w['served'] and not [k for k in w['wire'] if k not in ('ARP', 'DHCP')], (got, w))
    t.sh('systemctl start privos-daita; sleep 3; systemctl kill -s KILL privos-daita')
    check('DAITA: it is killed: it starts again by itself, and everything goes on', any(t.probe(105, wait=8) == 'GOT' for _ in range(8)) and t.alive()['daita'] == 'on')
    # ---- the next start of the computer
    t.sh('sync')
    t.d.vm.send('reboot\r')
    time.sleep(8)
    t.d.vm.buf = ''
    check('DAITA: the computer starts again', t.d.vm.expect(r'privos login:', 150) and t.d.vm.login_root(PW))
    t.d.put('/tmp/probe.py', PROBE)
    t.sh('systemctl stop tor')
    t.chain_world(client, daita=True)
    ok = any(t.probe(105, wait=8) == 'GOT' for _ in range(10))
    s, w = t.alive(), t.seen(reset=True)
    check('DAITA: all of it comes up by itself', ok and s['daita'] == 'on' and len(s['tunnels']) == 8 and all(s['tunnels']), s)
    clean_wire(t, w, 'DAITA: from the first packet on, the wire has seen the first server only', 51820, '198.51.100.101')
    # ---- the server does not want to; without it
    t.sh('touch /tmp/chain.no; systemctl restart privos-daita')
    for _ in range(20):
        s = t.vpn('status')
        if s.get('daita') == 'refused':
            break
        time.sleep(1)
    got = t.probe(105, wait=5)
    check('DAITA: the server refuses: it is said, and nothing gets through', s.get('daita') == 'refused' and got == 'NOT' and 'gives no DAITA' in t.sh("su - user -c privos-vpn"), (s, got))
    s, w = way(t, [17, 18], '--daita', 'off', tunnels=1, port=3018, what=', without DAITA again')        # (two that have not spoken to anybody yet)
    check('... the program for it does not run any more', t.sh('systemctl is-active privos-daita').strip() == 'inactive' and s['daita'] == '' and 'vpn-daita' not in t.sh('ps -eo args'), s)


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
