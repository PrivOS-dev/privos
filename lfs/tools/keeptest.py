#!/usr/bin/env python3
"""Tests what the vault keeps besides files (branding/files/privos_files/keep.py, qr.py): passwords, 2FA codes and notes; reading QR codes from the screen
(privos-qr) and typing a password into a window (privos-type).

    python3 -I tools/keeptest.py --host            the helper with a throw-away vault, the two small programs (compiled here), QR codes in all sizes
    python3 -I tools/keeptest.py IMAGE OUTDIR      in the VM (IMAGE is changed: use a copy)"""
import base64, ctypes, io, json, os, random, re, shutil, struct, subprocess, sys, tarfile, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
LFS = os.path.dirname(HERE)
total, bad = 0, []


def check(what, ok, extra=''):
    global total
    total += 1
    if not ok:
        bad.append(what)
    print(('ok    ' if ok else 'FAIL  ') + what + ('' if ok or extra == '' else '   [%s]' % str(extra)[:900]), flush=True)
    return bool(ok)


# ------------------------------------------------------------------------------------------------ on this computer
def build(tmp):
    """both programs with the checkers of the compiler; quirc from the source that the image is built from"""
    flags = ['gcc', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-fsanitize=address,undefined', '-fno-sanitize-recover=undefined']
    src = tmp + '/quirc'
    os.mkdir(src)
    tar = next(os.path.join(d, 'quirc-1.2.tar.gz') for d in (LFS + '/rootfs/sources', LFS + '/sources', os.path.join(LFS, '..', '..', 'sources')) if os.path.exists(os.path.join(d, 'quirc-1.2.tar.gz')))
    with tarfile.open(tar) as t:
        t.extractall(src, filter='data')
    q = src + '/quirc-1.2/lib/'
    subprocess.run(['gcc', '-std=gnu11', '-O2', '-w', '-DQUIRC_MAX_REGIONS=65534', '-r', '-o', tmp + '/quirc.o'] + [q + f for f in ('decode.c', 'identify.c', 'quirc.c', 'version_db.c')], check=True)
    subprocess.run(flags + ['-Werror', '-I', q, '-o', tmp + '/privos-qr', LFS + '/branding/src/privos-qr.c', tmp + '/quirc.o', '-lm'], check=True)
    x, n = LFS + '/branding/src/virtual-keyboard-unstable-v1.xml', tmp + '/virtual-keyboard-unstable-v1'
    subprocess.run(['wayland-scanner', 'client-header', x, n + '-client-protocol.h'], check=True)
    subprocess.run(['wayland-scanner', 'private-code', x, n + '.c'], check=True)
    subprocess.run(flags + ['-Werror', '-I', tmp, '-o', tmp + '/privos-type', LFS + '/branding/src/privos-type.c', n + '.c', '-lwayland-client'], check=True)


def ppm(rows, px=3, border=4, dark=b'\0\0\0', light=b'\xff\xff\xff'):
    n = len(rows) + 2 * border
    lines = [b''.join((dark if border <= x < n - border and border <= y < n - border and rows[y - border][x - border] == '1' else light) * px for x in range(n)) * px for y in range(n)]
    return b'P6\n%d %d\n255\n' % (n * px, n * px) + b''.join(lines)


def host_qr(tmp):
    from privos_files import qr

    def read(data):
        r = subprocess.run([tmp + '/privos-qr'], input=data, capture_output=True)
        return [json.loads(l)['text'] for l in r.stdout.splitlines()] if r.returncode == 0 else 'exit %d %s' % (r.returncode, r.stderr[:200])
    rnd = random.Random(7)
    wrong, seen = [], set()
    for strong in (True, False):
        for v in range(1, 41):
            room = qr._room(v) // 8 - (qr.EC_M if strong else qr.EC_L)[v - 1] * (qr.BLOCKS_M if strong else qr.BLOCKS_L)[v - 1] - (2 if v < 10 else 3)
            text = ''.join(rnd.choice('abcdefghijklmnopqrstuvwxyz0123456789:/?&=-_') for _ in range(room))
            rows = qr.encode(text, strong)
            seen.add((len(rows) - 17) // 4)
            if read(ppm(rows, 2)) != [text]:
                wrong.append((strong, v))
    check('QR codes: all 40 sizes, both levels, as full as they can be: made here, read by quirc', not wrong and seen == set(range(1, 41)), wrong)
    uri = 'otpauth://totp/GitHub:violet?secret=JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP&issuer=GitHub'
    r = qr.encode(uri)
    check('... light on dark, small, in a mirror', [read(ppm(r, 4, dark=b'\xee\xee\xee', light=b'\x11\x11\x11')), read(ppm(r, 1)), read(ppm([l[::-1] for l in r], 4))] == [[uri]] * 3)
    check('... letters of all kinds', read(ppm(qr.encode('äöü € 漢字 😀 "\\ \x01'))) == ['äöü € 漢字 😀 "\\ \x01'], read(ppm(qr.encode('äöü € 漢字 😀 "\\ \x01'))))
    check('nothing there: no line', read(b'P6\n40 40\n255\n' + b'\xff' * 4800) == [])
    check('no picture: refused', all(str(read(d)).startswith('exit 1') for d in (b'', b'P5\n2 2\n255\n1234', b'P6\n20 20\n255\nabc', b'P6\n2 2\n65535\n' + b'x' * 24, b'P6\n99999999 9\n255\n', b'P6\n-4 4\n255\n')))
    try:
        qr.encode(b'x' * 2332)
        check('too much for a code', False)
    except qr.FilesError as e:
        check('too much for a code', e.code == 'toolarge')
    a = lambda t: qr.about(t)[0]
    check('what a code is about', a('https://example.org/a?b=c') == {'kind': 'link', 'text': 'https://example.org/a?b=c'} and a('javascript:alert(1)')['kind'] == a('file:///etc/passwd')['kind'] == 'text'
          and a(uri) == {'kind': 'code', 'issuer': 'GitHub', 'name': 'violet', 'count': 1} and a('otpauth://hotp/x?secret=JBSWY3DPEHPK3PXP')['kind'] == 'bad', (a(uri), a('javascript:alert(1)')))
    check('... a Wi-Fi network, with all the signs that are written differently', a(r'WIFI:T:WPA;S:Caf\;e \"x\";P:a\:b\\c\,;H:true;;') == {'kind': 'wifi', 'name': 'Caf;e "x"', 'password': 'a:b\\c,', 'hidden': True}
          and a('WIFI:S:"open net";T:nopass;;') == {'kind': 'wifi', 'name': 'open net', 'password': '', 'hidden': False} and a('WIFI:P:only;;')['kind'] == 'text', a(r'WIFI:T:WPA;S:Caf\;e \"x\";P:a\:b\\c\,;H:true;;'))


def host_type(tmp):
    """does libxkbcommon read the keyboards of privos-type, and does every key give the character that was asked for?"""
    x = ctypes.CDLL('libxkbcommon.so.0')
    p, u = ctypes.c_void_p, ctypes.c_uint32
    for f, r, a in (('xkb_context_new', p, [ctypes.c_int]), ('xkb_keymap_new_from_string', p, [p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]), ('xkb_state_new', p, [p]),
                    ('xkb_state_key_get_utf32', u, [p, u]), ('xkb_state_key_get_one_sym', u, [p, u])):
        getattr(x, f).restype, getattr(x, f).argtypes = r, a
    ctx = x.xkb_context_new(0)

    def keyboards(text):
        r = subprocess.run([tmp + '/privos-type', '--keymap'], input=text.encode(), capture_output=True)
        maps, have = [m for m in re.split(r'(?=xkb_keymap \{)', r.stdout.decode()) if m], set()
        for m in maps:
            km = x.xkb_keymap_new_from_string(ctx, m.encode(), 1, 0)
            if not km:
                return 'not readable'
            st = x.xkb_state_new(km)
            for k, c in re.findall(r'key <K(\d+)> \{ \[ U([0-9A-F]+) \] \};', m):
                if x.xkb_state_key_get_utf32(st, int(k) + 8) != int(c, 16) or int(k) in (1, 14, 15, 28, 29, 42, 54, 55, 56):
                    return 'key %s gives not %s' % (k, c)
                have.add(chr(int(c, 16)))
            if (x.xkb_state_key_get_one_sym(st, 23), x.xkb_state_key_get_one_sym(st, 36)) != (0xff09, 0xff0d):
                return 'Tab or Return'
        return len(maps) if r.returncode == 0 and have == set(text) - set('\t\n') else 'not all'
    check('typing: every sign of a US keyboard', keyboards(''.join(map(chr, range(32, 127))) + '\t\n') == 2)
    check('typing: signs that no usual keyboard has', keyboards('äöüßÄÖÜ€éñçøåłđžйцукен漢字かな𝄞😀') == 1)
    rnd = random.Random(1)
    r = [keyboards(''.join(chr(rnd.choice([rnd.randrange(33, 127), rnd.randrange(0xa1, 0x250), rnd.randrange(0x400, 0x450)])) for _ in range(rnd.randrange(1, 120)))) for _ in range(40)]
    check('typing: random passwords', all(isinstance(i, int) for i in r), r)
    check('typing: what cannot be typed is refused', all(subprocess.run([tmp + '/privos-type'], input=t, capture_output=True, env={}).returncode == 1
                                                        for t in (b'\xff', b'a\0b', b'\xc0\x80', b'\xed\xa0\x80', b'a\x7f', b'a\x1b[A', b'x' * 4097, b'\xe2\x82')))
    check('typing: no desktop', subprocess.run([tmp + '/privos-type'], input=b'x', capture_output=True, env={'XDG_RUNTIME_DIR': tmp}).returncode == 2)


FAKE = {'grim': '#!/bin/sh\necho "grim $*" >> "$LOGS/log"\n[ -e "$LOGS/noscreen" ] && exit 1\nfor a; do o=$a; [ "$last" = -o ] && s=$a; last=$a; done\ncat "$LOGS/screen-$s.ppm"\n',
        'timeout': '#!/bin/sh\necho "timeout $*" >> "$LOGS/log"\nshift\nexec "$@"\n', 'wl-copy': '#!/bin/sh\necho "wl-copy $*" >> "$LOGS/log"\ncat > "$LOGS/clip"\n[ -e "$LOGS/noclip" ] && exit 1\n[ "$3" = --foreground ] && exec sleep 5\nexit 0\n',
        'privos-type': '#!/bin/sh\necho "type $*" >> "$LOGS/log"\ncat > "$LOGS/typed"\n[ ! -e "$LOGS/notype" ]\n'}
PW = 'a throw-away password'


def host_keep(tmp):
    import filestest
    from privos_files import keep, qr
    home, runtime, logs = tmp + '/home', tmp + '/run', tmp + '/logs'
    for d in (home, runtime, logs):
        os.mkdir(d, 0o700)
    os.mkdir(tmp + '/bin')
    shutil.copy(tmp + '/privos-qr', tmp + '/bin/')
    for n, t in FAKE.items():
        with open(tmp + '/bin/' + n, 'w') as f:
            f.write(t)
        os.chmod(tmp + '/bin/' + n, 0o755)
    env = {'LOGS': logs, 'WAYLAND_DISPLAY': 'fake'}
    path = tmp + '/bin:/usr/bin:/bin'
    # ---- the codes themselves: the examples of RFC 6238 and 4226
    key = lambda s: base64.b32encode(s).decode().rstrip('=')
    k1, k2, k3 = key(b'12345678901234567890'), key(b'12345678901234567890123456789012'), key(b'1234567890' * 6 + b'1234')
    rfc = {59: ('94287082', '46119246', '90693936'), 1111111109: ('07081804', '68084774', '25091201'), 1111111111: ('14050471', '67062674', '99943326'), 1234567890: ('89005924', '91819424', '93441116'),
           2000000000: ('69279037', '90698825', '38618901'), 20000000000: ('65353130', '77737706', '47863826')}
    got = {t: tuple(keep.make_code(keep.one_code('x', '', k, 8, 30, a), t)[0] for k, a in ((k1, 'SHA1'), (k2, 'SHA256'), (k3, 'SHA512'))) for t in rfc}
    check('2FA codes: the examples of the standard (RFC 6238)', got == rfc, got)
    c = keep.read_codes('otpauth://totp/ACME%20Co:john.doe@example.com?secret=HXDMVJECJJWSRB3HWIZR4IFUGFTMXBOZ&issuer=ACME%20Co&algorithm=SHA512&digits=8&period=60')[0]
    check('2FA: a link with everything in it', c == {'issuer': 'ACME Co', 'name': 'john.doe@example.com', 'secret': 'HXDMVJECJJWSRB3HWIZR4IFUGFTMXBOZ', 'digits': 8, 'period': 60, 'algo': 'SHA512'}, c)
    check('2FA: ... and back, also with odd names', all(keep.read_codes(keep.uri_of(x)) == [x] for x in (c, keep.one_code('A & B?', 'ü/x:y=1%', k1), keep.one_code('', 'only a name', k1, 6, 30, 'SHA256'))),
          [keep.read_codes(keep.uri_of(x)) for x in (keep.one_code('A & B?', 'ü/x:y=1%', k1),)])

    def field(n, v):
        return bytes([n << 3, v]) if isinstance(v, int) else bytes([n << 3 | 2, len(v)]) + v
    acc = lambda secret, name, issuer, algo=1, digits=1, kind=2: field(1, field(1, secret) + field(2, name) + field(3, issuer) + field(4, algo) + field(5, digits) + field(6, kind))
    export = 'otpauth-migration://offline?data=' + base64.b64encode(acc(b'x' * 20, b'GitHub:violet', b'GitHub') + acc(b'y' * 10, b'me', b'', 2, 2) + acc(b'z' * 10, b'counts', b'', kind=1) + field(2, 1)).decode().replace('+', '%2B').replace('/', '%2F')
    c = keep.read_codes(export)
    check('2FA: the export of Google Authenticator (codes that count are left out)', [(x['issuer'], x['name'], x['algo'], x['digits']) for x in c] == [('GitHub', 'violet', 'SHA1', 6), ('', 'me', 'SHA256', 8)] and c[0]['secret'] == key(b'x' * 20), c)

    def refused(f, *a):
        try:
            return f(*a)
        except keep.FilesError as e:
            return e.code
    check('2FA: what is not usable is refused, and the reason is told', [refused(keep.read_codes, t) for t in ('https://x.org', 'otpauth://hotp/x?secret=' + k1, 'otpauth://totp/x?secret=abc', 'otpauth://totp/x?secret=0189', 'otpauth://totp/x',
          'otpauth://totp/x?secret=%s&digits=9' % k1, 'otpauth://totp/x?secret=%s&algorithm=MD5' % k1, 'otpauth-migration://offline?data=AAAA', 'otpauth-migration://offline')]
          == ['nocode', 'codekind', 'codeshort', 'codekey', 'codekey', 'codekind', 'codekind', 'nocode', 'nocode'])
    p = [keep.make_password(n, s, z) for n in (8, 20, 64) for s in (True, False) for z in (True, False) for _ in range(50)]
    check('made passwords: long as asked, all different, one of every kind', len(set(p)) == len(p) and all(re.search('[a-z]', x) and re.search('[A-Z]', x) and re.search('[0-9]', x) for x in p) and {len(x) for x in p} == {8, 20, 64})
    check('... with and without signs, without letters that look alike', all(re.search(r'[^A-Za-z0-9]', keep.make_password(12)) and not re.search(r'[^A-Za-z0-9]|[Il1O0]', keep.make_password(40, False)) for _ in range(50)))

    # ---- the helper
    h = filestest.Helper(home, runtime, env, path)
    try:
        cmds = {'logins': {}, 'login': {'login': 'x'}, 'login_save': {'login': {'title': 'x'}}, 'login_delete': {'login': 'x'}, 'login_import': {'path': home}, 'codes': {}, 'code_add': {'text': k1, 'name': 'x'}, 'code_rename': {'code': 'x', 'name': 'y'},
                'code_delete': {'code': 'x'}, 'code_qr': {'code': 'x'}, 'type': {'login': 'x', 'what': 'both'}, 'notes': {}, 'note': {'path': '/Notes/x.md'}, 'note_save': {'path': '/Notes/x.md', 'text': 'x'},
                'note_new': {'name': 'x'}, 'note_rename': {'path': '/Notes/x.md', 'name': 'y'}, 'note_delete': {'path': '/Notes/x.md'}}
        codes = {c: h.code(c, **kw) for c, kw in cmds.items()}
        check('the vault is closed: nothing of this answers', set(codes.values()) == {'locked'}, codes)
        ok, d = h.call('password', length=24)
        check('a password can be made at any time', ok and len(d['password']) == 24, d)
        h.call('create', password=PW, recovery=False)
        check('a new vault: no logins, no codes, no notes', [h.call(c)[1] for c in ('logins', 'codes', 'notes')] == [{'logins': []}, {'codes': []}, {'notes': []}])
        # ---- logins
        ok, a = h.call('login_save', login={'title': ' GitHub ', 'user': 'violet@example.org', 'password': 'p"ä\\ss € long', 'url': 'https://github.com/login', 'note': 'line 1\r\nline\x07 2'})
        ok2, b = h.call('login_save', login={'url': 'https://www.example.org/x', 'user': 'v', 'password': 'short'})
        ok3, l = h.call('logins')
        l = l['logins']
        check('two logins; one without a name gets that of the website', ok and ok2 and [(x['title'], x['user'], x['has'], x['note'], x['short'], x['same'], x['code']) for x in l]
              == [('GitHub', 'violet@example.org', True, True, False, False, False), ('example.org', 'v', True, False, True, False, False)], l)
        d = h.call('login', login=a['id'])[1]
        check('... the list has no password, and one login only when it is asked for', 'password' not in json.dumps([l, d]) and 'ss €' not in json.dumps([l, d], ensure_ascii=False) and d['has'] is True, d)
        ok, d = h.call('login', login=a['id'], plain=True)
        check('... one login has it, exactly as it was typed', ok and d['password'] == 'p"ä\\ss € long' and d['note'] == 'line 1\nline 2' and d['old'] == [], d)
        for i in range(12):
            h.call('login_save', login=dict(d, password='number %d' % i))
        ok, d = h.call('login', login=a['id'], plain=True)
        check('a new password: the ones before are kept (10), the newest first', ok and d['password'] == 'number 11' and [o['password'] for o in d['old']] == ['number %d' % i for i in range(10, 0, -1)], d)
        h.call('login_save', login=dict(d, user='violet'))
        d2 = h.call('login', login=a['id'], plain=True)[1]
        check('... only when it is another one', d2['old'] == d['old'] and d2['changed'] == d['changed'] and d2['user'] == 'violet', d2)
        h.call('login_save', login={'title': 'Same', 'password': 'short'})
        check('the same password twice is noticed', [x['same'] for x in h.call('logins')[1]['logins']] == [False, True, True])
        check('refused: no name, a Tab in the password, something that is not there', [h.code('login_save', login=x) for x in ({}, {'password': 'x'}, {'title': 'x', 'password': 'a\tb'}, {'title': 'x', 'user': 'a\nb'}, {'title': 'x' * 201}, {'id': 'nope', 'title': 'x'}, 'x', None)]
              == ['notitle', 'notitle', 'invalid', 'invalid', 'invalid', 'notfound', 'invalid', 'invalid'] and h.code('login', login='nope') == h.code('login_delete', login='nope') == 'notfound')
        third = h.call('logins')[1]['logins'][2]['id']
        check('deleted: gone, the others stay', h.call('login_delete', login=third)[0] and [x['title'] for x in h.call('logins')[1]['logins']] == ['GitHub', 'example.org'])
        # ---- typing
        typed = lambda: open(logs + '/typed', encoding='utf-8').read()
        r = [h.call('type', login=a['id'], what=w, enter=e)[0] and typed() for w, e in (('both', False), ('both', True), ('user', False), ('password', True))]
        check('typing: name, Tab, password; with Return or without; one of them alone', r == ['violet\tnumber 11', 'violet\tnumber 11\n', 'violet', 'number 11\n'], r)
        check('... the password is not on the command line', 'number' not in open(logs + '/log').read() and open(logs + '/log').read().count('type \n') == 4, open(logs + '/log').read())
        check('... there is no code for it, or nothing of this name', h.code('type', login=a['id'], what='code') == h.code('type', login=a['id'], what='x') == 'notfound')
        open(logs + '/notype', 'w').close()
        check('... the desktop does not take it', h.code('type', login=a['id'], what='both') == 'notype')
        os.unlink(logs + '/notype')
        # ---- copying
        def copied(**kw):
            for n in ('log', 'clip'):
                if os.path.exists(logs + '/' + n):
                    os.unlink(logs + '/' + n)
            ok, d = h.call('copy', **kw)
            return (open(logs + '/log').read(), open(logs + '/clip', encoding='utf-8').read(), d.get('secret')) if ok else d['code']
        plain, secret = 'wl-copy --type text/plain\n', 'wl-copy --type text/plain --foreground --sensitive\n'
        r = [copied(login=a['id'], what='user'), copied(login=a['id'], what='password'), copied(text='two\nlines ü'), copied(login=a['id'], what='both'), copied(login='nope', what='user')]
        check('copying: a name; a password, which goes away after half a minute; any text', r == [(plain, 'violet', False), ('timeout 30 ' + secret + secret, 'number 11', True), (plain, 'two\nlines ü', False), 'notfound', 'notfound'], r)
        open(logs + '/noclip', 'w').close()
        check('... the clipboard does not take it', copied(login=a['id'], what='password') == copied(text='x') == 'nocopy')
        os.unlink(logs + '/noclip')
        # ---- codes, from the screen
        uri = 'otpauth://totp/GitHub:violet?secret=%s&issuer=GitHub' % k1
        open(logs + '/screen-DP-1.ppm', 'wb').write(ppm(qr.encode(uri)))
        open(logs + '/screen-HDMI-A-1.ppm', 'wb').write(ppm(qr.encode('https://example.org/')))
        ok, d = h.call('scan', screens=['DP-1', 'HDMI-A-1', 'x; rm -rf /', 7])
        check('the screens are read: a 2FA code and a link; the key of the code stays in the helper', ok and d['found'] == [{'kind': 'code', 'issuer': 'GitHub', 'name': 'violet', 'count': 1, 'scan': 0}, {'kind': 'link', 'text': 'https://example.org/'}] and k1 not in json.dumps(d), d)
        ok, d = h.call('code_add', scan=0)
        now = time.time()
        check('... and saved: the code is there at once', ok and d['known'] == 0 and len(d['codes']) == 1 and d['codes'][0]['code'] in [keep.make_code(keep.one_code('', '', k1), now + s)[0] for s in (-1, 0)] and 0 < d['codes'][0]['left'] <= 30, d)
        cid = d['codes'][0]['id']
        r = copied(code=cid)
        check('... it can be copied', r[1:] == (h.call('codes')[1]['codes'][0]['code'], True) and r[0].startswith('timeout 30 '), r)
        ok, d = h.call('code_add', scan=0)
        check('... a second time: it is there already', ok and d['known'] == 1 and d['codes'][0]['id'] == cid and len(h.call('codes')[1]['codes']) == 1, d)
        check('... a number that was never read', h.code('code_add', scan=5) == h.code('code_add', scan=-1) == 'notfound')
        open(logs + '/noscreen', 'w').close()
        check('... no screen', h.code('scan', screens=['DP-1']) == 'noscreen')
        os.unlink(logs + '/noscreen')
        check('it belongs to the login of the same name', [x['code'] for x in h.call('logins')[1]['logins']] == [True, False] and h.call('login', login=a['id'])[1]['code_id'] == cid)
        ok, _ = h.call('type', login=a['id'], what='code', enter=True)
        check('... and can be typed', ok and re.fullmatch(r'\d{6}\n', typed()), typed())
        d = h.call('login', login=a['id'], plain=True)[1]
        h.call('login_save', login=dict(d, code='-'))
        check('... unless the login says that it has none', h.call('logins')[1]['logins'][0]['code'] is False)
        ok, d = h.call('code_add', text='jbsw y3dp ehpk 3pxp', issuer='Other', name='')
        ok2, d2 = h.call('code_add', text=k2, issuer='', name='')
        check('a key that is typed in, with gaps and small letters; it needs a name', ok and len(d['codes']) == 1 and not ok2 and d2['code'] == 'notitle', (d, d2))
        other = d['codes'][0]['id']
        l = h.call('login', login=b['id'], plain=True)[1]
        h.call('login_save', login=dict(l, code=other))
        check('a login can be given any code', h.call('login', login=b['id'])[1]['code_id'] == other)
        h.call('code_rename', code=other, issuer='New', name='n')
        rows = h.call('code_qr', code=other)[1]['rows']
        r = subprocess.run([tmp + '/bin/privos-qr'], input=ppm(rows), capture_output=True)
        check('its QR code, for a phone', json.loads(r.stdout)['text'] == 'otpauth://totp/New:n?secret=JBSWY3DPEHPK3PXP&issuer=New&algorithm=SHA1&digits=6&period=30', r.stdout)
        check('deleted', h.call('code_delete', code=other)[0] and [c['id'] for c in h.call('codes')[1]['codes']] == [cid] and h.call('login', login=b['id'])[1]['code_id'] == '')
        # ---- lists of other programs
        lists = {'zen.csv': '"url","username","password","httpRealm","formActionOrigin","guid"\n"https://www.forum.org","me","one",,"","{1}"\n"https://github.com","violet","number 11",,"","{2}"\n',
                 'bitwarden.csv': 'folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp\n,,login,GitHub,"two\nlines",,0,https://github.com,violet,number 11,\n,,login,Shop,,,0,https://shop.org,me,"a,b""c",%s\n,,note,Only text,secret,,0,,,,\n' % key(b'q' * 10),
                 'keepass.csv': '﻿"Group","Title","Username","Password","URL","Notes","TOTP"\n"Root","Mail","m@example.org","pä","","","otpauth://totp/Mail:m?secret=%s&digits=8"\n"Root","Bad","m","a\tb","","",""\n' % key(b'r' * 10),
                 'semicolon.csv': 'Titel;Benutzername;Passwort\nRouter;admin;x;y\n', 'none.csv': 'a,b,c\n1,2,3\n', 'empty.csv': ''}
        res = {}
        for n, t in lists.items():
            open(home + '/' + n, 'w', encoding='utf-8', newline='').write(t)
            ok, d = h.call('login_import', path=home + '/' + n)
            res[n] = d if ok else d['code']
        check('lists of Zen, Bitwarden, KeePassXC and others are read; what is there already is left out', res == {'zen.csv': {'added': 2, 'known': 0, 'bad': 0}, 'bitwarden.csv': {'added': 1, 'known': 1, 'bad': 1}, 'keepass.csv': {'added': 1, 'known': 0, 'bad': 1},
              'semicolon.csv': {'added': 1, 'known': 0, 'bad': 0}, 'none.csv': 'nocsv', 'empty.csv': 'nocsv'}, res)
        l = {x['title']: x for x in h.call('logins')[1]['logins']}
        d = h.call('login', login=l['Shop']['id'], plain=True)[1]
        check('... with their 2FA codes', d['password'] == 'a,b"c' and l['Shop']['code'] and l['Mail']['code'] and [len(c['code']) for c in h.call('codes')[1]['codes'] if c['issuer'] == 'Mail'] == [8], (l, d))
        # ---- notes
        P = '/Notes/'
        ok, d = h.call('note_new', name='Plan')
        ok2, d2 = h.call('note_new', name='plan')
        ok3, d3 = h.call('note_new', name='Work/Big Plan')
        check('new notes; a second one of the same name, one in a folder', [d['path'], d2['path'], d3['path']] == [P + 'Plan.md', P + 'plan (2).md', P + 'Work/Big Plan.md'], (d, d2, d3))
        text = '# Tomorrow\n\n- [ ] milk\n- [x] bread\nSee [[plan (2)]], [[Plan#Part|that]] and [[Work/Big Plan]].\n'
        h.call('note_save', path=P + 'Work/Big Plan.md', text=text)
        h.call('note_save', path=P + 'plan (2).md', text='nothing, ünd [[PLAN]]\x07')
        check('what was written is there, control signs are left out', h.call('note', path=P + 'Work/Big Plan.md')[1]['text'] == text and h.call('note', path=P + 'plan (2).md')[1]['text'] == 'nothing, ünd [[PLAN]]')
        n = h.call('notes')[1]['notes']
        check('the list: the newest first, with the start of the text', [(x['name'], x['folder'], x['head']) for x in n] == [('plan (2)', '', 'nothing, ünd [[PLAN]]'), ('Big Plan', 'Work', 'Tomorrow'), ('Plan', '', '')], n)
        check('searching in names and texts', [[x['name'] for x in h.call('notes', query=q)[1]['notes']] for q in ('BREAD', 'ÜND', 'big', 'nope')] == [['Big Plan'], ['plan (2)'], ['Big Plan'], []] and h.call('notes', query='bread')[1]['notes'][0]['head'] == '- [x] bread')
        ok, d = h.call('note_rename', path=P + 'Plan.md', name='Old/The Plan')
        check('a new name: the links in the others follow', ok and d == {'path': P + 'Old/The Plan.md', 'links': 2} and '[[The Plan#Part|that]]' in h.call('note', path=P + 'Work/Big Plan.md')[1]['text'] and '[[The Plan]]' in h.call('note', path=P + 'plan (2).md')[1]['text'], d)
        ok, d = h.call('note_rename', path=P + 'plan (2).md', name='PLAN (2)')
        check('... large instead of small letters', ok and d['path'] == P + 'PLAN (2).md', d)
        check('refused: names and places that are none', [h.code('note_new', name=x) for x in ('', ' / ', '../x', '.hidden', 'a[b', 'x' * 300)] == ['notename', 'notename', 'invalid', 'notename', 'notename', 'invalid'] and
              [h.code('note', path=x) for x in ('/Photos/x.md', '/Notes/../.privos/logins.json', '/Notes/x.txt', '/Notes/none.md', 7)] == ['invalid', 'invalid', 'invalid', 'notfound', 'invalid'],
              ([h.code('note_new', name=x) for x in ('', ' / ', '../x', '.hidden', 'a[b', 'x' * 300)], [h.code('note', path=x) for x in ('/Photos/x.md', '/Notes/../.privos/logins.json', '/Notes/x.txt', '/Notes/none.md', 7)]))
        check('deleted', h.call('note_delete', path=P + 'PLAN (2).md')[0] and len(h.call('notes')[1]['notes']) == 2)
        ok, d = h.call('list', area='vault', path='/')
        check('in the Files window: a folder Notes, and a hidden one', {(e['name'], e['kind']) for e in d['entries']} == {('.privos', 'dir'), ('Notes', 'dir')}, d)
        # ---- damaged or changed from outside
        h.call('transfer', items=[{'area': 'vault', 'path': '/.privos/logins.json'}], dest={'area': 'open', 'path': home}, move=False)
        good = open(home + '/logins.json', 'rb').read()
        open(home + '/logins.json', 'wb').write(b'{"version": 1, "items": [')
        h.call('delete', area='vault', paths=['/.privos/logins.json'])
        check('the file is taken away: an empty list, not the one from before', h.call('logins')[1] == {'logins': []})
        h.call('transfer', items=[{'area': 'open', 'path': home + '/logins.json'}], dest={'area': 'vault', 'path': '/.privos'}, move=False)
        check('a damaged list: it says so and never writes over it', h.code('logins') == h.code('login_save', login={'title': 'x'}) == 'listbad')
        h.call('delete', area='vault', paths=['/.privos/logins.json'])
        h.call('rename', area='vault', path='/.privos/logins.json.old', name='logins.json')
        check('the copy of what was there before can take its place', len(h.call('logins')[1]['logins']) == json.loads(good)['items'].__len__() - 1, h.call('logins'))
        # ---- closed at once after the last letter
        def last(i):
            h.send({'id': 9000 + i, 'cmd': 'note_save', 'path': P + 'Last.md', 'text': 'letter %d' % i})
        for i in range(30):
            last(i)
        h.call('lock')
        h.wait_exit()
        h = filestest.Helper(home, runtime, env, path)
        h.call('unlock', password=PW)
        check('what was written a moment before the vault is locked is in it', h.call('note', path=P + 'Last.md')[1].get('text') == 'letter 29', h.call('note', path=P + 'Last.md'))
        h.call('note_delete', path=P + 'Last.md')
        # ---- closed and opened again
        before = [h.call(c)[1] for c in ('logins', 'notes')]
        h.call('lock')
        h.wait_exit()
        h = filestest.Helper(home, runtime, env, path)
        h.call('unlock', password=PW)
        check('closed and opened again: all of it is there', [h.call(c)[1] for c in ('logins', 'notes')] == before)
        raw = b''.join(open(os.path.join(d, f), 'rb').read() for d, _, fs in os.walk(home + '/.local') for f in fs)
        check('nothing of it can be read in the folder of the vault', not any(w in raw for w in (b'violet', b'number 11', b'Tomorrow', k1.encode(), b'logins')))
        h.call('lock')
        h.wait_exit()
        check('the helper had nothing to complain about', h.err == [], h.err)
    finally:
        h.close()


def host():
    sys.path.insert(0, LFS + '/branding/files')
    with tempfile.TemporaryDirectory(prefix='keeptest-') as tmp:
        build(tmp)
        host_qr(tmp)
        host_type(tmp)
        host_keep(tmp)


# ------------------------------------------------------------------------------------------------ in the VM
VAULT_PW = 'a-long-vault-password'
HARD = 'aB3$"\'\\\\{}[]<>|~^`€ßÄö#;%&/()=?!@+*-_.:,'                 # everything that is somewhere else (or nowhere) on another keyboard
KEY = 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'
FILL = r'''import json, subprocess, sys
p = subprocess.Popen(['privos-files', 'backend'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
def call(cmd, **kw):
    call.n = getattr(call, 'n', 0) + 1
    p.stdin.write(json.dumps(dict(kw, id=call.n, cmd=cmd)) + '\n'); p.stdin.flush()
    while True:
        o = json.loads(p.stdout.readline())
        if o.get('id') == call.n:
            assert o['ok'], o
            return o['data']
call('create', password=%(vault)r, recovery=False)
call('login_save', login={'title': 'Example Hub', 'user': 'violet@example.org', 'password': %(hard)r, 'url': 'https://example-hub.org', 'note': ''})
call('login_save', login={'title': 'Another place', 'user': 'me', 'password': 'not-this-one', 'url': 'https://another.example', 'note': ''})
call('code_add', issuer='Example Hub', name='violet', text=%(key)r)
p.stdin.close(); p.wait(30)
print('FILLED')
'''
PAGE = """<!doctype html><meta charset="utf-8"><title>Sign in to Example Hub</title>
<style>body{font:18px sans-serif;margin:40px} input{display:block;margin:12px;font:18px monospace;width:560px}</style>
<form id=a><h1>Example Hub</h1><input id=u placeholder=Name autofocus><input id=p placeholder=Password><button>Sign in</button></form>
<form id=b hidden><h1>Code</h1><input id=c placeholder=Code><button>Go</button></form>
<script>
const say = s => document.title = s + btoa(String.fromCharCode(...new TextEncoder().encode([u.value, p.value, c.value].join("\\n")))) + " Example Hub";
a.onsubmit = e => { e.preventDefault(); a.hidden = true; b.hidden = false; c.focus(); say("ONE:"); };
b.onsubmit = e => { e.preventDefault(); b.hidden = true; say("TWO:"); };
</script>"""


def vm(img, out):
    from vmdesk import Desk, PW
    from PIL import Image
    import theme
    sys.path.insert(0, LFS + '/branding/files')
    from privos_files import qr, keep
    d = Desk(img, out, mem='2560M', cpus=4, vga='std', nics=['-nic', 'user,model=virtio-net-pci,restrict=on'])
    d.log = False

    def until(fn, secs=15, every=0.5):
        end = time.time() + secs
        while time.time() < end:
            r = fn()
            if r:
                return r
            time.sleep(every)
        return fn()

    def js(cmd, default):
        o = d.user("echo JSON:$(%s 2>&1 | tr -d '\\n')" % cmd, show=False).replace('\r', '').replace('\n', '')
        try:
            return json.JSONDecoder().raw_decode(o[o.index('JSON:') + 5:].lstrip())[0]
        except ValueError:
            return default

    def state(**want):
        s = js('quickshell -p /usr/share/privos/shell ipc --any-display call vault state', {})
        return s if all(s.get(k) == v for k, v in want.items()) else None

    def windows():
        return js('hyprctl clients -j', [])

    def titled(word):
        return next((w for w in windows() if word in w.get('title', '')), None)

    def cursor():
        m = re.search(r'(-?\d+), *(-?\d+)', d.user('hyprctl cursorpos', show=False))
        return (int(m.group(1)), int(m.group(2))) if m else None

    def settings(**kw):
        d.run('install -d -o user -g user /home/user/.config /home/user/.config/privos', show=False)
        d.put('/home/user/.config/privos/settings.json', json.dumps(kw))
        d.run('chown user:user /home/user/.config/privos/settings.json', show=False)

    def desktop(**kw):
        d.run('pkill -TERM -u user -x Hyprland; sleep 3; pkill -u user -x quickshell; pkill -u user -x kitty; echo ended', 30, show=False)
        settings(**kw)
        d.start_desktop(wait=10)

    def terminal(name, title):
        """a terminal that waits for one line and writes it down"""
        d.put('/tmp/%s.sh' % name, 'stty -echo\nprintf "\\033]2;%s\\007"\nIFS= read -r a\nprintf %%s "$a" > /tmp/%s.new; mv /tmp/%s.new /tmp/%s.got\nsleep 600\n' % (title, name, name, name))
        d.user('rm -f /tmp/%s.got; setsid kitty sh /tmp/%s.sh > /dev/null 2>&1 & sleep 0.2' % (name, name), show=False)
        return until(lambda: titled(title), 20)

    def got(name, secs=12):
        o = until(lambda: 'YES' in d.run('[ -e /tmp/%s.got ] && echo Y""ES' % name, show=False), secs) and d.get('/tmp/%s.got' % name).decode('utf-8', 'replace')
        return o or ''

    try:
        check('boot', d.boot())
        for name in filter(None, os.environ.get('PUSH', '').split(',')):          # newer files of the shell than the image has
            d.put('/usr/share/privos/shell/' + name, open(LFS + '/branding/shell/' + name, 'rb').read())
        d.put('/tmp/fill.py', FILL % {'vault': VAULT_PW, 'hard': HARD, 'key': KEY})
        o = d.run("su - user -c 'python3 -I /tmp/fill.py' 2>&1 | tail -n 5", 120, show=False)
        check('a vault with two logins and a code', 'FILLED' in o, o)
        d.run('install -d -o user -g user /home/user/Downloads', show=False)
        d.put('/home/user/Downloads/hub.html', PAGE)
        d.put('/home/user/Downloads/logins.csv', 'name,url,username,password\nThird,third.example,me,third-one\n')
        # three codes in one picture, as a website would show them on a white page
        pics = [Image.open(io.BytesIO(ppm(qr.encode(t), 4))) for t in ('otpauth://totp/New%%20Place:violet?secret=%s&issuer=New%%20Place' % KEY[::-1].replace('P', 'A'), 'WIFI:T:WPA;S:Example Cafe;P:espresso1;;', 'https://example.org/menu')]
        sheet = Image.new('RGB', (sum(p.width for p in pics) + 80, max(p.height for p in pics) + 40), 'white')
        x = 20
        for p in pics:
            sheet.paste(p, (x, 20))
            x += p.width + 20
        buf = io.BytesIO()
        sheet.save(buf, 'PNG', optimize=True)
        d.put('/home/user/Downloads/codes.png', buf.getvalue())
        d.run('chown -R user:user /home/user/Downloads', show=False)
        settings()
        d.start_desktop(wait=10)
        check('the desktop is there, the vault is closed', until(lambda: state(type=False, qr=False), 20), state())

        # ---- into a terminal
        t = terminal('one', 'login at example-hub.org')
        check('a terminal that waits for a password', t)
        d.vm.key('meta_l-p')
        check('Super+P: the card is there', until(lambda: state(type=True), 8), state())
        time.sleep(1.2)
        d.shot('type-1-locked')
        d.vm.type(VAULT_PW, fast=True)
        d.vm.key('ret')
        check('... the password of the vault opens it', until(lambda: state(vault='open', logins=2), 20), state())
        time.sleep(0.8)
        d.shot('type-2-terminal')
        d.vm.key('ctrl-ret')
        a = got('one')
        check('Ctrl+Enter: the password arrives as it is, and Enter after it', a == HARD, (a, HARD, state()))
        s = until(lambda: state(type=False), 5)
        check('... the card is gone, the vault is still open', s and s['vault'] == 'open', s)
        p = d.shot('type-3-done')
        green = [i for i, v in enumerate(Image.open(p).convert('RGB').crop((0, 0, 1280, 30)).getdata()) if sum(abs(a - b) for a, b in zip(v, theme.rgb('green'))) < 40]
        xs = sorted(i % 1280 for i in green)
        check('... the bar shows a green key for that', len(green) > 8, len(green))
        # ---- into the browser
        d.user('xdg-open /home/user/Downloads/hub.html > /dev/null 2>&1 & sleep 0.2', show=False)
        z = until(lambda: titled('Sign in to Example Hub'), 60)
        check('a page with a form in the browser', z)
        time.sleep(3)
        d.shot('web-1')
        d.vm.key('meta_l-p')
        until(lambda: state(type=True), 8)
        time.sleep(1.2)
        d.shot('web-2-card')
        d.vm.key('ctrl-ret')
        w = until(lambda: titled('ONE:'), 15)
        text = base64.b64decode(re.search(r'ONE:([A-Za-z0-9+/=]*)', w['title']).group(1)).decode().split('\n') if w else ['', '', '']
        check('name, Tab, password, Enter: all fields are right', text[:2] == ['violet@example.org', HARD], (text, state()))
        time.sleep(1)
        d.vm.key('meta_l-p')
        until(lambda: state(type=True), 8)
        time.sleep(1.2)
        d.shot('web-3-code')
        d.vm.key('ctrl-ret')
        w = until(lambda: titled('TWO:'), 15)
        text = base64.b64decode(re.search(r'TWO:([A-Za-z0-9+/=]*)', w['title']).group(1)).decode().split('\n') if w else ['', '', '']
        now = int(re.search(r'\b(\d{10})\b', d.run('date +%s', show=False)).group(1))
        codes = [keep.make_code(keep.one_code('x', 'y', KEY), now - back)[0] for back in (0, 30)]
        check('the next time it offers the 2FA code, and that is right', text[2] in codes, (text[2:], codes, state()))
        # ---- what goes wrong
        t = terminal('two', 'second at example-hub.org')
        time.sleep(1)
        d.vm.key('meta_l-p')
        until(lambda: state(type=True), 8)
        d.run('pkill -f /tmp/two.sh; sleep 1; echo gone', show=False)
        d.vm.key('ret')
        s = until(lambda: (lambda s: s if s and s.get('note') else None)(state(type=True)), 12)
        check('the window is gone: nothing is typed, and the card says so', s and 'Nothing was typed' in s['note'], state())
        d.shot('type-4-gone')
        d.vm.key('esc')
        check('... Esc closes it', until(lambda: state(type=False), 5))
        # ---- no window: the clipboard
        d.vm.key('meta_l-5')
        time.sleep(1)
        d.vm.key('meta_l-p')
        until(lambda: state(type=True), 8)
        time.sleep(1)
        d.vm.type('hub', fast=True)
        time.sleep(0.6)
        d.shot('type-5-copy')
        d.vm.key('ret')
        time.sleep(1)
        o = d.user("wl-paste -n > /tmp/clip; echo; wl-paste --list-types", show=False)
        c = d.get('/tmp/clip').decode('utf-8', 'replace')
        t0 = time.time()
        check('no window in front: it copies the password, marked as one', c == HARD and 'x-kde-passwordManagerHint' in o, (c, o))
        check('... and closes by itself', until(lambda: state(type=False), 5))
        time.sleep(max(0, 31 - (time.time() - t0)))
        o = d.user('wl-paste; echo rc=$?', show=False)
        check('half a minute later it is gone from the clipboard', 'rc=1' in o and HARD not in o, o)
        # ---- the key in the bar
        if xs:
            d.vm.click_at(xs[len(xs) // 2], 11, cursor)
            check('a click on the key in the bar locks the vault', until(lambda: state(vault='locked'), 8), state())
        # ---- QR codes
        d.vm.key('meta_l-1')
        d.user('xdg-open /home/user/Downloads/codes.png > /dev/null 2>&1 & sleep 0.2', show=False)
        check('a picture with three QR codes', until(lambda: titled('codes.png'), 60))
        time.sleep(3)
        d.vm.key('meta_l-c')
        s = until(lambda: state(qr=True), 15)
        check('Super+C reads all three from the screen', s and sorted(s['found']) == ['code', 'link', 'wifi'], state())
        time.sleep(1)
        d.shot('qr-1')
        if s and s['found'][0] == 'code':
            d.vm.key('ret')
            time.sleep(1)
            d.shot('qr-2-password')
            d.vm.type(VAULT_PW, fast=True)
            d.vm.key('ret')
            check('... the first one goes into the vault, after its password', until(lambda: state(vault='open', codes=2), 20), state())
            time.sleep(1)
            d.shot('qr-3-saved')
        d.vm.key('esc')
        check('... Esc closes the card', until(lambda: state(qr=False), 5), state())
        # ---- the window
        d.user('privos-shell vault logins', show=False)
        s = until(lambda: state(window=True, page='logins', logins=2), 15)
        check('privos-shell vault: the page in the Files window', s, state())
        w = until(lambda: next((w for w in windows() if w['title'] == 'PrivOS Files'), None), 5)
        time.sleep(1)
        d.shot('page-1-logins')
        if w:
            d.vm.click_at(w['at'][0] + 420, w['at'][1] + 71, cursor)
            c = until(lambda: next((w for w in windows() if w['title'] == 'PrivOS Choose'), None), 10)
            time.sleep(1.5)
            d.shot('page-2-import')
            check('Import asks for a file with the window that apps get', c, [w['title'] for w in windows()])
        d.user('privos-shell vault codes', show=False)
        until(lambda: state(page='codes'), 5)
        time.sleep(1)
        d.shot('page-3-codes')
        # ---- nothing is left lying around
        o = d.run("sync; for w in %s %s; do grep -rlF -- \"$w\" /home/user /run/user/1000 /var/log /tmp 2>/dev/null; done | grep -v '^/tmp/\\(fill.py\\|put\\|u.sh\\|clip\\|one\\)'; journalctl -b --no-pager | grep -cF not-this-one" % (KEY, 'not-this-one'), 120, show=False)
        check('no password and no key in any file or in the journal', not re.search(r'^/(?!tmp/)', o.replace('\r', ''), re.M) and re.search(r'^0\s*$', o.replace('\r', ''), re.M), o)
        # ---- locks
        d.user('privos-shell lock', show=False)
        check('the lock screen closes the vault', until(lambda: state(vault='locked') or state(vault=''), 10), state())
        desktop(filesAutolock=1, lockedApps=['privos-files'], appLockAfter=5)
        d.run("printf '2468\\n' | su - user -c 'privos-pin set'; echo set", show=False)
        desktop(filesAutolock=1, lockedApps=['privos-files'], appLockAfter=5)
        time.sleep(2)
        d.vm.key('meta_l-p')
        time.sleep(2)
        d.shot('lock-1-pin')
        check('Files behind a PIN: the card asks for it first', js('quickshell -p /usr/share/privos/shell ipc --any-display call applock state', {}).get('asking') == 'privos-files' and state(type=False), state())
        d.vm.type('2468')
        d.vm.key('ret')
        check('... then it comes', until(lambda: state(type=True), 10), state())
        time.sleep(1)
        d.vm.type(VAULT_PW, fast=True)
        d.vm.key('ret')
        check('... (the vault is open)', until(lambda: state(vault='open'), 20), state())
        d.vm.key('esc')
        t0 = time.time()
        check('not used for a minute: it locks by itself', until(lambda: state(vault='locked') or state(vault=''), 90, 3) and time.time() - t0 > 40, (round(time.time() - t0), state()))
        o = d.run("cat /run/user/1000/quickshell/by-id/*/log.log 2>/dev/null | grep -a 'WARN\\|ERROR' | grep -v 'wl_display\\|portal' | sort | uniq -c | tail -n 12", show=False)
        check('the shell had nothing to complain about', not re.search(r'(Vault|TypeCard|QrCard|Files|Portal)\w*\.qml', o), o)
    finally:
        d.close()


if __name__ == '__main__':
    if '--host' in sys.argv:
        host()
    elif len(sys.argv) == 3 and os.path.exists(sys.argv[1]):
        vm(sys.argv[1], sys.argv[2])
    else:
        sys.exit(__doc__)
    print('keeptest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED:' % len(bad)))
    for b in bad:
        print('   ', b)
    sys.exit(min(len(bad), 100))
