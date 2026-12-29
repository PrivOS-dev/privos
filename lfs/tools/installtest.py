#!/usr/bin/env python3
"""Installer test: the live image installs itself onto a second disk, then ONLY that disk is booted.

    python3 -I tools/installtest.py IMAGE OUTDIR [scenario ...]

IMAGE may be the ISO (its name ends in .iso): the live system then starts from a DVD drive, or, with IT_STICK=1, from a USB stick, and installs with what is on
the ISO (with an image, the installer of the source tree is put into the live system first). What is on the disk afterwards must be PrivOS as the ISO holds it.

scenarios (default: all):
  bios-crypt    live: SeaBIOS, target: blank virtio disk, "erase the disk" with an encrypted root: the initramfs asks for the passphrase
                (a wrong one first), the system comes up on /dev/mapper/privos-root, and nothing written afterwards is readable on the disk
  uefi-crypt    the same with OVMF and an NVMe disk, booted with the UEFI boot entry the installer wrote
  bios-both     a USB stick and a passphrase together open the disk; the stick has no room for the key and is erased (the rest about key sticks:
                tools/keysticktest.py)
  bios-wipe     live: SeaBIOS, target: blank virtio disk, "erase the disk"; booted afterwards with BIOS and (portable install) UEFI
  uefi-wipe     live: OVMF, target: NVMe disk with an old GPT whose protective MBR has the boot flag (as a disk that held an rc1 image),
                "erase the disk" (+ swap partition); booted with the UEFI boot entry the installer wrote (the OVMF variables are kept)
                and again with fresh variables (the fallback path \\EFI\\BOOT\\BOOTX64.EFI)
  uefi-free     live: OVMF, target: SATA disk that already has a "Windows" (EFI partition with a fake boot manager and a fake systemd-boot,
                MSR, data partition), a protective MBR with the boot flag, and free space: "use the free space"; the old partitions must
                be bit-identical afterwards, the GRUB menu must offer Windows AND systemd-boot, and choosing each must start its fake
  uefi-manual   live: OVMF, target: partitions made before (EFI kept, root + home formatted) under a protective MBR with the boot flag
  bios-manual   live: SeaBIOS, target: MS-DOS partition table with one active partition (GRUB goes into the gap after the MBR); the
                active flag must still be there afterwards
  errors        plans that must be refused (nothing is written)
  text-bios     live: SeaBIOS, the installer in the plain text console (privos-install text), German; encrypted, with a USB stick as the key
  text-uefi     the same with OVMF: the lines about the boot entry (first in the order; F11) are printed before the restart question

After every installation the protective MBR of a GPT target must pass tools/pmbrcheck.py (boot flag clear, one entry, valid headers).
In every UEFI scenario the done event of the installer says where the "PrivOS" boot entry ended up in the firmware's BootOrder (read back after
it was written): first, and the BootOrder the live system reports afterwards agrees with it and keeps the entries that were there before in
their order. In uefi-free another system's entry is first before the installation (the installer must still put PrivOS in front of it).

The target is always a sparse file next to the image copy; the network card cannot reach outside (restrict=on).
Needs on the host: sfdisk, mkfs.vfat, mtools, QEMU/OVMF (as the other tests). While dosfstools is not part of the image,
the host's mkfs.fat is put into the live VM (SHIM_MKFS). IT_KEEP=1 keeps the disks of a run."""
import concurrent.futures
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from vmdrive import VM, LFS            # noqa: E402
import pmbrcheck                       # noqa: E402

PW = 'privos-test-only-1'               # throwaway passwords of these test disks
UPW = 'user-test-only-1'
SHIM_MKFS = bool(os.environ.get("IT_SHIM"))        # default: the installer must format the EFI partition itself (make_fat32)
GUID_ESP = 'C12A7328-F81F-11D2-BA4B-00A0C93EC93B'
GUID_MSR = 'E3C9E316-0B5C-4DB8-817D-F92DF00215AE'
GUID_WIN = 'EBD0A0A2-B9E5-4433-87C0-68B6B72699C7'
GUID_LINUX = '0FC63DAF-8483-4772-8E79-3D69D8477DE4'
MIB = 1 << 20


def sh_host(*cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw).stdout


def log(msg):
    print(msg, flush=True)


# ------------------------------------------------------------------------------------------------ host side: disks
def fat_into(img, start_sector, size_mib, label, files):
    """A FAT32 file system inside an image file at start_sector, with files {path: bytes}. Made as a file of its own and copied in:
    `mkfs.vfat --offset` gives small partitions 4 KiB clusters, so the "FAT32" has fewer than 65525 clusters - firmware (and every strict
    reader) takes that for FAT16 and cannot read it (OVMF: "Not Found")."""
    part = img + '.fat'
    with open(part, 'wb') as f:
        f.truncate(size_mib * MIB)
    sh_host('mkfs.vfat', '-F', '32', '-n', label, part)
    env = dict(os.environ, MTOOLS_SKIP_CHECK='1')
    made = set()
    for path, data in files.items():
        parts = path.split('/')
        for i in range(1, len(parts)):
            d = '/'.join(parts[:i])
            if d not in made:
                subprocess.run(['mmd', '-i', part, '::' + d], check=True, env=env, capture_output=True)
                made.add(d)
        tmp = img + '.tmp'
        open(tmp, 'wb').write(data)
        subprocess.run(['mcopy', '-i', part, tmp, '::' + path], check=True, env=env, capture_output=True)
        os.remove(tmp)
    with open(part, 'rb') as src, open(img, 'r+b') as dst:
        dst.seek(start_sector * 512)
        shutil.copyfileobj(src, dst)
    os.remove(part)


def fake_efi(text, out):
    """A real EFI program that prints `text` and stops (a stand-in for the Windows boot manager). Built with the image's grub-mkimage."""
    open(LFS + '/tmp/fake.cfg', 'w').write('echo %s\nsleep 30\nhalt\n' % text)
    subprocess.run(['unshare', '--map-root-user', '--map-auto', '--mount', '--pid', '--fork', '--kill-child', 'bash', '-c',
                    'exec chroot "$0" /usr/bin/env -i PATH=/usr/bin:/usr/sbin HOME=/root grub-mkimage -O x86_64-efi -d /usr/lib/grub/x86_64-efi '
                    '-o /tmp/fake.efi -p /nonexistent -c /tmp/fake.cfg echo sleep halt', LFS], check=True, capture_output=True)
    shutil.copyfile(LFS + '/tmp/fake.efi', out)
    return open(out, 'rb').read()


def table(img):
    return json.loads(sh_host('sfdisk', '-J', img))['partitiontable']['partitions']


def part_hash(img, q):
    """sha256 of the first and the last 4 MiB of a partition (or all of it when it is smaller)."""
    start, size = q['start'] * 512, q['size'] * 512
    n = min(size, 4 * MIB)
    with open(img, 'rb') as f:
        out = []
        for off in (start, start + size - n):
            f.seek(off)
            out.append(hashlib.sha256(f.read(n)).hexdigest())
    return out


