#!/usr/bin/env python3
"""chiptest.py - the chip of the computer (TPM 2.0) as a key of the encrypted disk (branding/src/privos-tpm.c; docs/INSTALL.md, "The chip of the computer").

    python3 -I tools/chiptest.py                      on this computer, with a chip made of software and files instead of disks. The chip of this computer is never asked.
                                                      Needs swtpm (SWTPM=/path/to/swtpm if it is not installed), the headers of tpm2-tss, and what keysticktest.py needs
    python3 -u -I tools/chiptest.py IMAGE OUTDIR [--update IMAGE2]
                                                      in a VM with a chip and a UEFI that checks signatures: PrivOS is installed on an encrypted disk, the settings set the
                                                      chip up, and then everything changes that can change: the passphrase, Secure Boot, the chip, the computer. About 20 minutes.
                                                      IMAGE2: a newer image, for an update. Without it, IMAGE is the newer one, and an older copy of it is installed"""
import base64
import hashlib
import json
import os
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, LFS + '/branding/keystick')
RESULTS = []


def check(name, ok, more=''):
    RESULTS.append((name, bool(ok)))
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', name, '' if ok else '   [%s]' % str(more)[:1200]), flush=True)
    return bool(ok)


# ==================================================================================================== a chip made of software
def swtpm():
    """-> (the program, its environment), or None"""
    p = os.environ.get('SWTPM') or shutil.which('swtpm')
    if not p or not os.path.exists(p):
        return None
    lib = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(p))), 'lib')
    return p, dict(os.environ, LD_LIBRARY_PATH=lib) if not p.startswith('/usr/bin') else dict(os.environ)


