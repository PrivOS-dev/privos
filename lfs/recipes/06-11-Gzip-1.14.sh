#!/bin/bash
# Gzip-1.14
# PKG: Gzip-1.14
./configure --prefix=/usr --host=$LFS_TGT

make

make DESTDIR=$LFS install
