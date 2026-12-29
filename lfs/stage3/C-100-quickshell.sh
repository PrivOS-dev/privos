#!/bin/bash
# PKG: quickshell-9b0f339
source /recipes/stage3/lib-B.sh
# our change: the small pictures of screens and windows (the question of an app that wants to see the screen) only in shared memory
patch -Np1 -i /recipes/stage3/quickshell-9b0f339-privos.patch
cm -DDISTRIBUTOR=PrivOS -DINSTALL_QML_PREFIX=lib/qt6/qml -DCRASH_HANDLER=OFF \
   -DX11=OFF -DI3=OFF -DI3_IPC=OFF -DSERVICE_POLKIT=OFF -DSERVICE_GREETD=OFF -DSERVICE_UPOWER=OFF \
   -DBLUETOOTH=OFF -DNETWORK=OFF -DSCREENCOPY=ON -DSCREENCOPY_ICC=OFF -DSCREENCOPY_WLR=ON \
   -DSCREENCOPY_HYPRLAND_TOPLEVEL=ON
quickshell --version || true
ls /usr/lib/qt6/qml 2>&1 | head -n 30 || true
