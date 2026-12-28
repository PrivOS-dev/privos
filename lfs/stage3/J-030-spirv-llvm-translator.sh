#!/bin/bash
# PKG: SPIRV-LLVM-Translator-23.1.4
# Build tool: LLVM IR -> SPIR-V, for mesa_clc.
source /recipes/stage3/lib-J.sh
tool -DBUILD_SHARED_LIBS=ON -DLLVM_DIR=/usr/lib/cmake/llvm -DLLVM_EXTERNAL_SPIRV_HEADERS_SOURCE_DIR=$T -DLLVM_SPIRV_INCLUDE_TESTS=OFF
pkg-config --modversion LLVMSPIRVLib
