#!/bin/bash
# PKG: mesa-26.3.1
# Again (first: B-175), now with the drivers for real graphics cards:
#   radeonsi (AMD since 2012), r600 and r300 (older AMD/ATI), iris (Intel since 2015), crocus (Intel 2006 to 2015),
#   nouveau (NVIDIA until 2018), zink on NVK (NVIDIA since 2018: OpenGL on top of the Vulkan driver), virgl (virtual machines).
# llvmpipe (the processor draws) stays: for everything else, and as the way back when a driver fails (branding/bin/privos-gfxmode).
# Left out: Vulkan for AMD and Intel (nothing in PrivOS uses it, and it would be another 60 MB), video decoding, i915 before 2006.
# AMD without LLVM: the driver's own compiler (ACO) does all of it, and LLVM here only knows this computer's processor.
source /recipes/stage3/lib-J.sh
export LIBCLANG_PATH=$T/lib BINDGEN_EXTRA_CLANG_ARGS="-I$(ls -d $T/lib/clang/*/include)"
python3 -I - <<'PY'
t = open("meson.build").read()
a = "if with_amd_vk or with_gallium_radeonsi\n  llvm_modules += ['amdgpu', 'bitreader', 'ipo']"
assert t.count(a) == 1
open("meson.build", "w").write(t.replace(a, a.replace("if with_amd_vk or with_gallium_radeonsi\n", "if (with_amd_vk or with_gallium_radeonsi) and amd_with_llvm\n")))
PY
# the six crates that the NVIDIA driver needs: from /sources/crates-mesa, meson checks them against the sums in its .wrap files and never downloads
mkdir -p subprojects/packagecache; cp /sources/crates-mesa/* subprojects/packagecache/
ms --wrap-mode=nodownload -Dplatforms=wayland -Dgallium-drivers=llvmpipe,softpipe,virgl,radeonsi,r600,r300,nouveau,crocus,iris,zink -Dvulkan-drivers=nouveau \
   -Damd-use-llvm=false -Dmesa-clc=system -Dvulkan-layers= -Dglx=disabled -Dgbm=enabled -Degl=enabled -Dgles1=disabled -Dgles2=enabled -Dopengl=true \
   -Dllvm=enabled -Dshared-llvm=enabled -Dcpp_rtti=false -Dglvnd=disabled -Dzstd=enabled \
   -Dvalgrind=disabled -Dlibunwind=disabled -Dlmsensors=disabled -Dbuild-tests=false \
   -Dgallium-va=disabled -Dgallium-rusticl=false -Dxlib-lease=disabled -Dselinux=false -Dvideo-codecs= -Dspirv-tools=disabled
rm -f /usr/lib/libEGL.la
ls -la /usr/lib/libgallium* /usr/lib/libvulkan* /usr/share/vulkan/icd.d /usr/share/drirc.d
# nothing of the build tools may be needed by what is in the image
if readelf -d /usr/lib/libgallium-*.so /usr/lib/libvulkan_nouveau.so | grep -E 'NEEDED.*(clang|SPIRV)|R(UN)?PATH'; then exit 1; fi
