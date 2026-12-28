# Helper for the recipes of group J (real graphics drivers), loaded with "source".
# What only the build needs (clang, SPIRV tools, bindgen, ...) goes to $T: ./stage2.sh stage leaves that directory out of the image.
source /recipes/stage3/lib-B.sh
export T=/opt/gfx-build
export PATH=$T/bin:/usr/bin:/usr/sbin:/opt/rust/bin
export PKG_CONFIG_PATH=$T/lib/pkgconfig:$T/share/pkgconfig
export LD_LIBRARY_PATH=$T/lib
# cmake into $T: tool [-DVAR=value ...]
tool() {
  cmake -S . -B build -G Ninja -DCMAKE_INSTALL_PREFIX=$T -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_LIBDIR=lib \
        -DCMAKE_PREFIX_PATH=$T -DCMAKE_INSTALL_RPATH=$T/lib -DBUILD_TESTING=OFF -Wno-dev "$@" \
    && ninja -C build -j"$J" && ninja -C build install
}
