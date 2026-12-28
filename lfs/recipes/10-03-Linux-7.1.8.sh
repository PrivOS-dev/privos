#!/bin/bash
# Linux-7.1.8
# PKG: Linux-7.1.8
make mrproper

make menuconfig

make

make modules_install

cp -iv arch/x86/boot/bzImage /boot/vmlinuz-7.1.8-lfs-13.1-systemd

cp -iv System.map /boot/System.map-7.1.8

cp -iv .config /boot/config-7.1.8

cp -r Documentation -T /usr/share/doc/linux-7.1.8
