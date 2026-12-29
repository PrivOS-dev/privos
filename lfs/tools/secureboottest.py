#!/usr/bin/env python3
"""Secure Boot with the keys of this computer (branding/secureboot; docs/INSTALL.md, "Secure Boot").

    python3 -I tools/secureboottest.py                    on this computer: the real library against a made-up UEFI (class Uefi) in a folder. Nothing of the
                                                          UEFI of this computer is read or written. Needs openssl, systemd-sbsign and gpgv
    python3 -u -I tools/secureboottest.py IMAGE OUTDIR [--update IMAGE2]
                                                          in a VM with a UEFI that checks signatures (OVMF, "secboot"): PrivOS is installed on an encrypted disk, gets its
                                                          keys there, and then everything that must not start is tried. About 25 minutes.
                                                          IMAGE2: a newer image, for an update. Without it, IMAGE is the newer one, and an older copy of it is installed"""
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
SIDE = os.path.join(HERE, '..', 'branding', 'secureboot')
sys.path.insert(0, HERE)
RESULTS = []


def check(name, ok, more=''):
    RESULTS.append((name, bool(ok)))
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', name, '' if ok else '   [%s]' % str(more)[:900]), flush=True)
    return bool(ok)


# ==================================================================================================== a made-up UEFI
class Uefi:
    """Its variables are files in a folder, as Linux shows them. put() takes what the library writes and decides as the UEFI specification says (8.2.2):
    right attributes, a signature that is right and from somebody who may do that, a date that is newer than the last one."""

    def __init__(self, sb, folder, setup=True, factory=()):
        self.sb, self.dir, self.dates, self.log, self.full = sb, folder, {}, [], False
        os.makedirs(folder, exist_ok=True)
        os.makedirs(os.path.dirname(folder), exist_ok=True)
        with open(os.path.dirname(folder) + '/fw_platform_size', 'w') as f:
            f.write('64\n')
        self.raw('OsIndicationsSupported', sb.GLOBAL, 6, struct.pack('<Q', 1))
        self.raw('SecureBoot', sb.GLOBAL, 6, b'\0')
        them = [(uuid.UUID(int=77), c) for c in factory]
        if factory:
            self.raw('dbDefault', sb.GLOBAL, 6, sb.listed(them))
            self.raw('KEKDefault', sb.GLOBAL, 6, sb.listed(them[:1]))
            self.raw('dbxDefault', sb.GLOBAL, 6, b'\x26\x16\xc4\xc1\x4c\x50\x92\x40\xac\xa9\x41\xf9\x36\x93\x43\x28' + struct.pack('<III', 28 + 48, 0, 48) + bytes(16) + b'\xaa' * 32)
        if not setup:
            self.raw('PK', sb.GLOBAL, 0x27, sb.listed(them[:1]))
            self.raw('KEK', sb.GLOBAL, 0x27, sb.listed(them[:1]))
            self.raw('db', sb.SECURITY, 0x27, sb.listed(them))
        self.mode()
        self.restart()

    def path(self, name, where):
        return '%s/%s-%s' % (self.dir, name, where)

    def raw(self, name, where, attributes, value):
        with open(self.path(name, where), 'wb') as f:
            f.write(struct.pack('<I', attributes) + value)

    def value(self, name, where):
        try:
            with open(self.path(name, where), 'rb') as f:
                return f.read()[4:]
        except OSError:
            return b''

    def mode(self):
        self.raw('SetupMode', self.sb.GLOBAL, 6, b'\0' if self.value('PK', self.sb.GLOBAL) else b'\1')

    def restart(self):
        """what "SecureBoot" says is decided at the start"""
        self.raw('SecureBoot', self.sb.GLOBAL, 6, b'\1' if self.value('PK', self.sb.GLOBAL) else b'\0')
        if os.path.exists(self.sb.FRESH):
            os.unlink(self.sb.FRESH)

    def signed_by(self, text, signature, certs):
        """is this the signature of one of them?"""
        n = lambda size: b'\x82' + struct.pack('>H', size)
        body = b'\x06\x09\x2a\x86\x48\x86\xf7\x0d\x01\x07\x02' + b'\xa0' + n(len(signature)) + signature
        with tempfile.TemporaryDirectory() as d:
            for name, data in (('text', text), ('sig', b'\x30' + n(len(body)) + body)):
                with open(d + '/' + name, 'wb') as f:
                    f.write(data)
            for _, c in certs:
                with open(d + '/c.der', 'wb') as f:
                    f.write(c)
                subprocess.run(['openssl', 'x509', '-inform', 'DER', '-in', d + '/c.der', '-out', d + '/c.pem'], check=True)
                if not subprocess.run(['openssl', 'cms', '-verify', '-binary', '-inform', 'DER', '-in', d + '/sig', '-content', d + '/text', '-CAfile', d + '/c.pem', '-certfile', d + '/c.pem', '-nointern',
                                       '-purpose', 'any', '-partial_chain', '-out', '/dev/null'], capture_output=True).returncode:
                    return True
        return False

    def put(self, name, value, where, attributes=0x27):
        def no(why):
            self.log.append((name, why))
            raise self.sb.Trouble('refused', why)
        if name not in ('PK', 'KEK', 'db', 'dbx'):
            self.log.append((name, 'ok'))
            return self.raw(name, where, attributes, value)
        if attributes != 0x27 or where != self.sb.WHERE[name]:
            no('attributes')
        date, (length, revision, kind) = value[:16], struct.unpack_from('<IHH', value, 16)
        if (revision, kind) != (0x0200, 0x0ef1) or value[24:40] != self.sb.PKCS7.bytes_le or any(date[i] for i in (7, 8, 9, 10, 11, 12, 13, 14, 15)):
            no('descriptor')
        signature, new = value[40:16 + length], value[16 + length:]
        if new and not self.sb.certificates(new) and name != 'dbx':
            no('list')
        text = name.encode('utf-16-le') + where.bytes_le + struct.pack('<I', attributes) + date + new
        setup, there, certs = not self.value('PK', self.sb.GLOBAL), os.path.exists(self.path(name, where)), lambda n: self.sb.certificates(self.value(n, self.sb.GLOBAL))
        if name == 'PK':
            who = self.sb.certificates(new) if setup else certs('PK')
        else:
            who = [] if setup else certs('KEK') + certs('PK')
        if (name == 'PK' or not setup) and not self.signed_by(text, signature, who):
            no('signature')
        when = struct.unpack_from('<HBBBBB', date)
        if there and not setup and when <= self.dates.get(name, (0,)):
            no('date')
        if self.full:
            no('no room')
        self.dates[name] = when
        if new:
            self.raw(name, where, attributes, new)
        else:
            os.unlink(self.path(name, where))
        self.mode()
        self.log.append((name, 'ok'))


