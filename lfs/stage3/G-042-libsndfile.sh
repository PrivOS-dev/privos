#!/bin/bash
# PKG: libsndfile-1.2.2
source /recipes/stage3/lib-B.sh
# PulseAudio's meson.build asks for libsndfile >= 1.0.20 even when only the client library is built. No FLAC, Vorbis, Opus or MPEG
# back ends (--disable-external-libs): WAV, AIFF and the other built-in formats are all that anything here reads.
# libsndfile 1.2.2's ALAC code declares its own enum "bool" with the constants false/true: GCC 15 compiles C as C23 by default, where those are keywords
CFLAGS="$CFLAGS -std=gnu17" ac --disable-external-libs --disable-mpeg --disable-sqlite --disable-alsa --disable-full-suite --disable-octave --disable-bow-docs
pkg-config --modversion sndfile
