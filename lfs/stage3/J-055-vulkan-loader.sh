#!/bin/bash
# PKG: Vulkan-Loader-vulkan-sdk-1.4.370.0
# In the image: libvulkan. On newer NVIDIA cards Mesa draws OpenGL through its Vulkan driver (zink on NVK), and finds that one with this library.
source /recipes/stage3/lib-J.sh
cm -DCMAKE_PREFIX_PATH=$T -DVULKAN_HEADERS_INSTALL_DIR=$T -DCMAKE_SKIP_INSTALL_RPATH=ON -DBUILD_WSI_WAYLAND_SUPPORT=ON \
   -DBUILD_WSI_XCB_SUPPORT=OFF -DBUILD_WSI_XLIB_SUPPORT=OFF -DBUILD_WSI_XLIB_XRANDR_SUPPORT=OFF -DUPDATE_DEPS=OFF
ls -l /usr/lib/libvulkan.so*
