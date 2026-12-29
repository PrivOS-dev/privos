#!/bin/bash
# PKG: tpm2-tss-4.2.3
# How a program speaks with the TPM chip of the computer. PrivOS has one that does: privos-tpm (branding/src/privos-tpm.c), for "chip and passphrase"
# as the key of the encrypted disk. So only the layer it uses is built, and only the chip itself as the other end.
source /recipes/stage3/lib-B.sh
ac --disable-fapi --disable-policy --disable-doxygen-doc --disable-log-file --disable-weakcrypto --with-crypto=ossl --with-runstatedir=/run \
   --disable-tcti-{mssim,swtpm,pcap,null,libtpms,cmd,spi-helper,spi-ltt2go,spidev,spi-ftdi,i2c-helper,i2c-ftdi}
# the chip belongs to root: no group of users for it, and no rules that would open it
rm -f /usr/lib/udev/rules.d/tpm-udev.rules /etc/udev/rules.d/tpm-udev.rules /usr/lib/sysusers.d/tpm2-tss*.conf /usr/lib/tmpfiles.d/tpm2-tss*.conf \
      /etc/sysusers.d/tpm2-tss*.conf /etc/tmpfiles.d/tpm2-tss*.conf
rm -f /usr/lib/libtss2-*.la
ls -la /usr/lib/libtss2-*.so.*
