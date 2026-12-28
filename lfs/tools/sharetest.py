#!/usr/bin/env python3
"""Photos from the phone and files over Tor (branding/share, docs/SHARE.md).

    python3 -I -B tools/sharetest.py --host [crypto,inbox,offer,door,onion]     needs no VM and touches no network of the computer:
        crypto  the encryption of the page (phone.js, in Qt's JavaScript engine) against OpenSSL, every size
        inbox   what the phone may do with the folder: names, files that exist already, pieces that come twice or in the wrong order, no room
        offer   the .zip that is never written down (Python, unzip and bsdtar read it, also with a file of 5 GB), going on after a break, changed files
        door    in a network of its own: the root helper with the real firewall rules, and a "phone": the real page in Chromium sends photos. Who is
                not in the local network, or knocks at another port, gets no answer; when the window is closed the door is shut
        onion   a small Tor network of its own (authorities, relays, a friend) on this computer: the link is made, the friend loads through it
    python3 -u -I tools/sharetest.py IMAGE OUTDIR     in a VM: both windows with real keys and clicks, the rules of the image, the box
Every line is ok or FAIL; the exit code is the number of FAILs."""
import base64
import glob
import hashlib
import io
import json
import os
import random
import re
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
SHARE = LFS + '/branding/share'
sys.path[:0] = [HERE, SHARE, LFS + '/branding/files']
total, bad = 0, []


def check(what, ok, extra=''):
    global total
    total += 1
    if not ok:
        bad.append(what)
    print(('ok    ' if ok else 'FAIL  ') + what + ('' if ok else '   [%s]' % str(extra)[:900]), flush=True)
    return ok


def until(fn, secs=15, every=0.1):
    end = time.time() + secs
    while time.time() < end:
        r = fn()
        if r:
            return r
        time.sleep(every)
    return fn()


# ------------------------------------------------------------------------------------------------------- crypto
def host_crypto(tmp):
    import seal
    rnd = random.Random(7)
    cases = []
    for n in list(range(0, 260)) + [1000, 4096, 65535, 65536, 100001]:
        k, no, d = rnd.randbytes(32), rnd.randbytes(12), rnd.randbytes(n)
        d = b'\xff' * n if n % 7 == 0 else d
        k = b'\xff' * 32 if n % 11 == 0 else k
        cases.append([k.hex(), no.hex(), d.hex(), seal.seal(k, no, d).hex()])
    with open(SHARE + '/phone.js') as f:
        js = f.read().replace('"use strict";', '')
    for name, text in (('phone.js', js), ('cases.js', 'var cases = %s;' % json.dumps(cases)), ('t.qml', '''import QtQml
import "phone.js" as P
import "cases.js" as C
QtObject { Component.onCompleted: {
  const un = h => Uint8Array.from((h.match(/../g) || []).map(x => parseInt(x, 16))), hex = b => Array.from(b).map(x => (x < 16 ? "0" : "") + x.toString(16)).join("");
  let wrong = 0;
  for (const c of C.cases) {
    const s = P.seal(un(c[0]), un(c[1]), un(c[2]));
    if (hex(s) !== c[3]) wrong++;
    const o = P.unseal(un(c[0]), un(c[1]), s);
    if (o === null || hex(o) !== c[2]) wrong++;
    s[(c[2].length / 2) % s.length] ^= 4;
    if (P.unseal(un(c[0]), un(c[1]), s) !== null) wrong++;
  }
  console.log("DONE wrong=" + wrong + " of " + C.cases.length);
  Qt.quit();
} }''')):
        with open(tmp + '/' + name, 'w') as f:
            f.write(text)
    r = subprocess.run(['qml6', tmp + '/t.qml'], env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_FORCE_STDERR_LOGGING='1', QT_LOGGING_RULES='qml.debug=true;js.debug=true'),
                       capture_output=True, text=True, timeout=300)
    check('ChaCha20-Poly1305 in JavaScript: 265 sizes like OpenSSL, back again, and a changed byte is noticed', 'DONE wrong=0 of 265' in r.stderr, r.stderr[-300:])
    k, no = os.urandom(32), os.urandom(12)
    s = seal.seal(k, no, b'hello')
    for what, args in (('another key', (os.urandom(32), no, s)), ('another number', (k, os.urandom(12), s)), ('cut off', (k, no, s[:-1])), ('nothing', (k, no, b''))):
        try:
            seal.unseal(*args)
            check('refused: ' + what, False)
        except seal.Broken:
            check('refused: ' + what, True)


# ------------------------------------------------------------------------------------------------------- a visitor without a browser
class Visitor:
    """one HTTP connection"""

    def __init__(self, make):
        self.make, self.s = make, None

    def ask(self, method, path, body=b'', headers=(), keep=True, raw=None):
        """-> (status, headers, body)"""
        if self.s is None:
            self.s = self.make()
            self.f = self.s.makefile('rb')
        text = raw if raw is not None else ('%s %s HTTP/1.1\r\nHost: x\r\n%s%s\r\n' % (
            method, path, 'Content-Length: %d\r\n' % len(body) if body else '', ''.join('%s: %s\r\n' % h for h in headers))).encode() + body
        self.s.sendall(text)
        line = self.f.readline().decode()
        if not line:
            self.end()
            return 0, {}, b''
        status, head = int(line.split()[1]), {}
        while True:
            line = self.f.readline().decode().strip()
            if not line:
                break
            name, _, value = line.partition(':')
            head[name.lower()] = value.strip()
        data = b'' if method == 'HEAD' else self.f.read(int(head.get('content-length', 0)))
        if not keep or head.get('connection') == 'close':
            self.end()
        return status, head, data

    def end(self):
        if self.s:
            self.f.close()
            self.s.close()
            self.s = None


def local(answer, **kw):
    """a server on a socket pair-like listener in the temporary folder -> (Visitor maker, server)"""
    import web
    local.n = getattr(local, 'n', 0) + 1
    path = '%s/visit%d.sock' % (local.tmp, local.n)
    lst = socket.socket(socket.AF_UNIX)
    lst.bind(path)
    lst.listen(16)
    server = web.Server(lst, answer, **kw)
    threading.Thread(target=server.run, daemon=True).start()

    def make():
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(20)
        s.connect(path)
        return s
    return make, server


class Told(list):
    """collects what the programs tell their window"""

    def __call__(self, **what):
        self.append(what)

    def of(self, kind):
        return [e for e in self if e['event'] == kind]


