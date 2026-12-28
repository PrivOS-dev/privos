#!/bin/bash
# PKG: SPIRV-Tools-vulkan-sdk-1.4.370.0
# Build tool: libSPIRV-Tools for the translator and mesa_clc.
source /recipes/stage3/lib-J.sh
tool -DSPIRV_WERROR=OFF -DBUILD_SHARED_LIBS=ON -DSPIRV_TOOLS_BUILD_STATIC=OFF -DSPIRV-Headers_SOURCE_DIR=$T -DSPIRV_SKIP_TESTS=ON
