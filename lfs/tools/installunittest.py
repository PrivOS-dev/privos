#!/usr/bin/env python3
"""Pieces of the installer (branding/install/privos_install.py) that need neither a VM nor root:

    python3 -I tools/installunittest.py

* scan_esp() / extra_entries(): which other systems on an EFI partition end up in the PrivOS boot menu, with which title (Windows, systemd-boot,
  a distribution with shim, upper-case FAT names, folders that are not a boot loader at all);
* clear_pmbr_flag(): the boot flag of a protective MBR is cleared on a disk with a valid GPT, and nothing else changes; an ordinary MBR whose active
  partition carries the flag, a protective MBR without a GPT behind it and a disk without an MBR are left alone.
* efi_set_entry(): the UEFI boot entry is written as the lowest free Boot#### and put first in BootOrder, other entries stay untouched, and what
  the firmware reports afterwards is read back (a fake directory stands in for efivarfs, also with a firmware that sorts or drops things);
  boot_log() / the text installer's boot_lines() say where the entry ended up.
* stick_state(), check_plan() and describe() with a key stick: which sticks can be the key, what is refused, what is said before it begins; the
  questions of the text installer about the encryption (what is written on the stick and the disk: tools/keysticktest.py).
The same functions run inside the image in the VM scenarios of tools/installtest.py."""
import json
import os
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'branding', 'install'))       # python -I does not do that itself
import privos_install as pi                                                # noqa: E402

MIB = 1 << 20
bad = []


def check(ok, what):
    print('  %s  %s' % ('ok  ' if ok else 'FAIL', what))
    if not ok:
        bad.append(what)


def touch(root, rel):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'wb').write(b'MZ')