def set_pmbr_flag(img):
    """The boot flag (0x80) on the protective MBR entry, as a disk that once held a 0.1.0-rc1 image has it. Strict (older EDK2) firmware ignores
    such a disk; PrivOS must not leave it so."""
    with open(img, 'r+b') as f:
        f.seek(446)
        f.write(b'\x80')


def prep_flagged(img, outdir):
    """A 12 GiB disk with an old GPT (one partition) and the boot flag on its protective MBR: "erase the disk" must end without the flag."""
    sh_host('truncate', '-s', '12G', img)
    subprocess.run(['sfdisk', '-q', img], input='label: gpt\nstart=1MiB, size=2GiB, type=%s, name="PrivOS"\n' % GUID_LINUX, text=True, check=True, capture_output=True)
    set_pmbr_flag(img)
    return {}


def prep_free(img, outdir):
    """A 40 GiB disk that looks like a Windows PC: EFI partition (100 MiB), MSR, a 20 GiB data partition, free space after it. Next to
    Windows' boot manager the EFI partition holds a systemd-boot (as another Linux would have put it there); the protective MBR has the boot flag."""
    sh_host('truncate', '-s', '40G', img)
    subprocess.run(['sfdisk', '-q', img], input='''label: gpt
start=2048, size=100MiB, type=%s, name="EFI system partition"
size=16MiB, type=%s, name="Microsoft reserved partition"
size=20GiB, type=%s, name="Basic data partition"
''' % (GUID_ESP, GUID_MSR, GUID_WIN), text=True, check=True, capture_output=True)
    efi = fake_efi('FAKE-WINDOWS-BOOT-MANAGER-STARTED', os.path.join(outdir, 'fake-bootmgfw.efi'))
    sd = fake_efi('FAKE-SYSTEMD-BOOT-STARTED', os.path.join(outdir, 'fake-systemd-bootx64.efi'))
    fat_into(img, 2048, 100, 'SYSTEM', {'EFI/Microsoft/Boot/bootmgfw.efi': efi, 'EFI/Boot/bootx64.efi': efi, 'EFI/systemd/systemd-bootx64.efi': sd})
    set_pmbr_flag(img)
    t = table(img)
    with open(img, 'r+b') as f:                       # random data at both ends of the "Windows" partition
        for off in (t[2]['start'] * 512, (t[2]['start'] + t[2]['size']) * 512 - 4 * MIB):
            f.seek(off)
            f.write(os.urandom(4 * MIB))
    return {'table': t, 'hash': [part_hash(img, q) for q in t], 'fake_efi': efi, 'fake_systemd': sd}


def prep_manual_uefi(img, outdir):
    """256 MiB EFI partition (formatted, holds an old file), 12 GiB root and 4 GiB home partition (empty, not formatted)."""
    sh_host('truncate', '-s', '20G', img)
    subprocess.run(['sfdisk', '-q', img], input='''label: gpt
start=1MiB, size=256MiB, type=%s, name="my efi"
size=12GiB, type=%s, name="my root"
size=4GiB, type=%s, name="my home"
''' % (GUID_ESP, GUID_LINUX, GUID_LINUX), text=True, check=True, capture_output=True)
    fat_into(img, 2048, 256, 'MYESP', {'README.TXT': b'old data on the EFI partition\n'})
    set_pmbr_flag(img)                                # nothing partitions this disk during the installation: only the installer's own fix can clear it
    return {}


def prep_manual_dos(img, outdir):
    sh_host('truncate', '-s', '14G', img)
    subprocess.run(['sfdisk', '-q', img], input='label: dos\nstart=1MiB, size=12GiB, type=83, bootable\n', text=True, check=True, capture_output=True)
    return {}


# ------------------------------------------------------------------------------------------------ the VM side
def payload(path, plan, own=True, more=()):
    """what goes into the live system: the plan, more files {name: bytes}, and (own) the installer as it is in the source tree"""
    with tarfile.open(path, 'w') as t:
        def add(name, data, mode=0o644):
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode, ti.mtime, ti.uname, ti.gname = len(data), mode, int(time.time()), 'root', 'root'
            t.addfile(ti, io.BytesIO(data))
        add('root/plan.json', json.dumps(plan).encode())
        for name, data in dict(more).items():
            add(name, data)
        if not own:
            return
        add('usr/lib/privos/install/privos_install.py', open(ROOT + '/branding/install/privos_install.py', 'rb').read())
        add('usr/lib/privos/keystick/stick.py', open(ROOT + '/branding/keystick/stick.py', 'rb').read())
        add('usr/lib/privos/install/grub.cfg.in', open(ROOT + '/branding/install/grub.cfg.in', 'rb').read())
        add('usr/lib/privos/install/privos_install_text.py', open(ROOT + '/branding/install/privos_install_text.py', 'rb').read())
        add('usr/lib/privos/ui/install_ui.py', open(ROOT + '/branding/ui/install_ui.py', 'rb').read())
        if SHIM_MKFS:
            add('usr/sbin/mkfs.fat', open('/usr/bin/mkfs.fat', 'rb').read(), 0o755)


# one-liners for the live system's console: BootOrder as the firmware reports it, and an entry of "another system" in front of it
READ_ORDER = ("python3 -c \"import struct;G='8be4df61-93ca-11d2-aa0d-00e098032b8c';b=open('/sys/firmware/efi/efivars/BootOrder-'+G,'rb').read()[4:];"
              "print('ORDER',' '.join('%04X'%x for x in struct.unpack('<%dH'%(len(b)//2),b)))\"")
ADD_FOREIGN = ("python3 -c \"import os,struct,subprocess;G='8be4df61-93ca-11d2-aa0d-00e098032b8c';V='/sys/firmware/efi/efivars/';"
               "w=lambda n,b:os.write(os.open(V+n+'-'+G,os.O_WRONLY|os.O_CREAT),struct.pack('<I',7)+b);o=open(V+'BootOrder-'+G,'rb').read()[4:];"
               "subprocess.run(['chattr','-i',V+'BootOrder-'+G],stderr=subprocess.DEVNULL);"      # efivarfs: the order may be immutable until it is made writable
               # the kernel checks what is written to Boot####: a description and a well-formed device path that ends with an end node
               "p='EFI/fake/fake.efi'.encode('utf-16le')+bytes(2);dp=struct.pack('<BBH',4,4,4+len(p))+p+struct.pack('<BBH',127,255,4);"
               "w('Boot0010',struct.pack('<IH',1,len(dp))+'Fake Linux'.encode('utf-16le')+bytes(2)+dp);w('BootOrder',struct.pack('<H',16)+o);print('FOREIGN-OK')\"")


def boot_order(box):
    """BootOrder as the live system's firmware reports it: ['0000', '0010', ...]; None when it cannot be read."""
    m = re.search(r'ORDER ([0-9A-F ]*)', box.sh(READ_ORDER))
    return m.group(1).split() if m else None


