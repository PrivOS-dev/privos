#!/bin/bash
# PrivOS as an ISO, made without root: for a DVD, for the drive of a virtual machine, or for a USB stick (written as it is, like the disk image).
#
#   ./mkiso.sh NAME.iso                    from the tree that mkimage.sh has made the disk image of (./stage)
#   STAGE=DIR ./mkiso.sh NAME.iso          from another one
#
# It starts the same PrivOS as the disk image, and that can install itself on a disk. The difference: the disk image keeps what is done on it, the ISO is never
# written to. What changes lives in memory and is gone afterwards (iso/init).
#
#   /boot               kernel, microcode and initramfs of PrivOS, and live.img: the /init for this start
#   /privos             system.squashfs: PrivOS, packed.   live.squashfs: the few files that are different on the ISO.   SHA256SUMS: what "Check this medium" compares.
#                       A file whose name is a number: how the boot loader and /init recognise the medium that belongs to them
#   /EFI/BOOT           GRUB for 64-bit and 32-bit UEFI, for those who copy the files to a stick (FAT32) instead of writing the ISO
#   the partitions      1: the ISO itself.  2: the EFI system partition, the same GRUB again.  A BIOS starts GRUB from the first sector (stick) or as El Torito (DVD).
#
# The same tree gives the same ISO, bit by bit. tools/isocheck.py looks at the finished file (this script calls it), tools/isotest.py starts it.
# Needs on this computer: xorriso, mksquashfs, mkfs.vfat, mtools.
set -euo pipefail
cd "$(dirname "$0")"; source config.env; source ./grub-image.sh
ISO=${1:?usage: ./mkiso.sh NAME.iso}; STAGE=${STAGE:-stage}
[ ! -e "$ISO" ] || { echo "$ISO exists: refusing to overwrite it" >&2; exit 1; }
for t in xorriso mksquashfs mkfs.vfat mmd mcopy; do command -v $t >/dev/null || { echo "$t is not installed" >&2; exit 1; }; done
for f in boot/vmlinuz-privos boot/initramfs-privos.img boot/ucode.img boot/grub/grub.cfg usr/share/privos/build-epoch; do
  [ -s "$STAGE/$f" ] || { echo "$STAGE/$f is missing (run ./stage2.sh config and ./stage2.sh stage)" >&2; exit 1; }
