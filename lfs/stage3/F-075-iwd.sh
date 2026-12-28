#!/bin/bash
# PKG: iwd-3.12
# Wi-Fi daemon (WPA2/WPA3 personal and enterprise, hotspots) and its command line client iwctl.
source /recipes/stage3/lib-B.sh
ac --enable-external-ell --disable-manual-pages --enable-systemd-service \
   --with-systemd-unitdir=/usr/lib/systemd/system --with-systemd-networkdir=/usr/lib/systemd/network --with-dbus-datadir=/usr/share
ls /usr/libexec/iwd /usr/bin/iwctl