def check_boot_event(lines, sc, res, order_after):
    """The done event of the backend says where the UEFI boot entry ended up (read back from the firmware after it was written)."""
    if sc.get('text'):                               # the text installer prints its own lines about the boot entry (German here)
        said = [l for l in lines if 'Starteintrag' in l]
        res['boot_lines'] = said
        if sc['live_fw'] == 'bios':
            if said:
                res['problems'].append('the text installer talks about a boot entry on a BIOS installation: %r' % said)
        else:
            if not any('an erster Stelle' in l for l in said) or not any('F11' in l for l in lines):
                res['problems'].append('the text installer does not say that the boot entry is first and how to pick PrivOS: %r' % said)
            before = res.get('order_before')
            if order_after is None or before is None or order_after[1:] != before or order_after[0] in before:
                res['problems'].append('boot order before %r, after %r: PrivOS is not in front of the others' % (before, order_after))
        return
    ev = [l for l in lines if '"event": "done"' in l]
    try:
        boot = json.loads(ev[-1][ev[-1].index('{'):]).get('boot') if ev else None
    except ValueError:
        boot = None
    res['boot_event'] = boot
    if sc['live_fw'] == 'bios':
        if boot is not None:
            res['problems'].append('a BIOS installation reports a boot entry: %r' % boot)
        return
    if not boot or boot.get('position') != 1 or not boot.get('order') or boot['order'][0] != str(boot.get('entry', ''))[4:]:
        res['problems'].append('the done event does not say that the PrivOS boot entry is first: %r' % boot)
        return
    if order_after != boot['order']:
        res['problems'].append('the boot order of the live system (%r) differs from the one in the done event (%r)' % (order_after, boot['order']))
    before = res.get('order_before')
    if sc.get('foreign_entry') and (before or [''])[0] != '0010':
        res['problems'].append('the test did not put another system first: %r' % before)
    if before is not None and boot['order'][1:] != before:
        res['problems'].append('the other boot entries changed: before %r, after %r' % (before, boot['order'][1:]))


def extra_drive(img, ident, bus, serial, readonly=False):
    ro = ',readonly=on' if readonly else ''
    base = ['-drive', 'file=%s,if=none,id=%s,format=raw%s' % (img, ident, ro)]
    if bus == 'virtio':
        return base + ['-device', 'virtio-blk-pci,drive=%s,serial=%s' % (ident, serial)]
    if bus == 'nvme':
        return base + ['-device', 'nvme,drive=%s,serial=%s' % (ident, serial)]
    if bus == 'sata':
        return base + ['-device', 'ich9-ahci,id=ahci-%s' % ident, '-device', 'ide-hd,drive=%s,bus=ahci-%s.0,serial=%s' % (ident, ident, serial)]
    raise ValueError(bus)


def make_stick(img, table, mib=96, files=()):
    """a USB stick; table: input for sfdisk, or None: empty; files: [(name, text)] in the FAT file system of its first partition"""
    with open(img, 'wb') as f:
        f.truncate(mib << 20)
    if table:
        subprocess.run(['sfdisk', '-q', img], input=table, text=True, check=True, capture_output=True)
    if files:
        start = globals()['table'](img)[0]['start']
        sh_host('mkfs.fat', '-F', '32', '--offset', str(start), img, str((mib - 4) << 10))
        for name, text in files:
            subprocess.run(['mcopy', '-i', '%s@@%d' % (img, start * 512), '-', '::' + name], input=text.encode(), check=True, capture_output=True)


def stick_args(*imgs, controller=True):
    """USB sticks that can be pulled out: device_del usbkN, and device_add with plug(N)"""
    out = ['-device', 'qemu-xhci,id=xhci'] if controller else []
    for i, img in enumerate(imgs):
        out += ['-blockdev', 'driver=raw,node-name=k%d,file.driver=file,file.filename=%s' % (i + 1, img)]
    return out


def plug(n):
    return 'usb-storage,drive=k%d,bus=xhci.0,id=usbk%d,serial=keystick%d,removable=on' % (n, n, n)


class Box:
    """A VM with the usual helpers (commands with filtered output)."""
    def __init__(self, vm, host='privos'):
        self.vm, self.host = vm, host              # the installed system has the host name from the plan

    def sh(self, c, t=60):
        return self.vm.run(c, t, prompt=r'(?:root|user)@[\w.-]+:[^\n]*[#$] $')

    def login(self, user, pw):
        vm = self.vm
        vm.buf = ''
        vm.send('\r')
        if not vm.expect(r'%s login:' % re.escape(self.host), 60):
            return False
        vm.buf = ''
        vm.send(user + '\r')
        if not vm.expect(r'[Pp]assword:|Passwort:', 20):
            return False
        vm.buf = ''
        vm.send(pw + '\r')
        ok = vm.expect(r'%s@[\w.-]+:' % user, 40)
        if ok:
            self.sh('stty cols 250')
        return ok


def run_text_install(vm, plan):
    """Answers the questions of `privos-install text` on the serial console (German, defaults for keyboard, zone, disk, method).
    -> (ok, interesting lines, seconds)"""
    t0 = time.time()
    vm.buf = ''
    vm.send('privos-install text\r')
    steps = [(r'Language / Sprache[\s\S]*empty = \[1\]\): ', '2'),            # Deutsch
             (r'Tastaturlayout[\s\S]*leer = \[\d+\]\): ', ''),
             (r'Zeitzone[\s\S]*leer = \[\d+\]\): ', ''),
             (r'Festplatte für die Installation[\s\S]*leer = \[\d+\]\): ', ''),
             (r'Wie installieren\?[\s\S]*leer = \[\d+\]\): ', ''),
             *([(r'Festplattenverschlüsselung[\s\S]*leer = \[1\]\): ', '')] if not plan.get('encrypt') else
               [(r'Festplattenverschlüsselung[\s\S]*leer = \[1\]\): ', '3'), (r'Schlüssel-Stick[\s\S]*leer = \[\d+\]\): ', ''), (r'Den Stick löschen\? [^\n]*\[j/N\] ', ''),
                (r'Tippe den Code zur Kontrolle von deinem Zettel ab: ', lambda text: re.findall(r'^\s+((?:[a-z0-9]{4}-){5}[a-z0-9]{4})\s*$', text, re.M)[-1])]),
             (r'Computername \[privos\]: ', plan['hostname']),
             (r'Passwort für root: ', plan['root_password']), (r'Passwort wiederholen: ', plan['root_password']),
             (r'Passwort für user: ', plan['user_password']), (r'Passwort wiederholen: ', plan['user_password']),
             (r'Tippe JA \(Großbuchstaben\) zum Starten: ', 'JA')]
    lines = []
    for pat, answer in steps:
        if not vm.expect(pat, 60):
            return False, ['no prompt for %r; serial tail: %s' % (pat, vm.clean()[-600:])], round(time.time() - t0)
        if callable(answer):
            answer = answer(vm.clean())
        vm.buf = ''
        vm.send(answer + '\r')
    if not vm.expect(r'PrivOS ist installiert|Die Installation ist fehlgeschlagen', 1500):
        return False, ['no end of the installation; tail: ' + vm.clean()[-600:]], round(time.time() - t0)
    asked = vm.expect(r'Jetzt neu starten\? \[J/n\] ', 20)
    text = vm.clean()
    lines = [l for l in text.split('\n') if l.strip()]
    ok = 'PrivOS ist installiert' in text
    if asked:
        vm.buf = ''
        vm.send('n\r')
        time.sleep(1)
    return ok, [l[:300] for l in lines[-40:]], round(time.time() - t0)


