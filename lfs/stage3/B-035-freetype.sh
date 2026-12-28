#!/bin/bash
# PKG: freetype-2.15.0
source /recipes/stage3/lib-B.sh
ms -Dharfbuzz=disabled -Dbrotli=disabled -Dpng=enabled -Dzlib=system -Dbzip2=enabled -Dtests=disabled
