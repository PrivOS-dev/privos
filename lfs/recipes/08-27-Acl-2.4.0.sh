#!/bin/bash
# Acl-2.4.0
# PKG: Acl-2.4.0
./configure --prefix=/usr    \
            --disable-static \
            --docdir=/usr/share/doc/acl-2.4.0

make

make install