def run_install(box):
    """Runs privos-install in the live VM and waits for it. -> (ok, interesting log lines, seconds)"""
    box.sh('(setsid sh -c "privos-install apply - < /root/plan.json > /root/install.log 2>&1; echo EXIT=\\$? >> /root/install.log" '
           '< /dev/null > /dev/null 2>&1 &)')
    t0 = time.time()
    while time.time() - t0 < 1500:
        time.sleep(6)
        if 'EXIT=' in box.sh('tail -n 2 /root/install.log 2>&1', 30):
            break
    lines = box.sh('grep -v \'"progress"\' /root/install.log | cut -c1-400', 60).split('\n')
    return any('"event": "done"' in l for l in lines), lines, round(time.time() - t0)


def usr_sums(iso):
    """a list for `sha256sum -c`: every file below /usr of the PrivOS on the ISO (without what Python writes for itself)"""
    with tempfile.TemporaryDirectory(prefix='tmp-usrsums-', dir=os.path.dirname(iso)) as d:
        sh_host('xorriso', '-osirrox', 'on', '-indev', iso, '-extract', '/privos/system.squashfs', d + '/s')
        sh_host('unsquashfs', '-q', '-n', '-no-xattrs', '-d', d + '/x', d + '/s', 'usr')
        sh_host('chmod', '-R', 'u+rwX', d)
        files = [os.path.relpath(os.path.join(dp, f), d + '/x') for dp, _, fn in os.walk(d + '/x') for f in fn if not f.endswith('.pyc')]
        files = sorted(f for f in files if not os.path.islink(d + '/x/' + f))

        def line(f):
            with open(d + '/x/' + f, 'rb') as h:
                return '%s  %s\n' % (hashlib.file_digest(h, 'sha256').hexdigest(), f)
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            return ''.join(pool.map(line, files)).encode()


def find_target(box):
    names = {}
    for l in box.sh('lsblk -dno NAME,SERIAL').split('\n'):
        f = l.split()
        if len(f) == 2:
            names[f[1]] = f[0]
    return names


def verify_installed(box, plan, fw, res, label, live):
    """Looks at a booted, freshly installed system."""
    prob, g, info = res['problems'], box.sh, {}
    info['root'] = g('findmnt -no SOURCE,FSTYPE,OPTIONS /')
    info['cmdline'] = g('cat /proc/cmdline')
    info['fw'] = g('[ -d /sys/firmware/efi ] && echo uefi || echo bios')
    info['host'] = g('cat /etc/hostname') + '|' + g('hostname')
    info['locale'] = g('cat /etc/locale.conf')
    info['vconsole'] = g('head -1 /etc/vconsole.conf')
    info['tz'] = g('readlink /etc/localtime')
    info['fstab'] = g('cat /etc/fstab | cut -c1-130')
    info['lsblk'] = g('lsblk -rno NAME,SIZE,FSTYPE,LABEL,PARTTYPENAME | tr "\\n" ";"')
    info['markers'] = g('ls /etc/privos | tr "\\n" " "')
    info['homes'] = g('stat -c "%n %U:%G %a" /home/user /home/guest /root | tr "\\n" ";"')
    info['kb_hypr'] = g('grep -c \'kb_layout *= *"%s"\' /home/user/.config/hypr/hyprland.lua' % plan['kb_layout'])
    info['kb_json'] = g('grep -c \'"layout": "%s"\' /home/user/.config/privos/settings.json' % plan['kb_layout'])
    info['state'] = g('systemctl is-system-running')
    info['failed'] = g('systemctl --failed --no-legend --plain | cut -d" " -f1 | tr "\\n" " "')
    info['passwd'] = g('(passwd -S root; passwd -S user) | cut -c1-30 | tr "\\n" ";"')
    info['boot'] = g('ls /boot | tr "\\n" " "')
    info['logs'] = g('ls /var/log | tr "\\n" " "')
    info['sshkeys'] = g('ls /etc/ssh | grep -c host_key')
    info['df'] = g('df -BM --output=size,used / | tail -1')
    info['dmesg_err'] = g('dmesg --level=err,crit,alert,emerg | cut -c1-140 | head -5')
    info['grubenv'] = g('grub-editenv /boot/grub/grubenv list; echo rc=$?; grep -c -- "--id privos" /boot/grub/grub.cfg').replace('\n', ' ')
    info['gfxmode'] = g('privos-gfxmode | head -2 | tr "\\n" "|"; systemctl is-enabled privos-gfxwatch.service')
    res[label] = info
    if info['fw'] != fw:
        prob.append('%s: booted in %s mode, wanted %s' % (label, info['fw'], fw))
    if plan.get('encrypt'):
        if 'root=/dev/mapper/privos-root' not in info['cmdline'] or 'rd.luks.uuid=' not in info['cmdline']:
            prob.append('%s: kernel command line of an encrypted root: %s' % (label, info['cmdline']))
        if not info['root'].startswith('/dev/mapper/privos-root'):
            prob.append('%s: / is not on the unlocked volume: %s' % (label, info['root']))
        info['luks'] = g('cryptsetup status privos-root | tr -s " " | tr "\\n" ";"')
        for need in ('type: LUKS2', 'cipher: aes-xts-plain64', 'discards'):
            if need not in info['luks']:
                prob.append('%s: cryptsetup status lacks "%s": %s' % (label, need, info['luks']))
        info['luks_dump'] = g('cryptsetup luksDump $(blkid -t TYPE=crypto_LUKS -o device | head -n 1) | grep -E "PBKDF|Cipher|Version" | tr -s " " | tr "\\n" ";"')
        if 'argon2id' not in info['luks_dump']:
            prob.append('%s: the key derivation is not argon2id: %s' % (label, info['luks_dump']))
    elif 'root=UUID=' not in info['cmdline']:
        prob.append('%s: kernel command line has no root=UUID=: %s' % (label, info['cmdline']))
    if info['host'] != '%s|%s' % (plan['hostname'], plan['hostname']):
        prob.append('%s: host name %s' % (label, info['host']))
    if info['locale'] != 'LANG=' + {'en': 'en_US.UTF-8', 'de': 'de_DE.UTF-8'}[plan['language']]:
        prob.append('%s: locale %s' % (label, info['locale']))
    if info['vconsole'] != 'KEYMAP=' + plan['keymap']:
        prob.append('%s: keymap %s' % (label, info['vconsole']))
    if info['tz'] != '/usr/share/zoneinfo/' + plan['timezone']:
        prob.append('%s: time zone %s' % (label, info['tz']))
    if 'growfs' in info['markers'] or 'live' in info['markers']:
        prob.append('%s: live-image markers were copied: %s' % (label, info['markers']))
    if info['homes'] != live['homes']:
        prob.append('%s: owners/modes of the homes differ from the live system: %s <> %s' % (label, info['homes'], live['homes']))
    if info['kb_hypr'] != '1' or info['kb_json'] != '1':
        prob.append('%s: keyboard layout %s not set up for the desktop (%s/%s)' % (label, plan['kb_layout'], info['kb_hypr'], info['kb_json']))
    if info['state'] not in ('running', 'degraded'):
        prob.append('%s: systemd state %s' % (label, info['state']))
    if info['failed']:
        prob.append('%s: failed units: %s' % (label, info['failed']))
    if info['passwd'].count(' P ') < 2:
        prob.append('%s: passwords not set: %s' % (label, info['passwd']))
    if info['sshkeys'] != '0':
        prob.append('%s: ssh host keys of the live system were copied' % label)
    for need in ('vmlinuz-privos', 'initramfs-privos.img', 'grub'):
        if need not in info['boot']:
            prob.append('%s: /boot lacks %s' % (label, need))
    for need in ('wtmp', 'btmp', 'lastlog', 'journal'):
        if need not in info['logs']:
            prob.append('%s: /var/log lacks %s' % (label, need))
    if 'rc=0' not in info['grubenv'] or not info['grubenv'].rstrip().endswith('5'):
        prob.append('%s: the boot loader environment block or the menu entry ids are wrong: %s' % (label, info['grubenv']))
    if 'Next start:    automatic' not in info['gfxmode'] or not info['gfxmode'].rstrip().endswith('enabled'):
        prob.append('%s: privos-gfxmode / privos-gfxwatch: %s' % (label, info['gfxmode']))


