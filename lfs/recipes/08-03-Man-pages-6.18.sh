#!/bin/bash
# Man-pages-6.18
# PKG: Man-pages-6.18
rm -v man3/crypt*

make -R GIT=false prefix=/usr install
