#!/usr/bin/env python3
"""New versions of the browser without a new PrivOS (branding/zenup; docs/UPDATE.md, "The browser and the apps"). A stand-in plays GitHub, nobody else is asked.

    python3 -I tools/zenuptest.py --host             the question, the download, unpacking (also of archives made to do harm), root's side with real mounts in a
                                                     namespace of its own, and the trial run with the Zen of rootfs/
    python3 -u -I tools/zenuptest.py IMAGE OUTDIR    in a VM, on a disposable copy: PrivOS finds a newer Zen by itself, loads it through Tor's door, tries it and puts
                                                     it in place under and without a running browser; the profile stays; back and forward; a version that is broken

Every line is ok or FAIL; the exit code is the number of FAILs."""
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
B = LFS + '/branding/zenup'
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
bad, total = [], 0


def check(what, ok, detail=''):
    global total
    total += 1
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '   [%s]' % str(detail)[:1500]), flush=True)
    if not ok:
        bad.append(what)
    return ok


def ini(version, build):
    return '[App]\nVendor=Mozilla\nName=Zen\nRemotingName=zen\nVersion=%s\nProfile=zen\nBuildID=%s\n' % (version, build)


def small_zen(version, build, extra=()):
    """a browser in a few files, packed like the real one; extra: more members for the archive -> bytes"""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode='w:xz') as t:
        def add(name, data=b'', mode=0o644, **more):
            m = tarfile.TarInfo(name)
            m.size, m.mode, m.uid, m.gid = len(data), mode, 1001, 1001
            for k, v in more.items():
                setattr(m, k, v)
            t.addfile(m, io.BytesIO(data))
        for d in ('zen', 'zen/browser', 'zen/defaults', 'zen/defaults/pref'):
            add(d, mode=0o755, type=tarfile.DIRTYPE)
        add('zen/application.ini', ini(version, build).encode())
        add('zen/zen', b'#!/bin/sh\necho ' + version.encode() + b'\n', 0o755)
        add('zen/zen-bin', b'ELF', 0o4755)
        add('zen/updater', b'ELF', 0o755)
        add('zen/browser/omni.ja', os.urandom(1200000))
        for more in extra:
            add(**more)
    return raw.getvalue()


# The two hosts of GitHub that are asked, and the one behind the redirect; `plan` (a file) says how they misbehave
SITE = r'''
import http.server, json, os, re, ssl, sys, time
class Site(http.server.ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, port, pem, folder):
        self.folder, self.cuts = folder, 0
        super().__init__(('127.0.0.1', port), Handler)
        c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain(pem)
        self.socket = c.wrap_socket(self.socket, server_side=True, do_handshake_on_connect=False)
    def handle_error(self, request, client_address): pass
class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def do_GET(self):
        s = self.server
        plan = json.load(open(s.folder + '/plan'))
        host, rng = self.headers.get('Host', '').split(':')[0], self.headers.get('Range', '')
        open(s.folder + '/log', 'a').write(json.dumps({'host': host, 'path': self.path, 'range': rng, 'agent': self.headers.get('User-Agent', ''), 'headers': sorted(k.lower() for k in self.headers.keys())}) + '\n')
        tag, sha, size = plan['tag'], plan['sha256'], plan['size']
        if plan.get('dead'): self.close_connection = True; return
        F = 'zen.linux-x86_64.tar.xz'
        P = '/zen-browser/desktop/releases'
        if host == 'api.github.com':
            if plan.get('api'): return self.reply(plan['api'], b'{"message": "API rate limit exceeded"}')
            if self.path != '/repos' + P + '/latest': return self.reply(404, b'{}')
            o = {'tag_name': tag, 'draft': False, 'prerelease': bool(plan.get('pre')), 'body': 'x' * 5000,
                 'assets': [{'name': 'zen-x86_64.AppImage', 'size': 5, 'digest': 'sha256:' + '0' * 64}, {'name': F, 'size': size, 'digest': 'sha256:' + sha}]}
            return self.reply(200, json.dumps(o).encode())
        if host == 'github.com':
            if plan.get('page'): return self.reply(plan['page'], b'no')
            if self.path == P + '/latest':
                self.send_response(302); self.send_header('Location', plan['base'] + P + '/tag/' + tag); self.send_header('Content-Length', '0'); self.end_headers(); return
            if self.path == P + '/tag/' + tag: return self.reply(200, b'<html>' + b'y' * 300000)
            if self.path == P + '/expanded_assets/' + tag:
                row = '<li><a href="%s/download/%s/%s" data-turbo="false"><span>%s</span></a> <clipboard-copy value="sha256:%s">sha256:%s</clipboard-copy> 111 MB</li>\n'
                return self.reply(200, ('<div>' + row % (P, tag, 'zen-x86_64.AppImage', 'zen-x86_64.AppImage', '0' * 64, '0' * 64) + row % (P, tag, F, F, sha, sha)).encode())
            if self.path == P + '/download/%s/%s' % (tag, F):
                self.send_response(302); self.send_header('Location', plan['files'] + '/x/file?token=1'); self.send_header('Content-Length', '0'); self.end_headers(); return
            return self.reply(404, b'no')
        if not host.endswith('githubusercontent.com'): return self.reply(404, b'no')
        data = open(s.folder + '/file', 'rb'); full = os.path.getsize(s.folder + '/file')
        m = re.fullmatch(r'bytes=(\d+)-', rng); start = int(m[1]) if m else 0
        if start >= full:
            self.send_response(416); self.send_header('Content-Range', 'bytes */%d' % full); self.send_header('Content-Length', '0'); self.end_headers(); return
        self.send_response(206 if m else 200)
        if m: self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, full - 1, full))
        self.send_header('Content-Length', str(full - start)); self.end_headers()
        data.seek(start); sent = 0
        while (b := data.read(1 << 17)):
            if plan.get('cut') and s.cuts < plan.get('times', 1 << 30) and sent + len(b) > plan['cut']:
                s.cuts += 1; self.wfile.write(b[:max(0, plan['cut'] - sent)]); self.wfile.flush(); self.connection.close(); return
            self.wfile.write(b); sent += len(b)
            if plan.get('slow'): time.sleep(plan['slow'])
    def reply(self, code, b):
        self.send_response(code); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
'''


