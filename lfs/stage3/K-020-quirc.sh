#!/bin/bash
# PKG: quirc-1.2
# Reads QR codes in a picture (C, no dependencies): the static library for privos-qr (stage2/97-files.sh compiles that one).
# QUIRC_MAX_REGIONS: quirc gives every connected spot of the picture a number of its own and stops at 254 of them. A screen with text has many thousands,
# and a large code has more than 254 by itself: with 65534 (two bytes for a pixel) a whole 4K screen is read.
source /recipes/stage3/lib-B.sh
f='-O2 -fPIC -fstack-protector-strong -fcf-protection -D_FORTIFY_SOURCE=3 -DQUIRC_MAX_REGIONS=65534'
for c in decode identify quirc version_db; do gcc -std=gnu11 -Wall $f -Ilib -c lib/$c.c -o $c.o; done
ar rcs libquirc.a decode.o identify.o quirc.o version_db.o
install -m644 libquirc.a /usr/lib/libquirc.a
install -m644 lib/quirc.h /usr/include/quirc.h
