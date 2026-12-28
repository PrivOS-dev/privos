#!/bin/bash
# PKG: mesa-26.3.1
# Build tools out of Mesa itself: mesa_clc and vtn_bindgen2 translate the OpenCL C parts of the Intel and NVIDIA drivers while J-070 is built.
# They need clang and the SPIRV tools; the drivers in the image do not.
source /recipes/stage3/lib-J.sh
export CPATH=$T/include LIBRARY_PATH=$T/lib
sed -i "s|join_paths(llvm_libdir, 'clang'|join_paths('$T/lib', 'clang'|; s|'-DLLVM_LIB_DIR=\"@0@\"'.format(llvm_libdir)|'-DLLVM_LIB_DIR=\"$T/lib\"'|" src/compiler/clc/meson.build
grep -c "$T/lib" src/compiler/clc/meson.build | grep -qx 2
meson setup build --prefix=$T --libdir=lib --buildtype=release -Dplatforms= -Dgallium-drivers= -Dvulkan-drivers= -Dglx=disabled -Degl=disabled -Dgbm=disabled \
  -Dopengl=false -Dgles1=disabled -Dgles2=disabled -Dllvm=enabled -Dshared-llvm=enabled -Dcpp_rtti=false -Dspirv-tools=enabled \
  -Dmesa-clc=enabled -Dinstall-mesa-clc=true -Dmesa-clc-bundle-headers=enabled -Dvideo-codecs= -Dvalgrind=disabled -Dlibunwind=disabled -Dbuild-tests=false | tail -n 40
ninja -C build -j"$J" src/compiler/clc/mesa_clc src/compiler/spirv/vtn_bindgen2
install -m755 build/src/compiler/clc/mesa_clc build/src/compiler/spirv/vtn_bindgen2 $T/bin/
printf 'kernel void t(global uint *a) { a[get_global_id(0)] += 1; }\n' > /tmp/t.cl
mesa_clc -o /tmp/t.spv /tmp/t.cl -- -cl-std=cl2.0 && test -s /tmp/t.spv
rm -f /tmp/t.cl /tmp/t.spv
