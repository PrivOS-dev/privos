#!/bin/bash
# PKG: shared-mime-info-2.4
source /recipes/stage3/lib-B.sh
# the file type database of GIO/GTK (update-mime-database builds /usr/share/mime/mime.cache); gdk-pixbuf's build wants it
ms -Dupdate-mimedb=true -Dbuild-tests=false -Dbuild-translations=false
ls -la /usr/share/mime/mime.cache