# ------------------------------------------------------------------------------------------------------- inbox
def host_inbox(tmp):
    import door, phone, seal
    local.tmp = tmp
    told = door.say = Told()
    PART = phone.PART
    folder = tmp + '/in'
    os.mkdir(folder)
    open(folder + '/.privos-phone-0011223344556677.part', 'w').close()
    open(folder + '/IMG_1.jpg', 'w').write('the old one')
    p = phone.Phone(folder, False)
    check('what a window left behind is taken away', os.listdir(folder) == ['IMG_1.jpg'], os.listdir(folder))
    make, server = local(p.answer, patience=3, idle=5)
    v = Visitor(make)

    def post(tag, number, data, key=None, way=None):
        no = tag + struct.pack('<I', number)
        return v.ask('POST', way or p.way, no + seal.seal(key or p.key, no, data))[0]

    def give(name, data, tag=None, time_=1700000000000, size=None):
        tag = tag or os.urandom(8)
        s = post(tag, 0, json.dumps({'name': name, 'size': len(data) if size is None else size, 'time': time_}).encode())
        for i in range(0, len(data), PART):
            if s != 200:
                break
            s = post(tag, i // PART + 1, data[i:i + PART])
        return s

    s, h, page = v.ask('GET', p.way)
    check('the page: with its rules, and no word about the computer', s == 200 and "default-src 'none'" in h['content-security-policy'] and 'server' not in h and 'date' not in h and
          b'function chacha' in page and b'@' + b'PAGE@' not in page and b'@NONCE@' not in page, (s, h))
    nonce = re.search(r"script-src 'nonce-([\w-]+)'", h['content-security-policy']).group(1)
    check('... its scripts carry the word of the rules, another one every time', page.count(b'nonce="' + nonce.encode()) == 2 and nonce.encode() not in v.ask('GET', p.way)[2])
    check('anything else is not there', [v.ask('GET', w)[0] for w in ('/', '/favicon.ico', p.way + '/', p.way + '?x', '/../etc/passwd')] == [404] * 5)
    check('the phone says hello', post(os.urandom(8), 0, b'{"hello": "iPhone"}') == 200 and told.of('phone') == [{'event': 'phone', 'kind': 'iPhone'}], told)
    data = os.urandom(3 * PART + 12345)
    check('a photo arrives', give('IMG_1.jpg', data) == 200 and open(folder + '/IMG_1 (2).jpg', 'rb').read() == data and open(folder + '/IMG_1.jpg').read() == 'the old one', os.listdir(folder))
    st = os.stat(folder + '/IMG_1 (2).jpg')
    check('... with the time it was taken, for nobody else', int(st.st_mtime) == 1700000000 and st.st_mode & 0o777 == 0o600, st)
    check('... and the window hears of it', told[-1]['event'] == 'done' and told[-1]['path'] == folder + '/IMG_1 (2).jpg' and told.of('file')[0]['size'] == len(data), told[-3:])
    check('an empty file, and one that is exactly one piece', give('empty.txt', b'') == 200 and give('one.bin', data[:PART]) == 200 and os.path.getsize(folder + '/empty.txt') == 0 and
          open(folder + '/one.bin', 'rb').read() == data[:PART])
    names = {'../../.bashrc': 'bashrc', '/etc/passwd': 'passwd', '.hidden': 'hidden', 'a\x00b\nc\x1b[31m.png': 'a b c [31m.png', '..': 'file', '': 'file (2)', 'C:\\x\\Bild 1.JPG': 'Bild 1.JPG', '\u202egpj.exe': 'gpj.exe',
             'ä' * 300 + '.jpeg': None, 'x' * 300: None, 'Ansicht.pdf ': 'Ansicht.pdf', '-rf': '-rf'}
    before = set(os.listdir(folder))
    out = {}
    for n in names:
        s = give(n, b'x')
        new = set(os.listdir(folder)) - before
        before |= new
        out[n] = (s, sorted(new))
    check('names: no folders, nothing hidden, nothing invisible', all(s == 200 and len(new) == 1 and (names[n] is None or new[0] == names[n]) and len(new[0].encode()) <= 220 for n, (s, new) in out.items()), out)
    check('... nothing outside of the folder', sorted(os.listdir(tmp)).count('.bashrc') == 0 and not os.path.exists(tmp + '/../.bashrc.x'))

    t = os.urandom(8)
    check('another key: refused', post(t, 0, b'{"hello": ""}', key=os.urandom(32)) == 403)
    check('no file with that name of its own: refused', post(t, 1, b'abc') == 410)
    head = json.dumps({'name': 'order.bin', 'size': 2 * PART + 5, 'time': 0}).encode()
    check('pieces: the first line again', post(t, 0, head) == 200 and post(t, 0, head) == 200)
    check('... a piece again is no harm', [post(t, 1, data[:PART]), post(t, 1, data[:PART])] == [200, 200])
    check('... not in the wrong order, not too long, not too short', [post(t, 3, data[:5]), post(t, 2, data[:100]), post(t, 2, data[:PART - 1])] == [409] * 3)
    check('... then it goes on', [post(t, 2, data[PART:2 * PART]), post(t, 3, data[:5])] == [200, 200] and open(folder + '/order.bin', 'rb').read() == data[:2 * PART] + data[:5])
    check('... the last one again, and the whole file again under the old name', [post(t, 3, data[:5]), post(t, 0, head)] == [200, 200] and not os.path.exists(folder + '/order (2).bin'), os.listdir(folder))
    check('nonsense instead of a file', [post(os.urandom(8), 0, x) for x in (b'', b'[]', b'{"name": 1}', b'{"name": "a", "size": -1}', b'{"name": "a", "size": true}', b'{"name":"a","size":1e3}')] == [400] * 6)
    check('more than fits', give('big.mov', b'', size=1 << 43) == 507)
    t = os.urandom(8)
    post(t, 0, head)
    post(t, 1, data[:PART])
    check('a file that is under way is hidden and has no name yet', any(phone.TEMP.match(n) for n in os.listdir(folder)) and len([n for n in os.listdir(folder) if n.startswith('order')]) == 1)
    p.box.tidy(True)
    check('... the window is closed: nothing of it stays', not any(n.startswith('.') for n in os.listdir(folder)) and told[-1] == {'event': 'failed', 'n': told[-1]['n'], 'why': 'stopped'}, told[-1])
    check('... and the phone hears that', post(t, 2, data[PART:2 * PART]) == 410)

    link = os.link
    os.link = lambda *a, **k: (_ for _ in ()).throw(PermissionError())
    check('a stick that knows no links: the same, and no file is replaced', give('IMG_1.jpg', b'third') == 200 and open(folder + '/IMG_1 (3).jpg').read() == 'third' and open(folder + '/IMG_1.jpg').read() == 'the old one')
    os.link = link
    check('several at once, each into its own file', (lambda r: r == [200] * 5)(at_once([lambda i=i: Give(make, p, 'many.bin', bytes([i]) * (PART + i)) for i in range(5)])) and
          sorted(open('%s/many%s.bin' % (folder, x), 'rb').read()[0] for x in ('', ' (2)', ' (3)', ' (4)', ' (5)')) == [0, 1, 2, 3, 4])

    # ---- what a stranger could try
    odd = {'a line that never ends': b'GET /' + b'a' * 20000, 'no HTTP': b'\x16\x03\x01\x02\x00\x01\r\n\r\n', 'a chunked body': b'POST %s HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n' % p.way.encode(),
           'two lengths': b'POST / HTTP/1.1\r\nContent-Length: 1\r\nContent-Length: 2\r\n\r\nab', 'a header without a name': b'GET / HTTP/1.1\r\n: x\r\n\r\n', 'a length that is no number': b'POST / HTTP/1.1\r\nContent-Length: -5\r\n\r\n',
           'a folded header': b'GET / HTTP/1.1\r\nA: b\r\n c\r\n\r\n'}
    r = {n: Visitor(make).ask('GET', '/', raw=t)[0] for n, t in odd.items()}
    check('strange requests: 400 and the end of it', set(r.values()) == {400}, r)
    check('other words than GET and POST', Visitor(make).ask('PUT', '/x')[0] == 405 and Visitor(make).ask('OPTIONS', p.way)[0] == 405)
    check('too much at once is not even read', Visitor(make).ask('POST', p.way, raw=b'POST %s HTTP/1.1\r\nContent-Length: 99999999\r\n\r\n' % p.way.encode())[0] == 413)
    t0 = time.time()
    check('who begins and then says nothing has to go', Visitor(make).ask('GET', '/', raw=b'GET / HTTP/1.1\r\n')[0] == 0 and time.time() - t0 < 6, time.time() - t0)
    v.end()
    server.close()

    # ---- into the vault: the folder is only a stop
    folder = tmp + '/stop'
    os.mkdir(folder)
    p = phone.Phone(folder, True)
    make, server = local(p.answer)
    v = Visitor(make)
    seen = []

    def window(ok, wait=0.0):
        """takes away what arrives, as the window does it"""
        n = len(told.of('done'))

        def go():
            e = until(lambda: told.of('done')[n:], 10)
            time.sleep(wait)
            seen.append(sorted(os.listdir(folder)))
            if ok:
                os.unlink(e[0]['path'])
            p.box.answer(e[0]['n'], ok)
        threading.Thread(target=go).start()
    window(True, 0.6)
    t0 = time.time()
    check('as a stop on the way to the vault: the phone hears it when the file is really there', give('a.jpg', b'abc') == 200 and time.time() - t0 > 0.5 and seen == [['a.jpg']] and os.listdir(folder) == [], (time.time() - t0, seen))
    window(True, 0.1)
    check('... an empty one, too', give('empty.jpg', b'') == 200 and os.listdir(folder) == [])
    window(False)
    check('... it did not work: the phone hears that, too, and nothing stays', give('a.jpg', b'abc') == 507 and os.listdir(folder) == [], os.listdir(folder))
    window(True, 1.0)
    t, one = os.urandom(8), json.dumps({'name': 'x', 'size': 3, 'time': 0}).encode()
    post(t, 0, one)
    v2 = Visitor(make)

    def again():
        no = t + struct.pack('<I', 1)
        return v2.ask('POST', p.way, no + seal.seal(p.key, no, b'abc'))[0]
    r = at_once([lambda: post(t, 1, b'abc'), lambda: (time.sleep(0.3), again())[1]])
    check('... the last piece comes again while it is taken away: both hear the same', r == [200, 200], r)
    open(folder + '/waits.jpg', 'w').close()
    s = os.statvfs(folder)
    check('... the next one does not fit until something is taken away', give('b.jpg', b'', size=s.f_bavail * s.f_frsize) == 503)
    os.unlink(folder + '/waits.jpg')
    check('... and one that never fits is refused', give('b.jpg', b'', size=s.f_bavail * s.f_frsize) == 507)
    server.close()


def Give(make, p, name, data):
    import phone, seal
    v, tag = Visitor(make), os.urandom(8)

    def post(n, d):
        no = tag + struct.pack('<I', n)
        return v.ask('POST', p.way, no + seal.seal(p.key, no, d))[0]
    s = post(0, json.dumps({'name': name, 'size': len(data), 'time': 0}).encode())
    for i in range(0, len(data), phone.PART):
        s = post(i // phone.PART + 1, data[i:i + phone.PART]) if s == 200 else s
    v.end()
    return s


def at_once(jobs):
    out = [None] * len(jobs)

    def go(i):
        out[i] = jobs[i]()
    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(jobs))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


# ------------------------------------------------------------------------------------------------------- offer
def host_offer(tmp):
    import door, send
    local.tmp = tmp
    told = door.say = Told()
    os.makedirs(tmp + '/out/Trip/empty')
    os.makedirs(tmp + '/out/Trip/ä b')
    os.makedirs(tmp + '/out/other')
    rnd = random.Random(3)
    files = {'Trip/one.jpg': rnd.randbytes(700001), 'Trip/ä b/zwei €.txt': b'zwei\n', 'Trip/nothing': b'', '<b>&"x\'.txt': b'odd name', 'other/one.jpg': b'another one', 'one.jpg': b'first'}
    for n, d in files.items():
        with open(tmp + '/out/' + n, 'wb') as f:
            f.write(d)
    os.symlink('/etc/passwd', tmp + '/out/Trip/link')
    os.symlink('/etc', tmp + '/out/Trip/links')
    os.mkfifo(tmp + '/out/Trip/pipe')
    o = send.Offer([tmp + '/out/' + n for n in ('Trip', '<b>&"x\'.txt', 'one.jpg', 'other/one.jpg')])
    make, server = local(o.answer)
    v = Visitor(make)
    s, h, page = v.ask('GET', o.way)
    links = re.findall(r'href="([^"]+)"', page.decode())[1:]
    check('the page: five things to load, names are only text', s == 200 and len(links) == 5 and b'<b>' not in page and b'&lt;b&gt;&amp;&quot;x&#x27;.txt' in page and b'one (2).jpg' in page, page.decode()[-900:])
    check('... no script at all, no word about the computer', "script-src" not in h['content-security-policy'] and "default-src 'none'" in h['content-security-policy'] and not {'server', 'date'} & set(h) and b'<script' not in page, h)
    check('nothing without the secret part', [v.ask('GET', w)[0] for w in ('/', '/0/Trip.zip', o.way[:-1], '/robots.txt', o.way + '/9/x', o.way + '/all/../../x', o.way + '/0')] == [404] * 7)
    check('nothing is taken', v.ask('POST', o.way, b'x', keep=False)[0] == 404)
    s, h, z = v.ask('GET', links[0])
    zf = zipfile.ZipFile(io.BytesIO(z))
    check('a folder as .zip: every file, empty folders, no links, no pipes', s == 200 and zf.testzip() is None and sorted(zf.namelist()) == sorted(['Trip/', 'Trip/empty/', 'Trip/ä b/', 'Trip/one.jpg', 'Trip/nothing', 'Trip/ä b/zwei €.txt'])
          and all(zf.read(n) == d for n, d in files.items() if n.startswith('Trip')), zf.namelist())
    check('... as a file to keep, whatever the browser thinks of it', h['content-disposition'] == "attachment; filename*=UTF-8''Trip.zip" and h['content-type'] == 'application/octet-stream', h)
    with open(tmp + '/t.zip', 'wb') as f:
        f.write(z)
    r1, r2 = subprocess.run(['unzip', '-t', tmp + '/t.zip'], capture_output=True, text=True), subprocess.run(['bsdtar', '-tvf', tmp + '/t.zip'], capture_output=True, text=True)
    check('... unzip and bsdtar have nothing to complain about', r1.returncode == 0 and 'No errors' in r1.stdout and r2.returncode == 0 and not r2.stderr, (r1.stdout[-300:], r2.stderr))
    s, h, z = v.ask('GET', links[-1])
    zf = zipfile.ZipFile(io.BytesIO(z))
    check('everything in one .zip, two files with one name side by side', zf.testzip() is None and zf.read('one.jpg') == b'first' and zf.read('one (2).jpg') == b'another one' and zf.read('<b>&"x\'.txt') == b'odd name', zf.namelist())
    wrong = []
    for _ in range(300):
        a = rnd.randrange(len(z))
        b = rnd.randrange(a, len(z))
        s, hh, part = v.ask('GET', links[-1], headers=[('Range', 'bytes=%d-%d' % (a, b)), ('If-Range', h['etag'])])
        if s != 206 or part != z[a:b + 1] or hh['content-range'] != 'bytes %d-%d/%d' % (a, b, len(z)):
            wrong.append((a, b, s, len(part)))
    check('going on after a break: 300 pieces from anywhere fit', not wrong, wrong[:5])
    s1 = v.ask('GET', links[2], headers=[('Range', 'bytes=2-')])
    s2 = v.ask('GET', links[2], headers=[('Range', 'bytes=-2')])
    s3 = v.ask('GET', links[2], headers=[('Range', 'bytes=99-')])
    s4 = v.ask('GET', links[2], headers=[('Range', 'bytes=2-'), ('If-Range', '"another"')])
    s5 = v.ask('GET', links[2], headers=[('Range', 'bytes=0-1,3-4')])
    check('... the usual ways to ask for a part', (s1[0], s1[2], s2[2], s3[0], s4[0], s4[2], s5[0]) == (206, b'rst', b'st', 416, 200, b'first', 200), (s1, s2, s3, s4, s5))
    s, h, d = v.ask('HEAD', links[2])
    check('only asking how large it is', (s, h['content-length'], d) == (200, '5', b''))
    check('the window hears of it', told.of('visit') == [{'event': 'visit'}] and told.of('load')[0]['name'] == 'Trip.zip' and until(lambda: any(e['id'] == 1 for e in told.of('loaded'))), told[:5])
    with open(tmp + '/out/one.jpg', 'ab') as f:
        f.write(b'!')
    s = v.make()
    s.sendall(b'GET %s HTTP/1.1\r\n\r\n' % links[2].encode())
    got = b''
    while True:
        x = s.recv(4096)
        if not x:
            break
        got += x
    until(lambda: told[-1]['event'] == 'broken')
    check('a file that has changed meanwhile: the download breaks off, it is not wrong in silence', not got.endswith(b'first') and told[-1]['event'] == 'broken' and told[-2]['event'] == 'changed', (got[-60:], told[-2:]))
    server.close()

    # ---- the link ends by itself
    with open(tmp + '/out/one.jpg', 'wb') as f:
        f.write(b'first')
    o = send.Offer([tmp + '/out/one.jpg', tmp + '/out/other/one.jpg'], once=True)
    make, server = local(o.answer)
    v = Visitor(make)
    page = v.ask('GET', o.way)[2].decode()
    links = re.findall(r'href="([^"]+)"', page)[1:]
    v.ask('GET', links[0])
    until(lambda: o.seen)
    one = o.done.is_set()
    check('once: one of two files is not everything', not one and 'stops working when everything was downloaded once' in page)
    v.ask('GET', links[1])
    check('... both are, then the link is over', o.done.wait(3) and v.ask('GET', o.way)[0] == 404 and v.ask('GET', links[0])[0] == 404)
    s = v.ask('GET', links[0], headers=[('Range', 'bytes=3-')])
    o.end = 0
    check('... only a download that lost its end may still get that, for a minute', s[0] == 206 and v.ask('GET', links[0], headers=[('Range', 'bytes=3-')])[0] == 404, s)
    server.close()

    # ---- a large one (it takes no room on the disk: nothing but zeros)
    big = tmp + '/big.bin'
    with open(big, 'wb') as f:
        f.truncate(5 * 1000 ** 3 + 7)
        f.seek(4 * 1000 ** 3)
        f.write(b'in the middle')
    with open(tmp + '/after.txt', 'w') as f:
        f.write('behind the large one')
    z = send.Zip('x.zip', [send.Item(big), send.Item(tmp + '/after.txt')])

    class Lazy(io.RawIOBase):
        """the archive as a file that is read where it is needed"""
        at = 0

        def readable(self): return True
        def seekable(self): return True
        def tell(self): return self.at

        def seek(self, n, how=0):
            self.at = n if how == 0 else self.at + n if how == 1 else z.size + n
            return self.at

        def read(self, n=-1):
            n = min(z.size - self.at, n if n >= 0 else 1 << 62)
            d = b''.join(z.read(self.at, n))
            self.at += len(d)
            return d
    t0 = time.time()
    zf = zipfile.ZipFile(Lazy())
    i = zf.getinfo('big.bin')
    with zf.open('after.txt') as f:
        after = f.read()
    check('a file of 5 GB: the archive has its real size and what comes behind it', i.file_size == 5 * 1000 ** 3 + 7 and after == b'behind the large one' and i.CRC == z_crc(big), (i, after, time.time() - t0))
    with open(tmp + '/big.zip', 'wb') as f:                       # (as holes, so that unzip can read it)
        for d in z.read(0, z.size):
            f.seek(len(d), 1) if not any(d[::4096]) and d.count(0) == len(d) else f.write(d)
        f.truncate(z.size)
    r = subprocess.run(['unzip', '-l', tmp + '/big.zip'], capture_output=True, text=True)
    r2 = subprocess.run(['bsdtar', '-xOf', tmp + '/big.zip', 'after.txt'], capture_output=True, text=True)
    check('... unzip and bsdtar read it', r.returncode == 0 and '5000000007' in r.stdout and r2.stdout == 'behind the large one', (r.stdout[-300:], r.stderr[-200:], r2.stderr[-200:]))


def z_crc(path):
    import zlib
    c = 0
    with open(path, 'rb') as f:
        while d := f.read(1 << 22):
            c = zlib.crc32(d, c)
    return c


# ------------------------------------------------------------------------------------------------------- a network of its own
def sh(cmd, **kw):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=kw.pop('timeout', 60), **kw)
    return (r.stdout + r.stderr).strip()


