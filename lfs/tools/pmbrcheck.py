#!/usr/bin/env python3
"""Looks at the first sectors of a PrivOS image or stick the way the strictest firmware does and says what it would object to.

    python3 -I tools/pmbrcheck.py IMAGE_OR_DEVICE      prints the verdict; exit status 1 when there is a problem
    python3 -I tools/pmbrcheck.py --selftest           tests the check itself on made-up images (needs sfdisk, no VM, no root)

Why this exists: QEMU's OVMF is new, so it takes a GPT disk whose protective MBR has the boot flag (0x80) set. EDK2-based firmware from
before July 2021 does not (PartitionDxe wanted BootIndicator == 0x00 and otherwise ignored the whole disk): 0.1.0-rc1 shipped like that,
no VM test could show it, and on a real PC the stick was simply missing from the boot menu. The rules of the strictest readers are
therefore written down here as checks on the bytes:

* sector 0 ends in 55 AA. Entry 1 is the protective entry: boot flag 0x00, type 0xEE, first sector 1 - and it is the ONLY entry (what
  the UEFI specification calls a protective MBR; a hybrid MBR with more entries is outside of it and untested on real firmware).
  Its size is the disk size minus one sector, or 0xFFFFFFFF on a disk of more than 2 TiB.
* the GPT header at LBA 1 is valid (signature, revision, size, CRC32, own address) and so is the table it points to (CRC32); the backup
  header sits in the last sector and is valid as well.
A size that does not fit the disk is only a warning for an image file (written to a bigger stick, privos-flash and the first start fix
it); on a stick (`strict_size`) it is a problem."""
import os
import struct
import subprocess
import sys
import tempfile
import uuid
import zlib

EFI_PART = b'EFI PART'
GUID_ESP = 'c12a7328-f81f-11d2-ba4b-00a0c93ec93b'
GUID_BIOS = '21686148-6449-6e6f-744e-656564454649'


def _crc(data):
    return zlib.crc32(data) & 0xFFFFFFFF


def _header(read, lba, sector):
    """The GPT header at `lba`: -> (dict, [problems]); the dict is empty when there is no header."""
    raw = read(lba * sector, sector)
    if len(raw) < 92 or raw[:8] != EFI_PART:
        return {}, ['no GPT header at LBA %d' % lba]
    rev, hsize, crc = struct.unpack_from('<III', raw, 8)
    my, alt, first, last = struct.unpack_from('<QQQQ', raw, 24)
    entries_lba, n, esize, ecrc = struct.unpack_from('<QIII', raw, 72)
    h = dict(revision=rev, header_size=hsize, my_lba=my, alt_lba=alt, first=first, last=last, entries_lba=entries_lba,
             n=n, esize=esize, guid=str(uuid.UUID(bytes_le=raw[56:72])))
    problems = []
    if rev != 0x00010000:
        problems.append('GPT header at LBA %d: revision %#x' % (lba, rev))
    if not 92 <= hsize <= sector:
        problems.append('GPT header at LBA %d: header size %d' % (lba, hsize))
        return h, problems
    zeroed = raw[:16] + b'\0\0\0\0' + raw[20:hsize]
    if _crc(zeroed) != crc:
        problems.append('GPT header at LBA %d: wrong CRC32' % lba)
    if my != lba:
        problems.append('GPT header at LBA %d: it says it is at LBA %d' % (lba, my))
    if first > last:
        problems.append('GPT header at LBA %d: the usable range is empty' % lba)
    if esize < 128 or esize & (esize - 1) or n == 0 or n * esize > (1 << 20):
        problems.append('GPT header at LBA %d: table of %d x %d bytes' % (lba, n, esize))
        return h, problems
    table = read(entries_lba * sector, n * esize)
    if len(table) != n * esize or _crc(table) != ecrc:
        problems.append('GPT table of the header at LBA %d: wrong CRC32' % lba)
    else:
        h['partitions'] = []
        for i in range(n):
            e = table[i * esize:(i + 1) * esize]
            if any(e[:16]):
                h['partitions'].append(dict(type=str(uuid.UUID(bytes_le=e[:16])), first=struct.unpack_from('<Q', e, 32)[0],
                                            last=struct.unpack_from('<Q', e, 40)[0],
                                            name=e[56:128].decode('utf-16-le', 'replace').split('\0')[0]))
    return h, problems


