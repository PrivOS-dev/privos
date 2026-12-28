#!/bin/bash
# PKG: re2-2025-11-05
source /recipes/stage3/lib-B.sh
cm -DBUILD_SHARED_LIBS=ON -DRE2_BUILD_TESTING=OFF -DRE2_USE_ICU=OFF
