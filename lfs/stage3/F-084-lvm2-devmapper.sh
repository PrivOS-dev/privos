#!/bin/bash
# PKG: LVM2.2.03.44
# (the download is LVM2.2.03.44.tgz; rootfs/sources/LVM2.2.03.44.tar.gz is a symlink to it, because run-recipe.sh looks for *.tar.*)
# Only the device mapper of LVM2: libdevmapper, dmsetup and the udev rules that make /dev/mapper/* and /dev/disk/by-uuid work for
# encrypted disks. LVM itself (logical volumes) is not built.
source /recipes/stage3/lib-B.sh
./configure --prefix=/usr --sysconfdir=/etc --localstatedir=/var --enable-pkgconfig --enable-udev_sync --enable-udev_rules \
            --disable-selinux --disable-readline --disable-nls --disable-lvmpolld --disable-lvmlockd-dlm --disable-lvmlockd-sanlock \
            --with-udev-prefix=/usr --with-systemdsystemunitdir=/usr/lib/systemd/system
# parallel make of the install target races on dmsetup (two jobs link it at once): finish the build, then install serially
make -j"$J" device-mapper || true
make -j1 device-mapper
make -j1 install_device-mapper
pkg-config --modversion devmapper
