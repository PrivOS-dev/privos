#!/bin/bash
# Bootable disk image without root, for BIOS and UEFI PCs and for virtual machines:
#
#   GPT   p1  1 MiB    BIOS boot  (GRUB's core image for legacy BIOS; boot.img sits in the protective MBR, whose boot flag stays CLEAR
#                                 on purpose: EDK2-based UEFI firmware from before July 2021 ignores a disk that has it, see tools/grub-embed.py)
#         p2  512 MiB  EFI system (FAT32, \EFI\BOOT\BOOTX64.EFI and BOOTIA32.EFI = GRUB for 64-bit and 32-bit UEFI)
#         p3  rest     ext4, label "privos": /, with /boot/grub/grub.cfg, kernel, initramfs
#
#   ./mkimage.sh [size, e.g. 8G]          (called by  ./stage2.sh image)
#   IMG=NAME.img STAGE=stage ./mkimage.sh 8G    build under another name: never over an image that is in use
#   UPDATE=NAME.update IMG=... ./mkimage.sh 8G  and the same system as an update file: what `privos-update` needs of it, packed (squashfs)
# The same file boots in QEMU (SeaBIOS or OVMF), in VirtualBox/VMware/virt-manager, from a USB stick written with dd,
# and on real PCs. The first boot grows partition 3 and its filesystem to the size of the disk (stage2/growfs.sh).
set -euo pipefail
cd "$(dirname "$0")"; HERE=$PWD; source config.env
IMG=${IMG:-privos.img}; STAGE=${STAGE:-stage}; SIZE=${1:-8G}
SEC=512
BIOS_START=2048;  BIOS_SIZE=2048                   # 1 MiB
ESP_START=4096;   ESP_SIZE=$((512 * 2048))         # 512 MiB: also fine for 4K-sector disks (FAT32 needs >= 260 MiB there)
ROOT_START=$((ESP_START + ESP_SIZE))
[ -d "$STAGE" ] || { echo "no $STAGE directory: run ./stage2.sh stage first" >&2; exit 1; }
[ ! -e "$IMG" ] || { echo "$IMG exists: refusing to overwrite it (choose another name with IMG=...)" >&2; exit 1; }
for f in boot/vmlinuz-privos boot/initramfs-privos.img boot/grub/grub.cfg; do
  [ -e "$STAGE/$f" ] || { echo "$STAGE/$f is missing (run ./stage2.sh config and ./stage2.sh stage)" >&2; exit 1; }
