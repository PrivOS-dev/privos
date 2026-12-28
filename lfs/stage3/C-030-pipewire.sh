#!/bin/bash
# PKG: pipewire-1.6.12
source /recipes/stage3/lib-B.sh
ms -Ddocs=disabled -Dman=disabled -Dexamples=disabled -Dtests=disabled -Dinstalled_tests=disabled \
   -Dgstreamer=disabled -Dlibsystemd=enabled -Dlogind=disabled -Dselinux=disabled \
   -Dsystemd-system-service=disabled -Dsystemd-user-service=disabled \
   -Dpipewire-alsa=disabled -Dpipewire-jack=disabled -Dpipewire-v4l2=disabled -Djack=disabled -Dalsa=disabled \
   -Dbluez5=disabled -Dv4l2=disabled -Dlibcamera=disabled -Dsdl2=disabled -Dsndfile=disabled -Dlibpulse=disabled \
   -Davahi=disabled -Draop=disabled -Dlv2=disabled -Dx11=disabled -Dlibcanberra=disabled -Dopus=disabled \
   -Dvulkan=disabled -Dffmpeg=disabled -Dlibusb=disabled -Dreadline=disabled -Dgsettings=disabled \
   -Dflatpak=disabled -Dsnap=disabled -Dlibmysofa=disabled -Droc=disabled -Dlibffado=disabled -Debur128=disabled \
   -Dfftw=disabled -Donnxruntime=disabled -Dpw-cat=disabled -Davb=disabled -Dcompress-offload=disabled \
   -Decho-cancel-webrtc=disabled -Dsession-managers=[] -Dudev=enabled -Ddbus=enabled
pkg-config --modversion libpipewire-0.3
