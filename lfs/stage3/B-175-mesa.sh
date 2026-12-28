#!/bin/bash
# PKG: mesa-26.3.1
source /recipes/stage3/lib-B.sh
# Wayland-only; Software-Rendering (llvmpipe) + virgl fuer virtio-gpu mit 3D-Beschleunigung im Host
ms -Dplatforms=wayland -Dgallium-drivers=llvmpipe,softpipe,virgl -Dvulkan-drivers= \
   -Dglx=disabled -Dgbm=enabled -Degl=enabled -Dgles1=disabled -Dgles2=enabled -Dopengl=true \
   -Dllvm=enabled -Dshared-llvm=enabled -Dcpp_rtti=false -Dglvnd=disabled -Dzstd=enabled \
   -Dvalgrind=disabled -Dlibunwind=disabled -Dlmsensors=disabled -Dbuild-tests=false \
   -Dgallium-va=disabled -Dgallium-vdpau=disabled -Dgallium-xa=disabled -Dgallium-opencl=disabled \
   -Dgallium-rusticl=false -Dxlib-lease=disabled -Dselinux=false -Dvideo-codecs=
ls /usr/lib/libEGL.so* /usr/lib/libgbm.so* /usr/lib/libGLESv2.so* /usr/lib/libgallium* /usr/lib/gbm/ 2>&1 | head -n 30 || true