done
LABEL=$(grep -om1 'LABEL=privos[0-9]*' "$STAGE/boot/grub/grub.cfg" | cut -d= -f2)      # privos + the number of the build: 16 characters, all that ext4 has room for
[ ${#LABEL} -le 16 ]
truncate -s "$SIZE" "$IMG"
sfdisk -q "$IMG" <<EOT
label: gpt
unit: sectors
first-lba: $BIOS_START

start=$BIOS_START, size=$BIOS_SIZE, type=21686148-6449-6E6F-744E-656564454649, name="BIOS boot"
start=$ESP_START, size=$ESP_SIZE, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="EFI system"
start=$ROOT_START, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="PrivOS"
EOT
root_sectors=$(sfdisk -J "$IMG" | python3 -I -c 'import json,sys; print(json.load(sys.stdin)["partitiontable"]["partitions"][2]["size"])')

# --- p3: ext4 root, filled rootless from the stage tree (mke2fs -d), uid/gid 0 through the user namespace ---
unshare --map-root-user --map-auto mke2fs -q -t ext4 -L "$LABEL" -d "$STAGE" \
  -E root_owner=0:0,offset=$((ROOT_START * SEC)) "$IMG" "$((root_sectors / 2))k"

# --- boot loaders: built with the grub-mkimage of the rootfs (same version as the modules in /usr/lib/grub) ---
mkdir -p "$LFS/tmp"
# First-stage config of the UEFI loaders. It runs before GRUB's "normal" mode exists, so: simple commands only (no
# comments, no if/while). It finds the PrivOS root partition by its label and points the prefix at it; normal mode then
# reads /boot/grub/grub.cfg from there, like on BIOS.
cat > "$LFS/tmp/early-efi.cfg" <<'EOT'
search --no-floppy --label @LABEL@ --set=root
set prefix=($root)/boot/grub
EOT
sed -i "s/@LABEL@/$LABEL/" "$LFS/tmp/early-efi.cfg"
gm() {   # gm PLATFORM OUTPUT [more grub-mkimage args]  -> runs grub-mkimage in the rootfs
  local plat=$1 out=$2; shift 2
  unshare --map-root-user --map-auto --mount --pid --fork --kill-child bash -c '
    exec chroot "$0" /usr/bin/env -i PATH=/usr/bin:/usr/sbin HOME=/root grub-mkimage -O "$1" -d "/usr/lib/grub/$1" -o "$2" "${@:3}"' \
    "$LFS" "$plat" "/tmp/$out" "$@"
}
COMMON="part_gpt part_msdos ext2 fat normal linux boot configfile echo test search search_label search_fs_uuid gzio sleep reboot halt chain cat ls regexp all_video loadenv"
gm i386-pc core.img -p '(,gpt3)/boot/grub' biosdisk $COMMON terminal serial
gm x86_64-efi BOOTX64.EFI -c /tmp/early-efi.cfg -p /EFI/BOOT efi_gop efi_uga efifwsetup $COMMON
gm i386-efi BOOTIA32.EFI -c /tmp/early-efi.cfg -p /EFI/BOOT efi_gop efi_uga efifwsetup $COMMON

# --- p2: FAT32 ESP with the two UEFI fallback loaders (mtools write into the image at an offset, no mount needed) ---
mkfs.vfat -F 32 -n PRIVOS-ESP -S 512 --offset "$ESP_START" "$IMG" "$((ESP_SIZE / 2))" >/dev/null
export MTOOLS_SKIP_CHECK=1
mmd -i "$IMG@@$((ESP_START * SEC))" ::EFI ::EFI/BOOT
mcopy -i "$IMG@@$((ESP_START * SEC))" "$LFS/tmp/BOOTX64.EFI" ::EFI/BOOT/BOOTX64.EFI
mcopy -i "$IMG@@$((ESP_START * SEC))" "$LFS/tmp/BOOTIA32.EFI" ::EFI/BOOT/BOOTIA32.EFI

# --- p1: GRUB for legacy BIOS: boot.img into the MBR, core.img into the BIOS-boot partition ---
python3 -I tools/grub-embed.py "$IMG" "$LFS/usr/lib/grub/i386-pc/boot.img" "$LFS/tmp/core.img" "$BIOS_START"
# what the strictest firmware reads: protective MBR without the boot flag, one entry, valid GPT headers (the build stops otherwise)
python3 -I tools/pmbrcheck.py "$IMG" >/dev/null || { python3 -I tools/pmbrcheck.py "$IMG" >&2; exit 1; }
rm -f "$LFS/tmp/core.img" "$LFS/tmp/BOOTX64.EFI" "$LFS/tmp/BOOTIA32.EFI" "$LFS/tmp/early-efi.cfg"
echo "$IMG ready ($SIZE): BIOS + UEFI (x64, ia32), root partition 3 label $LABEL"

if [ -n "${UPDATE:-}" ]; then
  [ ! -e "$UPDATE" ] || { echo "$UPDATE exists: refusing to overwrite it" >&2; exit 1; }
  build=$(< "$STAGE/usr/share/privos/build-epoch"); out=$(realpath -m "$UPDATE")
  # (a small kernel feature set on purpose: every PrivOS since December 2026 can mount it. No extended attributes: there are none in the tree)
  (cd "$STAGE" && unshare --map-root-user --map-auto mksquashfs usr etc boot var "$out" -comp zstd -Xcompression-level "${UPDATE_LEVEL:-19}" -b 1M \
    -noappend -no-xattrs -no-progress -quiet -mkfs-time "$build" -processors "$(nproc)")
  echo "$UPDATE ready ($(($(stat -c %s "$out") >> 20)) MB)"
fi
