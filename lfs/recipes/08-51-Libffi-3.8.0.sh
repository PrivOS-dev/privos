#!/bin/bash
# Libffi-3.8.0
# PKG: Libffi-3.8.0
./configure --prefix=/usr    \
            --disable-static \
            --with-gcc-arch=native

make

make install