def esp_tests(d):
    # a Windows PC's EFI partition, with the removable-media fallback and PrivOS' own folder (both are never offered)
    e = os.path.join(d, 'esp1')
    for rel in ('EFI/Microsoft/Boot/bootmgfw.efi', 'EFI/Boot/bootx64.efi', 'EFI/PrivOS/grubx64.efi'):
        touch(e, rel)
    r = pi.scan_esp(e, 'AAAA-1111')
    check([x['title'] for x in r] == ['Windows Boot Manager'] and r[0]['path'] == '/EFI/Microsoft/Boot/bootmgfw.efi' and r[0]['uuid'] == 'AAAA-1111',
          'Windows is found, the fallback folder and PrivOS itself are not: %r' % r)
    # systemd-boot, as bootctl install makes it
    e = os.path.join(d, 'esp2')
    for rel in ('EFI/systemd/systemd-bootx64.efi', 'EFI/BOOT/BOOTX64.EFI', 'EFI/Linux/some-kernel.efi', 'loader/loader.conf'):
        touch(e, rel)
    r = pi.scan_esp(e, 'BBBB-2222')
    check(r == [{'title': 'systemd-boot', 'uuid': 'BBBB-2222', 'path': '/EFI/systemd/systemd-bootx64.efi'}],
          'systemd-boot is found with a title that says what it is (and EFI/Linux, EFI/BOOT are not offered): %r' % r)
    # upper-case names as a FAT file system may show them
    e = os.path.join(d, 'esp3')
    touch(e, 'EFI/SYSTEMD/SYSTEMD-BOOTX64.EFI')
    r = pi.scan_esp(e, 'CCCC-3333')
    check(r == [{'title': 'systemd-boot', 'uuid': 'CCCC-3333', 'path': '/EFI/SYSTEMD/SYSTEMD-BOOTX64.EFI'}], 'upper-case names: %r' % r)
    # a distribution with shim: the title is its folder's name; shim comes before grub
    e = os.path.join(d, 'esp4')
    for rel in ('EFI/ubuntu/shimx64.efi', 'EFI/ubuntu/grubx64.efi', 'EFI/fedora/grubx64.efi'):
        touch(e, rel)
    r = pi.scan_esp(e, 'DDDD-4444')
    check([(x['title'], x['path']) for x in r] == [('fedora', '/EFI/fedora/grubx64.efi'), ('ubuntu', '/EFI/ubuntu/shimx64.efi')],
          'distributions are listed by folder name, shim first: %r' % r)
    # several systems on one partition, in the order of the folder names (upper case first); shim wins over systemd-boot inside one folder
    e = os.path.join(d, 'esp5')
    for rel in ('EFI/Microsoft/Boot/bootmgfw.efi', 'EFI/systemd/systemd-bootx64.efi', 'EFI/mixed/shimx64.efi', 'EFI/mixed/systemd-bootx64.efi'):
        touch(e, rel)
    r = pi.scan_esp(e, 'EEEE-5555')
    check([(x['title'], x['path']) for x in r] == [('Windows Boot Manager', '/EFI/Microsoft/Boot/bootmgfw.efi'), ('mixed', '/EFI/mixed/shimx64.efi'),
                                                   ('systemd-boot', '/EFI/systemd/systemd-bootx64.efi')],
          'several systems at once: %r' % [x['title'] for x in r])
    # things that are not boot loaders, and a partition without EFI/
    e = os.path.join(d, 'esp6')
    for rel in ('EFI/Linux/linux-6.12-example.efi', 'EFI/tools/shell.efi', 'EFI/refind/readme.txt'):
        touch(e, rel)
    check(pi.scan_esp(e, 'F') == [], 'folders without a known boot loader are not offered')
    os.makedirs(os.path.join(d, 'esp7'))
    check(pi.scan_esp(os.path.join(d, 'esp7'), 'F') == [], 'a partition without EFI/ gives nothing')
    # what GRUB gets to see
    cfg = pi.extra_entries(pi.scan_esp(os.path.join(d, 'esp2'), 'BBBB-2222'))
    check('menuentry "systemd-boot" --unrestricted {' in cfg and 'chainloader /EFI/systemd/systemd-bootx64.efi' in cfg and '--fs-uuid --set=root BBBB-2222' in cfg
          and 'insmod part_gpt' in cfg and 'insmod fat' in cfg and cfg.startswith('if [ "$grub_platform" = efi ]; then') and cfg.rstrip().endswith('fi'),
          'the menu entry chain-loads it from the right partition, on UEFI only')
    check(pi.extra_entries([]) == '', 'nothing found, nothing in the menu')


def make_gpt(path, mib=40, flag=False):
    open(path, 'wb').truncate(mib * MIB)
    subprocess.run(['sfdisk', '-q', path], input='label: gpt\nstart=1MiB, size=1MiB, type=21686148-6449-6E6F-744E-656564454649\n'
                   'size=8MiB, type=U\ntype=L\n', text=True, check=True, capture_output=True)
    if flag:
        with open(path, 'r+b') as f:
            f.seek(446)
            f.write(b'\x80')


