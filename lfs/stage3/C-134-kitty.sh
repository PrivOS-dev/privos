#!/bin/bash
# PKG: kitty-0.51.1
source /recipes/stage3/lib-B.sh
export PATH=/opt/go/bin:/opt/slang/bin:$PATH
export GOTOOLCHAIN=local GOFLAGS=-buildvcs=false GOPATH=/tmp/gopath GOCACHE=/tmp/gocache GOTELEMETRY=off
export SSL_CERT_FILE=/etc/ssl/certs/ca-bundle.crt
# PrivOS has no libGL (Mesa is built without GLX); kitty loads OpenGL through EGL at run time, so an empty gl.pc is enough
mkdir -p /tmp/pc
printf 'Name: gl\nDescription: stub, see recipe\nVersion: 4.6\nLibs:\nCflags:\n' > /tmp/pc/gl.pc
export PKG_CONFIG_PATH=/tmp/pc${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}
# Wayland only: PrivOS has no X11 stack (the x11 backend would need the Xrandr/Xinerama/Xi libraries)
sed -i "s/'cocoa' if is_macos else 'x11 wayland'/'cocoa' if is_macos else 'wayland'/" setup.py
grep -n "if is_macos else 'wayland'" setup.py
# the symbols font that kitty bundles with itself
mkdir -p fonts
tar --no-same-owner -xf /sources/nerd-symbols-3.5.1.tar.xz -C fonts SymbolsNerdFontMono-Regular.ttf
python3 setup.py linux-package --update-check-interval=0 --ignore-compiler-warnings --disable-link-time-optimization
cp -a linux-package/. /usr/
chmod -R u+w /tmp/gopath 2>/dev/null || true
rm -rf /tmp/gopath /tmp/gocache /tmp/pc /root/.config
ls -l /usr/bin/kitty /usr/bin/kitten
kitty --version
