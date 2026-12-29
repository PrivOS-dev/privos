#!/usr/bin/env python3
"""The PrivOS ISO in virtual machines: every way to start from it, and what it says when something is wrong. (What is in the file: tools/isocheck.py. The start screens and
"nothing is kept": tools/starttest.py ISO. Installing from it: tools/installtest.py ISO.)

    python3 -u -I tools/isotest.py NAME.iso OUTDIR [GROUP ...]          the ISO itself is never changed: what is written to is a copy next to it

  starts    a DVD, an old IDE drive, a stick, on computers with BIOS and with UEFI; a stick with FAT32 to which only the files were copied (UEFI): PrivOS runs, its root is
            made of the three layers, no service has failed, the medium is not offered as a target, and it switches off quickly. The sticks can be written to and must not change,
            and neither must the disk of the computer: it has a swap partition and others that a system could find and use by itself
  menu      the other entries of the boot menu: safe graphics, text mode, the check of the medium
  init      iso/init: a medium that is fine, a damaged one, none at all and one that comes later, two at once, too little memory
  many      the ISO is a file on a stick with exFAT, next to others, and Linux sees nothing but that stick (this is what programs such as Ventoy leave to it)
  desktop   the desktop from the ISO: Settings > Updates, the browser, a program that writes a lot until the memory for files is full
  pull      somebody pulls the stick out: can the computer still be restarted? And the way the installer does it (start.py, end()): a disc comes out of its
            drive, then the kernel restarts the computer without another program. (A whole installation like that: tools/installuitest.py, pulled-uefi)
  guide     the two commands for QEMU in docs/INSTALL.md, word for word: an empty disk, the ISO, an installation, the restart with the ISO still in the drive

Hermetic (no network). Needs xorriso, mtools, sfdisk, QEMU and OVMF."""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vmdesk import Desk, PW            # noqa: E402
from vmdrive import VM                 # noqa: E402

results = []


def ok(name, cond, extra=''):
    results.append((name, bool(cond)))
    print(('  ok    ' if cond else '  FAIL  ') + name + ('   ' + str(extra)[:600] if extra else ''), flush=True)
    return bool(cond)