def pmbr_tests(d):
    # flagged protective MBR over a GPT: cleared, ONE byte
    a = os.path.join(d, 'flagged.img')
    make_gpt(a, flag=True)
    before = open(a, 'rb').read()
    check(before[446] == 0x80, 'the test disk has the flag')
    check(pi.clear_pmbr_flag(a) is True, 'a flagged protective MBR is cleared')
    after = open(a, 'rb').read()
    diff = [i for i in range(len(before)) if before[i] != after[i]]
    check(diff == [446] and after[446] == 0, 'exactly one byte changed (offset 446): %r' % diff)
    check(pi.clear_pmbr_flag(a) is False, 'a second run finds nothing to do')
    # a clean one is not written at all
    b = os.path.join(d, 'clean.img')
    make_gpt(b)
    st = os.stat(b)
    sums = open(b, 'rb').read()
    check(pi.clear_pmbr_flag(b) is False and open(b, 'rb').read() == sums, 'a clear protective MBR stays as it is')
    # an ordinary MBR: the flag marks the active partition
    c = os.path.join(d, 'dos.img')
    open(c, 'wb').truncate(40 * MIB)
    subprocess.run(['sfdisk', '-q', c], input='label: dos\nstart=1MiB, size=20MiB, type=83, bootable\n', text=True, check=True, capture_output=True)
    sums = open(c, 'rb').read()
    check(sums[446] == 0x80 and pi.clear_pmbr_flag(c) is False and open(c, 'rb').read() == sums, 'the active flag of an ordinary MBR is left alone')
    # protective entry, flag, but no GPT header behind it: not a GPT disk, not ours
    e = os.path.join(d, 'nogpt.img')
    make_gpt(e, flag=True)
    with open(e, 'r+b') as f:
        f.seek(512)
        f.write(bytes(512))
    sums = open(e, 'rb').read()
    check(pi.clear_pmbr_flag(e) is False and open(e, 'rb').read() == sums, 'a protective MBR without a GPT header is left alone')
    # no MBR at all
    z = os.path.join(d, 'blank.img')
    open(z, 'wb').truncate(4 * MIB)
    check(pi.clear_pmbr_flag(z) is False and open(z, 'rb').read(512) == bytes(512), 'a blank disk is left alone')
    # a hybrid-like table: only the flag of the first (protective) entry goes, the rest of the table stays
    h = os.path.join(d, 'hybrid.img')
    make_gpt(h, flag=True)
    with open(h, 'r+b') as f:
        f.seek(462)
        f.write(b'\x80\xfe\xff\xff\xef\xfe\xff\xff' + (4096).to_bytes(4, 'little') + (16384).to_bytes(4, 'little'))
    before = open(h, 'rb').read(512)
    check(pi.clear_pmbr_flag(h) is True, 'a hybrid MBR whose protective entry is flagged: cleared')
    after = open(h, 'rb').read(512)
    check([i for i in range(512) if before[i] != after[i]] == [446], 'the second entry of the hybrid MBR is not touched')


