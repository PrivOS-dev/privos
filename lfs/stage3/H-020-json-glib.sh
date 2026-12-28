#!/bin/bash
# PKG: json-glib-1.10.8
# JSON for GLib (Flatpak's metadata and summary files).
source /recipes/stage3/lib-B.sh
ms -Dintrospection=disabled -Dgtk_doc=disabled -Ddocumentation=disabled -Dman=false -Dtests=false -Dconformance=false \
   -Dinstalled_tests=false -Dnls=disabled
pkg-config --modversion json-glib-1.0
