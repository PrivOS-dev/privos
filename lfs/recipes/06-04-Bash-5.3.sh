#!/bin/bash
# Bash-5.3
# PKG: Bash-5.3
./configure --prefix=/usr                      \
            --build=$(sh support/config.guess) \
            --host=$LFS_TGT                    \
            --without-bash-malloc              \
            --docdir=/usr/share/doc/bash-5.3

make

make DESTDIR=$LFS install

ln -sv bash $LFS/bin/sh