def efi_tests(d):
    G = pi.EFI_GLOBAL
    n = [0]

    def new_dir(entries=(), order=None):
        """A fake efivarfs: Boot#### entries (number -> label) and a BootOrder."""
        n[0] += 1
        path = os.path.join(d, 'efivars%d' % n[0])
        os.makedirs(path)
        for num, label in entries:
            put(path, 'Boot%04X' % num, opt(label))
        if order is not None:
            put(path, 'BootOrder', struct.pack('<%dH' % len(order), *order))
        return path

    def put(path, name, data):
        with open(os.path.join(path, '%s-%s' % (name, G)), 'wb') as f:
            f.write(struct.pack('<I', 7) + data)

    def get(path, name):
        return open(os.path.join(path, '%s-%s' % (name, G)), 'rb').read()

    def opt(label):
        return struct.pack('<IH', 1, 0) + label.encode('utf-16le') + b'\0\0'

    real = pi._efi_write
    pi.EFIVARS = new_dir()
    r = pi.efi_set_entry('PrivOS', opt('PrivOS'))
    check(r == {'entry': 'Boot0000', 'position': 1, 'count': 1, 'order': ['0000']} and get(pi.EFIVARS, 'BootOrder') == struct.pack('<IH', 7, 0),
          'an empty firmware: Boot0000, first in a BootOrder of one: %r' % r)
    check(get(pi.EFIVARS, 'Boot0000') == struct.pack('<I', 7) + opt('PrivOS'), 'the entry is stored with NON_VOLATILE | BOOTSERVICE_ACCESS | RUNTIME_ACCESS')
    # entries of other systems: untouched, PrivOS goes in front
    pi.EFIVARS = new_dir([(1, 'Linux Boot Manager'), (6, 'UEFI OS'), (7, 'UEFI OS')], [1, 6, 7])
    before = {k: get(pi.EFIVARS, k) for k in ('Boot0001', 'Boot0006', 'Boot0007')}
    r = pi.efi_set_entry('PrivOS', opt('PrivOS'))
    check(r == {'entry': 'Boot0000', 'position': 1, 'count': 4, 'order': ['0000', '0001', '0006', '0007']}, 'in front of the other systems: %r' % r)
    check(all(get(pi.EFIVARS, k) == v for k, v in before.items()), 'the entries of the other systems are not touched')
    check(pi.boot_log(r) == 'UEFI boot entry "PrivOS" written (Boot0000), first in the boot order', 'the log line says "first"')
    # the number: the lowest free one
    pi.EFIVARS = new_dir([(0, 'Windows Boot Manager'), (2, 'Other')], [2, 0])
    r = pi.efi_set_entry('PrivOS', opt('PrivOS'))
    check(r['entry'] == 'Boot0001' and r['order'] == ['0001', '0002', '0000'], 'the lowest free number is taken (Boot0001): %r' % r)
    # a second installation does not make the first entry disappear from the order or move it behind the new one by mistake
    r = pi.efi_set_entry('PrivOS', opt('PrivOS'))
    check(r['entry'] == 'Boot0003' and r['order'][:2] == ['0003', '0001'] and r['count'] == 4, 'a second entry goes in front, the first one stays listed: %r' % r)
    # firmware that sorts the order itself right after the write (PrivOS to the end)
    pi.EFIVARS = new_dir([(1, 'Linux Boot Manager')], [1])

    def sorting(name, data):
        real(name, data)
        if name == 'BootOrder':
            order = list(struct.unpack('<%dH' % (len(data) // 2), data))
            real(name, struct.pack('<%dH' % len(order), *(order[1:] + order[:1])))
    pi._efi_write = sorting
    r = pi.efi_set_entry('PrivOS', opt('PrivOS'))
    check(r['position'] == 2 and r['count'] == 2 and 'position 2 of 2' in pi.boot_log(r), 'a firmware that sorts it to the end is noticed: %s' % pi.boot_log(r))
    # firmware that ignores the BootOrder write
    pi.EFIVARS = new_dir([(1, 'Linux Boot Manager')], [1])
    pi._efi_write = lambda name, data: None if name == 'BootOrder' else real(name, data)
    r = pi.efi_set_entry('PrivOS', opt('PrivOS'))
    check(r['position'] == 0 and r['order'] == ['0001'] and 'does not list it' in pi.boot_log(r), 'a firmware that ignores the BootOrder write is noticed: %s' % pi.boot_log(r))
    # firmware that drops the entry itself
    pi.EFIVARS = new_dir()
    pi._efi_write = lambda name, data: None
    try:
        pi.efi_set_entry('PrivOS', opt('PrivOS'))
        check(False, 'a firmware that drops the entry is refused')
    except pi.InstallError as e:
        check('did not keep' in str(e), 'a firmware that drops the entry is refused: %s' % e)
    # a write that fails is not swallowed
    pi.EFIVARS = new_dir([(1, 'Linux Boot Manager')], [1])

    def failing(name, data):
        if name == 'BootOrder':
            raise PermissionError(1, 'Operation not permitted')
        real(name, data)
    pi._efi_write = failing
    try:
        pi.efi_set_entry('PrivOS', opt('PrivOS'))
        check(False, 'a failing write raises')
    except OSError as e:
        check(isinstance(e, PermissionError), 'a failing BootOrder write raises (the installer logs it and the done event says so): %s' % e)
    pi._efi_write = real


def text_tests():
    """The note of the text installer. The module looks for install_ui next to itself (../ui)."""
    import privos_install_text as tx
    saved = tx.lang
    try:
        for lang in ('en', 'de'):
            tx.lang = lang
            check(tx.boot_lines(None) == [], '%s: a BIOS installation says nothing about boot entries' % lang)
            first = tx.boot_lines({'entry': 'Boot0000', 'position': 1, 'count': 4})
            check(len(first) == 2 and 'F11' in first[1] and '%' not in first[0] + first[1], '%s: first in the order: a line and how to pick PrivOS' % lang)
            third = tx.boot_lines({'entry': 'Boot0000', 'position': 3, 'count': 4})
            check('3' in third[0] and '4' in third[0] and third[0] != first[0], '%s: not first: the position is named: %s' % (lang, third[0][:70]))
            none = tx.boot_lines({'error': 'the UEFI variables are not available'})
            check('grubx64.efi' in none[0] and len(none) == 2, '%s: no entry at all: says what to do in the firmware settings' % lang)
            check(tx.boot_lines({'entry': 'Boot0002', 'position': 0, 'count': 2})[0] == none[0], '%s: an entry the firmware does not list counts as none' % lang)
        check(set(tx.T['en']) == set(tx.T['de']), 'the English and the German table of the text installer have the same keys')
    finally:
        tx.lang = saved


def stick_tests():
    """No real disk is looked at: the list of the disks and what is on the sticks are made up."""
    esp = pi.GUID_ESP
    base = dict(removable=True, readonly=False, live=False, mounted=False, pttype='gpt', partitions=[], free=[], sector_size=512, model='Stick', tran='usb')
    disks = [dict(base, path='/dev/vda', size=20 * pi.GIB, tran='virtio', model=''),
             dict(base, path='/dev/sda', size=16 * pi.GIB, live=True, mounted=True, partitions=[dict(parttype=esp, fstype='vfat', path='/dev/sda1', label='')]),
             dict(base, path='/dev/sdb', size=8 * pi.GIB, model='Good Stick'),
             dict(base, path='/dev/sdc', size=8 * pi.GIB, mounted=True),
             dict(base, path='/dev/sdd', size=8 * pi.GIB, readonly=True),
             dict(base, path='/dev/sde', size=1 << 20),
             dict(base, path='/dev/mmcblk0', size=8 * pi.GIB, tran=None, partitions=[dict(parttype=esp, fstype='vfat', path='/dev/mmcblk0p1', label='')]),
             dict(base, path='/dev/sdf', size=8 * pi.GIB)]
    keep = {'/dev/sdb': '', '/dev/mmcblk0': 'early'}

    def why(dev):
        if dev == '/dev/sdf':
            raise OSError(5, 'Input/output error')
        return keep[dev]
    saved = pi.list_disks, pi.stick.why_not_keep, pi.have, pi.keymap_exists, os.path.isfile
    pi.list_disks, pi.stick.why_not_keep, pi.have, pi.keymap_exists = lambda: disks, why, lambda t: True, lambda n: True
    os.path.isfile = lambda p: True
    try:
        got = {d['path']: pi.stick_state(d) for d in disks}
        check(got['/dev/vda'] is None and got['/dev/sde'] is None, 'a disk that is no stick, and a stick of 1 MiB, are not offered')
        check([got[p]['why'] for p in ('/dev/sda', '/dev/sdb', '/dev/sdc', '/dev/sdd', '/dev/mmcblk0', '/dev/sdf')] == ['live', '', 'mounted', 'readonly', 'early', 'error'],
              'what speaks against a stick is named: %r' % {p: s and s['why'] for p, s in got.items()})
        check(got['/dev/sda']['boots'] and got['/dev/mmcblk0']['boots'] and not got['/dev/sdb']['boots'], 'a stick that computers can be started from is recognized')

        plan = dict(disk='/dev/vda', layout='wipe', encrypt=True, unlock='stick', stick=dict(path='/dev/sdb', erase=False), code=pi.stick.new_code(), hostname='privos', language='de',
                    keymap='de-latin1', kb_layout='de', timezone='Europe/Berlin', root_password='secret1', user_password='secret1', firmware='bios')

        def says(**kw):
            try:
                pi.check_plan(pi.normalize(plan | kw))
                return ''
            except pi.InstallError as e:
                return str(e)
        check(says() == '', 'a stick alone needs no passphrase: %s' % says())
        check('8 characters' in says(unlock='both') and says(unlock='both', passphrase='long enough') == '', 'a stick and a passphrase: the passphrase has to be there')
        check('unknown way' in says(unlock='nothing'), 'an unknown way to open the disk is refused')
        check('emergency code' in says(code='') and 'emergency code' in says(code='aaaa-bbbb') and 'emergency code' in says(code=plan['code'].upper()),
              'without a proper emergency code nothing begins')
        for path, erase, word in (('/dev/sda', True, 'running now'), ('/dev/sdc', True, 'in use'), ('/dev/sdd', True, 'read-only'), ('/dev/sdf', True, 'cannot be read'),
                                  ('/dev/vda', True, 'choose the USB stick'), ('/dev/sde', True, 'choose the USB stick'), ('/dev/mmcblk0', False, 'has to be erased'),
                                  (None, False, 'choose the USB stick'), ('/dev/nothere', False, 'not found')):
            check(word in says(stick=dict(path=path, erase=erase)), 'the stick %s: %s' % (path, says(stick=dict(path=path, erase=erase))))
        check(says(stick=dict(path='/dev/mmcblk0', erase=True)) == '', 'a stick without room for the key is fine when it may be erased')
        check('installed on' in says(disk='/dev/sdb'), 'the disk PrivOS goes to cannot be its key')
        check('automatic partitioning' in says(layout='manual'), 'not with partitions made by hand')

        text = '\n'.join(pi.describe(plan))
        check('key stick /dev/sdb (8.0 GiB, Good Stick), or with the emergency code' in text and 'files on this stick stay' in text and plan['code'] not in text,
              'the plan says which stick is the key and that its files stay')
        text = '\n'.join(pi.describe(plan | dict(unlock='both', passphrase='long enough', stick=dict(path='/dev/mmcblk0', erase=True))))
        check('and the passphrase' in text and 'ERASE everything on this stick' in text and 'long enough' not in text, '... and that the other one is erased')
    finally:
        pi.list_disks, pi.stick.why_not_keep, pi.have, pi.keymap_exists, os.path.isfile = saved


def text_stick_tests():
    """The questions of the text installer, with answers from a list."""
    import privos_install_text as tx
    listing = {'disks': [dict(path='/dev/vda', size=20 << 30, model='', stick=None),
                         dict(path='/dev/sda', size=16 << 30, model='Medium', stick=dict(why='live', boots=True)),
                         dict(path='/dev/sdb', size=8 << 30, model='Good', stick=dict(why='', boots=False)),
                         dict(path='/dev/sdc', size=8 << 30, model='Old', stick=dict(why='early', boots=False)),
                         dict(path='/dev/sdd', size=8 << 30, model='New', stick=dict(why='empty', boots=False))]}
    import builtins
    said, saved = [], (tx.lang, tx.ask, tx.password, tx.I.backend, tx.I.stick.new_code, builtins.print)
    tx.I.backend = lambda *a, **k: (0, json.dumps(listing))
    tx.password = lambda what, least: 'long enough'
    tx.I.stick.new_code = lambda: '2222-3333-4444-5555-6666-7777'

    def go(lang, *answers):
        answers, plan = list(answers), dict(disk='/dev/vda')
        tx.lang = lang

        def ask(q):
            said.append(q)
            return answers.pop(0)
        tx.ask = ask
        builtins.print = lambda *a, **k: said.append(' '.join(map(str, a)))
        try:
            tx.crypt(plan)
        finally:
            builtins.print = saved[-1]
        return plan if not answers else dict(plan, left=answers)
    try:
        check(go('de', '1') == dict(disk='/dev/vda'), 'text installer: no encryption')
        check(go('de', '2') == dict(disk='/dev/vda', encrypt=True, unlock='phrase', passphrase='long enough'), 'text installer: a passphrase')
        del said[:]
        got = go('de', '3', '2', 'n', '2222-3333-4444-5555-6666-7776', ' 2222 3333-4444 5555 6666 7777')
        check(got == dict(disk='/dev/vda', encrypt=True, unlock='stick', stick=dict(path='/dev/sdb', erase=False), code='2222-3333-4444-5555-6666-7777'),
              'text installer: a stick whose files stay, the code typed wrong and right: %r' % got)
        check(sum('2222-3333-4444-5555-6666-7777' in x for x in said) == 1 and any('nicht der Code' in x for x in said), '... the code is shown, a wrong one is named')
        got = go('en', '4', '3', 'n', '3', 'y', '222233334444555566667777')
        check(got == dict(disk='/dev/vda', encrypt=True, unlock='both', stick=dict(path='/dev/sdc', erase=True), code='2222-3333-4444-5555-6666-7777', passphrase='long enough'),
              'text installer: a stick that has to be erased is only taken after a yes; with a passphrase: %r' % got)
        got = go('en', '3', '4', '222233334444555566667777')
        check(got.get('stick') == dict(path='/dev/sdd', erase=True), 'text installer: an empty stick is set up without a question: %r' % got)
    finally:
        tx.lang, tx.ask, tx.password, tx.I.backend, tx.I.stick.new_code, builtins.print = saved


def end_tests():
    """the last page says: take the medium out, then restart. How it does that (start.py, end()), with the medium still there and without it"""
    import privos_install_text as tx
    S = tx.I.S
    saved = S.medium, S.medium_out, S.take_out, S.LIBC, S.subprocess.run, S.os.sync
    did = []

    class Kernel:
        @staticmethod
        def reboot(what):
            did.append('kernel %x' % what)
            raise SystemExit                                # (it does not come back)

    def go(dev, out, opens, what, installed):
        del did[:]
        S.medium, S.medium_out, S.take_out = lambda: dev, lambda d: out, lambda d: did.append('open') or opens
        try:
            S.end(what, installed)
        except SystemExit:
            pass
        return did[:]
    S.LIBC, S.subprocess.run, S.os.sync = Kernel, lambda cmd, **k: did.append(' '.join(cmd[-2:]).split('/')[-1]), lambda: did.append('sync')
    try:
        for args, want in ((('8:0', False, None, 'restart', True), ['systemctl reboot']), (('8:0', True, None, 'restart', True), ['sync', 'kernel 1234567']),
                           (('8:3', True, None, 'poweroff', False), ['sync', 'kernel 4321fedc']), (('11:0', False, True, 'restart', True), ['open', 'sync', 'kernel 1234567']),
                           (('11:0', False, False, 'restart', True), ['open', 'systemctl reboot']), (('11:0', False, True, 'poweroff', False), ['systemctl poweroff']),
                           (('11:0', True, None, 'poweroff', True), ['sync', 'kernel 4321fedc']), (('0:30', False, None, 'restart', True), ['systemctl reboot'])):
            check(go(*args) == want, 'the end of the installer, %s: %s' % (args, did))
    finally:
        S.medium, S.medium_out, S.take_out, S.LIBC, S.subprocess.run, S.os.sync = saved
    check(not S.medium_out('') and not S.medium_out('0:30') and S.medium_out('8:4095'), 'a stick that is not there any more')


def main():
    with tempfile.TemporaryDirectory(prefix='instunit-', dir=os.environ.get('FLASH_TMP')) as d:
        esp_tests(d)
        pmbr_tests(d)
        efi_tests(d)
    stick_tests()
    text_tests()
    text_stick_tests()
    end_tests()
    print('installunittest: %d problem(s)' % len(bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
