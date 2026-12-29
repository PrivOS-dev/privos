#!/bin/bash
# PKG: pipewire-1.6.12
# PipeWire again, now with the ALSA parts: the plug-in that finds the sound cards (spa alsa), the ALSA PCM plug-in (programs that
# speak plain ALSA are routed through PipeWire) and the PulseAudio protocol server (which was already there).
# flatpak=enabled: it has to know which programs come from a sandbox. Without it every app from Flathub may do everything here (stage2/89-audio.sh).
source /recipes/stage3/lib-B.sh
patch -Np1 -i /recipes/stage3/pipewire-1.6.12-privos.patch
ms -Ddocs=disabled -Dman=disabled -Dexamples=disabled -Dtests=disabled -Dinstalled_tests=disabled \
   -Dgstreamer=disabled -Dlibsystemd=enabled -Dlogind=disabled -Dselinux=disabled \
   -Dsystemd-system-service=disabled -Dsystemd-user-service=disabled \
   -Dalsa=enabled -Dpipewire-alsa=enabled -Dpipewire-jack=disabled -Dpipewire-v4l2=disabled -Djack=disabled \
   -Dbluez5=disabled -Dv4l2=disabled -Dlibcamera=disabled -Dsdl2=disabled -Dsndfile=disabled -Dlibpulse=disabled \
   -Davahi=disabled -Draop=disabled -Dlv2=disabled -Dx11=disabled -Dlibcanberra=disabled -Dopus=disabled \
   -Dvulkan=disabled -Dffmpeg=disabled -Dlibusb=disabled -Dreadline=disabled -Dgsettings=disabled \
   -Dflatpak=enabled -Dsnap=disabled -Dlibmysofa=disabled -Droc=disabled -Dlibffado=disabled -Debur128=disabled \
   -Dfftw=disabled -Donnxruntime=disabled -Dpw-cat=disabled -Davb=disabled -Dcompress-offload=disabled \
   -Decho-cancel-webrtc=disabled -Dsession-managers=[] -Dudev=enabled -Ddbus=enabled
ls /usr/lib/spa-0.2/alsa/libspa-alsa.so /usr/lib/alsa-lib/libasound_module_pcm_pipewire.so