class Chip:
    """swtpm, and somebody in between who writes down what goes over the wires (`wire`), or changes it (`meddle`)"""

    def __init__(self, folder):
        self.dir, self.p, self.wire, self.meddle, self.doors = folder, None, [], None, []
        os.makedirs(folder + '/state', exist_ok=True)
        for end in ('', '.ctrl'):
            door = socket.socket(socket.AF_UNIX)
            door.bind(folder + '/wire' + end)
            door.listen(4)
            self.doors.append(door)
            threading.Thread(target=self._door, args=(door, folder + '/chip' + end, not end), daemon=True).start()

    address = property(lambda self: 'swtpm:path=%s/wire' % self.dir)

    def _door(self, door, real, listen):
        while True:
            try:
                c = door.accept()[0]
            except OSError:
                return
            threading.Thread(target=self._between, args=(c, real, listen), daemon=True).start()

    def _between(self, c, real, listen):
        s = socket.socket(socket.AF_UNIX)
        try:
            s.connect(real)
            while True:
                for a in select.select([c, s], [], [], 30)[0]:
                    data = a.recv(65536)
                    if not data:
                        return
                    if listen:
                        self.wire.append((a is s, data))
                        if self.meddle:
                            data = self.meddle(a is s, data)
                    (c if a is s else s).sendall(data)
        except OSError:
            pass
        finally:
            c.close()
            s.close()

    def on(self, *measured):
        """switched on: the UEFI writes this into register 7"""
        self.off()
        tool, env = swtpm()
        self.p = subprocess.Popen([tool, 'socket', '--tpm2', '--tpmstate', 'dir=%s/state' % self.dir, '--server', 'type=unixio,path=%s/chip' % self.dir, '--ctrl', 'type=unixio,path=%s/chip.ctrl' % self.dir,
                                   '--flags', 'not-need-init,startup-clear'], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 5
        while time.time() < end and not (os.path.exists(self.dir + '/chip') and os.path.exists(self.dir + '/chip.ctrl')):
            time.sleep(0.02)
        for m in measured:
            self.measure(m)
        return self

    def off(self):
        if self.p:
            self.p.terminate()
            self.p.wait()
            self.p = None
        for n in ('chip', 'chip.ctrl'):
            if os.path.exists(self.dir + '/' + n):
                os.unlink(self.dir + '/' + n)

    def gone(self):
        self.off()
        for d in self.doors:
            d.close()

    def say(self, code, handle, more=b''):
        """a command with an empty password -> what the chip answers: 0 is yes"""
        body = struct.pack('>I', handle) + struct.pack('>IIHBH', 9, 0x40000009, 0, 0, 0) + more
        c = socket.socket(socket.AF_UNIX)
        for _ in range(100):
            try:
                c.connect(self.dir + '/chip')
                break
            except OSError:
                time.sleep(0.02)
        c.sendall(struct.pack('>HII', 0x8002, 10 + len(body), code) + body)
        r = c.recv(4096)
        c.close()
        return struct.unpack('>I', r[6:10])[0]

    def measure(self, what):
        assert self.say(0x182, 7, struct.pack('>IH', 1, 0xb) + hashlib.sha256(what).digest()) == 0          # TPM2_PCR_Extend

    def clear(self):
        assert self.say(0x126, 0x4000000a) == 0                                                                    # TPM2_Clear, as the UEFI does it


# what a chip looks like after Windows: its owner has a password that nobody knows, and there is a key at a fixed place
OWNER = r'''#include <string.h>
#include <tss2/tss2_esys.h>
#include <tss2/tss2_tctildr.h>
int main(int argc, char **argv)
{
    TSS2_TCTI_CONTEXT *way = 0; ESYS_CONTEXT *e; ESYS_TR key, there; (void)argc;
    TPM2B_PUBLIC *pub; TPM2B_CREATION_DATA *data; TPM2B_DIGEST *hash; TPMT_TK_CREATION *ticket;
    TPM2B_SENSITIVE_CREATE nothing = { 0 }; TPM2B_DATA outside = { 0 }; TPML_PCR_SELECTION none = { 0 }; TPM2B_AUTH pw = { .size = 7, .buffer = "nobody" };
    TPM2B_PUBLIC rsa = { .publicArea = { .type = TPM2_ALG_RSA, .nameAlg = TPM2_ALG_SHA256, .objectAttributes = 0x30472,
        .parameters.rsaDetail = { .symmetric = { .algorithm = TPM2_ALG_AES, .keyBits.aes = 128, .mode.aes = TPM2_ALG_CFB }, .scheme.scheme = TPM2_ALG_NULL, .keyBits = 2048 } } };
    return Tss2_TctiLdr_Initialize(argv[1], &way) || Esys_Initialize(&e, way, 0) ||
        (argc == 2 && (Esys_CreatePrimary(e, ESYS_TR_RH_OWNER, ESYS_TR_PASSWORD, ESYS_TR_NONE, ESYS_TR_NONE, &nothing, &rsa, &outside, &none, &key, &pub, &data, &hash, &ticket) ||
        Esys_EvictControl(e, ESYS_TR_RH_OWNER, key, ESYS_TR_PASSWORD, ESYS_TR_NONE, ESYS_TR_NONE, 0x81000001, &there) || Esys_FlushContext(e, key))) ||
        Esys_HierarchyChangeAuth(e, ESYS_TR_RH_OWNER, ESYS_TR_PASSWORD, ESYS_TR_NONE, ESYS_TR_NONE, &pw);
}
'''


# ==================================================================================================== on this computer
ON, OFF = (b'Secure Boot: on', b'the key of this computer'), (b'Secure Boot: off',)
PHRASE = 'Käse-Zahl 7 ß'


def host():
    if not swtpm():
        print('no swtpm here: nothing is tested (SWTPM=/path/to/swtpm)')
        return
    if not os.path.exists('/usr/include/tss2/tss2_esys.h') or not shutil.which('cc'):
        print('no headers of tpm2-tss, or no C compiler: nothing is tested')
        return
    import keysticktest as KT
    import stick as S
    w = KT.World()
    try:
        for f, tool, libs in (('privos-tpm.c', 'privos-tpm', '-ltss2-esys -ltss2-mu -ltss2-rc -ltss2-tctildr -lcrypto'), ('privos-unlock.c', 'privos-unlock', '-lcryptsetup -ljson-c -lcrypto')):
            r = subprocess.run(['cc', '-std=gnu11', '-O2', '-Wall', '-Wextra', '-Werror', '-DTEST_CHIP', '%s/branding/src/%s' % (LFS, f), '-o', '%s/%s' % (w.root, tool), *libs.split()], capture_output=True, text=True)
            if not check('%s is built' % tool, r.returncode == 0, r.stderr):
                return
        os.environ['PATH'] = w.root + ':' + os.environ['PATH']
        chip = Chip(w.root + '/tpm')
        os.environ['PRIVOS_CHIP'] = chip.address
        w.kernel(S)
        program(w, chip)
        settings(KT, S, w, chip)
        question(KT, S, w, chip)
        chip.gone()
    finally:
        shutil.rmtree(w.root, ignore_errors=True)


def tpm(*args, typed=b'', where=None):
    r = subprocess.run(['privos-tpm', *args], input=typed, capture_output=True, env=dict(os.environ, **({'PRIVOS_CHIP': where} if where else {})))
    return r.returncode, r.stdout, r.stderr.decode()


def program(w, chip):
    pw = PHRASE.encode()
    r = tpm('state'), tpm('make', typed=pw)
    check('no chip: it says so', r[0][:2] == (2, b'none\n') and r[1][:2] == (2, b''), r)
    chip.on()
    r = tpm('state'), tpm('make', typed=pw)
    check('a chip that learns nothing about the start (an old BIOS): no key is made', r[0][0] == 7 and r[0][1].endswith(b' blind\n') and r[1][:2] == (7, b''), r)
    chip.on(*ON)
    r = tpm('state')
    check('a chip that can be used', r[0] == 0 and r[1].endswith(b' ready\n'), r)
    del chip.wire[:]
    r = tpm('make', typed=pw)
    if not check('it makes a key', r[0] == 0 and re.fullmatch(rb'[A-Za-z0-9+/]{300,700}=* [0-9a-f]{128}\n', r[1]), r):
        return
    blob, secret = r[1].decode().split()
    key, raw = bytes.fromhex(secret), base64.b64decode(blob)
    r = tpm('make', typed=pw)[1].decode().split()
    check('... another one each time', r[1] != secret and r[0] != blob)
    check('it would open it, and does: the same 64 bytes', tpm('check', blob)[:2] == (0, b'') and tpm('open', blob, typed=pw)[:2] == (0, key))
    wrong = tpm('open', blob, typed=b'something else')
    auth = hashlib.scrypt(pw, salt=raw[5:21], n=1 << 17, r=8, p=1, maxmem=1 << 28, dklen=32)
    said = b''.join(d for _chip, d in chip.wire)
    check('a wrong passphrase: nothing comes out', wrong[:2] == (4, b''), wrong)
    check('what is kept on the disk has neither the key nor the passphrase in it', key[:16] not in raw and pw not in raw and auth not in raw)
    check('... and who listens on the wires between the computer and the chip hears neither of them', len(said) > 2000 and not any(x in said for x in (key[:16], key[-16:], auth, pw)), len(said))

    def twisted(back, data):                                                             # one bit of every longer answer
        return data[:40] + bytes([data[40] ^ 1]) + data[41:] if back and len(data) > 90 else data
    chip.meddle = twisted
    r = tpm('open', blob, typed=pw)
    chip.meddle = None
    check('... who changes something there gets nothing out, either', r[0] not in (0, 4, 5) and r[1] == b'', r)

    chip.on(*OFF)
    r = tpm('check', blob), tpm('open', blob, typed=pw)
    check('the computer starts differently (Secure Boot is off): the chip keeps the key, also from who knows the passphrase', [x[:2] for x in r] == [(3, b'')] * 2, r)
    chip.on(*ON)
    check('... as before again: it opens', tpm('check', blob)[0] == 0 and tpm('open', blob, typed=pw)[1] == key)
    chip.measure(b'another system was started')
    check('... a system that was started with somebody else\'s signature gets nothing', tpm('open', blob, typed=pw)[:2] == (3, b''))
    chip.on(*ON)
    other = Chip(w.root + '/tpm2')
    other.on(*ON)
    r = tpm('check', blob, where=other.address), tpm('open', blob, typed=pw, where=other.address)
    check('the disk in another computer: its chip does not have the key', [x[:2] for x in r] == [(6, b'')] * 2, r)

    tool = w.root + '/owner'
    with open(tool + '.c', 'w') as f:
        f.write(OWNER)
    r = subprocess.run(['cc', '-w', tool + '.c', '-o', tool, '-ltss2-esys', '-ltss2-tctildr'], capture_output=True, text=True)
    r = subprocess.run([tool, other.address], capture_output=True, text=True) if not r.returncode else r
    b2 = tpm('make', typed=pw, where=other.address)
    ok = check('a chip that Windows has set up (its owner has a password): the key that is there is used', r.returncode == 0 and b2[0] == 0, (r, b2))
    if ok:
        x, y = b2[1].decode().split()
        other.on(*ON)
        r = tpm('check', x, where=other.address), tpm('open', x, typed=pw, where=other.address), tpm('open', x, typed=b'nope', where=other.address)
        check('... it opens after the next start, too', r[0][0] == 0 and r[1][1].hex() == y and r[2][0] == 4 and base64.b64decode(x)[1:5] == b'\x81\0\0\1', r)
    other.gone()
    third = Chip(w.root + '/tpm3')
    third.on(*ON)
    subprocess.run([tool, third.address, 'no key'], capture_output=True)
    r = tpm('make', typed=pw, where=third.address)
    check('... without such a key it says that it cannot', r[0] == 1 and 'gives no key' in r[2] and not r[1], r)
    third.gone()

    codes = set()
    for i in range(0, len(raw), 9):
        r = tpm('check', base64.b64encode(raw[:i] + bytes([raw[i] ^ 0x10]) + raw[i + 1:]).decode())
        codes.add(r[0])
    for junk in ('', 'x', '====', 'AAAA', blob[:-8], blob[:200], blob + 'AAAA' * 2000, 'Käse'):
        codes.add(tpm('check', junk)[0])
    # (salt and passphrase belong together: a changed salt is only noticed when it is opened)
    check('a blob that somebody has changed: no crash', codes <= {0, 1, 3, 6} and 1 in codes and 6 in codes, codes)
    r = [tpm('make', typed=b'')[0], tpm('make', typed=b'x' * 1025)[0], tpm('make', typed=b'x' * 1024)[0], tpm()[0], tpm('open')[0], tpm('open', blob, typed=b'')[0]]
    check('nothing typed, or too much: a word about it', r == [1, 1, 0, 64, 64, 1], r)

    chip.on(*ON)
    n = 1
    while n < 60 and tpm('open', blob, typed=b'try %d' % n)[0] == 4:
        n += 1
    r = tpm('open', blob, typed=pw), tpm('check', blob), tpm('state')
    check('too many wrong ones (%d here): the chip takes a break, also for the right one' % n, [x[0] for x in r] == [5, 5, 5] and r[2][1].endswith(b' locked\n') and not r[0][1], r)
    chip.on(*ON)
    check('... switching off and on does not help', tpm('check', blob)[0] == 5)
    chip.clear()
    r = tpm('check', blob), tpm('state')
    check('the chip is cleared in the UEFI: the key is gone for good, the chip can be used again', r[0][0] == 6 and r[1][0] == 0, r)


def settings(KT, S, w, chip):
    """the root side of the settings, with a real encrypted disk (a file) and the chip"""
    chip.on(*ON)
    disk = w.disk('nvme0n1p3', 24)
    w.unplug('nvme0n1p3')
    S.format_disk(disk, 'phrase', b'from the start')
    number = S.header(disk)['uuid']
    K = w.helper(S, disk, number)
    me = K.Session()

    def ask(do, **kw):
        return me.answer({'do': do} | kw)

    def ways(r):
        return {x['kind']: x.get('works') for x in r.get('ways', [])}
    r = ask('state')
    check('settings: there is a chip, the disk opens with a passphrase', r.get('chip') == 'ok' and ways(r) == {'phrase': 'ok'}, r)
    r = ask('chip', new='a new passphrase', have='from the start')
    check('nothing without root\'s password', r.get('error') == 'bad-password', r)
    r = ask('chip', new='a new passphrase', have='from the start', password='right')
    check('... nothing without an emergency code', r.get('error') == 'code' and ways(ask('state')) == {'phrase': 'ok'}, r)
    code = ask('code').get('code')
    ask('code-keep', have='from the start')
    r = [ask('chip', new=x, have=y).get('error') for x, y in (('short', 'from the start'), (None, 'from the start'), ('a new passphrase', ''), ('a new passphrase', 'not this'))]
    check('... not with a short passphrase, and not without something that opens the disk now', r == ['short', 'short', 'need', 'have'], r)
    r = ask('chip', new=PHRASE, have='from the start')
    check('the chip is set up', r.get('ok') and ways(r) == {'chip': 'ok', 'code': 'ok'}, r)
    check('... the passphrases open nothing without it', S.opens(disk, PHRASE.encode()) is None and S.opens(disk, b'from the start') is None and S.opens(disk, code.encode()) is not None)
    h = S.header(disk)
    t = json.dumps(h)
    slot = next(n for n, k in h['slots'].items() if k == 'chip')
    check('... the header of the disk has what the chip needs, and nothing else', list(h['blobs']) == [slot] and h['blobs'][slot] and PHRASE not in t and set(h['tokens'][max(h['tokens'])]) == {'type', 'keyslots', 'kind', 'blob'}, t)
    dump = json.loads(subprocess.run(['cryptsetup', 'luksDump', '--dump-json-metadata', disk], capture_output=True, text=True).stdout)
    check('... behind the chip the passphrase is slow to try, as ever', dump['keyslots'][str(slot)]['kdf']['type'] == 'argon2id')
    r = ask('chip', new='the next passphrase', have=PHRASE)
    now = S.header(disk)
    check('a new passphrase, with the old one: the old key is gone', r.get('ok') and ways(r) == {'chip': 'ok', 'code': 'ok'} and len(now['slots']) == 2 and now['blobs'] != h['blobs'] and
          tpm('open', h['blobs'][slot], typed=PHRASE.encode())[0] == 0 and S.opens(disk, tpm('open', h['blobs'][slot], typed=PHRASE.encode())[1] + PHRASE.encode()) is None, r)
    blob = now['blobs'][next(n for n, k in now['slots'].items() if k == 'chip')]

    chip.on(*OFF)
    r = ask('state')
    check('Secure Boot was switched off: the settings say that the chip does not open the disk any more', r['chip'] == 'ok' and ways(r) == {'chip': 'changed', 'code': 'ok'}, r)
    check('... its passphrase changes nothing now, the code does', ask('chip', new='and once more', have='the next passphrase').get('error') == 'have' and ways(ask('chip', new='and once more', have=code)) == {'chip': 'ok', 'code': 'ok'})
    chip.off()
    r = ask('state')
    check('the chip is switched off in the UEFI', r['chip'] == 'none' and ways(r) == {'chip': 'none', 'code': 'ok'}, r)
    check('... a key for it cannot be made then, and nothing is lost', ask('chip', new='and once more', have=code).get('error') == 'chip-none' and ways(ask('state')) == {'chip': 'none', 'code': 'ok'})
    chip.on(*OFF)
    n = 0
    while n < 60 and ask('state')['ways'][0]['works'] != 'locked' and ask('state')['ways'][-1]['works'] != 'locked':
        ask('code-keep') if n else ask('code')
        r = ask('code-keep', have='wrong %d' % n)
        n += 1
    r = ask('state')
    check('wrong passphrases in the settings count, too: the chip takes a break', r['chip'] == 'locked' and ways(r)['chip'] == 'locked', (n, r))
    check('... nothing new is made then', ask('chip', new='and once more', have=code).get('error') == 'chip-locked' and len(ways(ask('state'))) == 2)
    chip.clear()
    r = ask('state')
    check('the chip was cleared: the key is gone', r['chip'] == 'ok' and ways(r) == {'chip': 'other', 'code': 'ok'}, r)
    r = ask('chip', new='and once more', have=code)
    check('... renewed with the emergency code', r.get('ok') and ways(r) == {'chip': 'ok', 'code': 'ok'}, r)
    n = next(x['slot'] for x in r['ways'] if x['kind'] == 'chip')
    r = ask('phrase', new='alone again', slot=n, have='and once more')
    check('without the chip again: a passphrase alone', r.get('ok') and ways(r) == {'phrase': 'ok', 'code': 'ok'} and S.opens(disk, b'alone again') is not None, r)
    r = ask('chip', new='alone again', have='alone again')
    n = next(x['slot'] for x in r['ways'] if x['kind'] == 'chip')
    real, S._chip = S._chip, lambda *a, **k: ('ok', b'AAAA ' + b'00' * 64) if a[0] == 'make' else ('ok', b'\1' * 64) if a[0] == 'open' else real(*a, **k)
    r = ask('chip', new='and once more', have=code)
    S._chip = real
    check('a chip that gives back something else is noticed before anything changes', r.get('error') == 'chip-failed' and ways(ask('state')) == {'chip': 'ok', 'code': 'ok'}, r)
    r = ask('remove', slot=n, have=code)
    check('the chip can go: only the code is left', r.get('ok') and ways(r) == {'code': 'ok'}, r)
    assert blob


def question(KT, S, w, chip):
    """privos-unlock"""
    tool = w.root + '/privos-unlock'
    chip.clear()
    chip.on(*ON)
    code, key = S.new_code(), os.urandom(64)
    disk = w.disk('nvme0n1p5', 24)
    w.unplug('nvme0n1p5')
    S.format_disk(disk, 'code', code.encode())

    def seal(phrase=PHRASE):
        blob, k = S.chip_make(phrase)
        return S.add(disk, code.encode(), 'chip', S.secret('chip', k, phrase), blob=blob)
    slot = seal()

    def start(*opts, **kw):
        return KT.Start(tool, w, disk, *opts, **kw)
    s = start()
    check('at the start: the question for the passphrase, no word about the chip', s.wait('Passphrase of the disk:\n.*or the emergency code') and 'chip' not in s.screen.text, s.screen.text)
    s.type('something else')
    check('... a wrong one', s.wait('That does not open the disk') and 'Passphrase of the disk:' in s.screen.text, s.screen.text)
    s.type(PHRASE)
    check('... the right one: the chip gives out its part, the disk opens', s.end() == 'chip %d' % slot, s.screen.text)
    s.stop()
    s = start()
    s.wait('Passphrase of the disk')
    s.type(code.replace('-', ' ').upper())
    check('... the code works there, too', s.end() == 'code 0', s.screen.text)
    s.stop()

    chip.off()
    s = start()
    check('the driver of the chip is slow: the question is there at once', s.wait('Passphrase of the disk:', 2) and 'answer' not in s.screen.text, s.screen.text)
    s.type(PHRASE)
    s.wait('One moment', 2)
    time.sleep(1)
    chip.on(*ON)
    check('... the answer waits for it', s.end() == 'chip %d' % slot, s.screen.text)
    s.stop()

    chip.off()
    s = start('--lang', 'de')
    s.wait('Passphrase der Festplatte:')
    s.type('Käse-Z', False)
    ok = s.wait(r'\*{6}')
    check('no chip at all: after 10 seconds it says so, and wants the code', ok and s.wait('Der Chip dieses Computers antwortet nicht', 14) and 'Tippe den Notfall-Code:' in s.screen.text and '____-____-____-____-____-____' in s.screen.text and
          'Danach in den Einstellungen' in s.screen.text, s.screen.text)
    check('... what was typed of the passphrase until then is not shown', b'se-Z' not in s.screen.raw)
    s.type(code[:-1] + ('b' if code[-1] != 'b' else 'c'))
    check('... a wrong code is called wrong', s.wait('Damit geht die Festplatte nicht auf'), s.screen.text)
    s.type(code)
    check('... the right one', s.end() == 'code 0', s.screen.text)
    s.stop()

    chip.on(*OFF)
    s = start()
    check('the computer starts differently: it says so at once, and wants the code', s.wait('This computer starts differently than when its chip was set up', 5) and 'Type the emergency code:' in s.screen.text, s.screen.text)
    s.type(PHRASE)
    check('... the passphrase opens nothing', s.wait('That does not open the disk'), s.screen.text)
    s.type(code)
    check('... the code does', s.end() == 'code 0', s.screen.text)
    s.stop()

    other = Chip(w.root + '/tpm4')
    other.on(*ON)
    os.environ['PRIVOS_CHIP'] = other.address
    s = start()
    check('another chip, or a cleared one', s.wait('This is another chip, or it was cleared', 5) and 'Type the emergency code:' in s.screen.text, s.screen.text)
    s.type(code)
    check('... the code opens the disk in every computer', s.end() == 'code 0', s.screen.text)
    s.stop()
    os.environ['PRIVOS_CHIP'] = chip.address
    other.gone()

    # with a stick, and with a passphrase that somebody has added
    chip.on(*ON)
    a = w.disk('sda', table='label: dos\nstart=1MiB, type=c\n')
    number = S.header(disk)['uuid']
    one = S.add(disk, code.encode(), 'stick', key)
    S.write_key(a, 'stick', number, key)
    s = start()
    check('a stick opens the disk without the chip', s.end() == 'stick %d' % one, s.screen.text)
    s.stop()
    w.unplug('sda')
    s = start()
    check('no stick: the passphrase and the chip do it, too', s.wait('Passphrase of the disk:\n.*Plug in the key stick'), s.screen.text)
    s.type(PHRASE)
    check('... open', s.end() == 'chip %d' % slot, s.screen.text)
    s.stop()
    chip.on(*OFF)
    s = start()
    check('... the chip does not help any more: stick or code', s.wait('This computer starts differently') and s.wait('Plug in the key stick', 9) and 'This computer starts differently' in s.screen.text and
          '____-____' in s.screen.text, s.screen.text)
    w.plug('sda')
    check('... the stick', s.end() == 'stick %d' % one, s.screen.text)
    s.stop()
    w.unplug('sda')
    S.remove(disk, one)

    chip.on(*ON)
    n = S.add(disk, code.encode(), 'phrase', b'the old way')
    how = []
    for _ in range(5):
        s = start()
        s.wait('Passphrase of the disk')
        s.type('the old way')
        how.append(s.end())
        s.stop()
    check('a passphrase next to the chip: it is tried first, so it does not count as a wrong one at the chip', how == ['phrase %d' % n] * 5 and tpm('state')[0] == 0, (how, tpm('state')))
    S.remove(disk, n)
    n = 0
    while tpm('state')[0] == 0 and n < 60:
        tpm('open', S.header(disk)['blobs'][slot], typed=b'x%d' % n)
        n += 1
    s = start()
    check('too many wrong ones: it says that the chip takes a break', s.wait('the chip takes a break', 5) and 'Passphrase of the disk:' in s.screen.text, s.screen.text)
    s.type(PHRASE)
    check('... the right passphrase has to wait, too', s.wait('One moment') and s.wait('the chip takes a break', 5), s.screen.text)
    s.type(code)
    check('... the code does not', s.end() == 'code 0', s.screen.text)
    s.stop()

    chip.clear()
    chip.on(*ON)
    S.remove(disk, slot)
    slot = seal('zwei')
    S._run('cryptsetup', 'token', 'import', disk, input=json.dumps({'type': 'privos-key', 'keyslots': ['31', '-1', 'x'], 'kind': 'chip', 'blob': 7}).encode(), check=False)
    s = start()
    s.wait('Passphrase of the disk')
    s.type('zwei')
    check('nonsense in the header does not get in the way', s.end() == 'chip %d' % slot, s.screen.text)
    s.stop()
    os.rename(w.root + '/privos-tpm', w.root + '/away')
    s = start()
    s.wait('Passphrase of the disk')
    s.type('zwei')
    r = s.wait('does not answer', 14)
    s.type(code)
    check('the program for the chip is missing: the code opens the disk', r and s.end() == 'code 0', s.screen.text)
    s.stop()
    os.rename(w.root + '/away', w.root + '/privos-tpm')


# ==================================================================================================== in a VM
def in_vm(a):
    from installedpc import ASK, OPENED, PW, WRONG, Pc, two_versions
    if not swtpm():
        print('no swtpm here: nothing is tested (SWTPM=/path/to/swtpm)')
        return
    image, newer, out = two_versions(a)
    pc, d = Pc(image, out, tpm=True), None
    phrase = 'Kaese-Zahl 7 of the chip'

    def ways(r):
        return {x['kind']: x.get('works') for x in r.get('ways', [])}

    def state(d):
        return pc.ask(d, 'keystick', {'do': 'state'})[0]

    def answers(d, text, want, wait=60):
        d.vm.buf = ''
        time.sleep(0.5)
        d.vm.send(text + '\r')
        return d.vm.expect(want, wait)

    def with_code(name, key, c, sign, **kw):
        """the chip does not open it: it says why, the code does"""
        d = c.start(key, **kw)
        try:
            ok = d.vm.expect(sign, 200) and d.vm.expect('Type the emergency code', 5)
            d.shot('question')
            check(name, ok, d.vm.clean()[-600:])
            ok = answers(d, code, OPENED) and c.in_(d)
            check('... the emergency code opens it', ok, d.vm.clean()[-600:])
            return d if ok else None
        except Exception:
            d.close()
            raise
    try:
        if not check('PrivOS is installed on an encrypted disk of a computer with a chip', pc.install(), pc.problem):
            return
        # ---- set up
        d = pc.start('1-setup')
        if not check('it starts with the passphrase', pc.up(d), d.vm.clean()[-900:]):
            return
        t = d.run('ls -l /dev/tpm*; privos-tpm state; su user -c "privos-tpm state; cat /dev/tpmrm0; ls /run/privos"; lsmod | grep -o "^tpm[a-z_]*" | tr "\\n" " "')
        check('the chip is there, for root only', re.search(r'crw-------.*root +root.*tpmrm0', t) and ' ready' in t and 'none' not in t.split(' ready')[0] and re.search(r'cat: .*tpmrm0.*(denied|erlaubt)', t), t)
        r = pc.ask(d, 'keystick', {'do': 'state'}, {'do': 'chip', 'new': phrase, 'have': pc.PHRASE}, {'do': 'chip', 'new': phrase, 'have': pc.PHRASE, 'password': PW})
        check('the settings: a chip, a passphrase; without an emergency code nothing is set up', r[0].get('chip') == 'ok' and ways(r[0]) == {'phrase': 'ok'} and [x.get('error') for x in r[1:]] == ['bad-password', 'code'], r)
        made = d.run("""su user -c "python3 -I - <<'EOT'
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(200); s.connect('/run/privos/keystick.sock'); f = s.makefile('rwb')
def ask(**o):
    f.write(json.dumps(o).encode() + b'\\n'); f.flush(); return json.loads(f.readline())
code = ask(do='code', password='%s')['code']
r = ask(do='code-keep', have='%s')
print('CODE', code, r.get('ok'))
r = ask(do='chip', new='%s', have='%s')
print('MADE', r.get('ok'), r.get('error'), sorted((x['kind'], x['works']) for x in r.get('ways', [])))
EOT" """ % (PW, pc.PHRASE, phrase, pc.PHRASE), 240)
        m = re.search(r'CODE ([a-z0-9-]{29}) True', made)
        code = m[1] if m else ''
        if not check('an emergency code, then the chip: the passphrase alone opens the disk no longer', code and "MADE True None [('chip', 'ok'), ('code', 'ok')]" in made, (made, d.run('journalctl -b -q -o cat -u "privos-keystick@*" | tail -5'))):
            return
        d.run('sync')
        d.close()

        # ---- used
        d = pc.start('2-chip')
        ok = d.vm.expect(ASK, 200)
        early = d.vm.clean()
        check('the next start asks for the passphrase, as ever', ok and 'chip' not in early.lower().split('privos')[-1], early[-500:])
        check('... the one from before does not open it any more', answers(d, pc.PHRASE, WRONG), d.vm.clean()[-500:])
        check('... the new one does, with the chip', answers(d, phrase, OPENED) and pc.in_(d), d.vm.clean()[-600:])
        r = state(d)
        t = d.run('systemctl --failed --no-legend --plain; dmesg | grep -i tpm | tail -5')
        check('... no unit has failed, the settings say that it works', '.service' not in t and ways(r) == {'chip': 'ok', 'code': 'ok'}, (t, r))
        d.close()

        # ---- the disk alone, another chip
        c = pc.copy('stolen')
        shutil.rmtree(c.tpm)
        d = with_code('the disk in another computer with a chip: it is not the one', 'x-stolen', c, 'This is another chip, or it was cleared')
        if d:
            r = state(d)
            check('... the settings say so, too', ways(r) == {'chip': 'other', 'code': 'ok'}, r)
            d.close()
        os.unlink(c.disk)
        c = pc.copy('nochip')
        d = with_code('... in one without a chip', 'x-nochip', c, 'The chip of this computer does not answer', tpm=None)
        if d:
            r = state(d)
            check('... there is none, say the settings', r.get('chip') == 'none' and ways(r) == {'chip': 'none', 'code': 'ok'}, r)
            d.close()
        os.unlink(c.disk)

        # ---- too many
        c = pc.copy('guess')
        d = c.start('x-guess')
        d.vm.expect(ASK, 200)
        n = 0
        while n < 40 and answers(d, 'guess %d' % n, WRONG + '|the chip takes a break') and 'takes a break' not in d.vm.clean():
            n += 1
        check('somebody tries passphrases: after %d the chip takes a break' % n, 'takes a break' in d.vm.clean(), d.vm.clean()[-500:])
        check('... the right one does not help now', answers(d, phrase, 'takes a break'), d.vm.clean()[-500:])
        check('... the code does', answers(d, code, OPENED) and c.in_(d), d.vm.clean()[-500:])
        r = state(d)
        check('... the settings say why', ways(r) == {'chip': 'locked', 'code': 'ok'} and r.get('chip') == 'locked', r)
        d.close()
        os.unlink(c.disk)

        # ---- Secure Boot
        d = pc.start('3-secureboot')
        pc.up(d, phrase)
        r = pc.ask(d, 'secureboot', {'do': 'on', 'password': PW})[0]
        check('Secure Boot is turned on', r.get('ok') and r.get('fresh'), r)
        d.run('sync')
        d.close()
        d = with_code('the next start: the chip notices it', '4-changed', pc, 'This computer starts differently than when its chip was set up')
        if not d:
            return
        r = pc.ask(d, 'keystick', {'do': 'state'}, {'do': 'chip', 'new': phrase, 'have': code, 'password': PW})
        check('... the settings know why, and renew the key', ways(r[0]) == {'chip': 'changed', 'code': 'ok'} and r[1].get('ok') and ways(r[1]) == {'chip': 'ok', 'code': 'ok'}, r)
        empty = '/sys/firmware/efi/efivars/MemoryOverwriteRequestControl-e20939be-32d4-41be-a150-897f85d49829'
        zero = d.run("chattr -i %s; printf '\\007\\0\\0\\0\\0' > %s; od -An -tu1 %s; sync" % (empty, empty, empty))
        d.close()
        d = pc.start('5-both')
        ok = pc.up(d, phrase)
        t = d.run('privos-secureboot') if ok else d.vm.clean()[-700:]
        check('Secure Boot and the chip together', ok and 'Secure Boot is on, with the keys of this computer' in t, t)
        t = d.run('od -An -tu1 ' + empty) if ok else ''
        check('... the kernel runs through its own start program (EFI stub) here, too: it has asked the UEFI to empty the memory after a reset', re.search(r'7 +0 +0 +0 +0\b', zero) and re.search(r'7 +0 +0 +0 +1\b', t), (zero, t))
        d.close()
        c = pc.copy('off')
        os.unlink(c.vars)
        d = with_code('Secure Boot is switched off in the UEFI, by whoever is there: the chip keeps its key', 'x-off', c, 'This computer starts differently than when its chip was set up')
        if d:
            d.close()
        os.unlink(c.disk)

        # ---- an update
        d = pc.start('6-update', extra=['-drive', 'file=%s,if=none,id=u0,format=raw,readonly=on' % newer, '-device', 'virtio-blk-pci,drive=u0,serial=newer'])
        pc.up(d, phrase)
        was = d.run('cat /usr/share/privos/build-epoch', show=False).strip()
        d.run('privos-update install /dev/disk/by-id/virtio-newer --unchecked 2>&1 | tail -n 4; sync', 900)
        d.close()
        d = pc.start('7-update')
        ok = pc.up(d, phrase)
        now = d.run('cat /usr/share/privos/build-epoch', show=False).strip() if ok else ''
        check('an update brings another kernel and another initramfs: the chip still opens the disk', ok and now.isdigit() and int(now) > int(was), (was, now, d.vm.clean()[-500:]))
        d.close()

        # ---- without it again
        d = pc.start('8-away')
        pc.up(d, phrase)
        slot = next((x['slot'] for x in state(d).get('ways', []) if x['kind'] == 'chip'), None)
        r = pc.ask(d, 'keystick', {'do': 'phrase', 'new': pc.PHRASE, 'slot': slot, 'have': phrase, 'password': PW})[0]
        check('the chip is taken away again, with its own passphrase', r.get('ok') and ways(r) == {'phrase': 'ok', 'code': 'ok'}, r)
        d.run('sync')
        d.close()
        d = pc.start('9-phrase', tpm=None)
        check('... a passphrase alone opens the disk, with or without a chip', pc.up(d), d.vm.clean()[-600:])
        d.close()
        d = None
    finally:
        if d:
            d.close()
        pc.gone()


if __name__ == '__main__':
    args = sys.argv[1:]
    if args and args[0] in ('-h', '--help'):
        print(__doc__)
        sys.exit(0)
    t0 = time.time()
    in_vm(args) if len(args) >= 2 else host()
    bad = [n for n, ok in RESULTS if not ok]
    print('chiptest: %d checks, %d problem(s), %d s' % (len(RESULTS), len(bad), time.time() - t0))
    for n in bad:
        print('  - ' + n)
    sys.exit(1 if bad else 0)