def check(read, total_sectors=None, sector=512, strict_size=False):
    """read(offset, length) -> bytes. -> (problems, warnings, info). No problems = what strict firmware accepts."""
    problems, warnings, info = [], [], {}
    mbr = read(0, 512)
    if len(mbr) < 512 or mbr[510:512] != b'\x55\xaa':
        return ['sector 0 has no MBR signature (55 AA)'], warnings, info
    ents = [mbr[446 + 16 * i:462 + 16 * i] for i in range(4)]
    boot, kind = ents[0][0], ents[0][4]
    start, size = struct.unpack_from('<II', ents[0], 8)
    info.update(boot_flag=boot, type=kind, start=start, size=size)
    if kind != 0xEE:
        problems.append('the first MBR entry is type %#04x, not the protective 0xEE' % kind)
    if boot != 0x00:
        problems.append('the protective MBR entry has the boot flag %#04x: EDK2-based firmware from before July 2021 ignores the whole '
                        'disk then (the stick is not listed in the boot menu)' % boot)
    if start != 1:
        problems.append('the protective MBR entry starts at sector %d, not 1' % start)
    for i in (1, 2, 3):
        if any(ents[i]):
            problems.append('MBR entry %d is not empty (a hybrid MBR is not what the UEFI specification calls protective, '
                            'and it has never been tried on real firmware)' % (i + 1))
    if total_sectors:
        want = min(total_sectors - 1, 0xFFFFFFFF)
        if size != want:
            (problems if strict_size else warnings).append('the protective MBR entry says %d sectors, the disk has %d (it should say %d)'
                                                           % (size, total_sectors, want))
    h, p = _header(read, 1, sector)
    problems += p
    info['gpt'] = h
    if h:
        if total_sectors and h['alt_lba'] != total_sectors - 1:
            (problems if strict_size else warnings).append('the backup GPT header is at LBA %d, the disk ends at LBA %d'
                                                           % (h['alt_lba'], total_sectors - 1))
        b, p = _header(read, h['alt_lba'], sector)
        if total_sectors and h['alt_lba'] >= total_sectors:
            problems.append('the backup GPT header is beyond the end of the disk')
        elif p:
            problems += ['backup: ' + x for x in p]
        elif b['alt_lba'] != 1:
            problems.append('backup: the backup header does not point back to LBA 1')
        info['backup'] = b
        if h.get('partitions') is not None and not any(x['type'] == GUID_ESP for x in h['partitions']):
            problems.append('the GPT has no EFI system partition')
    return problems, warnings, info


