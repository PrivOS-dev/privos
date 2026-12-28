#!/bin/bash
# Attr-2.6.0
# PKG: Attr-2.6.0
./configure --prefix=/usr     \
            --disable-static  \
            --sysconfdir=/etc \
            --docdir=/usr/share/doc/attr-2.6.0

make

make install
