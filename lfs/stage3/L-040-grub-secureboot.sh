#!/bin/bash
# PKG: grub-2.14
# The part of GRUB for 64-bit UEFI once more, with our patch (grub-2.14-privos.patch): with Secure Boot on, its menu can still start another system of this
# computer, because the UEFI checks that one itself. Everything that GRUB itself reads needs a signature of this computer then (branding/secureboot).
unset {C,CPP,CXX,LD}FLAGS
patch -Np1 -i /recipes/stage3/grub-2.14-privos.patch
sed 's/--image-base/--nonexist-linker-option/' -i configure
./configure --prefix=/usr --sysconfdir=/etc --target=x86_64 --with-platform=efi --disable-efiemu --disable-werror
make -j"${J:-8}"
make install
ls -la /usr/lib/grub/x86_64-efi/{kernel.img,pgp.mod}
