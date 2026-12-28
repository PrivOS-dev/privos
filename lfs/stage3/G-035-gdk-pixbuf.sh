#!/bin/bash
# PKG: gdk-pixbuf-2.44.8
source /recipes/stage3/lib-B.sh
# PNG, JPEG and GIF are built into the library (no loaders.cache, no loader modules); no TIFF, no glycin, no weak loaders.
# SVG icons would need librsvg's pixbuf loader (not built here: it needs the Rust crates again).
ms -Dpng=enabled -Djpeg=enabled -Dgif=enabled -Dtiff=disabled -Dglycin=disabled -Dandroid=disabled -Dothers=disabled \
   -Dbuiltin_loaders=all -Dintrospection=disabled -Dman=false -Dtests=false -Dinstalled_tests=false \
   -Dthumbnailer=disabled -Dgtk_doc=false -Ddocumentation=false -Dgio_sniffing=true
pkg-config --modversion gdk-pixbuf-2.0
