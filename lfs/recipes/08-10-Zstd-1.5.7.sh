#!/bin/bash
# Zstd-1.5.7
# PKG: Zstd-1.5.7
make prefix=/usr

make prefix=/usr install

rm -v /usr/lib/libzstd.a
