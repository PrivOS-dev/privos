#!/bin/bash
# PKG: pixman-0.46.4
source /recipes/stage3/lib-B.sh
ms -Dtests=disabled -Ddemos=disabled -Dgtk=disabled -Dlibpng=disabled -Dopenmp=disabled