def out(*cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, **kw).stdout


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def exfat(img, first, sectors, files):
    """An exFAT file system, made from sector `first` of img on (most computers have no mkfs for it). files: [(folder, name, the file that goes there)]"""
    spc, size, eoc = 64, 64 * 512, 0xFFFFFFFF                    # clusters of 32 KiB
    fat_len = -(-(sectors // spc + 2) * 4 // 512)
    heap = -(-(128 + fat_len) // spc) * spc
    count = (sectors - heap) // spc

    def turn(data, bits, start=0, skip=()):                     # the checksum of exFAT: turn right by one bit, add the next byte
        for i, b in enumerate(data):
            if i not in skip:
                start = ((start << bits - 1 | start >> 1) + b) & (1 << bits) - 1
        return start

    def entry(name, attr, cluster, length):
        u = name.encode('utf-16-le')
        parts = [u[i:i + 30].ljust(30, b'\0') for i in range(0, len(u), 30)]
        e = bytearray(struct.pack('<BBHHHIII12x', 0x85, 1 + len(parts), 0, attr, 0, *[0x5A210000] * 3))
        e += struct.pack('<BBxBHHQIIQ', 0xC0, 3, len(name), turn(name.upper().encode('utf-16-le'), 16), 0, length, 0, cluster, length)
        e += b''.join(b'\xc1\0' + x for x in parts)
        e[2:4] = struct.pack('<H', turn(e, 16, skip=(2, 3)))
        return bytes(e)
    folders = sorted({d for d, _, _ in files})
    where, sets, free = {d: 4 + i for i, d in enumerate(folders)}, {d: b'' for d in folders}, 4 + len(folders)
    with open(img, 'r+b') as f:
        def put(cluster, data):
            f.seek((first + heap + (cluster - 2) * spc) * 512)
            f.write(data)
        for d, n, path in files:
            length = os.path.getsize(path)
            sets[d] += entry(n, 0x20, free, length)
            put(free, b'')
            with open(path, 'rb') as src:
                shutil.copyfileobj(src, f, 1 << 20)
            free += -(-length // size)
        used, need = free - 2, -(-count // 8)
        put(2, bytes([255]) * (used // 8) + bytes([(1 << used % 8) - 1]))
        put(3, struct.pack('<BB22s8x', 0x83, 5, 'STICK'.encode('utf-16-le')) + struct.pack('<B19xIQ', 0x81, 2, need) + b''.join(entry(d, 0x10, where[d], size) for d in folders))
        for d in folders:
            put(where[d], sets[d])
        f.seek((first + 128) * 512)
        f.write(struct.pack('<%dI' % (4 + len(folders)), 0xFFFFFFF8, *[eoc] * (3 + len(folders))))
        boot = struct.pack('<3s8s53xQQIIIIIIHHBBBBB7x390x2s', b'\xeb\x76\x90', b'EXFAT   ', first, sectors, 128, fat_len, heap, count, 3, 0x12345678, 0x100, 0, 9, 6, 1, 0x80, 0, b'\x55\xaa')
        boot += (bytes(508) + b'\0\0\x55\xaa') * 8 + bytes(1024)
        boot += struct.pack('<I', turn(boot, 32, skip=(106, 107, 112))) * 128
        f.seek(first * 512)
        f.write(boot * 2)
    assert used < count and need <= size and all(len(x) < size for x in sets.values())


class Iso:
    def __init__(self, path, scratch):
        self.path, self.d = path, scratch
        self.sum = sha(path)
        self.files = scratch + '/files'
        out('xorriso', '-osirrox', 'on', '-indev', path, '-extract', '/', self.files)
        out('chmod', '-R', 'u+w', self.files)
        self.id = next(n for n in os.listdir(self.files + '/privos') if re.fullmatch('[0-9a-f]{16}', n))

    def copy(self, name):
        out('cp', '--reflink=auto', self.path, self.d + '/' + name)
        return self.d + '/' + name

    def other(self):
        """the ISO of another version: another number, and nothing in it that could start"""
        d = self.d + '/other'
        if not os.path.exists(d):
            os.makedirs(d + '/privos')
            for n in ('0123456789abcdef', 'system.squashfs'):
                with open(d + '/privos/' + n, 'w') as f:
                    f.write('no\n')
            out('xorriso', '-as', 'mkisofs', '-r', '-V', 'PRIVOS_OTHER', '-o', d + '.iso', d)
        return d + '.iso'

    def stick(self, flash=False):
        """a stick of 4 GB to which the ISO was written: as it is (dd, Rufus, balenaEtcher), or with privos-flash, which also moves the second partition table to the end"""
        img = self.copy('stick.img')
        os.truncate(img, 4 << 30)
        if flash:
            print('        ' + out(sys.executable, '-I', '-B', HERE + '/../branding/bin/privos-flash', self.path, img, '--allow-file', '--yes', text=True).strip().replace('\n', '\n        '))
        return img

    def fat(self):
        """a stick with one FAT32 partition and the files of the ISO in it: what somebody gets who copies them, or a program that takes an ISO apart"""
        img = self.d + '/fat.img'
        with open(img, 'wb') as f:
            f.truncate(2 << 30)
        out('sfdisk', '-q', img, input=b'label: dos\nstart=1MiB, type=c, bootable\n')
        out('mkfs.fat', '-F', '32', '-n', 'STICK', '--offset', '2048', img, str((2 << 20) - 1024))
        for n in sorted(os.listdir(self.files)):
            out('mcopy', '-s', '-i', img + '@@1048576', self.files + '/' + n, '::' + n, env=dict(os.environ, MTOOLS_SKIP_CHECK='1'))
        return img

    def pc(self):
        """the disk of the computer, with another Linux on it, so that systemd could mount its partitions and use its swap by itself"""
        img = self.d + '/pc.img'
        if os.path.exists(img):
            os.remove(img)
        with open(img, 'wb') as f:
            f.truncate(3 << 30)
        root = '4F68BCE3-E8CD-4DB1-96E7-FBCAF984B709'
        out('sfdisk', '-q', img, input=('label: gpt\nstart=1MiB, size=300MiB, type=U\nstart=301MiB, size=300MiB, type=S\nstart=601MiB, size=1000MiB, type=H\nstart=1601MiB, type=%s\n' % root).encode())
        out('mkfs.fat', '-F', '32', '-n', 'OTHER', '--offset', '2048', img, str(300 << 10))
        out('mkswap', '-q', '--offset', str(301 << 20), img, str(300 << 10))
        for name, at, size in (('home', 601, 1000), ('root', 1601, 1400)):
            out('mke2fs', '-q', '-t', 'ext4', '-F', '-L', name, '-E', 'offset=%d' % (at << 20), img, '%dM' % size)
        return img

    def direct(self, args='', first_console='tty0', last_console='ttyS0'):
        """QEMU arguments that start kernel and initramfs of the ISO without its boot loader. What iso/init says goes to the last console: here the serial one"""
        glued = self.d + '/initrd'
        with open(glued, 'wb') as f:
            for n in ('ucode.img', 'initramfs-privos.img', 'live.img'):
                data = open(self.files + '/boot/' + n, 'rb').read()
                f.write(data + bytes(-len(data) % 4))
        return ['-kernel', self.files + '/boot/vmlinuz-privos', '-initrd', glued,
                '-append', 'privos.iso=%s loglevel=3 ipv6.disable=1 console=%s console=%s privos.gfxwatch=off %s' % (self.id, first_console, last_console, args)]


LOOK = '''grep -e ' / ' -e ' /run/initramfs/privos/' /proc/mounts
echo state=$(systemctl is-system-running --wait) failed=$(systemctl --failed --no-legend --plain | cut -d' ' -f1 | tr '\\n' ,)
echo firmware=$([ -d /sys/firmware/efi ] && echo uefi || echo bios) fstab=$(grep -vc '^#' /etc/fstab) live=$(cat /etc/privos/live)
privos-install list | python3 -c 'import json,sys; print("disks", [(d["path"], d["live"], d["mounted"]) for d in json.load(sys.stdin)["disks"]])'
privos-update install /nothing 2>&1 | tail -n 1
echo writable=$(touch /usr/bin/x /etc/x /var/x && echo yes; rm /usr/bin/x /etc/x /var/x) medium=$(touch /run/initramfs/privos/medium/x 2>&1 | grep -c 'Read-only')'''


def look(d, name, medium, firmware):
    """is this PrivOS as it has to be?"""
    d.put('/tmp/look.sh', LOOK)
    text = d.run('sh /tmp/look.sh', 90, show=False)
    ok(name + ': the root is the packed PrivOS with a layer in memory on top', re.search(r'^privos-iso / overlay rw', text, re.M) and re.search(r'^privos-ram \S+/ram tmpfs rw', text, re.M)
       and len(re.findall(r'^/dev/loop\d+ /run/initramfs/privos/(?:system|live) squashfs ro,nodev', text, re.M)) == 2, text)
    ok(name + ': the medium is what it was started from, and only read', re.search(r'^/dev/%s ro,nosuid,nodev,noexec' % medium, text, re.M) and 'medium=1' in text)
    ok(name + ': everything runs, no service has failed', re.search(r'state=running failed=\s*$', text, re.M), re.findall(r'state=.*', text))
    ok(name + ': started by the right firmware, fstab has no partition', 'firmware=%s fstab=1 live=' % firmware in text and re.search(r'live=\d{9,11}\b', text), re.findall(r'firmware=.*', text))
    ok(name + ': an update says that it needs an installed PrivOS', 'was started from the ISO' in text)
    ok(name + ': files can be written everywhere else', 'writable=yes' in text)
    return text


def off(d, name):
    t = time.time()
    d.vm.send('systemctl poweroff\r')
    while d.vm.p.poll() is None and time.time() - t < 90:
        d.vm._read(0.3)
    ok(name + ': it switches off', d.vm.p.poll() is not None and time.time() - t < 25, '%.1f s' % (time.time() - t))


def starts(iso, outdir):
    pc = iso.pc()
    pc_before = sha(pc)
    drive = ['-drive', 'file=%s,if=none,id=pc,format=raw' % pc, '-device', 'virtio-blk-pci,drive=pc']
    old = ['-drive', 'file=%s,if=none,id=c0,format=raw,media=cdrom,readonly=on' % iso.path, '-device', 'piix4-ide,id=pata', '-device', 'ide-cd,drive=c0,bus=pata.1,bootindex=1']
    sr, sd, fat = r'sr0 \S+/medium iso9660', r'sda1? \S+/medium iso9660', r'sda1 \S+/medium vfat'
    for name, fw, bus, medium in (('dvd-bios', 'bios', 'cd', sr), ('dvd-uefi', 'uefi', 'cd', sr), ('ide-bios', 'bios', 'ide', sr), ('stick-bios', 'bios', 'dd', sd), ('stick-uefi', 'uefi', 'dd', sd),
                                  ('flash-bios', 'bios', 'flash', sd), ('flash-uefi', 'uefi', 'flash', sd), ('files-uefi', 'uefi', 'fat', fat)):
        print('\n== start: ' + name, flush=True)
        stick = None if bus in ('cd', 'ide') else iso.fat() if bus == 'fat' else iso.stick(bus == 'flash')
        before = sha(stick) if stick else ''
        if bus == 'ide':                                        # a drive as in computers before SATA (and in VirtualBox)
            d = Desk(pc, outdir + '/' + name, firmware=fw, bus='virtio', extra=old, bootindex=False)
        else:
            d = Desk(stick or iso.path, outdir + '/' + name, firmware=fw, bus='usb' if stick else 'cd', extra=drive)
        d.log = False
        try:
            t = time.time()
            if not ok(name + ': it starts', d.boot(), '%.0f s' % (time.time() - t)):
                d.shot('stuck')
                print(d.vm.clean()[-1500:])
                continue
            text = look(d, name, medium, fw)
            disks = re.findall(r"^disks (.*)", text, re.M)
            ok(name + ': the installer offers the disk of the computer, and knows the medium', disks == [str([('/dev/sda', True, True)] * bool(stick) + [('/dev/vda', False, False)])], disks)
            ok(name + ': the disk of the computer is not used for anything', 'vda' not in d.run('cat /proc/swaps /proc/mounts', show=False))
            off(d, name)
        finally:
            d.close()
        if stick:
            ok(name + ': nothing was written to the stick', sha(stick) == before)
            os.remove(stick)
        ok(name + ': nothing was written to the disk of the computer', sha(pc) == pc_before)


def menu(iso, outdir):
    print('\n== menu', flush=True)
    for name, downs, want in (('safe graphics', 1, 'nomodeset'), ('text mode', 2, 'privos.start=text'), ('check', 3, 'privos.check')):
        d = Desk(iso.path, outdir + '/menu-' + want.split('.')[-1].replace('=', '-'), bus='cd')
        d.log = False
        try:
            d.vm.start()
            time.sleep(5)
            for _ in range(downs):
                d.vm.key('down', 0.3)
            d.shot('menu')
            d.vm.key('ret')
            started = d.vm.expect(r'privos login:', 180)
            shown = ''
            if started and d.vm.login_root(PW):
                shown = d.run('cat /proc/cmdline; ps -o args= -t tty1; cat /sys/class/graphics/fb0/name; systemctl is-system-running --wait', 60, show=False)
            ok('%s: the entry does what it says' % name, want in shown and 'running' in shown and ('agetty' if 'text' in want else '/ui/main.py') in shown, shown)
            if name == 'safe graphics':
                ok('safe graphics: the picture comes from the firmware', 'simpledrm' in shown, shown[-200:])
            d.shot('screen')
        finally:
            d.close()


def init(iso, outdir):
    print('\n== init', flush=True)

    def start(name, args='', mem='2G', image=None, extra=()):
        blank = iso.d + '/blank.img'
        with open(blank, 'wb') as f:
            f.truncate(1 << 20)
        disk = ['-drive', 'file=%s,if=none,id=m0,format=raw,media=cdrom,readonly=on' % image, '-device', 'ide-cd,drive=m0'] if image else []
        vm = VM(blank, outdir + '/init-' + name, mem=mem, direct=False, bootindex=False, extra=[*iso.direct(args), *disk, *extra])
        vm.start()
        return vm

    def until(vm, what, pattern, seconds=60):
        good = vm.expect(pattern, seconds)
        return ok(what, good, '' if good else vm.clean()[-900:])

    vm = start('fine', 'privos.check', image=iso.path)
    try:
        until(vm, 'the check of a good medium says that it is fine', r'the medium is fine')
        until(vm, '... and PrivOS starts', r'privos login:', 120)
    finally:
        vm.close()

    bad = iso.copy('bad.iso')
    lba = int(re.search(r"File data lba: *\d+ *, *(\d+)", out('xorriso', '-indev', iso.path, '-find', '/privos/system.squashfs', '-exec', 'report_lba', text=True)).group(1))
    with open(bad, 'r+b') as f:
        f.seek(lba * 2048 + os.path.getsize(iso.files + '/privos/system.squashfs') // 2)
        f.write(b'damaged')
    vm = start('damaged', 'privos.check', image=bad)
    try:
        until(vm, 'a damaged medium: the check says so', r'privos/system.squashfs: FAILED[\s\S]*DAMAGED[\s\S]*Enter: go on anyway')
        vm.buf = ''
        vm.send('\r')
        until(vm, '... and goes on when somebody wants that', r'privos login:', 120)
    finally:
        vm.close()

    usb = ['-device', 'qemu-xhci,id=xhci', '-blockdev', 'driver=raw,node-name=late,file.driver=file,file.filename=' + bad]
    vm = start('late', extra=usb)
    try:
        until(vm, 'no medium: it waits for one', r'waiting for the medium')
        until(vm, '... and after a minute gives up, with a shell', r'was not found[\s\S]*Type .exit. to try again', 100)
        vm.monitor('device_add usb-storage,drive=late,bus=xhci.0,id=late1')
        time.sleep(4)
        vm.buf = ''
        vm.send('ls /run/initramfs/privos; exit\r')
        until(vm, '... a stick that is put in now, and exit: PrivOS starts', r'privos login:', 120)
    finally:
        vm.close()

    vm = start('two', image=iso.other(), extra=['-drive', 'file=%s,if=none,id=m1,format=raw,media=cdrom,readonly=on' % iso.path, '-device', 'ide-cd,drive=m1,bus=ide.4'])
    try:
        until(vm, 'the ISO of another version in the first drive: it takes the right one', r'privos login:', 120)
    finally:
        vm.close()

    vm = start('memory', mem='1G', image=iso.path)
    try:
        until(vm, '1 GB of memory: it says that this is too little', r'has only \d+ MB of memory[\s\S]*Enter: go on anyway')
        vm.buf = ''
        vm.send('\r')
        until(vm, '... and goes on when somebody wants that', r'privos login:', 120)
    finally:
        vm.close()

    vm = start('shell', 'rd.shell', image=iso.path)
    try:
        until(vm, 'rd.shell: a shell', r'rd\.shell was given[\s\S]*try again')
        vm.buf = ''
        vm.send('exit\r')
        until(vm, '... and exit goes on', r'privos login:', 120)
    finally:
        vm.close()


def many(iso, outdir):
    print('\n== many', flush=True)
    stick, blank, sector = iso.d + '/many.img', iso.d + '/blank.img', 2048
    for name, size in ((stick, 3 << 30), (blank, 1 << 20)):
        with open(name, 'wb') as f:
            f.truncate(size)
    end = (3 << 21) - (32 << 11) - 2048
    out('sfdisk', '-q', stick, input=('label: dos\nstart=%d, size=%d, type=7, bootable\nstart=%d, type=ef\n' % (sector, end - sector, end)).encode())
    exfat(stick, sector, end - sector, [('Linux', 'another PrivOS.iso', iso.other()), ('Linux', 'not an iso.ISO', HERE + '/isotest.py'), ('Linux', 'My PrivOS (0.1.0, x86_64).ISO', iso.path)])
    out('mkfs.fat', '-F', '16', '-n', 'VTOYEFI', '--offset', str(end), stick, str((3 << 20) - end // 2 - 64))
    before = sha(stick)
    usb = ['-device', 'qemu-xhci,id=xhci', '-blockdev', 'driver=raw,node-name=s0,file.driver=file,file.filename=' + stick, '-device', 'usb-storage,drive=s0,bus=xhci.0,id=stick']
    d = Desk(blank, outdir + '/many', bootindex=False, extra=[*iso.direct(), *usb])
    d.log = False
    try:
        if ok('it finds the ISO among the files on a stick', d.boot(), d.vm.clean()[-900:]):
            text = look(d, 'many', r'loop0 \S+/medium iso9660', 'bios')
            ok('the stick with exFAT is only read', re.search(r'^/dev/sda1 /run/initramfs/privos/stick exfat ro', text, re.M), text)
            disks = re.findall(r"^disks (.*)", text, re.M)
            ok('the installer knows that this stick is the medium', disks and "('/dev/sda', True, True)" in disks[0], disks)
            text = d.run("python3 -I -c 'import sys; sys.path.insert(0, \"/usr/lib/privos/ui\"); import start; m = start.medium(); print(\"medium\", m, start.medium_out(m))'", show=False)
            ok('... and the start screen, too', 'medium 8:1 False' in text, text)
            off(d, 'many')
    finally:
        d.close()
    ok('nothing was written to the stick', sha(stick) == before)
    os.remove(stick)


def desktop(iso, outdir):
    print('\n== desktop', flush=True)
    d = Desk(iso.path, outdir + '/desktop', mem='2G', bus='cd')
    d.log = False
    try:
        ok('it starts', d.boot())
        d.start_desktop(login=True)
        ok('the desktop is there', 'UP' in d.run('pgrep -u user -x Hyprland >/dev/null && pgrep -u user -x quickshell >/dev/null && echo UP', show=False))
        d.shot('desktop')
        d.user('privos-shell settings updates')
        time.sleep(4)
        d.shot('updates')
        text = d.user("echo rootpassword | privos-update ask install; privos-update ask get; privos-update ask status", show=False)
        ok('Settings > Updates: the state comes, and a download is refused with the reason', text.count('"error": "iso"') >= 1 and '"ok": true' in text, text)
        d.user('hyprctl dispatch \'hl.dsp.window.close()\' >/dev/null; (setsid zen about:blank > /tmp/zen.log 2>&1 &); sleep 0.1')
        for _ in range(60):
            if 'zen' in d.user('hyprctl clients | grep -i "class: *zen"', show=False):
                break
            time.sleep(1)
        time.sleep(6)
        ok('the browser runs, in its box', 'zen' in d.user('hyprctl clients | grep -i "class: *zen"', show=False) and re.search(r'^[1-9]', d.run('pgrep -u user -f /usr/lib/zen/ | wc -l', show=False), re.M))
        d.shot('browser')
        text = d.run('free -m | sed -n 2p; df -m / | tail -n 1; pkill -u user zen; sleep 3; echo closed', show=False)
        print('        ' + text.replace('\n', '\n        '))
        text = d.user('{ head -c 3G /dev/zero > ~/big; } 2>&1; ls -s ~/big; df -m / | tail -n 1; rm ~/big; echo alive', timeout=200, show=False)
        ok('the memory for files is full: the program that writes hears that, and the desktop goes on', 'No space left' in text and 'alive' in text
           and 'UP' in d.run('sleep 3; pgrep -u user -x Hyprland >/dev/null && pgrep -u user -x quickshell >/dev/null && echo UP', show=False), text)
        ok('no service has failed', 'running' in d.run('systemctl is-system-running; systemctl --failed --no-legend', show=False))
        off(d, 'desktop')
    finally:
        d.close()


OUT = '''import sys, time
sys.path.insert(0, '/usr/lib/privos/ui')
import start
start.hold()
dev = start.medium()
print('medium', dev, start.medium_out(dev), flush=True)
print('opened', start.take_out(dev), start.medium_out(dev), flush=True)
time.sleep(5)
start.end('restart', True)
'''


def pull(iso, outdir):
    print('\n== pull', flush=True)
    stick = iso.stick()
    usb = ['-device', 'qemu-xhci,id=xhci', '-blockdev', 'driver=raw,node-name=s0,file.driver=file,file.filename=' + stick, '-device', 'usb-storage,drive=s0,bus=xhci.0,id=stick,bootindex=1']
    blank = iso.d + '/blank.img'
    with open(blank, 'wb') as f:
        f.truncate(1 << 20)
    d = Desk(blank, outdir + '/pull', bootindex=False, extra=usb)
    d.log = False
    try:
        ok('it starts from the stick', d.boot())
        time.sleep(20)
        d.shot('before')                                          # the start screen waits; nobody has touched it
        d.vm.monitor('device_del stick', 2)
        time.sleep(3)
        d.vm.buf = ''
        t = time.time()
        for k in ('i', 'esc'):                                     # (the page that offers the installation: any key works, as on the last page of the installer)
            d.vm.key(k, 1)
        d.shot('pulled')
        d.vm.send('systemctl reboot\r')
        again = d.vm.expect(r'reboot: Restarting system', 120)
        ok('the stick is out: the computer can still be restarted', again, '%.0f s; %s' % (time.time() - t, d.vm.clean()[-300:].replace('\n', ' | ')))
        d.shot('after')
    finally:
        d.close()
    d = Desk(iso.path, outdir + '/pull-disc', bus='cd')
    d.log = False
    try:
        ok('it starts from the disc', d.boot())
        d.put('/root/out.py', OUT)
        d.vm.buf = ''
        d.vm.send('python3 -I /root/out.py\r')
        done = d.vm.expect(r'opened \S+ \S+', 30)
        text = re.findall(r'^(?:medium|opened) .*', d.vm.clean(), re.M)
        ok('the disc is known, and it comes out of the drive', done and text == ['medium 11:0 False', 'opened True True'], text)
        ok('... which is open then', 'tray open' in d.vm.monitor('info block'), d.vm.monitor('info block')[-300:])
        t = time.time()
        ok('the computer restarts without the disc', d.vm.expect(r'reboot: Restarting system', 60), '%.0f s; %s' % (time.time() - t, d.vm.clean()[-300:].replace('\n', ' | ')))
    finally:
        d.close()


def guide(iso, outdir):
    print('\n== guide', flush=True)
    with open(HERE + '/../../docs/INSTALL.md', encoding='utf-8') as f:
        text = f.read()
    make = re.search(r'^truncate .*', text, re.M).group(0).split()
    start = re.search(r'^qemu-system-x86_64 .*', text, re.M).group(0).split()
    disk = iso.d + '/privos-disk.img'
    names = {'privos-disk.img': disk, 'privos-VERSION-x86_64.iso': iso.path, 'file=privos-disk.img,format=raw,if=virtio': 'file=%s,format=raw,if=virtio' % disk, 'user': 'user,restrict=on'}
    ok('INSTALL.md names the ISO and the disk in its commands', set(make + start) >= {'privos-disk.img', 'privos-VERSION-x86_64.iso', 'file=privos-disk.img,format=raw,if=virtio', 'user'}, ' '.join(start))
    subprocess.run([names.get(w, w) for w in make], check=True, stdout=subprocess.DEVNULL)
    d = Desk(iso.path, outdir + '/guide')
    d.vm.cmd = [names.get(w, w) for w in start] + ['-display', 'none', '-serial', 'stdio', '-monitor', 'unix:%s,server,nowait' % d.vm.mon_path]
    d.log = False
    try:
        ok('the ISO starts, although the empty disk comes first', d.boot())
        plan = dict(disk='/dev/vda', layout='wipe', language='en', keymap='us', kb_layout='us', timezone='UTC', hostname='guide', root_password=PW, user_password=PW)
        d.put('/root/plan.json', json.dumps(plan))
        text = d.run('privos-install apply - < /root/plan.json 2>&1 | grep -v progress | tail -n 3', 900, show=False)
        ok('PrivOS is installed', '"event": "done"' in text, text)
        d.vm.buf = ''
        d.vm.send('systemctl reboot\r')
        again = d.vm.expect(r'guide login:', 180)
        ok('after the restart PrivOS starts from the disk, with the ISO still in the drive', again, d.vm.clean()[-300:])
        d.shot('installed')
    finally:
        d.close()


GROUPS = {'starts': starts, 'menu': menu, 'init': init, 'many': many, 'desktop': desktop, 'pull': pull, 'guide': guide}


def main(argv):
    if len(argv) < 3 or argv[1].startswith('-') or not set(argv[3:]) <= set(GROUPS):
        print(__doc__)
        return 2
    path, outdir = os.path.abspath(argv[1]), os.path.abspath(argv[2])
    os.makedirs(outdir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix='tmp-isotest-', dir=os.path.dirname(path))
    try:
        iso = Iso(path, scratch)
        for g in argv[3:] or GROUPS:
            try:
                GROUPS[g](iso, outdir)
            except Exception as e:
                import traceback
                traceback.print_exc()
                ok('%s went through' % g, False, repr(e))
        ok('the ISO is the same as before', sha(path) == iso.sum)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    bad = [n for n, c in results if not c]
    with open(outdir + '/results.json', 'w') as f:
        json.dump(results, f, indent=1)
    print('\nisotest: %d checks, %d failed%s' % (len(results), len(bad), (': ' + '; '.join(bad)) if bad else ''))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
