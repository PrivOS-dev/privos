#!/bin/bash
# Starts a PrivOS image in QEMU/KVM.
#   ./run-vm.sh                 direct kernel boot, serial console in this terminal (Ctrl+A, X quits)
#   SELFTEST=1 ./run-vm.sh      same + automatic self-test + power off
#   BOOT=disk ./run-vm.sh       like a real PC: SeaBIOS -> GRUB -> kernel, window with a screen (like tor-vm-kit)
#                               While the pointer is over the window, every key goes to PrivOS (Super too, which your own desktop would keep).
#   BOOT=disk FIRMWARE=uefi ./run-vm.sh   the same with UEFI firmware (OVMF; its variables are a private copy in /tmp)
#   BOOT=disk DISK=target.img STICK=stick.img ./run-vm.sh   a second, empty disk to install to, and a USB stick (for the key stick); a file that is
#                               not there yet is made (20 GB and 1 GB; they take only the room that is used). Afterwards the installed system:
#                               IMG=target.img STICK=stick.img BOOT=disk ./run-vm.sh
#                               To pull the stick while PrivOS runs: Ctrl+Alt+2, `device_del stick`, Ctrl+Alt+1. To plug it in again:
#                               `device_add usb-storage,id=stick,drive=stickfile,removable=on`
#   IMG=privos-v2.img ./run-vm.sh   use another image (default: privos.img). Work on a COPY of the image if you want
#                                   to keep what you do inside the VM: rebuilding an image replaces the file.
cd "$(dirname "$0")"; source config.env
IMG=${IMG:-privos.img}
if [ "${BOOT:-direct}" = disk ]; then
  FW=()
  if [ "${FIRMWARE:-bios}" = uefi ]; then
    VARS=${TMPDIR:-/tmp}/privos-ovmf-vars-$USER.fd; [ -e "$VARS" ] || cp /usr/share/edk2/x64/OVMF_VARS.4m.fd "$VARS"
    FW=(-drive if=pflash,format=raw,unit=0,readonly=on,file=/usr/share/edk2/x64/OVMF_CODE.4m.fd -drive if=pflash,format=raw,unit=1,file="$VARS")
  fi
  MORE=()
  if [ -n "${DISK:-}" ]; then
    [ -e "$DISK" ] || truncate -s 20G "$DISK"
    MORE+=(-drive file="${DISK//,/,,}",if=virtio,format=raw)
  fi
  if [ -n "${STICK:-}" ]; then
    [ -e "$STICK" ] || truncate -s 1G "$STICK"
    MORE+=(-device qemu-xhci -blockdev driver=raw,node-name=stickfile,file.driver=file,file.filename="${STICK//,/,,}"
           -device usb-storage,id=stick,drive=stickfile,removable=on)
  fi
  exec qemu-system-x86_64 -machine q35 -cpu max -enable-kvm -smp "${CPUS:-2}" -m "${MEM:-3G}" "${FW[@]}" \
    -drive file="$IMG",if=virtio,format=raw "${MORE[@]}" -nic user,model=virtio-net-pci -device virtio-rng-pci \
    -display gtk,gl=off,grab-on-hover=on
fi
APPEND="root=PARTLABEL=PrivOS rw console=tty0 console=ttyS0 loglevel=4 ipv6.disable=1"
[ "${SELFTEST:-0}" = 1 ] && APPEND="$APPEND privos.selftest"
INITRD=$LFS/boot/initramfs-privos.img
if [ -e "$LFS/boot/ucode.img" ]; then      # QEMU takes ONE initrd file for a Linux kernel: the kernel reads archives that are glued together
  INITRD=${TMPDIR:-/tmp}/privos-initrd-$USER.img; cat "$LFS/boot/ucode.img" "$LFS/boot/initramfs-privos.img" > "$INITRD"
fi
exec qemu-system-x86_64 -enable-kvm -cpu host -smp "${CPUS:-4}" -m "${MEM:-2G}" \
  -kernel "$LFS/boot/vmlinuz-privos" -initrd "$INITRD" -append "$APPEND" \
  -drive file="$IMG",if=virtio,format=raw \
  -nic user,model=virtio-net-pci \
  -device virtio-rng-pci -nographic
