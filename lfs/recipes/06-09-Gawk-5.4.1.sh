#!/bin/bash
# Gawk-5.4.1
# PKG: Gawk-5.4.1
sed -i 's/extras//' Makefile.in

./configure --prefix=/usr   \
            --host=$LFS_TGT \
            --build=$(build-aux/config.guess)

make

make DESTDIR=$LFS install
