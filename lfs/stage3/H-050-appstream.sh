#!/bin/bash
# AppStream 1.2.3 (no "# PKG:" line: the members of this tarball start with "./", which run-recipe.sh's directory guess cannot handle)
# Only the library (libappstream): Flatpak reads and builds its app catalog with it. No tools, no compose, no Qt, no documentation.
source /recipes/stage3/lib-B.sh
cd /sources
rm -rf AppStream-1.2.3
tar --no-same-owner -xf AppStream-1.2.3.tar.xz
cd AppStream-1.2.3
# data/ only holds the metainfo of the appstreamcli tool (translated with itstool, which the image does not have) and a config
# template for that tool: the library does not need it
sed -i "s|^subdir('data/')|# subdir('data/')  (PrivOS: library only)|" meson.build
grep -q "^# subdir('data/')" meson.build
ms -Dstemming=false -Dsystemd=false -Dvapi=false -Dqt=false -Dcompose=false -Dbash-completion=false -Dapt-support=false \
   -Dgir=false -Dtools=false -Dzstd-support=true -Dblake3-support=false -Ddisplay-detection=none -Dapidocs=false \
   -Dinstall-docs=false -Dman=false -Dstatic-analysis=false
pkg-config --modversion appstream
cd /sources
rm -rf AppStream-1.2.3
