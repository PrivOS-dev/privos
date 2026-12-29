#!/usr/bin/env python3
"""`privos-update check | get` and Settings > Updates (branding/update), hermetic: a stand-in plays the project's page, nobody else is asked.

    python3 -u -I tools/updatenettest.py --host              signatures, descriptions, the download with every kind of bad connection
    python3 -u -I tools/updatenettest.py IMAGE UPDATE OUTDIR the same, then a VM: an older copy of IMAGE asks, downloads UPDATE (the update file
                                                             that mkimage.sh made together with IMAGE) and becomes IMAGE
    ... --vm                                                 without the part on the host;  --window: only the part with the Settings window

In the VM the stand-in sits where Tor would be (127.0.0.1:9040, and the name server on 5353): what arrives there is what would go into Tor,
and there is no other way out, because the VM has no network card. The keys are made for the test and thrown away."""
import hashlib, importlib.machinery, importlib.util, json, os, re, shutil, socket, ssl, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
PW = 'privos-test-only-1'
bad, total = [], 0


def check(what, ok, detail=''):
    global total
    total += 1
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '   [%s]' % str(detail)[:900]), flush=True)
    if not ok:
        bad.append(what)
    return ok


def load(name, path):
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def certificates(d, names):
    """a CA of the test and a certificate for these names -> (ca.pem, server.pem)"""
    q = lambda *a: subprocess.run(['openssl', *a], check=True, capture_output=True)
    q('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-days', '30', '-subj', '/CN=test CA', '-addext', 'basicConstraints=critical,CA:TRUE', '-addext', 'keyUsage=critical,keyCertSign', '-keyout', d + '/ca.key', '-out', d + '/ca.pem')
    q('req', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes', '-subj', '/CN=' + names[0], '-keyout', d + '/s.key', '-out', d + '/s.csr')
    with open(d + '/ext', 'w') as f:
        f.write('subjectAltName=' + ','.join('DNS:' + n for n in names) + '\nbasicConstraints=CA:FALSE\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n')
    q('x509', '-req', '-in', d + '/s.csr', '-CA', d + '/ca.pem', '-CAkey', d + '/ca.key', '-CAcreateserial', '-days', '30', '-extfile', d + '/ext', '-out', d + '/s.crt')
    with open(d + '/server.pem', 'w') as f:
        f.write(open(d + '/s.key').read() + open(d + '/s.crt').read())
    return d + '/ca.pem', d + '/server.pem'


# The page of the project: HTTPS on one port, for two names (the releases, and the host that their files are behind). In the VM it is started
# as a program and sits where Tor would be. `plan` (a file, read for every request) says how it misbehaves.
SITE = r'''
import http.server, json, os, re, socket, ssl, struct, sys, threading, time
class Site(http.server.ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, port, pem, folder, big, plan):
        self.folder, self.big, self.plan, self.log, self.cuts = folder, big, plan, [], 0
        super().__init__(('127.0.0.1', port), Handler)
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain(pem)
        self.socket = c.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
    def handle_error(self, request, client_address): pass
def uid_of(port):
    """whose connection arrives here (the VM's own table; the firewall has turned it around)"""
    for l in open('/proc/net/tcp').read().splitlines()[1:]:
        f = l.split()
        if int(f[1].split(':')[1], 16) == port and f[3] == '01': return int(f[7])
    return -1
class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def do_GET(self):
        s = self.server
        try: plan = json.load(open(s.plan))
        except (OSError, ValueError): plan = {}
        host, rng = self.headers.get('Host', ''), self.headers.get('Range', '')
        s.log.append({'host': host, 'path': self.path, 'range': rng, 'agent': self.headers.get('User-Agent', ''), 'uid': uid_of(self.client_address[1]), 'headers': sorted(k.lower() for k in self.headers)})
        try: open(s.plan + '.log', 'a').write(json.dumps(s.log[-1]) + '\n')
        except OSError: pass
        if plan.get('dead'): self.close_connection = True; return
        if plan.get('status'): return self.reply(plan['status'], b'no')
        name = self.path.rsplit('/', 1)[-1]
        if host.startswith('releases.'):
            if not re.fullmatch(r'/owner/repo/releases/(latest/download|download/v[0-9.]+)/[A-Za-z0-9._-]+', self.path): return self.reply(404, b'no')
            if name not in ('UPDATE', 'UPDATE.sig') and '/latest/' in self.path: return self.reply(404, b'no')
            self.send_response(302); self.send_header('Location', plan.get('redirect', 'https://files.privos-test.org:%d') % PORT + '/x/' + name + '?token=1'); self.send_header('Content-Length', '0'); self.end_headers(); return
        name = name.split('?')[0]
        path = s.big if name.endswith('.update') else os.path.join(s.folder, name)
        try: f = open(path, 'rb')
        except OSError: return self.reply(404, b'no')
        size = plan.get('size') or json.load(open(os.path.join(s.folder, 'size'))) if path == s.big else os.path.getsize(path)
        start = 0
        m = re.fullmatch(r'bytes=(\d+)-', rng)
        if m and not plan.get('no-range'):
            start = int(m.group(1))
            if start >= size: return self.reply(416, b'no')
        self.send_response(206 if start or (m and not plan.get('no-range')) else 200)
        if start: self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, size - 1, size))
        self.send_header('Content-Length', str(size - start)); self.end_headers()
        f.seek(start); left, sent = size - start, 0
        cut = plan.get('cut', 0) if path == s.big and s.cuts < plan.get('times', 1 << 30) else 0
        while left:
            b = f.read(min(1 << 18, left))
            if plan.get('damage') is not None and start + sent <= plan['damage'] < start + sent + len(b) and path == s.big:
                i = plan['damage'] - start - sent; b = b[:i] + bytes([b[i] ^ 1]) + b[i + 1:]
            if cut and sent + len(b) > cut:
                s.cuts += 1; self.wfile.write(b[:max(0, cut - sent)]); self.wfile.flush(); self.connection.close(); return
            self.wfile.write(b); left -= len(b); sent += len(b)
            if plan.get('slow'): time.sleep(plan['slow'])
    def reply(self, code, b):
        self.send_response(code); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
PORT = 0
'''


# ================================================================================================================== on the host
def host():
    tmp = tempfile.mkdtemp(prefix='updatenettest-')
    try:
        signatures(tmp)
        download(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def refused(fn, t):
    try:
        fn()
    except t.Stop as e:
        return e.code or str(e) or 'stopped'
    return ''


def make_key(R, d):
    """a release key as release.py makes it, only without a passphrase"""
    R.PUBLIC_KEY, R.UPDATE_CONF = d + '/release.pem', d + '/update.conf'
    keep, sys.stdout = sys.stdout, open(os.devnull, 'w')
    try:
        return R.cmd_key('https://releases.privos-test.org/owner/repo/releases/', d + '/release.key', ())
    finally:
        sys.stdout = keep


def signatures(tmp):
    t, R = load('upd', LFS + '/branding/update/privos-update'), load('rel', HERE + '/release.py')
    d = tmp + '/key'
    os.mkdir(d)
    r = make_key(R, d)
    conf = open(d + '/update.conf').read()
    check('release.py key: a key for the maintainer only, the public half and the address for the images', r == 0 and os.stat(d + '/release.key').st_mode & 0o777 == 0o600 and 'BEGIN PUBLIC KEY' in open(d + '/release.pem').read()
          and 'SOURCE=https://releases.privos-test.org/owner/repo/releases\n' in conf, conf)
    pub = open(d + '/release.pem').read()
    make_key(R, d)
    check('release.py key: the second time it keeps the key', open(d + '/release.pem').read() == pub)
    keep, sys.stderr = sys.stderr, open(os.devnull, 'w')
    check('release.py key: only an https address', R.cmd_key('http://example.org/x', d + '/other.key', ()) == 2 and R.cmd_key('https://example.org/x y', d + '/other.key', ()) == 2 and not os.path.exists(d + '/other.key'))
    sys.stderr = keep

    # ---- a small update file, made by the real tools
    tree = tmp + '/tree'
    os.makedirs(tree + '/usr/share/privos')
    open(tree + '/usr/share/privos/build-epoch', 'w').write('1799000000\n')
    out = tmp + '/dist'
    os.mkdir(out)
    name = 'privos-0.2.0-x86_64.update'
    subprocess.run(['mksquashfs', tree + '/usr', out + '/' + name, '-keep-as-directory', '-quiet', '-no-progress', '-noappend', '-no-xattrs'], check=True, capture_output=True)
    keep, sys.stdout = sys.stdout, open(os.devnull, 'w')
    why = R.write_update(out + '/' + name, '0.2.0', ['What is new', 'Umlaut: ä'], out, name, d + '/release.key', d + '/release.pem')
    sys.stdout = keep
    text = open(out + '/UPDATE', encoding='utf-8').read()
    about = t.described(text)
    check('release.py dist: UPDATE says what the file is, and its signature fits the key in the images', why == '' and about['build'] == 1799000000 and about['file'] == name and about['tag'] == 'v0.2.0'
          and about['size'] == os.path.getsize(out + '/' + name) and about['notes'] == ['What is new', 'Umlaut: ä'] and t.signed(out, d + '/release.pem') == text, (why, text))
    check('an update file is recognised by what it is', t.root_start(out + '/' + name) is None)

    # ---- what is not accepted
    other = tmp + '/other'
    os.mkdir(other)
    make_key(R, other)
    check('another key: refused', refused(lambda: t.signed(out, other + '/release.pem'), t) == 'signature')
    check('an image without a key: said so', refused(lambda: t.signed(out, tmp + '/nothing.pem'), t) == 'no-key')

    def released(key):
        """may an image be released that holds the public half of this key (a folder; None: no key at all)?"""
        for f in ('release.pem', 'update.conf'):
            path = tree + '/usr/share/privos/' + f
            if os.path.exists(path):
                os.remove(path)
            if key:
                shutil.copy(key + '/' + f, path)
        subprocess.run(['mksquashfs', tree + '/usr', tmp + '/try.update', '-keep-as-directory', '-quiet', '-no-progress', '-noappend', '-no-xattrs'], check=True, capture_output=True)
        return R.key_inside(tmp + '/try.update', d + '/release.pem', d + '/update.conf')
    check('release.py dist: an image with the key may be released', released(d) == '', released(d))
    check('release.py dist: one that was built before there was a key, or with another one: refused', 'built before' in released(None) and 'built before' in released(other), (released(None), released(other)))
    w = tmp + '/wrong'
    os.mkdir(w)

    def with_(text_=None, sig=None):
        open(w + '/UPDATE', 'wb').write((text if text_ is None else text_).encode())
        open(w + '/UPDATE.sig', 'wb').write(open(out + '/UPDATE.sig', 'rb').read() if sig is None else sig)
        return refused(lambda: t.signed(w, d + '/release.pem'), t)
    check('the same files again: accepted', with_() == '')
    check('one letter changed: refused', with_(text.replace('0.2.0', '0.2.1', 1)) == 'signature')
    check('something added at the end: refused', with_(text + '\n') == 'signature')
    check('no signature, half of one, one with more: refused', [with_(sig=s) for s in (b'', b'x' * 32, open(out + '/UPDATE.sig', 'rb').read() + b'\n')] == ['answer'] * 3)
    lines = text.split('\n')
    cases = {'nothing': '', 'another kind of file': 'PrivOS package 1\n' + '\n'.join(lines[1:]), 'a newer kind': text.replace('update 1', 'update 2', 1), 'no build': '\n'.join(l for l in lines if not l.startswith('build')),
             'two builds': text + 'build 1799000001\n', 'a build that is no number': text.replace('build 1799000000', 'build 17990000x0'), 'a file name with a folder in it': text.replace('file privos', 'file ../privos'),
             'a hidden file': text.replace('file privos', 'file .privos'), 'a tag that leaves the release': text.replace('tag v', 'tag ../../v'), 'a size of zero': re.sub(r'size \d+', 'size 0', text), 'a short checksum': re.sub(r'sha256 .', 'sha256 ', text)}
    got = {k: refused(lambda: t.described(v), t) for k, v in cases.items()}
    check('%d kinds of damaged descriptions: refused, whoever signed them' % len(cases), all(got.values()), got)
    check('a word that this version does not know is no reason to refuse, and odd notes are left out', len(t.described(text + 'mirror x\nnote \x1b[31mred\nnote ' + 'x' * 400 + '\n')['notes']) == 2)

    # ---- the offer
    t.KEY, t.STATE = d + '/release.pem', tmp + '/state'
    os.makedirs(t.STATE + '/in')

    def arrive(build, version='0.2.0'):
        s = re.sub(r'build \d+', 'build %d' % build, text).replace('version 0.2.0', 'version ' + version)
        open(t.STATE + '/in/UPDATE', 'w').write(s)
        subprocess.run(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey', d + '/release.key', '-in', t.STATE + '/in/UPDATE', '-out', t.STATE + '/in/UPDATE.sig'], check=True)
        return refused(t.take_offer, t)
    check('the first answer is the offer', arrive(1799000000) == '' and t.offered()['build'] == 1799000000)
    check('a newer one replaces it', arrive(1799100000, '0.2.1') == '' and t.offered()['version'] == '0.2.1')
    check('an older one, although it is signed: refused, and the newer offer stays', arrive(1799000000) == 'older' and t.offered()['version'] == '0.2.1')
    open(t.STATE + '/in/UPDATE', 'a').write('note more\n')
    check('a wrong signature: refused, and the offer stays', refused(t.take_offer, t) == 'signature' and t.offered()['version'] == '0.2.1')

    # ---- by hand: the files next to each other
    class A:
        unchecked, sha256, older = False, None, False
    keep, sys.stdout = sys.stdout, open(os.devnull, 'w')
    try:
        ok = t.checked(out + '/' + name, A)
        copy = shutil.copy(out + '/' + name, w + '/' + name)
        shutil.copy(out + '/UPDATE', w); shutil.copy(out + '/UPDATE.sig', w)
        with open(copy, 'r+b') as f:
            f.seek(100); f.write(b'!')
        damaged = refused(lambda: t.checked(copy, A), t)
        open(out + '/plain.img', 'w').write('x')
        no = refused(lambda: t.checked(out + '/plain.img', A), t)
        open(out + '/SHA256SUMS', 'w').write(hashlib.sha256(b'x').hexdigest() + '  plain.img\n')
        sums = t.checked(out + '/plain.img', A)
    finally:
        sys.stdout = keep
    check('by hand: a file next to UPDATE and UPDATE.sig is checked with the signature', ok == 'signed with the release key', ok)
    check('by hand: a damaged file is refused', damaged == 'checksum', damaged)
    check('by hand: a file that UPDATE does not name needs SHA256SUMS, as before', 'no checksum' in no and sums == 'the checksum is right', (no, sums))

    # ---- a file that somebody else could change
    img = tmp + '/user.img'
    with open(img, 'wb') as f:
        f.write(b'a' * 5000); f.seek(7 << 20); f.write(b'b' * 10); f.truncate((9 << 20) + 17)
    with t.out_of_reach(img) as safe:
        same = open(safe, 'rb').read() == open(img, 'rb').read()
        there = safe
        flat = os.stat(safe).st_blocks * 512 < 5 << 20
    check('a file in a folder of a user is copied to root\'s folder first: the same bytes, the holes stay holes, and the copy goes away', same and flat and there.startswith(t.STATE) and not os.path.exists(there), there)


def download(tmp):
    """the part with the network against a stand-in with every kind of bad connection"""
    d = tmp + '/net'
    os.makedirs(d + '/files')
    os.makedirs(d + '/run')
    os.makedirs(d + '/state/in')
    ca, pem = certificates(d, ['releases.privos-test.org', 'files.privos-test.org'])
    big = os.urandom(1 << 20) * 7 + b'end'
    open(d + '/big', 'wb').write(big)
    open(d + '/files/size', 'w').write(str(len(big)))
    text = 'PrivOS update 1\nversion 0.2.0\nbuild 1799000000\nfile privos-0.2.0-x86_64.update\nsize %d\nsha256 %s\ntag v0.2.0\n' % (len(big), hashlib.sha256(big).hexdigest())
    open(d + '/files/UPDATE', 'w').write(text)
    open(d + '/files/UPDATE.sig', 'wb').write(b's' * 64)
    ns = {}
    exec(SITE, ns)
    site = ns['Site'](0, pem, d + '/files', d + '/big', d + '/plan')
    port = ns['PORT'] = site.server_port
    threading.Thread(target=site.serve_forever, daemon=True).start()
    # the tool with other places, and names that lead to this computer
    tool = open(LFS + '/branding/update/privos-update', encoding='utf-8').read()
    for a, b in (("STATE = '/var/lib/privos-update'", "STATE = %r" % (d + '/state')), ("SOURCE = ('/etc/privos/update.conf', '/usr/share/privos/update.conf')", "SOURCE = (%r,)" % (d + '/update.conf'))):
        assert tool.count(a) == 1
        tool = tool.replace(a, b)
    open(d + '/tool', 'w', encoding='utf-8').write(tool)
    open(d + '/update.conf', 'w').write('SOURCE=https://releases.privos-test.org:%d/owner/repo/releases\n' % port)
    fetch = open(LFS + '/branding/update/fetch.py', encoding='utf-8').read().replace("if __name__ == '__main__':", "import socket\n_g = socket.getaddrinfo\nsocket.getaddrinfo = lambda h, *a, **k: _g('127.0.0.1' if h.endswith('privos-test.org') else h, *a, **k)\nif __name__ == '__main__':")
    open(d + '/fetch', 'w', encoding='utf-8').write(fetch)
    shutil.copy(LFS + '/branding/update/download.py', d)
    inn, whole = d + '/state/in/', d + '/state/in/privos-0.2.0-x86_64.update'

    def run(what, plan=None, timeout=120):
        json.dump(plan or {}, open(d + '/plan', 'w'))
        site.log.clear()
        site.cuts = 0
        r = subprocess.run([sys.executable, '-I', '-B', d + '/fetch', what], capture_output=True, text=True, timeout=timeout,
                           env={'PATH': os.environ['PATH'], 'SSL_CERT_FILE': ca, 'PRIVOS_FETCH_RUN': d + '/run', 'PRIVOS_FETCH_TOOL': d + '/tool', 'PRIVOS_FETCH_WAIT': '0.02'})
        try:
            state = json.load(open(d + '/run/state'))
        except ValueError:
            state = None
        return r.returncode, state, r.stderr[-300:]
    r = run('check')
    check('check: the description and its signature arrive', r[0] == 0 and r[1] == {} and open(inn + 'UPDATE').read() == text and os.path.getsize(inn + 'UPDATE.sig') == 64, r)
    check('check: it says nothing about this computer', all(l['agent'] == 'curl/8' and set(l['headers']) <= {'host', 'user-agent', 'accept', 'connection', 'accept-encoding', 'range'} for l in site.log), site.log[:1])
    for what, plan, want in (('no release yet (404)', {'status': 404}, 'no-release'), ('a server in trouble', {'status': 503}, 'no-net'), ('a connection that always breaks', {'dead': True}, 'no-net'),
                             ('a redirect that leaves encryption', {'redirect': 'http://files.privos-test.org:%d'}, 'answer')):
        r = run('check', plan)
        check('check: %s: said clearly, and the earlier answer stays' % what, r[0] == 1 and r[1] == {'error': want, 'failed': 'check'} and open(inn + 'UPDATE').read() == text, r)
    open(d + '/files/UPDATE', 'w').write('x' * 70000)
    check('check: far too much: refused', run('check')[1] == {'error': 'answer', 'failed': 'check'})
    open(d + '/files/UPDATE', 'w').write(text)
    env_ca = ca
    ca = d + '/nothing.pem'
    open(ca, 'w').write(open(certificates_of_another(tmp)).read())
    check('check: a certificate from somebody else: refused', run('check')[1] == {'error': 'no-net', 'failed': 'check'})
    ca = env_ca

    # ---- get
    shutil.copy(d + '/files/UPDATE', d + '/state/offer')
    good = lambda: os.path.exists(whole) and open(whole, 'rb').read() == big and not os.path.exists(whole + '.part')

    def fresh():
        for n in os.listdir(inn):
            if n not in ('UPDATE', 'UPDATE.sig'):
                os.unlink(inn + n)
    r = run('get')
    check('get: the whole file arrives', r[0] == 0 and good(), r)
    fresh()
    r = run('get', {'cut': 1 << 20})
    ranges = [l['range'] for l in site.log if l['host'].startswith('files.')]
    check('get: the connection breaks after every megabyte: it goes on where it was, not from the beginning', r[0] == 0 and good() and len(ranges) >= 7 and ranges[0] == '' and ranges[1] == 'bytes=%d-' % (1 << 20), (r, ranges))
    fresh()
    r = run('get', {'cut': 1 << 20, 'times': 2, 'no-range': True})
    check('get: a server that cannot go on in the middle: from the beginning again', r[0] == 0 and good(), r)
    fresh()
    open(whole + '.part', 'wb').write(big[:2 << 20])
    r = run('get')
    check('get: what an earlier attempt left is used', r[0] == 0 and good() and site.log[-1]['range'] == 'bytes=%d-' % (2 << 20), (r, site.log[-1:]))
    fresh()
    r = run('get', {'dead': True})
    check('get: no connection: it gives up after a while and says so', r[0] == 1 and r[1] == {'error': 'no-net', 'failed': 'get'}, r)
    fresh()
    r = run('get', {'damage': 3 << 20})
    check('get: one bit is wrong: refused, and nothing of it is kept', r[0] == 1 and r[1] == {'error': 'damaged', 'failed': 'get'} and not [n for n in os.listdir(inn) if n.startswith('privos')], (r, os.listdir(inn)))
    open(d + '/big', 'ab').write(b'more')
    r = run('get', {'size': len(big) + 4})
    check('get: more than was signed: refused', r[1] == {'error': 'damaged', 'failed': 'get'} and not [n for n in os.listdir(inn) if n.startswith('privos')], r)
    r = run('get', {'size': 5 << 20})
    check('get: less than was signed: never taken for complete', r[0] == 1 and not os.path.exists(whole), r)
    fresh()
    r = run('get', {'status': 404})
    check('get: the file is not there: said clearly', r[1] == {'error': 'no-release', 'failed': 'get'}, r)
    open(inn + 'privos-0.1.9-x86_64.update', 'w').write('old')
    open(inn + 'privos-0.1.8-x86_64.update.part', 'w').write('old')
    run('get')
    check('get: what is left of other versions goes away', sorted(os.listdir(inn)) == ['UPDATE', 'UPDATE.sig', 'privos-0.2.0-x86_64.update'], os.listdir(inn))
    site.shutdown()


def certificates_of_another(tmp):
    os.makedirs(tmp + '/ca2', exist_ok=True)
    return certificates(tmp + '/ca2', ['releases.privos-test.org'])[0]


# ================================================================================================================== in the VM
NAMES = r"""
# the name server where Tor's would be: every name leads to the same address; what was asked is written down
import socket, struct
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('127.0.0.1', 5353))
while True:
    q, a = s.recvfrom(2000)
    n, i = [], 12
    while q[i]: n.append(q[i + 1:i + 1 + q[i]].decode()); i += 1 + q[i]
    kind = struct.unpack_from('!H', q, i + 1)[0]
    open('/tmp/names.log', 'a').write('.'.join(n) + '\n')
    r = q[:2] + b'\x81\x80' + q[4:6] + (b'\0\1' if kind == 1 else b'\0\0') + b'\0\0\0\0' + q[12:i + 5] + (b'\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4' + bytes([203, 0, 113, 7]) if kind == 1 else b'')
    s.sendto(r, a)
"""
VERSION, FILE = '9.9.9', 'privos-9.9.9-x86_64.update'


class V:
    def __init__(self, img, update, out):
        import updatetest as U
        from vmdesk import Desk
        self.new, self.out, self.restarts = int(U.epoch(img)), out, False
        old = U.older(img, out)                               # the same image, a day older
        os.truncate(old, 12 << 30)
        self.keys = out + '/keys'
        shutil.rmtree(self.keys, ignore_errors=True)
        os.makedirs(self.keys + '/files')
        R = load('rel', HERE + '/release.py')
        make_key(R, self.keys)
        why = R.write_update(update, VERSION, ['A line about what is new.'], self.keys + '/files', FILE, self.keys + '/release.key', self.keys + '/release.pem')
        if why:
            raise SystemExit(why)
        certificates(self.keys, ['releases.privos-test.org', 'files.privos-test.org'])
        self.size = os.path.getsize(update)
        self.d = Desk(old, out, nics=['-nic', 'none'], mem='3G', extra=['-drive', 'file=%s,if=none,id=d1,format=raw,readonly=on' % update, '-device', 'virtio-blk-pci,drive=d1,serial=UPDATEFILE'])

    def sh(self, cmd, timeout=60):
        """what the command prints, without the echo of the command itself"""
        out = self.d.run("printf '@%%s@\\n' '<'; { %s; }; printf '\\n@%%s@\\n' '>'" % cmd, timeout=timeout, show=False).replace('\r', '')
        return out.partition('@<@\n')[2].partition('\n@>@')[0]

    def user(self, cmd, timeout=600):
        return self.sh("su - user -c '%s' 2>&1" % cmd, timeout)

    def ask(self, op, password='', timeout=900):
        try:
            return json.loads(self.sh("printf '%%s\\n' '%s' | su - user -c '/usr/sbin/privos-update ask %s'" % (password, op), timeout))
        except ValueError as e:
            return {'ok': None, 'text': str(e)}

    def plan(self, **p):
        self.sh("printf '%%s' '%s' > /srv/plan; rm -f /srv/plan.log" % json.dumps(p))

    def log(self):
        return [json.loads(l) for l in self.sh('cat /srv/plan.log 2>/dev/null').splitlines() if l.startswith('{')]

    def world(self):
        """a network that leads nowhere, and where Tor would be the page of the project"""
        put = self.d.put
        self.sh('mkdir -p /srv/files; systemctl stop tor; ip link add test0 type veth peer name test1; ip addr add 192.168.77.10/24 dev test0; ip link set test0 up; ip link set test1 up; ip route add default via 192.168.77.1')
        put('/srv/server.pem', open(self.keys + '/server.pem').read(), '600')
        put('/srv/ca.pem', open(self.keys + '/ca.pem').read())
        for n in ('UPDATE', 'UPDATE.sig'):
            put('/srv/files/' + n, open(self.keys + '/files/' + n, 'rb').read())
        put('/srv/site.py', SITE + "\nPORT = 443\ns = Site(9040, '/srv/server.pem', '/srv/files', os.path.realpath('/dev/disk/by-id/virtio-UPDATEFILE'), '/srv/plan')\ns.serve_forever()\n")
        put('/srv/names.py', NAMES)
        self.sh("echo %d > /srv/files/size; mkdir -p /etc/systemd/system/privos-update-fetch@.service.d; printf '[Service]\\nEnvironment=PRIVOS_FETCH_WAIT=1\\n' > /etc/systemd/system/privos-update-fetch@.service.d/test.conf; "
                'systemctl daemon-reload; (setsid python3 -I /srv/site.py > /srv/site.log 2>&1 &); (setsid python3 -I /srv/names.py > /srv/names.err 2>&1 &); sleep 2' % self.size)
        return self.sh('ss -ltnu | grep -cE "127.0.0.1:(9040|5353) "; cat /srv/site.log /srv/names.err').strip()

    def trust(self):
        """from now on somebody vouches for that page: its authority stands in the system's own list (nothing else is told where to look)"""
        self.sh('cat /srv/ca.pem >> /etc/ssl/certs/ca-bundle.crt')

    def key(self):
        self.d.put('/usr/share/privos/release.pem', open(self.keys + '/release.pem').read())
        self.d.put('/etc/privos/update.conf', 'SOURCE=https://releases.privos-test.org/owner/repo/releases\n')


def vm(img, update, out, window_only=False):
    v = V(img, update, out)
    d = v.d
    try:
        check('the VM starts, a day older than the update', d.boot() and v.ask('status').get('build') == v.new - 86400, v.ask('status'))
        v.sh('echo "root:%s" | chpasswd; rm -f /run/privos/gateway-auth' % PW)
        check('the world of the test is there', v.world().startswith('2'), v.sh('cat /srv/site.log /srv/names.err'))
        if not window_only:
            terminal(v)
        else:
            v.key()
            v.trust()
        window(v)
        after(v)
    finally:
        d.close()


def terminal(v):
    """as the desktop user in a terminal: every step, and what must not work"""
    s = v.ask('status')
    ours = os.path.join(os.path.dirname(HERE), 'branding', 'update')
    if os.path.exists(ours + '/release.pem'):            # (the project has a key: every image has its public half)
        pem, conf = (open(ours + f, encoding='utf-8').read() for f in ('/release.pem', '/update.conf'))
        check('the image has the key that signs the releases, and the address of the project', s['key'] is True and v.sh('cat /usr/share/privos/release.pem').split() == pem.split()
              and 'SOURCE=' + s['source'] in conf.split('\n') and not v.log(), s)
        v.sh('mv /usr/share/privos/release.pem /tmp/release.pem.kept')
        s = v.ask('status')
    check('an image without a key: it says so and asks nobody', s.get('ok') and s['key'] is False and v.ask('check').get('error') == 'no-key' and not v.log(), s)
    v.key()
    check('nothing asks by itself', not v.log() and 'privos-test' not in v.sh('cat /tmp/names.log 2>/dev/null'))
    who = v.sh('id -u privos-update').strip()
    v.plan()
    r = v.ask('check')
    check('a page with a certificate that nobody vouches for: refused, it is told nothing', r.get('error') == 'no-net' and not v.log(), (r, v.log()))
    v.trust()
    out = v.user('privos-update check')
    check('privos-update check: there is a newer version', 'Version %s is there' % VERSION in out and 'A line about what is new.' in out and 'privos-update get' in out, out)
    log = v.log()
    check('it was asked by the user without rights, for two small files', log and {str(l['uid']) for l in log} == {who} and len(log) == 4 and all(l['agent'] == 'curl/8' for l in log), log)
    s = v.ask('status')
    check('the state says so too', s['newer'] and s['offer']['build'] == v.new and not s['ready'] and s['job'] == '' and s['checked'] > 0, s)
    # ---- wrong answers
    v.sh('cp /srv/files/UPDATE /srv/keep; sed -i "s/9.9.9$/9.9.8/" /srv/files/UPDATE')
    r = v.ask('check')
    check('a description that somebody has changed: refused, and the offer stays', r.get('error') == 'signature' and (v.ask('status')['offer'] or {}).get('version') == VERSION, r)
    v.sh('cp /srv/keep /srv/files/UPDATE')
    v.plan(dead=True)
    r = v.ask('check')
    check('no connection: said clearly', r.get('error') == 'no-net', r)
    v.sh('fallocate -l $(( $(df --output=avail -B1 /var | tail -n 1) - 900000000 )) /var/full')
    r = v.ask('get')
    check('not enough room: said at once, and nothing is downloaded', r.get('ok') and r['job'] == '' and (r['error'], r['failed'], r['have']) == ('room', 'get', 0), r)
    v.sh('rm -f /var/full')
    # ---- the download, with a bad connection
    v.plan(cut=200 << 20, times=3, slow=0.004)
    v.sh("(su - user -c 'privos-update get' > /tmp/get.log 2>&1 &); sleep 4")
    p = v.sh('P=$(pgrep -u privos-update -f update-fetch | head -n 1); grep -E "^(Uid|NoNewPrivs|Seccomp|CapEff):" /proc/$P/status; cat /proc/$P/cgroup; nsenter -t $P -m sh -c "ls /home; touch /etc/x /usr/x /var/lib/privos-update/x" 2>&1')
    check('the download runs without rights: its own user, no capabilities, a filter for system calls, a read-only system and no home folders', 'Uid:\t%s' % who in p and 'NoNewPrivs:\t1' in p and 'Seccomp:\t2' in p and 'CapEff:\t0000000000000000' in p
          and p.count('Read-only file system') == 3 and '\nuser' not in p.split('.service')[-1], p)
    for _ in range(8):                                     # (0 MB/s for a moment, when the connection has just broken)
        s = v.ask('status')
        if s['speed']:
            break
        time.sleep(1)
    check('the state shows how far it is', s['job'] == 'get' and 0 < s['have'] < v.size and s['speed'] > 0, s)
    w = v.user('echo x >> /var/lib/privos-update/in/%s.part; mv /var/lib/privos-update/in/%s.part /tmp/x; echo x > /var/lib/privos-update/offer; echo x > /run/privos-update/state' % (FILE, FILE))
    check('the desktop user cannot touch the download, the offer or the state', w.count('denied') == 4, w)
    r = v.ask('install', PW)
    check('installing before it is complete: refused', r.get('error') == 'no-file', r)
    v.ask('get')
    for _ in range(100):
        s = v.ask('status')
        if s['job'] != 'get':
            break
        time.sleep(3)
    log = [l['range'] for l in v.log() if l['host'].startswith('files.')]
    check('it is complete, although the connection broke three times', s['ready'] and s['error'] == '' and len(log) >= 4 and all(log[1:]), (s, log))
    check('the terminal showed it', 'MB/s' in v.sh('cat /tmp/get.log'), v.sh('cat /tmp/get.log'))
    # ---- one bit
    v.sh('systemctl stop privos-update-fetch@get; F=/var/lib/privos-update/in/%s; [ -e $F ] || F=/var/lib/privos-update/%s; cp --reflink=auto $F /srv/good; printf X | dd of=$F bs=1 seek=300000000 conv=notrunc status=none' % (FILE, FILE))
    r = v.ask('install', PW)
    check('the file was changed after the download: refused, nothing is installed', r.get('error') == 'checksum' and v.ask('status')['other'] == 0, r)
    v.ask('drop')
    check('deleting the download gives the room back', 'privos-9' not in v.sh('find /var/lib/privos-update') and v.ask('status')['have'] == 0, v.sh('find /var/lib/privos-update'))
    # ---- who may do what
    codes = [v.ask('install', 'wrong-%d' % i).get('error') for i in range(6)]
    check('wrong passwords: refused five times, then a pause of a minute', codes == ['bad-password'] * 5 + ['locked'], codes)
    v.sh('rm -f /run/privos/gateway-auth')
    out = v.sh("su -s /bin/sh nobody -c '/usr/sbin/privos-update ask check'; su -s /bin/sh privos-update -c '/usr/sbin/privos-update ask status'; su - user -c 'privos-update install; privos-update back; privos-update clean' 2>&1")
    check('nobody else can ask, and the desktop user cannot install without root\'s password', out.count('no-service') == 2 and out.count('only root can do this') == 3, out)
    v.sh('rm -f /srv/good')


def window(v):
    """Settings > Updates with the mouse and the keyboard: look, download, install"""
    import theme
    d = v.d
    v.plan(slow=0.003)
    d.start_desktop()
    d.user('privos-shell settings updates')
    time.sleep(5)
    win = next((c for c in json.loads(v.sh('cat /tmp/none 2>/dev/null; su user -c ". /tmp/qsenv; hyprctl clients -j"') or '[]') if c.get('title') == 'PrivOS Settings'), None)
    if not check('Settings > Updates: the window is there', win is not None):
        return
    ox, oy = win['at']

    def cursor():
        m = re.search(r'(-?\d+), *(-?\d+)', d.user('hyprctl cursorpos', show=False))
        return (int(m.group(1)), int(m.group(2))) if m else None

    def until(what, t):
        for _ in range(t):
            s = v.ask('status')
            if what(s):
                return s
            time.sleep(1)
        return s
    d.shot('updates-1-before')
    d.vm.click_at(ox + 912, oy + 207, cursor)                  # "Look now"
    s = until(lambda s: s.get('newer'), 60)
    time.sleep(3)
    d.shot('updates-2-offer')
    check('Settings > Updates: "Look now" finds the version', s.get('newer'), s)
    d.vm.click_at(ox + 912, oy + 254, cursor)                  # "Download"
    s = until(lambda s: s.get('have', 0) > 100 << 20, 90)
    time.sleep(2)
    d.shot('updates-3-download')
    check('Settings > Updates: "Download" downloads', s.get('job') == 'get' and s['have'] > 100 << 20, s)
    s = until(lambda s: s.get('job') == '', 300)
    d.vm.move_to(ox + 100, oy + 640, cursor)
    time.sleep(3)
    f = theme.fields(d.shot('updates-4-ready'), ox + 280, oy, oy + 680)
    if not check('Settings > Updates: complete, and it asks for root\'s password', s.get('ready') and len(f) == 1, (s, f)):
        return
    d.vm.click_at(ox + 340, f[0], cursor)
    time.sleep(0.5)
    d.vm.type(PW)
    d.vm.key('ret')
    time.sleep(4)
    d.shot('updates-5-installing')
    s = until(lambda s: s.get('other_new'), 300)
    time.sleep(7)
    d.shot('updates-6-installed')
    check('Settings > Updates: the new version is on the disk and starts next', s.get('other') == v.new and s['other_new'] and s['other_next'] and not s['newer'], s)
    left = v.sh('find /var/lib/privos-update -type f')
    check('the downloaded file is gone: it would only take room', FILE not in left, left)
    d.vm.click_at(ox + 905, oy + 359, cursor)                  # "Restart ..."
    time.sleep(2)
    d.shot('updates-7-restart')
    layers = d.user('hyprctl layers', show=False)
    if check('Settings > Updates: "Restart ..." opens the power menu', 'privos-power' in layers, layers):
        d.vm.key('r')                                          # Restart
        v.restarts = True


def after(v):
    """the restart into the new version"""
    d = v.d
    if not v.restarts:
        v.sh('sync')
        d.vm.send('reboot\r')
    time.sleep(8)
    d.vm.buf = ''
    if not check('the computer starts again', d.vm.expect(r'privos login:', 200) and d.vm.login_root(PW)):
        return
    time.sleep(6)
    s = v.ask('status')
    check('the new version runs, the old one is the way back, and root\'s password is still the same', s.get('build') == v.new and s['other'] == v.new - 86400 and not s['other_next'], s)
    check('... and it stays: the first login has confirmed it', re.search(r'privos_build="?%d' % v.new, v.sh('cat /boot/grub/builds.cfg')) is not None, v.sh('cat /boot/grub/builds.cfg'))
    v.world()
    v.key()
    v.trust()
    out = v.user('privos-update check')
    check('it asks again and knows that it is the newest', 'This is the newest version' in out, out)
    r = v.ask('back', PW)
    check('the way back can be chosen with root\'s password', r.get('ok') and r['other_next'], r)
    out = v.sh('systemctl --failed --no-legend --plain')
    check('no failed service', not [l for l in out.splitlines() if l.strip() and 'privos-update-fetch' not in l], out)


if __name__ == '__main__':
    args = [os.path.abspath(a) for a in sys.argv[1:] if not a.startswith('--')]
    if '--window' not in sys.argv and '--vm' not in sys.argv:
        host()
    if '--host' not in sys.argv:
        vm(args[0], args[1], args[2], '--window' in sys.argv)
    print('\nupdatenettest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED:\n  - %s' % (len(bad), '\n  - '.join(bad))))
    sys.exit(1 if bad else 0)