class Fake:
    """GitHub on this computer"""
    def __init__(self, d):
        import updatenettest
        os.makedirs(d + '/pki')
        self.ca, pem = updatenettest.certificates(d + '/pki', ['github.com', 'api.github.com', 'release-assets.githubusercontent.com'])
        self.d = d + '/site'
        os.makedirs(self.d)
        ns = {}
        exec(SITE, ns)
        self.site = ns['Site'](0, pem, self.d)
        self.port = self.site.server_port
        threading.Thread(target=self.site.serve_forever, daemon=True).start()

    def offer(self, name, data, **plan):
        with open(self.d + '/file', 'wb') as f:
            f.write(data)
        self.site.cuts = 0
        with open(self.d + '/log', 'w'):
            pass
        with open(self.d + '/plan', 'w') as f:
            json.dump({'tag': name, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data), 'base': 'https://github.com:%d' % self.port,
                       'files': 'https://release-assets.githubusercontent.com:%d' % self.port} | plan, f)

    def log(self):
        return [json.loads(l) for l in open(self.d + '/log')]

    def env(self):
        return {'SSL_CERT_FILE': self.ca, 'PRIVOS_FETCH_WAIT': '0.02', 'PRIVOS_ZEN_PAGE': 'https://github.com:%d/zen-browser/desktop' % self.port,
                'PRIVOS_ZEN_API': 'https://api.github.com:%d/repos/zen-browser/desktop' % self.port}


def fetcher(d):
    """net.py for this computer: the names of GitHub lead here"""
    os.makedirs(d, exist_ok=True)
    s = open(B + '/net.py', encoding='utf-8').read()
    s = s.replace("if __name__ == '__main__':", "import socket\n_g = socket.getaddrinfo\nsocket.getaddrinfo = lambda h, *a, **k: _g('127.0.0.1' if 'github' in str(h) else '192.0.2.1', *a, **k)\nif __name__ == '__main__':")
    with open(d + '/net', 'w', encoding='utf-8') as f:
        f.write(s)
    shutil.copy(LFS + '/branding/update/download.py', d)
    return d + '/net'


