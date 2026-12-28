#!/bin/bash
# Sed-4.10
# PKG: Sed-4.10
./configure --prefix=/usr   \
            --host=$LFS_TGT \
            --build=$(./build-aux/config.guess)

make

make DESTDIR=$LFS install