def apart(name):
    """the same script again, as root of namespaces of its own (network, mounts, processes)"""
    def go(tmp):
        global total
        r = subprocess.Popen(['unshare', '--map-root-user', '--map-auto', '--net', '--mount', '--pid', '--fork', '--kill-child', '--mount-proc', '--uts', '--ipc',
                              sys.executable, '-I', '-B', os.path.abspath(__file__), '--inside', name, tmp], stdout=subprocess.PIPE, text=True)
        for line in r.stdout:
            line = line.rstrip('\n')
            print(line, flush=True)
            total += line.startswith(('ok    ', 'FAIL  '))
            if line.startswith('FAIL  '):
                bad.append(line[6:].split('   [')[0])
        if r.wait() != 0:
            check(name + ': ran to the end', False, r.returncode)
    return go


def rules(tmp, vpn=''):
    """the rules of the image, as vpn-net makes them"""
    root = tmp + '/root'
    os.makedirs(root + '/usr/share/privos', exist_ok=True)
    os.makedirs(root + '/etc/privos', exist_ok=True)
    text = open(LFS + '/stage2/60-netmode.sh', encoding='utf-8').read().split("nft-standalone.conf <<'EOT'\n", 1)[1].split('\nEOT\n', 1)[0]
    with open(root + '/usr/share/privos/nft-standalone.conf', 'w') as f:
        f.write(text + '\n')
    with open(root + '/etc/privos/vpn.conf', 'w') as f:
        f.write(vpn)
    out = subprocess.run(['sh', LFS + '/branding/vpn/vpn-net', 'rules'], env=dict(os.environ, PRIVOS_ROOT=root), capture_output=True, text=True).stdout
    r = subprocess.run(['nft', '-f', '-'], input=out, capture_output=True, text=True)
    return r.returncode == 0 and 'policy drop' in out, r.stderr


