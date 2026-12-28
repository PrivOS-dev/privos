#!/bin/bash
# PKG: microcode-20261110
# Intel CPU microcode (the early loader in the kernel applies it from /boot/ucode.img, see stage2/55-initramfs.sh).
set -e
install -d /usr/lib/firmware/intel-ucode /usr/share/licenses/intel-microcode
install -m644 intel-ucode/* /usr/lib/firmware/intel-ucode/
install -m644 license /usr/share/licenses/intel-microcode/license
ls /usr/lib/firmware/intel-ucode | wc -l
