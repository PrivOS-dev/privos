#!/bin/bash
# Runs INSIDE the chroot: builds the PrivOS kernel (linux-7.1.8) from /sources.
#   config = defconfig + kvm_guest.config + kernel.fragment (systemd, Tor firewall, hardening, speed)
#                                         + kernel-hw.fragment (drivers for real hardware: everything common, as modules)
#                                         + kernel-hw2.fragment (more of them, made by tools/kernel-hw-audit.py)
# stage2/kcheck.py then verifies the result: a required option that went missing stops the build here instead of
# showing up as "no network" on somebody's laptop.
# The build tree stays in /sources/linux-7.1.8: the out-of-tree modules (NVIDIA open modules, stage3/D-*) are built
# against it and signed with its key (MODULE_SIG_FORCE=y). stage2.sh stage keeps /sources out of the image.
set -euo pipefail
cd /sources; rm -rf linux-7.1.8; tar -xf linux-7.1.8.tar.xz; cd linux-7.1.8
export KBUILD_BUILD_USER=privos KBUILD_BUILD_HOST=privos    # the kernel banner carries no name of the builder
make mrproper
patch -Np1 -i /recipes/stage2/kernel-spoof.patch            # what programs are told about the hardware (arch/x86/kernel/privos_spoof.c)
# PrivOS boot logo (made by assets/make-assets.py) instead of the default penguin
if [ -s /recipes/branding/kernel-logo.ppm ]; then install -m644 /recipes/branding/kernel-logo.ppm drivers/video/logo/logo_linux_clut224.ppm; fi
make defconfig
make kvm_guest.config
for f in kernel.fragment kernel-hw.fragment kernel-hw2.fragment; do
  scripts/kconfig/merge_config.sh -m .config "/recipes/stage2/$f" > "/sources/merge-$f.log" 2>&1 || true
done
make olddefconfig
python3 -I /recipes/stage2/kcheck.py .config /recipes/stage2/kernel-required.txt \
  /recipes/stage2/kernel.fragment /recipes/stage2/kernel-hw.fragment /recipes/stage2/kernel-hw2.fragment | tee /sources/kcheck.log
make -j"$(nproc)"
make INSTALL_MOD_STRIP=1 modules_install      # strips, signs (MODULE_SIG_ALL), zstd-compresses and runs depmod
mkdir -p /boot
cp -fv arch/x86/boot/bzImage /boot/vmlinuz-privos
cp -fv System.map /boot/System.map-privos
cp -fv .config /boot/config-privos
echo "banner: $(grep -a -o 'Linux version [^#]*' vmlinux | head -1)"
echo "modules: $(find /usr/lib/modules/*-privos -name '*.ko*' | wc -l) files, $(du -sh /usr/lib/modules/*-privos | cut -f1)"
