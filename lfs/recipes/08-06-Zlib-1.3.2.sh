#!/bin/bash
# Zlib-1.3.2
# PKG: Zlib-1.3.2
./configure --prefix=/usr

make

make install

rm -fv /usr/lib/libz.a
