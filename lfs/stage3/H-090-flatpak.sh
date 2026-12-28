#!/bin/bash
# PKG: flatpak-1.18.6
# Flatpak itself. Per-user installations only matter here: no system helper (it needs polkit; PrivOS has none), no systemd units.
# Needs gdk-pixbuf, which group G (browser / GTK 3) builds: run ./stage3.sh G first (at least its gdk-pixbuf recipe).
source /recipes/stage3/lib-B.sh
pkg-config --exists gdk-pixbuf-2.0 || { echo "gdk-pixbuf is missing: build it first (stage3 group G)" >&2; exit 1; }
# pyparsing is needed only to BUILD flatpak (its variant-schema-compiler imports it): it comes from the wheel in /sources and is
# not installed into the image.
export PYTHONPATH=/sources/pyparsing-3.3.4-py3-none-any.whl
python3 -c 'import pyparsing; print("pyparsing", pyparsing.__version__, "(build time only)")'
ms -Dsystem_bubblewrap=/usr/bin/bwrap -Dsystem_dbus_proxy=/usr/bin/xdg-dbus-proxy -Dsystem_fusermount=/usr/bin/fusermount3 \
   -Dsystem_helper=disabled -Dseccomp=enabled -Dxauth=enabled -Dwayland_security_context=enabled -Dsystemd=disabled \
   -Ddconf=disabled -Dmalcontent=disabled -Dgir=disabled -Dgtkdoc=disabled -Dman=disabled -Ddocbook_docs=disabled \
   -Dselinux_module=disabled -Dtests=false -Dinstalled_tests=false -Dauto_sideloading=false -Dgdm_env_file=false
unset PYTHONPATH
flatpak --version
if ldd /usr/bin/flatpak | grep -q 'not found'; then ldd /usr/bin/flatpak >&2; exit 1; fi
