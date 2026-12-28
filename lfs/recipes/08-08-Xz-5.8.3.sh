#!/bin/bash
# Xz-5.8.3
# PKG: Xz-5.8.3
./configure --prefix=/usr    \
            --disable-static \
            --docdir=/usr/share/doc/xz-5.8.3

make

make install
