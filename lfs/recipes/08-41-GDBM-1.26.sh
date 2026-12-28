#!/bin/bash
# GDBM-1.26
# PKG: GDBM-1.26
./configure --prefix=/usr    \
            --disable-static \
            --enable-libgdbm-compat

make

make install
