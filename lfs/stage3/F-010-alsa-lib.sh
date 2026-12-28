#!/bin/bash
# PKG: alsa-lib-1.2.16.1
# The sound library of Linux (ALSA): PipeWire's ALSA plug-in needs it, and so do alsa-utils. Python bindings are not built.
source /recipes/stage3/lib-B.sh
ac --disable-python
pkg-config --modversion alsa
