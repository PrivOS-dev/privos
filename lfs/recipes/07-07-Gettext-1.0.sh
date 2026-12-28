#!/bin/bash
# Gettext-1.0
# PKG: Gettext-1.0
./configure --disable-shared

make

cp -v gettext-tools/src/{msgfmt,msgmerge,xgettext} /usr/bin
