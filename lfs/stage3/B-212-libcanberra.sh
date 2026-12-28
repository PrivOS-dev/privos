#!/bin/bash
# PKG: libcanberra-0.30
source /recipes/stage3/lib-B.sh
ac --disable-oss --disable-alsa --disable-pulse --disable-gstreamer --disable-gtk --disable-gtk3 \
   --disable-udev --disable-tdb --disable-lynx
