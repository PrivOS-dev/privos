#!/bin/bash
# Libtool-2.6.2
# PKG: Libtool-2.6.2
./configure --prefix=/usr

make

make install

rm -fv /usr/lib/libltdl.a
