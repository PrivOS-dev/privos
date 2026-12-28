#!/bin/bash
# D-Bus-1.16.2
# PKG: dbus-1.16.2
mkdir build
cd    build

meson setup --prefix=/usr --buildtype=release --wrap-mode=nofallback ..

ninja

ninja install

ln -sfv /etc/machine-id /var/lib/dbus
