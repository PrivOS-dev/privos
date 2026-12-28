#!/bin/sh
# Grows with the disk. The PrivOS disk image is a GPT disk whose LAST partition is the root filesystem; when the image
# was written to a bigger disk (USB stick) or the virtual disk was enlarged (qemu-img resize, truncate -s), the backup
# GPT is moved to the new end of the disk, the root partition is extended to it and the ext4 inside is grown online.
# Otherwise nothing happens. Runs only where /etc/privos/growfs exists: systems made by the installer do not have it
# (there the free space behind the partition was left free on purpose, e.g. for another operating system).
set -eu
root=$(findmnt -no SOURCE /) || exit 0                  # e.g. /dev/vda3, /dev/nvme0n1p3, /dev/sdb3
[ -b "$root" ] || exit 0
name=${root#/dev/}
[ -e "/sys/class/block/$name/partition" ] || exit 0       # not a plain partition (LUKS, LVM, ...)
part=$(cat "/sys/class/block/$name/partition")
dname=$(basename "$(dirname "$(readlink -f "/sys/class/block/$name")")")
disk=/dev/$dname
[ "$(lsblk -dno PTTYPE "$disk" 2>/dev/null)" = gpt ] || exit 0
start=$(cat "/sys/class/block/$name/start"); size=$(cat "/sys/class/block/$name/size")
for p in /sys/class/block/"$dname"/"$dname"*/start; do    # the root partition must be the last one on the disk
  [ "$(cat "$p")" -gt "$start" ] && exit 0
done
total=$(cat "/sys/class/block/$dname/size")
# the backup GPT lives in the last 33 sectors: move it to the end of the (new) disk first
sfdisk --quiet --no-reread --no-tell-kernel --relocate gpt-bak-std "$disk" >/dev/null 2>&1 || true
free=$((total - 34 - start - size))
[ "$free" -gt 4096 ] || exit 0                          # less than 2 MiB free: nothing to do
echo "growfs: $((free / 2048)) MiB behind partition $part -> growing"
echo ', +' | sfdisk --quiet --no-reread --no-tell-kernel -N "$part" "$disk"
partx --update --nr "$part" "$disk"
resize2fs "$root"
