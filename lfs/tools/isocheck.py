#!/usr/bin/env python3
"""Looks at a finished PrivOS ISO without starting it (mkiso.sh calls this at its end).

    python3 -I tools/isocheck.py NAME.iso [TREE]      exit status 1: something is wrong. TREE: what it was made of, or has to be the same as: the folder
                                                      ./stage, or the update file of the same version (there: /usr, /etc, /boot and /var)

* The first sector: exactly one protective entry (0xEE) without a boot flag, from sector 1 on, and otherwise only empty entries; one of those has the boot flag that some old
  BIOS wants to see (Ubuntu's ISOs look the same). GPT and its copy at the end are valid. Partition 2 is an EFI system partition whose GRUB is the one in /EFI/BOOT.
* El Torito, for a DVD: an entry for the BIOS and one for UEFI, which is the same EFI system partition.
* The files: everything as in /privos/SHA256SUMS; the number of the medium belongs to them, and the boot loaders and the menu look for exactly this number.
* PrivOS on it: names, kinds, owners, rights, dates and contents are those of TREE, file by file. And what is laid over it are only the files that iso/files allows.

Needs xorriso, unsquashfs and mtools. It unpacks the ISO next to it (about 6 GB for a moment)."""
import concurrent.futures
import glob
import hashlib
import os
import re
import stat
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pmbrcheck                       # noqa: E402

ESP = pmbrcheck.GUID_ESP
bad = []


def fail(text):
    bad.append(text)
    print('  PROBLEM: ' + text)


def out(*cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, **kw).stdout