# what privos-unlock writes: the question, the question when the stick is in, that was wrong, it is open
ASKS = {'en': ('Passphrase of the disk:', 'Key stick found. Passphrase:', 'That does not open the disk', 'PrivOS starts'),
        'de': ('Passphrase der Festplatte:', 'Schlüssel-Stick gefunden. Passphrase:', 'Damit geht die Festplatte nicht auf', 'PrivOS startet')}


def unlock(vm, plan, res, name):
    """The initramfs of an encrypted install asks for the passphrase on the console: a wrong one first (it must be refused and ask
    again), then the right one. -> True when the volume was unlocked"""
    alone, with_stick, wrong, opened = ASKS[plan['language']]
    if plan.get('unlock') == 'stick':                 # nothing to type: the login prompt says whether it has worked
        return True
    ask = with_stick if plan.get('unlock') == 'both' else alone
    if not vm.expect(ask, 240):
        res['problems'].append('%s: the initramfs did not ask for the passphrase; serial tail: %s' % (name, vm.clean()[-600:]))
        return False
    res['early_' + name] = vm.clean()                 # what the firmware printed before: boot_target looks for the boot entry in it
    vm.buf = ''
    time.sleep(0.5)
    vm.send('not-the-passphrase-0\r')
    if not vm.expect(wrong, 90):
        res['problems'].append('%s: a wrong passphrase was not refused; serial tail: %s' % (name, vm.clean()[-600:]))
        return False
    if not vm.expect(ask, 60):
        res['problems'].append('%s: no second chance after a wrong passphrase; serial tail: %s' % (name, vm.clean()[-400:]))
        return False
    vm.buf = ''
    time.sleep(0.5)
    vm.send(plan['passphrase'] + '\r')
    if not vm.expect(opened, 60):
        res['problems'].append('%s: the right passphrase does not open the disk; serial tail: %s' % (name, vm.clean()[-600:]))
        return False
    res['luks_unlock_' + name] = 'wrong passphrase refused, right one accepted'
    return True


def boot_target(img, outdir, name, fw, bus, plan, res, live, vars_file=None, want_entry=False, extra=None):
    """Boots the installed disk alone and checks it. -> (Box, VM) or (None, VM)."""
    vm = VM(img, os.path.join(outdir, name), mem='2G', cpus=2, direct=False, firmware=fw, bus=bus, vars_file=vars_file, extra=extra,
            bootindex=False)       # the only disk: the firmware must find it itself (a bootindex would make OVMF drop the NVRAM entry)
    t0 = time.time()
    vm.start()
    host = plan['hostname']
    if plan.get('encrypt') and not unlock(vm, plan, res, name):
        return None, vm
    if not vm.expect(r'%s login:' % re.escape(host), 300):
        res['problems'].append('%s: no login prompt within 300 s' % name)
        res['serial_tail_' + name] = vm.clean()[-1800:]
        return None, vm
    res['boot_s_' + name] = round(time.time() - t0, 1)
    res['bds_' + name] = re.findall(r'BdsDxe: starting Boot\w+ "[^"]*"[^\n]{0,90}', res.pop('early_' + name, '') + vm.clean())
    if want_entry and not any('"PrivOS"' in b for b in res['bds_' + name]):
        res['problems'].append('%s: the firmware did not start the "PrivOS" boot entry: %r' % (name, res['bds_' + name]))
    box = Box(vm, host)
    if not box.login('root', plan['root_password']):
        res['problems'].append('%s: root cannot log in with the installer password' % name)
        return None, vm
    verify_installed(box, plan, fw, res, name, live)
    return box, vm


def user_login_check(box, plan, res, name):
    box.sh('exit', 4)
    time.sleep(1)
    if box.login('user', plan['user_password']):
        res[name + '_user'] = box.sh('id -un; echo $HOME')
        box.sh('exit', 4)
        time.sleep(1)
    else:
        res['problems'].append('%s: user cannot log in with the installer password' % name)
    box.login('root', plan['root_password'])


