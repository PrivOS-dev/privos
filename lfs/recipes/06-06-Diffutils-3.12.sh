#!/bin/bash
# Diffutils-3.12
# PKG: Diffutils-3.12
./configure --prefix=/usr   \
            --host=$LFS_TGT \
            gl_cv_func_strcasecmp_works=yes \
            --build=$(./build-aux/config.guess)

make

make DESTDIR=$LFS install
