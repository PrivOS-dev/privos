#!/bin/bash
# PKG: libostree-2026.8
# OSTree: the content-addressed store and the downloader behind Flatpak's apps and runtimes. Pulls over libcurl (the default has no
# network support), signatures through gpgme. No soup, no composefs, no SELinux, no Avahi, no systemd, no rofiles-fuse, no man pages.
source /recipes/stage3/lib-B.sh
ac --with-curl --without-soup --without-soup3 --with-gpgme --without-composefs --without-selinux --without-avahi \
   --without-libsystemd --disable-rofiles-fuse --disable-man --disable-introspection --disable-gtk-doc \
   --without-dracut --without-mkinitcpio
pkg-config --modversion ostree-1