def scenario(image, outdir, name):
    """One installation and the boots after it. -> result dict."""
    sc = SCENARIOS[name]
    d = os.path.join(outdir, name)
    os.makedirs(d, exist_ok=True)
    res = {'scenario': name, 'ok': False, 'problems': []}
    iso, bus = image.endswith('.iso'), 'usb' if os.environ.get('IT_STICK') else 'cd'
    live = os.path.join(os.path.dirname(image), 'it-%s-live.%s' % (name, 'iso' if iso else 'img'))
    tgt = os.path.join(os.path.dirname(image), 'it-%s-target.img' % name)
    stick, usb = os.path.join(d, 'stick.img'), []
    vm = None
    try:
        subprocess.run(['cp', '--reflink=always', image, live], check=True)
        if sc.get('stick'):
            make_stick(stick, **sc['stick'])
            usb = [*stick_args(stick, controller=not (iso and bus == 'usb')), '-device', plug(1)]
        before = sc['prep'](tgt, d) if sc.get('prep') else None
        if not sc.get('prep'):
            sh_host('truncate', '-s', sc.get('size', '12G'), tgt)
        plan = dict(sc['plan'], root_password=PW, user_password=UPW)
        for k, v in dict(language='en', keymap='us', kb_layout='us', timezone='UTC', hostname=name.replace('-', '')).items():
            plan.setdefault(k, v)
        pl = os.path.join(d, 'payload.tar')
        payload(pl, dict(plan, disk='@TARGET@'), own=not iso, more={'root/usr.sums': usr_sums(image)} if iso else {})
        vm = VM(live, d, mem='3G', cpus=2, direct=False, firmware=sc['live_fw'], bus=bus if iso else 'virtio',
                extra=[*extra_drive(tgt, 't0', sc['bus'], 'target0'), *extra_drive(pl, 'pl', 'virtio', 'payload', True), *usb])
        box = Box(vm)
        vm.start()
        if not vm.expect(r'privos login:', 240):
            res['problems'].append('live system: no login prompt')
            res['serial_tail'] = vm.clean()[-1500:]
            return res
        if not vm.login_root(PW):
            res['problems'].append('live system: root login failed')
            return res
        box.sh('stty cols 250')
        names = find_target(box)
        if 'target0' not in names or 'payload' not in names:
            res['problems'].append('disks not found: %r' % names)
            return res
        t = names['target0']
        pn = lambda n: '/dev/%s%s%d' % (t, 'p' if t[-1].isdigit() else '', n)
        box.sh('tar -xf /dev/%s -C /' % names['payload'])
        box.sh("sed -i -e 's|@TARGET@|/dev/%s|' -e 's|@P1@|%s|' -e 's|@P2@|%s|' -e 's|@P3@|%s|' -e 's|@STICK@|/dev/%s|' /root/plan.json" % (t, pn(1), pn(2), pn(3), names.get('keystick1', '')))
        live_info = {'homes': box.sh('stat -c "%n %U:%G %a" /home/user /home/guest /root | tr "\\n" ";"')}
        if iso:                                                    # the live system says itself how far it is; the list of what has to be on the disk goes along in /opt
            box.sh('mkdir -p /opt && cp /root/usr.sums /opt/')
        res['live_disks'] = box.sh('lsblk -rno NAME,SIZE,TYPE,SERIAL | tr "\\n" ";"')
        if sc.get('errors'):
            return errors_scenario(box, res, names)
        if sc['live_fw'] == 'uefi':
            if sc.get('foreign_entry'):
                res['foreign_out'] = box.sh(ADD_FOREIGN)[-300:]
            res['order_before'] = boot_order(box)
        res['describe'] = box.sh('privos-install describe /root/plan.json | cut -c1-1200')
        ok, lines, secs = run_text_install(vm, plan) if sc.get('text') else run_install(box)
        res['install_s'] = secs
        res['install_log'] = [l[:300] for l in lines]
        if not ok:
            res['problems'].append('installation failed: ' + ' | '.join(lines[-3:]))
            return res
        res['live_after'] = box.sh('lsblk -rno NAME,SIZE,FSTYPE,LABEL,PARTTYPENAME /dev/%s | tr "\\n" ";"' % t)
        check_boot_event(lines, sc, res, boot_order(box) if sc['live_fw'] == 'uefi' else None)
        vm.close()
        vm = None
        check_pmbr(tgt, sc, res)
        if sc.get('after_install'):
            sc['after_install'](tgt, before, res)
        vf = os.path.join(d, 'OVMF_VARS.fd')                       # the variables the live VM's installer wrote its boot entry into
        for i, (fw, bus, keep) in enumerate(sc['boots']):
            label = 'boot%d-%s%s' % (i + 1, fw, '-nvram' if keep else '')
            box, vm = boot_target(tgt, d, label, fw, bus, plan, res, live_info, vars_file=vf if keep else None,
                                  want_entry=keep and fw == 'uefi', extra=usb)
            if box is None:
                break
            if i == 0 and iso:
                res['same'] = box.sh('cd /; sha256sum -c --quiet /opt/usr.sums 2>&1 | tail -n 5; wc -l < /opt/usr.sums; ls -d /run/initramfs/privos /etc/privos/live 2>/dev/null; rm -r /opt/usr.sums; echo', 300)
                if not re.fullmatch(r'\d{5}', res['same'].strip()):
                    res['problems'].append('/usr on the disk is not the one of PrivOS on the ISO: ' + res['same'][-300:])
            if i == 0:
                user_login_check(box, plan, res, label)
                res[label + '_shot'] = vm.shot('menu-' + label)
            if sc.get('on_boot'):
                sc['on_boot'](box, label, res)
            vm.close()
            vm = None
        if sc.get('final') and not res['problems']:
            sc['final'](tgt, d, res)
        res['ok'] = not res['problems']
    except Exception as e:
        import traceback
        res['problems'].append('exception: %r' % e)
        res['trace'] = traceback.format_exc()[-1500:]
    finally:
        if vm:
            vm.close()
        for f in (live, tgt):
            if os.path.exists(f) and not os.environ.get('IT_KEEP'):
                os.remove(f)
    return res


def errors_scenario(box, res, names):
    """Plans that must be refused: every one of them is described (nothing is written)."""
    tgt = '/dev/' + names['target0']
    live_disk = '/dev/vda'
    cases = {
        'live disk': dict(disk=live_disk, layout='wipe'),
        'short root password': dict(disk=tgt, layout='wipe', root_password='abc'),
        'bad host name': dict(disk=tgt, layout='wipe', hostname='bad name!'),
        'bad time zone': dict(disk=tgt, layout='wipe', timezone='../etc/passwd'),
        'unknown keymap': dict(disk=tgt, layout='wipe', keymap='nonexistent-map'),
        'bad layout string': dict(disk=tgt, layout='wipe', kb_layout='de";os.system("x'),
        'no such disk': dict(disk='/dev/nonexistent', layout='wipe'),
        'absurd swap': dict(disk=tgt, layout='wipe', swap_mib=99999),
        'manual without root': dict(disk=tgt, layout='manual', manual={}),
        'manual live partition': dict(disk=live_disk, layout='manual', manual={'root': live_disk + '3', 'format': ['root']}),
        'free space on a disk without a partition table is fine, but too small': dict(disk=tgt, layout='free', swap_mib=60000),
    }
    base = json.loads(box.sh('cat /root/plan.json'))
    res['errors'] = {}
    for title, change in cases.items():
        box.sh("cat > /root/e.json <<'EOT'\n%s\nEOT" % json.dumps(dict(base, **change)))
        out = box.sh('privos-install describe /root/e.json | cut -c1-300')
        res['errors'][title] = out
        if '"error"' not in out:
            res['problems'].append('plan "%s" was not refused: %s' % (title, out))
    res['disk_nodes'] = box.sh('lsblk -rno NAME %s | wc -l' % tgt)
    if res['disk_nodes'] != '1':
        res['problems'].append('the target disk was changed (%s device nodes)' % res['disk_nodes'])
    res['ok'] = not res['problems']
    return res


