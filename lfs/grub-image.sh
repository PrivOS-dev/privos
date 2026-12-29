# Sourced by mkimage.sh and mkiso.sh (they have sourced config.env): GRUB as one file with everything in it that it needs to find and start PrivOS.
# Made with the grub-mkimage of the rootfs (same version as the modules in /usr/lib/grub), without root.

gm() {   # gm PLATFORM OUTPUT [more grub-mkimage args]  -> $LFS/tmp/OUTPUT
  local plat=$1 out=$2; shift 2
  local mods=$plat; mods=${mods%-eltorito}                  # (the same modules, another first stage)
  unshare --map-root-user --map-auto --mount --pid --fork --kill-child bash -c '
    exec chroot "$0" /usr/bin/env -i PATH=/usr/bin:/usr/sbin HOME=/root grub-mkimage -O "$1" -d "/usr/lib/grub/$2" -o "$3" "${@:4}"' \
    "$LFS" "$plat" "$mods" "/tmp/$out" "$@"
}
COMMON="part_gpt part_msdos ext2 fat normal linux boot configfile echo test search search_label search_fs_uuid gzio sleep reboot halt chain cat ls regexp all_video loadenv"
