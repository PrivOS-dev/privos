#!/bin/bash
# Runs inside the chroot: installs the initramfs generator and builds /boot/initramfs-privos.img (+ /boot/ucode.img
# when CPU microcode is installed under /usr/lib/firmware). Run again after a new kernel or new firmware.
set -euo pipefail
D=/usr/lib/privos/initramfs
install -d $D
sed -e '/^# @USE_BUILD@/{r /recipes/branding/update/use-build.sh' -e 'd}' /recipes/stage2/initramfs-init > $D/init
grep -q '^use_build() {' $D/init
chmod 755 $D/init
install -m644 /recipes/stage2/initramfs-programs.list $D/programs.list
install -m644 /recipes/stage2/initramfs-modules.list $D/modules.list
install -m755 /recipes/stage2/privos-mkinitramfs /usr/sbin/privos-mkinitramfs

# what opens an encrypted disk at the start (branding/src/privos-unlock.c), and every keyboard layout that the installer offers, as a table for the console
if [ -e /usr/include/libcryptsetup.h ]; then
  gcc -std=gnu11 -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie -Wl,-z,relro,-z,now -s \
    -o /usr/sbin/privos-unlock /recipes/branding/src/privos-unlock.c -lcryptsetup -ljson-c -lcrypto
fi
# ... and what asks the chip of the computer (TPM) for it; the settings use it, too (branding/keystick/stick.py)
if [ -e /usr/include/tss2/tss2_esys.h ]; then
  gcc -std=gnu11 -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie -Wl,-z,relro,-z,now -s \
    -o /usr/sbin/privos-tpm /recipes/branding/src/privos-tpm.c -ltss2-esys -ltss2-mu -ltss2-rc -ltss2-tcti-device -lcrypto
fi
rm -rf $D/keymaps
install -d $D/keymaps
python3 -I -B - > /tmp/keymaps <<'EOT'
import sys
sys.path.insert(0, '/recipes/branding/ui')
import install_ui
print('\n'.join(sorted({k[1] for k in install_ui.KEYBOARDS})))
EOT
while read -r m; do
  loadkeys -q -u -b "$m" > $D/keymaps/"$m".bmap
  [ "$(head -c 7 $D/keymaps/"$m".bmap)" = bkeymap ]
done < /tmp/keymaps
rm -f /tmp/keymaps
/usr/sbin/privos-mkinitramfs