# ------------------------------------------------------------------------------------------------ scenario details
def check_pmbr(tgt, sc, res):
    """Right after the installation (the live VM is gone): the protective MBR of a GPT target is what strict firmware accepts (boot flag
    clear, one entry, valid headers: tools/pmbrcheck.py). An ordinary MBR keeps the active flag it had (scenario bios-manual)."""
    first = open(tgt, 'rb').read(512)
    res['pmbr_after'] = first[446:462].hex()
    if sc.get('keeps_active_flag'):
        if first[446] != 0x80 or first[450] != 0x83:
            res['problems'].append('the active flag of the ordinary MBR was changed: %s' % first[446:462].hex())
        return
    problems, _warnings, _info = pmbrcheck.check_path(tgt, strict_size=True)
    res['problems'] += ['protective MBR after the installation: ' + x for x in problems]


def after_free(tgt, before, res):
    """The old partitions must be identical (table and content); the new ones sit behind them."""
    t = table(tgt)
    res['table_after'] = [(q['node'].split('/')[-1], q['start'], q['size'], q['type'][:8]) for q in t]
    for a, b in zip(before['table'], t[:3]):
        if (a['start'], a['size'], a['type']) != (b['start'], b['size'], b['type']):
            res['problems'].append('an old partition changed: %r -> %r' % (a, b))
    if len(t) <= 3:
        res['problems'].append('no new partitions were made')
    for i in (1, 2):                              # the MSR and the data partition must be bit-identical (the EFI one gets files)
        if part_hash(tgt, t[i]) != before['hash'][i]:
            res['problems'].append('the content of old partition %d changed' % (i + 1))
    out = subprocess.run(['mdir', '-i', '%s@@%d' % (tgt, t[0]['start'] * 512), '-/', '-b', '::'], capture_output=True, text=True,
                         env=dict(os.environ, MTOOLS_SKIP_CHECK='1')).stdout.split()
    res['esp_files'] = [l for l in out if l.lower().endswith('.efi')]
    fallback = subprocess.run(['mcopy', '-n', '-i', '%s@@%d' % (tgt, t[0]['start'] * 512), '::/EFI/Boot/bootx64.efi', '-'], capture_output=True,
                              env=dict(os.environ, MTOOLS_SKIP_CHECK='1')).stdout
    if fallback != before['fake_efi']:
        res['problems'].append('the fallback loader of the other system (EFI/Boot/bootx64.efi) was overwritten')
    for need in ('::/EFI/Microsoft/Boot/bootmgfw.efi', '::/EFI/PrivOS/grubx64.efi', '::/EFI/systemd/systemd-bootx64.efi'):
        if not any(need.lower() == l.lower() for l in out):
            res['problems'].append('the EFI partition lacks %s' % need)
    sd = subprocess.run(['mcopy', '-n', '-i', '%s@@%d' % (tgt, t[0]['start'] * 512), '::/EFI/systemd/systemd-bootx64.efi', '-'], capture_output=True,
                        env=dict(os.environ, MTOOLS_SKIP_CHECK='1')).stdout
    if sd != before['fake_systemd']:
        res['problems'].append('the systemd-boot of the other system (EFI/systemd/systemd-bootx64.efi) was changed')


def on_free_boot(box, label, res):
    res['grub_cfg_windows'] = box.sh('grep -c "Windows Boot Manager" /boot/grub/grub.cfg')
    res['grub_timeout'] = box.sh('grep -E "^set (timeout|timeout_style)" /boot/grub/grub.cfg | tr "\\n" " "')
    if res['grub_cfg_windows'] != '1':
        res['problems'].append('the GRUB menu has no Windows entry')
    res['grub_cfg_systemd'] = box.sh('grep -c \'^ *menuentry "systemd-boot"\' /boot/grub/grub.cfg; grep -c "chainloader /EFI/systemd/systemd-bootx64.efi" /boot/grub/grub.cfg').replace('\n', ' ')
    if res['grub_cfg_systemd'] != '1 1':
        res['problems'].append('the GRUB menu has no (or more than one) systemd-boot entry: %s' % res['grub_cfg_systemd'])


def final_free(tgt, d, res):
    """Boot the installed disk, open the GRUB menu, pick "Windows Boot Manager" and, in a second boot, "systemd-boot": the fake boot
    manager of each must run (the entries come after PrivOS, safe, text, rescue and UEFI settings, in the order of the folder names)."""
    for name, downs, marker in (('windows', 5, 'FAKE-WINDOWS-BOOT-MANAGER-STARTED'), ('systemd', 6, 'FAKE-SYSTEMD-BOOT-STARTED')):
        vm = VM(tgt, os.path.join(d, 'free-' + name), mem='2G', cpus=2, direct=False, firmware='uefi', bus='sata',
                vars_file=os.path.join(d, 'OVMF_VARS.fd'))      # the firmware variables of the live VM: they hold the PrivOS boot entry
        try:
            vm.start()
            if not vm.expect(r'Windows Boot Manager', 90):         # drawn as soon as the menu is up (it waits 5 s)
                res['problems'].append('%s: no GRUB menu with a Windows entry' % name)
                res[name + '_serial_tail'] = vm.clean()[-600:]
                continue
            if name == 'systemd' and not vm.expect(r'systemd-boot', 15):         # the line after the Windows one
                res['problems'].append('the GRUB menu does not show a systemd-boot entry')
                continue
            for _ in range(downs):
                vm.key('down', 0.3)
            res[name + '_menu_shot'] = vm.shot(name + '-menu')
            vm.key('ret', 0.5)
            if not vm.expect(marker, 40):
                res['problems'].append('the %s entry did not start its fake boot manager' % name)
                res[name + '_serial_tail'] = vm.clean()[-800:]
        finally:
            vm.close()


MARKER = b'PRIVOS-CRYPT-TEST-MARKER-6d1f0c9e-7b3a-4e21-9a55-0c4b8e2f1d77'


def raw_count(path, needle, block=16 << 20):
    """How often `needle` occurs in a file (a disk image). Only the stretches that hold data are read (the images are sparse)."""
    n = 0
    fd = os.open(path, os.O_RDONLY)
    try:
        size = os.fstat(fd).st_size
        pos = 0
        while pos < size:
            try:
                pos = os.lseek(fd, pos, os.SEEK_DATA)
            except OSError:
                break                                    # no more data
            end = os.lseek(fd, pos, os.SEEK_HOLE)
            carry = b''                                  # the last bytes of the block before: a hit can sit across the border,
            while pos < end:                             # but never inside them alone (they are one byte short of a whole needle)
                chunk = os.pread(fd, min(block, end - pos), pos)
                if not chunk:
                    break
                n += (carry + chunk).count(needle)
                carry = chunk[-(len(needle) - 1):]
                pos += len(chunk)
            pos = end
        return n
    finally:
        os.close(fd)


