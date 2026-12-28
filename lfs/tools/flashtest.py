#!/usr/bin/env python3
"""Tests of branding/bin/privos-flash without root and without a real stick:

    python3 -I tools/flashtest.py

* a "stick" is a plain file (--allow-file): the image is written, read back, the backup GPT moves to the end (checked with sfdisk), the
  packed variants (.xz .gz .zst) give the same bytes, a wrong checksum stops everything, a stick that is too small is refused;
* which disks are offered / refused is tested on a made-up /sys and /proc (--sys, --proc) with --dry-run;
* the boot flag of the protective MBR: a PrivOS image from before 0.1.0-rc2 (flag 0x80) gets it cleared after the read-back check, one byte,
  on a bigger stick and on one of exactly the size of the image, packed or not, with --no-verify; a new image and someone else's image
  are not touched; the stick passes tools/pmbrcheck.py (the rules of the strictest firmware)."""
import gzip
import hashlib
import json
import lzma
import os
import random
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pmbrcheck                                           # noqa: E402
TOOL = os.path.join(HERE, '..', 'branding', 'bin', 'privos-flash')
MIB = 1 << 20


def run(*args, timeout=120):
    r = subprocess.run([sys.executable, '-I', TOOL, *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def make_image(path, size_mib=64, privos=False, flag=False):
    """privos: the partitions are named like those of mkimage.sh; flag: the boot flag of the protective MBR is set, as in 0.1.0-rc1"""
    with open(path, 'wb') as f:
        f.truncate(size_mib * MIB)
    names = ('"BIOS boot"', '"EFI system"', '"PrivOS"') if privos else (None, None, None)
    nm = lambda i: (', name=%s' % names[i]) if names[i] else ''
    subprocess.run(['sfdisk', '-q', path], input='label: gpt\nstart=1MiB, size=1MiB, type=21686148-6449-6E6F-744E-656564454649%s\n'
                   'size=8MiB, type=U%s\nsize=%dMiB, type=L%s\n' % (nm(0), nm(1), size_mib - 20, nm(2)), text=True, check=True, capture_output=True)
    if flag:
        with open(path, 'r+b') as f:
            f.seek(446)
            f.write(b'\x80')
    rnd = random.Random(7)
    with open(path, 'r+b') as f:                                # content in the partitions, not only zeros
        for off in (1 * MIB + 4096, 3 * MIB, 20 * MIB, 40 * MIB):
            f.seek(off)
            f.write(rnd.randbytes(512 * 1024))


def sha(path, n=None):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        h.update(f.read(n) if n else f.read())
    return h.hexdigest()


def w(root, path, data):
    full = os.path.join(root, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, 'w') as f:
        f.write(data)


def disk(sysroot, name, size_sectors, bus_dir, removable, model, parts=()):
    base = '%s/devices/%s/block/%s' % (sysroot, bus_dir, name)
    w(sysroot, 'devices/%s/block/%s/size' % (bus_dir, name), '%d\n' % size_sectors)
    w(sysroot, 'devices/%s/block/%s/removable' % (bus_dir, name), '%d\n' % removable)
    w(sysroot, 'devices/%s/block/%s/ro' % (bus_dir, name), '0\n')
    w(sysroot, 'devices/%s/block/%s/device/model' % (bus_dir, name), model + '\n')
    os.makedirs(os.path.join(sysroot, 'block'), exist_ok=True)
    os.makedirs(os.path.join(sysroot, 'class/block'), exist_ok=True)
    os.symlink(base, os.path.join(sysroot, 'block', name))
    os.symlink(base, os.path.join(sysroot, 'class/block', name))
    for p in parts:
        w(sysroot, 'devices/%s/block/%s/%s/partition' % (bus_dir, name, p), '1\n')
        os.symlink('%s/%s' % (base, p), os.path.join(sysroot, 'class/block', p))


def main():
    bad = []

    def check(ok, what):
        print('  %s  %s' % ('ok  ' if ok else 'FAIL', what))
        if not ok:
            bad.append(what)

    with tempfile.TemporaryDirectory(prefix='flash-', dir=os.environ.get('FLASH_TMP')) as d:
        img = os.path.join(d, 'privos-test.img')
        make_image(img)
        raw = open(img, 'rb').read()
        # ---- writing, raw and packed
        for label, packer in (('raw', None), ('xz', lambda s, t: open(t, 'wb').write(lzma.compress(open(s, 'rb').read()))),
                              ('gz', lambda s, t: open(t, 'wb').write(gzip.compress(open(s, 'rb').read()))),
                              ('zst', lambda s, t: subprocess.run(['zstd', '-q', '-f', s, '-o', t], check=True))):
            if label == 'zst' and not shutil.which('zstd'):
                print('  (zstd program not available: skipped)')
                continue
            src = img if packer is None else img + '.' + label
            if packer:
                packer(img, src)
            stick = os.path.join(d, 'stick-%s.img' % label)
            with open(stick, 'wb') as f:
                f.truncate(160 * MIB)
            rc, out = run('--allow-file', '--yes', src, stick)
            check(rc == 0 and 'Written and checked' in out, '%s: written and read back (%s)' % (label, out.strip().splitlines()[-1] if out.strip() else ''))
            got = open(stick, 'rb').read()
            # all of the image except the GPT header (LBA 1), the protective MBR size and the old backup area is identical
            same = got[2 * 512:63 * MIB] == raw[2 * 512:63 * MIB]
            check(same, '%s: the content is the image' % label)
            v = subprocess.run(['sfdisk', '-V', stick], capture_output=True, text=True)
            check(v.returncode == 0 and 'No errors' in v.stdout, '%s: partition table is valid (%s)' % (label, (v.stdout + v.stderr).strip()[:100]))
            j = json.loads(subprocess.run(['sfdisk', '--json', stick], capture_output=True, text=True).stdout)['partitiontable']
            check(j.get('lastlba') == 160 * MIB // 512 - 34, '%s: the table reaches the end of the stick (last LBA %s)' % (label, j.get('lastlba')))
            l = subprocess.run(['sfdisk', '-l', stick], capture_output=True, text=True)
            check('mismatch' not in (l.stdout + l.stderr).lower() and 'alternative' not in (l.stdout + l.stderr).lower() and 'backup' not in (l.stdout + l.stderr).lower(),
                  '%s: no complaints about the GPT (%s)' % (label, (l.stderr or '').strip()[:80]))
            check(got[160 * MIB - 512:160 * MIB][:8] == b'EFI PART', '%s: a backup header at the end' % label)
            if label == 'raw':
                check(got[64 * MIB - 512:64 * MIB] == bytes(512) and got[64 * MIB - 512 * 33:64 * MIB - 512] == bytes(512 * 32),
                      'raw: the old backup table in the middle is wiped')
        # ---- checksums
        with open(img + '.sha256', 'w') as f:
            f.write('%s  %s\n' % (sha(img), os.path.basename(img)))
        stick = os.path.join(d, 'stick-sum.img')
        open(stick, 'wb').truncate(100 * MIB)
        rc, out = run('--allow-file', '--yes', img, stick)
        check(rc == 0 and 'Checksum of the image file is correct' in out, 'a correct checksum file is accepted')
        with open(img + '.sha256', 'w') as f:
            f.write('%s  %s\n' % ('0' * 64, os.path.basename(img)))
        open(stick, 'wb').truncate(100 * MIB)
        before = sha(stick)
        rc, out = run('--allow-file', '--yes', img, stick)
        check(rc != 0 and 'checksum' in out and sha(stick) == before, 'a wrong checksum stops before anything is written')
        os.remove(img + '.sha256')
        rc, out = run('--allow-file', '--yes', '--sha256', sha(img), img, stick)
        check(rc == 0 and 'correct' in out, '--sha256 is accepted')
        # ---- too small
        small = os.path.join(d, 'small.img')
        open(small, 'wb').truncate(32 * MIB)
        rc, out = run('--allow-file', '--yes', img, small)
        check(rc != 0 and 'larger than the stick' in out, 'a stick that is too small is refused: ' + out.strip()[-60:])
        rc, out = run('--yes', img, small)
        check(rc != 0, 'a plain file is not accepted as a device without --allow-file')
        # ---- the boot flag of the protective MBR (0.1.0-rc1 set it; EDK2 firmware from before July 2021 then ignores the whole stick)
        new_img = os.path.join(d, 'new.img')                       # an image as mkimage.sh makes it now: flag clear
        old_img = os.path.join(d, 'rc1like.img')                   # ... as rc1 made it: flag 0x80
        foreign = os.path.join(d, 'foreign.img')                   # someone else's image (no partition named PrivOS) with the flag
        make_image(new_img, privos=True)
        make_image(old_img, privos=True, flag=True)
        make_image(foreign, flag=True)
        check(open(new_img, 'rb').read(512)[446] == 0 and open(old_img, 'rb').read(512)[446] == 0x80, 'the test images are as meant (flag clear / set)')
        p, _, _ = pmbrcheck.check_path(old_img)
        check(any('boot flag' in x for x in p), 'pmbrcheck sees the flag of the old-style image')
        for title, src, want, note in (('a new image', new_img, 0x00, None), ('an rc1-style image', old_img, 0x00, 'cleared'),
                                       ('someone else\'s image', foreign, 0x80, None)):
            for stick_mib in (160, 64):                            # bigger than the image (the backup GPT moves) and exactly its size
                stick = os.path.join(d, 'flag-%d.img' % stick_mib)
                open(stick, 'wb').truncate(stick_mib * MIB)
                rc, out = run('--allow-file', '--yes', src, stick)
                got = open(stick, 'rb').read(2 * 512)
                raw0 = open(src, 'rb').read(2 * 512)
                what = '%s on a %d MiB stick' % (title, stick_mib)
                check(rc == 0 and 'Written and checked' in out, '%s: written and read back' % what)
                check(got[446] == want, '%s: boot flag is %#04x (%#04x wanted)' % (what, got[446], want))
                check(got[:446] == raw0[:446] and got[447:454] == raw0[447:454], '%s: boot code and the rest of the entry are as in the image' % what)
                if stick_mib == 64:
                    check(got[454:512] == raw0[454:512], '%s: the whole first sector but the flag is as in the image' % what)
                check(('boot flag' in out and 'cleared' in out) == bool(note), '%s: the change is %s on the screen' % (what, 'printed' if note else 'not mentioned'))
                if note:
                    check(out.index('Written and checked') < out.index('cleared'), '%s: the read-back check comes BEFORE the change' % what)
                check(open(stick, 'rb').read()[2 * 512:63 * MIB] == open(src, 'rb').read()[2 * 512:63 * MIB], '%s: everything else is the image' % what)
                p, _warn, _ = pmbrcheck.check_path(stick, strict_size=True)
                if want == 0:
                    check(not p, '%s: the stick passes the strict-firmware check (%s)' % (what, (p or ['-'])[0][:70]))
                else:
                    check(any('boot flag' in x for x in p), '%s: the flag that was there on purpose is still there' % what)
        stick = os.path.join(d, 'flag-xz.img')                     # packed, and without the read-back check
        old_xz = old_img + '.xz'
        open(old_xz, 'wb').write(lzma.compress(open(old_img, 'rb').read()))
        open(stick, 'wb').truncate(100 * MIB)
        rc, out = run('--allow-file', '--yes', old_xz, stick)
        check(rc == 0 and open(stick, 'rb').read(512)[446] == 0 and 'cleared' in out, 'an rc1-style image packed with xz: flag cleared')
        open(stick, 'wb').truncate(100 * MIB)
        rc, out = run('--allow-file', '--yes', '--no-verify', old_img, stick)
        check(rc == 0 and open(stick, 'rb').read(512)[446] == 0 and 'Written:' in out and 'checked' not in out and 'cleared' in out,
              'an rc1-style image with --no-verify: flag cleared, and no claim that it was checked')
        # ---- which disks are offered: made-up /sys and /proc
        sysroot, proc = os.path.join(d, 'sys'), os.path.join(d, 'proc')
        disk(sysroot, 'nvme0n1', 2000000000, 'pci0000:00/0000:00:01.1/nvme/nvme0', 0, 'Big Internal SSD', ('nvme0n1p1', 'nvme0n1p2'))
        disk(sysroot, 'sda', 31260000, 'pci0000:00/0000:00:14.0/usb1/1-2/host6/target6:0:0/6:0:0:0', 1, 'Cheap USB Stick', ('sda1',))
        disk(sysroot, 'sdb', 31260000, 'pci0000:00/0000:00:14.0/usb1/1-3/host7/target7:0:0/7:0:0:0', 1, 'Mounted Stick', ('sdb1',))
        disk(sysroot, 'sdc', 500000000, 'pci0000:00/0000:00:17.0/ata3/host2/target2:0:0/2:0:0:0', 0, 'Old SATA Disk', ('sdc1',))
        disk(sysroot, 'sdd', 31260000, 'pci0000:00/0000:00:14.0/usb1/1-4/host8/target8:0:0/8:0:0:0', 1, 'Stick With Image', ('sdd1',))
        st = os.stat(img)
        w(proc, 'self/mountinfo',
          '25 1 259:2 / / rw - ext4 /dev/nvme0n1p2 rw\n26 25 8:17 / /mnt/stick rw - vfat /dev/sdb1 rw\n'
          '27 25 %d:%d / /srv/images rw - ext4 /dev/sdd1 rw\n' % (os.major(st.st_dev), os.minor(st.st_dev)))
        w(proc, 'swaps', 'Filename Type Size Used Priority\n')
        # the image file is not really on /dev/sdd1: use a copy on a "mount" whose device number is the image's own
        flags = ['--sys', sysroot, '--proc', proc, '--dry-run']
        rc, out = run('--list', *flags[:4])
        check('/dev/sda' in out.split('Not offered')[0] and 'Cheap USB Stick' in out.split('Not offered')[0], 'a plain USB stick is offered')
        check('/dev/sdb' in out.split('Not offered')[1] and 'in use (/mnt/stick)' in out, 'a mounted stick is not offered')
        check('/dev/nvme0n1' in out.split('Not offered')[1] and 'in use (/)' in out, 'the system disk is not offered')
        check('/dev/sdc' in out.split('Not offered')[1] and 'internal disk' in out, 'an internal SATA disk is not offered')
        rc, out = run(*flags, img, '/dev/sda')
        check(rc == 0 and 'dry run' in out, 'dry run on a good stick: ' + out.strip().splitlines()[-1])
        rc, out = run(*flags, img, '/dev/sdb')
        check(rc != 0 and 'in use' in out, 'a mounted stick is refused')
        rc, out = run(*flags, img, '/dev/nvme0n1')
        check(rc != 0 and 'in use' in out, 'the system disk is refused')
        rc, out = run(*flags, img, '/dev/sda1')
        check(rc != 0 and 'partition' in out, 'a partition is refused')
        rc, out = run(*flags, img, '/dev/sdc')
        check(rc != 0 and 'internal' in out, 'an internal disk is refused')
        rc, out = run(*flags, '--any-disk', img, '/dev/sdc')
        check(rc == 0, 'an internal disk needs --any-disk')
        rc, out = run(*flags, '--any-disk', img, '/dev/nvme0n1')
        check(rc != 0, '--any-disk does not unlock the system disk')
        rc, out = run(*flags, img, '/dev/sdd')
        check(rc != 0 and 'the image is on this disk' in out, 'the disk with the image on it is refused')
        rc, out = run(*flags, img, '/dev/nonexistent')
        check(rc != 0 and 'not a disk' in out, 'an unknown device is refused')
    print('flashtest: %d problem(s)' % len(bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
