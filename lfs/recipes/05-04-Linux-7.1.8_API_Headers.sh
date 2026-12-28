#!/bin/bash
# Linux-7.1.8 API Headers
# PKG: Linux-7.1.8
make mrproper

make headers
find usr/include -type f ! -name '*.h' -delete
cp -rv usr/include $LFS/usr
