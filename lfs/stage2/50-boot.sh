#!/bin/bash
# GRUB menu of the PrivOS image. mkimage.sh builds the boot loaders themselves (BIOS core image in the BIOS-boot
# partition, BOOTX64.EFI / BOOTIA32.EFI on the EFI system partition); both read /boot/grub/grub.cfg from here.
# The root is found by its filesystem label (the initramfs does the same): the image works on any disk and bus.
# Systems made by the PrivOS installer get a grub.cfg of their own with UUIDs instead.
set -euo pipefail
install -d /boot/grub /usr/lib/privos/install
# the template (also used by the installer for the systems it makes); this image finds its root by label
install -m644 /recipes/branding/install/grub.cfg.in /usr/lib/privos/install/grub.cfg.in
sed -e 's|@BOOT@|/boot|g' -e 's|@ROOT@|root=LABEL=privos|' -e 's|@TIMEOUT@|1|' -e 's|@STYLE@|hidden|' -e '/^@EXTRA@$/d' \
    /usr/lib/privos/install/grub.cfg.in > /boot/grub/grub.cfg
# the environment block the menu reads (privos-gfxwatch / privos-gfxmode write saved_entry into it): 1 KiB, GRUB writes it in place
[ -s /boot/grub/grubenv ] || grub-editenv /boot/grub/grubenv create
echo "boot: grub.cfg and grubenv written"