def check_path(path, strict_size=False):
    """An image file or a block device. -> (problems, warnings, info)"""
    fd = os.open(path, os.O_RDONLY)
    try:
        end = os.lseek(fd, 0, os.SEEK_END)
        sector = 512
        try:                                                       # a block device may have 4096-byte sectors
            import fcntl
            sector = struct.unpack('i', fcntl.ioctl(fd, 0x1268, b'\0' * 4))[0]
        except (OSError, ImportError):
            pass
        return check(lambda off, n: os.pread(fd, n, off), end // sector if sector else None, sector, strict_size)
    finally:
        os.close(fd)


# ------------------------------------------------------------------------------------------------ the check, checked
def selftest():
    bad = []

    def expect(ok, what):
        print('  %s  %s' % ('ok  ' if ok else 'FAIL', what))
        if not ok:
            bad.append(what)

    def make(path, mib=64):
        with open(path, 'wb') as f:
            f.truncate(mib << 20)
        subprocess.run(['sfdisk', '-q', path], input='label: gpt\nstart=1MiB, size=1MiB, type=%s, name="BIOS boot"\n'
                       'size=8MiB, type=%s, name="EFI system"\ntype=L, name="PrivOS"\n' % (GUID_BIOS, GUID_ESP),
                       text=True, check=True, capture_output=True)

    def patch(path, off, data):
        with open(path, 'r+b') as f:
            f.seek(off)
            f.write(data)

    with tempfile.TemporaryDirectory(prefix='pmbrcheck-') as d:
        img = os.path.join(d, 'good.img')
        make(img)
        p, w, info = check_path(img)
        expect(not p and not w, 'a plain sfdisk image is fine: %s %s' % (p, w))
        expect(info['gpt']['partitions'][1]['type'] == GUID_ESP, 'the partitions are read')
        cases = [
            ('the boot flag', lambda f: patch(f, 446, b'\x80'), 'boot flag'),
            ('a boot flag of 0x01', lambda f: patch(f, 446, b'\x01'), 'boot flag'),
            ('a hybrid MBR (flag on a second entry)', lambda f: patch(f, 462, b'\x80\xfe\xff\xff\xef\xfe\xff\xff' + struct.pack('<II', 4096, 16384)),
             'hybrid'),
            ('a type that is not 0xEE', lambda f: patch(f, 450, b'\x83'), 'not the protective'),
            ('a protective entry that starts elsewhere', lambda f: patch(f, 454, struct.pack('<I', 2)), 'not 1'),
            ('no MBR signature', lambda f: patch(f, 510, b'\0\0'), 'signature'),
            ('a damaged GPT header', lambda f: patch(f, 512 + 40, b'\xff'), 'CRC32'),
            ('a damaged GPT table', lambda f: patch(f, 1024 + 8, b'\xff'), 'CRC32'),
            ('a damaged backup header', lambda f: patch(f, (64 << 20) - 512 + 40, b'\xff'), 'backup'),
            ('no backup header', lambda f: patch(f, (64 << 20) - 512, bytes(512)), 'no GPT header'),
        ]
        for what, change, word in cases:
            bad_img = os.path.join(d, 'bad.img')
            with open(img, 'rb') as a, open(bad_img, 'wb') as b:
                b.write(a.read())
            change(bad_img)
            p, w, _ = check_path(bad_img)
            expect(any(word in x for x in p), '%s is found: %s' % (what, (p or ['nothing'])[0][:90]))
        # a size that does not fit: a warning for an image, a problem for a stick
        big = os.path.join(d, 'big.img')
        with open(img, 'rb') as a, open(big, 'wb') as b:
            b.write(a.read())
        with open(big, 'r+b') as f:
            f.truncate(96 << 20)
        p, w, _ = check_path(big)
        expect(not any('boot flag' in x for x in p) and w, 'an image written to a bigger disk is only a warning: %s' % (w or ['-'])[0][:90])
        p, w, _ = check_path(big, strict_size=True)
        expect(len(p) >= 2, 'on a stick the size and the backup position are problems: %d' % len(p))
    print('pmbrcheck selftest: %d problem(s)' % len(bad))
    return 1 if bad else 0


def main(argv):
    if argv[1:] == ['--selftest']:
        return selftest()
    if len(argv) != 2 or argv[1].startswith('-'):
        print(__doc__.split('\n\n')[0])
        return 2
    p, w, info = check_path(argv[1])
    g = info.get('gpt') or {}
    print('%s: boot flag %s, entry type %s, %d partitions' % (argv[1], '%#04x' % info['boot_flag'] if 'boot_flag' in info else '?',
                                                           '%#04x' % info['type'] if 'type' in info else '?', len(g.get('partitions') or [])))
    for x in w:
        print('  warning: ' + x)
    for x in p:
        print('  PROBLEM: ' + x)
    print('verdict: %s' % ('what strict firmware accepts' if not p else 'strict firmware may refuse this'))
    return 1 if p else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
