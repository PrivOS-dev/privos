#!/bin/bash
# Bc-7.0.3
# PKG: Bc-7.0.3
CC='gcc -std=c99' ./configure --prefix=/usr -G -O3 -r

make

make install
