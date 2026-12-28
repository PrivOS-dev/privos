#!/bin/bash
# Libcap-2.78
# PKG: Libcap-2.78
sed -i '/install -m.*STA/d' libcap/Makefile

make prefix=/usr lib=lib

make prefix=/usr lib=lib install