def console_to_serial(tgt, before, res):
    """The installed system asks for the passphrase on /dev/console, which is the LAST console of the kernel command line: the
    screen (tty0), where a person sits. The test reads the serial port, so in this test copy the two change places (nothing else
    does). The boot partition is the third one; its files are changed with debugfs, without mounting anything."""
    spec = '%s?offset=%d' % (tgt, table(tgt)[2]['start'] * 512)
    cfg = subprocess.run(['debugfs', '-R', 'cat /grub/grub.cfg', spec], capture_output=True, text=True).stdout
    new = cfg.replace('console=ttyS0,115200 console=tty0', 'console=tty0 console=ttyS0,115200')
    if not cfg or new == cfg:
        res['problems'].append('grub.cfg of the encrypted install could not be read or has no console list: %r' % cfg[:200])
        return
    tmp = tgt + '.grub.cfg'
    with open(tmp, 'w') as f:
        f.write(new)
    out = subprocess.run(['debugfs', '-w', '-f', '/dev/stdin', spec], input='rm /grub/grub.cfg\nwrite %s /grub/grub.cfg\n' % tmp, capture_output=True, text=True)
    os.remove(tmp)
    check = subprocess.run(['debugfs', '-R', 'cat /grub/grub.cfg', spec], capture_output=True, text=True).stdout
    if 'console=tty0 console=ttyS0,115200' not in check:
        res['problems'].append('grub.cfg was not changed: %s %s' % (out.stdout[-200:], out.stderr[-200:]))


def on_crypt_boot(box, label, res):
    """write a recognisable text into the encrypted root and, for comparison, into the unencrypted /boot partition"""
    box.sh("echo %s > /root/marker.txt; echo %s > /boot/marker.txt; sync" % (MARKER.decode(), MARKER.decode()))
    res['crypt_fstab'] = box.sh('cat /etc/fstab | cut -c1-100 | tr "\\n" ";"')
    res['crypt_crypttab'] = box.sh('cat /etc/crypttab | cut -c1-120')
    res['crypt_free'] = box.sh('free -m | tr -s " " | tr "\\n" ";"')
    res['crypt_swaps'] = box.sh('cat /proc/swaps | tr -s " " | tr "\\n" ";"')
    other = box.sh("awk 'NR > 1 && $1 !~ /zram/ {print $1}' /proc/swaps | tr '\\n' ' '")
    if '/dev/zram' not in res['crypt_swaps'] or other.strip():
        res['problems'].append('%s: swap is not zram only (also: %s): %s' % (label, other, res['crypt_swaps']))
    box.sh('sync; sleep 1; sync')


def final_crypt(tgt, d, res):
    """Nothing written into the encrypted root may be readable on the disk. The same text in /boot (not encrypted) must be found
    exactly once: that proves the search works, and that the copy in the root is not there."""
    res['marker_count'] = raw_count(tgt, MARKER)
    if res['marker_count'] == 0:
        res['problems'].append('the text written to the unencrypted /boot is not found on the disk: the search does not work')
    elif res['marker_count'] > 1:
        res['problems'].append('the marker was found %d times on the disk: the text of the encrypted root is readable' % res['marker_count'])


SCENARIOS = {
    'bios-wipe': dict(live_fw='bios', bus='virtio', size='12G',
                      plan=dict(layout='wipe', language='de', keymap='de-latin1', kb_layout='de', timezone='Europe/Berlin'),
                      boots=[('bios', 'virtio', False), ('uefi', 'virtio', False)]),
    'uefi-wipe': dict(live_fw='uefi', bus='nvme', prep=prep_flagged,
                      plan=dict(layout='wipe', swap_mib=512),
                      boots=[('uefi', 'nvme', True), ('uefi', 'nvme', False)]),
    'uefi-free': dict(live_fw='uefi', bus='sata', prep=prep_free, after_install=after_free, on_boot=on_free_boot, final=final_free, foreign_entry=True,
                      plan=dict(layout='free', keymap='uk', kb_layout='gb', timezone='Europe/London'),
                      boots=[('uefi', 'sata', True)]),
    'uefi-manual': dict(live_fw='uefi', bus='virtio', prep=prep_manual_uefi,
                        plan=dict(layout='manual', manual={'root': '@P2@', 'esp': '@P1@', 'home': '@P3@', 'format': ['root', 'home']}),
                        boots=[('uefi', 'virtio', True)]),
    'bios-manual': dict(live_fw='bios', bus='virtio', prep=prep_manual_dos, keeps_active_flag=True,
                        plan=dict(layout='manual', manual={'root': '@P1@', 'format': ['root']}),
                        boots=[('bios', 'virtio', False)]),
    'bios-crypt': dict(live_fw='bios', bus='virtio', size='12G', after_install=console_to_serial, on_boot=on_crypt_boot, final=final_crypt,
                       plan=dict(layout='wipe', encrypt=True, passphrase='disk-test-only-1', timezone='Europe/Berlin'),
                       boots=[('bios', 'virtio', False)]),
    'uefi-crypt': dict(live_fw='uefi', bus='nvme', size='12G', after_install=console_to_serial, on_boot=on_crypt_boot, final=final_crypt,
                       plan=dict(layout='wipe', encrypt=True, passphrase='disk-test-only-1'),
                       boots=[('uefi', 'nvme', True)]),
    'bios-both': dict(live_fw='bios', bus='virtio', size='12G', after_install=console_to_serial, on_boot=on_crypt_boot, final=final_crypt,
                      stick=dict(table='label: dos\nstart=63, type=c\n'),                                  # (no gap before its partition)
                      plan=dict(layout='wipe', encrypt=True, unlock='both', passphrase='Käse-Zahl 7 ß', stick={'path': '@STICK@', 'erase': True}, code='2345-6789-bcde-fghj-knpr-stvx',
                                language='de', keymap='de-latin1', kb_layout='de', timezone='Europe/Berlin'),
                      boots=[('bios', 'virtio', False)]),
    'errors': dict(live_fw='bios', bus='virtio', size='12G', errors=True, plan=dict(layout='wipe')),
    'text-uefi': dict(live_fw='uefi', bus='virtio', size='12G', text=True,
                      plan=dict(layout='wipe', language='de', keymap='de-latin1', kb_layout='de', timezone='Europe/Berlin', hostname='texttest'),
                      boots=[('uefi', 'virtio', True)]),
    'text-bios': dict(live_fw='bios', bus='virtio', size='12G', text=True, stick=dict(table='label: dos\nstart=1MiB, type=c\n', files=[('LETTER.TXT', 'my letter')]),
                      plan=dict(layout='wipe', encrypt=True, unlock='stick', language='de', keymap='de-latin1', kb_layout='de', timezone='Europe/Berlin', hostname='texttest'),
                      boots=[('bios', 'virtio', False)]),
}


def main():
    image, outdir = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    names = sys.argv[3:] or list(SCENARIOS)
    os.makedirs(outdir, exist_ok=True)
    bad = 0
    for n in names:
        r = scenario(image, outdir, n)
        print(json.dumps(r, indent=1), flush=True)
        good = r['ok'] and not r['problems']
        print('%s: %s' % (n, 'OK' if good else 'FAIL ' + '; '.join(r['problems'])), flush=True)
        bad += not good
    print('installtest: %d of %d scenarios failed' % (bad, len(names)))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
