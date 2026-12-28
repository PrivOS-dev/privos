#!/bin/bash
# PKG: llvm-project-23.1.5.src
source /recipes/stage3/lib-B.sh
# nur X86, nur libLLVM (fuer llvmpipe in Mesa); ohne Tests/Doku. Speicher: wenige Compile-Jobs.
export CXXFLAGS="$CXXFLAGS --param ggc-min-expand=20 --param ggc-min-heapsize=65536"
cmake -S llvm -B build -G Ninja -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_LIBDIR=lib -DLLVM_TARGETS_TO_BUILD=X86 \
  -DLLVM_BUILD_LLVM_DYLIB=ON -DLLVM_LINK_LLVM_DYLIB=ON -DLLVM_ENABLE_RTTI=OFF \
  -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF -DLLVM_INCLUDE_BENCHMARKS=OFF \
  -DLLVM_INCLUDE_DOCS=OFF -DLLVM_ENABLE_BINDINGS=OFF \
  -DLLVM_ENABLE_ZLIB=ON -DLLVM_ENABLE_ZSTD=ON -DLLVM_ENABLE_LIBXML2=OFF \
  -DLLVM_ENABLE_TERMINFO=OFF -DLLVM_ENABLE_FFI=OFF -DLLVM_ENABLE_LIBEDIT=OFF \
  -DLLVM_PARALLEL_COMPILE_JOBS=${LLVM_JOBS:-6} -DLLVM_PARALLEL_LINK_JOBS=2 -Wno-dev
ninja -C build
ninja -C build install
llvm-config --version; llvm-config --shared-mode
