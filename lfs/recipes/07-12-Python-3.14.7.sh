#!/bin/bash
# Python-3.14.7
# PKG: Python-3.14.7
./configure --prefix=/usr       \
            --enable-shared     \
            --without-ensurepip \
            --without-static-libpython

make

make install
