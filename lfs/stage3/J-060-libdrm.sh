#!/bin/bash
# PKG: libdrm-2.4.134
# Again (first: B-100), now with the part for AMD that Mesa's radeonsi needs. The drivers for Intel and NVIDIA speak to the kernel themselves.
source /recipes/stage3/lib-J.sh
ms -Dintel=disabled -Dradeon=disabled -Damdgpu=enabled -Dnouveau=disabled -Dvmwgfx=disabled \
   -Dfreedreno=disabled -Dvc4=disabled -Detnaviv=disabled -Dexynos=disabled -Domap=disabled \
   -Dtegra=disabled -Dcairo-tests=disabled -Dman-pages=disabled -Dvalgrind=disabled \
   -Dudev=true -Dtests=false
pkg-config --modversion libdrm_amdgpu; ls /usr/share/libdrm
