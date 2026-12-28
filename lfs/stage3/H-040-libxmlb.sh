#!/bin/bash
# PKG: libxmlb-0.3.30
# Compressed binary XML store: AppStream keeps the app catalog in it.
source /recipes/stage3/lib-B.sh
ms -Dgtkdoc=false -Dintrospection=false -Dtests=false -Dstemmer=false -Dcli=false
pkg-config --modversion xmlb
