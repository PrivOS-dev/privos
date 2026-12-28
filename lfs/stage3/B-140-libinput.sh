#!/bin/bash
# PKG: libinput-1.32.0
source /recipes/stage3/lib-B.sh
ms -Dlibwacom=false -Ddebug-gui=false -Dtests=false -Ddocumentation=false -Dinstall-tests=false