def sha(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def first_sectors(fd, size):
    """-> (first byte, length) of the EFI system partition"""
    read = lambda off, n: os.pread(fd, n, off)
    mbr = read(0, 512)
    entries = [struct.unpack_from('<B3xB3xII', mbr, 446 + 16 * i) for i in range(4)]
    if mbr[510:] != b'\x55\xaa' or not any(mbr[:0x80]):
        fail('the first sector has no boot program or no signature')
    protective = [e for e in entries if e[1] == 0xEE]
    if len(protective) != 1 or protective[0][0] != 0 or protective[0][2] != 1 or protective[0][3] != size // 512 - 1:
        fail('the protective entry of the first sector is not as it has to be: %s' % protective)
    if any(e[1] not in (0, 0xEE) for e in entries) or sum(e[0] == 0x80 for e in entries) != 1:
        fail('the other entries of the first sector: %s' % entries)
    head, problems = pmbrcheck._header(read, 1, 512)
    copy, more = pmbrcheck._header(read, size // 512 - 1, 512)
    for p in problems + more:
        fail(p)
    parts = head.get('partitions') or []
    if parts != copy.get('partitions') or len(parts) < 2 or parts[1]['type'] != ESP or parts[0]['type'] == ESP:
        fail('the partitions: %s' % parts)
        return 0, 0
    return parts[1]['first'] * 512, (parts[1]['last'] - parts[1]['first'] + 1) * 512


def el_torito(fd, esp):
    """What a DVD drive is told: the boot catalogue"""
    record = os.pread(fd, 2048, 17 * 2048)
    if record[:7] != b'\0CD001\1' or record[7:30] != b'EL TORITO SPECIFICATION':
        return fail('there is no boot record for a DVD')
    cat = os.pread(fd, 2048, struct.unpack_from('<I', record, 0x47)[0] * 2048)
    if sum(struct.unpack('<16H', cat[:32])) & 0xFFFF or cat[0] != 1 or cat[30:32] != b'\x55\xaa' or cat[1] != 0:
        return fail('the boot catalogue is not valid, or its first entry is not for the BIOS')
    boot, media, _, _, _, count, lba = struct.unpack_from('<BBHBBHI', cat, 32)
    if (boot, media, count) != (0x88, 0, 4) or not any(os.pread(fd, 2048, lba * 2048)):
        fail('the entry for the BIOS: %s' % ((boot, media, count, lba),))
    if (cat[64], cat[65]) != (0x91, 0xEF):
        return fail('there is no entry for UEFI')
    boot, media, _, _, _, count, lba = struct.unpack_from('<BBHBBHI', cat, 96)
    if (boot, media) != (0x88, 0) or lba * 2048 != esp[0] or count * 512 not in (esp[1], 0):
        fail('the entry for UEFI is not the EFI system partition: %s, %s' % ((boot, media, count, lba * 2048), esp))


def nodes(root, tops):
    found = {}
    for top in tops:
        todo = [top]
        while todo:
            rel = todo.pop()
            s = os.lstat(root + '/' + rel)
            kind = stat.S_IFMT(s.st_mode)
            what = os.readlink(root + '/' + rel) if stat.S_ISLNK(s.st_mode) else s.st_size if stat.S_ISREG(s.st_mode) else s.st_rdev if kind in (stat.S_IFCHR, stat.S_IFBLK) else None
            found[rel] = (kind, stat.S_IMODE(s.st_mode), s.st_uid, s.st_gid, int(s.st_mtime), what)
            if stat.S_ISDIR(s.st_mode):
                todo += [rel + '/' + n for n in os.listdir(root + '/' + rel)]
    return found


def same_bytes(pair):
    with open(pair[0], 'rb') as a, open(pair[1], 'rb') as b:
        while True:
            x, y = a.read(1 << 20), b.read(1 << 20)
            if x != y:
                return False
            if not x:
                return True


def same_system(here, tree):
    tops = sorted(os.listdir(tree))
    if set(tops) != set(os.listdir(here)) and not (set(tops) == {'usr', 'etc', 'boot', 'var'} and set(tops) < set(os.listdir(here))):
        fail('the folders at the top are others: %s' % sorted(set(tops) ^ set(os.listdir(here))))
    a, b = nodes(here, tops), nodes(tree, tops)
    other = sorted(set(a) ^ set(b)) + sorted(n for n in set(a) & set(b) if a[n] != b[n])
    files = [n for n in a if n in b and a[n][0] == stat.S_IFREG and a[n][5] == b[n][5]]
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
        other += [n for n, ok in zip(files, pool.map(same_bytes, [(here + '/' + n, tree + '/' + n) for n in files])) if not ok]
    if other:
        fail('%d files are not those of the tree: %s' % (len(other), other[:8]))
    return len(a)


def main(argv):
    if len(argv) not in (2, 3) or argv[1].startswith('-'):
        print(__doc__.split('\n\n*')[0])
        return 2
    if '--inside' not in os.environ.get('ISOCHECK', ''):       # owners can only be compared by somebody who may give files away
        return subprocess.run(['unshare', '--map-root-user', '--map-auto', sys.executable, '-I', '-B', os.path.abspath(__file__), *argv[1:]], env=dict(os.environ, ISOCHECK='--inside')).returncode
    iso, tree = argv[1], argv[2] if len(argv) == 3 else ''
    fd, size = os.open(iso, os.O_RDONLY), os.path.getsize(iso)
    esp = first_sectors(fd, size)
    el_torito(fd, esp)
    if size % 2048 or size >= 2 << 30:
        fail('a size of %d bytes (GitHub takes less than 2 GiB)' % size)
    with tempfile.TemporaryDirectory(prefix='tmp-isocheck-', dir=os.path.dirname(os.path.abspath(iso))) as d:
        out('xorriso', '-osirrox', 'on', '-indev', iso, '-extract', '/', d + '/iso')
        m = d + '/iso/'
        subprocess.run(['chmod', '-R', 'u+w', d + '/iso'], check=True)
        with open(m + 'privos/SHA256SUMS') as f:
            sums = dict(reversed(l.rstrip('\n').split('  ')) for l in f)
        for n, h in sums.items():
            if sha(m + n) != h:
                fail('%s is not as in its SHA256SUMS' % n)
        number = sha(m + 'privos/SHA256SUMS')[:16]
        want = {'privos/system.squashfs', 'privos/live.squashfs', 'boot/live.img', 'boot/vmlinuz-privos', 'boot/initramfs-privos.img', 'boot/ucode.img'}
        if set(sums) != want:
            fail('SHA256SUMS names other files: %s' % sorted(set(sums) ^ want))
        there = {os.path.relpath(os.path.join(dp, n), m) for dp, _, fn in os.walk(m) for n in fn}
        loaders = ['EFI/BOOT/BOOTX64.EFI', 'EFI/BOOT/BOOTIA32.EFI', 'boot/grub/eltorito.img']
        want |= {'README.TXT', 'privos/SHA256SUMS', 'privos/' + number, 'boot/grub/grub.cfg', 'boot/boot.cat', *loaders}
        if there != want:
            fail('missing files, or files that do not belong there: %s' % sorted(there ^ want))
        menu = open(m + 'boot/grub/grub.cfg').read()
        if set(re.findall(r'privos\.iso=(\S+)', menu)) != {number} or re.search('@[A-Z]+@', menu):
            fail('the boot menu looks for another medium')
        with open(d + '/esp', 'wb') as f:
            f.write(os.pread(fd, esp[1], esp[0]))
        for n in loaders[:2]:
            if out('mtype', '-i', d + '/esp', '::' + n, env=dict(os.environ, MTOOLS_SKIP_CHECK='1')) != open(m + n, 'rb').read():
                fail('%s in the EFI system partition is another one' % n)
            if ('/privos/' + number).encode() not in open(m + n, 'rb').read():
                fail('%s looks for another medium' % n)                             # (the one for the BIOS is packed: only a start can tell)
        for n in ('system', 'live'):
            out('unsquashfs', '-q', '-n', '-no-xattrs', '-d', d + '/' + n, m + 'privos/%s.squashfs' % n)
        for n in ('vmlinuz-privos', 'initramfs-privos.img', 'ucode.img'):
            if not same_bytes((m + 'boot/' + n, d + '/system/boot/' + n)):
                fail('/boot/%s is not the one of this PrivOS' % n)
        with open(m + 'boot/live.img', 'rb') as f:
            first = f.read()
        driver = glob.glob(d + '/system/usr/lib/modules/*/kernel/fs/exfat/exfat.ko.zst')
        if len(driver) != 1 or any(open(n, 'rb').read() not in first for n in [HERE + '/../iso/init', *driver]):
            fail('/boot/live.img does not hold iso/init and the exFAT driver of this PrivOS')
        with open(HERE + '/../iso/files') as f:
            may = {l.split()[1] for l in f if l.strip() and l[0] != '#'} | {'etc/fstab', 'etc/privos/live'}
        live = nodes(d + '/live', os.listdir(d + '/live'))
        over = {n for n, v in live.items() if v[0] != stat.S_IFDIR}
        if not over <= may or not {'etc/fstab', 'etc/privos/live'} <= over:
            fail('laid over PrivOS: %s' % sorted(over))
        system = nodes(d + '/system', os.listdir(d + '/system'))
        for n, v in live.items():
            if n in over and v[:4] != system.get(n, v)[:4] or n not in over and (v[1:4]) != system.get(n, (0,) * 6)[1:4]:
                fail('%s on the ISO has other rights or another owner than in PrivOS' % n)
        if 'LABEL' in open(d + '/live/etc/fstab').read():
            fail('fstab on the ISO names a partition')
        count = 0
        if tree:
            if os.path.isfile(tree):
                out('unsquashfs', '-q', '-n', '-no-xattrs', '-d', d + '/tree', tree)
                tree = d + '/tree'
            count = same_system(d + '/system', tree)
        subprocess.run(['chmod', '-R', 'u+rwX', d], stderr=subprocess.DEVNULL)
    print('isocheck: %s, number %s: %d files laid over PrivOS%s, %d problem(s)' % (os.path.basename(iso), number, len(over), ', %d files and folders compared' % count if tree else '', len(bad)))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