VPN = 'ON=yes\nENDPOINT=203.0.113.9\nPORT=51820\nADDRESS=10.66.0.2\nPEER=%s\nKEY=%s\nDNS=10.64.0.1\n' % (base64.b64encode(b'\x08' * 32).decode(), base64.b64encode(b'\x10' * 32).decode())


def root_side():
    """what systemd does with privos-share.socket: one copy of the root helper per connection"""
    run = "import runpy, sys; sys.path.insert(0, %r); runpy.run_path(%r, run_name='__main__')" % (LFS + '/branding/gateway', SHARE + '/handler.py')
    s = socket.socket(socket.AF_UNIX)
    s.bind('/run/privos/share.sock')
    s.listen(8)
    kids = []

    def go():
        while True:
            c = s.accept()[0]
            kids.append(subprocess.Popen([sys.executable, '-I', '-B', '-c', run], stdin=c, stderr=open('/run/handler.log', 'a')))
            c.close()
    threading.Thread(target=go, daemon=True).start()
    return kids


class Program:
    """phone.py or send.py as the window starts it"""

    def __init__(self, name, *args):
        self.told = Told()
        self.p = subprocess.Popen([sys.executable, '-I', '-B', '%s/%s.py' % (SHARE, name), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            self.told.append(json.loads(line))

    def wait(self, kind, secs=20):
        return until(lambda: next(iter(self.told.of(kind)), None), secs)

    def close(self):
        if self.p.stdin and not self.p.stdin.closed:
            self.p.stdin.close()
        try:
            return self.p.wait(10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            return None


def world():
    print(sh('mount --make-rprivate /; mount -t tmpfs t /run; mkdir -p /run/privos /run/tor /run/netns /run/privos-share; chmod 755 /run; ip link set lo up; '
             'echo standalone > /run/privos/mode'), end='')
    import grp
    os.chown('/run/privos-share', 0, grp.getgrnam('tor').gr_gid)
    os.chmod('/run/privos-share', 0o710)


class Chrome:
    """the browser of the phone: Chromium without a window, driven through a pipe"""

    def __init__(self, tmp, netns, lang):
        r1, self.w = os.pipe()
        self.r, w2 = os.pipe()
        self.p = subprocess.Popen(['nsenter', '--net=/run/netns/' + netns, 'sh', '-c', 'exec chromium --headless=new --no-sandbox --disable-gpu --disable-dev-shm-usage --no-first-run '
                                   '--remote-debugging-pipe --lang=%s --accept-lang=%s --user-data-dir=%s/chrome about:blank 3<&%d 4>&%d' % (lang, lang, tmp, r1, w2)],
                                  pass_fds=(r1, w2), stdout=subprocess.DEVNULL, stderr=open(tmp + '/chrome.log', 'w'), env=dict(os.environ, HOME=tmp, LANGUAGE=lang, XDG_RUNTIME_DIR=tmp, DBUS_SESSION_BUS_ADDRESS='disabled:'))
        os.close(r1)
        os.close(w2)
        self.buf, self.n, self.session = b'', 0, None
        page = until(lambda: next((t for t in self.do('Target.getTargets')['targetInfos'] if t['type'] == 'page'), None), 30)
        self.session = self.do('Target.attachToTarget', targetId=page['targetId'], flatten=True)['sessionId']
        self.do('Page.enable')
        self.do('Emulation.setDeviceMetricsOverride', width=390, height=780, deviceScaleFactor=2, mobile=True)

    def do(self, method, **params):
        self.n += 1
        m = {'id': self.n, 'method': method, 'params': params}
        if self.session:
            m['sessionId'] = self.session
        os.write(self.w, json.dumps(m).encode() + b'\0')
        end = time.time() + 60
        while time.time() < end:
            while b'\0' in self.buf:
                raw, self.buf = self.buf.split(b'\0', 1)
                o = json.loads(raw)
                if o.get('id') == self.n:
                    if 'error' in o:
                        raise RuntimeError('%s: %s' % (method, o['error']))
                    return o['result']
            if select.select([self.r], [], [], 1)[0]:
                more = os.read(self.r, 1 << 20)
                if not more:
                    raise RuntimeError('Chromium has ended')
                self.buf += more
        raise RuntimeError(method + ': no answer')

    def js(self, text):
        r = self.do('Runtime.evaluate', expression=text, returnByValue=True, awaitPromise=True)
        return r['result'].get('value', r.get('exceptionDetails'))

    def files(self, where, paths):
        doc = self.do('DOM.getDocument')
        node = self.do('DOM.querySelector', nodeId=doc['root']['nodeId'], selector=where)
        self.do('DOM.setFileInputFiles', files=paths, nodeId=node['nodeId'])

    def shot(self, path):
        with open(path, 'wb') as f:
            f.write(base64.b64decode(self.do('Page.captureScreenshot', format='png')['data']))

    def end(self):
        self.p.terminate()
        self.p.wait(10)


KNOCK = """import socket, sys
s = socket.socket()
s.settimeout(2.5)
if sys.argv[3]: s.bind((sys.argv[3], 0))
try:
    s.connect((sys.argv[1], int(sys.argv[2])))
    s.sendall(b'GET /nothing HTTP/1.1\\r\\n\\r\\n')
    print('in' if s.recv(100).startswith(b'HTTP/1.1 404') else 'silent')
except ConnectionRefusedError: print('refused')
except OSError as e: print('nothing' if isinstance(e, TimeoutError) else repr(e))"""


def knock(address, port, source='', ns='phone'):
    return subprocess.run(['nsenter', '--net=/run/netns/' + ns, sys.executable, '-I', '-c', KNOCK, address, str(port), source], capture_output=True, text=True).stdout.strip()


def inside_door(tmp):
    world()
    shots = os.environ.get('SHARETEST_SHOTS')
    ok, err = rules(tmp)
    check('the rules of the image, with their small door', ok, err)
    root_side()
    folder = tmp + '/Pictures'
    os.mkdir(folder)
    p = Program('phone', folder)
    check('no network at all: the window hears why', p.wait('end') == {'event': 'end', 'why': 'no-network'}, p.told)
    print(sh('ip netns add phone; ip link add nic0 type veth peer name w0; ip link set w0 netns phone; ip addr add 192.168.77.10/24 dev nic0; ip addr add 192.168.77.99/24 dev nic0; ip link set nic0 up; '
             'ip route add default via 192.168.77.1; ip netns exec phone sh -c "ip link set lo up; ip addr add 192.168.77.20/24 dev w0; ip addr add 192.168.77.1/24 dev w0; ip link set w0 up; '
             'ip addr add 10.9.9.9/32 dev lo; ip route add default via 192.168.77.10"'), end='')
    before = knock('192.168.77.10', 40000)
    p = Program('phone', folder)
    r = p.wait('ready')
    if not check('a private network: an address, a port, a QR code', r and r['address'] == '192.168.77.10' and re.match(r'http://192\.168\.77\.10:\d{4,5}/[a-z2-7]{8}#[\w-]{43}\Z', r['url']) and len(r['rows']) >= 29, (p.told, open('/run/handler.log').read()[-600:])):
        return
    import seal                                                    # noqa: F401
    port = int(re.search(r':(\d+)/', r['url']).group(1))
    hole = sh('nft list set inet privos lan_open')
    check('the firewall has one hole: this port, this network, for a minute', re.search(r'elements = \{ "nic0" \. 192\.168\.77\.0/24 \. 192\.168\.77\.10 \. %d timeout 1m expires [0-9a-z]+ \}' % port, hole), hole)
    got = {'before the window was open': before, 'the right port': knock('192.168.77.10', port), 'the next one': knock('192.168.77.10', port + 1), 'the other address of the PC': knock('192.168.77.99', port),
           'not from this network': knock('192.168.77.10', port, '10.9.9.9')}
    check('who gets in: the local network, at this one port; everybody else hears nothing', got == {'before the window was open': 'nothing', 'the right port': 'in', 'the next one': 'nothing',
          'the other address of the PC': 'nothing', 'not from this network': 'nothing'}, got)
    try:
        c = Chrome(tmp, 'phone', 'de')
        for method, args in (('Network.enable', {}), ('Page.navigate', {'url': r['url']})):
            c.do(method, **args)
        said = until(lambda: c.js("document.getElementById('state').textContent") or None, 20)
        check('the page on the phone: connected, in German', said == 'Mit dem PC verbunden.' and p.wait('phone', 5) is not None, (said, p.told))
        check('... the key is not in the address and not in the history any more', c.js('location.href') == r['url'].split('#')[0] and not any('#' in e['url'] for e in c.do('Page.getNavigationHistory')['entries']), c.do('Page.getNavigationHistory'))
        if shots:
            c.shot(shots + '/phone-1.png')
        pics = tmp + '/roll'
        os.mkdir(pics)
        want = {}
        for name, n in (('IMG_0001.jpg', 2500000), ('IMG_0002.jpg', 1 << 20), ('Video ä.mp4', 60 << 20), ('leer.txt', 0), ('IMG_0003.jpg', 12)):
            want[name] = os.urandom(n)
            with open(pics + '/' + name, 'wb') as f:
                f.write(want[name])
            os.utime(pics + '/' + name, (1600000000, 1600000000))
        t0 = time.time()
        c.files('#photos', [pics + '/' + n for n in want])
        if shots:
            until(lambda: c.js("document.querySelectorAll('li.done').length") == 2, 30, 0.01)
            time.sleep(0.15)
            c.shot(shots + '/phone-2.png')
        said = until(lambda: (lambda t: t if 'Alles ist' in t else None)(c.js("document.getElementById('state').textContent")), 60)
        took = time.time() - t0
        have = {n: open(folder + '/' + n, 'rb').read() for n in os.listdir(folder)}
        check('five files arrive as they are (%d MB in %.1f s)' % (sum(map(len, want.values())) >> 20, took), said and have == want, (said, {n: len(d) for n, d in have.items()}, c.js("document.getElementById('list').innerText")))
        check('... with their time', all(int(os.stat(folder + '/' + n).st_mtime) == 1600000000 for n in want))
        if shots:
            c.shot(shots + '/phone-3.png')
        c.do('Page.reload')
        time.sleep(1)
        said = until(lambda: c.js("document.getElementById('state').textContent") or None, 20)
        check('the page loaded again: still connected', said == 'Mit dem PC verbunden.', said)

        # ---- the firewall is made new meanwhile (a VPN is switched on), and one is on
        ok, err = rules(tmp, VPN)
        check('the rules with a VPN', ok and 'vpn0' in sh('nft list table inet privos'), err)
        t0 = time.time()
        check('... the door is back within seconds', until(lambda: knock('192.168.77.10', port) == 'in', 25, 0.5), sh('nft list set inet privos lan_open'))
        out = subprocess.run([sys.executable, '-I', '-c', KNOCK, '192.168.77.20', '80', ''], capture_output=True, text=True).stdout.strip()
        check('... nothing of this computer gets out through it', out in ('nothing', 'refused') or 'PermissionError' in out, out)
        c.files('#others', [pics + '/IMG_0003.jpg'])
        check('... and the phone goes on', until(lambda: os.path.exists(folder + '/IMG_0003 (2).jpg'), 30), os.listdir(folder))

        # ---- the window is closed in the middle
        n = len(p.told.of('file'))
        c.files('#others', [pics + '/Video ä.mp4'])
        until(lambda: len(p.told.of('file')) > n and p.told[-1]['event'] == 'progress', 20, 0.01)
        code = p.close()
        check('the window is closed while a file is under way: nothing half is left', code == 0 and sorted(os.listdir(folder)) == sorted([*want, 'IMG_0003 (2).jpg']) and p.told[-2]['event'] == 'failed', (code, os.listdir(folder), p.told[-3:]))
        check('... the door is shut at once', knock('192.168.77.10', port) == 'nothing' and 'elements' not in sh('nft list set inet privos lan_open'), sh('nft list set inet privos lan_open'))
        t0 = time.time()
        said = until(lambda: (lambda t: t if 'antwortet nicht' in t else None)(c.js("document.getElementById('state').textContent")), 60, 0.5)
        check('... and the phone says so after a while (%d s)' % (time.time() - t0), said and c.js("document.getElementById('again').hidden") is False, c.js("document.getElementById('state').textContent"))
        if shots:
            c.shot(shots + '/phone-4.png')
        c.end()
    except RuntimeError as e:
        check('Chromium', False, (e, open(tmp + '/chrome.log').read()[-600:]))

    # ---- the network goes away
    p = Program('phone', folder)
    r2 = p.wait('ready')
    check('another window: another key, another port', r2 and r2['url'].split('#')[1] != r['url'].split('#')[1] and r2['url'].split('#')[0] != r['url'].split('#')[0], (r, r2))
    sh('ip addr del 192.168.77.10/24 dev nic0; ip addr add 192.168.77.44/24 dev nic0')
    check('the PC gets another address: the window hears it', p.wait('end', 25) == {'event': 'end', 'why': 'gone'} and p.p.wait(5) == 0, p.told[-2:])
    p = Program('phone', folder)
    check('... and a new one works with that', (p.wait('ready') or {}).get('address') in ('192.168.77.44', '192.168.77.99'), p.told)
    p.p.kill()
    check('the program is killed: the door is shut as well', until(lambda: 'elements' not in sh('nft list set inet privos lan_open'), 5), sh('nft list set inet privos lan_open'))
    for mode, op, why in (('gateway', 'phone', 'gateway'), ('gateway', 'send', 'gateway')):
        with open('/run/privos/mode', 'w') as f:
            f.write(mode)
        p = Program(op, *([folder] if op == 'phone' else [folder + '/leer.txt']))
        check('behind a Tor gateway VM: %s says that it does not work' % op, (p.wait('end') or {}).get('why') == why, p.told)
    log = open('/run/handler.log').read()
    check('the root helper had nothing to complain about', not log.strip(), log[-600:])


# ------------------------------------------------------------------------------------------------------- a Tor network of its own
class TorNet:
    """four directory authorities that are relays as well, two more relays, a friend with a SOCKS port, and the Tor of this PC: all on 127.0.0.1"""

    def __init__(self, tmp):
        self.tmp, self.procs, self.auth = tmp, [], []
        self.tor = shutil.which('tor')
        gencert = LFS + '/rootfs/usr/bin/tor-gencert' if not shutil.which('tor-gencert') else shutil.which('tor-gencert')
        for i in range(4):
            d = self.folder('auth%d' % i)
            os.mkdir(d + '/keys', 0o700)
            r = subprocess.run([gencert, '--create-identity-key', '--passphrase-fd', '0', '-i', d + '/keys/authority_identity_key', '-s', d + '/keys/authority_signing_key', '-c',
                                d + '/keys/authority_certificate', '-m', '12', '-a', '127.0.0.1:%d' % (7000 + i)], input='none\n', capture_output=True, text=True)
            m = re.search(r'^fingerprint ([0-9A-F]{40})', open(d + '/keys/authority_certificate').read(), re.M)
            r = subprocess.run([self.tor, '--quiet', '--list-fingerprint', '--DataDirectory', d, '--ORPort', '1', '--Nickname', 'auth%d' % i, '--DirAuthority', 'x 127.0.0.1:1 ' + 'F' * 40, '-f', '/dev/null', '--ignore-missing-torrc'],
                               capture_output=True, text=True)
            fp = re.search(r'((?:[0-9A-F]{4} ?){10})\s*$', r.stdout.strip())
            self.auth.append('DirAuthority auth%d orport=%d no-v2 v3ident=%s 127.0.0.1:%d %s' % (i, 5000 + i, m.group(1), 7000 + i, fp.group(1).replace(' ', '')))

    def folder(self, name):
        d = self.tmp + '/tor/' + name
        os.makedirs(d, 0o700)
        return d

    def start(self, name, text):
        d = self.tmp + '/tor/' + name
        os.makedirs(d, 0o700, exist_ok=True)
        with open(d + '/torrc', 'w') as f:
            f.write('TestingTorNetwork 1\nDataDirectory %s\nPathsNeededToBuildCircuits 0.67\nShutdownWaitLength 0\nAddress 127.0.0.1\nLog notice file %s/log\n%s\n%s\n' % (d, d, '\n'.join(self.auth), text))
        self.procs.append(subprocess.Popen([self.tor, '--quiet', '-f', d + '/torrc', '--defaults-torrc', '/dev/null'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        return self.procs[-1]

    def run(self):
        relay = 'ORPort 127.0.0.1:%d\nAssumeReachable 1\nExitRelay 0\nNickname %s\nSocksPort 0\n'
        for i in range(4):
            self.start('auth%d' % i, relay % (5000 + i, 'auth%d' % i) + 'DirPort 127.0.0.1:%d\nAuthoritativeDirectory 1\nV3AuthoritativeDirectory 1\nContactInfo a@test.test\nTestingV3AuthInitialVotingInterval 10\n'
                       'V3AuthVotingInterval 10\nTestingV3AuthInitialVoteDelay 2\nV3AuthVoteDelay 2\nTestingV3AuthInitialDistDelay 2\nV3AuthDistDelay 2\nTestingDirAuthVoteExit *\nTestingDirAuthVoteHSDir *\n'
                       'TestingDirAuthVoteGuard *\nV3AuthNIntervalsValid 2\n' % (7000 + i))
        for i in range(2):
            self.start('relay%d' % i, relay % (5010 + i, 'relay%d' % i))
        self.start('friend', 'SocksPort 127.0.0.1:9250\n')

    def ready(self, name, secs=150):
        return until(lambda: 'Bootstrapped 100%' in open(self.tmp + '/tor/%s/log' % name).read() if os.path.exists(self.tmp + '/tor/%s/log' % name) else False, secs, 0.5)

    def end(self):
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            p.wait(20)
        shutil.rmtree(self.tmp + '/tor')                           # (a part of it belongs to another user: outside nobody could take it away)


def through_tor(host, port=9250):
    s = socket.create_connection(('127.0.0.1', port), 60)
    s.settimeout(120)
    s.sendall(b'\x05\x01\x00')
    s.recv(2)
    s.sendall(b'\x05\x01\x00\x03' + bytes([len(host)]) + host.encode() + struct.pack('>H', 80))
    r = s.recv(10)
    if len(r) < 2 or r[1]:
        s.close()
        raise OSError('SOCKS %r' % r)
    return s


def inside_onion(tmp):
    import pwd
    world()
    ok, err = rules(tmp)
    check('the rules of the image', ok, err)
    os.chmod(tmp, 0o755)
    os.makedirs(tmp + '/tor', 0o755)
    net = TorNet(tmp)
    root_side()
    os.mkdir(tmp + '/files')
    want = {'photo.jpg': os.urandom(1500000), 'Notiz ä.txt': b'hello\n' * 100}
    for n, d in want.items():
        with open(tmp + '/files/' + n, 'wb') as f:
            f.write(d)
    paths = [tmp + '/files/' + n for n in want]
    p = Program('send', *paths)
    check('Tor does not run: the window hears why', (p.wait('end') or {}).get('why') == 'no-tor', (p.told, open('/run/handler.log').read()))
    open('/run/handler.log', 'w').close()
    net.run()
    # this PC: its Tor runs as the user tor, as in the image, and is told how to be asked in the same way
    tor = pwd.getpwnam('tor')
    d = net.folder('pc')
    os.chown(d, tor.pw_uid, tor.pw_gid)
    os.chown('/run/tor', tor.pw_uid, tor.pw_gid)
    os.chmod('/run/tor', 0o750)
    pc = net.start('pc', 'User tor\nSocksPort 0\nControlSocket /run/tor/control GroupWritable RelaxDirModeCheck\n')
    for f in glob.glob(d + '/*'):
        os.chown(f, tor.pw_uid, tor.pw_gid)
    t0 = time.time()
    if not check('a small Tor network comes to life', net.ready('friend') and net.ready('pc'), [open(f).read()[-300:] for f in glob.glob(tmp + '/tor/*/log')]):
        net.end()
        return
    print('      (%d s)' % (time.time() - t0))
    p = Program('send', *paths)
    r = p.wait('ready')
    check('a link', r and re.match(r'http://[a-z2-7]{56}\.onion/[a-z2-7]{16}\Z', r['url']) and p.told[0] == {'event': 'items', 'items': [{'name': n, 'size': len(d), 'dir': False, 'files': 1} for n, d in want.items()], 'size': sum(map(len, want.values())), 'left': 0}, (p.told, open('/run/handler.log').read()))
    host, way = r['url'][7:].split('/')
    way = '/' + way
    socks = os.listdir('/run/privos-share')
    st = os.stat('/run/privos-share/' + socks[0])
    check('... only Tor can reach what is behind it', len(socks) == 1 and st.st_mode & 0o777 == 0o660 and st.st_gid == tor.pw_gid and st.st_uid == 0 and 'LISTEN' not in sh("ss -Hltn | grep -v '127.0.0.1:\\(50\\|70\\|92\\)'"), (socks, oct(st.st_mode), sh('ss -Hltn')))
    check('Tor makes the address known', p.wait('published', 90), (p.told, open(tmp + '/tor/pc/log').read()[-500:]))

    def page():
        try:
            v = Visitor(lambda: through_tor(host))
            return v, v.ask('GET', way)
        except OSError:
            return None
    got = until(page, 90, 2)
    if not check('the friend opens it', got and got[1][0] == 200 and b'photo.jpg' in got[1][2], (got, p.told)):
        net.end()
        return
    v = got[0]
    links = re.findall(r'href="([^"]+)"', got[1][2].decode())[1:]
    ok = [v.ask('GET', link)[2] == d for link, d in zip(links, want.values())]
    z = zipfile.ZipFile(io.BytesIO(v.ask('GET', links[2])[2]))
    check('... and has every file, and all of them in one .zip', ok == [True, True] and all(z.read(n) == d for n, d in want.items()), ok)
    s, h, d = v.ask('GET', links[0], headers=[('Range', 'bytes=1400000-')])
    check('... a download that broke off goes on', s == 206 and d == want['photo.jpg'][1400000:], (s, h))
    check('the window hears of it', p.told.of('visit') and until(lambda: len(p.told.of('loaded')) == 4, 20), p.told)
    s1 = v.ask('GET', '/')[0]
    s2 = v.ask('GET', way[:-1] + 'x')[0]
    check('who knows only the address finds nothing', (s1, s2) == (404, 404), (s1, s2))

    # ---- closing
    code = p.close()

    def dead():
        try:
            Visitor(lambda: through_tor(host)).ask('GET', way)
            return False
        except OSError:
            return True
    check('the window is closed: the address leads nowhere any more', code == 0 and until(dead, 60, 1) and not os.listdir('/run/privos-share'), (code, os.listdir('/run/privos-share')))
    v.end()

    # ---- once
    p = Program('send', paths[0])
    p.p.stdin.write('{"once": true}\n')
    p.p.stdin.flush()
    r2 = p.wait('ready')
    check('the next link is another one', r2 and r2['url'].split('/')[2] != host)
    host, way = r2['url'][7:].split('/')
    way = '/' + way
    p.wait('published', 90)
    got = until(page, 90, 2)
    links = re.findall(r'href="([^"]+)"', got[1][2].decode())[1:] if got else []
    whole = got[0].ask('GET', links[0])[2] if links else b''
    check('once: it was loaded, the link ends', whole == want['photo.jpg'] and p.wait('end', 30) == {'event': 'end', 'why': 'once'} and got[0].ask('GET', way)[0] in (404, 0), p.told[-3:])
    p.close()

    # ---- Tor ends
    p = Program('send', paths[0])
    p.wait('ready')
    pc.terminate()
    check('Tor ends: the window hears it', p.wait('end', 20) == {'event': 'end', 'why': 'gone'}, p.told)
    net.end()
    log = open('/run/handler.log').read()
    check('the root helper had nothing to complain about', not log.strip(), log[-600:])


INSIDE = {'door': inside_door, 'onion': inside_onion}
HOST = {'crypto': host_crypto, 'inbox': host_inbox, 'offer': host_offer, 'door': apart('door'), 'onion': apart('onion')}


def host(which):
    for name in which:
        print('--- ' + name, flush=True)
        with tempfile.TemporaryDirectory(prefix='sharetest-', dir=os.environ.get('SHARETEST_TMP') or None) as tmp:
            HOST[name](tmp)


# ------------------------------------------------------------------------------------------------------- the image
VAULT = r"""import json, subprocess
p = subprocess.Popen(['privos-files', 'backend'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
p.stdin.write(json.dumps({'id': 1, 'cmd': 'create', 'password': 'preview-password', 'recovery': False}) + '\n'); p.stdin.flush()
while True:
    o = json.loads(p.stdout.readline())
    if o.get('id') == 1:
        print('VAULT', o['ok']); break
p.stdin.close(); p.wait(30)
"""
# what a program that somebody has broken into could do there: nothing
THIEF = r"""import os, socket, sys
def t(what, f):
    try:
        f(); print('CAN', what)
    except OSError as e:
        print('cannot', what)
t('read a text of the user', lambda: open('/home/user/Documents/diary.txt').read())
t('see the home folder', lambda: os.listdir('/home/user'))
t('write next to the folder', lambda: open('/home/user/x', 'w'))
t('make a connection', lambda: socket.create_connection(('127.0.0.1', 9050), 3))
t('open a port', lambda: socket.create_server(('0.0.0.0', 0)))
t('ask Tor', lambda: socket.socket(socket.AF_UNIX).connect('/run/tor/control'))
t('ask the desktop', lambda: socket.socket(socket.AF_UNIX).connect(sys.argv[1]))
open('/home/user/Pictures/fine', 'w'); os.unlink('/home/user/Pictures/fine'); print('its folder: yes')
"""


def vm(img, out):
    import sharepreview
    from vmdesk import Desk
    d = Desk(img, out, mem='2560M', cpus=4, vga='std', nics=['-nic', 'user,model=virtio-net-pci,restrict=on'])
    d.log = False
    tmp = tempfile.mkdtemp(prefix='sharetest-')

    def state():
        o = d.user("quickshell -p /usr/share/privos/shell ipc --any-display call -- share state", show=False).replace('\r', '')
        m = re.search(r'\{.*\}', o.replace('\n', ''))
        return json.loads(m.group(0)) if m else {'phone': None, 'sends': [], 'raw': o}

    def window(title):
        o = d.user("echo JSON:$(hyprctl clients -j | tr -d '\\n')", show=False).replace('\r', '').replace('\n', '')
        try:
            return next((c for c in json.JSONDecoder().raw_decode(o[o.index('JSON:') + 5:].lstrip())[0] if c.get('title') == title), None)
        except ValueError:
            return None

    def cursor():
        m = re.search(r'(-?\d+), *(-?\d+)', d.user('hyprctl cursorpos', show=False))
        return (int(m.group(1)), int(m.group(2))) if m else None

    def click(w, x, y, button=1):
        d.vm.move_to(w['at'][0] + x, w['at'][1] + y, cursor)
        d.vm.monitor('mouse_button %d' % button, 0.15)
        d.vm.monitor('mouse_button 0', 0.9)

    def forward(port):
        """-> a port of this computer that leads there (from the VM it looks like a neighbour in its network: 10.0.2.2)"""
        s = socket.create_server(('127.0.0.1', 0))
        here = s.getsockname()[1]
        s.close()
        d.vm.monitor('hostfwd_add tcp:127.0.0.1:%d-:%d' % (here, port))
        return here

    def reaches(port, send=b'GET / HTTP/1.1\r\nHost: x\r\n\r\n'):
        """does something answer there? (QEMU takes every connection itself: only an answer counts)"""
        try:
            with socket.create_connection(('127.0.0.1', port), 5) as s:
                s.settimeout(5)
                s.sendall(send)
                return s.recv(20)
        except OSError:
            return b''

    def as_seen_here(url):
        m = re.match(r'http://([0-9.]+):(\d+)(/.*)\Z', url)
        return 'http://127.0.0.1:%d%s' % (forward(int(m[2])), m[3]), m[1], int(m[2])

    def holes():
        return d.run('nft list set inet privos lan_open | grep -A3 elements; echo end', show=False)

    def make(name, size):
        with open(tmp + '/' + name, 'wb') as f:
            f.write(random.Random(size).randbytes(size))
        return tmp + '/' + name

    def md5(path):
        with open(path, 'rb') as f:
            return hashlib.md5(f.read()).hexdigest()
    try:
        check('boot', d.boot())
        o = d.run("systemctl is-active privos-share.socket; stat -c %a:%U:%G /run/privos/share.sock; su -s /bin/sh nobody -c 'python3 -I -c \"import socket; socket.socket(socket.AF_UNIX).connect(\\\"/run/privos/share.sock\\\")\"' 2>&1 | tail -n 1; id guest", show=False)
        check('the root side listens, only for the group of the desktop user; the guest is not in it', 'active' in o and '660:root:gatewayctl' in o and 'PermissionError' in o and 'gatewayctl' not in o.split('uid=')[-1], o)
        d.run("install -d -o user -g user /home/user/Pictures /home/user/Documents /home/user/Letters; echo 'dear diary' > /home/user/Documents/diary.txt; printf 'hello from here' > /home/user/Letters/hello.txt; chown -R user:user /home/user", show=False)
        d.put('/tmp/vault.py', VAULT)
        o = d.run("su - user -c 'python3 -I /tmp/vault.py' 2>&1 | tail -n 3", 120, show=False)
        check('a vault', 'VAULT True' in o, o)
        d.start_desktop(wait=10)
        # ---- the phone
        d.user('privos-shell phone', show=False)
        s = until(lambda: (lambda s: s if s['phone'] and s['phone']['url'] else None)(state()), 20) or state()
        w = window('PrivOS Phone')
        check('Photos from the phone: a window in the middle, with a code', bool(w) and w['floating'] and s['phone'] and s['phone']['url'].startswith('http://10.0.2.15:') and s['phone']['path'] == '/home/user/Pictures', s)
        d.shot('phone-1')
        url, address, port = as_seen_here(s['phone']['url'])
        o = holes()
        check('... the firewall has one hole: this network, this port, for a minute at a time', '10.0.2.0/24 . 10.0.2.15 . %d timeout 1m' % port in o and o.count('timeout') == 1, o)
        a, b = make('IMG_0001.jpg', 3400000), make('IMG_0002.jpg', 41)
        got = sharepreview.phone(url, [a, b])
        s = until(lambda: (lambda s: s if s['phone']['came'] == 2 else None)(state()), 10) or state()
        o = d.run('cd /home/user/Pictures; stat -c "%n %a %U" *; md5sum *', show=False)
        check('two photos arrive, whole, for nobody else to read', got == ' '.join(['200'] * 8) and s['phone']['came'] == 2 and md5(a) in o and md5(b) in o and 'IMG_0001.jpg 600 user' in o, (got, s, o))
        d.shot('phone-2')
        big = make('video.mp4', 60 << 20)
        t0 = time.time()
        got = sharepreview.phone(url, [big])
        o = d.run('md5sum /home/user/Pictures/video.mp4', 60, show=False)
        check('a video of 63 MB', md5(big) in o, (got[-40:], o))
        print('      (%.1f s)' % (time.time() - t0))
        d.user('(setsid python3 -I -m http.server 8123 --bind 0.0.0.0 > /dev/null 2>&1 &); sleep 1; echo', show=False)
        other = forward(8123)
        check('another port of this computer stays shut', reaches(other) == b'' and b'HTTP' in reaches(int(url[17:].split('/')[0])), 'answered')
        o = d.run("P=$(pgrep -u user -f share/phone.py | head -n 1); grep -E 'NoNewPrivs|CapEff' /proc/$P/status; tr '\\0' '\\n' < /proc/$P/environ | cut -d= -f1 | sort | tr '\\n' ' '", show=False)
        check('the program behind it may not get more rights, and knows little of the session', re.search(r'NoNewPrivs:\s*1', o) and re.search(r'CapEff:\s*0+\s', o) and not re.search('WAYLAND|DBUS|HYPRLAND', o), o)
        d.put('/tmp/thief.py', THIEF)
        o = d.user('privos-box --profile share --rw /home/user/Pictures --ro /tmp/thief.py -- /usr/bin/python3 -I /tmp/thief.py "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY"', show=False)
        check('... and whoever breaks into it finds its folder and nothing else', 'CAN' not in o and o.count('cannot') == 7 and 'its folder: yes' in o, o)
        # ---- a sign in the bar; the window is closed: everything is shut
        old = url
        d.user('hyprctl dispatch "hl.dsp.focus({ window = \\"title:^PrivOS Phone$\\" })"', show=False)
        d.vm.key('meta_l-q')
        o = until(lambda: (lambda o: o if 'timeout' not in o else None)(holes()), 10) or holes()
        check('the window is closed: the hole is gone, nobody gets an answer', 'timeout' not in o and reaches(int(old[17:].split('/')[0])) == b'' and state()['phone'] is None and not window('PrivOS Phone'), (o, state()))
        o = d.run("pgrep -u user -f share/phone.py; systemctl list-units --no-legend 'privos-share@*' | cat; ls -A /home/user/Pictures | grep part; echo end", show=False)
        check('... no program, no service and nothing half is left', o.split() == ['end'], o)
        # ---- into the vault, from Files
        d.user('privos-shell vault files', show=False)
        w = until(lambda: window('PrivOS Files'), 15)
        time.sleep(2.5)
        d.vm.type('preview-password\n', fast=True)
        time.sleep(4)
        click(w, w['size'][0] - 95, 72)
        s = until(lambda: (lambda s: s if s['phone'] and s['phone']['url'] else None)(state()), 15) or state()
        check('the button in Files, in the vault: the photos go there', bool(s['phone']) and s['phone']['area'] == 'vault' and s['phone']['path'] == '/', s)
        if s['phone'] and s['phone']['url']:
            url = as_seen_here(s['phone']['url'])[0]
            got = sharepreview.phone(url, [a, b])
            s = until(lambda: (lambda s: s if s['phone']['came'] == 2 else None)(state()), 10) or state()
            o = d.run('ls -A /run/user/1000/privos-phone; grep -rl IMG_000 /home/user/.local /home/user/Documents 2>/dev/null; echo end', show=False)
            check('... two photos, and no trace of them outside', got == ' '.join(['200'] * 8) and s['phone']['came'] == 2 and s['phone']['last'] == '/IMG_0002.jpg' and o.split() == ['end'], (got, s, o))
            d.shot('phone-vault')
            d.user('privos-shell vault lock', show=False)
            s = until(lambda: (lambda s: s if s['phone']['why'] else None)(state()), 8) or state()
            check('... the vault is locked: the door is shut', s['phone']['why'] == 'vault' and 'timeout' not in holes(), s)
        d.user('quickshell -p /usr/share/privos/shell ipc --any-display call -- share shut', show=False)
        # ---- files for a friend: a right click
        d.user('privos-shell files /home/user/Letters', show=False)
        time.sleep(3)
        w = until(lambda: window('PrivOS Files'), 15)
        click(w, 500, 143, button=2)
        time.sleep(0.6)
        d.shot('menu')
        click(w, 560, 143 + 50)
        s = until(lambda: (lambda s: s if s['sends'] and s['sends'][0]['url'] else None)(state()), 30) or state()
        m = re.match(r'http://([a-z2-7]{56}\.onion)(/[a-z2-7]{16})\Z', s['sends'][0]['url'] if s['sends'] else '')
        check('a right click in Files, Send over Tor: a window with a link', bool(m) and bool(window('PrivOS Send')), s)
        d.shot('send')
        if m:
            o = d.run("ls -l /run/privos-share; stat -c '%a %U %G' /run/privos-share; systemctl show -p User,Group,CapabilityBoundingSet 'privos-share@*' | tr '\\n' ' '; echo 'GETINFO onions/current' > /dev/null", show=False)
            check('... only Tor can reach what is behind it', re.search(r'srw-rw---- 1 root tor .*\.sock', o) and '710 root tor' in o, o)
            o = d.run("S=$(ls /run/privos-share/*.sock); curl -s --unix-socket $S http://x%s | grep -o 'hello.txt</a>'; curl -s --unix-socket $S http://x%s/0/hello.txt; echo; curl -s -o /dev/null -w '%%{http_code}\\n' --unix-socket $S http://x/" % (m[2], m[2]), show=False)
            check('... (asked in its place) it hands out this file, and nothing to somebody who only knows the address', 'hello.txt</a>' in o and 'hello from here' in o and '404' in o, o)
            s = until(lambda: (lambda s: s if s['sends'][0]['visited'] else None)(state()), 5) or state()
            check('... the window knows that somebody was there', s['sends'][0]['visited'], s)
            d.shot('send-2')
            d.user('hyprctl dispatch "hl.dsp.focus({ window = \\"title:^PrivOS Send$\\" })"', show=False)
            d.vm.key('meta_l-q')
            o = until(lambda: (lambda o: o if 'sock' not in o else None)(d.run('ls /run/privos-share; echo end', show=False)), 8) or ''
            check('the window is closed: the address is gone', bool(o) and not state()['sends'], (o, state()))
        o = d.run("journalctl -b --no-pager -q -o cat -u 'privos-share@*' | grep -v -E '^(Started|Finished|Starting|Stopp|privos-share@)|Deactivated' | tail -n 20; echo end", show=False)
        check('the root helper had nothing to complain about', o.split() == ['end'], o)
        o = d.run('nft list table inet privos | grep -c lan_open; echo end', show=False)
    finally:
        d.close()
        shutil.rmtree(tmp)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--inside']:
        INSIDE[sys.argv[2]](sys.argv[3])
        sys.exit(0)
    if '--host' in sys.argv:
        host((sys.argv[2:] or [','.join(HOST)])[0].split(','))
    elif len(sys.argv) == 3 and os.path.exists(sys.argv[1]):
        vm(sys.argv[1], sys.argv[2])
    else:
        sys.exit(__doc__)
    print('sharetest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED:' % len(bad)))
    for b in bad:
        print('   ', b)
    sys.exit(min(len(bad), 100))
