#!/usr/bin/python3 -I
"""Clears the boot flag (0x80) of the protective MBR on a PrivOS stick.

Some UEFI firmware (older EDK2-based code) does not accept a GPT disk whose protective MBR entry
carries the boot flag, and then shows no UEFI entry for the stick at all. The flag is only there for very old BIOS machines.
(EDK2 before July 2021: PartitionDxe only took a protective MBR entry with BootIndicator == 0x00; QEMU's OVMF is newer and
ignores the flag, so the VM tests never showed it.)

Only a stick written from the image 0.1.0-rc1 needs this: later images leave the flag clear, and privos-flash from 0.1.0-rc2 on clears it
when it writes an rc1 image. (`parted /dev/sdX disk_set pmbr_boot off` does the same.)

Changes exactly one byte (offset 446 of the first sector), and only on a removable disk that holds a PrivOS image.
Nothing is written unless every check passes.

    sudo python3 clear-pmbr-flag.py /dev/sdX
"""
import os
import sys


def patch(dev, sysblock='/sys/block'):
    """-> (ok, text)."""
    name = os.path.basename(os.path.realpath(dev))
    try:
        removable = open('%s/%s/removable' % (sysblock, name)).read().strip()
    except OSError:
        return False, 'Stopped: %s is not a whole disk. Nothing was changed.' % dev
    if removable != '1':
        return False, 'Stopped: %s is not a removable disk. Nothing was changed.' % dev
    fd = os.open(dev, os.O_RDWR)
    try:
        mbr = bytearray(os.pread(fd, 512, 0))
        header = os.pread(fd, 8, 512)
        entries = os.pread(fd, 128 * 128, 1024)
        if mbr[510:512] != b'\x55\xaa' or mbr[450] != 0xEE or header != b'EFI PART':
            return False, 'Stopped: %s has no GPT with a protective MBR. Nothing was changed.' % dev
        if 'PrivOS'.encode('utf-16-le') not in entries:
            return False, 'Stopped: %s does not hold a PrivOS image. Nothing was changed.' % dev
        if mbr[446] == 0:
            return True, 'The boot flag is already clear. Nothing to do.'
        old = mbr[446]
        mbr[446] = 0
        os.pwrite(fd, bytes(mbr), 0)
        os.fsync(fd)
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)      # read it back from the stick, not from the cache
        except OSError:
            pass
        back = os.pread(fd, 512, 0)
        if back != bytes(mbr):
            return False, 'The stick does not hold what was written (a faulty stick?).'
        return True, 'Done: boot flag 0x%02x cleared (one byte changed) on %s.' % (old, dev)
    finally:
        os.close(fd)


def main(argv):
    if len(argv) != 2 or argv[1].startswith('-'):
        print('usage: sudo python3 clear-pmbr-flag.py /dev/sdX')
        return 2
    if os.geteuid() != 0:
        print('This needs root: run it with sudo.')
        return 2
    try:
        ok, text = patch(argv[1])
    except OSError as e:
        ok, text = False, 'Stopped: %s' % e
    print(text)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))