# ==================================================================================================== the user without rights
def net(tmp):
    gh = Fake(tmp + '/net')
    prog, inn, run_ = fetcher(tmp + '/prog'), tmp + '/in', tmp + '/run'
    os.makedirs(inn)
    os.makedirs(run_)

    def go(what):
        r = subprocess.run([sys.executable, '-I', '-B', prog, what], capture_output=True, text=True, timeout=120,
                           env={'PATH': os.environ['PATH'], 'PRIVOS_ZEN_IN': inn, 'PRIVOS_ZEN_RUN': run_} | gh.env())
        return r.returncode, json.load(open(run_ + '/state')), r.stderr[-300:]

    def release():
        return json.load(open(inn + '/release'))
    good = small_zen('1.29b', '20270105101500')
    gh.offer('1.29b', good)
    r = go('look')
    want = {'tag': '1.29b', 'sha256': hashlib.sha256(good).hexdigest(), 'size': len(good)}
    check('look: the newest release, its size and its checksum', r[0] == 0 and release() == want, r)
    seen = gh.log()
    check('... one question, and it says nothing about this computer', len(seen) == 1 and seen[0]['agent'] == 'curl/8' and set(seen[0]['headers']) <= {'host', 'user-agent', 'accept', 'accept-encoding', 'connection'}, seen)
    for code in (403, 429):
        os.unlink(inn + '/release')
        gh.offer('1.29b', good, api=code)
        r = go('look')
        check('look: too many have asked from this address (%d): the page for people says the same, except the size' % code, r[0] == 0 and release() == want | {'size': None}, (r, gh.log()))
        check('... the first way was asked only once', len([x for x in gh.log() if x['host'].startswith('api.')]) == 1, gh.log())
    os.unlink(inn + '/release')
    gh.offer('1.29b', good, api=403, page=429)
    r = go('look')
    check('look: both say no: "busy" or no connection, and there is no answer', r[0] and r[1].get('error') in ('busy', 'no-net') and not os.path.exists(inn + '/release'), r)
    gh.offer('1.29b', good, dead=True)
    r = go('look')
    check('look: no connection', r[0] and r[1] == {'error': 'no-net'}, r)
    for what, plan in (('a name with odd letters', {'tag': '../../x'}), ('no checksum', {'sha256': ''}), ('a file of 3 GB', {'size': 3 << 30, 'page': 404}), ('a test version', {'pre': True, 'page': 404})):
        gh.offer('1.29b', good, **plan)
        r = go('look')
        check('look: %s: refused' % what, r[0] and r[1].get('error') in ('answer', 'no-net') and not os.path.exists(inn + '/release'), (r, os.listdir(inn)))

    gh.offer('1.29b', good)
    go('look')
    open(inn + '/zen-0123456789abcdef.part', 'w').write('old')
    os.makedirs(inn + '/tree/x')
    gh.offer('1.29b', good, cut=300000)
    r = go('get')
    check('get: the connection breaks again and again: the file is whole in the end, and what is left of others goes away',
          r[0] == 0 and open(inn + '/zen.tar.xz', 'rb').read() == good and sorted(os.listdir(inn)) == ['release', 'zen.tar.xz'] and len([x for x in gh.log() if x['range']]) >= 2, (r, os.listdir(inn), len(gh.log())))
    os.unlink(inn + '/zen.tar.xz')
    json.dump(want | {'size': None}, open(inn + '/release', 'w'))
    gh.offer('1.29b', good, cut=400000, times=2)
    r = go('get')
    check('get: nobody has said the size: the first answer does', r[0] == 0 and open(inn + '/zen.tar.xz', 'rb').read() == good, (r, os.listdir(inn)))
    os.unlink(inn + '/zen.tar.xz')
    with open(inn + '/zen-' + want['sha256'][:16] + '.part', 'wb') as f:
        f.write(good)
    r = go('get')
    check('get: ... and what is there is all there is', r[0] == 0 and open(inn + '/zen.tar.xz', 'rb').read() == good, (r, os.listdir(inn)))
    os.unlink(inn + '/zen.tar.xz')
    json.dump(want, open(inn + '/release', 'w'))
    gh.offer('1.29b', good[:-5] + b'12345')
    r = go('get')
    check('get: not what the checksum says: refused, and nothing of it is kept', r[0] and r[1] == {'error': 'damaged'} and os.listdir(inn) == ['release'], (r, os.listdir(inn)))

    json.dump(want | {'size': None}, open(inn + '/release', 'w'))
    gh.offer('1.29b', b'')
    os.truncate(gh.d + '/file', 500 << 20)
    r = go('get')
    check('get: nobody has said the size, and it is far too big: refused', r[0] and r[1] == {'error': 'answer'} and not os.path.exists(inn + '/zen.tar.xz'), (r, os.listdir(inn)))
    os.truncate(gh.d + '/file', 0)

    def unpack(data):
        shutil.rmtree(inn + '/tree', ignore_errors=True)
        with open(inn + '/zen.tar.xz', 'wb') as f:
            f.write(data)
        return go('unpack')
    r = unpack(good)
    t = inn + '/tree/zen/'
    check('unpack: files and folders, no special bits', r[0] == 0 and open(t + 'application.ini').read() == ini('1.29b', '20270105101500') and os.stat(t + 'zen-bin').st_mode & 0o7777 == 0o755 and
          os.stat(t + 'application.ini').st_mode & 0o7777 == 0o644 and os.listdir(inn + '/tree') == ['zen'] and not os.path.exists(inn + '/zen.tar.xz'), (r, os.listdir(inn)))
    victim = tmp + '/victim'
    open(victim, 'w').write('mine')
    for what, member in (('a link to somewhere else', dict(name='zen/x', type=tarfile.SYMTYPE, linkname=victim)), ('a hard link', dict(name='zen/x', type=tarfile.LNKTYPE, linkname='zen/zen')),
                         ('a way out of the folder', dict(name='zen/../../../victim', data=b'yours')), ('an absolute path', dict(name=victim, data=b'yours')),
                         ('a second folder', dict(name='other/x', data=b'x')), ('a device', dict(name='zen/null', type=tarfile.CHRTYPE, devmajor=1, devminor=3)), ('a pipe', dict(name='zen/p', type=tarfile.FIFOTYPE))):
        r = unpack(small_zen('1.29b', '20270105101500', [member]))
        check('unpack: %s: refused' % what, r[0] and r[1] == {'error': 'answer'} and open(victim).read() == 'mine', r)
    r = unpack(small_zen('1.29b', '20270105101500', [dict(name='zen/f%d' % i) for i in range(5001)]))
    check('unpack: too many files: refused', r[0] and r[1] == {'error': 'answer'}, r)
    r = unpack(good[:len(good) // 2])
    check('unpack: half an archive: refused', r[0] and r[1] == {'error': 'answer'}, r)
    r = unpack(b'hello')
    check('unpack: no archive at all: refused', r[0] and r[1] == {'error': 'answer'}, r)


# ==================================================================================================== root's side
def load(root):
    os.environ['PRIVOS_ROOT'] = root
    spec = importlib.util.spec_from_loader('zenup', importlib.machinery.SourceFileLoader('zenup', B + '/zenup'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


SYSTEMCTL = r'''#!%(py)s -I
import json, os, subprocess, sys
D = %(d)r
a = sys.argv[1:]
open(D + '/systemctl.log', 'a').write(' '.join(a) + '\n')
if a[0] == 'start':
    n = a[-1].removeprefix('privos-zenup-').removesuffix('.service')
    if n in ('look', 'get', 'unpack'):
        sys.exit(subprocess.run([%(py)r, '-I', '-B', %(prog)r, n], stderr=subprocess.DEVNULL).returncode)
    if n == 'try':
        code = int(open(D + '/try').read())
        open(D + '/code', 'w').write(str(code))
        open(D + '/tried', 'w').write(' '.join(sorted(os.listdir(%(root)r + '/var/lib/privos-zen/new'))))
        sys.exit(1 if code else 0)
elif a[0] == 'show':
    print(open(D + '/code').read())
'''


def root_side(tmp):
    """(in a namespace where this process is root and may mount)"""
    root, d = tmp + '/root', tmp + '/sys'
    os.makedirs(d + '/bin')
    zen = root + '/usr/lib/zen'
    for p in ('/distribution', '/defaults/pref'):
        os.makedirs(zen + p)
    os.makedirs(root + '/run/privos-zenup')
    os.makedirs(root + '/run/privos')
    open(zen + '/application.ini', 'w').write(ini('1.28b', '20261222114315'))
    open(zen + '/privos.cfg', 'w').write('// first\n')
    open(zen + '/distribution/policies.json', 'w').write('{}\n')
    open(zen + '/defaults/pref/autoconfig.js', 'w').write('// auto\n')
    shutil.copy('/usr/bin/sleep', zen + '/zen-bin')
    gh = Fake(tmp + '/gh')
    prog = fetcher(tmp + '/prog2')
    with open(d + '/bin/systemctl', 'w') as f:
        f.write(SYSTEMCTL % {'py': sys.executable, 'd': d, 'prog': prog, 'root': root})
    os.chmod(d + '/bin/systemctl', 0o755)
    open(d + '/try', 'w').write('0')
    os.environ.update({'PATH': d + '/bin:' + os.environ['PATH'], 'PRIVOS_ZEN_IN': root + '/var/lib/privos-zen/in', 'PRIVOS_ZEN_RUN': root + '/run/privos-zenup'} | gh.env())
    Z = load(root)

    class Me:
        pw_uid = pw_gid = 0
    sys.modules['pwd'] = type(sys)('pwd')
    sys.modules['pwd'].getpwnam = lambda n: Me

    def says():
        return json.load(open(root + '/run/privos/zenup.json'))

    def inside():
        return open(zen + '/application.ini').read().split('Version=')[1].split('\n')[0]

    def fresh(name):
        """the program of a new version is one that runs: the test needs a browser that runs"""
        for b in Z.ready():
            p = '%s/%d/zen-bin' % (Z.HOME, b)
            if os.path.getsize(p) < 100:
                shutil.copy('/usr/bin/sleep', p)

    def ask(*reqs):
        out = io.StringIO()
        Z.session(io.StringIO(''.join(json.dumps(r) + '\n' for r in reqs)), out)
        return [json.loads(l) for l in out.getvalue().splitlines()]

    def reboot():
        while Z.covered():
            subprocess.run(['umount', zen], check=True)
        shutil.rmtree(root + '/run/privos')
        os.makedirs(root + '/run/privos')
        Z.boot()

    # ---- what is newer, and when to look
    tags = ['1.7.6b', '1.27b', '1.27.1b', '1.28b', '1.28.1b', '1.29', '2.0b', '10.0']
    check('versions are put into the right order', sorted(tags, key=Z.order) == tags)
    T = 1800000000
    check('time to look: once a day', Z.due({}, T) and not Z.due({'looked': T - 3600}, T) and not Z.due({'looked': T - 20 * 3600}, T) and Z.due({'looked': T - 24 * 3600}, T))
    check('... after a failure an hour later, then two, four ... up to twelve', [Z.due({'looked': T - 90000, 'fails': n, 'failed': T - h * 3600}, T) for n, h in ((1, 1), (2, 1), (2, 2), (4, 7), (4, 8), (30, 11), (30, 12))] ==
          [True, False, True, False, True, False, True])
    check('... never when it is switched off; a clock that was wrong once does not matter', not Z.due({'auto': False}, T) and Z.due({'looked': T + 10 ** 8}, T))
    open(root + '/run/privos/private-active', 'w').close()
    check('... not while a Private session runs', not Z.due({}, T))
    os.unlink(root + '/run/privos/private-active')

    # ---- the first start, and a new version
    Z.boot()
    s = says()
    check('at the start: the version of the image, automatic from the start', s['version'] == '1.28b' and s['auto'] and s['before'] == s['waiting'] == '' and not Z.covered(), s)
    one = small_zen('1.29b', '20270105101500')
    gh.offer('1.28b', one)
    Z.now()
    s = says()
    check('the newest release is the one that is here: nothing is loaded', s['version'] == '1.28b' and s['looked'] > time.time() - 60 and not s['error'] and not [x for x in gh.log() if '/download/' in x['path']], (s, gh.log()))
    gh.offer('1.29b', one, slow=0.12)
    seen = []
    say, Z.say = Z.say, lambda st, **m: (seen.append(m), say(st, **m))
    Z.now()
    Z.say = say
    s = says()
    check('a newer one: loaded, unpacked, tried, in place', s['version'] == '1.29b' == inside() and Z.covered() and s['before'] == '1.28b' and s['since'] > time.time() - 60 and not s['error'], s)
    check('... how far the download is can be seen', any(m.get('job') == 'get' and 0 < m['have'] <= m['size'] == len(one) for m in seen) and [m.get('job') for m in seen][0] == 'look' and any(m.get('job') == 'check' for m in seen), seen)
    n = root + '/var/lib/privos-zen/20270105101500/'
    check('... with the settings of PrivOS, without the program that updates by itself', open(n + 'privos.cfg').read() == '// first\n' and os.path.exists(n + 'distribution/policies.json') and
          not os.path.exists(n + 'updater') and 'privos.cfg' in open(d + '/tried').read(), os.listdir(n))
    w = subprocess.run(['touch', zen + '/x'], capture_output=True, text=True)
    check('... nobody can write there; the image\'s own files are untouched below', w.returncode and 'ead-only' in w.stderr, w)
    check('... and nothing is left of the way there', sorted(os.listdir(Z.HOME)) == ['20270105101500', 'in', 'state.json'] and os.listdir(Z.IN) == ['release'], (os.listdir(Z.HOME), os.listdir(Z.IN)))
    fresh('1.29b')

    # ---- under a running browser
    p = subprocess.Popen([zen + '/zen-bin', '60'])
    time.sleep(0.2)
    gh.offer('1.30b', small_zen('1.30b', '20270112101500'))
    Z.now()
    s = says()
    check('a browser runs: the new version waits', s['version'] == '1.29b' == inside() and s['waiting'] == '1.30b' and os.path.exists(root + '/run/privos/zen-waiting'), s)
    a, b = __import__('socket').socketpair()
    Z.switch(b)
    check('... also when a second one is started', inside() == '1.29b')
    p.kill()
    p.wait()
    q = subprocess.Popen(['tail', '-F', '/usr/bin/zen'], stderr=subprocess.DEVNULL)          # (looks like the start script of somebody else's browser)
    time.sleep(0.2)
    Z.settle(Z.loaded())
    check('... or is just about to start', inside() == '1.29b')
    q.kill()
    q.wait()
    Z.switch(b)
    s = says()
    check('no browser runs any more: the next start puts it in place', inside() == '1.30b' == s['version'] and not s['waiting'] and not os.path.exists(root + '/run/privos/zen-waiting'), s)
    fresh('1.30b')
    gh.offer('1.31b', small_zen('1.31b', '20270119101500'))
    Z.now()
    fresh('1.31b')
    check('two versions are kept besides the image\'s', sorted(Z.ready().values()) == ['1.30b', '1.31b'] and says()['version'] == '1.31b', Z.ready())

    # ---- back and forward
    r = ask({'do': 'back'})
    s = says()
    check('back: the version before', r == [{'ok': True}] and s['version'] == '1.30b' == inside() and s['left'] == '1.31b' and s['before'] == '1.28b', s)
    ask({'do': 'back'})
    s = says()
    check('back once more: the one of the image, uncovered', s['version'] == '1.28b' == inside() and not Z.covered() and s['before'] == '' and s['left'] == '1.31b', s)
    reboot()
    s = says()
    check('... it stays so after a restart, and nothing is deleted', s['version'] == '1.28b' and sorted(Z.ready().values()) == ['1.30b', '1.31b'], s)
    Z.now()
    check('... the same version is not taken again', says()['version'] == '1.28b')
    ask({'do': 'forward'})
    check('forward: the newest one', says()['version'] == '1.31b' == inside() and says()['left'] == '')
    ask({'do': 'back'})
    gh.offer('1.32b', small_zen('1.32b', '20270126101500'))
    Z.now()
    fresh('1.32b')
    check('gone back, and then a newer one appears: that one is used', says()['version'] == '1.32b' == inside() and 'back' in Z.loaded(), says())

    # ---- a version that does not work
    for code, why in ((1, 'start'), (3, 'settings')):
        open(d + '/try', 'w').write(str(code))
        tag = '1.33%s' % 'bc'[code == 3]
        gh.offer(tag, small_zen(tag, '20270202101%d00' % code))
        Z.now()
        s = says()
        check('a version that %s: not used, and said so' % ('does not run' if code == 1 else 'does not keep to PrivOS\'s settings'), s['version'] == '1.32b' == inside() and s['error'] == why and s['bad'] == tag and
              '20270202101%d00' % code not in os.listdir(Z.HOME), s)
    for _ in range(3):
        Z.now()
    gh.offer('1.33c', b'x', dead=False)
    Z.now()
    loads = [x for x in gh.log() if '/download/' in x['path']]
    check('... it is tried three times, not every day for ever', not loads and says()['bad'] == '1.33c' and not says()['error'], (loads, says()))
    open(d + '/try', 'w').write('0')
    gh.offer('1.34b', small_zen('1.99b', '20260101000000'))
    Z.now()
    check('a file that is older than its name says: not used', says()['error'] == 'answer' and inside() == '1.32b', says())
    gh.offer('1.35b', one[:-3] + b'abc', sha256='1' * 64)
    Z.now()
    check('a damaged file: not used', says()['error'] == 'damaged' and inside() == '1.32b', says())
    gh.offer('1.35b', one, dead=True)
    Z.now()
    check('no connection: said so, and another try in an hour', says()['error'] == 'no-net' and Z.loaded()['fails'] >= 1 and not Z.due(Z.loaded(), int(time.time())) and Z.due(Z.loaded() | {'fails': 1}, int(time.time()) + 3700), says())

    # ---- a new PrivOS
    while Z.covered():
        subprocess.run(['umount', zen], check=True)
    open(zen + '/privos.cfg', 'w').write('// second\n')
    reboot()
    check('a new PrivOS brings new settings: the version in place gets them, too', inside() == '1.32b' and open(zen + '/privos.cfg').read() == '// second\n' and Z.covered(), says())
    while Z.covered():
        subprocess.run(['umount', zen], check=True)
    open(zen + '/application.ini', 'w').write(ini('1.40b', '20270301000000'))
    reboot()
    s = says()
    check('... and a newer browser: that one is used, the older ones are deleted', s['version'] == '1.40b' == inside() and not Z.covered() and not Z.ready() and s['before'] == '', (s, Z.ready()))

    # ---- a user without rights who has gone bad
    os.makedirs(Z.IN, exist_ok=True)
    shutil.rmtree(Z.IN + '/tree', ignore_errors=True)
    os.symlink(root + '/usr/lib', Z.IN + '/tree')
    try:
        Z.adopt(Z.HOME + '/new')
        r = 'taken'
    except (OSError, Z.Stop) as e:
        r = type(e).__name__
    check('the unpacked folder is a link to the system: refused, and nothing is moved', r != 'taken' and os.path.exists(zen + '/zen-bin'), r)
    os.unlink(Z.IN + '/tree')
    os.makedirs(Z.IN + '/tree/zen')
    os.symlink('/etc/shadow', Z.IN + '/tree/zen/application.ini')
    try:
        Z.adopt(Z.HOME + '/new')
        r = 'taken'
    except (OSError, Z.Stop) as e:
        r = type(e).__name__
    check('... a link in it: refused', r != 'taken', r)
    shutil.rmtree(Z.HOME + '/new', ignore_errors=True)
    for name in ('release', 'state'):
        path = (Z.IN + '/release') if name == 'release' else Z.TOLD
        if os.path.lexists(path):
            os.unlink(path)
        os.mkfifo(path)
        t0 = time.time()
        Z.raw(path)
        check('... a pipe instead of the file "%s": root does not wait for it' % name, time.time() - t0 < 1)
        os.unlink(path)
    r = ask({'do': 'rm -rf'}, {'x': 1}, 7, {'do': 'auto', 'on': False})
    check('a question that makes no sense', [x['ok'] for x in r] == [False, False, False, True] and says()['auto'] is False and not Z.due(Z.loaded(), T), r)
    while Z.covered():
        subprocess.run(['umount', zen], check=True)


# ==================================================================================================== the trial run
def trial(tmp):
    real = LFS + '/rootfs/usr/lib/zen'
    if not os.access(real + '/zen', os.X_OK):
        print('skip  the trial run (no rootfs here)')
        return

    def go(tree):
        home = tempfile.mkdtemp(dir=tmp)
        r = subprocess.run(['unshare', '-rn', 'sh', '-c', 'ip link set lo up; exec env -i PATH=/usr/bin HOME=%s TMPDIR=%s LANG=C.UTF-8 PRIVOS_ZEN=%s %s -I %s/try.py' % (home, home, tree, sys.executable, B)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=240)
        return r.returncode, ''.join(l + '\n' for l in (r.stdout + r.stderr).splitlines() if 'zenup-try' in l or 'Error' in l)[-900:]
    r = go(real)
    check('the trial run: Zen runs without a screen and a network, and every setting of privos.cfg is in force', r[0] == 0 and 'are in force' in r[1], r)
    work = os.path.dirname(LFS) + '/lfs/.zenup-try'
    shutil.rmtree(work, ignore_errors=True)
    try:
        subprocess.run(['cp', '-r', '--reflink=auto', real, work], check=True)
        s = open(work + '/privos.cfg', encoding='utf-8').read()
        i = s.index('lockPref("toolkit.coverage')
        open(work + '/privos.cfg', 'w', encoding='utf-8').write(s[:i] + 'thisIsNotThere();\n' + s[i:])
        r = go(work)
        check('... settings that stop half way: noticed', r[0] == 3 and 'app.normandy.enabled' in r[1], r)
        open(work + '/privos.cfg', 'w', encoding='utf-8').write(s)
        open(work + '/distribution/policies.json', 'a').write('}')
        r = go(work)
        check('... rules that the browser cannot read: noticed', r[0] not in (0, None) and ('policies False' in r[1] or 'JSON' in r[1] or 'Extra data' in r[1]), r)
        shutil.copy(real + '/distribution/policies.json', work + '/distribution/policies.json')
        with open(work + '/omni.ja', 'r+b') as f:
            f.truncate(100000)
        r = go(work)
        check('... a browser that is damaged: noticed', r[0] not in (0, 3), r)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ==================================================================================================== in a VM
ORIGINAL = LFS + '/rootfs/sources/zen-1.28b.tar.xz'


def packed(out):
    """the real Zen, packed anew as a newer version, and one that lacks its engine -> [(file, its size, its checksum)]"""
    work, got = tempfile.mkdtemp(dir=out, prefix='pack-'), []
    try:
        subprocess.run(['tar', '-C', work, '-xf', ORIGINAL], check=True)
        for name, version, build in (('new', '1.29b', '20270105101500'), ('broken', '1.30b', '20270112101500')):
            p = work + '/zen/application.ini'
            s = open(p, encoding='utf-8').read()
            with open(p, 'w', encoding='utf-8') as f:
                f.write(re.sub(r'(?m)^BuildID=.*', 'BuildID=' + build, re.sub(r'(?m)^Version=.*', 'Version=' + version, s, count=1), count=1))
            if name == 'broken':
                os.unlink(work + '/zen/libxul.so')
            subprocess.run(['tar', '-C', work, '-I', 'xz -0 -T4', '-cf', '%s/%s.tar.xz' % (out, name), 'zen'], check=True)
            with open('%s/%s.tar.xz' % (out, name), 'rb') as f:
                got.append((f.name, os.path.getsize(f.name), hashlib.file_digest(f, 'sha256').hexdigest()))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return got


CLIENT = """import json, socket, sys
s = socket.socket(socket.AF_UNIX); s.settimeout(30); s.connect('/run/privos/zenup.sock'); f = s.makefile('rw')
for a in sys.argv[1:]: f.write(a + chr(10)); f.flush(); print(f.readline().strip())
"""


def in_vm(image, out):
    import updatenettest
    from vmdesk import Desk, PW
    os.makedirs(out, exist_ok=True)
    os.truncate(image, 12 << 30)
    files, keys = packed(out), out + '/keys'
    shutil.rmtree(keys, ignore_errors=True)
    os.makedirs(keys)
    updatenettest.certificates(keys, ['github.com', 'api.github.com', 'release-assets.githubusercontent.com'])
    d = Desk(image, out, nics=['-nic', 'none'], mem='3G', cpus=3, extra=[a for i, f in enumerate(files) for a in
             ('-drive', 'file=%s,if=none,id=z%d,format=raw,readonly=on' % (f[0], i), '-device', 'virtio-blk-pci,drive=z%d,serial=ZEN%d' % (i, i))])
    d.log = False

    def sh(cmd, timeout=60):
        o = d.run("printf '@%%s@\\n' '<'; { %s; }; printf '\\n@%%s@\\n' '>'" % cmd, timeout=timeout, show=False).replace('\r', '')
        return o.partition('@<@\n')[2].partition('\n@>@')[0]

    def says():
        try:
            return json.loads(sh('cat /run/privos/zenup.json'))
        except ValueError:
            return {}

    def until(f, secs, step=2):
        end = time.time() + secs
        while True:
            r = f()
            if r or time.time() > end:
                return r
            time.sleep(step)

    def world():
        """a network that leads nowhere, and GitHub where Tor would be"""
        sh('mkdir -p /srv; systemctl stop tor; ip link add test0 type veth peer name test1; ip addr add 192.168.77.10/24 dev test0; ip link set test0 up; ip link set test1 up; ip route add default via 192.168.77.1')
        d.put('/srv/server.pem', open(keys + '/server.pem').read(), '600')
        d.put('/srv/ca.pem', open(keys + '/ca.pem').read())
        d.put('/srv/site.py', SITE + "\ns = Site(9040, '/srv/server.pem', '/srv')\ns.serve_forever()\n")
        d.put('/srv/names.py', updatenettest.NAMES)
        d.put('/srv/ask.py', CLIENT)
        sh('(setsid python3 -I /srv/site.py > /srv/site.err 2>&1 &); (setsid python3 -I /srv/names.py > /srv/names.err 2>&1 &); sleep 2')
        return sh('ss -ltnu | grep -cE "127.0.0.1:(9040|5353) "; cat /srv/site.err /srv/names.err').strip()

    def offer(tag, n, **plan):
        sh('head -c %d /dev/disk/by-id/virtio-ZEN%d > /srv/file; rm -f /srv/log' % (files[n][1], n), 120)
        d.put('/srv/plan', json.dumps({'tag': tag, 'sha256': files[n][2], 'size': files[n][1], 'base': 'https://github.com', 'files': 'https://release-assets.githubusercontent.com'} | plan))

    def log():
        return [json.loads(l) for l in sh('cat /srv/log 2>/dev/null').splitlines() if l.startswith('{')]

    def ask(who, *what):
        return sh("su -s /bin/sh %s -c \"python3 -I /srv/ask.py %s\" 2>&1" % (who, ' '.join("'%s'" % json.dumps(w).replace('"', '\\"') for w in what)))

    def browser(page='first'):
        """starts it as somebody would -> the title of its window, and how long that took"""
        t = time.time()
        d.user('echo "<title>%s</title><h1>%s</h1>" > ~/%s.html; (setsid zen ~/%s.html > /tmp/zen.log 2>&1 &)' % (page, page, page, page), show=False)
        got = until(lambda: next((c['title'] for c in windows() if page in c['title'] or 'zen' not in c['title'].lower()), ''), 60, 1)
        return got, time.time() - t

    def windows():
        try:
            return [c for c in json.loads(d.user('hyprctl clients -j', show=False)) if 'zen' in c.get('class', '').lower() and c.get('title')]
        except ValueError:
            return []

    def leave():
        sh('pkill -TERM -u user -f /usr/lib/zen/')
        return until(lambda: sh('pgrep -u user -c -f /usr/lib/zen/').strip() == '0', 30, 1)

    def used():
        """the version whose program really runs, and the profile that it has open"""
        o = sh('for p in $(pgrep -u user -f "^/usr/lib/zen/zen"); do stat -L -c "exe=%i" /proc/$p/exe; ls -l /proc/$p/fd | grep places.sqlite | sed "s/.*-> /db=/"; done 2>/dev/null | sort -u; '
               'for f in /usr/lib/zen/zen-bin /usr/lib/zen/zen /var/lib/privos-zen/2*/zen-bin /var/lib/privos-zen/2*/zen; do echo "$(stat -c %i $f) $f"; done')
        exe = set(re.findall(r'exe=(\d+)', o))
        return sorted({p for i, p in re.findall(r'^(\d+) (/\S+)$', o, re.M) if i in exe and 'privos-zen' in p}), sorted(set(re.findall(r'db=(.*)/places.sqlite$', o, re.M)))
    try:
        if not check('the image starts', d.boot()):
            return
        s = until(says, 30)
        check('the version of the image is the one that is used, and new ones will come by themselves', s and s['version'] == '1.28b' == s['image'] and s['auto'] and not s['looked'] and not s['error'], s)
        t = sh('systemctl list-timers --no-legend privos-zenup.timer; systemctl is-active privos-zen.service privos-zenup-ask.socket privos-zenup-switch.socket')
        check('the clock for that runs', 'privos-zenup.service' in t and t.count('active') >= 3, t)
        check('the world of the test is there', world().startswith('2'), sh('cat /srv/site.err /srv/names.err'))
        offer('1.29b', 0, slow=0.03)
        sh('systemctl start privos-zenup.service', 90)
        check('a system that was started from the installation medium: not in the first hour', not says()['looked'] and not says()['error'] and not log(), (says(), log()))
        sh('rm -f /etc/privos/live')
        sh('systemctl start privos-zenup.service', 200)
        check('nobody vouches for the page: refused, and it is told nothing', says()['error'] == 'no-net' and not log(), (says(), log()))
        sh('cat /srv/ca.pem >> /etc/ssl/certs/ca-bundle.crt')
        n = len(log())
        sh('systemctl start privos-zenup.service', 90)
        check('... the next try is in an hour, not at once', len(log()) == n and says()['error'] == 'no-net', says())

        d.start_desktop()
        title, _ = browser()
        check('the browser runs', 'first' in title, (title, sh('tail -n 5 /tmp/zen.log')))
        first = used()
        profiles = sh('ls /home/user/.config/zen; cat /home/user/.config/zen/profiles.ini')
        sh('rm -f /var/lib/privos-zen/state.json; systemctl start --no-block privos-zenup.service')
        s = until(lambda: (lambda s: s if s.get('job') == 'get' and s['have'] else None)(says()), 60, 1) or says()
        check('it looks by itself, and loads the new version; one sees how far it is', s.get('next') == '1.29b' and 0 < s['have'] < s['size'] == files[0][1], s)
        p = sh('P=$(pgrep -u privos-zen -f zenup-net | head -n 1); grep -E "^(Uid|NoNewPrivs|Seccomp|CapEff):" /proc/$P/status; nsenter -t $P -m sh -c "ls /home; touch /etc/x /usr/x /var/lib/privos-zen/x" 2>&1')
        check('the download runs without rights: its own user, no capabilities, a filter for system calls, a read-only system and no home folders', 'NoNewPrivs:\t1' in p and 'Seccomp:\t2' in p and 'CapEff:\t0000000000000000' in p
              and p.count('Read-only file system') == 3 and '\nuser' not in p, p)
        d.user('privos-shell settings updates', show=False)
        time.sleep(4)
        d.grim('loading')
        s = until(lambda: (lambda s: s if s.get('waiting') or s.get('error') else None)(says()), 400, 3) or says()
        check('it is complete, unpacked and tried, and waits: a browser runs', s.get('waiting') == '1.29b' and s['version'] == '1.28b' and not s['error'] and used() == first, (s, sh('journalctl -b --no-pager -u "privos-zenup*" | tail -n 12')))
        t = sh('journalctl -b --no-pager -o cat -u privos-zenup-try.service | grep zenup-try')
        check('... the trial ran as a user without rights, and all settings of PrivOS hold in the new version', 'are in force' in t, t)
        seen = log()
        check('GitHub was asked once for the version and once for the file, and was told nothing about this computer', [x['host'] for x in seen] == ['api.github.com', 'github.com', 'release-assets.githubusercontent.com'] and
              all(x['agent'] == 'curl/8' and set(x['headers']) <= {'host', 'user-agent', 'accept', 'accept-encoding', 'connection'} for x in seen), seen)
        time.sleep(4)
        d.grim('waiting')
        told = sh('cat /home/user/.config/privos/settings.json')
        check('the owner is told, once', '"browserTold": "1.29b"' in told, told)
        browser('second')
        check('another window of the same browser: nothing changes under it', says()['waiting'] == '1.29b' and used() == first, (says(), used()))
        check('(the browser is closed)', leave())
        title, secs = browser('third')
        s, u = says(), used()
        check('the next start: the new version, %.0f s' % secs, 'third' in title and s['version'] == '1.29b' and not s['waiting'] and s['before'] == '1.28b' and all('20270105101500' in x for x in u[0]) and u[0], (title, s, u))
        check('... with the same profile', u[1] == first[1] and len(u[1]) == 1 and sh('ls /home/user/.config/zen; cat /home/user/.config/zen/profiles.ini') == profiles, (u, first))
        m = sh('findmnt -no OPTIONS /usr/lib/zen; ls -ld /usr/lib/zen/zen-bin; touch /usr/lib/zen/x 2>&1; find /usr/lib/zen \\( ! -user root -o -perm /022 -o -perm /6000 \\) | wc -l; ls /usr/lib/zen/updater /usr/lib/zen/pingsender 2>&1 | grep -c "No such"')
        check('... its files are root\'s, nobody can write there, and it has no updater of its own', 'ro,nosuid,nodev' in m and 'Read-only' in m and m.split()[-2:] == ['0', '2'], m)
        d.grim('new-version')

        # ---- who may do what
        a = [ask('user', {'do': 'auto', 'on': False}), ask('nobody', {'do': 'back'}), ask('guest', {'do': 'back'})]
        check('the desktop user may switch it off, others may not', 'true' in a[0] and all('Permission' in x for x in a[1:]) and says()['auto'] is False, a)
        w = sh("su user -c 'echo x > /var/lib/privos-zen/state.json; echo x > /run/privos/zenup.json; ls /var/lib/privos-zen/in; mkdir /var/lib/privos-zen/x' 2>&1; su -s /bin/sh nobody -c /usr/lib/privos/zen-switch; echo switch=$?")
        check('... and nobody can touch the files; the bell of the browser may be rung by everybody and does nothing', w.count('denied') >= 3 and 'switch=0' in w and says()['version'] == '1.29b', w)

        # ---- back
        a = ask('user', {'do': 'back'})
        check('back to the version before: it waits, too', 'true' in a and says()['waiting'] == '1.28b' and says()['version'] == '1.29b', (a, says()))
        leave()
        ini_ = "/home/user/.config/zen/*.Default*/compatibility.ini"
        sh("sed -i 's|^LastVersion=.*|LastVersion=163.0_20270105101500/20270105101500|' %s; grep LastVersion %s" % (ini_, ini_))         # (what a really newer version would have left)
        title, _ = browser('fourth')
        s, u = says(), used()
        check('... then the old one runs with the same profile, although a newer one has used it', 'fourth' in title and s['version'] == '1.28b' and s['left'] == '1.29b' and not u[0] and u[1] == first[1] and
              sh('findmnt -no OPTIONS /usr/lib/zen') == '', (title, s, u))
        leave()
        sh("sed -i 's|^LastVersion=.*|LastVersion=163.0_20270105101500/20270105101500|' %s" % ini_)
        d.user('echo "<title>fifth</title>" > ~/fifth.html; (setsid env -u MOZ_ALLOW_DOWNGRADE MOZ_ENABLE_WAYLAND=1 GDK_BACKEND=wayland /usr/lib/zen/zen ~/fifth.html > /tmp/zen.log 2>&1 &)', show=False)
        time.sleep(12)
        t = [c['title'] for c in windows()]
        check('(the test means something: without PrivOS\'s start script the browser does refuse that profile)', not any('fifth' in x for x in t), t)
        d.grim('refuses')
        leave()
        sh('pkill -9 -u user -f /usr/lib/zen/')

        # ---- a restart
        sh('sync')
        d.vm.send('reboot\r')
        time.sleep(8)
        d.vm.buf = ''
        if not check('the computer starts again', d.vm.expect(r'privos login:', 200) and d.vm.login_root(PW)):
            return
        s = until(says, 60)
        check('it stays at the version that was chosen, and switched off', s['version'] == '1.28b' and s['left'] == '1.29b' and s['auto'] is False, s)
        a = sh('mkdir -p /srv'), d.put('/srv/ask.py', CLIENT), ask('user', {'do': 'forward'}, {'do': 'auto', 'on': True})
        s = says()
        check('the new one again: at once, because no browser runs', s['version'] == '1.29b' and not s['waiting'] and not s['left'] and s['auto'], (a, s))
        sh('sync; systemctl restart privos-zen.service')
        check('... (what the start of the computer does changes nothing about it)', says()['version'] == '1.29b' and sh('findmnt -no TARGET /usr/lib/zen').strip() == '/usr/lib/zen', says())

        # ---- a new version that is broken
        world()
        offer('1.30b', 1)
        r = ask('user', {'do': 'look'})
        s = until(lambda: (lambda s: s if s.get('bad') else None)(says()), 300, 3) or says()
        check('a new version that does not run: it is not used, and that is said', s['bad'] == '1.30b' and s['why'] == 'start' and s['version'] == '1.29b' and not s['job'], (r, s, sh('journalctl -b --no-pager -u "privos-zenup*" | tail -n 12')))
        t = sh('cd /var/lib/privos-zen && ls -A . | tr "\\n" " "; ls -A in | tr "\\n" " "; du -sk in | cut -f1')
        check('... and nothing of it stays on the disk', t.split()[:-1] == ['20270105101500', 'in', 'state.json', 'release'] and int(t.split()[-1]) < 200, t)      # (release: the description of the newest one)
        t = sh("su - user -c 'privos-flatpak auto; echo code=$?; cat ~/.local/state/privos/app-updates.json'")
        check('the apps: nobody has added a source, so nobody is asked', 'code=0' in t and '"error": ""' in t and '"fails": 0' in t, t)
        # (one line is meant to be there: why the broken version was refused)
        t = sh('systemctl --failed --no-legend --plain; journalctl -b --no-pager -u "privos-zen*" | grep -E "Traceback|Error" | grep -v "zenup-try: it does not run: " | head -n 5')
        check('no failed service, no error in the log', not t.strip(), t)
    finally:
        d.close()
        for f in files:
            os.unlink(f[0])


def host():
    tmp = tempfile.mkdtemp(prefix='zenuptest-')
    try:
        net(tmp)
        r = subprocess.run(['unshare', '--user', '--map-root-user', '--mount', sys.executable, '-I', '-B', os.path.abspath(__file__), '--root-side', tempfile.mkdtemp(dir=tmp)])
        check('root\'s side: all of the above', r.returncode == 0)
        trial(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    if sys.argv[1:2] == ['--root-side']:
        root_side(sys.argv[2])
        sys.exit(min(100, len(bad)))
    if sys.argv[1:] == ['--host']:
        host()
    elif len(sys.argv) == 3:
        in_vm(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]))
    else:
        sys.exit(__doc__)
    print('zenuptest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED: %s' % (len(bad), '; '.join(bad))))
    sys.exit(min(100, len(bad)))


if __name__ == '__main__':
    main()
