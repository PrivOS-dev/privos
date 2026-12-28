#!/bin/bash
# PKG: cmake-4.5.1
source /recipes/stage3/lib-B.sh
sed -i '/"lib64"/s/64//' Modules/GNUInstallDirs.cmake
./bootstrap --prefix=/usr --parallel="$J" --generator=Ninja --no-qt-gui \
            --mandir=/share/man --docdir=/share/doc/cmake -- \
            -DCMAKE_BUILD_TYPE=Release -DCMAKE_USE_OPENSSL=OFF -DBUILD_TESTING=OFF
ninja -j"$J"
ninja install
rm -rf /usr/share/doc/cmake /usr/doc
cmake --version | head -n 1
