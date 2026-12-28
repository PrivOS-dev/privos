#!/usr/bin/env python3
"""Write GRUB (i386-pc) into a GPT disk image without root - what grub-bios-setup does when the core image is embedded:

    python3 -I tools/grub-embed.py IMAGE boot.img core.img BIOS_BOOT_LBA

* boot.img (512 bytes) goes into the protective MBR. Bytes 0x1B8..0x1FD (disk signature + partition table) are kept, with ONE
  exception: the boot flag of the protective entry (type 0xEE) is forced to 0x00. The UEFI specification says a protective MBR is not
  bootable and that firmware must ignore the flag, but EDK2-based firmware from before July 2021 (still shipped by some vendors) does
  not: it then ignores the whole GPT, finds no EFI system partition and lists no boot entry for the stick. (0.1.0-rc1 set the flag
  for the sake of old BIOSes; what leaving it off costs is written down in docs/INSTALL.md.)
* core.img goes to BIOS_BOOT_LBA, the start of the "BIOS boot" partition (type 21686148-6449-6E6F-744E-656564454649)
* the pointer to the core image's first sector (boot sector offset 0x5C) and the block list at the end of the first core sector are set
"""
import struct
import sys

img_path, boot_path, core_path, core_lba = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
boot = open(boot_path, 'rb').read()
core = bytearray(open(core_path, 'rb').read())
assert len(boot) == 512, 'boot.img must be 512 bytes'
nsec = (len(core) + 511) // 512
core += b'\0' * (nsec * 512 - len(core))
assert nsec <= 2048, 'core.img (%d sectors) does not fit into the BIOS-boot partition (1 MiB)' % nsec

with open(img_path, 'r+b') as f:
    mbr = bytearray(f.read(512))
    assert mbr[510:512] == b'\x55\xaa', 'the image has no (protective) MBR'
    assert mbr[446 + 4] == 0xEE, 'not a GPT image (the first MBR entry is not 0xEE)'
    assert not any(mbr[446 + 16:510]), 'the protective MBR has more than one entry'
    new = bytearray(boot)
    new[0x1b8:0x1fe] = mbr[0x1b8:0x1fe]           # keep disk signature + partition table
    new[446] = 0x00                               # boot flag of the protective entry: clear (see above)
    new[0x1fe:0x200] = b'\x55\xaa'
    struct.pack_into('<Q', new, 0x5c, core_lba)   # core.img starts at this LBA
    # block list (start:8, len:2, segment:2) in the last 12 bytes of the first core sector: the rest of the core image
    # follows from core_lba+1, loaded at segment 0x800 + 0x20 (one sector behind the start)
    struct.pack_into('<QHH', core, 512 - 12, core_lba + 1, nsec - 1, 0x820)
    f.seek(0); f.write(new)
    f.seek(core_lba * 512); f.write(core)
    f.seek(0)
    back = f.read(512)
assert back[446] == 0x00 and back[450] == 0xEE and back[447:0x1fe] == mbr[447:0x1fe], 'the partition table of the image was changed'
print('GRUB embedded: boot.img in the MBR (boot flag of the protective entry clear), core.img %d sectors from LBA %d' % (nsec, core_lba))