# ==================================================================================================== on this computer
def certificate(folder, name):
    subprocess.run(['openssl', 'req', '-new', '-x509', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=' + name, '-days', '9000', '-keyout', '%s/%s.key' % (folder, name), '-out', '%s/%s.crt' % (folder, name)],
                   check=True, capture_output=True)
    return subprocess.run(['openssl', 'x509', '-in', '%s/%s.crt' % (folder, name), '-outform', 'DER'], check=True, capture_output=True).stdout


class World:
    """a made-up computer: a folder with /boot, /boot/efi, and the variables of its UEFI. sb: the library, looking at it"""

    def __init__(self, kernel, **uefi):
        self.root = tempfile.mkdtemp(prefix='privos-sbtest-')
        os.environ['PRIVOS_ROOT'] = self.root
        sys.path.insert(0, SIDE)
        sys.modules.pop('secureboot', None)
        import secureboot
        self.sb = sb = secureboot
        for d in ('boot/grub', 'boot/efi/EFI/PrivOS', 'boot/efi/EFI/BOOT', 'run/privos', 'var/lib/privos', 'usr/lib/privos'):
            os.makedirs(self.root + '/' + d)
        self.kernel = kernel
        self.files = {'vmlinuz-privos': kernel, 'vmlinuz-privos-1782000000': kernel, 'initramfs-privos.img': os.urandom(200000), 'initramfs-privos-1782000000.img': os.urandom(100000), 'ucode.img': b'microcode',
                      'grub/grub.cfg': b'the menu\n', 'grub/builds.cfg': b'set privos_build="1782000000"\n', 'grub/grubenv': b'# GRUB Environment Block\n' + b'#' * 999, 'System.map-privos': b'x',
                      'efi/EFI/PrivOS/grubx64.efi': b'the plain loader', 'efi/EFI/BOOT/BOOTX64.EFI': b'the plain loader'}
        for n, data in self.files.items():
            self.put(n, data)
        with open(self.root + '/usr/lib/privos/rootpw.py', 'w') as f:
            f.write('class Wrong(Exception): pass\ndef check(p):\n    if p != "right": raise Wrong("bad-password")\n')
        self.uefi = Uefi(sb, sb.VARS, **uefi)
        sb.put = self.uefi.put
        sb.esp = lambda: None
        sb.modules = lambda: self.grub
        self.grub = 'one'
        # GRUB's own tools are not on every computer: a kernel is as good a program for the UEFI
        def build():
            p = self.root + '/loader'
            with open(p, 'wb') as f:
                f.write(kernel)
            sb.sign_program(p)
            return sb.read(p)
        sb.build_loader = build

    def put(self, name, data):
        with open(self.root + '/boot/' + name, 'wb') as f:
            f.write(data)

    def get(self, name):
        try:
            with open(self.root + '/boot/' + name, 'rb') as f:
                return f.read()
        except OSError:
            return None

    def close(self):
        shutil.rmtree(self.root, ignore_errors=True)


def with_name(sb):
    """files.pub as gpg wants to have it, with a name that the key itself has signed (GRUB needs none)"""
    import hashlib
    pub = sb.read(sb.KEYS + '/files.pub')
    n, _, ident = sb.files_key()
    name = b'test'
    when = b'\x05\x02' + struct.pack('>I', struct.unpack('>I', pub[4:8])[0]) + b'\x02\x1b\x02'                          # its date; it may sign
    head = b'\x04\x13\x01\x0a' + struct.pack('>H', len(when)) + when
    d = hashlib.sha512(b'\x99' + pub[1:3] + pub[3:] + b'\xb4' + struct.pack('>I', len(name)) + name + head + b'\x04\xff' + struct.pack('>I', len(head))).digest()
    made = subprocess.run(['openssl', 'pkeyutl', '-sign', '-inkey', sb.KEYS + '/files.key', '-pkeyopt', 'digest:sha512'], input=d, capture_output=True, check=True).stdout
    return pub + sb.packet(13, name) + sb.packet(2, head + b'\x00\x0a\x09\x10' + ident + d[:2] + sb.number(int.from_bytes(made, 'big')))


def starts(w):
    """what the signed GRUB would do now -> which menu, which builds, with the microcode or without; None: it does not start"""
    good = lambda n: w.get(n) is not None and w.sb.is_signed(w.root + '/boot/' + n)
    menu = 'new' if good('grub/grub.cfg') else 'old' if good('grub/grub.old.cfg') else None
    builds = 'new' if good('grub/builds.cfg') else 'old' if good('grub/builds.old.cfg') else None
    code = 'none' if w.get('ucode.img') is None else 'good' if good('ucode.img') else 'bad'
    return menu, builds, code


def host():
    for need in ('openssl', 'gpgv'):
        if not shutil.which(need):
            sys.exit('secureboottest: %s is not here' % need)
    kernel = os.environ.get('KERNEL') or os.path.join(HERE, '..', 'rootfs', 'boot', 'vmlinuz-privos')
    if not os.path.exists('/usr/lib/systemd/systemd-sbsign') or not os.path.exists(kernel):
        sys.exit('secureboottest: needs systemd-sbsign and a kernel (KERNEL=...)')
    with open(kernel, 'rb') as f:
        kernel = f.read()
    tmp = tempfile.mkdtemp(prefix='privos-sbtest-')
    factory = [certificate(tmp, 'Factory %d' % i) for i in (1, 2)]
    w = World(kernel, setup=False, factory=factory)
    sb = w.sb
    try:
        # ---- a computer as it is sold
        s = sb.state()
        check('a computer as it is sold: on, with keys that are not from here', s['uefi'] and s['on'] and not s['setup'] and not s['mine'] and not s['made'] and s['menu'], s)
        try:
            sb.turn_on()
            r = 'taken'
        except sb.Trouble as e:
            r = e.what
        check('... it takes no keys, and nothing has changed', r == 'setup' and not sb.made() and all(w.get(n) == d for n, d in w.files.items()) and not w.uefi.log, (r, w.uefi.log))
        sb.to_the_menu()
        check('... the next start can go into its menu', sb.get('OsIndications') == struct.pack('<Q', 1), sb.get('OsIndications'))

        # ---- in setup mode
        for n in ('PK', 'KEK'):
            os.unlink(w.uefi.path(n, sb.GLOBAL))
        os.unlink(w.uefi.path('db', sb.SECURITY))
        w.uefi.mode()
        w.uefi.restart()
        s = sb.state()
        check('its keys are deleted: setup mode, and it still knows the certificates of the manufacturer', s['setup'] and not s['on'] and s['factory'] == 2, s)
        w.uefi.full = True
        try:
            sb.turn_on()
            r = 'taken'
        except sb.Trouble as e:
            r = e.what
        s = sb.state()
        check('it has no room for them: told so, it stays in setup mode, everything is signed all the same', r == 'refused' and s['setup'] and s['signed'] and not s['mine'] and starts(w) == ('new', 'new', 'good'), (r, s, starts(w)))
        w.uefi.full, w.uefi.log = False, []
        first = sb.read(sb.KEYS + '/db.key')
        sb.turn_on()
        s = sb.state()
        check('once more: it takes them, the platform key last', [n for n, r in w.uefi.log] == ['db', 'dbx', 'KEK', 'PK'] and {r for n, r in w.uefi.log} == {'ok'}, w.uefi.log)
        check('... with the same keys as before', sb.read(sb.KEYS + '/db.key') == first and s['mine'] and s['signed'] and s['fresh'] and not s['on'] and not s['setup'], s)
        have = {n: [c for _, c in sb.certificates(sb.get(n, sb.WHERE[n]))] for n in ('PK', 'KEK', 'db')}
        check('... those of the manufacturer stay, the platform key is ours alone', have['db'][1:] == factory and have['KEK'][1:] == factory[:1] and len(have['PK']) == 1 and have['db'][0] == sb.pem(sb.KEYS + '/db.crt'), {k: len(v) for k, v in have.items()})
        w.uefi.restart()
        s = sb.state()
        check('after a restart: it is on', s['on'] and s['mine'] and not s['fresh'] and s['unsigned'] == [] and not s['old'], s)
        text = subprocess.run(['openssl', 'x509', '-in', sb.KEYS + '/db.crt', '-noout', '-subject', '-ext', 'basicConstraints,keyUsage'], capture_output=True, text=True).stdout
        check('the certificate says nothing about this computer or its owner', 'CN' in text and 'PrivOS on this computer, signature key' in text and os.uname().nodename not in text, text)
        check('only root can read the keys', all(os.stat(sb.KEYS + '/' + n).st_mode & 0o77 == 0 for n in os.listdir(sb.KEYS)) and os.stat(sb.KEYS).st_mode & 0o77 == 0)

        # ---- the files of the start
        check('every file has a signature for GRUB, and the kernels none for the UEFI, which could start them without GRUB then', all(w.get(n + '.sig') for n in sb.boot_files()) and len(sb.boot_files()) == 7 and
              w.get('vmlinuz-privos') == kernel == w.get('vmlinuz-privos-1782000000') and not sb.has_our_signature(w.root + '/boot/vmlinuz-privos') and
              not w.get('grub/grubenv.sig') and not w.get('System.map-privos.sig'), sb.boot_files())
        with open(tmp + '/key', 'wb') as f:
            f.write(with_name(sb))
        r = [subprocess.run(['gpgv', '--keyring', tmp + '/key', w.root + '/boot/%s.sig' % n, w.root + '/boot/' + n], capture_output=True, text=True) for n in sb.boot_files()]
        check('GnuPG says the same about them', all(x.returncode == 0 and 'Good signature' in x.stderr for x in r), r[0].stderr)
        data = w.get('initramfs-privos.img')
        w.put('initramfs-privos.img', data[:-1] + bytes([data[-1] ^ 1]))
        check('one bit of the initramfs is another one: it is refused, and the state says so', sb.state()['unsigned'] == ['initramfs-privos.img'])
        w.put('initramfs-privos.img', data)
        s = w.get('grub/grub.cfg.sig')
        w.put('grub/grub.cfg.sig', w.get('grub/builds.cfg.sig'))
        check('... the signature of another file does not help', sb.unsigned() == ['grub/grub.cfg'])
        w.put('grub/grub.cfg.sig', s)
        check('nothing is signed a second time', sb.sign() == [])

        # ---- the entries of the menu. This GRUB has no command line, so it cannot ask for a password either: it starts only entries that say that they need none
        sys.path.insert(0, HERE + '/../branding/install')
        import privos_install
        with open(HERE + '/../branding/install/grub.cfg.in', 'rb') as f:
            template = f.read()
        extra = privos_install.extra_entries([{'title': 'Windows Boot Manager', 'uuid': 'AAAA-1111', 'path': '/EFI/Microsoft/Boot/bootmgfw.efi'}]).encode()
        with open(HERE + '/../branding/secureboot/secureboot.py', 'rb') as f:
            early = f.read().split(b"return ('''")[1].split(b"'''")[0]
        entries = [(t.count(b'menuentry "'), t.count(b'--unrestricted {') + t.count(b'--unrestricted --id'), sb.startable(t) == t) for t in (template, extra, early)]
        check('every entry of our own menus starts without a password', all(n and n == free and same for n, free, same in entries) and [n for n, _, _ in entries] == [6, 1, 4], entries)
        old = b'set x=1\nmenuentry "Old {1}" --id a {\n    true\n}\n    submenu \'More\' {\nmenuentry "Mine" --users "me" { true }\n# menuentry "no" {\n'
        new = old.replace(b'"Old {1}"', b'"Old {1}" --unrestricted').replace(b"'More'", b"'More' --unrestricted")
        w.put('grub/grub.cfg', old)
        check('a menu of an older PrivOS, or one with entries made by hand, is made so when it is signed', sb.sign() == ['grub/grub.cfg'] and w.get('grub/grub.cfg') == new and sb.unsigned() == [], w.get('grub/grub.cfg'))
        sb.place(w.root + '/boot/grub/grub.cfg', old + b'# 2\n')
        check('... and when an update writes it', w.get('grub/grub.cfg') == new + b'# 2\n' and w.get('grub/grub.old.cfg') == new and sb.unsigned() == [], w.get('grub/grub.cfg'))
        os.unlink(w.root + '/boot/grub/grub.old.cfg')
        os.unlink(w.root + '/boot/grub/grub.old.cfg.sig')
        w.put('grub/grub.cfg', w.files['grub/grub.cfg'])
        sb.sign()

        # ---- this system writes to /boot
        w.put('vmlinuz-privos-1783000000.tmp', kernel)
        sb.replace(w.root + '/boot/vmlinuz-privos-1783000000.tmp', w.root + '/boot/vmlinuz-privos-1783000000')
        check('an update brings a kernel: it is signed for GRUB, and only for GRUB', w.get('vmlinuz-privos-1783000000') == kernel and sb.unsigned() == [] and not w.get('vmlinuz-privos-1783000000.tmp'), sb.unsigned())
        sb.place(w.root + '/boot/grub/builds.cfg', 'set privos_build="1783000000"\n')
        check('... and the builds change: the ones before are kept, both are signed', w.get('grub/builds.old.cfg') == w.files['grub/builds.cfg'] and b'1783' in w.get('grub/builds.cfg') and sb.unsigned() == [], sb.unsigned())

        # ---- somebody has written into /boot while the computer was off. The boot loader does not read that; what goes on writing there shall not sign it either
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader('privos_update', HERE + '/../branding/update/privos-update')
        update = importlib.util.module_from_spec(importlib.util.spec_from_loader('privos_update', loader))
        loader.exec_module(update)
        system = update.System(w.root)
        system.signer = lambda: sb
        mine = {n: w.get(n) for n in ('grub/builds.cfg', 'grub/builds.old.cfg', 'grub/grub.cfg')}
        b = [system.builds()]
        w.put('grub/builds.cfg', mine['grub/builds.cfg'] + b'set privos_other="1"\nset privos_other_args="init=/bin/bash"\n')
        b.append(system.builds())
        system.set_builds(b[-1] | {'other_name': 'x'})
        check('a list of the builds that nobody has signed: the update goes on from the one before it, and signs nothing of the other one', b[0]['build'] == '1783000000' and b[1]['build'] == '1782000000' and not b[1]['other'] and
              b'bash' not in w.get('grub/builds.cfg') + w.get('grub/builds.old.cfg') and b'1782000000' in w.get('grub/builds.cfg') and sb.unsigned() == [], (b, w.get('grub/builds.cfg'), sb.unsigned()))
        w.put('grub/grub.cfg', b'evil\n')
        t = [sb.trusted('grub/grub.cfg')]
        sb.place(w.root + '/boot/grub/grub.cfg', 'one\n')
        sb.place(w.root + '/boot/grub/grub.cfg', 'two\n')
        w.put('grub/grub.cfg', b'evil\n')
        t.append(sb.trusted('grub/grub.cfg'))
        check('... the same with the menu: the one before it, or none', t == ['', 'one\n'], t)
        image = w.root + '/image'
        os.makedirs(image + '/usr/lib/privos/install')
        os.makedirs(image + '/usr/share/privos')
        with open(image + '/' + update.TEMPLATE, 'wb') as f:
            f.write(template)
        with open(image + '/usr/' + update.EPOCH, 'w') as f:
            f.write('1784000000\n')
        for n in ('grub.old.cfg', 'grub.old.cfg.sig'):
            os.unlink(w.root + '/boot/grub/' + n)
        try:
            system.install(image, 'x')
            r = 'installed'
        except update.Stop as e:
            r = str(e)
        check('... then no update is installed, and it says why', 'has no valid signature, somebody may have changed it' in r and w.get('grub/grub.cfg') == b'evil\n', r)
        shutil.rmtree(image)
        for n, data in mine.items():
            sb.place(w.root + '/boot/' + n, data) if 'old' not in n else None

        # ---- the disk belongs to this start
        w.sb_run, sb.run = sb.run, lambda *c, **k: subprocess.CompletedProcess(c, 0, {'grub-probe': b'11111111-2222-3333-4444-555555555555\n', 'grub-mkrelpath': b'/grub\n'}[c[0]], b'')
        t = [sb.early_menu(), sb.early_menu()]
        sb.run = w.sb_run
        word = re.search(rb'^if \[ "\$\{lockdown\}" = y \]; then\n.*\n +set privos_locked=(privos\.locked=[0-9a-f]{64})$', t[0], re.M)
        secret = sb.read(sb.KEYS + '/disk')
        check('the signed GRUB knows a secret of this disk by its SHA-256', word and t[0] == t[1] and len(secret) == 65 and secret.strip() not in t[0] and os.stat(sb.KEYS + '/disk').st_mode & 0o77 == 0, t[0][:400])
        with open(HERE + '/../stage2/initramfs-init') as f:
            init = f.read()
        words = init[init.index('for w in $(cat /proc/cmdline)'):init.index('case $rootdelay in')].replace('$(cat /proc/cmdline)', '$WORDS')
        right = init[init.index('right_disk() {'):]
        right = right[:right.index('\n}\n') + 3].replace('/newroot/', '$NEWROOT/')
        def first(line, disk):
            os.makedirs(tmp + '/new/var/lib/privos/secureboot', exist_ok=True)
            if disk is None:
                os.unlink(tmp + '/new/var/lib/privos/secureboot/disk')
            else:
                with open(tmp + '/new/var/lib/privos/secureboot/disk', 'wb') as f:
                    f.write(disk)
            return subprocess.run(['bash', '-c', 'locked=0; secret=\n' + words + right + 'right_disk; echo "$? $locked"'], capture_output=True, text=True, env={'PATH': os.environ['PATH'], 'WORDS': line, 'NEWROOT': tmp + '/new'}).stdout.strip()
        line = 'quiet ' + (word.group(1).decode() if word else '')
        got = [first(line, secret), first(line, secret[:-2] + b'x\n'), first(line, b''), first(line, None), first('quiet', b''), first('quiet privos.locked=', b'')]
        check('... and the first program of the start takes no other disk; without Secure Boot it does not look', got == ['0 1', '1 1', '1 1', '1 1', '0 0', '1 1'], got)

        # the power goes after every single step
        bad, steps = [], 0
        for name in ('grub/builds.cfg', 'grub/grub.cfg', 'ucode.img'):
            for cut in range(1, 40):
                before = {n: w.get(n) for n in os.listdir(w.root + '/boot') + ['grub/' + n for n in os.listdir(w.root + '/boot/grub')] if os.path.isfile(w.root + '/boot/' + n)}
                left, was = [cut], (os.replace, os.unlink)

                class Dark(Exception):
                    pass

                def step(f):
                    def g(*a, **kw):
                        left[0] -= 1
                        if left[0] < 0:
                            raise Dark
                        return f(*a, **kw)
                    return g
                os.replace, os.unlink = step(was[0]), step(was[1])
                try:
                    if name == 'ucode.img':
                        w.put('ucode.img.tmp', b'newer microcode')
                        sb.replace(w.root + '/boot/ucode.img.tmp', w.root + '/boot/ucode.img')
                    else:
                        sb.place(w.root + '/boot/' + name, 'number %d\n' % cut)
                    done = True
                except Dark:
                    done = False
                finally:
                    os.replace, os.unlink = was
                r = starts(w)
                steps += 1
                if None in r or 'bad' in r:
                    bad.append((name, cut, r))
                if done:
                    break
                for d in (w.root + '/boot', w.root + '/boot/grub'):
                    for n in os.listdir(d):
                        if os.path.isfile(d + '/' + n):
                            os.unlink(d + '/' + n)
                for n, data in before.items():
                    w.put(n, data)
        check('the power goes after any of %d steps: there is always a menu, and never a file with a wrong signature in it' % steps, not bad and steps > 12, bad)

        # ---- the boot loader
        w.grub = 'two'
        check('an update brings another GRUB: the state says so', sb.state()['old'])
        sb.loader()
        s = sb.state()
        check('... it is built again', not s['old'] and s['signed'] and sb.read(sb.KEYS + '/grubx64.efi.before') == b'the plain loader', s)
        check('the loader is there under both names', w.get('efi/EFI/PrivOS/grubx64.efi') == w.get('efi/EFI/BOOT/BOOTX64.EFI') and sb.has_our_signature(w.root + '/boot/efi/EFI/PrivOS/grubx64.efi'))
        w.put('efi/EFI/BOOT/BOOTX64.EFI', b'of another system')
        sb.loader()
        check('... if the second one is from another system, it stays', w.get('efi/EFI/BOOT/BOOTX64.EFI') == b'of another system')
        w.put('efi/EFI/BOOT/BOOTX64.EFI', w.get('efi/EFI/PrivOS/grubx64.efi'))
        w.put('efi/EFI/PrivOS/grubx64.efi', b'from grub-install')
        s = sb.state()
        check('grub-install has replaced it: the state says so', s['mine'] and not s['signed'], s)
        w.put('efi/EFI/PrivOS/grubx64.efi', w.get('efi/EFI/BOOT/BOOTX64.EFI'))

        # ---- the settings
        def ask(*reqs):
            r = subprocess.run([sys.executable, '-I', '-B', SIDE + '/privos-secureboot', 'session'], input=''.join(q + '\n' for q in reqs), capture_output=True, text=True, env=dict(os.environ, PRIVOS_ROOT=w.root))
            import json
            return [json.loads(l) for l in r.stdout.splitlines()] or r.stderr
        r = ask('{"do": "state"}', '{"do": "renew"}', '{"do": "renew", "password": "wrong"}', 'nonsense', '[1]', '{"do": "format"}', '{"do": "on", "password": "right"}', '{"do": "state"}')
        check('the settings ask: the state needs no password, a change does', r[0].get('ok') and r[0]['mine'] and not r[0]['unlocked'] and [x.get('error') for x in r[1:7]] == ['bad-password', 'bad-password', 'what', 'what', 'what', 'setup'] and
              r[7]['unlocked'], r)

        # ---- off again
        w.uefi.log = []
        real, time.time = time.time, lambda: real() - 86400 * 900               # (the clock was wrong when it was turned on, or is now)
        try:
            sb.turn_off()
        finally:
            time.time = real
        s = sb.state()
        check('off: the UEFI is in setup mode, the plain loader is back under both names', w.uefi.log == [('PK', 'ok')] and s['setup'] and not s['made'] and w.get('efi/EFI/PrivOS/grubx64.efi') == b'the plain loader' and
              w.get('efi/EFI/BOOT/BOOTX64.EFI') == b'the plain loader', (w.uefi.log, s))
        left = [n for d in ('', 'grub/') for n in os.listdir(w.root + '/boot/' + d) if n.endswith('.sig') or '.old.' in n]
        check('... no key and no signature is left', not left and not os.path.exists(sb.KEYS), left)
        w.uefi.restart()
        sb.turn_on(foreign=False)
        have = {n: len(sb.certificates(sb.get(n, sb.WHERE[n]))) for n in ('PK', 'KEK', 'db')}
        check('only with the own certificates: no other one is left', have == {'PK': 1, 'KEK': 1, 'db': 1}, have)
        w.close()

        # ---- other computers
        w = World(kernel, setup=True)
        s = w.sb.state()
        check('a UEFI without certificates of a manufacturer: the settings can warn', s['setup'] and s['factory'] == 0, s)
        w.sb.turn_on()
        check('... it works there, too', w.sb.state()['mine'])
        shutil.rmtree(os.path.dirname(w.sb.VARS))
        s = w.sb.state()
        try:
            w.sb.turn_on()
            r = 'taken'
        except w.sb.Trouble as e:
            r = e.what
        check('a computer that was started by a BIOS: not possible', not s['uefi'] and r == 'bios' and 'on' not in s, (s, r))

        # ---- the menu in the signed GRUB
        w.sb.run = lambda *c, **k: subprocess.CompletedProcess(c, 0, {'grub-probe': b'11111111-2222-3333-4444-555555555555\n', 'grub-mkrelpath': b'/grub\n'}[c[0]], b'')
        t = w.sb.early_menu().decode()
        check('the menu inside of the signed GRUB demands signatures before it reads anything', t.index('set check_signatures=enforce') < t.index('search ') < t.index('configfile') and 'check_signatures=no' in t[t.index('!= y'):t.index('fwsetup')] and
              t.count('check_signatures=no') == 1, t)
    finally:
        w.close()
        shutil.rmtree(tmp, ignore_errors=True)


# ==================================================================================================== in a VM
# the disk of somebody else, made by them on their own computer: the start of the real one stays as it is, the encrypted part is another one with the same names
TWIN = r'''set -e
exec < /dev/null
p=$(blkid -t TYPE=crypto_LUKS -o device | grep /dev/vd)
printf of-somebody-else > /run/twin.pw
cryptsetup luksFormat -q --type luks2 --pbkdf pbkdf2 --pbkdf-force-iterations 1000 --uuid "$(cryptsetup luksUUID "$p")" --key-file /run/twin.pw "$p"
cryptsetup open --key-file /run/twin.pw "$p" twin
mkfs.ext4 -q -U "$(findmnt -no UUID /)" /dev/mapper/twin
mkdir -p /run/twin
mount /dev/mapper/twin /run/twin
cd /run/twin
mkdir -p usr/bin usr/sbin usr/lib etc proc sys dev run tmp root var/lib/privos/secureboot
for l in /bin /sbin /lib /lib64; do [ -L $l ] && cp -a $l . ; done
for b in /usr/bin/bash /usr/bin/sleep $(ldd /usr/bin/bash /usr/bin/sleep | grep -o '/[^ ]*' | grep -v ':$' | sort -u); do mkdir -p ".$(dirname $b)"; cp -L "$b" ".$b"; done
printf '0%.0s' $(seq 64) > var/lib/privos/secureboot/disk
printf '#!/usr/bin/bash\necho THE TWIN RUNS > /dev/console\nwhile :; do sleep 5; done\n' > usr/sbin/init
chmod 755 usr/sbin/init
cd /
umount /run/twin
cryptsetup close twin
echo THE TWIN IS READY
'''


def in_vm(a):
    import installtest as IT
    from installedpc import ASK, PW, Pc, two_versions
    from vmdesk import Desk
    image, newer, out = two_versions(a)
    pc, d = Pc(image, out), None

    def cmdline(d):
        return d.run('cat /proc/cmdline', show=False)

    def refused(key, name, change, sign, look=None, back=False):
        """somebody changes the switched-off computer: it shows `sign`, and never gets as far as the question for the passphrase. back: it says so in a sentence, and then the menu is there again"""
        c = pc.copy(key)
        change(c)
        d = c.start('x-' + key)
        try:
            seen = d.vm.expect('%s|%s' % (sign, ASK), 120) and re.search(sign, d.vm.buf)
            time.sleep(3)
            d.vm._read(2)
            d.shot('screen')
            if back:
                seen = seen and 'This does not start: a file for it is damaged' in d.vm.clean()
                d.vm.buf = ''
                seen = seen and d.vm.expect('safe graphics', 40) and not d.vm.expect('Linux version|%s' % ASK, 15)
                d.shot('after')
            check(name, seen and ASK not in d.vm.clean() and (not look or look(d)), d.vm.clean()[-700:])
        finally:
            d.vm.p.kill()
            d.close()
            os.unlink(c.disk)
    try:
        if not check('PrivOS is installed on an encrypted disk; the UEFI knows Secure Boot and is in setup mode', pc.install(menu=4), pc.problem):
            return
        other = IT.fake_efi('ANOTHER SYSTEM IS HERE', out + '/other.efi')
        pc.esp_put('EFI/Other/other.efi', other)
        plain = pc.esp_get('EFI/PrivOS/grubx64.efi')

        # ---- before
        d = pc.start('1-before')
        t0 = time.time()
        if not check('it starts', pc.up(d), d.vm.clean()[-900:]):
            return
        t = d.run('privos-secureboot') + cmdline(d)
        check('the terminal says that the UEFI takes keys now', 'is in setup mode and takes keys now' in t and 'privos.locked' not in t and 'not encrypted' not in t, t)
        a = pc.ask(d, 'secureboot', {'do': 'state'}, {'do': 'on'}, {'do': 'on', 'password': 'wrong'})
        check('the settings say the same, and want root\'s password for more', a[0].get('setup') and a[0]['encrypted'] and a[0]['factory'] == 0 and [x.get('error') for x in a[1:]] == ['bad-password'] * 2, a)
        t = d.run("printf 'menuentry \"Other\" --id other-x {\\n    search --no-floppy --fs-uuid --set=root %s\\n    chainloader /EFI/Other/other.efi\\n}\\n' $(findmnt -no UUID /boot/efi) >> /boot/grub/grub.cfg; tail -n 4 /boot/grub/grub.cfg")
        a = pc.ask(d, 'secureboot', {'do': 'on', 'password': PW})[0]
        if not check('turned on in the settings: the UEFI has the keys, it counts from the next start on', a.get('ok') and a['mine'] and a['signed'] and a['fresh'] and not a['on'] and not a['setup'] and a['unsigned'] == [],
                     (a, d.run('journalctl -b -q -o cat -u "privos-secureboot@*" | tail -5'))):
            return
        t = d.run('ls /boot /boot/grub | tr "\\n" " "; stat -c "%a %U" /var/lib/privos/secureboot /var/lib/privos/secureboot/db.key; sync')
        check('... every file of the start has its signature, the keys are for root only', all(n + '.sig' in t for n in ('initramfs-privos.img', 'vmlinuz-privos', 'ucode.img', 'grub.cfg')) and '700 root' in t and '600 root' in t, t)
        d.close()

        # ---- on
        d = pc.start('2-on')
        if not check('with Secure Boot on PrivOS starts as before', pc.up(d), d.vm.clean()[-1500:]):
            d.shot('stuck')
            return
        t = d.run('privos-secureboot; od -An -tu1 /sys/firmware/efi/efivars/SecureBoot-*; efibootmgr 2>/dev/null | head -5; systemctl --failed --no-legend --plain')
        a = pc.ask(d, 'secureboot', {'do': 'state'})[0]
        check('... the UEFI says that it checks, and so does PrivOS', 'Secure Boot is on, with the keys of this computer' in t and re.search(r'6 +0 +0 +0 +1\b', t) and a.get('on') and a['mine'] and not a['fresh'], (t, a))
        check('... no unit has failed', '.service' not in t and '.socket' not in t, t)
        t = cmdline(d)
        check('... the kernel is locked, the first program gives nobody a shell and knows the disk', re.search(r'privos\.locked=[0-9a-f]{64}\b', t) and 'lockdown=integrity' in t, t)
        t = d.run('dmesg | grep -i "secure boot\\|simpledrm\\|simple-framebuffer\\|efi: \\(EFI v\\|SMBIOS\\)" | cut -c1-150; cat /proc/fb')
        check('... GRUB has started it itself, the kernel knows the UEFI and that it checks', 'Secure boot enabled' in t and 'efi: ' in t, t)
        # somebody else's disk is made in here, too: it is only a second disk for this system
        twin = pc.copy('twin')
        d.close()
        d = pc.start('2-twin', extra=['-drive', 'file=%s,if=none,id=w0,format=raw,cache=unsafe' % twin.disk, '-device', 'virtio-blk-pci,drive=w0,serial=twin'])
        ok = pc.up(d)
        d.put('/tmp/twin.sh', TWIN)
        made = d.run('bash /tmp/twin.sh 2>&1 | tail -n 8; sync', 200) if ok else ''
        d.close()

        # ---- in somebody else's hands
        refused('initramfs', 'one bit of the initramfs is another one: the boot loader refuses it', lambda c: c.flip('/initramfs-privos.img'), 'bad signature', back=True)
        refused('kernel', '... of the kernel', lambda c: c.flip('/vmlinuz-privos'), 'bad signature', back=True)
        refused('nosig', '... the signature of the initramfs is gone', lambda c: c.boot_write('/initramfs-privos.img.sig', None), r'not found', back=True)
        refused('menu', 'the menu starts a shell instead: it is refused, and says so', lambda c: c.boot_write('/grub/grub.cfg', c.boot_cat('/grub/grub.cfg').replace(' quiet', ' init=/bin/bash')), 'PrivOS does not start',
                lambda d: 'Start it all the same' not in d.vm.clean())
        refused('loader', 'the boot loader from before, which checks nothing: the UEFI refuses it', lambda c: (c.esp_put('EFI/PrivOS/grubx64.efi', plain), c.esp_put('EFI/BOOT/BOOTX64.EFI', plain)), 'Access Denied')
        kernel = pc.boot_get('/vmlinuz-privos')
        refused('direct', 'the kernel of PrivOS without the boot loader (a stick could give it another initramfs and another command line): the UEFI refuses it',
                lambda c: (c.esp_put('EFI/PrivOS/grubx64.efi', kernel), c.esp_put('EFI/BOOT/BOOTX64.EFI', kernel)), 'Access Denied', lambda d: kernel[:2] == b'MZ')
        said = []
        for name in ('x-twin', 'x-twin-plain'):                                # the second time with a boot loader that checks nothing, and without Secure Boot: is it a disk that would start?
            d = twin.start(name)
            r = d.vm.expect(ASK, 120)
            d.vm.send('of-somebody-else\r')
            r = r and d.vm.expect('not the disk that belongs|THE TWIN RUNS', 90)
            time.sleep(3)
            d.vm._read(2)
            d.shot('screen')
            said.append(d.vm.clean())
            d.vm.p.kill()
            d.close()
            os.unlink(twin.vars)
            twin.esp_put('EFI/PrivOS/grubx64.efi', plain)
            twin.esp_put('EFI/BOOT/BOOTX64.EFI', plain)
        check('another disk with the same names, which opens with the passphrase of somebody else: what is on it does not run here', 'THE TWIN IS READY' in made and 'This is not the disk that belongs to this start' in said[0] and
              'THE TWIN RUNS' not in said[0] and 'THE TWIN RUNS' in said[1], (made[-600:], said[0][-500:], said[1][-500:]))
        os.unlink(twin.disk)
        c = pc.copy('stick')
        subprocess.run(['cp', '--reflink=always', image, c.disk], check=True)
        d = Desk(c.disk, out + '/x-stick', firmware='secure', bus='usb', vars_file=c.vars, mem='2G')
        d.vm.start()
        r = d.vm.expect('Access Denied', 90)
        check('a stick with a system that nobody has signed (PrivOS itself): it does not start', r and not d.vm.expect('Linux version|privos login:', 20), d.vm.clean()[-600:])
        d.vm.p.kill()
        d.close()
        os.unlink(c.disk)

        c = pc.copy('env')
        text = '# GRUB Environment Block\nsaved_entry=privos-text\ncheck_signatures=no\nprivos_args=init=/bin/bash\nprivos_root=root=/dev/sda1\nprefix=(hd9)\n'
        c.boot_write('/grub/grubenv', text + '#' * (1024 - len(text)))
        d = c.start('3-env')
        ok = c.up(d)
        t = cmdline(d) if ok else d.vm.clean()[-600:]
        check('the one file without a signature: only the choice between the entries is taken from it', ok and 'privos.start=text' in t and '/bin/bash' not in t and 'sda1' not in t and 'privos.locked' in t, t)
        d.close()

        d = c.start('4-keys')
        r = d.vm.expect(r'safe graphics', 60)
        d.vm.buf = ''
        for k in 'ec':
            d.vm.send(k)
            time.sleep(2)
        d.vm._read(1)
        t = d.vm.clean()
        d.shot('menu')
        check('in the menu nobody can change an entry or type commands', r and 'grub>' not in t and 'Emacs' not in t and 'setparams' not in t, t[-500:])
        d.vm.send('\r')
        check('... and it goes on', d.vm.expect(ASK, 90), d.vm.clean()[-400:])
        d.vm.p.kill()
        d.close()

        # ---- Secure Boot is switched off in the UEFI, and the menu is damaged
        os.unlink(c.vars)
        c.boot_write('/grub/grubenv', '# GRUB Environment Block\n' + '#' * 999)
        c.boot_write('/grub/grub.cfg', c.boot_cat('/grub/grub.cfg').replace(' quiet', ' test.me=1'))
        d = c.start('5-off')
        r = d.vm.expect('PrivOS does not start', 90) and d.vm.expect('Start it all the same', 10)
        time.sleep(2)
        d.shot('menu')
        d.vm.send('\x1b[B')
        time.sleep(1)
        d.vm.buf = ''
        d.vm.send('\r')
        ok = r and c.up(d)
        t = cmdline(d) if ok else d.vm.clean()[-900:]
        check('switched off in the UEFI, with a damaged menu: whoever is there can start it all the same', ok and 'test.me=1' in t and 'privos.locked' not in t, t)
        if ok:
            t = d.run('privos-secureboot; privos-secureboot sign; privos-secureboot')
            check('... what does not fit is named, and can be signed again', '/boot/grub/grub.cfg has no valid signature' in t and 'Signed: grub/grub.cfg' in t and t.count('has no valid signature') == 1, t)
        d.close()
        os.unlink(c.disk)

        # ---- another system on this computer
        d = pc.start('6-other')
        pc.up(d)
        d.run('grub-editenv /boot/grub/grubenv set next_entry=other-x; sync')
        d.close()
        d = pc.start('7-other')
        r = d.vm.expect('ANOTHER SYSTEM IS HERE|cannot load image|[Ss]ecurity|[Dd]enied', 90)
        d.vm._read(5)
        t = d.vm.clean()
        check('another system without a signature: the menu of PrivOS cannot start it either', r and 'ANOTHER SYSTEM' not in t, t[-500:])
        d.vm.p.kill()
        d.close()
        d = pc.start('8-other')
        ok = pc.up(d)
        t = d.run('privos-secureboot sign-program /boot/efi/EFI/Other/other.efi; privos-secureboot sign-program /etc/passwd; grub-editenv /boot/grub/grubenv set next_entry=other-x; sync') if ok else ''
        check('its boot loader is signed with the key of this computer', 'Signed: /boot/efi/EFI/Other/other.efi' in t and 'not a program for the UEFI' in t, t)
        d.close()
        d = pc.start('9-other')
        check('... it starts, from the menu of PrivOS', d.vm.expect('ANOTHER SYSTEM IS HERE', 90), d.vm.clean()[-500:])
        d.vm.p.kill()
        d.close()

        # ---- an update
        d = pc.start('10-update', extra=['-drive', 'file=%s,if=none,id=u0,format=raw,readonly=on' % newer, '-device', 'virtio-blk-pci,drive=u0,serial=newer'])
        pc.up(d)
        was = d.run('cat /usr/share/privos/build-epoch', show=False).strip()
        t = d.run('privos-update install /dev/disk/by-id/virtio-newer --unchecked 2>&1 | tail -n 12; privos-secureboot; ls /boot /boot/grub | tr "\\n" " "; echo; sync', 900)
        check('a newer PrivOS is put next to it: its kernel, its initramfs and the menu are signed', 'New version' in t and 'no valid signature' not in t and len(re.findall(r'(?:vmlinuz|initramfs)-privos-\d+(?:\.img)?\.sig\b', t)) == 2 and
              'builds.cfg.sig' in t, t)
        d.close()
        d = pc.start('11-update')
        ok = pc.up(d)
        time.sleep(8)
        now = d.run('cat /usr/share/privos/build-epoch', show=False).strip() if ok else ''
        t = d.run('privos-update; privos-secureboot; cat /proc/cmdline; ls /boot/grub | tr "\\n" " "; echo') if ok else d.vm.clean()[-900:]
        check('... it starts with Secure Boot on, and stays after the login', ok and now.isdigit() and int(now) > int(was) and 'Starts next:    this one' in t and 'is on, with the keys of this computer' in t and 'no valid signature' not in t and
              'privos.locked' in t and 'builds.old.cfg.sig' in t, (was, now, t))
        d.close()
        d = pc.start('12-update')
        ok = pc.up(d)
        t = d.run('cat /usr/share/privos/build-epoch; privos-update back; sync') if ok else d.vm.clean()[-900:]
        check('... from now on it is the one that starts', ok and now in t, t)
        d.close()
        d = pc.start('13-back')
        ok = pc.up(d)
        time.sleep(8)
        t = d.run('cat /usr/share/privos/build-epoch; privos-secureboot') if ok else d.vm.clean()[-900:]
        check('... and back: the other version starts, too', ok and was in t and 'is on, with the keys of this computer' in t and 'no valid signature' not in t, t)
        d.close()

        # ---- the list of the two versions is another one, made while the computer was off
        c = pc.copy('builds')
        c.boot_write('/grub/builds.cfg', c.boot_cat('/grub/builds.cfg') + 'set privos_other_args="init=/bin/bash"\nset privos_locked=\n')
        d = c.start('13-builds')
        ok = c.up(d)
        t = d.run('cat /proc/cmdline; privos-secureboot; privos-update back; sync', 120) if ok else d.vm.clean()[-900:]
        check('somebody has changed the list of the versions: it is not read, and PrivOS starts with the one before it', ok and 'privos.locked=' in t and '/bin/bash' not in t and
              '/boot/grub/builds.cfg has no valid signature' in t, t)                  # (GRUB says nothing: for it a file with a wrong signature is not there)
        d.close()
        d = c.start('13-builds2')
        ok = c.up(d)
        time.sleep(8)
        t = d.run('privos-secureboot; cat /boot/grub/builds.cfg /boot/grub/builds.old.cfg') if ok else d.vm.clean()[-900:]
        check('... the next change writes it anew: what the other one had put into it gets no signature', ok and 'no valid signature' not in t and t.count('set privos_other=') == 2 and '/bin/bash' not in t, t)
        d.close()
        os.unlink(c.disk)

        # ---- off
        d = pc.start('14-off')
        pc.up(d)
        a = pc.ask(d, 'secureboot', {'do': 'off', 'password': PW})[0]
        t = d.run('ls /boot /boot/grub /var/lib/privos | tr "\\n" " "; echo; sync')
        check('turned off in the settings: no signature and no key is left, the UEFI is in setup mode', a.get('ok') and a['setup'] and not a['made'] and 'grub.cfg' in t and '.sig' not in t and 'secureboot' not in t and '.old.cfg' not in t, (a, t))
        d.close()
        check('... the boot loader is the one from before', pc.esp_get('EFI/PrivOS/grubx64.efi') == plain and pc.esp_get('EFI/BOOT/BOOTX64.EFI') == plain)
        d = pc.start('15-off')
        ok = pc.up(d)
        t = d.run('privos-secureboot') + cmdline(d) if ok else d.vm.clean()[-900:]
        check('... and PrivOS starts as it did in the beginning', ok and 'is in setup mode' in t and 'privos.locked' not in t, t)
    finally:
        if d:
            d.close()
        pc.gone()


if __name__ == '__main__':
    if len(sys.argv) == 1:
        host()
    else:
        in_vm(sys.argv[1:])
    failed = [n for n, ok in RESULTS if not ok]
    print('secureboottest: %d checks, %s' % (len(RESULTS), 'all ok' if not failed else '%d FAILED:\n  - ' % len(failed) + '\n  - '.join(failed)))
    sys.exit(1 if failed else 0)
