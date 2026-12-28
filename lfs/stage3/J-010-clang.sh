#!/bin/bash
# PKG: llvm-project-23.1.5.src
# Build tool: clang, against the LLVM that is installed already (B-170). Mesa's Intel and NVIDIA drivers have parts in OpenCL C that are
# translated while Mesa is built, and bindgen reads C headers with libclang. Nothing of it is in the image.
source /recipes/stage3/lib-J.sh
export CXXFLAGS="$CXXFLAGS --param ggc-min-expand=20 --param ggc-min-heapsize=65536"
cd clang
tool -DLLVM_ROOT=/usr -DLLVM_DIR=/usr/lib/cmake/llvm -DLLVM_LINK_LLVM_DYLIB=ON -DCLANG_LINK_CLANG_DYLIB=ON -DLLVM_ENABLE_RTTI=OFF \
     -DLLVM_INCLUDE_TESTS=OFF -DCLANG_INCLUDE_TESTS=OFF -DCLANG_INCLUDE_DOCS=OFF -DCLANG_BUILD_EXAMPLES=OFF \
     -DCLANG_ENABLE_STATIC_ANALYZER=OFF -DLLVM_PARALLEL_LINK_JOBS=1
rm -rf build
clang --version; ls $T/lib/clang/*/include/opencl-c.h $T/lib/libclang.so $T/lib/libclang-cpp.so
