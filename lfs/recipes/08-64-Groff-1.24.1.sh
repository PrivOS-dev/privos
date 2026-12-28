#!/bin/bash
# Groff-1.24.1
# PKG: Groff-1.24.1
PAGE=A4 ./configure --prefix=/usr

make -j1

make install
