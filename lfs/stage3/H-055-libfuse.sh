#!/bin/bash
# PKG: fuse-3.18.3
# Only the LIBRARY libfuse3 (flatpak's meson.build insists on it). No utils: so no setuid fusermount3 and no mount.fuse3 are installed.
source /recipes/stage3/lib-B.sh
ms -Dutils=false -Dexamples=false -Duseroot=false -Dtests=false -Denable-io-uring=false
pkg-config --modversion fuse3
test ! -e /usr/bin/fusermount3
