#!/bin/bash
# PKG: libwebp-1.6.0
source /recipes/stage3/lib-B.sh
ac --enable-libwebpmux --enable-libwebpdemux --enable-libwebpdecoder \
   --disable-gl --disable-sdl --disable-png --disable-jpeg --disable-tiff --disable-gif