done
exfat=("$STAGE"/usr/lib/modules/*/kernel/fs/exfat/exfat.ko.zst)
[ ${#exfat[@]} = 1 ] && [ -s "${exfat[0]}" ] || { echo "$STAGE does not have exactly one exFAT driver" >&2; exit 1; }
build=$(< "$STAGE/usr/share/privos/build-epoch")
version=$(sed -n 's/^VERSION_ID="\([0-9A-Za-z._+-]*\)"$/\1/p' "$STAGE/etc/os-release")
[ -n "$version" ]
export SOURCE_DATE_EPOCH=$build
T=$(mktemp -d "$PWD/tmp-iso.XXXXXX")
trap 'rm -rf "${T:?}"' EXIT
mkdir -p "$T"/iso/{boot/grub,EFI/BOOT,privos} "$T/live/etc/privos"

# --- what is different on the ISO: no root partition in fstab, how much the installer copies (it shows how far it is), and new versions of iso/files
grep -v '^LABEL=privos' "$STAGE/etc/fstab" > "$T/live/etc/fstab"
unshare --map-root-user --map-auto tar -C "$STAGE" --numeric-owner --sparse -cf - . | wc -c > "$T/live/etc/privos/live"
while read -r src dst; do
  [[ -n $src && $src != '#'* ]] || continue
  cmp -s "$src" "$STAGE/$dst" || install -D -m "$(stat -c %a "$STAGE/$dst")" "$src" "$T/live/$dst"
done < iso/files
(cd "$T/live" && find . -type d) | while read -r d; do chmod --reference="$STAGE/$d" "$T/live/$d"; done      # (the folders of the upper layer are the ones that count)
find "$T/live" -exec touch -h -d "@$build" {} +
echo "different on the ISO: $(cd "$T/live" && find . -type f | sort | cut -c2- | tr '\n' ' ')"

# --- the packed files (blocks of 1 MiB, as in the update file. Smaller ones make the ISO 8 % bigger, and a start from a slow stick or a DVD is not faster with them)
squash() {
  env -u SOURCE_DATE_EPOCH unshare --map-root-user --map-auto mksquashfs "$1" "$2" -comp zstd -Xcompression-level 19 -b 1M -noappend -no-xattrs -no-progress -quiet \
    -mkfs-time "$build" -processors "$(nproc)"
}
squash "$STAGE" "$T/iso/privos/system.squashfs"
squash "$T/live" "$T/iso/privos/live.squashfs"

# --- kernel and initramfs as they are, and the /init of the ISO as a small archive that the boot loader puts behind them, with the driver for sticks with exFAT
cp "$STAGE"/boot/{vmlinuz-privos,initramfs-privos.img,ucode.img} "$T/iso/boot/"
python3 -I -B - iso/init "${exfat[0]}" "$T/iso/boot/live.img" <<'EOT'
import importlib.machinery, importlib.util, sys
loader = importlib.machinery.SourceFileLoader('mkinitramfs', 'stage2/privos-mkinitramfs')
mk = importlib.util.module_from_spec(importlib.util.spec_from_loader('mkinitramfs', loader))
loader.exec_module(mk)
c = mk.Cpio()
c.file('init', open(sys.argv[1], 'rb').read(), 0o755)
c.file('exfat.ko.zst', open(sys.argv[2], 'rb').read())
open(sys.argv[3], 'wb').write(c.finish())
EOT
(cd "$T/iso" && find boot privos -type f | sort | xargs sha256sum) > "$T/SHA256SUMS"
mv "$T/SHA256SUMS" "$T/iso/privos/SHA256SUMS"
id=$(sha256sum "$T/iso/privos/SHA256SUMS" | cut -c1-16)
echo "PrivOS $version, built $build" > "$T/iso/privos/$id"

# --- the boot loaders
args=$(sed -n 's/^set privos_args="\(.*\)"$/\1/p' "$STAGE/boot/grub/grub.cfg")
[ -n "$args" ]
sed -e "s|@ID@|$id|g" -e "s|@VERSION@|$version|g" -e "s|@ARGS@|$args|g" iso/grub.cfg.in > "$T/iso/boot/grub/grub.cfg"
mkdir -p "$LFS/tmp"
cat > "$LFS/tmp/early-iso.cfg" <<EOT
search --no-floppy --file --set=root /privos/$id
set prefix=(\$root)/boot/grub
EOT
gm i386-pc-eltorito eltorito.img -c /tmp/early-iso.cfg -p /boot/grub biosdisk iso9660 $COMMON
gm x86_64-efi BOOTX64.EFI -c /tmp/early-iso.cfg -p /boot/grub efi_gop efi_uga efifwsetup iso9660 $COMMON
gm i386-efi BOOTIA32.EFI -c /tmp/early-iso.cfg -p /boot/grub efi_gop efi_uga efifwsetup iso9660 $COMMON
cp "$LFS/tmp/eltorito.img" "$T/iso/boot/grub/"
cp "$LFS"/tmp/BOOT{X64,IA32}.EFI "$T/iso/EFI/BOOT/"
rm -f "$LFS"/tmp/{early-iso.cfg,eltorito.img,BOOTX64.EFI,BOOTIA32.EFI}

sed -e "s|@VERSION@|$version|g" -e 's/$/\r/' iso/README.TXT.in > "$T/iso/README.TXT"
find "$T/iso" -exec touch -h -d "@$build" {} +

truncate -s 8M "$T/efi.img"
mkfs.vfat --invariant -F 16 -s 1 -n PRIVOS-ESP -i "$(printf %08x "$build")" "$T/efi.img" >/dev/null
export MTOOLS_SKIP_CHECK=1
mmd -i "$T/efi.img" ::EFI ::EFI/BOOT
mcopy -m -i "$T/efi.img" "$T"/iso/EFI/BOOT/BOOT{X64,IA32}.EFI ::EFI/BOOT/

# --- the ISO. Its first sector is for a stick: a BIOS starts it (boot_hybrid.img), a UEFI finds a GPT. The entry of the protective MBR has no boot flag
# (tools/grub-embed.py says why); the flag that some old BIOS wants to see somewhere is on an empty entry (--mbr-force-bootable)
xorriso -as mkisofs -r -V "PRIVOS_${version//[^0-9A-Za-z]/_}" -A "PrivOS $version ($build)" \
  --grub2-mbr "$LFS/usr/lib/grub/i386-pc/boot_hybrid.img" --protective-msdos-label --mbr-force-bootable -partition_cyl_align off -partition_offset 16 \
  -append_partition 2 C12A7328-F81F-11D2-BA4B-00A0C93EC93B "$T/efi.img" -appended_part_as_gpt -iso_mbr_part_type EBD0A0A2-B9E5-4433-87C0-68B6B72699C7 \
  -c /boot/boot.cat -b /boot/grub/eltorito.img -no-emul-boot -boot-load-size 4 -boot-info-table --grub2-boot-info \
  -eltorito-alt-boot -e --interval:appended_partition_2:all:: -no-emul-boot \
  -o "$T/new.iso" "$T/iso" 2> "$T/xorriso.log" || { cat "$T/xorriso.log" >&2; exit 1; }
python3 -I -B tools/isocheck.py "$T/new.iso" "$STAGE" || exit 1
mv -n "$T/new.iso" "$ISO"
echo "$ISO ready ($(($(stat -c %s "$ISO") >> 20)) MB): PrivOS $version, built $build; BIOS + UEFI (x64, ia32)"
